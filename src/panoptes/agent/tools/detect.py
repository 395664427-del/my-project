"""Closed-set detection projection with honest track/entity count semantics.

The detector owns per-frame candidates and :mod:`track` owns tracklets.  This module
never turns repeated detections into unique entities and never interprets a free-form
referring expression as a COCO class.  ``target`` is only an exact closed-class filter;
other references return an explicit capability gap while preserving candidate labels.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Mapping, Sequence

from ...smallmodel.detector import COCO_NAMES
from . import track as track_tool

METHOD = "yolox_s_coco_640"
CLOSED_CLASSES: tuple[str, ...] = COCO_NAMES
_DEDUPE_POLICY = "tracklets_are_candidates_until_explicit_dedupe.v1"
_FRAGMENTATION_POLICY = "breaks_and_id_switches_do_not_merge.v1"
SD_FULL_FRAME_MAX_WIDTH_PX = 720


def enforce_slicing_policy(
    frame_size: tuple[int, int],
    *,
    requested_grid: int = 1,
    roi: Any = None,
) -> dict[str, Any]:
    """059 T016：遵循 station_congestion 实证红线，标清源 (width<=720) 禁止整帧盲目 6×6 切片。"""
    w = max(0, int(frame_size[0] or 0))
    grid = max(1, int(requested_grid or 1))
    has_roi = roi is not None
    if grid >= 6 and w <= SD_FULL_FRAME_MAX_WIDTH_PX and not has_roi:
        return {
            "allowed": False,
            "applied_grid": 1,
            "requested_grid": grid,
            "policy_code": "sd_full_frame_6x6_prohibited",
            "reason_zh": f"视频宽 {w}px <= {SD_FULL_FRAME_MAX_WIDTH_PX}px（标清源），禁止整帧 6×6 切片以防误检倍增，已退回全帧单窗检测。",
            "reason_en": f"Frame width {w}px <= {SD_FULL_FRAME_MAX_WIDTH_PX}px (SD); full-frame 6x6 slicing is prohibited and reverted to un-sliced frame detection.",
        }
    return {
        "allowed": True,
        "applied_grid": grid,
        "requested_grid": grid,
        "policy_code": "ok",
    }


def _with_dual_bbox_coords(box: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize a detection/track box dict to always expose both `bbox_xyxy` and `bbox_xywh`."""
    out = dict(box)
    if all(k in out for k in ("x1", "y1", "x2", "y2")):
        x1, y1, x2, y2 = float(out["x1"]), float(out["y1"]), float(out["x2"]), float(out["y2"])
    elif isinstance(out.get("bbox_xyxy"), (list, tuple)) and len(out["bbox_xyxy"]) == 4:
        x1, y1, x2, y2 = (float(v) for v in out["bbox_xyxy"])
    elif isinstance(out.get("bbox"), (list, tuple)) and len(out["bbox"]) == 4:
        x1, y1, x2, y2 = (float(v) for v in out["bbox"])
    elif isinstance(out.get("bbox_xywh"), (list, tuple)) and len(out["bbox_xywh"]) == 4:
        x, y, bw, bh = (float(v) for v in out["bbox_xywh"])
        x1, y1, x2, y2 = x, y, x + bw, y + bh
    else:
        return out
    bw = max(0.0, round(x2 - x1, 2))
    bh = max(0.0, round(y2 - y1, 2))
    out["bbox_xyxy"] = [round(x1, 2), round(y1, 2), round(x2, 2), round(y2, 2)]
    out["bbox_xywh"] = [round(x1, 2), round(y1, 2), bw, bh]
    return out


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
    all_rows = [_with_dual_bbox_coords(row) for row in detections]
    labels = sorted({str(row.get("label") or "") for row in all_rows if row.get("label")})
    target_info = _target_filter(target, labels)
    unresolved = target_info["status"] == "unresolved"
    class_name = target_info.get("class_name")
    rows = [row for row in all_rows if not class_name or row.get("label") == class_name]
    selected_tracks = []
    for track in tracks:
        if class_name and track.get("class_name") != class_name:
            continue
        t_copy = dict(track)
        for box_key in ("window_boxes", "boxes"):
            if isinstance(t_copy.get(box_key), list):
                t_copy[box_key] = [
                    _with_dual_bbox_coords(b) if isinstance(b, Mapping) else b
                    for b in t_copy[box_key]
                ]
        selected_tracks.append(t_copy)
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


