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
        "track_id": None,
        "boxes": [],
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
    """接受 `Detection` 或等价 dict；非法项丢弃（单帧脏数据不拖垮整窗）。"""
    if item is None:
        return None
    if isinstance(item, Detection):
        return item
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
        t_s=float(item.get("t_s", t_s) or t_s),
        frame_index=int(item.get("frame_index", frame_index) or frame_index),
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
    """相邻真实检测之间的断档 + 窗口结束前丢失（FR-017，绝不静默拼接）。"""
    breaks: list[dict[str, Any]] = []
    for prev, cur in zip(points, points[1:]):
        gap = float(cur.t_s) - float(prev.t_s)
        if gap <= max(1.5 * step, 1e-6):
            continue
        reason = "reidentified_after_gap" if reid_count else "occlusion_gap"
        breaks.append({
            "at_s": round((float(prev.t_s) + float(cur.t_s)) / 2.0, 4),
            "reason": reason,
            "reason_zh": ("该轨迹出现过重识别；此断档内没有检测支撑（ID 未变，但不可当连续）"
                          if reid_count else "目标在该区间没有检测（遮挡/跟丢）"),
            "reason_en": ("this track was re-identified at some point; no detection "
                          "supports this gap (the ID is unchanged but the path is not "
                          "continuous)" if reid_count
                          else "no detection in this interval (occlusion / tracking loss)"),
            "gap_s": round(gap, 4),
            "from_s": round(float(prev.t_s), 4),
            "to_s": round(float(cur.t_s), 4),
        })
    last = points[-1] if points else None
    if last is not None and window_end - float(last.t_s) > 1.5 * step:
        breaks.append({
            "at_s": round(float(last.t_s) + step, 4),
            "reason": "lost_before_window_end",
            "reason_zh": "最后一次检测之后到窗口结束都没有再看到该目标",
            "reason_en": "the target was not seen again between its last detection and "
                         "the end of the window",
            "gap_s": round(window_end - float(last.t_s), 4),
            "from_s": round(float(last.t_s), 4),
            "to_s": round(window_end, 4),
        })
    return breaks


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
                d for d in (_as_detection(item, t_s=t_s, frame_index=i)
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
                raw = detector(frame, t_s, i) or []
            except Exception as exc:  # noqa: BLE001 - 单帧检测失败不拖垮整窗
                warnings.append({"frame_index": i,
                                 "reason": f"detector_error:{type(exc).__name__}"})
                per_frame_dets.append([])
                continue
            per_frame_dets.append([
                d for d in (_as_detection(item, t_s=t_s, frame_index=i) for item in raw)
                if d is not None
            ])

    try:
        tracker = mot_mod.MultiObjectTracker(
            high_conf=high_conf,
            low_conf=low_conf,
            iou_threshold=iou_threshold,
            lost_buffer_s=lost_buffer_s,
            max_lost_s=max_lost_s,
            gmc=gmc,
            scene_cut_threshold=scene_cut_threshold,
        )
    except Exception as exc:  # noqa: BLE001
        return _unavailable(
            "tracker_unavailable",
            f"无法建立跟踪器：{type(exc).__name__}: {exc}",
            f"could not create the tracker: {type(exc).__name__}: {exc}",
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
            warnings.append({"frame_index": i, "reason": "frame_unavailable"})
            continue
        try:
            tracker.step(frame, per_frame_dets[i], t_s=t_s, frame_index=i)
        except Exception as exc:  # noqa: BLE001 - 单帧异常记下来，继续跑
            warnings.append({"frame_index": i,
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
    try:
        tracker.finish()
    except Exception:  # noqa: BLE001
        pass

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
        if not detected:
            continue
        boxes = _track_boxes(detected)
        total = max(1, len(points))
        tracks.append({
            "track_id": int(trk.track_id),
            "class_name": str(trk.class_name),
            "boxes": boxes,
            "breaks": _breaks(
                detected,
                step=step,
                window_end=float(window_end),
                reid_count=int(trk.reid_count),
            ),
            "t_start": boxes[0]["t"],
            "t_end": boxes[-1]["t"],
            "reid_count": int(trk.reid_count),
            "state": str(getattr(trk.state, "value", trk.state)),
            "support": round(len(detected) / total, 4),
            "notes": [str(n) for n in trk.notes],
        })
    tracks.sort(key=lambda trk: (trk["t_start"], trk["track_id"]))

    suggestions, rejected = _merge_suggestions(
        tracks,
        scene_cut_times=[cut["at_s"] for cut in scene_cuts],
        max_gap_s=float(max_merge_gap_s),
        distance_ratio=float(merge_distance_ratio),
        duplicate_iou=float(duplicate_iou),
        duplicate_frames=int(duplicate_frames),
    )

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
    return {
        "available": True,
        "method": METHOD,
        "window": {"t_start": round(t0, 6), "t_end": round(window_end, 6)},
        "fps": round(fps_value, 6),
        "tracks": tracks,
        "merge_suggestions": suggestions,
        "merge_rejected": rejected,
        "scene_cuts": scene_cuts,
        "breaks": window_breaks + primary_breaks,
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
    "track_window",
]
