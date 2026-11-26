"""逐车统计台账构建（spec 013）——纯函数、确定性、无 IO。

口径来自场景包 `StatisticsSpec`（`scenario/packs/flow_stats.py`）。输入是跟踪器产出的
逐轨迹检出点序列，输出台账行。**同一输入两次构建必须逐字段一致（含轨迹编号，SC-005）**。

设计边界（宪法）：
- 台账数字只来自这里的确定性计算；大模型（US4 裁决）只能对台账做带留痕的增量修正，
  永不生成计数；
- 停车判定是几何规则（速度阈值 + 碎段合并），不是模型结论。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class StopSegment:
    """一次停车段（≥ 最短时长的连续停留，碎段已合并）。"""

    start_s: float
    end_s: float
    duration_s: float

    def as_dict(self) -> dict:
        return {"start_s": round(self.start_s, 1), "end_s": round(self.end_s, 1),
                "duration_s": round(self.duration_s, 1)}


@dataclass
class TrackInput:
    """一条跟踪轨迹的检出点序列（已剔除预测点）。"""

    track_id: int
    class_name: str
    points: list[tuple[float, tuple[float, float, float, float], float]] = field(
        default_factory=list,
    )
    """(t_s, bbox(x,y,w,h), score)，按 t_s 升序。"""


@dataclass
class LedgerRow:
    """台账行：一辆车的统计事实。`crop`/`stop_crop` 由管线裁图后回填。"""

    vehicle_id: int
    class_name: str
    first_seen_s: float
    last_seen_s: float
    duration_s: float
    detections: int
    avg_conf: float
    stopped: bool
    stop_segments: list[StopSegment]
    total_stop_s: float
    crop: str = ""
    stop_crop: str = ""
    reviewed_by: str = ""
    review_note: str = ""

    def as_dict(self) -> dict:
        return {
            "vehicle_id": self.vehicle_id,
            "class": self.class_name,
            "first_seen_s": round(self.first_seen_s, 1),
            "last_seen_s": round(self.last_seen_s, 1),
            "duration_s": round(self.duration_s, 1),
            "detections": self.detections,
            "avg_conf": round(self.avg_conf, 2),
            "stopped": self.stopped,
            "stop_segments": [s.as_dict() for s in self.stop_segments],
            "total_stop_s": round(self.total_stop_s, 1),
            "crop": self.crop,
            "stop_crop": self.stop_crop,
            "reviewed_by": self.reviewed_by,
            "review_note": self.review_note,
        }


def stop_segments(
    points: list[tuple[float, tuple[float, float, float, float], float]],
    *,
    speed_ratio: float,
    min_stop_s: float,
    merge_gap_s: float,
    sample_interval: float,
) -> list[StopSegment]:
    """从单轨迹检出点序列算停车段（确定性）。

    - 停走判定：相邻采样质心位移 ≤ speed_ratio × bbox 对角线 / 秒；
    - 碎段合并：间隔 < merge_gap_s 的停留段并为一段（防跟车蠕行碎段）；
    - 成立条件：段时长（含首尾采样间隔）≥ min_stop_s。
    """
    raw: list[list[float]] = []
    cur: list[float] | None = None
    for a, b in zip(points, points[1:], strict=False):
        dt = b[0] - a[0]
        if dt <= 0:
            continue
        ax, ay, aw, ah = a[1]
        bx, by, bw, bh = b[1]
        dist = math.hypot(bx + bw / 2 - ax - aw / 2, by + bh / 2 - ay - ah / 2)
        diag = max(1.0, math.hypot(aw, ah))
        if dist / dt / diag <= speed_ratio:
            cur = [a[0], b[0]] if cur is None else [cur[0], b[0]]
        elif cur is not None:
            raw.append(cur)
            cur = None
    if cur is not None:
        raw.append(cur)

    merged: list[list[float]] = []
    for seg in raw:
        if merged and seg[0] - merged[-1][1] < merge_gap_s:
            merged[-1][1] = seg[1]
        else:
            merged.append(list(seg))
    return [
        StopSegment(start_s=s[0], end_s=s[1], duration_s=s[1] - s[0] + sample_interval)
        for s in merged
        if (s[1] - s[0] + sample_interval) >= min_stop_s
    ]


def build_ledger(
    tracks: list[TrackInput],
    *,
    sample_fps: float,
    speed_ratio: float = 0.10,
    min_stop_s: float = 3.0,
    merge_gap_s: float = 2.0,
    min_hits: int = 2,
    min_dets: int = 3,
) -> list[LedgerRow]:
    """把确认轨迹构建成台账（按 vehicle_id 升序）。确定性：同输入同输出。"""
    sample_interval = 1.0 / max(1e-6, sample_fps)
    rows: list[LedgerRow] = []
    for trk in tracks:
        pts = sorted(trk.points, key=lambda p: p[0])
        if len(pts) < min_dets or trk.track_id <= 0:
            continue
        if len(pts) < min_hits:
            continue
        segs = stop_segments(
            pts, speed_ratio=speed_ratio, min_stop_s=min_stop_s,
            merge_gap_s=merge_gap_s, sample_interval=sample_interval,
        )
        first_t, last_t = pts[0][0], pts[-1][0]
        rows.append(LedgerRow(
            vehicle_id=trk.track_id,
            class_name=trk.class_name,
            first_seen_s=first_t,
            last_seen_s=last_t,
            duration_s=last_t - first_t,
            detections=len(pts),
            avg_conf=sum(p[2] for p in pts) / len(pts),
            stopped=bool(segs),
            stop_segments=segs,
            total_stop_s=sum(s.duration_s for s in segs),
        ))
    rows.sort(key=lambda r: r.vehicle_id)
    return rows


def summary_of(rows: list[LedgerRow], *, min_stop_s: float) -> dict:
    """台账汇总（报告/聊天回答引用的唯一数字来源）。"""
    by_class: dict[str, int] = {}
    stopped_by_class: dict[str, int] = {}
    for r in rows:
        by_class[r.class_name] = by_class.get(r.class_name, 0) + 1
        if r.stopped:
            stopped_by_class[r.class_name] = stopped_by_class.get(r.class_name, 0) + 1
    stopped = [r for r in rows if r.stopped]
    return {
        "vehicle_count": len(rows),
        "by_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
        "stopped_count": len(stopped),
        "stopped_by_class": dict(sorted(stopped_by_class.items(), key=lambda kv: -kv[1])),
        "moving_only_count": len(rows) - len(stopped),
        "min_stop_s": min_stop_s,
    }


def suspect_pairs(
    tracks: list[TrackInput],
    *,
    max_gap_s: float = 3.0,
    max_center_dist_ratio: float = 1.2,
) -> list[tuple[int, int]]:
    """挑出"可疑轨迹对"（US4 裁决输入）：同类别、时间断档小、末/首帧质心接近。

    这是把大模型用在刀刃上的挑选器——只递证据，不做结论。确定性。
    """
    pairs: list[tuple[int, int]] = []
    ordered = [t for t in tracks if len(t.points) >= 2]
    ordered.sort(key=lambda t: t.track_id)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if a.class_name != b.class_name:
                continue
            gap = b.points[0][0] - a.points[-1][0]
            if not (0.0 < gap <= max_gap_s):
                continue
            ax, ay, aw, ah = a.points[-1][1]
            bx, by, bw, bh = b.points[0][1]
            diag = max(1.0, math.hypot(aw, ah))
            dist = math.hypot(bx + bw / 2 - ax - aw / 2, by + bh / 2 - ay - ah / 2)
            if dist <= max_center_dist_ratio * diag:
                pairs.append((a.track_id, b.track_id))
    return pairs
