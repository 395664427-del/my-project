#!/usr/bin/env python3
"""给已建好索引的电影批量出场景卡（040 T022 的真实运行入口）。

为什么单独一个脚本而不是先做 API
--------------------------------
T022 的验收是"卡片五类计数 + 真实 token 台账"，不是"接口能通"。先把真实数字
跑出来（多少 ok / 多少 parse_failed / 花多少 token / 多久），再决定 API 长什么样。

用法
----
    PANOPTES_MODEL_URL_ALLOWED_HOSTS=<网关域名> \\
      python scripts/film_cards.py --db var/film_xcw.db --video v_xcw \\
        --frames var/film/v_xcw/frames --out var/tasks/film_xcw \\
        --tenant t1 --user u1 [--limit 10]

纪律
----
- 每场景最多 `--samples` 帧（默认 4，规格允许 3–6），从该场景的镜头里均匀取；
- 逐场景写回 `film_scenes`，`parse_failed` / `low_evidence` 如实落库；
- 每场景打印一行，最后打印五类计数与 token 合计；
- **不写"准确率"**：没有 GT，这里只有"成功产出结构化的比例"。
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from panoptes.film.cards import card_one, summarize  # noqa: E402
from panoptes.film.frames import scene_frame_paths  # noqa: E402
from panoptes.film.store import FilmStore  # noqa: E402
from panoptes.llm.client import Gateway, LLMClient, RunConfig  # noqa: E402
from panoptes.platform import modelconfig  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.secrets import SecretBox  # noqa: E402


def _pick(shot_indexes: list[int], samples: int) -> list[int]:
    if len(shot_indexes) <= samples:
        return sorted(shot_indexes)
    step = len(shot_indexes) / float(samples)
    return sorted({shot_indexes[min(len(shot_indexes) - 1, int(i * step))]
                   for i in range(samples)})


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="批量出电影场景卡")
    ap.add_argument("--db", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--frames", required=True, help="关键帧目录（kf_XXXXX.jpg）")
    ap.add_argument("--video-path", dest="video_path", default="",
                    help="片源路径；单镜头场景要靠它在场景窗内抽帧")
    ap.add_argument("--out", default="", help="统计落盘目录（可选）")
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--samples", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 个场景（试跑用）")
    ap.add_argument("--lang", default="zh")
    args = ap.parse_args(argv)

    db = Database(args.db)
    store = FilmStore(db, tenant_id=args.tenant, user_id=args.user)
    scenes = store.list_scenes(args.video)
    if args.limit:
        scenes = scenes[: args.limit]
    frame_dir = Path(args.frames)

    pdb = Database("var/platform.db")
    settings = PlatformSettings()
    box = SecretBox(settings.secret_key_path)
    resolved = modelconfig.resolve(pdb, settings, box, user_id=args.user,
                                   fast_default="", strong_default="")
    if not (resolved.base_url and resolved.api_key and resolved.fast_model):
        print(f"模型档案不可用：source={resolved.source} note={getattr(resolved, 'note', '')}")
        return 2
    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key, source=resolved.source),
        RunConfig(lang=args.lang, timeout_s=90.0, max_retries=0,
                  fast_model=resolved.fast_model, strong_model=resolved.strong_model))

    results = []
    started = time.time()
    for scene in scenes:
        # 场景 → 镜头索引来自 temporal_segments 的 attributes（scene_index 写入）
        seg = db.one(
            "SELECT attributes_json FROM temporal_segments WHERE segment_id = ?",
            (scene["scene_id"],))
        attributes = json.loads((dict(seg).get("attributes_json") if seg else "") or "{}")
        shot_indexes = list(attributes.get("shot_indexes") or [])
        keyframes = {i: frame_dir / f"kf_{i:05d}.jpg" for i in shot_indexes}
        paths = []
        if args.video_path:
            try:
                paths = scene_frame_paths(
                    args.video_path, args.video,
                    scene_id=scene["scene_id"],
                    t_start=float(scene["t_start"]), t_end=float(scene["t_end"]),
                    shot_indexes=shot_indexes, keyframes=keyframes,
                    count=max(3, min(6, args.samples)))
            except Exception as exc:  # noqa: BLE001 - 抽帧失败如实降级
                print(f"[warn] {scene['scene_id']} 抽帧失败：{type(exc).__name__}", flush=True)
                paths = []
        if not paths:
            paths = [keyframes[i] for i in _pick(shot_indexes, args.samples) if keyframes.get(i)
                     and keyframes[i].exists()]
        payload = [base64.b64encode(p.read_bytes()).decode("ascii")
                   for p in paths if Path(p).exists()]
        result = card_one(client, scene_id=scene["scene_id"], frames=payload,
                          model=resolved.fast_model, lang=args.lang)
        results.append(result)
        with db.tx() as cur:
            cur.execute(
                "UPDATE film_scenes SET place_text_zh = ?, place_text_en = ?, action_zh = ?,"
                " action_en = ?, card_status = ?, place_inferred = 1"
                " WHERE tenant_id = ? AND user_id = ? AND scene_id = ?",
                (result.place_zh, result.place_en, result.action_zh, result.action_en,
                 result.status, args.tenant, args.user, scene["scene_id"]),
            )
        print(f"{scene['scene_id'][-12:]} {scene['t_start']:7.1f}s {result.status:<12}"
              f" frames={len(payload)} tok={result.input_tokens}/{result.output_tokens}"
              f" {result.latency_s:5.2f}s  {result.place_zh or result.error}", flush=True)

    summary = summarize(results)
    summary["wall_s"] = round(time.time() - started, 1)
    summary["model"] = resolved.fast_model
    # 回写 coverage_json：卡片是 BUILD 之后的阶段，不写回就会让索引元数据一直停在
    # `cards_unreviewed=N`（2026-11-10 在 film_xcw 上踩过），评测会读成"卡片没出"。
    refreshed = store.refresh_coverage(
        args.video,
        extra={"cards_updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z")},
    )
    if refreshed:
        summary["coverage_refreshed"] = {
            key: refreshed.get(key) for key in
            ("cards_ok", "cards_parse_failed", "cards_unreviewed",
             "cards_low_evidence", "cards_degraded_skipped")
        }
        print(f"coverage_json 已回写：{summary['coverage_refreshed']}", flush=True)
    else:
        print("[warn] 未找到 film_indexes 行，coverage_json 没回写", flush=True)
    print("\n" + json.dumps(summary, ensure_ascii=False, indent=2))
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "card_run.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
