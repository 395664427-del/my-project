"""区域判定纯函数（spec 014，US1）。

与 013 的 perception/stats.py 同定位：无 IO、同输入同输出（宪法质量门），
全部阈值由调用方注入（ZoneIntrusionSpec / ZoneSpec 任务参数）。

几何口径：
- 包含判定用 bbox 底部中心点（脚点 `(x+w/2, y+h)`）——远场小框对多边形边界
  抖动敏感，脚点在原型实测中最稳（research R3）；
- 射线法实现，不依赖 cv2，便于无 OpenCV 环境的单测。

事件口径（FR-004）：
- 迟滞：区域段内检出/滑行点连续计数，True 段之间间隔 ≤ merge_gap_samples 个
  False 采样时合并（遮挡/瞬时丢检不拆事件）；
- 滞留：合并段时长（末 True − 首 True）≥ min_dwell_s 才成立；
- 风险分级（FR-008）：事件区间与列车候选区间相交（±risk_tolerance_s）——
  confirmed（已确认在场）> suspected（信号触发未复核）> ""（被否决区间不产生
  任何列车状态）。判定基于时间区间而非检出点，遮挡断点不丢高风险标记。
"""

from __future__ import annotations

Point = tuple[float, float]
Polygon = list[Point]


def point_in_zone(pt: Point, polygon: Polygon) -> bool:
    """射线法：点是否在多边形内（边界按内部处理）。"""
    if len(polygon) < 3:
        return False
    x, y = pt
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xin:
                inside = not inside
        elif y1 == y2 == y and min(x1, x2) <= x <= max(x1, x2):
            return True
    return inside


def zone_segments(
    flags: list[bool], *, merge_gap_samples: int
) -> list[tuple[int, int]]:
    """布尔序列 → 合并后的 True 段 `[start, end]` 闭区间（索引）。

    True 段之间连续 False 的个数 ≤ merge_gap_samples 时合并（FR-004）。
    """
    runs: list[tuple[int, int]] = []
    start: int | None = None
    last_true: int | None = None
    for i, f in enumerate(flags):
        if not f:
            continue
        if start is None:
            start = i
        elif last_true is not None and i - last_true > merge_gap_samples + 1:
            runs.append((start, last_true))
            start = i
        last_true = i
    if start is not None:
        runs.append((start, last_true if last_true is not None else start))
    return runs


def events_from_track(
    pts: list[tuple[float, bool]],
    *,
    min_dwell_s: float,
    merge_gap_samples: int,
    risk_fn=None,
) -> list[dict]:
    """单条轨迹的采样点 `[(t_s, in_zone)]` → 闯入事件列表。

    `risk_fn(t)` 返回时刻 t 的列车重叠态（confirmed/suspected/""），
    由管线注入（依赖列车区间与裁决结果）；None 表示不判风险。
    返回事件按时间排序：`{t_enter, t_exit, dwell_s, train_state}`。
    """
    flags = [bool(inz) for _, inz in pts]
    times = [t for t, _ in pts]
    out: list[dict] = []
    for a, b in zone_segments(flags, merge_gap_samples=merge_gap_samples):
        ta, tb = times[a], times[b]
        dwell = tb - ta
        if dwell < min_dwell_s:
            continue
        state = ""
        if risk_fn is not None:
            states = {risk_fn(t) for t in times[a : b + 1]}
            state = "confirmed" if "confirmed" in states else (
                "suspected" if "suspected" in states else ""
            )
        out.append(
            {
                "t_enter": round(ta, 2),
                "t_exit": round(tb, 2),
                "dwell_s": round(dwell, 2),
                "train_state": state,
            }
        )
    return out


def interval_intersects(
    ta: float, tb: float, start: float, end: float, tolerance_s: float
) -> bool:
    """两个时间区间是否相交（±tolerance_s 容差）。"""
    return ta <= end + tolerance_s and tb >= start - tolerance_s


def event_train_state(
    ta: float,
    tb: float,
    runs: list[dict],
    tolerance_s: float = 1.0,
) -> str:
    """事件区间 `[ta, tb]` 与列车候选区间的风险分级（FR-008）。

    `runs`：`{"start", "end", "confirmed"}` 列表——confirmed 为 True（已确认在
    场）/False（已否决）/None（未复核）。被否决区间不产生任何列车状态；
    未复核区间相交 → suspected；已确认区间相交 → confirmed（优先级最高）。
    """
    best = ""
    for r in runs:
        if not interval_intersects(ta, tb, r["start"], r["end"], tolerance_s):
            continue
        if r["confirmed"] is True:
            return "confirmed"
        if r["confirmed"] is None:
            best = "suspected"
    return best
