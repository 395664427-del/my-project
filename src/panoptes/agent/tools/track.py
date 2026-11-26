"""`track` 原语（033 · T036 · FR-017/018）· 窗口内建轨与身份连续性。

**复用 `perception/mot.py` 的 `MultiObjectTracker`**，不写第二套跟踪算法：
两阶段关联（高/低分）、丢失缓冲、重识别、场景切换重置都是那边的行为契约。

三条纪律：

1. **断裂必须显式**（FR-017）。窗口内目标消失再出现、或发生场景切换，都要在
   `breaks` 里留记录（`at_s` + `reason`）；**不允许把两段拼成一条平滑轨迹**。
2. **合并只给建议**（FR-018）。同一实体的重复轨迹以 `merge_suggestions` 返回
   （带规则名 + 置信度 + 理由），本工具**不做**自动合并；跨场景切换的合并更被
   mot 明令禁止，因此直接进 `merge_rejected` 而不是悄悄提议。
3. **缺能力就如实说**。没有帧、没有检测、没有检测器时返回
   `{"available": False, "reason": ...}`，不抛异常、不返回空轨迹冒充"没有目标"。

返回（多轨）：

```
{available, method, window, fps, tracks: [{track_id, class_name, boxes, breaks,
 reid_count, state, support, notes}], merge_suggestions, merge_rejected,
 scene_cuts, breaks, track_id, boxes}
```

顶层 `track_id` / `boxes` / `breaks` 是**主轨**（调用方点名 `track_id` 时就是那条，
否则取检测点最多的那条），方便单实体调用方直接取用；完整多轨数据在 `tracks` 里。
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

from ...geo.merge import iou as _xyxy_iou
from ...perception import mot as mot_mod
from ...smallmodel.types import Detection

#: 方法标识：跟踪行为归 `perception/mot.py`（本模块只做窗口适配）。
METHOD = "perception.mot.v1"

#: 合并建议（FR-018）的默认参数。
DEFAULT_MAX_MERGE_GAP_S = 5.0
DEFAULT_MERGE_DISTANCE_RATIO = 2.0
DEFAULT_DUPLICATE_IOU = 0.6
DEFAULT_DUPLICATE_FRAMES = 2


def _unavailable(code: str, zh: str, en: str) -> dict[str, Any]:
    return {
        "available": False,
        "reason": zh,
        "reason_en": en,
        "reason_code": code,
        "method": METHOD,
        "window": None,
        "fps": None,
        "tracks": [],
        "merge_suggestions": [],
        "merge_rejected": [],
        "scene_cuts": [],
        "breaks": [],
        "track_breaks": [],
        "track_id": None,
        "boxes": [],
        "detections": [],
        "frame_detection_count": 0,
        "detection_count": None,
        "unique_track_count": None,
        "candidate_entity_count": None,
        "unique_entity_count": None,
        "entity_count": None,
        "count_semantics": {
            "detection_count": None,
            "unique_track_count": None,
            "candidate_entity_count": None,
            "unique_entity_count": None,
            "entity_count": None,
            "detections_are_not_entities": True,
        },
    }


def _span_dict(span: Any) -> dict[str, float] | None:
    if span is None:
        return None
    try:
        if isinstance(span, Mapping):
            t0 = float(span.get("t_start", span.get("t0", 0.0)) or 0.0)
            t1 = float(span.get("t_end", span.get("t1", 0.0)) or 0.0)
        else:
            t0, t1 = float(span[0]), float(span[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if t1 < t0:
        t0, t1 = t1, t0
    return {"t_start": round(t0, 6), "t_end": round(t1, 6)}


def _as_detection(item: Any, *, t_s: float, frame_index: int) -> Detection | None:
    """Accept a detection/object dict and bind it to this actual sampled frame.

    Sequence position owns time and frame identity.  Reusing a provider's default
    ``frame_index=0`` on a later frame would overwrite an earlier track point and
    silently corrupt cross-window tracklets.
    """
    if item is None:
        return None
    if isinstance(item, Detection):
        return Detection(
            t_s=t_s,
            frame_index=frame_index,
            label=item.label,
            confidence=item.confidence,
            bbox=item.bbox,
            source=item.source,
        )
    if not isinstance(item, Mapping):
        return None
    bbox = item.get("bbox")
    if bbox is None:
        try:
            bbox = (
                float(item["x1"]), float(item["y1"]),
                float(item["x2"]) - float(item["x1"]),
                float(item["y2"]) - float(item["y1"]),
            )
        except (KeyError, TypeError, ValueError):
            return None
    try:
        x, y, w, h = (float(v) for v in bbox)
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    try:
        confidence = float(item.get("confidence", item.get("score", 0.0)) or 0.0)
    except (TypeError, ValueError):
        confidence = 0.0
    return Detection(
        t_s=t_s,
        frame_index=frame_index,
        label=str(item.get("label") or item.get("class") or "object"),
        confidence=confidence,
        bbox=(x, y, w, h),
        source=str(item.get("source") or ""),
    )


def _iou(a: Sequence[float], b: Sequence[float]) -> float:
    """`(x,y,w,h)` 框的 IoU：换算成 xyxy 后交给既有实现（`geo/merge.iou`）。

    合并建议只是编排提示，不是测量；IoU 不再复制第四份（FR-015 的精神）。
    # method-owner: geo.merge.iou
    """
    ax, ay, aw, ah = (float(v) for v in a)
    bx, by, bw, bh = (float(v) for v in b)
    return float(_xyxy_iou(
        [ax, ay, ax + aw, ay + ah], [bx, by, bx + bw, by + bh]))


def _center_dist(a: Sequence[float], b: Sequence[float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ((ax + aw / 2 - bx - bw / 2) ** 2 + (ay + ah / 2 - by - bh / 2) ** 2) ** 0.5


def _diag(box: Sequence[float]) -> float:
    return (float(box[2]) ** 2 + float(box[3]) ** 2) ** 0.5


def _track_boxes(points: list[Any]) -> list[dict[str, Any]]:
    boxes: list[dict[str, Any]] = []
    for p in points:
        x, y, w, h = (float(v) for v in p.bbox)
        boxes.append({
            "t": round(float(p.t_s), 4),
            "frame_index": int(p.frame_index),
            "x1": round(x, 3),
            "y1": round(y, 3),
            "x2": round(x + w, 3),
            "y2": round(y + h, 3),
            "score": round(min(1.0, max(0.0, float(p.score))), 4),
        })
    return boxes


def _breaks(
    points: list[Any],
    *,
    step: float,
    window_end: float,
    reid_count: int,
) -> list[dict[str, Any]]:
    """Return real detection gaps and distinguish inferred recovery from visibility.

    ``reason`` retains the 033 values consumed by older callers.  ``reason_code``,
    ``source`` and ``continuous_visible`` are the additive 043 contract.
    """
    breaks: list[dict[str, Any]] = []
    for prev, cur in zip(points, points[1:], strict=False):
        gap = float(cur.t_s) - float(prev.t_s)
        if gap <= max(1.5 * step, 1e-6):
            continue
        reidentified = bool(reid_count)
        reason = "reidentified_after_gap" if reidentified else "occlusion_gap"
        breaks.append({
            "at_s": round((float(prev.t_s) + float(cur.t_s)) / 2.0, 4),
            "reason": reason,
            "reason_code": "inferred_recovery" if reidentified else "occluded",
            "reason_zh": ("该轨迹出现过重识别；此断档内没有检测支撑（ID 未变，但不可当连续）"
                          if reidentified else "目标在该区间没有检测（遮挡/跟丢）"),
            "reason_en": ("this track was re-identified at some point; no detection "
                          "supports this gap (the ID is unchanged but the path is not "
                          "continuous)" if reidentified
                          else "no detection in this interval (occlusion / tracking loss)"),
            "gap_s": round(gap, 4),
            "from_s": round(float(prev.t_s), 4),
            "to_s": round(float(cur.t_s), 4),
            "source": "observed",
            "visibility": "occluded",
            "continuous_visible": False,
        })
        if not reidentified:
            # MOT may keep one ID through its lost buffer without incrementing
            # reid_count.  Linking the two visible segments is still an inference,
            # never evidence that the target stayed visible during the gap.
            breaks.append({
                "at_s": round(float(cur.t_s), 4),
                "reason": "inferred_recovery",
                "reason_code": "inferred_recovery",
                "reason_zh": "断档后沿用原 tracklet；恢复是跟踪推断，不是连续可见",
                "reason_en": ("the same tracklet resumes after a gap; recovery is a "
                              "tracking inference, not continuous visibility"),
                "gap_s": 0.0,
                "from_s": round(float(cur.t_s), 4),
                "to_s": round(float(cur.t_s), 4),
                "source": "inferred",
                "visibility": "visible",
                "continuous_visible": False,
            })
    last = points[-1] if points else None
    if last is not None and window_end - float(last.t_s) > 1.5 * step:
        breaks.append({
            "at_s": round(float(last.t_s) + step, 4),
            "reason": "lost_before_window_end",
            "reason_code": "offscreen",
            "reason_zh": "最后一次检测之后到窗口结束都没有再看到该目标",
            "reason_en": "the target was not seen again between its last detection and "
                         "the end of the window",
            "gap_s": round(window_end - float(last.t_s), 4),
            "from_s": round(float(last.t_s), 4),
            "to_s": round(window_end, 4),
            "source": "observed",
            "visibility": "unknown",
            "continuous_visible": False,
        })
    return breaks


_VISIBILITY_TEXT = {
    "offscreen": ("离屏", "offscreen"),
    "out_of_frame": ("离画", "out of frame"),
    "occluded": ("遮挡", "occluded"),
}


def _merge_suggestions(
    tracks: list[dict[str, Any]],
    *,
    scene_cut_times: list[float],
    max_gap_s: float,
    distance_ratio: float,
    duplicate_iou: float,
    duplicate_frames: int,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """同一实体的重复轨迹 → 合并建议（FR-018）；跨场景切换的一律拒绝。"""
    suggestions: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    ordered = sorted(tracks, key=lambda t: (t["t_start"], t["track_id"]))
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if a["class_name"] != b["class_name"]:
                continue
            a0 = float(a["t_start"])
            a1 = float(a["t_end"])
            b0 = float(b["t_start"])
            b1 = float(b["t_end"])
            crosses_cut = any(a0 < cut < b1 or b0 < cut < a1 for cut in scene_cut_times)
            if crosses_cut:
                rejected.append({
                    "a": a["track_id"], "b": b["track_id"], "reason": "scene_cut",
                    "reason_zh": "中间发生场景切换：mot 明令禁止跨切关联，不做合并建议",
                    "reason_en": "a scene cut lies in between: cross-cut association is "
                                 "forbidden, so no merge is suggested",
                })
                continue
            last_a = a["boxes"][-1]
            first_b = b["boxes"][0]
            box_a = (last_a["x1"], last_a["y1"],
                     last_a["x2"] - last_a["x1"], last_a["y2"] - last_a["y1"])
            box_b = (first_b["x1"], first_b["y1"],
                     first_b["x2"] - first_b["x1"], first_b["y2"] - first_b["y1"])
            max_dist = distance_ratio * max(_diag(box_a), _diag(box_b), 1.0)
            dist = _center_dist(box_a, box_b)

            # 规则 1：时间上先后出现、间隔不大、空间上接得上（切片检测常见的碎片）。
            if a1 <= b0:
                gap = b0 - a1
                if gap <= max_gap_s and dist <= max_dist:
                    proximity = 1.0 - min(1.0, dist / max_dist)
                    temporal = 1.0 - min(1.0, gap / max(max_gap_s, 1e-6))
                    suggestions.append({
                        "a": a["track_id"], "b": b["track_id"],
                        "rule": "temporal_gap_proximity_v1",
                        "confidence": round(0.6 * proximity + 0.4 * temporal, 3),
                        "gap_s": round(gap, 4),
                        "distance_px": round(dist, 3),
                        "reason_zh": "两段轨迹前后相邻、位置接得上，疑似同一实体被切断",
                        "reason_en": "the two segments are adjacent in time and close in "
                                     "space: likely one entity split into two tracks",
                        "note_zh": "只是合并建议，未自动合并（FR-018）",
                        "note_en": "a suggestion only; nothing was merged automatically",
                    })
                continue

            # 规则 2：时间上并行、位置几乎重合（整体框 + 局部框的重复检测）。
            overlap_frames = 0
            ious: list[float] = []
            frames_a = {box["frame_index"]: box for box in a["boxes"]}
            for box in b["boxes"]:
                mate = frames_a.get(box["frame_index"])
                if mate is None:
                    continue
                iou = _iou(
                    (mate["x1"], mate["y1"], mate["x2"] - mate["x1"],
                     mate["y2"] - mate["y1"]),
                    (box["x1"], box["y1"], box["x2"] - box["x1"],
                     box["y2"] - box["y1"]),
                )
                if iou >= duplicate_iou:
                    overlap_frames += 1
                    ious.append(iou)
            if overlap_frames >= duplicate_frames:
                suggestions.append({
                    "a": a["track_id"], "b": b["track_id"],
                    "rule": "concurrent_duplicate_v1",
                    "confidence": round(sum(ious) / len(ious), 3),
                    "overlap_frames": overlap_frames,
                    "reason_zh": "两条轨迹在同一时段几乎重合，疑似同一目标的重复轨迹",
                    "reason_en": "the two tracks coincide for a while: likely duplicate "
                                 "tracks of the same target",
                    "note_zh": "只是合并建议，未自动合并（FR-018）",
                    "note_en": "a suggestion only; nothing was merged automatically",
                })
    suggestions.sort(key=lambda item: item["confidence"], reverse=True)
    return suggestions, rejected


def create_tracker(
    *,
    high_conf: float = 0.5,
    low_conf: float = 0.12,
    iou_threshold: float = 0.3,
    lost_buffer_s: float = 1.2,
    max_lost_s: float = 4.0,
    gmc: bool = True,
    scene_cut_threshold: float = 0.55,
) -> Any:
    """Create the single MOT owner that callers may reuse across adjacent windows."""
    return mot_mod.MultiObjectTracker(
        high_conf=high_conf,
        low_conf=low_conf,
        iou_threshold=iou_threshold,
        lost_buffer_s=lost_buffer_s,
        max_lost_s=max_lost_s,
        gmc=gmc,
        scene_cut_threshold=scene_cut_threshold,
    )


def _next_frame_index(tracker: Any) -> int:
    indices = [
        int(point.frame_index)
        for track in tracker.store.tracks
        for point in track.points
    ]
    return max(indices, default=-1) + 1


def _visibility_break(track_id: int, hint: Mapping[str, Any]) -> dict[str, Any]:
    code = str(hint.get("reason_code") or "offscreen")
    if code not in _VISIBILITY_TEXT:
        raise ValueError(f"unsupported visibility reason: {code}")
    try:
        t0, t1 = float(hint["from_s"]), float(hint["to_s"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("visibility hint requires numeric from_s/to_s") from exc
    if t1 < t0:
        raise ValueError("visibility hint interval must be ordered")
    zh, en = _VISIBILITY_TEXT[code]
    return {
        "track_id": track_id,
        "at_s": round((t0 + t1) / 2.0, 4),
        "from_s": round(t0, 4),
        "to_s": round(t1, 4),
        "gap_s": round(t1 - t0, 4),
        "reason": code,
        "reason_code": code,
        "reason_zh": f"Provider 明确标记目标{zh}；此段不可当连续可见",
        "reason_en": f"the provider explicitly marks the target {en}; not continuously visible",
        "source": "observed",
        "visibility": code,
        "continuous_visible": False,
    }


def _pair_failure(code: str, zh: str, en: str) -> dict[str, Any]:
    return {
        "valid": False,
        "reason_code": code,
        "reason": zh,
        "reason_en": en,
        "targets": [],
        "tracks": [],
    }


def resolve_track_pair(
    tracks: Sequence[Mapping[str, Any]],
    *,
    track_pair: Sequence[Any] | None = None,
    entity_pair: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Resolve exactly two existing candidates; never substitute by class or distance."""
    supplied = track_pair if track_pair is not None else entity_pair
    if supplied is None:
        return _pair_failure(
            "target_pair_required",
            "测量必须显式给出两个目标 tracklet（或候选实体），不能扫描任意检测对",
            "measurement requires two explicit tracklets (or entity candidates), not an arbitrary pair",
        )
    values = list(supplied)
    if len(values) != 2:
        return _pair_failure(
            "target_pair_required", "目标对必须恰好包含两项", "exactly two targets are required",
        )
    if track_pair is not None and all(isinstance(item, (str, int)) for item in values):
        if str(values[0]) == str(values[1]):
            return _pair_failure(
                "target_pair_not_distinct", "两个目标不能是同一条 tracklet",
                "the two targets cannot be the same tracklet",
            )
    if entity_pair is not None and all(isinstance(item, str) for item in values) \
            and values[0] == values[1]:
        return _pair_failure(
            "target_pair_not_distinct", "两个目标不能是同一个候选实体",
            "the two targets cannot be the same entity candidate",
        )

    selected: list[Mapping[str, Any]] = []
    for value in values:
        if isinstance(value, Mapping):
            track_value = value.get("tracklet_id", value.get("track_id"))
            entity_value = value.get("entity_id")
        elif entity_pair is not None:
            track_value, entity_value = None, str(value)
        else:
            track_value, entity_value = value, None
        match = next((track for track in tracks if (
            track_value is not None
            and str(track.get("track_id")) == str(track_value)
        ) or (
            entity_value is not None
            and str(track.get("candidate_entity_id") or "") == str(entity_value)
        )), None)
        if match is None:
            return _pair_failure(
                "target_pair_not_found",
                "目标对中的 tracklet/候选实体不存在于本次真实跟踪结果",
                "a target tracklet/entity candidate is absent from the actual tracking result",
            )
        selected.append(match)
    if len({str(track.get("track_id")) for track in selected}) != 2:
        return _pair_failure(
            "target_pair_not_distinct", "目标对解析到了同一条 tracklet",
            "the target pair resolved to one tracklet",
        )
    targets = []
    for role, track in zip(("subject", "object"), selected, strict=True):
        track_id = str(track.get("track_id"))
        targets.append({
            "entity_id": str(track.get("candidate_entity_id") or f"ent_candidate_{track_id}"),
            "tracklet_id": track_id,
            "role": role,
        })
    return {
        "valid": True,
        "reason_code": "target_pair_resolved",
        "targets": targets,
        "tracks": list(selected),
        "track_pair": [int(track["track_id"]) for track in selected],
        "entity_pair": [target["entity_id"] for target in targets],
    }


