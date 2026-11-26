"""轨迹后处理：把被打碎的 ID 拼回"一个人"。

**为什么需要**：2fps + 远场小目标（人高 25–35px）时，两次采样之间人已经走了十几像素，
IoU 关联很容易断；跟踪器 `lost_buffer_s=1.2` 一过就开新 ID。实测 19.3 秒铁路视频里
少量真人被拆成 **20 条轨迹 / 15 起事件**，客户会直接质疑系统稳定性。

这里做**事后拼接**（不改跟踪器本体，避免影响交通场景的既有行为）：
满足"时间接近 + 位置接近 + 尺度接近"的两段轨迹判为同一主体。

为什么不直接调大 IoU 阈值/lost_buffer：
- 调大盘会引入"两个人黏成一条轨"的反向错误，而且会改变 traffic 包已验证的行为；
- 事后拼接可以只在监测类管线启用，并且能如实报出"原始 N 条 → 合并后 M 条"。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence


@dataclass
class StitchedTrack:
    """拼接后的轨迹：points 来自若干原始轨迹，按时间排序。"""

    track_id: int
    points: list[Any]
    source_ids: list[int] = field(default_factory=list)

    @property
    def hits(self) -> int:
        return sum(1 for p in self.points if getattr(p, "detected", True))


def _feet(point: Any) -> tuple[float, float]:
    """脚点：框底边中点（与区域判定同一口径）。"""
    x, y, w, h = point.bbox
    return (x + w / 2.0, y + h)


def _height(point: Any) -> float:
    return float(point.bbox[3] or 0.0)


def _close_enough(last: Any, first: Any, *, max_dist_ratio: float, size_ratio: float) -> bool:
    """两条轨迹能否接上：位置接近 + 尺度接近。"""
    lx, ly = _feet(last)
    fx, fy = _feet(first)
    lh, fh = _height(last), _height(first)
    if lh <= 0 or fh <= 0:
        return False
    scale = (lh + fh) / 2.0
    ratio = max(lh, fh) / max(1e-6, min(lh, fh))
    if ratio > size_ratio:
        return False
    dist = ((lx - fx) ** 2 + (ly - fy) ** 2) ** 0.5
    return dist <= max_dist_ratio * scale


def stitch_tracks(
    tracks: Sequence[Any],
    *,
    max_gap_s: float = 2.0,
    max_dist_ratio: float = 3.0,
    size_ratio: float = 1.8,
) -> list[StitchedTrack]:
    """把时间相邻、位置/尺度连续的两段轨迹合并。

    参数取值的依据（19.3s 铁路实测 + 常识）：
    - `max_gap_s=2.0`：跟踪器 max_lost 4s，但断掉 2 秒以上的人多半真的走了/被挡死；
    - `max_dist_ratio=3.0`：允许 3 个"人高"的位移（2fps 下快步走 ≈ 1–2 个人高）；
    - `size_ratio=1.8`：同一个人靠近镜头时会变大，但不会突然大两倍。
    """
    ordered = sorted(tracks, key=lambda t: (t.points[0].t_s if t.points else 0.0, t.track_id))
    groups: list[StitchedTrack] = []
    for tr in ordered:
        if not tr.points:
            continue
        first = tr.points[0]
        best: StitchedTrack | None = None
        best_gap = float("inf")
        for g in groups:
            last = g.points[-1]
            gap = float(first.t_s) - float(last.t_s)
            if gap < -1e-6 or gap > max_gap_s:
                continue
            if _close_enough(last, first, max_dist_ratio=max_dist_ratio, size_ratio=size_ratio):
                if gap < best_gap:
                    best, best_gap = g, gap
        if best is None:
            groups.append(StitchedTrack(track_id=int(tr.track_id), points=list(tr.points),
                                        source_ids=[int(tr.track_id)]))
        else:
            best.points.extend(tr.points)
            best.points.sort(key=lambda p: float(p.t_s))
            best.source_ids.append(int(tr.track_id))
            best.track_id = min(best.track_id, int(tr.track_id))
    groups.sort(key=lambda g: g.track_id)
    return groups


def merge_stats(before: int, after: int) -> dict[str, int]:
    """给报告用的计数（不夸大：两个数都留着）。"""
    return {"tracks_raw": int(before), "tracks_merged": int(after),
            "merged_away": max(0, int(before) - int(after))}


def _overlap_seconds(a: StitchedTrack, b: StitchedTrack) -> float:
    a0, a1 = float(a.points[0].t_s), float(a.points[-1].t_s)
    b0, b1 = float(b.points[0].t_s), float(b.points[-1].t_s)
    return max(0.0, min(a1, b1) - max(a0, b0))


def _near_in_time(a: StitchedTrack, b: StitchedTrack, *, ratio: float) -> bool:
    """在重叠时段里抽点比较：脚点平均距离 ≤ ratio × 平均人高。"""
    by_b = {}
    for p in b.points:
        by_b[round(float(p.t_s), 1)] = p
    dists: list[float] = []
    heights: list[float] = []
    for p in a.points:
        q = by_b.get(round(float(p.t_s), 1))
        if q is None:
            continue
        ax, ay = _feet(p)
        bx, by = _feet(q)
        dists.append(((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5)
        heights.append((_height(p) + _height(q)) / 2.0)
    if len(dists) < 2:
        return False
    mean_h = sum(heights) / len(heights)
    if mean_h <= 0:
        return False
    return (sum(dists) / len(dists)) <= ratio * mean_h


def merge_concurrent(
    groups: Sequence[StitchedTrack],
    *,
    min_overlap_s: float = 0.5,
    dist_ratio: float = 1.0,
) -> list[StitchedTrack]:
    """合并**同时存在且位置几乎重合**的轨迹（重复检测，而非同一个人分两段）。

    2fps + 切片检测下，同一个人可能被同时检成两个框（整体框 + 局部框），
    跟踪器会并行维护两条轨；`stitch_tracks` 只处理"前后断档"，处理不了这种情况。
    """
    remaining = [g for g in groups if g.points]
    merged: list[StitchedTrack] = []
    while remaining:
        cur = remaining.pop(0)
        changed = True
        while changed:
            changed = False
            for idx, other in enumerate(remaining):
                if _overlap_seconds(cur, other) < min_overlap_s:
                    continue
                if not _near_in_time(cur, other, ratio=dist_ratio):
                    continue
                by_t: dict[float, Any] = {}
                for p in list(cur.points) + list(other.points):
                    key = round(float(p.t_s), 1)
                    prev = by_t.get(key)
                    if prev is None or float(getattr(p, "score", 0.0)) > float(
                            getattr(prev, "score", 0.0)):
                        by_t[key] = p
                cur = StitchedTrack(
                    track_id=min(cur.track_id, other.track_id),
                    points=[by_t[k] for k in sorted(by_t)],
                    source_ids=cur.source_ids + other.source_ids,
                )
                remaining.pop(idx)
                changed = True
                break
        merged.append(cur)
    merged.sort(key=lambda g: g.track_id)
    return merged
