#!/usr/bin/env python3
"""电影叙事索引工作台（本地服务）：静态页 + 真实索引数据 + **可下达指令的问答**。

为什么需要它
------------
静态 `film.html` 只能"看"，不能"问"——那不是 agentic。本服务补三件事：
1. 提供 `web/` 下的静态页面与**证据帧**（关键帧 JPEG，供截图/标注展示）；
2. `/api/film/index` 返回真实索引（场景/角色/幕/覆盖/成本 + 每场景证据帧 URL）；
3. `/api/film/ask` 把用户指令 + 有界索引上下文交给真实模型网关，回答带**引用**
   （scene_id + 时间区间 + 证据帧），没有引用就说不知道——不许编。

纪律
----
- 只读索引库（`mode=ro`），不写任何 `var/` 数据；
- 上下文有界（默认取前 N 个相关场景），避免整表塞进模型；
- 模型不可用时如实返回 `answer="模型不可用"` + 原因，不伪造答案；
- 本服务只监听 127.0.0.1，不做鉴权（本地自用工具），日志里不出现任何密钥。

用法
----
    PANOPTES_MODEL_URL_ALLOWED_HOSTS=<网关域名> \
      python scripts/film_studio_server.py --port 8767 --film qczg
"""

from __future__ import annotations

import argparse
import http.server
import json
import socketserver
import sys
import urllib.parse
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

FILMS = {
    "qczg": {"db": "var/film_qczg.db", "video": "v_qczg", "title": "青春之歌 1959"},
    "xcw": {"db": "var/film_xcw.db", "video": "v_xcw", "title": "小城之春 1948"},
    "lsj": {"db": "var/film_lsj_v2.db", "video": "v_lsj", "title": "刘三姐 1960（过切修复后）"},
}

_INDEX_CACHE: dict[str, dict] = {}


def load_index(film: str) -> dict:
    if film in _INDEX_CACHE:
        return _INDEX_CACHE[film]
    from panoptes.film.store import FilmStore  # noqa: PLC0415
    from panoptes.platform.db import Database  # noqa: PLC0415

    meta = FILMS[film]
    db = Database(REPO / meta["db"])
    store = FilmStore(db, tenant_id="t1", user_id="u1")
    index = store.get_index(meta["video"]) or {}
    coverage = index.get("coverage_json") or {}
    cost = index.get("cost_json") or {}
    scenes = store.list_scenes(meta["video"])
    chars = {c["character_id"]: c for c in store.list_characters(meta["video"])}
    apps = store.list_appearances(meta["video"])
    present: dict[str, list[str]] = {}
    for a in apps:
        if a.get("character_id"):
            present.setdefault(a["scene_id"], []).append(a["character_id"])
    annotations = _annotations_by_scene(apps)
    acts = db.query(
        "SELECT segment_id, t_start, t_end, attributes_json FROM temporal_segments"
        " WHERE tenant_id='t1' AND user_id='u1' AND video_id=? AND level='act' ORDER BY t_start",
        (meta["video"],))
    act_rows = []
    act_of: dict[str, str] = {}
    for row in acts:
        attrs = json.loads(dict(row)["attributes_json"] or "{}")
        scene_ids = attrs.get("scene_ids") or []
        act_rows.append({"act_id": row["segment_id"], "t_start": float(row["t_start"]),
                         "t_end": float(row["t_end"]), "scene_ids": scene_ids})
        for sid in scene_ids:
            act_of[sid] = row["segment_id"]
    # 证据帧：把该场景首个镜头的关键帧编号映射到已复制的样本帧
    frames_dir = REPO / "web" / "film-data" / "frames" / film
    available = sorted(p.stem for p in frames_dir.glob("kf_*.jpg")) if frames_dir.exists() else []
    avail_nums = sorted(int(x.split("_")[1]) for x in available) if available else []

    def nearest_frame(t: float) -> str:
        if not avail_nums:
            return ""
        import bisect  # noqa: PLC0415

        idx = bisect.bisect_left(avail_nums, int(t))
        idx = min(max(0, idx), len(avail_nums) - 1)
        return f"film-data/frames/{film}/kf_{avail_nums[idx]:05d}.jpg"

    from panoptes.film import narrative as film_narrative  # noqa: PLC0415

    relations = db.query(
        "SELECT source_id, target_id, rel_type, weight FROM entity_relations"
        " WHERE tenant_id='t1' AND user_id='u1' AND video_id=? ORDER BY weight DESC",
        (meta["video"],))
    spine = film_narrative.build_spine(
        scenes=scenes, characters=list(chars.values()), appearances=apps,
        acts=act_rows, relations=[dict(r) for r in relations])

    scenes_out = []
    for s in scenes:
        scenes_out.append({
            "scene_id": s["scene_id"],
            "t_start": round(float(s["t_start"]), 3),
            "t_end": round(float(s["t_end"]), 3),
            "act_id": act_of.get(s["scene_id"], ""),
            "place_zh": s.get("place_text_zh") or "",
            "place_inferred": bool(int(s.get("place_inferred") or 0)),
            "action_zh": s.get("action_zh") or "",
            "card_status": s.get("card_status") or "unreviewed",
            "characters": sorted({chars[c]["label_zh"] for c in present.get(s["scene_id"], [])
                                  if c in chars}),
            "evidence": nearest_frame(float(s["t_start"])),
            "annotations": [
                {**group, "frame": _frame_url(film, group["frame"])}
                for group in annotations.get(s["scene_id"], {}).values()
            ],
        })
    payload = {
        "film": film,
        "title": meta["title"],
        "video_id": meta["video"],
        "fingerprint": index.get("fingerprint", ""),
        "coverage": coverage,
        "cost": cost,
        "acts": act_rows,
        "scenes": scenes_out,
        "relations": [{"source_id": r["source_id"], "target_id": r["target_id"],
                       "rel_type": r["rel_type"], "weight": r["weight"]}
                      for r in store.list_relations(meta["video"])],
        "characters": [{"character_id": c["character_id"], "label_zh": c["label_zh"],
                        "scene_count": c.get("scene_count") or 0,
                        "first_seen_t": c.get("first_seen_t")}
                       for c in store.list_characters(meta["video"])],
        "spine": spine,
        "honesty": {"ground_truth": "none", "no_audio": True,
                    "note": "无对白/无字幕；无人工标注 GT，本页不含准确率结论。"},
    }
    _INDEX_CACHE[film] = payload
    return payload