def aligned_track_pair_boxes(
    tracks: Sequence[Mapping[str, Any]],
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Align only real co-visible boxes from the selected pair; no interpolation."""
    if len(tracks) != 2:
        return []
    sequences: list[list[Mapping[str, Any]]] = []
    for track in tracks:
        points = track.get("window_boxes")
        if points is None:
            points = track.get("boxes") or []
        sequences.append(list(points))
    right_by_frame = {int(point["frame_index"]): point for point in sequences[1]}
    aligned: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for left in sequences[0]:
        right = right_by_frame.get(int(left["frame_index"]))
        if right is None:
            continue
        aligned.append((
            {**dict(left), "track_id": tracks[0]["track_id"]},
            {**dict(right), "track_id": tracks[1]["track_id"]},
        ))
    aligned.sort(key=lambda pair: (float(pair[0]["t"]), int(pair[0]["frame_index"])))
    return aligned


def _box_xywh(box: Mapping[str, Any]) -> list[float]:
    return [
        float(box["x1"]), float(box["y1"]),
        float(box["x2"]) - float(box["x1"]),
        float(box["y2"]) - float(box["y1"]),
    ]


def direction_reversal_instances(
    tracks: Sequence[Mapping[str, Any]],
    *,
    axis: str = "x",
    min_dx: float = 8.0,
) -> dict[str, Any]:
    """Count reversals within each uncontaminated visible track segment only."""
    from ..loop.counting import direction_reversals

    instances: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for track in tracks:
        track_id = int(track["track_id"])
        if track.get("identity_valid") is False or track.get("id_switch_rejected"):
            rejected.append({
                "track_id": track_id,
                "reason_code": "id_switch_rejected",
                "reason": "ID switch 已拒绝；不能把该轨与其他目标拼成动作实例",
                "reason_en": "an ID switch was rejected; no cross-target action instance is fabricated",
            })
            continue
        boxes = list(track.get("window_boxes") or track.get("boxes") or [])
        boxes.sort(key=lambda point: (float(point["t"]), int(point["frame_index"])))
        breaks = list(track.get("track_breaks") or track.get("breaks") or [])
        segments: list[list[Mapping[str, Any]]] = []
        current: list[Mapping[str, Any]] = []
        for box in boxes:
            if current:
                previous = current[-1]
                def _interrupted(
                    item: Mapping[str, Any],
                    previous: Mapping[str, Any] = previous,
                    box: Mapping[str, Any] = box,
                ) -> bool:
                    if item.get("continuous_visible") is not False:
                        return False
                    start = float(item.get("from_s", previous["t"]))
                    end = float(item.get("to_s", box["t"]))
                    if start == end:
                        return float(previous["t"]) < start <= float(box["t"])
                    return start < float(box["t"]) and end > float(previous["t"])

                interrupted = any(_interrupted(item) for item in breaks)
                if interrupted:
                    if len(current) >= 3:
                        segments.append(current)
                    current = []
            current.append(box)
        if len(current) >= 3:
            segments.append(current)
        for segment in segments:
            points = [{"t": point["t"], "bbox": _box_xywh(point)} for point in segment]
            for reversal in direction_reversals(points, axis=axis, min_dx=min_dx):
                index = len(instances) + 1
                instances.append({
                    "instance_id": f"inst_rev_{track_id}_{index:03d}",
                    "track_id": track_id,
                    "candidate_entity_id": track.get("candidate_entity_id"),
                    "label": track.get("class_name"),
                    "t": reversal["t"],
                    "from": reversal["from"],
                    "to": reversal["to"],
                    "measurement": {
                        "value": reversal["dx_px"], "unit": "px",
                        "method": "direction_reversal_per_track.v2", "validity": "valid",
                    },
                    "evidence": reversal["evidence"],
                })
    return {
        "count": len(instances),
        "instances": instances,
        "rejected": rejected,
        "method": "direction_reversal_per_track.v2",
        "cross_track_instance_count": 0,
    }


def track_window(
    frames: Any,
    *,
    span: Mapping[str, float] | Sequence[float] | None = None,
    detections: Sequence[Sequence[Any]] | None = None,
    detector: Callable[[Any, float, int], Sequence[Any]] | None = None,
    fps: float = 25.0,
    classes: Sequence[str] | None = None,
    track_id: int | None = None,
    iou_threshold: float = 0.3,
    lost_buffer_s: float = 1.2,
    max_lost_s: float = 4.0,
    gmc: bool = True,
    scene_cut_threshold: float = 0.55,
    max_merge_gap_s: float = DEFAULT_MAX_MERGE_GAP_S,
    merge_distance_ratio: float = DEFAULT_MERGE_DISTANCE_RATIO,
    duplicate_iou: float = DEFAULT_DUPLICATE_IOU,
    duplicate_frames: int = DEFAULT_DUPLICATE_FRAMES,
    tracker: Any = None,
    finish: bool = True,
    frame_index_offset: int | None = None,
    visibility_hints: Mapping[int, Mapping[str, Any]] | None = None,
    id_switches: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """在窗口内建轨并给出身份连续性（口径：`perception.mot.MultiObjectTracker`）。

    Args:
        frames: 帧序列（解码后的 ndarray）。缺帧或无法解码 → `available=False`。
        span: 窗口 `{t_start,t_end}`；缺省从 0 开始。
        detections: 逐帧检测（`Detection` 或等价 dict），长度必须等于帧数。
        detector: 惰性检测器 `(frame, t_s, frame_index) -> [Detection|dict]`；
            与 `detections` 二选一。两者都没有 → `available=False`（不假造轨迹）。
        fps: 采样率；决定时间轴与"断档"判定（间隔 >1.5 个采样周期即算断档）。
        classes: 只要这些类别（如 `["person"]`）。
        track_id: 只取这条轨迹做主轨（其它轨迹仍在 `tracks` 里）。
        gmc / scene_cut_threshold / iou_threshold / lost_buffer_s / max_lost_s:
            透传给 `MultiObjectTracker`（默认值与生产一致）。
        max_merge_gap_s / merge_distance_ratio / duplicate_iou / duplicate_frames:
            合并建议（FR-018）的阈值。

    Returns:
        见模块文档。任何缺能力/失败都返回 `available=False` + 双语原因，不抛异常。
    """
    span_d = _span_dict(span)
    try:
        frame_list = list(frames or [])
    except TypeError:
        frame_list = []
    if not frame_list:
        return _unavailable(
            "no_frames",
            "没有可跟踪的帧（调用方未提供解码后的帧序列）",
            "no frames to track (the caller supplied no decoded frame sequence)",
        )
    if detections is None and detector is None:
        return _unavailable(
            "no_detector",
            "窗口跟踪需要检测结果或检测器：本次两者都没有（不假造轨迹）",
            "window tracking needs detections or a detector; neither was provided "
            "(no fabricated tracks)",
        )
    fps_value = float(fps) if fps and float(fps) > 0 else 25.0
    step = 1.0 / fps_value
    first_frame_index = (
        _next_frame_index(tracker)
        if frame_index_offset is None and tracker is not None
        else int(frame_index_offset or 0)
    )
    frame_indices = [first_frame_index + i for i in range(len(frame_list))]

    warnings: list[dict[str, Any]] = []
    high_conf, low_conf = 0.5, 0.12
    per_frame_dets: list[list[Detection]] = []
    if detections is not None:
        det_lists = list(detections)
        if len(det_lists) != len(frame_list):
            return _unavailable(
                "detection_count_mismatch",
                f"检测帧数 {len(det_lists)} 与帧数 {len(frame_list)} 不一致：无法逐帧配对",
                f"detection frame count {len(det_lists)} does not match frame count "
                f"{len(frame_list)}: cannot pair frames",
            )
        for i, items in enumerate(det_lists):
            t_s = round((span_d["t_start"] if span_d else 0.0) + i * step, 6)
            per_frame_dets.append([
                d for d in (_as_detection(item, t_s=t_s, frame_index=frame_indices[i])
                            for item in (items or []))
                if d is not None
            ])
    else:
        for i, frame in enumerate(frame_list):
            t_s = round((span_d["t_start"] if span_d else 0.0) + i * step, 6)
            if frame is None:
                per_frame_dets.append([])
                continue
            try:
                raw = detector(frame, t_s, frame_indices[i]) or []
            except Exception as exc:  # noqa: BLE001 - 单帧检测失败不拖垮整窗
                warnings.append({"frame_index": frame_indices[i],
                                 "reason": f"detector_error:{type(exc).__name__}"})
                per_frame_dets.append([])
                continue
            per_frame_dets.append([
                d for d in (_as_detection(item, t_s=t_s, frame_index=frame_indices[i]) for item in raw)
                if d is not None
            ])

    if tracker is None:
        tracker = create_tracker(
            high_conf=high_conf,
            low_conf=low_conf,
            iou_threshold=iou_threshold,
            lost_buffer_s=lost_buffer_s,
            max_lost_s=max_lost_s,
            gmc=gmc,
            scene_cut_threshold=scene_cut_threshold,
        )

    t0 = span_d["t_start"] if span_d else 0.0
    window_end = (
        span_d["t_end"] if span_d else round(t0 + (len(frame_list) - 1) * step, 6)
    )
    scene_cuts: list[dict[str, Any]] = []
    prev_cuts = tracker.scene_cuts
    for i, frame in enumerate(frame_list):
        t_s = round(t0 + i * step, 6)
        if frame is None:
            # 缺帧不喂跟踪器（喂上一帧会伪造运动/场景切换判定），但必须留痕
            warnings.append({"frame_index": frame_indices[i], "reason": "frame_unavailable"})
            continue
        try:
            tracker.step(frame, per_frame_dets[i], t_s=t_s, frame_index=frame_indices[i])
        except Exception as exc:  # noqa: BLE001 - 单帧异常记下来，继续跑
            warnings.append({"frame_index": frame_indices[i],
                             "reason": f"tracker_step_error:{type(exc).__name__}"})
        if tracker.scene_cuts != prev_cuts:
            prev_cuts = tracker.scene_cuts
            scene_cuts.append({
                "at_s": t_s,
                "reason": "scene_cut",
                "reason_zh": "画面直方图突变：判定为场景切换，跟踪已重置（禁止跨切关联）",
                "reason_en": "abrupt histogram change: treated as a scene cut and the "
                             "tracker was reset (cross-cut association is forbidden)",
            })
    if finish:
        try:
            tracker.finish()
        except Exception:  # noqa: BLE001
            pass

    current_frames = set(frame_indices)
    allowed = set(str(c) for c in (classes or []) if c)
    tracks: list[dict[str, Any]] = []
    for trk in tracker.store.tracks:
        if allowed and str(trk.class_name) not in allowed:
            continue
        points = sorted(
            {p.frame_index: p for p in trk.points}.values(),
            key=lambda p: (float(p.t_s), int(p.frame_index)),
        )
        detected = [p for p in points if p.detected]
        current_detected = [p for p in detected if int(p.frame_index) in current_frames]
        # A shared TrackStore owns history from other windows.  Only tracks with
        # actual detections in this window belong to this window's counts/results.
        if not current_detected:
            continue
        boxes = _track_boxes(detected)
        window_boxes = _track_boxes(current_detected)
        total = max(1, len(points))
        track_breaks = _breaks(
            detected,
            step=step,
            window_end=float(window_end),
            reid_count=int(trk.reid_count),
        )
        hint = (visibility_hints or {}).get(int(trk.track_id))
        if hint is not None:
            track_breaks.append(_visibility_break(int(trk.track_id), hint))
        track_breaks.sort(key=lambda item: (item["from_s"], item["to_s"], item["reason_code"]))
        tracks.append({
            "track_id": int(trk.track_id),
            "candidate_entity_id": f"ent_candidate_{int(trk.track_id)}",
            "class_name": str(trk.class_name),
            "boxes": boxes,
            "window_boxes": window_boxes,
            "breaks": track_breaks,
            "track_breaks": track_breaks,
            "t_start": boxes[0]["t"],
            "t_end": boxes[-1]["t"],
            "reid_count": int(trk.reid_count),
            "state": str(getattr(trk.state, "value", trk.state)),
            "support": round(len(detected) / total, 4),
            "window_detection_count": len(current_detected),
            "geometry_id_switch_suspects": int(mot_mod._scale_jumps(points)),
            "identity_valid": True,
            "id_switch_rejected": False,
            "notes": [str(n) for n in trk.notes],
        })
    tracks.sort(key=lambda trk: (trk["t_start"], trk["track_id"]))

    explicit_rejected: list[dict[str, Any]] = []
    for raw_switch in id_switches:
        try:
            switch_track_id = int(raw_switch["track_id"])
            from_s, to_s = float(raw_switch["from_s"]), float(raw_switch["to_s"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("id switch requires track_id/from_s/to_s") from exc
        if to_s <= from_s:
            raise ValueError("id switch interval must be strictly ordered")
        affected = next((track for track in tracks if track["track_id"] == switch_track_id), None)
        if affected is None:
            raise ValueError("id switch track_id is absent from the current track result")
        affected["identity_valid"] = False
        affected["id_switch_rejected"] = True
        record = {
            "a": switch_track_id,
            "b": int(raw_switch.get("other_track_id", switch_track_id)),
            "track_id": switch_track_id,
            "from_s": round(from_s, 4),
            "to_s": round(to_s, 4),
            "at_s": round((from_s + to_s) / 2.0, 4),
            "reason": "id_switch",
            "reason_code": "id_switch_rejected",
            "reason_zh": "检测到 ID switch：拒绝跨身份拼接、合并和动作实例化",
            "reason_en": "ID switch detected: cross-identity stitching, merging and action instantiation are rejected",
            "source": "inferred",
            "continuous_visible": False,
        }
        affected["track_breaks"].append(record)
        affected["breaks"] = affected["track_breaks"]
        explicit_rejected.append(record)

    # Reuse MOT's scale-jump suspicion rule.  A suspect is fail-closed for action
    # and merge semantics; it is not asserted to be a different real-world person.
    for track in tracks:
        if not track.get("geometry_id_switch_suspects") or track["id_switch_rejected"]:
            continue
        interval = None
        for left, right in zip(track["boxes"], track["boxes"][1:], strict=False):
            box_a = (left["x1"], left["y1"], left["x2"] - left["x1"], left["y2"] - left["y1"])
            box_b = (right["x1"], right["y1"], right["x2"] - right["x1"], right["y2"] - right["y1"])
            area_a = max(1.0, box_a[2] * box_a[3])
            area_b = max(1.0, box_b[2] * box_b[3])
            ratio = area_b / area_a
            if not (ratio > 3.0 or ratio < 1.0 / 3.0):
                continue
            distance = _center_dist(box_a, box_b)
            if ratio > 6.0 or distance > 0.8 * max(_diag(box_a), _diag(box_b)):
                interval = (float(left["t"]), float(right["t"]))
                break
        if interval is None:
            continue
        from_s, to_s = interval
        track["identity_valid"] = False
        track["id_switch_rejected"] = True
        record = {
            "a": track["track_id"], "b": track["track_id"],
            "track_id": track["track_id"],
            "from_s": round(from_s, 4), "to_s": round(to_s, 4),
            "at_s": round((from_s + to_s) / 2.0, 4),
            "reason": "id_switch_suspect",
            "reason_code": "id_switch_rejected",
            "reason_zh": "框尺度与空间连续性触发 ID switch 嫌疑：拒绝拼接和动作实例化",
            "reason_en": "scale/spatial discontinuity suggests an ID switch; stitching and action instantiation are rejected",
            "source": "inferred",
            "continuous_visible": False,
        }
        track["track_breaks"].append(record)
        track["breaks"] = track["track_breaks"]
        explicit_rejected.append(record)

    suggestions, rejected = _merge_suggestions(
        tracks,
        scene_cut_times=[cut["at_s"] for cut in scene_cuts],
        max_gap_s=float(max_merge_gap_s),
        distance_ratio=float(merge_distance_ratio),
        duplicate_iou=float(duplicate_iou),
        duplicate_frames=int(duplicate_frames),
    )
    contaminated = {track["track_id"] for track in tracks if track["id_switch_rejected"]}
    if contaminated:
        suggestions = [item for item in suggestions if not {
            int(item["a"]), int(item["b"]),
        } & contaminated]
    rejected.extend(explicit_rejected)

    primary = None
    if track_id is not None:
        # 点名了就只认那条：找不到也不能拿别的轨迹顶替（会把 A 的框当成 B 的）
        primary = next((t for t in tracks if t["track_id"] == int(track_id)), None)
    elif tracks:
        primary = max(tracks, key=lambda t: (len(t["boxes"]), -t["track_id"]))
    window_breaks = [dict(cut, scope="window") for cut in scene_cuts]
    primary_breaks = [
        dict(brk, scope="track") for brk in (primary or {}).get("breaks", [])
    ]
    all_breaks = window_breaks + primary_breaks

    box_owners: dict[tuple[int, float, float, float, float], set[int]] = {}
    for track in tracks:
        for box in track["window_boxes"]:
            key = (
                int(box["frame_index"]), float(box["x1"]), float(box["y1"]),
                float(box["x2"]), float(box["y2"]),
            )
            box_owners.setdefault(key, set()).add(int(track["track_id"]))
    detection_rows: list[dict[str, Any]] = []
    for detections_for_frame in per_frame_dets:
        for det in detections_for_frame:
            if allowed and str(det.label) not in allowed:
                continue
            x, y, w, h = det.bbox
            owners = box_owners.get((
                int(det.frame_index), round(x, 3), round(y, 3),
                round(x + w, 3), round(y + h, 3),
            ), set())
            detection_rows.append({
                "t": round(float(det.t_s), 4),
                "frame_index": int(det.frame_index),
                "label": str(det.label),
                "confidence": round(float(det.confidence), 4),
                "bbox": [round(float(value), 3) for value in det.bbox],
                "track_id": next(iter(owners)) if len(owners) == 1 else None,
            })
    count_semantics = {
        "detection_count": len(detection_rows),
        "unique_track_count": len(tracks),
        "candidate_entity_count": len(tracks),
        "unique_entity_count": None,
        "entity_count": None,
        "dedupe_policy": "tracklets_are_candidates_until_explicit_dedupe.v1",
        "fragmentation_policy": "breaks_and_id_switches_do_not_merge.v1",
        "detections_are_not_entities": True,
    }
    return {
        "available": True,
        "method": METHOD,
        "window": {"t_start": round(t0, 6), "t_end": round(window_end, 6)},
        "fps": round(fps_value, 6),
        "detections": detection_rows,
        "frame_detection_count": len(detection_rows),
        **count_semantics,
        "count_semantics": count_semantics,
        "tracks": tracks,
        "merge_suggestions": suggestions,
        "merge_rejected": rejected,
        "scene_cuts": scene_cuts,
        "breaks": all_breaks,
        "track_breaks": all_breaks,
        "track_id": None if primary is None else primary["track_id"],
        "class_name": "" if primary is None else primary["class_name"],
        "boxes": [] if primary is None else primary["boxes"],
        "requested_track_id": track_id,
        "warnings": warnings,
        "note_zh": ("窗口内建轨；断裂已标注，合并只给建议（不自动拼接）"
                    if tracks else "窗口内没有形成任何轨迹"),
        "note_en": ("tracks are built for this window only; breaks are marked and "
                    "merges are suggestions only" if tracks
                    else "no track was formed in this window"),
    }


__all__ = [
    "DEFAULT_DUPLICATE_FRAMES",
    "DEFAULT_DUPLICATE_IOU",
    "DEFAULT_MAX_MERGE_GAP_S",
    "DEFAULT_MERGE_DISTANCE_RATIO",
    "METHOD",
    "aligned_track_pair_boxes",
    "create_tracker",
    "direction_reversal_instances",
    "resolve_track_pair",
    "track_window",
]
