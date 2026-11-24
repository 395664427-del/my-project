"""检索编排：过滤 → 词法/视觉召回 → 分档 → 片段聚合 → 结果形状（004）。

两条通道的分数**不可直接比较**：
- `lexical_v1` 是词法分（标题/摘要/正文加权）；
- `clip_cosine_v1` 是 SigLIP 2 的跨模态余弦（文本/图片/视频帧同一空间）；
- 两条通道同时有结果时用 RRF（`rrf_fused_v2`）融合，`space_scores` 保留各通道原分。

诚实边界：stub embedder 仍是词法降级，不能把 `clip_cosine_v1` 用在它身上；
视觉编码器未加载时，图片/视频查询必须显式 `unsupported_modality`，不能返回空结果冒充"没找到"。
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import time
from collections import defaultdict
from pathlib import Path

from ..platform import repo as platform_repo
from ..platform.db import Database
from . import frames as frames_mod
from . import repo
from .embeddings import Embedder, cosine, get_embedder, supports_images
from .errors import RetrievalError
from .models import SearchRequest
from .text import score_document

_ALLOWED_CONTENT_TYPES = {
    "frame", "clip", "event", "report_chunk", "summary",
    "track", "image", "video", "audio_chunk",
}
_LEXICAL_TYPES = ("event", "report_chunk")
_VISUAL_TYPES = ("frame", "clip", "video")
_ALLOWED_SOURCE_TYPES = {"ingest", "analysis", "upload", "memory", "corpus"}
_ALLOWED_ATTRIBUTE_KEYS = {
    "severity", "state", "event_type", "label", "category",
    "verdict", "content_type", "language", "section",
}
_MISSING_ZH = "（该条目暂无中文摘要）"
_MISSING_EN = "(no English snippet for this entry)"
_RRF_K = 60
_SEGMENT_WINDOW_S = 3.0


def _bilingual(zh: str, en: str) -> dict:
    return {
        "zh": str(zh or "").strip() or _MISSING_ZH,
        "en": str(en or "").strip() or _MISSING_EN,
    }


def _attrs(row: dict) -> dict:
    try:
        raw = json.loads(row.get("attributes_json") or "{}")
        return raw if isinstance(raw, dict) else {}
    except (TypeError, ValueError):
        return {}


def _thumb_url(row: dict) -> str | None:
    key = str(row.get("thumb_key") or "")
    if key.startswith("frames/"):
        name = key.split("/", 1)[1]
    elif key and "/" not in key and "\\" not in key:
        # 兼容 2026-10-23 之前写入的、已归一化但没有 frames/ 前缀的记录。
        name = key
    else:
        return None
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    task_id = str(row.get("task_id") or "")
    if task_id:
        return f"/api/media/{task_id}/frames/{name}"
    video_id = str(row.get("video_id") or "")
    if video_id:
        return f"/api/videos/{video_id}/frames/{name}"
    return None


def _clock(value: float | None) -> str:
    if value is None:
        return ""
    total = max(0, int(float(value)))
    return f"{total // 60}:{total % 60:02d}"


def _cursor_key(request: SearchRequest) -> str:
    payload = json.dumps({
        "m": request.modality,
        "t": request.text,
        "a": request.asset_id,
        "i": hashlib.sha256((request.image_base64 or "").encode("utf-8")).hexdigest()[:16],
        "f": request.filters.model_dump(),
        "targets": request.targets or [],
    }, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _encode_cursor(offset: int, request: SearchRequest) -> str:
    raw = json.dumps({"o": int(offset), "k": _cursor_key(request)}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii")


def _decode_cursor(cursor: str | None, request: SearchRequest) -> int:
    if not cursor:
        return 0
    try:
        raw = base64.urlsafe_b64decode(str(cursor).encode("ascii"))
        data = json.loads(raw.decode("utf-8"))
        if data.get("k") != _cursor_key(request):
            raise ValueError("cursor query mismatch")
        return max(0, int(data.get("o") or 0))
    except Exception:  # noqa: BLE001 - 任何损坏/错配都按无效游标处理
        raise RetrievalError("invalid_cursor", 400, "cursor does not match this query") from None


def _semantic(embedder: Embedder) -> bool:
    return bool(getattr(embedder, "semantic", False))


def _validate(request: SearchRequest, db: Database, *, tenant_id: str, user_id: str,
              settings, embedder: Embedder) -> None:
    semantic = _semantic(embedder)
    visual_ready = semantic and supports_images(embedder)
    if request.modality not in ("text", "image", "video", "audio"):
        raise RetrievalError("unsupported_modality", 400, f"modality={request.modality}")
    if request.modality == "audio":
        raise RetrievalError(
            "unsupported_modality", 400,
            "audio queries need an audio encoder; none is loaded",
        )
    if request.modality == "text":
        if not request.text:
            raise RetrievalError("validation_failed", 400, "text")
        if len(request.text) > 512:
            raise RetrievalError("validation_failed", 400, "text exceeds 512 characters")
    elif request.modality == "image":
        if not visual_ready:
            raise RetrievalError(
                "unsupported_modality", 400,
                "image queries need a semantic image encoder; none is loaded",
            )
        if not request.image_base64:
            raise RetrievalError("validation_failed", 400, "image_base64")
        limit_mb = int(getattr(settings, "retrieval_query_image_max_mb", 10))
        raw = request.image_base64.split(",", 1)[-1] if request.image_base64.startswith("data:") else request.image_base64
        if len(raw) * 3 // 4 > limit_mb * 1024 * 1024:
            raise RetrievalError(
                "validation_failed", 400, f"image exceeds {limit_mb} MB",
            )
    elif request.modality == "video":
        if request.video_mode == "native":
            raise RetrievalError(
                "unsupported_modality", 400,
                "native video layer is not implemented; use video_mode=frames",
            )
        if not visual_ready:
            raise RetrievalError(
                "unsupported_modality", 400,
                "video queries need a semantic visual encoder; none is loaded",
            )
        if not request.asset_id:
            raise RetrievalError("validation_failed", 400, "asset_id")
        if not platform_repo.get_video(db, tenant_id, request.asset_id, user_id):
            raise RetrievalError("not_found", 404, "video")

    filters = request.filters
    for task_id in filters.task_ids:
        if not platform_repo.get_task(db, tenant_id, task_id, user_id):
            # 越权与不存在同形，不泄露任务存在性。
            raise RetrievalError("not_found", 404, "task")
    for video_id in filters.video_ids:
        if not platform_repo.get_video(db, tenant_id, video_id, user_id):
            raise RetrievalError("not_found", 404, "video")
    for value in filters.content_types or (request.targets or []):
        if value not in _ALLOWED_CONTENT_TYPES:
            raise RetrievalError("invalid_filter", 400, f"content_type={value}")
        if value in _VISUAL_TYPES and not visual_ready:
            raise RetrievalError(
                "unsupported_modality", 400,
                f"target={value} needs a semantic visual encoder; none is loaded",
            )
        if value in ("summary", "track", "image", "audio_chunk"):
            raise RetrievalError(
                "unsupported_modality", 400,
                f"target={value} is not indexed yet",
            )
    for value in filters.source_types:
        if value not in _ALLOWED_SOURCE_TYPES:
            raise RetrievalError("invalid_filter", 400, f"source_type={value}")
    for key in (filters.attributes or {}):
        if key not in _ALLOWED_ATTRIBUTE_KEYS:
            raise RetrievalError("invalid_filter", 400, f"attribute={key}")


def _suggestions(lang: str, reason: str | None, modality: str = "text") -> list[str]:
    if lang == "en":
        base = [
            "Use plainer words (e.g. 'car hit' instead of 'rear-end scrape').",
            "Widen the scope to all tasks/videos.",
            "Try an event type name (collision / near-miss / abnormal stop).",
        ]
        if modality == "text":
            base.append("Describe colours, clothing or scene (e.g. a person in a red sweater and jeans).")
        elif modality == "image":
            base.append("Use an image where the subject is larger and the background is simpler.")
        else:
            base.append("Use a query video that contains the whole action, not only the aftermath.")
    else:
        base = [
            "换成更朴素的词（如「车 碰」而不是「追尾剐蹭」）。",
            "把范围放宽到全部任务/视频。",
            "改用事件类型名（碰撞 / 险情 / 异常停车）。",
        ]
        if modality == "text":
            base.append("补上颜色、衣着或场景特征（如「穿红色毛衣和牛仔裤的人」）。")
        elif modality == "image":
            base.append("换一张主体更大、背景更干净的图片。")
        else:
            base.append("查询视频尽量包含完整动作，而不只是事故后的画面。")
    if reason == "filters_excluded_all":
        return base[:2]
    return base


def _hit(row: dict, *, score: float, band: str, degraded: bool, lang: str,
         score_kind: str = "lexical_v1", basis: list[str] | None = None,
         space_scores: dict | None = None, content_type: str | None = None,
         t_start: float | None = None, t_end: float | None = None,
         snippet: dict | None = None, allow_create_task: bool = True) -> dict:
    row_t_start = row.get("t_start")
    row_t_end = row.get("t_end")
    if t_start is None:
        t_start = row_t_start
    if t_end is None:
        t_end = row_t_end
    video_id = str(row.get("video_id") or "")
    ctype = content_type or str(row.get("content_type") or "")
    attrs = _attrs(row)
    attrs["content_type"] = [ctype]
    actions: list[dict] = []
    if video_id:
        actions.append({
            "type": "seek",
            "target": {"video_id": video_id, "t": float(t_start or 0.0)},
        })
        if allow_create_task and isinstance(t_start, (int, float)) and isinstance(t_end, (int, float)):
            actions.append({
                "type": "create_task",
                "target": {"video_id": video_id, "t_start": float(t_start), "t_end": float(t_end)},
            })
        elif not isinstance(t_start, (int, float)) or not isinstance(t_end, (int, float)):
            attrs["actions_limited"] = ["no_time_range"]
    title = _bilingual(str(row.get("title_zh") or ""), str(row.get("title_en") or ""))
    if snippet is None:
        snippet_zh = str(row.get("snippet_zh") or "")
        snippet_en = str(row.get("snippet_en") or "")
        snippet = _bilingual(snippet_zh, snippet_en) if (snippet_zh or snippet_en) else None
    return {
        "record_id": int(row["id"]),
        "content_type": ctype,
        "video_id": video_id or None,
        "task_id": str(row.get("task_id") or "") or None,
        "event_id": str(row.get("event_id") or "") or None,
        "report_id": str(row.get("report_id") or "") or None,
        "t_start": float(t_start) if isinstance(t_start, (int, float)) else None,
        "t_end": float(t_end) if isinstance(t_end, (int, float)) else None,
        "thumb_url": _thumb_url(row),
        "title": title,
        "snippet": snippet,
        "score": round(float(score), 4),
        "score_kind": score_kind,
        "score_scope": "within_query",
        "band": band,
        "basis": basis or ["lexical"],
        "space_scores": space_scores or {"lexical": round(float(score), 4)},
        "attributes": {
            **attrs,
            "camera_id": [str(row.get("camera_id") or "")] if row.get("camera_id") else [],
            "site_id": [str(row.get("site_id") or "")] if row.get("site_id") else [],
        },
        "degraded": degraded,
        "memory_penalty": None,
        "actions": actions,
    }


def _decode_image(request: SearchRequest, settings) -> bytes:
    raw = str(request.image_base64 or "").strip()
    if raw.startswith("data:"):
        raw = raw.split(",", 1)[-1]
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RetrievalError("validation_failed", 400, "image_base64 is not valid base64") from exc
    limit_mb = int(getattr(settings, "retrieval_query_image_max_mb", 10))
    if not data or len(data) > limit_mb * 1024 * 1024:
        raise RetrievalError("validation_failed", 400, f"image must be 1 byte–{limit_mb} MB")
    try:
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(data)) as image:
            image.verify()
    except Exception as exc:  # noqa: BLE001 - 解码失败是客户端输入问题
        raise RetrievalError("unprocessable_media", 422, "image could not be decoded") from exc
    return data


def _query_vectors(db: Database, *, settings, embedder: Embedder, request: SearchRequest,
                   tenant_id: str, user_id: str) -> tuple[list[list[float]], dict]:
    if request.modality == "text":
        # 非对称检索：查询侧要用模型自己的 query prompt。SigLIP/stub 没有这个方法，
        # 回退到普通文本编码；EmbeddingGemma 2 必须走 embed_queries，否则明显掉点。
        encode_query = getattr(embedder, "embed_queries", None) or embedder.embed_texts
        return list(encode_query([request.text])), {"kind": "text"}
    if request.modality == "image":
        data = _decode_image(request, settings)
        tmp_root = settings.var_dir / "tmp"
        tmp_root.mkdir(parents=True, exist_ok=True)
        import tempfile

        with tempfile.TemporaryDirectory(prefix="qimg_", dir=str(tmp_root)) as tmp:
            path = Path(tmp) / "query.jpg"
            path.write_bytes(data)
            vectors = list(embedder.embed_images([path]))
        return vectors, {"kind": "image", "image_bytes": len(data)}
    video = platform_repo.get_video(db, tenant_id, request.asset_id, user_id)
    if not video:
        raise RetrievalError("not_found", 404, "video")
    rel = str(video.get("rel_path") or "")
    source = settings.var_dir / rel if rel else None
    if not source or not source.is_file():
        raise RetrievalError("retrieval_media_missing", 409, "query video file is not available")
    tmp_root = settings.var_dir / "tmp"
    tmp_root.mkdir(parents=True, exist_ok=True)
    import tempfile

    max_frames = int(getattr(settings, "retrieval_query_frames", 16))
    with tempfile.TemporaryDirectory(prefix="qvid_", dir=str(tmp_root)) as tmp:
        extracted = frames_mod.extract_frames(
            source, Path(tmp), duration_s=float(video.get("duration_s") or 0.0),
            max_frames=max_frames, width=320, cap_fps=2.0,
        )
        if not extracted:
            raise RetrievalError("unprocessable_media", 422, "query video has no decodable frames")
        vectors = list(embedder.embed_images([item[0] for item in extracted]))
        times = [round(float(item[1]), 3) for item in extracted]
    meta = {
        "kind": "video",
        "duration_s": float(video.get("duration_s") or 0.0),
        "sampled_frames": len(vectors),
        "query_times": times,
        # 2 fps 上限下，超过 max_frames/2 秒的视频必然被抽稀。
        "truncated": float(video.get("duration_s") or 0.0) > (max_frames / 2.0) + 0.5,
        "video_id": str(video.get("id") or ""),
        "video_name": str(video.get("name") or ""),
    }
    return vectors, meta


_LEGACY_VISUAL_LIMITS = {
    ("text", "weak"): 0.095,
    ("text", "strong"): 0.16,
    ("media", "weak"): 0.70,
    ("media", "strong"): 0.85,
}


def query_vectors(db: Database, *, settings, embedder: Embedder, request: SearchRequest,
                  tenant_id: str, user_id: str) -> tuple[list[list[float]], dict]:
    """空间视图复用同一条查询编码路径，保证点亮与检索同源。"""
    return _query_vectors(
        db, settings=settings, embedder=embedder, request=request,
        tenant_id=tenant_id, user_id=user_id,
    )


def _visual_limits(settings, embedder, modality: str) -> tuple[float, float]:
    """视觉阈值优先级：显式配置（>0）> 编码器 profile 校准值 > legacy 默认。

    不同模型的余弦分布差一个量级（SigLIP 文本→帧 0.1 左右，EmbeddingGemma 2 在 0.5 上下），
    沿用旧阈值会让新模型每次查询都返回整库。校准值跟着 profile 走，换型即换阈值。
    """
    kind = "text" if modality == "text" else "media"
    weak_name = "retrieval_visual_text_weak" if kind == "text" else "retrieval_visual_query_weak"
    strong_name = "retrieval_visual_text_strong" if kind == "text" else "retrieval_visual_query_strong"
    configured_weak = float(getattr(settings, weak_name, 0.0) or 0.0)
    configured_strong = float(getattr(settings, strong_name, 0.0) or 0.0)
    table: dict = {}
    try:
        table = (embedder.profile() or {}).get("thresholds") or {}
    except Exception:  # noqa: BLE001 - profile 取不到时退回默认，不影响检索
        table = {}
    weak = (configured_weak or float(table.get(f"{kind}_weak") or 0.0)
            or _LEGACY_VISUAL_LIMITS[(kind, "weak")])
    strong = (configured_strong or float(table.get(f"{kind}_strong") or 0.0)
              or _LEGACY_VISUAL_LIMITS[(kind, "strong")])
    return weak, max(strong, weak)


def _visual_scored(db: Database, *, settings, embedder: Embedder, request: SearchRequest,
                   tenant_id: str, user_id: str, qvectors: list[list[float]],
                   weak: float) -> tuple[list[dict], int, int]:
    filters = request.filters.model_dump()
    filters["content_types"] = ["frame"]
    scan_limit = int(getattr(settings, "retrieval_visual_scan_limit", 20000))
    rows = repo.list_records(
        db, tenant_id=tenant_id, user_id=user_id, filters=filters, limit=scan_limit
    )
    vectors = repo.vectors_for_records(
        db, [int(row["id"]) for row in rows], profile_id=embedder.profile_id
    )
    scored: list[dict] = []
    below = 0
    for row in rows:
        vector = vectors.get(int(row["id"]))
        if not vector:
            continue
        best = -1.0
        best_index = 0
        for index, query_vector in enumerate(qvectors):
            value = cosine(query_vector, vector)
            if value > best:
                best = value
                best_index = index
        if best < weak:
            below += 1
            continue
        scored.append({
            "row": row,
            "score": max(0.0, best),
            "cosine": best,
            "query_index": best_index,
        })
    scored.sort(key=lambda item: (
        -item["score"], item["row"].get("t_start") or 0.0, int(item["row"]["id"])
    ))
    return scored, len(vectors), below


def _segments(scored: list[dict], *, limit: int) -> list[dict]:
    """同一视频内按 3s 窗口去重：一个动作只返回一个片段，保留最高分帧。"""
    by_video: dict[str, list[dict]] = defaultdict(list)
    for item in scored:
        video_id = str(item["row"].get("video_id") or "")
        if video_id:
            by_video[video_id].append(item)
    out: list[dict] = []
    for items in by_video.values():
        chosen: list[dict] = []
        for item in items:
            t = float(item["row"].get("t_start") or 0.0)
            if any(abs(t - float(old["row"].get("t_start") or 0.0)) < _SEGMENT_WINDOW_S
                   for old in chosen):
                continue
            chosen.append(item)
            if len(chosen) >= 3:
                break
        out.extend(chosen)
    out.sort(key=lambda item: (-item["score"], item["row"].get("t_start") or 0.0))
    return out[:limit]


def _visual_hit(item: dict, *, request: SearchRequest, query_meta: dict,
                settings, strong: float) -> dict:
    row = item["row"]
    start = row.get("t_start")
    end = row.get("t_end")
    # 片段窗 3s（前后各 1s）：命中帧相隔 3s 时片段首尾相接，不重叠。
    t_start = max(0.0, float(start) - 1.0) if isinstance(start, (int, float)) else None
    t_end = float(end) + 1.0 if isinstance(end, (int, float)) else None
    if t_start is not None and t_end is not None and t_end <= t_start:
        t_end = t_start + 2.0
    band = "strong" if item["cosine"] >= strong else "weak"
    attrs = _attrs(row)
    attrs["frame_count"] = [1]
    attrs["library"] = ["1"] if str(row.get("source_type") or "") == "ingest" else ["0"]
    if request.modality == "video" and query_meta.get("query_times"):
        index = int(item.get("query_index") or 0)
        times = query_meta["query_times"]
        attrs["matched_query_t"] = [times[min(index, len(times) - 1)]]
    snippet = _bilingual(
        f"命中片段 {_clock(t_start)}–{_clock(t_end)}" if t_start is not None else "命中该视频",
        f"Matched clip {_clock(t_start)}–{_clock(t_end)}" if t_start is not None else "Matched this video",
    )
    return _hit(
        row, score=item["score"], band=band, degraded=False, lang="",
        score_kind="clip_cosine_v1", basis=["omni"],
        space_scores={"omni": round(float(item["cosine"]), 4)},
        content_type="clip", t_start=t_start, t_end=t_end, snippet=snippet,
        allow_create_task=False,
    )



_CLIP_MERGE_GAP_S = 1.0
_CLIP_MIN_DURATION_S = 1.0


def _merge_adjacent_clips(hits: list[dict], *, gap_s: float = _CLIP_MERGE_GAP_S) -> list[dict]:
    """同一视频里相邻/重叠的片段合并成一条（学 VSS 的 clip 合并规则）。

    规则：
    - 只有 `content_type=clip` 且首尾时间有效的命中参与合并；
    - 间隔 ≤ `gap_s` 视为同一段动作，合并后取时间并集、分数取最大；
    - 合并后仍不足 `_CLIP_MIN_DURATION_S` 的补到 1s（不越过 0）；
    - 合并后的命中带 `merged_count` 与被并入的 `merged_windows`，便于前端展示"这一段包含 N 个命中"。
    """
    passthrough: list[dict] = []
    by_video: dict[str, list[dict]] = defaultdict(list)
    for hit in hits:
        start, end = hit.get("t_start"), hit.get("t_end")
        if hit.get("content_type") != "clip" or not isinstance(start, (int, float)) \
                or not isinstance(end, (int, float)) or end < start:
            passthrough.append(hit)
            continue
        by_video[str(hit.get("video_id") or "")].append(hit)

    merged: list[dict] = []
    for items in by_video.values():
        items.sort(key=lambda h: (float(h["t_start"]), float(h["t_end"])))
        current = dict(items[0])
        windows = [[float(current["t_start"]), float(current["t_end"])]]
        for nxt in items[1:]:
            start, end = float(nxt["t_start"]), float(nxt["t_end"])
            if start <= float(current["t_end"]) + gap_s:
                current["t_end"] = max(float(current["t_end"]), end)
                windows.append([start, end])
                if float(nxt.get("score") or 0.0) > float(current.get("score") or 0.0):
                    current["score"] = nxt["score"]
                    current["thumb_url"] = nxt.get("thumb_url") or current.get("thumb_url")
                continue
            merged.append(current)
            current = dict(nxt)
            windows = [[start, end]]
        merged.append(current)
        current["_windows"] = windows

    for hit in merged:
        windows = hit.pop("_windows", [[hit["t_start"], hit["t_end"]]])
        hit["merged_count"] = len(windows)
        hit["merged_windows"] = windows
        start, end = float(hit["t_start"]), float(hit["t_end"])
        if end - start < _CLIP_MIN_DURATION_S:
            end = start + _CLIP_MIN_DURATION_S
        hit["t_start"], hit["t_end"] = start, end
        minutes_from = int(start // 60)
        seconds_from = int(start % 60)
        minutes_to = int(end // 60)
        seconds_to = int(end % 60)
        zh = f"命中片段 {minutes_from:02d}:{seconds_from:02d}–{minutes_to:02d}:{seconds_to:02d}"
        en = f"Matched clip {minutes_from:02d}:{seconds_from:02d}–{minutes_to:02d}:{seconds_to:02d}"
        if hit["merged_count"] > 1:
            zh += f"（合并 {hit['merged_count']} 段）"
            en += f" ({hit['merged_count']} merged)"
        hit["snippet"] = _bilingual(zh, en)

    out = merged + passthrough
    out.sort(key=lambda h: (-float(h.get("score") or 0.0), h.get("t_start") or 0.0))
    return out


def _video_groups(hits: list[dict], *, limit: int = 12) -> list[dict]:
    groups: dict[str, dict] = {}
    for hit in hits:
        # 只有视觉片段才聚合为「视频级命中」；报告章节/事件命中的 title 是章节名，
        # 直接当视频卡会显示成「六、人工复核建议」这种伪视频。
        if hit.get("content_type") != "clip":
            continue
        video_id = str(hit.get("video_id") or "")
        if not video_id:
            continue
        current = groups.get(video_id)
        if current is None:
            groups[video_id] = {
                "video_id": video_id,
                "name": hit["title"],
                "task_id": hit.get("task_id"),
                "thumb_url": hit.get("thumb_url"),
                "score": hit["score"],
                "score_kind": hit["score_kind"],
                "best_t_start": hit.get("t_start"),
                "best_t_end": hit.get("t_end"),
                "hit_count": 1,
                "library": bool((hit.get("attributes") or {}).get("library") == ["1"]),
            }
        else:
            current["hit_count"] += 1
            if hit["score"] > current["score"]:
                current.update({
                    "score": hit["score"],
                    "best_t_start": hit.get("t_start"),
                    "best_t_end": hit.get("t_end"),
                    "thumb_url": hit.get("thumb_url"),
                    "name": hit["title"],
                })
    out = sorted(groups.values(), key=lambda item: -float(item["score"]))
    return out[:limit]


def _library_label_hits(db: Database, *, request: SearchRequest, settings,
                        tenant_id: str, user_id: str, filters: dict) -> list[dict]:
    """库视频的场景标签也走词法：帧记录本身只进视觉空间，但标签值得被「火车站」这类词命中。"""
    if not request.text.strip():
        return []
    requested = [v for v in (filters.get("content_types") or []) if v in _ALLOWED_CONTENT_TYPES]
    if requested and not any(v in ("frame", "clip", "video") for v in requested):
        return []
    source_types = list(filters.get("source_types") or [])
    if source_types and "ingest" not in source_types:
        return []
    label_filters = dict(filters)
    label_filters["content_types"] = ["frame"]
    label_filters["source_types"] = ["ingest"]
    rows = repo.list_records(db, tenant_id=tenant_id, user_id=user_id, filters=label_filters)
    best: dict[str, tuple[float, dict]] = {}
    for row in rows:
        video_id = str(row.get("video_id") or "")
        if not video_id:
            continue
        score = score_document(
            request.text,
            title_zh=str(row.get("title_zh") or ""),
            title_en=str(row.get("title_en") or ""),
            snippet_zh=str(row.get("snippet_zh") or ""),
            snippet_en=str(row.get("snippet_en") or ""),
            text_norm=str(row.get("text_norm") or ""),
        )
        current = best.get(video_id)
        if score > 0 and (current is None or score > current[0]):
            best[video_id] = (score, row)
    weak = float(getattr(settings, "retrieval_weak_threshold", 0.30))
    strong = float(getattr(settings, "retrieval_strong_threshold", 0.62))
    out: list[dict] = []
    for score, row in best.values():
        if score < weak:
            continue
        end = row.get("t_end")
        out.append(_hit(
            row, score=score, band="strong" if score >= strong else "weak",
            degraded=False, lang="", score_kind="lexical_label_v1",
            content_type="clip", t_start=0.0,
            t_end=float(end) if isinstance(end, (int, float)) else 3.0,
            snippet=_bilingual("库视频命中", "Library video match"),
        ))
    return out


def _lexical_search(db: Database, *, request: SearchRequest, settings,
                    tenant_id: str, user_id: str) -> tuple[list[dict], int, int]:
    filters = request.filters.model_dump()
    requested = [value for value in (filters.get("content_types") or []) if value in _ALLOWED_CONTENT_TYPES]
    if request.targets and not requested:
        requested = list(request.targets)
    lexical_types = [value for value in requested if value in _LEXICAL_TYPES]
    hits: list[dict] = []
    scanned = kept = 0
    weak = float(getattr(settings, "retrieval_weak_threshold", 0.30))
    strong = float(getattr(settings, "retrieval_strong_threshold", 0.62))
    if not requested or lexical_types:
        filters["content_types"] = lexical_types or list(_LEXICAL_TYPES)
        rows = repo.list_records(db, tenant_id=tenant_id, user_id=user_id, filters=filters)
        scored: list[tuple[float, dict]] = []
        for row in rows:
            score = score_document(
                request.text,
                title_zh=str(row.get("title_zh") or ""),
                title_en=str(row.get("title_en") or ""),
                snippet_zh=str(row.get("snippet_zh") or ""),
                snippet_en=str(row.get("snippet_en") or ""),
                text_norm=str(row.get("text_norm") or ""),
            )
            if score > 0:
                scored.append((score, row))
        scored.sort(key=lambda item: (-item[0], item[1].get("t_start") or 0.0, int(item[1]["id"])))
        kept_rows = [
            (score, row, "strong" if score >= strong else "weak")
            for score, row in scored if score >= weak
        ]
        hits = [
            _hit(row, score=score, band=band, degraded=False, lang="")
            for score, row, band in kept_rows
        ]
        scanned += len(scored)
        kept += len(kept_rows)
    label_hits = _library_label_hits(
        db, request=request, settings=settings,
        tenant_id=tenant_id, user_id=user_id, filters=request.filters.model_dump(),
    )
    hits.extend(label_hits)
    return hits, scanned + len(label_hits), kept + len(label_hits)


def _fuse(visual_hits: list[dict], lexical_hits: list[dict]) -> list[dict]:
    """RRF 融合两条不可比较的通道；保留各通道原分在 `space_scores`。"""
    visual_rank = {_hit_key(hit): rank for rank, hit in enumerate(visual_hits, start=1)}
    lexical_rank = {_hit_key(hit): rank for rank, hit in enumerate(lexical_hits, start=1)}
    fused: list[tuple[float, dict]] = []
    for key in set(visual_rank) | set(lexical_rank):
        visual = next((hit for hit in visual_hits if _hit_key(hit) == key), None)
        lexical = next((hit for hit in lexical_hits if _hit_key(hit) == key), None)
        score = 0.0
        if key in visual_rank:
            score += 1.0 / (_RRF_K + visual_rank[key])
        if key in lexical_rank:
            score += 1.0 / (_RRF_K + lexical_rank[key])
        base = dict(visual or lexical or {})
        scores: dict[str, float] = {}
        basis: list[str] = []
        if visual:
            scores.update(visual.get("space_scores") or {})
            basis.append("omni")
        if lexical:
            scores.update(lexical.get("space_scores") or {})
            basis.append("lexical")
        base["score_kind"] = "rrf_fused_v2"
        base["basis"] = basis
        base["space_scores"] = scores
        base["band"] = "strong" if (visual and lexical) or (base.get("band") == "strong") else "weak"
        if visual is None:
            base["degraded"] = False
        if lexical is not None:
            # 标签命中比视觉近邻更可信：只给 5% 的先验，避免视觉 top-1 与精确标签同分并列。
            score *= 1.05
        fused.append((score, base))
    # 同分时优先词法/标签命中：场景标签是人工可读的真值，视觉近邻只是相似。
    fused.sort(key=lambda item: (
        -item[0],
        0 if "lexical" in (item[1].get("space_scores") or {}) else 1,
    ))
    top = max((score for score, _ in fused), default=0.0)
    out: list[dict] = []
    for score, hit in fused:
        hit["score"] = round(score / top, 4) if top > 0 else 0.0
        out.append(hit)
    return out


def _hit_key(hit: dict) -> tuple:
    return (
        str(hit.get("content_type") or ""),
        hit.get("record_id"),
        round(float(hit.get("t_start") or 0.0), 3),
        str(hit.get("task_id") or ""),
    )


def _wants_visual(request: SearchRequest, embedder: Embedder) -> bool:
    if not _semantic(embedder) or not supports_images(embedder):
        return False
    if request.modality in ("image", "video"):
        return True
    targets = list(request.targets or []) + list(request.filters.content_types or [])
    if targets:
        return any(value in _VISUAL_TYPES for value in targets)
    return True


def _wants_lexical(request: SearchRequest) -> bool:
    if request.modality != "text":
        return False
    targets = list(request.targets or []) + list(request.filters.content_types or [])
    if targets:
        return any(value in _LEXICAL_TYPES for value in targets)
    return True


def search(db: Database, *, settings, tenant_id: str, user_id: str, lang: str,
           request: SearchRequest, embedder: Embedder | None = None,
           query_vectors: tuple[list[list[float]], dict] | None = None) -> dict:
    if not getattr(settings, "retrieval_enabled", True):
        raise RetrievalError("search_unavailable", 503, "retrieval is disabled")
    embedder = embedder or get_embedder(settings)
    _validate(request, db, tenant_id=tenant_id, user_id=user_id, settings=settings,
              embedder=embedder)

    started = time.perf_counter()
    # 过滤透传（055 FR-027）：camera_ids/site_ids 随 model_dump() 进入
    # repo.list_records 的 key→column 映射；词法（_lexical_search）、视觉
    # （_visual_scored）与库标签（_library_label_hits）三条召回路径同源收窄。
    filters = request.filters.model_dump()
    if request.targets and not filters.get("content_types"):
        filters["content_types"] = list(request.targets)

    visual_hits: list[dict] = []
    lexical_hits: list[dict] = []
    visual_candidates = 0
    visual_below = 0
    lexical_candidates = 0
    query_meta: dict = {"kind": request.modality}
    top_k = min(request.top_k, int(getattr(settings, "retrieval_top_k_max", 100)))

    if _wants_visual(request, embedder):
        weak, strong = _visual_limits(settings, embedder, request.modality)
        if query_vectors is not None:
            # 空间视图已经为同一条请求编码过：复用同一份向量，避免视频查询抽帧两次。
            qvectors, query_meta = query_vectors
        else:
            qvectors, query_meta = _query_vectors(
                db, settings=settings, embedder=embedder, request=request,
                tenant_id=tenant_id, user_id=user_id,
            )
        scored, visual_candidates, visual_below = _visual_scored(
            db, settings=settings, embedder=embedder, request=request,
            tenant_id=tenant_id, user_id=user_id, qvectors=qvectors, weak=weak,
        )
        segments = _segments(scored, limit=top_k)
        visual_hits = [
            _visual_hit(item, request=request, query_meta=query_meta,
                        settings=settings, strong=strong)
            for item in segments
        ]

    if _wants_lexical(request):
        lexical_hits, lexical_candidates, _kept = _lexical_search(
            db, request=request, settings=settings, tenant_id=tenant_id, user_id=user_id
        )
        if not _semantic(embedder):
            # 词法命中必须和响应级 degraded 一致：stub 不是语义检索。
            for hit in lexical_hits:
                hit["degraded"] = True

    if visual_hits and lexical_hits:
        hits = _fuse(visual_hits, lexical_hits)
    elif visual_hits:
        hits = visual_hits
    else:
        hits = lexical_hits

    # 相邻片段合并：同一动作在检索里被切成多条时，返回一条带时间窗的结果
    # （学 VSS：同 object/sensor 相邻结果自动合并、过短片段补齐）。
    hits = _merge_adjacent_clips(hits)

    offset = _decode_cursor(request.cursor, request)
    page = hits[offset:offset + top_k]
    next_cursor = _encode_cursor(offset + top_k, request) if offset + top_k < len(hits) else None

    semantic = _semantic(embedder)
    degraded = not semantic
    if hits:
        no_hit_reason = None
    elif visual_candidates + lexical_candidates > 0 or visual_below:
        no_hit_reason = "all_below_threshold"
    elif any(filters.get(key) for key in (
        "task_ids", "video_ids", "scenario_packs", "content_types", "source_types", "attributes",
        # 055 FR-027：camera/site 过滤排空时同样如实归因 filters_excluded_all，
        # 不能写成 no_match（未命中≠不存在，宪法 V）。
        "camera_ids", "site_ids",
    )):
        no_hit_reason = "filters_excluded_all"
    else:
        no_hit_reason = "no_match"

    took_ms = (time.perf_counter() - started) * 1000.0
    query_id = repo.new_query_id()
    freshness = repo.freshness(db, tenant_id)
    omni_reason = None if semantic else str(
        getattr(embedder, "reason", "") or "stub_embedder_not_semantic"
    )
    response = {
        "query_id": query_id,
        "hits": page,
        "groups": _video_groups(hits) if _wants_visual(request, embedder) else [],
        "spaces": [
            {
                "space": "omni",
                "status": "ok" if semantic else "degraded",
                "reason": omni_reason,
                "took_ms": int(took_ms) if _wants_visual(request, embedder) else 0,
                "candidates": visual_candidates,
            },
            {
                "space": "lexical",
                "status": "ok",
                "reason": None,
                "took_ms": int(took_ms) if _wants_lexical(request) else 0,
                "candidates": lexical_candidates,
            },
            {
                "space": "attribute",
                "status": "ok",
                "reason": None,
                "took_ms": 0,
                "candidates": visual_candidates + lexical_candidates,
            },
        ],
        "degraded": degraded,
        "freshness": freshness,
        "no_hit_reason": no_hit_reason,
        "suggestions": [] if hits else _suggestions(lang, no_hit_reason, request.modality),
        "next_cursor": next_cursor,
    }
    if request.modality == "video":
        response["layers"] = [
            {"layer": "frames", "status": "ok", "reason": None, "hits": len(visual_hits)},
            {"layer": "native_video", "status": "unavailable",
             "reason": "native_video_encoder_not_loaded", "hits": 0},
            {"layer": "event", "status": "skipped", "reason": "video_query_uses_visual_frames", "hits": 0},
        ]
        response["query_truncation"] = {
            "duration_s": float(query_meta.get("duration_s") or 0.0),
            "decoded_frames": int(query_meta.get("sampled_frames") or 0),
            "sampled_frames": int(query_meta.get("sampled_frames") or 0),
            "strategy": "uniform",
            "truncated": bool(query_meta.get("truncated")),
            "frame_batch_size": 8,
        }
    try:
        repo.write_search_audit(
            db, query_id=query_id, tenant_id=tenant_id, user_id=user_id,
            modality=request.modality,
            query_len=len(request.text) if request.modality == "text" else len(request.image_base64 or ""),
            filters=filters, hits=len(page), took_ms=took_ms,
            degraded=degraded, degraded_reason=omni_reason or "",
        )
    except Exception:  # noqa: BLE001 - 审计写失败不应把检索结果变成 500
        pass
    return response
