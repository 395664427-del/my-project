"""040 电影叙事索引 HTTP 适配器（T026）。

三个端点（全部 `tenant_id + user_id` 收窄，跨用户与不存在**同形 404**）：

- `POST /api/videos/{video_id}/film-index`           提交 BUILD（后台线程跑 `run_build`）
- `GET  /api/videos/{video_id}/film-index`           状态 / 覆盖 / 成本 / 场景 / 角色 / 幕 / 产物
- `POST /api/videos/{video_id}/film-index/cancel`    取消（**只置标记，不中断已跑线程**）

三条纪律
--------
1. **幂等键 = 视频内容哈希 + 配置指纹**（不是客户端 `Idempotency-Key`）。同键重复提交
   返回同一 `index_id` 且 200；该键落在 `film_indexes.coverage_json.submit_key`。
   这样"用户连点两次"与"重放同一请求"都不会跑两遍 BUILD。
2. **能力关闭要说出来**：`settings.film_enabled=false` 时 POST 返回 422 `capability_gap`
   并带双语 detail；绝不返回 200 让调用方以为已受理。
3. **失败如实落库**：后台线程抛任何异常都把 `film_indexes.status` 写成 `failed` 并把
   异常类型与截断后的消息写进 `coverage_json.error`；不吞、不写 ready。

已知边界（写在这里，不留给猜）
------------------------------
- **取消是协作中断，不是"立即停"**：`run_build(cancel_check=…)` 在**阶段边界**与
  **每 50 个镜头**处检查取消；命中即抛 `BuildCancelled`，已写入的行保留，索引写
  `cancelled=true / cancelled_at_stage / interrupted=true / reason=cancelled_by_user`。
  取消端点返回 `interrupted=true` 表示**请求已受理**，`cancel_effective=false`；
  BUILD 真停下后 GET 的 `cancelled` / `cancel_effective` 才为 true。
  **两者不可混写**：请求受理 ≠ 已经停下。若取消发生在阶段内部且该阶段还没落库，
  该阶段的行不会写（不回滚已完成阶段）。
- **对象存储片源不支持**：mount 签名没有 storage 句柄，本接口只吃本地 `rel_path`；
  只有 `storage_key` 的视频返回 422 `capability_gap`（不假装能下载）。
- **角色端口尽力而为**：检测器/语义嵌入器拿不到时按 `None` 传给 `run_build`（角色环节
  跳过、build 自己会在 notes 里写明），这里把原因记进 `coverage_json.build_ports`。
- **coverage 以实际计数为准**：GET 会用 `film_scenes` / `film_shots` 的实时计数覆盖
  `coverage_json` 里的旧值，并在不一致时标 `coverage_mismatch` + 保留 `coverage_recorded`。
- **产物只渲染已实现的那一件**：场景表（`film/render/scene_table.py`）按需渲染；
  泳道与关系图渲染器尚未落地，返回 `available=false` + 双语原因，不返回空壳链接。
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import Response

from ..film import build as film_build
from ..film import params as film_params
from ..film import narrative as film_narrative
from ..film import qa as film_qa
from ..film import probe as film_probe
from ..film.render import scene_table as film_scene_table
from ..film.store import FilmStore
from ..media.probe import video_hash
from . import modelconfig, repo
from .db import now_iso

#: 索引载荷的 schema 标识（前端/原型按它对齐；改了要升版本）。
INDEX_SCHEMA = "film-index@1"

#: 场景分页：默认 50、上限 200（契约见 spec/plan 的 `graph_query` 与 T026）。
DEFAULT_SCENES_LIMIT = 50
MAX_SCENES_LIMIT = 200

#: 可以重复提交（幂等返回）的状态；`failed` 允许立即重试。
_REPLAYABLE_STATUSES = ("building", "ready")

#: 产物清单里各件的双语名，错误原因只给 code（前端按 code 出文案）。
_ARTIFACTS = (
    ("scene_table", "场景表", "scene table"),
    ("lane", "角色泳道", "character lane"),
    ("graph", "关系图", "relation graph"),
)


# ---------------------------------------------------------------------------
# 纯函数（可单测，不启服务）
# ---------------------------------------------------------------------------
def index_id_for(video_id: str) -> str:
    """索引主键。

    必须与 `film/build.py` 落库时的 `index_id=f"fix_{video_id}"` 完全一致：
    提交时先写一行 `building` 占位，BUILD 结束时 `upsert_index` 按同一主键更新；
    两边不一致就会出现"一行 building 永不结束 + 一行 ready"的双行。
    """
    return f"fix_{video_id}"


def config_fingerprint(settings) -> str:
    """配置指纹：场景包版本 + 全部 film 阈值 + 预算开关。

    刻意**不含**模型名/密钥：换模型档案不该让索引失效，改阈值才该。本指纹与视频内容
    哈希一起构成幂等键；任一变化都意味着"这次 BUILD 与上次不是同一个配置"。
    """
    payload = {
        "schema": INDEX_SCHEMA,
        **film_params.pack_fingerprint_fields(),
        "budget": {
            "calls": int(getattr(settings, "film_budget_calls", 0) or 0),
            "wall_min": int(getattr(settings, "film_budget_wall_min", 0) or 0),
        },
    }
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def estimate_build(duration_s: float) -> dict[str, Any]:
    """提交前的粗估（**估算，不是实测**；FR-003 要求"先给预估再征询"）。

    口径来自 design §6 与 spec 的成本假设，按片长线性外推：
    2 小时 ≈ 800–2000 镜头 / 60–120 场景 / 200–400 次 VLM 调用 / 40–70 分钟。
    **当前 `run_build` 只跑零 token 链路**（镜头/场景/关键帧），场景卡与幕聚类尚未接入，
    所以"实际调用次数"目前是 0——这个差异必须同时给出来，不能拿预估冒充实际。
    """
    hours = max(0.0, float(duration_s or 0.0)) / 3600.0
    shots_low = int(round(400 * hours))
    shots_high = int(round(1000 * hours))
    scenes_low = int(round(30 * hours))
    scenes_high = int(round(60 * hours))
    if float(duration_s or 0.0) > 0:
        # 有画面的片子至少 1 个镜头 / 1 个场景；"0–1 个镜头"是假精度
        shots_low, scenes_low = max(1, shots_low), max(1, scenes_low)
    # 区间下界不得超过上界（3 秒片的 30 分钟口径会把 high 算成 0，出现 "1–0"）
    shots_high, scenes_high = max(shots_high, shots_low), max(scenes_high, scenes_low)
    return {
        "estimated": True,
        "basis": "design §6 线性外推；本机未实测，禁止当实测引用",
        "duration_s": round(float(duration_s or 0.0), 3),
        "shots_range": [shots_low, shots_high],
        "scenes_range": [scenes_low, scenes_high],
        "card_frames_per_scene": film_params.build_params().card_frames_per_scene,
        "vlm_calls_range_projected": [scenes_low, scenes_high],
        "vlm_calls_actual_this_build": 0,
        "wall_min_range": [int(round(20 * hours)), int(round(35 * hours))],
        "tokens_in_range": [int(round(500_000 * hours)), int(round(1_000_000 * hours))],
        "note_zh": (
            "以上是估算：按 design §6 的每片长口径线性外推，不是本机实测。"
            "当前 BUILD 只跑零 token 链路（镜头切分/场景合并/关键帧），"
            "场景卡与幕聚类尚未接入，所以实际模型调用为 0。"
        ),
        "note_en": (
            "Estimate only: extrapolated linearly from design §6, not measured on this host. "
            "The current BUILD runs the zero-token chain only (shots/scenes/keyframes); "
            "scene cards and act clustering are not wired yet, so actual model calls are 0."
        ),
    }


def coerce_scene_limit(raw: Any) -> tuple[int, bool, int]:
    """解析 `limit`：返回 `(effective, clamped, requested)`。

    - 缺省/空：默认 50，不算 clamp；
    - 超上限：**钳到 200** 并标 `clamped=True`（与 `graph_query` 同一口径：只读接口
      取多了没有收益，钳制 + 显式标注比报错更有用）；
    - 非整数或 `<1`：`effective=0`，由调用方按 `validation_failed` 报 422（不猜默认值）。
    """
    if raw in (None, ""):
        return DEFAULT_SCENES_LIMIT, False, DEFAULT_SCENES_LIMIT
    try:
        requested = int(str(raw).strip())
    except (TypeError, ValueError):
        return 0, False, 0
    if requested < 1:
        return 0, False, requested
    if requested > MAX_SCENES_LIMIT:
        return MAX_SCENES_LIMIT, True, requested
    return requested, False, requested


def _frame_url_for(video_id: str, scene_id: str, frame: str) -> str:
    """证据帧 URL（平台自己的只读路由；不暴露本地路径）。"""
    return (f"/api/videos/{video_id}/film-index/frame"
            f"?scene_id={quote(str(scene_id), safe='')}&frame={quote(str(frame), safe='')}")


def _call_model(prompt: str, *, resolved: Any, lang: str,
                max_tokens: int = 900) -> Any:
    """把提示词交给模型网关；单独成函数是为了契约测试能 monkeypatch（不真打网关）。"""
    from ..llm.client import Gateway, LLMClient, RunConfig  # noqa: PLC0415 - 仅调用时加载

    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                source=resolved.source),
        RunConfig(lang=lang, timeout_s=90.0, max_retries=0,
                  fast_model=resolved.fast_model, strong_model=resolved.strong_model),
    )
    return client.call_text(
        [{"role": "user", "content": prompt}],
        model=resolved.fast_model, max_tokens=int(max_tokens), timeout=90.0)


def _act_rows(store: FilmStore, video_id: str) -> list[dict[str, Any]]:
    """从既有 `temporal_segments` 读幕（FR-010：幕是场景段的父节点）。"""
    try:
        rows = store.db.query(
            "SELECT segment_id, t_start, t_end, attributes_json FROM temporal_segments"
            " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'"
            " ORDER BY t_start",
            (store.tenant_id, store.user_id, str(video_id)),
        )
    except Exception:  # noqa: BLE001 - 表不可用时按"没有幕"返回，不冒充有
        return []
    acts: list[dict[str, Any]] = []
    for row in rows:
        try:
            attributes = json.loads(row["attributes_json"] or "{}")
        except (TypeError, ValueError):
            attributes = {}
        acts.append({
            "act_id": str(row["segment_id"]),
            "act_index": int(attributes.get("act_index") or 0),
            "t_start": round(float(row["t_start"] or 0.0), 3),
            "t_end": round(float(row["t_end"] or 0.0), 3),
            "scene_ids": [str(s) for s in (attributes.get("scene_ids") or [])],
            "title_zh": str(attributes.get("title_zh") or ""),
            "title_en": str(attributes.get("title_en") or ""),
        })
    return acts


def build_index_payload(
    store: FilmStore,
    video_id: str,
    *,
    limit: int = DEFAULT_SCENES_LIMIT,
    limit_requested: int | None = None,
    limit_clamped: bool = False,
    artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """GET 的响应体（纯读，无副作用；单测直接调用它，不启服务）。

    无索引时 `index=None` 且 `scenes/characters/acts` 为空数组——**200 不是 404**：
    "这部片还没建索引"是可查询的状态，不是资源不存在。
    """
    index = store.get_index(video_id)
    coverage: dict[str, Any] = {}
    if index:
        # 口径选择（2026-11-10）：**以表里的实际计数为准**，不用 coverage_json 的旧值。
        # 理由：GET 是"读真值"的接口，把陈旧记录返回给前端等于让它显示错数；
        # 旧值另存 `coverage_recorded` 供追查，并用 `coverage_mismatch` 显式标记，
        # 这样既正确又不掩盖"元数据曾经陈旧"这件事。
        recorded = dict(index.get("coverage_json") or {})
        actual = store.coverage_counts(video_id)
        coverage = {**recorded, **actual, "coverage_source": "recomputed_from_tables"}
        if any(recorded.get(key) not in (None, value) for key, value in actual.items()):
            coverage["coverage_mismatch"] = True
            coverage["coverage_recorded"] = recorded
    scenes = store.list_scenes(video_id) if index else []
    characters = store.list_characters(video_id) if index else []
    appearances = store.list_appearances(video_id) if index else []

    by_character = {
        str(c.get("character_id") or ""): {
            "character_id": str(c.get("character_id") or ""),
            "label_zh": str(c.get("label_zh") or ""),
            "label_en": str(c.get("label_en") or ""),
        }
        for c in characters
    }
    present: dict[str, list[dict[str, str]]] = {}
    for item in appearances:
        character_id = str(item.get("character_id") or "")
        scene_id = str(item.get("scene_id") or "")
        if character_id and scene_id and character_id in by_character:
            bucket = present.setdefault(scene_id, [])
            if by_character[character_id] not in bucket:
                bucket.append(by_character[character_id])

    # 标注框：appearance.evidence_frames 里存的是该帧原图像素框；同一帧的多个人物
    # 合并成一个 annotation。frame_url 指向**平台自己的**只读帧路由（不暴露本地路径）。
    annotations: dict[str, dict[str, dict]] = {}
    for item in appearances:
        scene_key = str(item.get("scene_id") or "")
        for evidence in item.get("evidence_frames") or []:
            if not isinstance(evidence, dict):
                continue
            frame = str(evidence.get("frame") or "")
            if not frame:
                continue
            group = annotations.setdefault(scene_key, {}).setdefault(frame, {
                "frame": frame,
                "frame_w": int(evidence.get("frame_w") or 0),
                "frame_h": int(evidence.get("frame_h") or 0),
                "boxes": [],
            })
            group["boxes"].append({
                "x": round(float(evidence.get("x") or 0.0), 2),
                "y": round(float(evidence.get("y") or 0.0), 2),
                "w": round(float(evidence.get("w") or 0.0), 2),
                "h": round(float(evidence.get("h") or 0.0), 2),
                "conf": round(float(evidence.get("confidence") or 0.0), 4),
                "label": str(evidence.get("label") or "person"),
            })

    def _frame_url(scene_id: str, frame: str) -> str:
        return _frame_url_for(video_id, scene_id, frame)

    effective = max(0, int(limit))
    shown = scenes[:effective] if effective else []
    scene_items = [{
        "scene_id": str(s.get("scene_id") or ""),
        "t_start": round(float(s.get("t_start") or 0.0), 3),
        "t_end": round(float(s.get("t_end") or 0.0), 3),
        "act_id": str(s.get("act_id") or ""),
        "place_zh": str(s.get("place_text_zh") or ""),
        "place_en": str(s.get("place_text_en") or ""),
        "place_inferred": bool(int(s.get("place_inferred") or 0)),
        "action_zh": str(s.get("action_zh") or ""),
        "action_en": str(s.get("action_en") or ""),
        "card_status": str(s.get("card_status") or "unreviewed"),
        "confidence": s.get("confidence"),
        "evidence_frames": len(s.get("evidence_frames") or []),
        "characters": present.get(str(s.get("scene_id") or ""), []),
        "annotations": [
            {
                "frame_url": _frame_url(str(s.get("scene_id") or ""), group["frame"]),
                "frame_w": group["frame_w"],
                "frame_h": group["frame_h"],
                "boxes": group["boxes"],
            }
            for group in annotations.get(str(s.get("scene_id") or ""), {}).values()
        ],
    } for s in shown]

    requested = DEFAULT_SCENES_LIMIT if limit_requested is None else int(limit_requested)
    payload: dict[str, Any] = {
        "schema": INDEX_SCHEMA,
        "video_id": str(video_id),
        "index": ({
            "index_id": str(index.get("index_id") or ""),
            "status": str(index.get("status") or ""),
            "fingerprint": str(index.get("fingerprint") or ""),
            "coverage": coverage,
            "cost": index.get("cost_json") or {},
            "created_at": str(index.get("created_at") or ""),
            "updated_at": str(index.get("updated_at") or ""),
        } if index else None),
        "artifacts": artifacts if artifacts is not None else _empty_artifacts(),
        "scenes": scene_items,
        "scenes_total": len(scenes),
        "scenes_returned": len(scene_items),
        "limit": effective,
        "limit_requested": requested,
        "limit_clamped": bool(limit_clamped),
        "characters": [{
            "character_id": str(c.get("character_id") or ""),
            "label_zh": str(c.get("label_zh") or ""),
            "label_en": str(c.get("label_en") or ""),
            "ordinal_label": str(c.get("ordinal_label") or ""),
            "naming_source": str(c.get("naming_source") or ""),
            "first_seen_t": c.get("first_seen_t"),
            "total_duration_s": c.get("total_duration_s"),
            "scene_count": int(c.get("scene_count") or 0),
            "possible_same_person": c.get("possible_same_person") or [],
        } for c in characters],
        "characters_total": len(characters),
        "acts": _act_rows(store, video_id) if index else [],
        # 取消三态（都能为 false，但字段必须存在，前端才好区分"没请求/请求了/真停了"）
        "cancel_requested": bool(coverage.get("cancel_requested")),
        "cancelled": bool(coverage.get("cancelled")),
        "interrupted": bool(coverage.get("interrupted")),
        "honesty": {
            "no_audio": True,
            "no_ground_truth": True,
            "accuracy_claim": False,
            "note_zh": ("本索引只基于画面：无对白转写、无字幕轨；无人工标注 GT，"
                        "不含任何准确率结论；角色名只是外观描述，不做身份认定。"),
            "note_en": ("Visual-only index: no dialogue transcription, no subtitle track. "
                        "No human ground truth, therefore no accuracy claim; character "
                        "labels are appearance descriptions, not identities."),
        },
    }
    payload["acts_total"] = len(payload["acts"])
    return payload


def _empty_artifacts() -> dict[str, Any]:
    return {
        "no_audio": True,
        "rendered": False,
        "items": {
            key: {"available": False, "label_zh": zh, "label_en": en,
                  "reason": "no_index"}
            for key, zh, en in _ARTIFACTS
        },
    }


def render_artifacts(store: FilmStore, video_id: str, *, var_dir: Path,
                     status: str = "") -> dict[str, Any]:
    """按需渲染已实现的那件产物（场景表），其余如实标 `not_implemented`。

    渲染失败**不得**让 GET 500：失败写在 `items.scene_table.reason` 里，
    调用方看到的仍是可用的状态载荷（失败可见、不是"没有产物"）。
    """
    out_dir = Path(var_dir) / "film" / str(video_id) / "artifacts"
    artifacts: dict[str, Any] = {
        "no_audio": True,
        "rendered": False,
        "items": {
            key: {"available": False, "label_zh": zh, "label_en": en}
            for key, zh, en in _ARTIFACTS
        },
    }
    artifacts["items"]["lane"].update({"reason": "not_implemented",
                                      "reason_zh": "角色泳道渲染器尚未落地（T034）",
                                      "reason_en": "Character-lane renderer not implemented yet (T034)"})
    artifacts["items"]["graph"].update({"reason": "not_implemented",
                                       "reason_zh": "关系图渲染器尚未落地（T042）",
                                       "reason_en": "Relation-graph renderer not implemented yet (T042)"})
    if status != "ready":
        # 未完成的索引不渲染场景表：一张空表看起来像"整理完了但没有场景"。
        artifacts["items"]["scene_table"].update({
            "reason": "index_not_ready",
            "reason_zh": f"索引状态是 {status or 'unknown'}，尚未完成，暂不渲染产物",
            "reason_en": f"Index status is {status or 'unknown'}; artifacts render only when ready",
        })
        return artifacts
    try:
        entries = film_scene_table.render_scene_table_full(
            store, video_id, out_dir, var_dir=Path(var_dir))
    except Exception as exc:  # noqa: BLE001 - 渲染失败只降级这一件产物
        artifacts["items"]["scene_table"].update({
            "reason": "render_failed",
            "reason_zh": f"场景表渲染失败：{type(exc).__name__}",
            "reason_en": f"Scene-table rendering failed: {type(exc).__name__}",
        })
        return artifacts
    files: dict[str, str] = {}
    thumb_mode = ""
    inline_bytes = 0
    for entry in entries:
        kind = str(entry.get("kind") or "")
        files[kind] = _relative(entry["path"], var_dir)
        if kind == "zh_html":
            thumb_mode = str(entry.get("thumb_mode") or "")
            inline_bytes = int(entry.get("inline_bytes") or 0)
    artifacts["items"]["scene_table"].update({
        "available": bool(files), "files": files, "reason": "",
        # T025：新增 zh/en 双页与 scenes.json；thumb_mode 说明是否内联 base64
        "thumb_mode": thumb_mode, "inline_bytes": inline_bytes,
    })
    artifacts["rendered"] = bool(files)
    return artifacts


def _relative(path: Path | str, root: Path | str) -> str:
    """产物只暴露相对 `var/` 的路径（FR-051：产物不记录绝对路径）。"""
    try:
        return str(Path(path).resolve().relative_to(Path(root).resolve()))
    except (ValueError, OSError):
        return ""


# ---------------------------------------------------------------------------
# 后台执行
# ---------------------------------------------------------------------------
def _spawn_background(target: Callable[[], None], *, name: str = "film-build") -> threading.Thread:
    """起后台线程。**单独一个函数**：测试要能在不起真实 BUILD 的情况下替换它。"""
    thread = threading.Thread(target=target, name=name, daemon=True)
    thread.start()
    return thread


def build_ports(settings) -> tuple[Any, Any, list[str]]:
    """探测端口：返回 `(detector, embedder, notes)`。

    - 检测器：清单里有可用模型就用，否则 None（角色环节跳过）；
    - 嵌入器：**只有语义模型才交出去**——词法/stub 向量聚出来的"角色"是假角色，
      宁可不出角色也不出噪声（FR-017 只允许外观描述，不能拿哈希向量当外观）。
    """
    notes: list[str] = []
    detector = None
    embedder = None
    try:
        from ..perception import manifest as manifest_mod
        from ..perception.detector import build_detector

        manifest = manifest_mod.load_manifest()
        detector, status = build_detector(film_params.detector_pack(), manifest)
        if detector is None:
            notes.append("detector_unavailable: " + "; ".join(status.notes)[:180])
    except Exception as exc:  # noqa: BLE001 - 端口不可用要降级，不是让 BUILD 崩
        notes.append(f"detector_error: {type(exc).__name__}")
    try:
        from ..retrieval.embeddings import get_embedder, is_semantic

        candidate = get_embedder(settings)
        if is_semantic(candidate):
            embedder = candidate
        else:
            notes.append("embedder_not_semantic: 外观向量不是语义模型，角色环节跳过")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"embedder_error: {type(exc).__name__}")
    return detector, embedder, notes


# ---------------------------------------------------------------------------
# 挂载
# ---------------------------------------------------------------------------
def mount_film_api(
    app: FastAPI,
    *,
    settings,
    db,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable,
    api_error,
) -> None:
    """把 `/api/videos/{video_id}/film-index*` 挂到应用上（在 create_app 内调用一次）。"""

    def _raise(code: str, status: int, lang: str, *, zh: str, en: str, **details) -> None:
        raise api_error(code, status, lang, detail_zh=zh, detail_en=en, **details)

    def _not_found(lang: str) -> None:
        """跨用户/跨租户与不存在**同一句**：不泄露"存在但无权"。"""
        _raise(
            "not_found", 404, lang,
            zh="找不到该视频（不存在、属于其它用户，或当前不可见）。",
            en="Video not found (missing, owned by another user, or not visible).",
            field="video_id",
        )

    def _store(p) -> FilmStore:
        return FilmStore(db, tenant_id=p.tenant_id, user_id=p.user_id)

    def _video_or_404(p, video_id: str, lang: str) -> dict:
        video = repo.get_video(db, p.tenant_id, video_id, p.user_id)
        if not video:
            _not_found(lang)
        return dict(video)

    def _local_path(video: dict, lang: str) -> Path:
        """本地片源路径。对象存储片源本接口不支持（签名里没有 storage），如实报缺口。"""
        rel = str(video.get("rel_path") or "").strip()
        if rel:
            path = (Path(settings.var_dir) / rel).resolve()
            if path.is_file():
                return path
        if str(video.get("storage_key") or "").strip():
            _raise(
                "capability_gap", 422, lang,
                zh=("这部片的片源只在对象存储里；电影索引接口还没有接对象存储下载，"
                    "无法在本机解码。请先让任务执行器把片源落盘，或改用本地文件路径提交。"),
                en=("This video's source exists only in object storage; the film-index "
                    "endpoint has no storage handle yet, so it cannot decode it locally. "
                    "Materialize the file first, or submit from a local path."),
                capability="film.index.source_local_only",
            )
        _raise(
            "not_found", 404, lang,
            zh="找不到该视频的片源文件（记录存在但本地文件缺失）。",
            en="The video source file is missing (row exists, local file does not).",
            field="video_id",
        )

    def _content_hash(video: dict, path: Path) -> str:
        """内容哈希：优先用上传时算好的 sha256，缺失时自己算（头部+尾部 16 位）。"""
        stored = str(video.get("sha256") or "").strip()
        if stored:
            return stored[:24]
        return video_hash(path)

    def _estimate_for(path: Path) -> dict[str, Any]:
        try:
            profile = film_probe.probe_film(path, content_hash=False)
            return estimate_build(profile.duration_s)
        except Exception:  # noqa: BLE001 - 预估失败不影响提交，返回"未知"而不是编数
            return {"estimated": False, "reason": "probe_failed",
                    "note_zh": "无法探测片长，本次不提供预估（不编造数字）。",
                    "note_en": "Could not probe duration; no estimate is given (nothing invented)."}

    def _merge_coverage(existing: dict, **fields: Any) -> dict:
        coverage = dict(existing.get("coverage_json") or {})
        coverage.update(fields)
        return coverage

    # ---- 后台 BUILD -------------------------------------------------------
    def _worker(*, p, video_id: str, path: Path, store: FilmStore, key: str,
                requested_at: str, index_id: str) -> None:
        started = time.perf_counter()
        detector, embedder, port_notes = build_ports(settings)
        build_args = film_params.build_params()

        def _cancel_requested() -> bool:
            """协作取消点：读库里的 cancel_requested（不读闭包变量，跨进程也成立）。"""
            latest = store.get_index(video_id) or {}
            return bool((latest.get("coverage_json") or {}).get("cancel_requested"))

        try:
            result = film_build.run_build(
                db,
                video_id=video_id,
                video_path=path,
                tenant_id=p.tenant_id,
                user_id=p.user_id,
                frame_root=Path(settings.var_dir) / "film",
                adaptive=True,
                detector=detector,
                embedder=embedder,
                cancel_check=_cancel_requested,
                **build_args.run_build_kwargs(),
            )
        except film_build.BuildCancelled:
            # run_build 已把 cancelled/interrupted/reason 与 failed 状态写好；
            # 这里**不覆盖**：否则会把"用户取消"写成"出错"。
            return
        except Exception as exc:  # noqa: BLE001 - 必须落 failed，绝不吞
            current = store.get_index(video_id) or {}
            coverage = _merge_coverage(
                current,
                submit_key=key,
                requested_at=requested_at,
                finished_at=now_iso(),
                wall_s=round(time.perf_counter() - started, 3),
                build_ports=port_notes,
                error={"type": type(exc).__name__, "message": str(exc)[:300]},
            )
            coverage.setdefault("cancel_requested", False)
            store.upsert_index(
                index_id=str(current.get("index_id") or index_id),
                video_id=video_id,
                fingerprint=str(current.get("fingerprint") or key),
                status="failed",
                coverage=coverage,
                cost=current.get("cost_json") or {},
            )
            return

        current = store.get_index(video_id) or {}
        coverage = _merge_coverage(
            current,
            submit_key=key,
            requested_at=requested_at,
            finished_at=now_iso(),
            wall_s=round(time.perf_counter() - started, 3),
            build_ports=port_notes,
            stage_cpu_s=(result.cost or {}).get("cpu_s") or {},
            build_notes=result.notes,
        )
        cancelled = bool(coverage.get("cancel_requested"))
        if cancelled:
            coverage["cancel_raced"] = True
        store.upsert_index(
            index_id=str(current.get("index_id") or index_id),
            video_id=video_id,
            fingerprint=str(current.get("fingerprint") or key),
            status="failed" if cancelled else "ready",
            coverage=coverage,
            cost=(result.cost or current.get("cost_json") or {}),
        )

    # ---- 1. 提交 ----------------------------------------------------------
    @app.post("/api/videos/{video_id}/film-index")
    async def submit_film_index(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        if not bool(getattr(settings, "film_enabled", False)):
            _raise(
                "capability_gap", 422, lang,
                zh=("电影叙事索引能力未开启（PANOPTES_FILM=false）。这是能力开关，不是这部片的问题；"
                    "开启后才能提交 BUILD。"),
                en=("Film narrative indexing is disabled (PANOPTES_FILM=false). This is a "
                    "capability switch, not a problem with the video; enable it before submitting."),
                capability="film.index.build",
            )
        video = _video_or_404(p, video_id, lang)
        path = _local_path(video, lang)
        store = _store(p)
        key = f"{_content_hash(video, path)}:{config_fingerprint(settings)}"
        index_id = index_id_for(video_id)
        existing = store.get_index(video_id)
        requested_at = now_iso()

        if existing:
            coverage = dict(existing.get("coverage_json") or {})
            same_key = str(coverage.get("submit_key") or "") == key
            status = str(existing.get("status") or "")
            if same_key and status in _REPLAYABLE_STATUSES:
                # 同键重放：**不重跑**，返回同一个 index_id（200，不是 202）
                return lang_response(request, {
                    "schema": INDEX_SCHEMA,
                    "index_id": str(existing.get("index_id") or index_id),
                    "video_id": video_id,
                    "status": status,
                    "submitted_at": str(coverage.get("requested_at")
                                        or existing.get("created_at") or ""),
                    "idempotent": True,
                }, p, status=200)
            if status == "building" and not same_key:
                _raise(
                    "idempotency_conflict", 409, lang,
                    zh=("这部片已有一个配置不同的 BUILD 在跑；等它结束或先取消，再提交新配置。"),
                    en=("A BUILD with a different configuration is already running for this "
                        "video; wait for it or cancel it before submitting another."),
                    field="film_index",
                )

        coverage = _merge_coverage(
            existing or {},
            submit_key=key,
            content_hash=key.split(":", 1)[0],
            config_fingerprint=key.split(":", 1)[1],
            requested_at=requested_at,
            cancel_requested=False,
            cancel_raced=False,
            stage_status={"queued": "done"},
            build_ports=[],
        )
        store.upsert_index(
            index_id=index_id, video_id=video_id, fingerprint=key,
            status="building", coverage=coverage, cost={},
        )
        audit(request, "film_build_submitted", p=p, target=video_id,
              detail=f"index_id={index_id} key={key}")
        _spawn_background(
            lambda: _worker(p=p, video_id=video_id, path=path, store=store, key=key,
                            requested_at=requested_at, index_id=index_id),
            name=f"film-build-{video_id}",
        )
        return lang_response(request, {
            "schema": INDEX_SCHEMA,
            "index_id": index_id,
            "video_id": video_id,
            "status": "building",
            "submitted_at": requested_at,
            "idempotent": False,
            "estimate": _estimate_for(path),
        }, p, status=202)

    # ---- 2. 查询 ----------------------------------------------------------
    @app.get("/api/videos/{video_id}/film-index")
    async def get_film_index(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _video_or_404(p, video_id, lang)
        store = _store(p)
        effective, clamped, requested = coerce_scene_limit(
            request.query_params.get("limit"))
        if effective == 0:
            _raise(
                "validation_failed", 400, lang,
                zh=f"limit 必须是 1–{MAX_SCENES_LIMIT} 的整数。",
                en=f"limit must be an integer between 1 and {MAX_SCENES_LIMIT}.",
                field="limit",
            )
        index = store.get_index(video_id)
        artifacts = (_empty_artifacts() if index is None
                     else render_artifacts(store, video_id, var_dir=Path(settings.var_dir),
                                           status=str(index.get("status") or "")))
        payload = build_index_payload(
            store, video_id, limit=effective, limit_requested=requested,
            limit_clamped=clamped, artifacts=artifacts,
        )
        return lang_response(request, payload, p)

    # ---- 2b. 证据帧（只读、白名单、租户收窄）-------------------------------
    @app.get("/api/videos/{video_id}/film-index/frame")
    async def get_film_frame(request: Request, video_id: str):
        """按 `scene_id + frame` 取该索引登记过的证据帧。

        安全口径（**不信任任何路径参数**）：
        1. 先按租户+用户取视频（跨用户/不存在同形 404）；
        2. 白名单来自 `film_appearances.evidence_frames`，只有登记过的 (scene_id, frame)
           才可能命中——`frame=../../secret.key` 这类值根本不在白名单里；
        3. 解析后必须仍在 `var/` 下（双保险），且是 `.jpg/.jpeg` 文件。
        """
        p = principal_of(request)
        lang = lang_of(request, p)
        _video_or_404(p, video_id, lang)
        scene_id = str(request.query_params.get("scene_id") or "")
        frame = str(request.query_params.get("frame") or "")
        if not scene_id or not frame:
            _raise(
                "validation_failed", 400, lang,
                zh="scene_id 与 frame 必填。",
                en="scene_id and frame are required.",
                field="frame",
            )
        store = _store(p)
        allowed = {
            str(evidence.get("frame") or "")
            for item in store.list_appearances(video_id)
            if str(item.get("scene_id") or "") == scene_id
            for evidence in (item.get("evidence_frames") or [])
            if isinstance(evidence, dict)
        }
        allowed.discard("")
        if frame not in allowed:
            _raise(
                "not_found", 404, lang,
                zh="找不到该证据帧（未登记，或不属于该场景）。",
                en="Frame not found (not registered, or not part of this scene).",
                field="frame",
            )
        var_root = Path(settings.var_dir).resolve()
        relative = Path(frame)
        if relative.is_absolute() or ".." in relative.parts:
            _raise(
                "not_found", 404, lang,
                zh="找不到该证据帧。", en="Frame not found.", field="frame",
            )
        resolved = (var_root / relative).resolve()
        try:
            resolved.relative_to(var_root)
        except ValueError:
            _raise(
                "not_found", 404, lang,
                zh="找不到该证据帧。", en="Frame not found.", field="frame",
            )
        if not resolved.is_file() or resolved.suffix.lower() not in (".jpg", ".jpeg"):
            _raise(
                "not_found", 404, lang,
                zh="找不到该证据帧。", en="Frame not found.", field="frame",
            )
        return Response(
            content=resolved.read_bytes(), media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=300"},
        )

    # ---- 2c. 问答（有界上下文 + 可解析引用 + 结构化降级）-------------------
    @app.post("/api/videos/{video_id}/film-index/ask")
    async def ask_film_index(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _video_or_404(p, video_id, lang)
        try:
            body = await request.json()
        except ValueError:
            _raise(
                "validation_failed", 400, lang,
                zh="请求体必须是 JSON。", en="Request body must be JSON.", field="body",
            )
        if not isinstance(body, dict):
            _raise(
                "validation_failed", 400, lang,
                zh="请求体必须是 JSON 对象。", en="Request body must be a JSON object.",
                field="body",
            )
        question = str(body.get("question") or "").strip()
        if not question:
            _raise(
                "validation_failed", 400, lang,
                zh="question 不能为空。", en="question must not be empty.", field="question",
            )
        if len(question) > film_qa.MAX_QUESTION_CHARS:
            _raise(
                "validation_failed", 400, lang,
                zh=f"question 超过 {film_qa.MAX_QUESTION_CHARS} 字上限。",
                en=f"question exceeds the {film_qa.MAX_QUESTION_CHARS}-character limit.",
                field="question",
            )
        raw_limit = body.get("limit", film_qa.DEFAULT_CONTEXT_SCENES)
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError):
            _raise(
                "validation_failed", 400, lang,
                zh="limit 必须是整数。", en="limit must be an integer.", field="limit",
            )
        limit = max(1, min(limit, film_qa.MAX_CONTEXT_SCENES))
        mode = str(body.get("mode") or "ask").strip().lower()
        if mode not in ("ask", "narrate"):
            _raise(
                "validation_failed", 400, lang,
                zh="mode 只支持 ask / narrate。",
                en="mode must be ask or narrate.", field="mode",
            )

        store = _store(p)
        index = store.get_index(video_id)
        scenes = store.list_scenes(video_id) if index else []
        if not index or not scenes:
            payload = film_qa.degraded_payload(
                "index_missing", lang=lang,
                error_zh="索引里没有场景，无法回答（先完成 BUILD）。",
                error_en="The index has no scenes yet (run BUILD first).",
            )
            payload.update({"video_id": video_id})
            return lang_response(request, payload, p)

        characters = store.list_characters(video_id)
        appearances = store.list_appearances(video_id)
        records = film_qa.scene_records(scenes, characters, appearances)
        acts = _act_rows(store, video_id)
        duration_s = float(scenes[-1].get("t_end") or 0.0)
        spine: dict | None = None
        picked: list[dict]
        if mode == "narrate":
            spine = film_narrative.build_spine(
                scenes=scenes, characters=characters, appearances=appearances,
                acts=acts, relations=store.list_relations(video_id))
            prompt = film_narrative.build_narrate_prompt(
                title=str(video_id), duration_s=duration_s, spine=spine,
                question=question, lang=lang)
            picked = [scene for act in spine["act_spine"]
                      for scene in act["representative_scenes"]]
            context_scenes = len(picked)
        else:
            picked = film_qa.select_context(records, acts, question, limit=limit)
            prompt = film_qa.build_prompt(
                title=str(video_id), duration_s=duration_s,
                picked=picked, question=question, lang=lang)
            context_scenes = len(picked)

        resolved = modelconfig.resolve(
            db, settings, getattr(app.state, "box", None), user_id=p.user_id,
            fast_default="", strong_default="", lang=lang)
        if not (getattr(resolved, "base_url", "")
                and getattr(resolved, "api_key", "")
                and getattr(resolved, "fast_model", "")):
            payload = film_qa.degraded_payload(
                "model_unavailable", lang=lang,
                error_zh="模型档案不可用：未配置端点/密钥，或档案已停用。没有生成任何回答。",
                error_en=("Model profile unavailable: no endpoint/key configured, or the "
                          "profile is disabled. No answer was generated."),
            )
            payload.update({"video_id": video_id, "mode": mode,
                            "context_scenes": context_scenes})
            return lang_response(request, payload, p)

        try:
            result = _call_model(
                prompt, resolved=resolved, lang=lang,
                max_tokens=3200 if mode == "narrate" else 900)
        except Exception as exc:  # noqa: BLE001 - 网关异常要如实降级，不能 500
            payload = film_qa.degraded_payload(
                "model_error", lang=lang,
                error_zh=f"模型调用失败：{type(exc).__name__}。没有生成任何回答。",
                error_en=f"Model call failed: {type(exc).__name__}. No answer was generated.",
            )
            payload.update({"video_id": video_id, "mode": mode,
                            "context_scenes": context_scenes})
            return lang_response(request, payload, p)

        if not getattr(result, "ok", False):
            error = str(getattr(result, "error", "") or "")[:200]
            code = "model_timeout" if "timeout" in error.lower() else "model_error"
            payload = film_qa.degraded_payload(
                code, lang=lang, detail=error,
                error_zh="模型没有返回可用结果（超时或网关错误）。没有生成任何回答。",
                error_en=("The model did not return a usable result (timeout or gateway "
                          "error). No answer was generated."),
            )
            payload.update({"video_id": video_id, "mode": mode,
                            "context_scenes": context_scenes})
            return lang_response(request, payload, p)

        answer = str(getattr(result, "text", "") or "").strip()
        if not answer:
            payload = film_qa.degraded_payload(
                "empty_answer", lang=lang,
                error_zh="模型返回空答案。没有生成任何回答。",
                error_en="The model returned an empty answer. No answer was generated.",
            )
            payload.update({"video_id": video_id, "mode": mode,
                            "context_scenes": context_scenes})
            return lang_response(request, payload, p)

        citation_pool = records if mode == "narrate" else picked
        citations = film_qa.parse_citations(answer, citation_pool)
        act_citations = (film_narrative.parse_act_anchors(answer, acts)
                         if mode == "narrate" else [])
        by_id = {str(scene.get("scene_id")): scene for scene in citation_pool}
        evidence: list[str] = []
        for citation in citations:
            frame = str(by_id.get(str(citation["scene_id"]), {}).get("evidence") or "")
            if frame and len(evidence) < film_qa.MAX_EVIDENCE:
                evidence.append(
                    _frame_url_for(video_id, str(citation["scene_id"]), frame))
        input_tokens = int(getattr(result, "input_tokens", 0) or 0)
        output_tokens = int(getattr(result, "output_tokens", 0) or 0)
        cost = store.record_ask_cost(
            video_id, input_tokens=input_tokens, output_tokens=output_tokens,
            model=str(getattr(resolved, "fast_model", "") or ""))
        return lang_response(request, {
            "ok": True,
            "video_id": video_id,
            "answer": answer,
            "citations": citations,
            "evidence": evidence,
            "model": str(getattr(resolved, "fast_model", "") or ""),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "context_scenes": context_scenes,
            "degraded": "",
            "mode": mode,
            "act_citations": act_citations,
            "spine": ({"counts": spine["counts"],
                       "location_shifts": spine["location_shifts"]}
                      if spine is not None else None),
            "cost": {
                "ask_calls": int(cost.get("ask_calls") or 0),
                "ask_input_tokens": int(cost.get("ask_input_tokens") or 0),
                "ask_output_tokens": int(cost.get("ask_output_tokens") or 0),
            },
        }, p)

    # ---- 3. 取消 ----------------------------------------------------------
    @app.post("/api/videos/{video_id}/film-index/cancel")
    async def cancel_film_index(request: Request, video_id: str):
        p = principal_of(request)
        lang = lang_of(request, p)
        _video_or_404(p, video_id, lang)
        store = _store(p)
        index = store.get_index(video_id)
        if not index:
            _not_found(lang)
        status = str(index.get("status") or "")
        if status != "building":
            # 没有在跑的 BUILD：不写 cancel 标记，避免"标记了但没人会看"的假动作
            return lang_response(request, {
                "schema": INDEX_SCHEMA,
                "index_id": str(index.get("index_id") or index_id_for(video_id)),
                "video_id": video_id,
                "status": status,
                "cancel_requested": False,
                "interrupted": False,
                "cancel_effective": False,
                "reason": "not_building",
                "note_zh": "当前没有在跑的 BUILD；取消请求只对 building 状态生效。",
                "note_en": ("There is no running BUILD; a cancel request only applies to the "
                            "building state."),
            }, p)

        coverage = _merge_coverage(
            index,
            cancel_requested=True,
            cancel_requested_at=now_iso(),
            cancel_requested_by=str(p.user_id),
        )
        coverage.pop("cancelled", None)
        store.upsert_index(
            index_id=str(index.get("index_id") or index_id_for(video_id)),
            video_id=video_id,
            fingerprint=str(index.get("fingerprint") or ""),
            status="building",
            coverage=coverage,
            cost=index.get("cost_json") or {},
        )
        audit(request, "film_build_cancel_requested", p=p, target=video_id,
              detail="cancel_requested=true（下个检查点生效）")
        return lang_response(request, {
            "schema": INDEX_SCHEMA,
            "index_id": str(index.get("index_id") or index_id_for(video_id)),
            "video_id": video_id,
            "status": "building",
            "cancel_requested": True,
            # 两个字段必须分开：请求已受理 ≠ 已经停下
            "interrupted": True,
            "cancel_effective": False,
            "poll_after_ms": 500,
            "note_zh": ("取消请求已受理，会在下一个检查点生效（阶段边界，或每 "
                        "50 个镜头）。BUILD 停下后 GET 会看到 cancelled=true / "
                        "cancel_effective=true；在那之前 interrupted 只代表"
                        "「中断请求已被接受」。"),
            "note_en": ("Cancel accepted; it takes effect at the next checkpoint (stage "
                        "boundary or every 50 shots). Once the BUILD stops, GET reports "
                        "cancelled=true / cancel_effective=true; until then `interrupted` "
                        "only means the request was accepted."),
        }, p)
