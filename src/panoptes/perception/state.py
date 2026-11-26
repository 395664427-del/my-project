"""确定性状态变化检测（012 T072；US4）。

信号灯变色、灯灭、卷帘门落下这类问题不需要大模型：对 ROI 做均值/直方图序列，
找出显著跳变点，返回“前后状态 + 变化时刻”。颜色命名只是显示标签，判定以
数值跳变为准；模型口供不能覆盖这里的测量。

纯本地、零 token；同一输入必得同一输出（宪法质量门）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

_COLORS = (
    ("red", (220, 40, 40)),
    ("green", (40, 200, 80)),
    ("blue", (40, 90, 220)),
    ("yellow", (230, 200, 40)),
    ("white", (235, 235, 235)),
    ("black", (20, 20, 20)),
    ("gray", (128, 128, 128)),
)


@dataclass
class StateChange:
    t_s: float
    before: str
    after: str
    before_rgb: list[float]
    after_rgb: list[float]
    delta: float

    def as_dict(self) -> dict:
        return {
            "t_s": round(float(self.t_s), 3),
            "before": self.before, "after": self.after,
            "before_rgb": [round(value, 1) for value in self.before_rgb],
            "after_rgb": [round(value, 1) for value in self.after_rgb],
            "delta": round(float(self.delta), 4),
        }


@dataclass
class StateSeriesResult:
    changes: list[StateChange] = field(default_factory=list)
    samples: int = 0
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"changes": [item.as_dict() for item in self.changes],
                "samples": self.samples, "notes": list(self.notes)}


def classify_color(rgb: list[float] | tuple[float, ...]) -> str:
    red, green, blue = (float(rgb[0]), float(rgb[1]), float(rgb[2]))
    best, distance = "unknown", float("inf")
    for name, (r, g, b) in _COLORS:
        value = (red - r) ** 2 + (green - g) ** 2 + (blue - b) ** 2
        if value < distance:
            best, distance = name, value
    # 过暗/过饱和都可能是噪声，不硬命名。
    if max(red, green, blue) < 15:
        return "black"
    if distance > 3 * 255 ** 2:
        return "unknown"
    return best


def detect_changes(series: list[tuple[float, tuple[float, float, float]]], *,
                   threshold: float = 45.0, min_gap_s: float = 0.5) -> StateSeriesResult:
    """从 `(t, (r,g,b))` 序列找跳变；阈值以欧氏距离计（0–441）。"""
    result = StateSeriesResult(samples=len(series or []))
    cleaned = [(float(t), tuple(float(v) for v in rgb))
               for t, rgb in (series or []) if rgb is not None]
    if len(cleaned) < 2:
        result.notes.append("samples_insufficient")
        return result
    last_change_t: float | None = None
    for (_t0, rgb0), (t1, rgb1) in zip(cleaned, cleaned[1:], strict=False):
        delta = sum((a - b) ** 2 for a, b in zip(rgb0, rgb1, strict=False)) ** 0.5
        if delta < threshold:
            continue
        if last_change_t is not None and t1 - last_change_t < min_gap_s:
            continue
        result.changes.append(StateChange(
            t_s=t1, before=classify_color(rgb0), after=classify_color(rgb1),
            before_rgb=list(rgb0), after_rgb=list(rgb1), delta=delta))
        last_change_t = t1
    if not result.changes:
        result.notes.append("no_significant_change")
    return result


def series_from_frames(frames, *, roi: tuple[int, int, int, int] | None = None,
                       times: list[float] | None = None) -> list[tuple[float, tuple[float, float, float]]]:
    """把 ROI 均值序列化；`frames` 为 BGR ndarray 列表（OpenCV 顺序）。"""
    import numpy as np

    out: list[tuple[float, tuple[float, float, float]]] = []
    for index, frame in enumerate(frames or []):
        if frame is None:
            continue
        array = np.asarray(frame)
        if roi is not None:
            x0, y0, x1, y1 = roi
            array = array[max(0, y0):max(0, y1), max(0, x0):max(0, x1)]
        if array.size == 0:
            continue
        mean = array.reshape(-1, array.shape[-1] if array.ndim == 3 else 1).mean(axis=0)
        if len(mean) >= 3:
            blue, green, red = float(mean[0]), float(mean[1]), float(mean[2])
        else:
            blue = green = red = float(mean[0])
        t = float(times[index]) if times and index < len(times) else float(index)
        out.append((t, (red, green, blue)))
    return out
