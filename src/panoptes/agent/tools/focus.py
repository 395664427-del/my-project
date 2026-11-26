"""`focus` 原语（032 · T038）：短区间高帧率细看，可带 ROI。

帧数由调用方按"时长 × 想要的帧率"算，不再有写死的 12 帧上限（FR-020）。
上限只剩载荷物理边界（网关 >7MB 会写超时），由执行器钳制并写回 `requested`。
"""

from __future__ import annotations

from pathlib import Path

from typing import Any

from ..loop.ports import PortResult
from . import _pixels


def build(path: str | Path | None, *, span: dict[str, float], frames: int = 0,
          fps: float = 0.0, roi: dict[str, float] | None = None,
          question: str = "", lang: str = "zh",
          describer: Any = None) -> PortResult:
    if not path:
        return PortResult.unavailable("unavailable", zh="没有本地视频文件，无法细看",
                                      en="no local video file to inspect",
                                      lang=lang, source_kind="vision")
    return _pixels.sample(path, kind="focus", span=span, frames=frames or 12,
                          fps=fps, lang=lang, roi=roi, describer=describer,
                          question=question)


__all__ = ["build"]