def _annotations_by_scene(apps: list[dict]) -> dict[str, dict[str, dict]]:
    """appearance.evidence_frames → `{scene_id: {frame_path: annotation}}`。

    同一帧上的多个人物合并成一个 annotation（`boxes` 里多个框）；没有框的
    appearance 不产生 annotation（前端会退回整帧证据，不画坏数据）。
    """
    annotations: dict[str, dict[str, dict]] = {}
    for appearance in apps:
        scene_key = str(appearance.get("scene_id") or "")
        for ev in appearance.get("evidence_frames") or []:
            frame = str(ev.get("frame") or "")
            if not frame:
                continue
            group = annotations.setdefault(scene_key, {}).setdefault(frame, {
                "frame": frame,
                "frame_w": int(ev.get("frame_w") or 0),
                "frame_h": int(ev.get("frame_h") or 0),
                "boxes": [],
            })
            group["boxes"].append({
                "x": round(float(ev.get("x") or 0.0), 2),
                "y": round(float(ev.get("y") or 0.0), 2),
                "w": round(float(ev.get("w") or 0.0), 2),
                "h": round(float(ev.get("h") or 0.0), 2),
                "conf": round(float(ev.get("confidence") or 0.0), 4),
                "label": "person",
            })
    return annotations


def _frame_url(film: str, rel_path: str) -> str:
    """相对 `var/` 的证据帧路径 → 本服务可访问的 URL。"""
    return (f"/api/film/frame?film={urllib.parse.quote(film)}"
            f"&path={urllib.parse.quote(rel_path, safe='')}")


def _frame_file(rel_path: str) -> Path | None:
    """把请求里的路径解析到 `var/` 下；越界/不存在/非图片一律 None。"""
    var_root = (REPO / "var").resolve()
    raw = Path(rel_path)
    candidate = (raw if raw.is_absolute() else var_root / raw).resolve()
    try:
        candidate.relative_to(var_root)
    except ValueError:
        return None
    if candidate.suffix.lower() not in (".jpg", ".jpeg", ".png") or not candidate.is_file():
        return None
    return candidate