def _infer_frame_size(frames: Sequence[Any]) -> tuple[int, int]:
    """Infer ``(width, height)`` from decoded frames; fallback to 1280x720."""
    for frame in frames:
        shape = getattr(frame, "shape", None)
        if shape is not None and len(shape) >= 2:
            h, w = int(shape[0] or 0), int(shape[1] or 0)
            if w > 0 and h > 0:
                return w, h
    return 1280, 720


def _median(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def _is_ego_hood_track(
    track: Mapping[str, Any],
    *,
    frame_w: int,
    frame_h: int,
) -> bool:
    """Detect static wide camera-hood false car boxes along the lower border."""
    cls_name = str(track.get("class_name") or "").lower()
    if cls_name not in {"car", "truck", "bus", "vehicle"}:
        return False
    boxes = [b for b in (track.get("window_boxes") or track.get("boxes") or ()) if isinstance(b, Mapping)]
    if not boxes or frame_w <= 0 or frame_h <= 0:
        return False
    widths = [max(0.0, float(b.get("x2", 0.0)) - float(b.get("x1", 0.0))) for b in boxes]
    y1s = [float(b.get("y1", 0.0)) for b in boxes]
    return _median(widths) >= 0.62 * frame_w and _median(y1s) >= 0.70 * frame_h


def _signed_box_gap(a: Mapping[str, Any], b: Mapping[str, Any]) -> tuple[float, bool]:
    """Return signed 2D box gap (negative = overlap depth) and whether boxes overlap."""
    ax1, ay1, ax2, ay2 = float(a["x1"]), float(a["y1"]), float(a["x2"]), float(a["y2"])
    bx1, by1, bx2, by2 = float(b["x1"]), float(b["y1"]), float(b["x2"]), float(b["y2"])
    ox = min(ax2, bx2) - max(ax1, bx1)
    oy = min(ay2, by2) - max(ay1, by1)
    if ox > 0.0 and oy > 0.0:
        return -float(min(ox, oy)), True
    gx = max(0.0, -ox)
    gy = max(0.0, -oy)
    return float(math.hypot(gx, gy)), False


def _aligned_box_pairs(
    track_a: Mapping[str, Any],
    track_b: Mapping[str, Any],
) -> list[tuple[float, Mapping[str, Any], Mapping[str, Any]]]:
    """Align two tracklets on shared frame indices (or nearest timestamp within 0.15s)."""
    boxes_a = [b for b in (track_a.get("window_boxes") or track_a.get("boxes") or ()) if isinstance(b, Mapping)]
    boxes_b = [b for b in (track_b.get("window_boxes") or track_b.get("boxes") or ()) if isinstance(b, Mapping)]
    if not boxes_a or not boxes_b:
        return []
    by_idx_b = {
        int(b["frame_index"]): b
        for b in boxes_b
        if b.get("frame_index") is not None
    }
    aligned: list[tuple[float, Mapping[str, Any], Mapping[str, Any]]] = []
    for ba in boxes_a:
        fidx = ba.get("frame_index")
        bb = by_idx_b.get(int(fidx)) if fidx is not None else None
        if bb is None and ba.get("t") is not None:
            ta = float(ba["t"])
            best = min(
                (item for item in boxes_b if item.get("t") is not None),
                key=lambda item: abs(float(item["t"]) - ta),
                default=None,
            )
            if best is not None and abs(float(best["t"]) - ta) <= 0.15:
                bb = best
        if bb is not None:
            t_val = float(ba.get("t") if ba.get("t") is not None else (bb.get("t") or 0.0))
            aligned.append((t_val, ba, bb))
    aligned.sort(key=lambda row: row[0])
    return aligned


def _post_close_stationary(
    rows: Sequence[tuple[float, float, bool, Mapping[str, Any], Mapping[str, Any]]],
    start_idx: int,
) -> bool:
    """Return True if both tracks remain nearly stationary across frames after contact."""
    tail = rows[start_idx:]
    if len(tail) < 2:
        return False

    def _max_shift(pick: int) -> float:
        boxes = [row[pick] for row in tail]
        cxs = [0.5 * (float(b["x1"]) + float(b["x2"])) for b in boxes]
        cys = [0.5 * (float(b["y1"]) + float(b["y2"])) for b in boxes]
        dims = [
            max(16.0, min(float(b["x2"]) - float(b["x1"]), float(b["y2"]) - float(b["y1"])))
            for b in boxes
        ]
        shift = math.hypot(max(cxs) - min(cxs), max(cys) - min(cys))
        return shift / max(16.0, _median(dims))

    return max(_max_shift(3), _max_shift(4)) <= 0.30


def _contact_roi_xyxy(
    rows: Sequence[tuple[float, float, bool, Mapping[str, Any], Mapping[str, Any]]],
    *,
    close_idx: int,
    min_idx: int,
    frame_w: int,
    frame_h: int,
) -> list[int]:
    """Compute a tight pixel xyxy ROI centered on the facing contact seam at peak convergence."""
    row = rows[max(0, min(len(rows) - 1, min_idx))]
    ba, bb = row[3], row[4]
    ax1, ay1, ax2, ay2 = float(ba["x1"]), float(ba["y1"]), float(ba["x2"]), float(ba["y2"])
    bx1, by1, bx2, by2 = float(bb["x1"]), float(bb["y1"]), float(bb["x2"]), float(bb["y2"])

    ux1, uy1 = min(ax1, bx1), min(ay1, by1)
    ux2, uy2 = max(ax2, bx2), max(ay2, by2)
    union_w = max(40.0, ux2 - ux1)
    union_h = max(40.0, uy2 - uy1)

    if union_w <= 460.0 and union_h <= 380.0:
        pad_x = max(24.0, union_w * 0.08)
        pad_y = max(24.0, union_h * 0.12)
        return [
            max(0, int(round(ux1 - pad_x))),
            max(0, int(round(uy1 - pad_y))),
            min(frame_w, int(round(ux2 + pad_x))),
            min(frame_h, int(round(uy2 + pad_y))),
        ]

    # When large foreground boxes span >460px across the frame, crop tightly around
    # the closest/overlapping facing boundaries + ground tire plane so zoom magnifies
    # the actual bumper/fender/wheel seam instead of distant background scenery.
    sx1, sx2 = max(ax1, bx1), min(ax2, bx2)
    scx = 0.5 * (sx1 + sx2) if sx1 <= sx2 else 0.5 * (min(ax2, bx2) + max(ax1, bx1))
    half_w = min(210.0, max(150.0, 0.24 * union_w))
    x1 = scx - half_w
    x2 = scx + half_w

    if union_h <= 380.0:
        y1 = uy1 - max(18.0, union_h * 0.12)
        y2 = uy2 + max(16.0, union_h * 0.08)
    else:
        sy1, sy2 = max(ay1, by1), min(ay2, by2)
        scy = 0.5 * (sy1 + sy2) if sy1 <= sy2 else 0.5 * (min(ay2, by2) + max(ay1, by1))
        half_h = min(210.0, max(150.0, 0.45 * union_h))
        y1 = min(uy2 - 2.0 * half_h, scy - half_h)
        y2 = max(uy2 + 12.0, scy + half_h)

    return [
        max(0, int(round(x1))),
        max(0, int(round(y1))),
        min(frame_w, int(round(x2))),
        min(frame_h, int(round(y2))),
    ]


def analyze_track_pairs(
    tracks: Sequence[Mapping[str, Any]],
    *,
    frame_size: tuple[int, int] = (1280, 720),
    span: Mapping[str, float] | Sequence[float] | None = None,
) -> dict[str, Any]:
    """Identify zero-token converging/overlapping tracklet pairs and suggested zoom ROIs."""
    frame_w, frame_h = max(1, int(frame_size[0])), max(1, int(frame_size[1]))
    span_t0, span_t1 = 0.0, 0.0
    if isinstance(span, Mapping):
        span_t0 = float(span.get("t_start", 0.0) or 0.0)
        span_t1 = float(span.get("t_end", 0.0) or 0.0)
    elif isinstance(span, Sequence) and len(span) >= 2:
        span_t0, span_t1 = float(span[0] or 0.0), float(span[1] or 0.0)

    ego_hood_ids: list[Any] = []
    candidates: list[Mapping[str, Any]] = []
    for tr in tracks:
        if _is_ego_hood_track(tr, frame_w=frame_w, frame_h=frame_h):
            ego_hood_ids.append(tr.get("track_id"))
            continue
        boxes = tr.get("window_boxes") or tr.get("boxes") or ()
        if len(boxes) >= 2:
            candidates.append(tr)

    events: list[dict[str, Any]] = []
    for i, tr_a in enumerate(candidates):
        for tr_b in candidates[i + 1 :]:
            aligned = _aligned_box_pairs(tr_a, tr_b)
            if len(aligned) < 2:
                continue
            series: list[tuple[float, float, bool, Mapping[str, Any], Mapping[str, Any]]] = []
            for t_val, ba, bb in aligned:
                gap, overlapped = _signed_box_gap(ba, bb)
                series.append((t_val, gap, overlapped, ba, bb))
            min_idx = min(range(len(series)), key=lambda idx: series[idx][1])
            min_gap = series[min_idx][1]
            if min_gap > 28.0:
                continue
            close_idx = next((idx for idx, row in enumerate(series) if row[1] <= 28.0), min_idx)
            before_gaps = [row[1] for row in series[: close_idx + 1]]
            gap_before = max(before_gaps) if before_gaps else min_gap
            closing_delta = gap_before - min_gap
            stationary_after = _post_close_stationary(series, close_idx)
            close_frames = sum(1 for row in series if row[1] <= 28.0)
            ha = max(1.0, _median([float(row[3]["y2"]) - float(row[3]["y1"]) for row in series]))
            hb = max(1.0, _median([float(row[4]["y2"]) - float(row[4]["y1"]) for row in series]))
            height_ratio = max(ha, hb) / max(1.0, min(ha, hb))
            if not stationary_after and (height_ratio > 2.2 or min_gap > 0.0):
                continue
            qualifies = (
                (closing_delta >= 32.0 and height_ratio <= 2.4)
                or (series[min_idx][2] and gap_before >= 18.0 and height_ratio <= 2.2)
                or (min_gap <= 12.0 and stationary_after and close_frames >= 2)
            )
            if not qualifies:
                continue
            pre_idx = max(
                (idx for idx in range(close_idx) if series[idx][1] > 20.0),
                default=max(0, close_idx - 1),
            )
            t_pre = series[pre_idx][0]
            t_close = series[close_idx][0]
            t_min = series[min_idx][0]
            win_start = round(max(span_t0 if span_t1 > span_t0 else 0.0, min(t_pre - 0.8, t_close - 1.2)), 2)
            raw_end = max(t_close + 1.8, t_min + 1.0)
            win_end = round(min(span_t1, raw_end) if span_t1 > span_t0 else raw_end, 2)
            if win_end - win_start < 2.2:
                win_end = round(max(win_start + 2.5, span_t1 if span_t1 > win_start else win_start + 2.5), 2)
            roi_xyxy = _contact_roi_xyxy(
                series, close_idx=close_idx, min_idx=min_idx, frame_w=frame_w, frame_h=frame_h,
            )
            score = closing_delta + (40.0 if stationary_after else 0.0) + max(0.0, -min_gap * 0.5)
            events.append({
                "_score": score,
                "track_pair": [tr_a.get("track_id"), tr_b.get("track_id")],
                "labels": [str(tr_a.get("class_name") or ""), str(tr_b.get("class_name") or "")],
                "t_pre_close_s": round(t_pre, 3),
                "t_contact_s": round(t_close, 3),
                "t_min_gap_s": round(t_min, 3),
                "gap_before_px": round(gap_before, 1),
                "min_gap_px": round(min_gap, 1),
                "closing_delta_px": round(closing_delta, 1),
                "post_touch_stationary": stationary_after,
                "recommended_window": [win_start, win_end],
                "contact_roi_xyxy": roi_xyxy,
                "roi_coordinate_space": "pixel_xyxy",
                "note": "candidate_only_bbox_gap_never_confirms_impact",
            })

    events.sort(key=lambda item: float(item.get("_score", 0.0)), reverse=True)
    top_events = [{k: v for k, v in item.items() if k != "_score"} for item in events[:3]]
    summary_zh = ""
    summary_en = ""
    if top_events:
        ev = top_events[0]
        summary_zh = (
            f"候选交汇对 track {ev['track_pair'][0]}({ev['labels'][0]}) 与 track {ev['track_pair'][1]}({ev['labels'][1]})："
            f"{ev['t_pre_close_s']}–{ev['t_contact_s']}s 间隙由 {ev['gap_before_px']}px 降至 {ev['min_gap_px']}px"
            + (" 且后续共停" if ev["post_touch_stationary"] else "")
            + f"；请优先对窗口 {ev['recommended_window']} 传 roi={{'bbox': {ev['contact_roi_xyxy']}, 'coordinate_space': 'pixel_xyxy'}} "
              "与 max_frames=12 做交界区高清 zoom 核验同深度路面间隙是否归零。"
        )
        summary_en = (
            f"Candidate converging pair track {ev['track_pair'][0]}({ev['labels'][0]}) & track {ev['track_pair'][1]}({ev['labels'][1]}): "
            f"gap dropped from {ev['gap_before_px']}px to {ev['min_gap_px']}px across {ev['t_pre_close_s']}–{ev['t_contact_s']}s"
            + (" followed by co-standstill" if ev["post_touch_stationary"] else "")
            + f"; prioritize tight-seam zoom on {ev['recommended_window']} with roi={{'bbox': {ev['contact_roi_xyxy']}, 'coordinate_space': 'pixel_xyxy'}} "
              "and max_frames=12 to verify co-planar zero-gap contact."
        )
    return {
        "ego_hood_track_ids": ego_hood_ids,
        "pair_events": top_events,
        "pair_summary_zh": summary_zh,
        "pair_summary_en": summary_en,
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
    include_collision_pairs: bool = True,
    slice_grid: int = 1,
    roi: Any = None,
    open_referring_provider: Any = None,
    **track_kwargs: Any,
) -> dict[str, Any]:
    """Run/reuse detection plus MOT and return an auditable, dual-coordinate projection."""
    try:
        frame_list = list(frames or [])
    except TypeError:
        frame_list = []
    if not frame_list:
        return _unavailable(
            "no_frames", "没有可检测的帧", "no frames are available for detection",
            target=str(target or ""),
        )
    frame_size = _infer_frame_size(frame_list)
    slicing = enforce_slicing_policy(frame_size, requested_grid=slice_grid, roi=roi)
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
    open_vocab_resolved = False
    open_referring_out: dict[str, Any] | None = None
    if summary.get("capability_gap") and target and open_referring_provider is not None:
        if getattr(open_referring_provider, "available", False):
            framed_seq = [(float(i) / max(1.0, float(fps or 1.0)), f) for i, f in enumerate(frame_list)]
            open_referring_out = open_referring_provider.locate(
                frames=framed_seq,
                query_mode="text_phrase",
                text_query=str(target),
            )
            if open_referring_out.get("open_referring_resolved"):
                open_vocab_resolved = True
                raw_open = [_with_dual_bbox_coords(item) for item in (open_referring_out.get("raw_candidates") or ())]
                summary["detections"] = raw_open
                summary["capability_gap"] = None
                summary["target"] = {
                    "request": str(target),
                    "status": open_referring_out.get("status", "matched"),
                    "open_referring_resolved": True,
                    "provider_identity": open_referring_out.get("provider_identity"),
                }
    if include_collision_pairs:
        pair_info = analyze_track_pairs(
            summary.get("tracks") or (),
            frame_size=frame_size,
            span=tracked.get("window") or span,
        )
        note_zh = (
            "仅作当前窗轴对齐检测与轨迹候选（window_boxes 为本窗框，boxes 含跨窗累积历史）；"
            "翻车/侧翻/浓烟遮挡或远距行人常出现漏检、多车粘连成单一框或长宽比变化不显著，"
            "检测漏框或未翻转绝不否定高密度视觉帧中清晰可见的碰撞或侧翻。"
        )
        note_en = (
            "Axis-aligned detections and candidate tracklets only (window_boxes = this window; "
            "boxes = cumulative session track); overturned, colliding, smoke-obscured cars or small "
            "pedestrians frequently drop/merge boxes without aspect-ratio flips and never disconfirm "
            "clear collisions or rollovers observed in dense_frames."
        )
    else:
        pair_info = {
            "pair_events": [],
            "pair_summary_zh": "",
            "pair_summary_en": "",
        }
        note_zh = (
            "当前窗确定性目标检测与轨迹候选（window_boxes 为本窗框，boxes 含跨窗累积历史）；"
            "检测框与轨迹是测量层数值，用于统计/定位/追踪参考，不单独替代视觉语义判定。"
        )
        note_en = (
            "Deterministic detections and candidate tracklets for this window (window_boxes = this window; "
            "boxes = cumulative session track); measurement-layer quantities only, not standalone semantic verdicts."
        )
    if summary["capability_gap"]:
        note_zh = "目标超出闭集类别；未解析开放指称，候选类别仍保留供后续 Provider 使用"
        note_en = "the target exceeds closed classes; open reference is unresolved and candidate labels are preserved"
    return {
        **tracked,
        **summary,
        **pair_info,
        "available": True,
        "method": str(detector_method or METHOD),
        "tracking_method": tracked.get("method"),
        "closed_set_classes": list(CLOSED_CLASSES),
        "open_vocabulary_available": open_vocab_resolved,
        "coordinate_space": "pixel_xyxy",
        "slicing_policy": slicing,
        "note": note_zh,
        "note_en": note_en,
    }


__all__ = [
    "CLOSED_CLASSES",
    "METHOD",
    "SD_FULL_FRAME_MAX_WIDTH_PX",
    "analyze_track_pairs",
    "detect_window",
    "enforce_slicing_policy",
    "summarize_detections",
]
