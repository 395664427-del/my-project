"""L4 判据收口：接触/险情/正常的**物理判据**（FR-027）。

输入是三个测量模块的物理读数（冲击标志、终点间隙、间隙曲线），输出是
`MeasurementVerdict` 三值之一。**这不是事件定性**：本模块不产出、也不允许产出
"交通事故/事故/追尾"这类领域事件名——领域含义由上层场景包与报告措辞负责
（宪法 Principle II 的通道纪律）。

固定判据（设计文档 §4 P4 / spec FR-027 原文）：
- **碰撞** = 位移曲线存在冲击型转折 **且** 间隙归零（`gap_px_end <= gap_zero_tol`）；
- **险情** = 间隙未归零但急剧缩小；
- **正常** = 平滑无突变。

判据的边界取舍（规格未逐条写明、由本实现固定并测试）：
1. **冲击但间隙未归零 → 必须 `near_miss`**（T066 防误定型）：2D 画面上"看起来碰上了"
   不等于接触（教训 11），没有间隙归零这一硬证据就不许收口成碰撞。
2. **冲击但间隙测不到**（`gap_px_end is None`，如低对比度退化）→ `near_miss`。
   缺证据 ≠ 无接触（宪法 V），只能交人工复核。
3. **无冲击但间隙归零**（缓慢贴靠后停住）→ `near_miss`：固定判据要求"且间隙归零"，
   缺冲击转折同样不许收口成碰撞；而"间隙实测为 0"又绝不能报"正常"，只能落入
   中间档。宁可多一次人工复核，也不要一次误定型（宪法 Principle V）。
4. 间隙"急剧缩小"两条路径取**或**：末值 < 首值 × (1 - `shrink_ratio`)（相对口径，
   抗绝对尺度差异），或末端变化率为负且把该速率外推到整段能覆盖首值的
   `shrink_ratio`（趋势口径，捕捉"末段刚加速收窄但总缩幅还不大"的情形）。
"""

from __future__ import annotations

import math

import numpy as np

from ..models.evidence import MeasurementVerdict
from ..signals.phase_correlate import shrink_series


def measure_verdict(
    *,
    impact: bool,
    gap_px_end: float | None,
    gap_series=None,
    gap_px_min: float | None = None,
    gap_zero_tol: float = 2.0,
    shrink_ratio: float = 0.5,
) -> MeasurementVerdict:
    """按固定判据给出物理结论。

    Args:
        impact: 位移曲线是否检出冲击型转折（`track.detect_impact`）。
        gap_px_end: 终点间隙（像素）；`None` 表示间隙未测到（退化）。
            传 `nan` 与 `None` 同义（防御性处理：nan 不参与比较）。
        gap_series: 间隙-时间曲线（像素），用于"急剧缩小"判定；可为 `None`。
        gap_px_min: 全程最小间隙；碰撞后两车分开时，终点间隙会重新变大，
            必须用最小间隙收口。未提供时回退到 `gap_px_end`（旧行为）。
        gap_zero_tol: 归零容差（像素）。1-2px 是"亚像素抖动 + 抗锯齿边缘"的量级：
            比它更小会把真实接触判成未接触，更大则会把"贴到只剩一条缝"写成碰撞。
        shrink_ratio: "急剧缩小"的相对幅度门槛（默认 0.5，即缩掉一半以上）。

    Returns:
        `MeasurementVerdict` 三值之一。同一输入必得同一输出。
    """
    if gap_zero_tol < 0:
        raise ValueError(f"gap_zero_tol 必须非负，得到 {gap_zero_tol}")
    if not 0.0 <= shrink_ratio < 1.0:
        raise ValueError(f"shrink_ratio 必须落在 [0,1)，得到 {shrink_ratio}")

    end: float | None = None
    if gap_px_end is not None:
        try:
            value = float(gap_px_end)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"gap_px_end 必须是数值或 None，得到 {gap_px_end!r}") from exc
        if not math.isfinite(value):
            raise ValueError(f"gap_px_end 必须是有限值或 None，得到 {gap_px_end!r}")
        end = value

    gap: np.ndarray | None = None
    if gap_series is not None:
        arr = np.asarray(gap_series, dtype=np.float64).ravel()
        arr = arr[np.isfinite(arr)]  # 非有限样本不参与判据，宁缺毋滥
        if arr.size:
            gap = arr

    min_gap: float | None = None
    if gap_px_min is not None:
        try:
            value = float(gap_px_min)
        except (TypeError, ValueError):
            value = float("nan")
        if math.isfinite(value):
            min_gap = value
    if min_gap is not None:
        gap_zeroed = min_gap <= gap_zero_tol
    else:
        gap_zeroed = end is not None and end <= gap_zero_tol

    if impact:
        return (
            MeasurementVerdict.COLLISION if gap_zeroed else MeasurementVerdict.NEAR_MISS
        )

    shrinking = False
    if gap is not None and gap.size >= 2:
        first, last = float(gap[0]), float(gap[-1])
        scale = max(abs(first), gap_zero_tol)
        if first > 0.0 and last < first * (1.0 - shrink_ratio):
            shrinking = True
        else:
            _, rate = shrink_series(gap)
            if rate < 0.0 and abs(rate) * (gap.size - 1) >= shrink_ratio * scale:
                shrinking = True

    if shrinking or gap_zeroed:
        return MeasurementVerdict.NEAR_MISS
    return MeasurementVerdict.NORMAL
