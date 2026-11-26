"""`scan` 原语（032 · T037）：全片/大区间稀疏抽样。

与 `focus` 的区别只有一个：**它是采样器，不是"盯着看"**——所以场景窗口上限对它
不适用（`eyes_tools.clamp_window` 已按 `tool="scan"` 豁免）。这也是 032 修掉的
第一道硬墙：此前 `scan(0,180)` 会变成 `scan(0,6)`，全片粗看在对话里物理上不存在。
"""

from __future__ import annotations

from pathlib import Path

from typing import Any

from ..loop.ports import PortResult
from . import _pixels


def build(path: str | Path | None, *, span: dict[str, float], frames: int = 0,
          fps: float = 0.0, lang: str = "zh",
          describer: Any = None, question: str = "") -> PortResult:
    if not path:
        return PortResult.unavailable("unavailable", zh="没有本地视频文件，无法取样",
                                      en="no local video file to sample",
                                      lang=lang, source_kind="vision")
    return _pixels.sample(path, kind="scan", span=span, frames=frames or 12,
                          fps=fps, lang=lang, describer=describer, question=question)


__all__ = ["build"]
