"""Closed-set detection projection with honest track/entity count semantics.

The detector owns per-frame candidates and :mod:`track` owns tracklets.  This module
never turns repeated detections into unique entities and never interprets a free-form
referring expression as a COCO class.  ``target`` is only an exact closed-class filter;
other references return an explicit capability gap while preserving candidate labels.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

from ...smallmodel.detector import COCO_NAMES
from . import track as track_tool

METHOD = "yolox_s_coco_640"
CLOSED_CLASSES: tuple[str, ...] = COCO_NAMES
_DEDUPE_POLICY = "tracklets_are_candidates_until_explicit_dedupe.v1"
_FRAGMENTATION_POLICY = "breaks_and_id_switches_do_not_merge.v1"


def _unavailable(code: str, zh: str, en: str, *, target: str = "") -> dict[str, Any]:
    semantics = {
        "detection_count": None,
        "unique_track_count": None,
        "candidate_entity_count": None,
        "unique_entity_count": None,
        "entity_count": None,
        "detections_are_not_entities": True,
    }
    return {
        "available": False,
        "error": code,
        "reason_code": code,
        "reason": zh,
        "reason_en": en,
        "method": METHOD,
        "detections": [],
        "tracks": [],
        "track_breaks": [],
        "breaks": [],
        "counts": {},
        "types": {},
        **semantics,
        "count_semantics": semantics,
        "target": {
            "request": target,
            "status": "unfiltered" if not target else "unresolved",
            "open_referring_resolved": False,
        },
    }


def _target_filter(target: Any, labels: Sequence[str]) -> dict[str, Any]:
    request = str(target or "").strip()
    if not request:
        return {"request": "", "status": "unfiltered", "open_referring_resolved": False}
    if request in CLOSED_CLASSES:
        return {
            "request": request,
            "status": "closed_class_filter",
            "class_name": request,
            "open_referring_resolved": False,
        }
    return {
        "request": request,
        "status": "unresolved",
        "open_referring_resolved": False,
        "candidate_labels": sorted(set(labels)),
        "capability_gap": {
            "code": "referring_expression_unavailable",
            "zh": "当前只有闭集类别检测；开放指称需要真实 referring-expression Provider",
            "en": "only closed-class detection is configured; open reference needs a referring-expression provider",
        },
    }


def summarize_detections(
    detections: Sequence[Mapping[str, Any]],
    tracks: Sequence[Mapping[str, Any]],
    *,
    target: Any = None,
) -> dict[str, Any]:
    """Separate detections, real tracklets, candidates and unconfirmed entities."""
    all_rows = [dict(row) for row in detections]
    labels = sorted({str(row.get("label") or "") for row in all_rows if row.get("label")})
    target_info = _target_filter(target, labels)
    unresolved = target_info["status"] == "unresolved"
    class_name = target_info.get("class_name")
    rows = [row for row in all_rows if not class_name or row.get("label") == class_name]
    selected_tracks = [
        dict(track) for track in tracks
        if not class_name or track.get("class_name") == class_name
    ]
    if unresolved:
        rows = []
        selected_tracks = []

    counts: dict[str, int] = {}
    types: dict[str, dict[str, Any]] = {}
    for row in rows:
        label = str(row.get("label") or "object")
        counts[label] = counts.get(label, 0) + 1
        bucket = types.setdefault(label, {
            "detection_count": 0,
            "unique_track_count": 0,
            "candidate_entity_count": 0,
            "unique_entity_count": None,
        })
        bucket["detection_count"] += 1
    for track in selected_tracks:
        label = str(track.get("class_name") or "object")
        bucket = types.setdefault(label, {
            "detection_count": 0,
            "unique_track_count": 0,
            "candidate_entity_count": 0,
            "unique_entity_count": None,
        })
        bucket["unique_track_count"] += 1
        bucket["candidate_entity_count"] += 1

    detection_count = None if unresolved else len(rows)
    track_count = None if unresolved else len(selected_tracks)
    candidate_count = None if unresolved else len(selected_tracks)
    semantics = {
        "detection_count": detection_count,
        "unique_track_count": track_count,
        "candidate_entity_count": candidate_count,
        "unique_entity_count": None,
        "entity_count": None,
        "dedupe_policy": _DEDUPE_POLICY,
        "fragmentation_policy": _FRAGMENTATION_POLICY,
        "detections_are_not_entities": True,
    }
    return {
        **semantics,
        "count_semantics": semantics,
        "counts": counts,
        "types": types,
        "detections": rows,
        "tracks": selected_tracks,
        "candidate_entities": [{
            "candidate_entity_id": track.get("candidate_entity_id")
                                   or f"ent_candidate_{track.get('track_id')}",
            "track_id": track.get("track_id"),
            "class_name": track.get("class_name"),
            "identity_claim_prohibited": True,
        } for track in selected_tracks],
        "candidate_detections": all_rows if unresolved else [],
        "unfiltered_detection_count": len(all_rows),
        "candidate_labels": labels,
        "target": target_info,
        "capability_gap": target_info.get("capability_gap"),
    }


def detect_window(
    frames: Any,
    *,
    detections: Sequence[Sequence[Any]] | None = None,
    detector: Callable[[Any, float, int], Sequence[Any]] | None = None,
    span: Mapping[str, float] | Sequence[float] | None = None,
    fps: float = 25.0,
    target: Any = None,
    tracker: Any = None,
    finish: bool = True,
    detector_method: str = METHOD,
    **track_kwargs: Any,
) -> dict[str, Any]:
    """Run/reuse detection plus MOT and return an auditable, class-filtered projection."""
    try:
        frame_list = list(frames or [])
    except TypeError:
        frame_list = []
    if not frame_list:
        return _unavailable(
            "no_frames", "没有可检测的帧", "no frames are available for detection",
            target=str(target or ""),
        )
    if detections is None and detector is None:
        return _unavailable(
            "detector_unavailable",
            "未配置真实检测器；无法取得检测、tracklet 或实体计数",
            "no real detector is configured; detection, tracklet and entity counts are unavailable",
            target=str(target or ""),
        )
    tracked = track_tool.track_window(
        frame_list,
        detections=detections,
        detector=detector,
        span=span,
        fps=fps,
        tracker=tracker,
        finish=finish,
        **track_kwargs,
    )
    if not tracked.get("available"):
        error = "detector_unavailable" if tracked.get("reason_code") == "no_detector" else str(
            tracked.get("reason_code") or "detection_unavailable",
        )
        return {
            **tracked,
            "available": False,
            "error": error,
            "reason_code": error,
        }
    summary = summarize_detections(
        tracked.get("detections") or [], tracked.get("tracks") or [], target=target,
    )
    note_zh = (
        "仅作当前窗稀疏轴对齐检测与轨迹候选（window_boxes 为本窗框，boxes 含跨窗累积历史）；"
        "翻车/侧翻/浓烟遮挡或远距行人常出现漏检、多车粘连成单一框或长宽比变化不显著，"
        "检测漏框或未翻转绝不否定高密度视觉帧中清晰可见的碰撞或侧翻。"
    )
    note_en = (
        "Sparse axis-aligned detections and candidate tracklets only (window_boxes = this window; "
        "boxes = cumulative session track); overturned, colliding, smoke-obscured cars or small "
        "pedestrians frequently drop/merge boxes without aspect-ratio flips and never disconfirm "
        "clear collisions or rollovers observed in dense_frames."
    )
    if summary["capability_gap"]:
        note_zh = "目标超出闭集类别；未解析开放指称，候选类别仍保留供后续 Provider 使用"
        note_en = "the target exceeds closed classes; open reference is unresolved and candidate labels are preserved"
    return {
        **tracked,
        **summary,
        "available": True,
        "method": str(detector_method or METHOD),
        "tracking_method": tracked.get("method"),
        "closed_set_classes": list(CLOSED_CLASSES),
        "open_vocabulary_available": False,
        "note": note_zh,
        "note_en": note_en,
    }


__all__ = [
    "CLOSED_CLASSES",
    "METHOD",
    "detect_window",
    "summarize_detections",
]