def ask(film: str, question: str, lang: str = "zh", mode: str = "ask") -> dict:
    """本地工作台问答/解说：上下文、提示词、引用解析都调 `film/` 下的共享模块。"""
    from panoptes.film import narrative as film_narrative  # noqa: PLC0415
    from panoptes.film import qa as film_qa  # noqa: PLC0415 - 路径在模块头已注入

    payload = load_index(film)
    duration_s = float(payload["scenes"][-1]["t_end"])
    if mode == "narrate":
        prompt = film_narrative.build_narrate_prompt(
            title=str(payload["title"]), duration_s=duration_s,
            spine=payload.get("spine") or {}, question=question, lang=lang)
        picked = payload["scenes"]
    else:
        picked = film_qa.select_context(payload["scenes"], payload["acts"], question)
        prompt = film_qa.build_prompt(
            title=str(payload["title"]), duration_s=duration_s,
            picked=picked, question=question, lang=lang)
    try:
        from panoptes.llm.client import Gateway, LLMClient, RunConfig  # noqa: PLC0415
        from panoptes.platform import modelconfig  # noqa: PLC0415
        from panoptes.platform.config import PlatformSettings  # noqa: PLC0415
        from panoptes.platform.db import Database  # noqa: PLC0415
        from panoptes.platform.secrets import SecretBox  # noqa: PLC0415

        settings = PlatformSettings()
        box = SecretBox(settings.secret_key_path)
        pdb = Database(REPO / "var/platform.db")
        resolved = modelconfig.resolve(pdb, settings, box, user_id="u1",
                                       fast_default="", strong_default="", lang=lang)
    except Exception as exc:  # noqa: BLE001 - 档案/密钥异常要如实降级
        return film_qa.degraded_payload(
            "model_error", lang=lang,
            error_zh=f"模型档案解析失败：{type(exc).__name__}。没有生成任何回答。",
            error_en=f"Model profile resolution failed: {type(exc).__name__}. No answer was generated.")
    if not (resolved.base_url and resolved.api_key and resolved.fast_model):
        return film_qa.degraded_payload(
            "model_unavailable", lang=lang,
            error_zh="模型档案不可用：未配置端点/密钥，或档案已停用。没有生成任何回答。",
            error_en="Model profile unavailable. No answer was generated.")
    try:
        client = LLMClient(
            Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                    source=resolved.source),
            RunConfig(lang=lang, timeout_s=90.0, max_retries=0,
                      fast_model=resolved.fast_model, strong_model=resolved.strong_model))
        result = client.call_text([{"role": "user", "content": prompt}],
                                  model=resolved.fast_model, max_tokens=900, timeout=90.0)
    except Exception as exc:  # noqa: BLE001 - 网关异常要如实回报
        return film_qa.degraded_payload(
            "model_error", lang=lang,
            error_zh=f"模型调用失败：{type(exc).__name__}。没有生成任何回答。",
            error_en=f"Model call failed: {type(exc).__name__}. No answer was generated.")
    if not getattr(result, "ok", False):
        error = str(getattr(result, "error", ""))[:200]
        code = "model_timeout" if "timeout" in error.lower() else "model_error"
        return film_qa.degraded_payload(
            code, lang=lang, detail=error,
            error_zh="模型没有返回可用结果。没有生成任何回答。",
            error_en="The model returned no usable result. No answer was generated.")
    text = (getattr(result, "text", "") or "").strip()
    if not text:
        return film_qa.degraded_payload(
            "empty_answer", lang=lang,
            error_zh="模型返回空答案。没有生成任何回答。",
            error_en="The model returned an empty answer. No answer was generated.")
    citation_pool = payload["scenes"] if mode == "narrate" else picked
    cited = film_qa.parse_citations(text, citation_pool)
    act_citations = (film_narrative.parse_act_anchors(text, payload["acts"])
                     if mode == "narrate" else [])
    return {
        "ok": True,
        "answer": text,
        "citations": cited,
        "mode": mode,
        "act_citations": act_citations,
        "spine": (payload.get("spine") or {}).get("counts") if mode == "narrate" else None,
        "evidence": [s["evidence"] for s in picked
                     if s["scene_id"] in {c["scene_id"] for c in cited}][:6],
        "model": resolved.fast_model,
        "input_tokens": int(getattr(result, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(result, "output_tokens", 0) or 0),
        "context_scenes": len(picked),
        "degraded": "",
    }


class Handler(http.server.SimpleHTTPRequestHandler):
    film = "qczg"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(REPO / "web"), **kwargs)

    def log_message(self, fmt, *args):  # 不打印查询串里的内容
        print(f"[studio] {fmt % args}", flush=True)

    def _json(self, obj: dict, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/film/index":
            film = urllib.parse.parse_qs(parsed.query).get("film", [self.film])[0]
            if film not in FILMS:
                return self._json({"error": "unknown film"}, 404)
            return self._json(load_index(film))
        if parsed.path == "/api/film/frame":
            qs = urllib.parse.parse_qs(parsed.query)
            film = qs.get("film", [self.film])[0]
            if film not in FILMS:
                return self._json({"error": "unknown film"}, 404)
            candidate = _frame_file(qs.get("path", [""])[0])
            if candidate is None:
                return self._json({"error": "frame not found"}, 404)
            data = candidate.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "private, max-age=3600")
            self.end_headers()
            self.wfile.write(data)
            return
        if parsed.path == "/api/film/films":
            return self._json({"films": [{"id": k, "title": v["title"]} for k, v in FILMS.items()]})
        return super().do_GET()

    def do_POST(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/film/ask":
            return self._json({"error": "not found"}, 404)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json({"ok": False, "error": "bad json"}, 400)
        film = str(body.get("film") or self.film)
        question = str(body.get("question") or "").strip()
        if film not in FILMS:
            return self._json({"ok": False, "error": "unknown film"}, 404)
        if not question:
            return self._json({"ok": False, "error": "empty question"}, 400)
        mode = str(body.get("mode") or "ask").strip().lower()
        if mode not in ("ask", "narrate"):
            return self._json({"ok": False, "error": "mode must be ask or narrate"}, 400)
        return self._json(ask(film, question, str(body.get("lang") or "zh"), mode=mode))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="电影叙事索引工作台（本地）")
    ap.add_argument("--port", type=int, default=8767)
    ap.add_argument("--film", default="qczg")
    args = ap.parse_args(argv)
    Handler.film = args.film
    with Server(("127.0.0.1", args.port), Handler) as httpd:
        print(f"film studio: http://127.0.0.1:{args.port}/studio.html  (default film={args.film})")
        httpd.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
