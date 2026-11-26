"""单位类型（F0）：时间用整数微秒，空间用像素/米分开，禁止混用。

**为什么不引入 pint**：本仓库的时间/空间量不需要完整量纲代数，只需要
(1) 编译期/静态检查可区分 `Micros` 与 `Seconds`，(2) 序列化稳定。
`NewType` + 唯一换算入口已经够用，且不引入新依赖。

约定：

- 存储/契约/日志一律用 `Micros`（整数微秒）或 `FrameIndex`（整数帧号）；
- `Seconds` 只用于展示与给人看的字段；
- 像素距离与米制距离是两种类型，转换必须经过标定（见 `panoptes.geo`）。
"""

from __future__ import annotations

from typing import NewType

#: 每秒微秒数——唯一换算常量。
US_PER_S = 1_000_000

#: 媒体时间（微秒，整数，自视频起点）。
Micros = NewType("Micros", int)
#: 秒（浮点，只用于展示）。
Seconds = NewType("Seconds", float)
#: 帧号（整数，0 基）。
FrameIndex = NewType("FrameIndex", int)
#: 像素（长度/坐标/间隙）。
Pixels = NewType("Pixels", float)
#: 米（必须来自标定或遥测；不允许由像素直接换算）。
Meters = NewType("Meters", float)


def seconds_to_micros(value: float) -> Micros:
    """秒 → 微秒（四舍五入到 1µs）。只允许在边界层调用。"""
    return Micros(int(round(float(value) * US_PER_S)))


def micros_to_seconds(value: int) -> Seconds:
    """微秒 → 秒（展示用；不要回存）。"""
    return Seconds(int(value) / US_PER_S)


def format_seconds(value_us: int, *, digits: int = 3) -> str:
    """把微秒格式化成人类可读秒数（稳定、无本地化）。"""
    return f"{micros_to_seconds(value_us):.{digits}f}"


__all__ = [
    "US_PER_S",
    "FrameIndex",
    "Meters",
    "Micros",
    "Pixels",
    "Seconds",
    "format_seconds",
    "micros_to_seconds",
    "seconds_to_micros",
]
