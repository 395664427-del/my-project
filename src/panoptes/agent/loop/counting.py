"""计数工具（T152 / FR-043/044/045）：从检测结果产出**实例清单**，而不是一个数字。

三条纪律（写在代码里）：

1. **无判据不计数**：`criterion` 为空 → 只返回候选（每帧看到了什么），`count` 字段不出现；
2. **每个实例要有测量判据**：`measurement{value, unit, method, validity}`，证据帧（时间 + 框）随实例返回；
3. **措辞不能说满**：有未看区间时写“窗口内观察到 N 次”，并列出未看区间；永远不写“共 N 次”。

本模块是纯函数：输入检测列表（`{t, label, bbox:[x,y,w,h], confidence}`），输出可序列化载荷；
不读视频、不调模型、不碰 DB。检测由运行时（YOLOX）完成，渲染/截图由 `media_tools` 完成。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

#: 051 follow-up: the fragment-merge log is a diagnostic array carried in the tool
#: result; on dense windows it exceeded the 041 generic 256-item array cap
#: (array_items:$.payload.result.merge.log) and the whole invocation was rejected.
#: Bound it at the source (the conservative trace contract keeps generic arrays
#: fail-closed); explicit truncation meta keeps the model-facing result honest.
_MERGE_LOG_LIMIT = 200


def _merge_block(before: int, after: int, merge_log: list, ordinal_map: dict) -> dict:
    block = {
        "before": before, "after": after,
        "rule": "iou/center + fragment merge",
        "log": merge_log[:_MERGE_LOG_LIMIT],
        "ordinal_map": ordinal_map,
    }
    if len(merge_log) > _MERGE_LOG_LIMIT:
        block["log_total"] = len(merge_log)
        block["log_truncated"] = True
    return block

#: 支持的测量判据（FR-043 的封闭枚举；新增判据必须同时补测试与文档）。
CRITERIA: tuple[str, ...] = ("trajectory", "direction_reversal", "dwell")

#: 默认参数（可在调用时覆盖；写在这里便于评测复现）。
DEFAULT_IOU = 0.3
DEFAULT_MAX_GAP_S = 0.8
DEFAULT_MIN_DWELL_S = 1.0
DEFAULT_MIN_DX_PX = 20.0


def _msg(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def _fail(reason: str, zh: str, en: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "reason": reason, "message": _msg(zh, en), **extra}


def _bbox(raw: Any) -> list[float] | None:
    try:
        values = [float(v) for v in (raw or [])]
    except (TypeError, ValueError):
        return None
    if len(values) != 4 or values[2] <= 0 or values[3] <= 0:
        return None
    return values


def _iou(a: Sequence[float], b: Sequence[float]) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1 = max(ax, bx)
    y1 = max(ay, by)
    x2 = min(ax + aw, bx + bw)
    y2 = min(ay + ah, by + bh)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _center(box: Sequence[float]) -> tuple[float, float]:
    return (box[0] + box[2] / 2.0, box[1] + box[3] / 2.0)


@dataclass
class Track:
    """一条候选轨迹（按 IoU/中心距关联的检测序列）。"""

    track_id: int
    label: str
    points: list[dict[str, Any]] = field(default_factory=list)

    @property
    def first_t(self) -> float:
        return float(self.points[0]["t"]) if self.points else 0.0

    @property
    def last_t(self) -> float:
        return float(self.points[-1]["t"]) if self.points else 0.0

    @property
    def hits(self) -> int:
        return len(self.points)

    @property
    def median_h(self) -> float:
        heights = sorted(float(p["bbox"][3]) for p in self.points)
        return heights[len(heights) // 2] if heights else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {"track_id": self.track_id, "label": self.label,
                "first_t": round(self.first_t, 3), "last_t": round(self.last_t, 3),
                "hits": self.hits, "points": list(self.points)}


def _normalize(detections: Iterable[Mapping[str, Any]], label: str) -> list[dict[str, Any]]:
    wanted = str(label or "").strip().lower()
    out: list[dict[str, Any]] = []
    for item in detections or []:
        if not isinstance(item, Mapping):
            continue
        name = str(item.get("label") or "").strip().lower()
        if wanted and name != wanted:
            continue
        box = _bbox(item.get("bbox"))
        if box is None:
            continue
        try:
            t_s = float(item.get("t") or 0.0)
        except (TypeError, ValueError):
            continue
        out.append({"t": round(t_s, 3), "label": name, "bbox": box,
                    "confidence": round(float(item.get("confidence") or 0.0), 3)})
    out.sort(key=lambda row: (row["t"], row["bbox"][0]))
    return out


def build_tracks(detections: Iterable[Mapping[str, Any]], *, label: str,
                 iou_threshold: float = DEFAULT_IOU,
                 max_gap_s: float = DEFAULT_MAX_GAP_S) -> list[Track]:
    """按时间顺序做贪心关联：IoU 优先，其次中心距（≤ 1.5 倍框高）。"""
    rows = _normalize(detections, label)
    tracks: list[Track] = []
    active: list[Track] = []
    next_id = 1
    for row in rows:
        t_s = float(row["t"])
        active = [track for track in active if t_s - track.last_t <= max_gap_s]
        best: tuple[float, Track] | None = None
        for track in active:
            last = track.points[-1]["bbox"]
            score = _iou(last, row["bbox"])
            if score <= 0:
                cx1, cy1 = _center(last)
                cx2, cy2 = _center(row["bbox"])
                dist = math.hypot(cx1 - cx2, cy1 - cy2)
                limit = 1.5 * max(float(last[3]), float(row["bbox"][3]))
                score = 0.001 * max(0.0, 1.0 - dist / max(1.0, limit))
            if score > (best[0] if best else 0.0):
                best = (score, track)
        if best is not None and best[0] >= iou_threshold:
            best[1].points.append(row)
        else:
            track = Track(track_id=next_id, label=row["label"], points=[row])
            next_id += 1
            tracks.append(track)
            active.append(track)
    return tracks


def _can_merge(a: Track, b: Track, *, max_gap_s: float) -> bool:
    if a.label != b.label or a.points[-1]["t"] >= b.points[0]["t"]:
        return False
    gap = b.first_t - a.last_t
    if gap > 2.0 * max_gap_s:
        return False
    ax, ay = _center(a.points[-1]["bbox"])
    bx, by = _center(b.points[0]["bbox"])
    limit = 1.5 * max(a.median_h, b.median_h, 1.0)
    return math.hypot(ax - bx, ay - by) <= limit


def merge_fragments(tracks: list[Track], *, max_gap_s: float = DEFAULT_MAX_GAP_S
                    ) -> tuple[list[Track], list[dict[str, Any]]]:
    """合并“同一目标被检测断档切成两段”的轨迹；保留合并前后映射（FR-046）。"""
    ordered = sorted(tracks, key=lambda track: (track.first_t, track.track_id))
    merged: list[Track] = []
    merge_log: list[dict[str, Any]] = []
    for track in ordered:
        target = next((item for item in reversed(merged)
                       if _can_merge(item, track, max_gap_s=max_gap_s)), None)
        if target is None:
            merged.append(Track(track_id=track.track_id, label=track.label,
                                points=list(track.points)))
            continue
        before = [target.track_id, track.track_id]
        target.points.extend(track.points)
        target.points.sort(key=lambda row: float(row["t"]))
        merge_log.append({"before": before, "after": target.track_id,
                          "rule": "gap<=2*max_gap 且中心距<=1.5 倍框高"})
    return merged, merge_log


def direction_reversals(points: Sequence[Mapping[str, Any]], *, axis: str = "x",
                        min_dx: float = DEFAULT_MIN_DX_PX) -> list[dict[str, Any]]:
    """球路方向反转（网球“击打”的确定性判据）：相邻位移的符号翻转 ≥ `min_dx`。

    只回答“轨迹在这里反向/被击打”，**不回答是谁打的**——没有人体关联就不编。
    """
    index = 0 if str(axis).lower() == "x" else 1
    samples = sorted((dict(p) for p in points or []), key=lambda row: float(row["t"]))
    reversals: list[dict[str, Any]] = []
    prev_sign = 0
    prev_dx = 0.0
    for left, right in zip(samples, samples[1:], strict=False):
        dx = float(right["bbox"][index]) - float(left["bbox"][index])
        sign = 1 if dx > 0 else -1 if dx < 0 else 0
        if sign == 0:
            continue
        if prev_sign and sign != prev_sign and abs(dx) + abs(prev_dx) >= min_dx:
            reversals.append({
                "t": round((float(left["t"]) + float(right["t"])) / 2.0, 3),
                "from": "right" if prev_sign > 0 else "left",
                "to": "right" if sign > 0 else "left",
                "dx_px": round(abs(dx), 2),
                "evidence": [{"t": round(float(left["t"]), 3), "bbox": left["bbox"]},
                             {"t": round(float(right["t"]), 3), "bbox": right["bbox"]}],
            })
        prev_sign, prev_dx = sign, dx
    return reversals


def _validity(hits: int) -> str:
    return "valid" if hits >= 2 else "weak"


def _instance(track: Track, *, criterion: str, measurement: Mapping[str, Any]
              ) -> dict[str, Any]:
    return {
        "instance_id": f"inst_{track.track_id:03d}",
        "label": track.label,
        "t_start": round(track.first_t, 3),
        "t_end": round(track.last_t, 3),
        "hits": track.hits,
        "measurement": dict(measurement),
        "evidence": [{"t": round(float(p["t"]), 3), "bbox": p["bbox"]}
                     for p in track.points[:6]],
    }


def _unseen_note(unseen: Sequence[Mapping[str, Any]] | None) -> tuple[str, str, list[str]]:
    spans = []
    for gap in unseen or []:
        try:
            spans.append(f"{float(gap.get('t_start') or 0):.1f}–{float(gap.get('t_end') or 0):.1f}s")
        except (TypeError, ValueError):
            continue
    if not spans:
        return ("", "", [])
    zh = "；未看区间：" + "、".join(spans[:8]) + "，这些区间不能当作“没有”"
    en = "; unseen spans: " + ", ".join(spans[:8]) + " — these cannot be treated as absence"
    return zh, en, spans[:8]


def _candidates(detections: list[dict[str, Any]], *, label: str) -> dict[str, Any]:
    per_frame: dict[float, list[dict[str, Any]]] = {}
    for row in detections:
        per_frame.setdefault(float(row["t"]), []).append(row)
    rows = [{"t": t_s, "count": len(items),
             "boxes": [{"bbox": item["bbox"], "confidence": item["confidence"]}
                       for item in items[:12]]}
            for t_s, items in sorted(per_frame.items())]
    return {
        "label": label,
        "frames_with_hits": len(rows),
        "per_frame": rows,
        "note": _msg("没有测量判据：只给候选检测，不给计数。",
                     "No measurement criterion: candidates only, no count."),
    }


def count_instances(
    detections: Iterable[Mapping[str, Any]], *, label: str,
    criterion: str = "", window: Sequence[float] | None = None,
    unseen: Sequence[Mapping[str, Any]] | None = None,
    min_hits: int = 2, iou_threshold: float = DEFAULT_IOU,
    max_gap_s: float = DEFAULT_MAX_GAP_S,
    min_dwell_s: float = DEFAULT_MIN_DWELL_S,
    min_dx_px: float = DEFAULT_MIN_DX_PX,
    axis: str = "x",
    sampling: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """把检测列表变成实例清单（或候选）；返回可序列化载荷。"""
    rows = _normalize(detections, label)
    t0 = float(window[0]) if window else (rows[0]["t"] if rows else 0.0)
    t1 = float(window[1]) if window and len(window) > 1 else (rows[-1]["t"] if rows else 0.0)
    sample = dict(sampling or {})
    base = {"label": str(label or ""), "window": [round(t0, 3), round(t1, 3)],
            "detections": len(rows), "method": "coco_detection + iou_tracking",
            "sampling": sample}
    sample_fps = float(sample.get("fps") or 0.0)
    sample_note_zh = (f"采样 {int(sample.get('frames') or 0)} 帧（约 {sample_fps:.1f} fps）；"
                      "采样越稀，越容易把同一目标算成多个实例。" if sample else "")
    sample_note_en = (f"Sampled {int(sample.get('frames') or 0)} frames (~{sample_fps:.1f} fps); "
                      "sparser sampling is more likely to split one target into several instances."
                      if sample else "")
    if not rows:
        return {**base, "ok": True, "count": None, "candidates": _candidates([], label=label),
                "statement": _msg("窗口内没有检测到该目标；这不代表目标不存在。",
                                  "No such target was detected in the window; this is not "
                                  "evidence of absence."),
                "limitations": ["detector_miss_possible"]}
    code = str(criterion or "").strip().lower()
    if not code:
        return {**base, "ok": True, "count": None,
                "candidates": _candidates(rows, label=label),
                "statement": _msg(
                    "没有测量判据，只给候选检测，不给数字；请给判据"
                    "（trajectory / direction_reversal / dwell）。",
                    "No measurement criterion, so only candidate detections are reported "
                    "and no number is given; pass trajectory / direction_reversal / dwell."),
                "limitations": ["criterion_missing"]}
    if code not in CRITERIA:
        return _fail("criterion_invalid",
                     f"不支持的判据 {code!r}；可选：{', '.join(CRITERIA)}。",
                     f"Unsupported criterion {code!r}; choose from: {', '.join(CRITERIA)}.",
                     supported=list(CRITERIA))

    tracks = build_tracks(rows, label=label, iou_threshold=iou_threshold,
                          max_gap_s=max_gap_s)
    merged, merge_log = merge_fragments(tracks, max_gap_s=max_gap_s)
    ordinal_map = {str(track.track_id): f"inst_{track.track_id:03d}" for track in merged}

    if code == "direction_reversal":
        per_track_reversals = [
            (track, item)
            for track in merged
            for item in direction_reversals(track.points, axis=axis, min_dx=min_dx_px)
        ]
        per_track_reversals.sort(key=lambda pair: float(pair[1]["t"]))
        instances = [{
            "instance_id": f"inst_rev_{index + 1:03d}",
            "track_id": track.track_id,
            "label": str(label or ""),
            "t": item["t"],
            "from": item["from"],
            "to": item["to"],
            "measurement": {"value": item["dx_px"], "unit": "px",
                            "method": "direction_reversal_v1", "validity": "valid"},
            "evidence": item["evidence"],
        } for index, (track, item) in enumerate(per_track_reversals)]
        zh_extra, en_extra, spans = _unseen_note(unseen)
        statement = _msg(
            f"窗口内观察到 {len(instances)} 次方向反转（每次反转计 1 次）；"
            f"判据：相邻位移符号翻转且累计 |dx| ≥ {min_dx_px:g}px。"
            "只说明轨迹在该时刻反向，**不说明是谁击打的**。" + sample_note_zh + zh_extra,
            f"Observed {len(instances)} direction reversals inside the window (each reversal "
            f"counts once); criterion: sign flip of consecutive dx with |dx| >= {min_dx_px:g}px. "
            "It says the trajectory reversed, not who hit it." + sample_note_en + en_extra)
        return {**base, "ok": True, "criterion": code, "count": len(instances),
                "cross_track_instance_count": 0,
                "instances": instances,
                "merge": _merge_block(len(tracks), len(merged), merge_log, ordinal_map),
                "statement": statement, "unseen": spans,
                "limitations": ["direction_only_no_actor", "uniform_sampling_misses_short_events"]
                + (["sampling_below_2fps"] if sample_fps and sample_fps < 2.0 else [])}

    instances: list[dict[str, Any]] = []
    fragments: list[dict[str, Any]] = []
    for track in merged:
        duration = track.last_t - track.first_t
        if code == "dwell" and duration < float(min_dwell_s):
            fragments.append(track.as_dict())
            continue
        if track.hits < max(1, int(min_hits)):
            fragments.append(track.as_dict())
            continue
        measurement = {
            "value": round(duration, 3) if code == "dwell" else track.hits,
            "unit": "s" if code == "dwell" else "frames",
            "method": "dwell_duration_v1" if code == "dwell" else "track_continuity_v1",
            "validity": _validity(track.hits),
        }
        instances.append(_instance(track, criterion=code, measurement=measurement))

    zh_extra, en_extra, spans = _unseen_note(unseen)
    criterion_text = {
        "trajectory": f"连续检测 ≥{max(1, int(min_hits))} 帧且按 IoU 关联",
        "dwell": f"同一目标连续可见 ≥{float(min_dwell_s):g}s",
        "direction_reversal": f"方向反转且 |dx| ≥ {min_dx_px:g}px",
    }[code]
    statement = _msg(
        f"窗口内观察到 {len(instances)} 个实例；判据：{criterion_text}。"
        f"合并规则：断档 ≤{2 * max_gap_s:.1f}s 且中心距 ≤1.5 倍框高。{sample_note_zh}"
        "检测器会漏检，遮挡时可能把同一目标拆成多个实例（已在 instances 中保留证据供复核）。"
        + zh_extra,
        f"Observed {len(instances)} instances inside the window; criterion: {criterion_text}. "
        f"Merge rule: gap <= {2 * max_gap_s:.1f}s and center distance <= 1.5x box height. "
        f"{sample_note_en}Detectors miss targets and occlusion can split one target into several "
        "instances (evidence is kept for review)." + en_extra)
    return {**base, "ok": True, "criterion": code, "count": len(instances),
            "instances": instances, "fragments": fragments,
            "merge": _merge_block(len(tracks), len(merged), merge_log, ordinal_map),
            "statement": statement, "unseen": spans,
            "limitations": ["detector_miss_possible", "occlusion_can_split_instances",
                            "uniform_sampling_misses_short_events"]
            + (["sampling_below_2fps"] if sample_fps and sample_fps < 2.0 else [])}


__all__ = [
    "CRITERIA",
    "DEFAULT_IOU",
    "DEFAULT_MAX_GAP_S",
    "DEFAULT_MIN_DWELL_S",
    "DEFAULT_MIN_DX_PX",
    "Track",
    "build_tracks",
    "count_instances",
    "direction_reversals",
    "merge_fragments",
]
