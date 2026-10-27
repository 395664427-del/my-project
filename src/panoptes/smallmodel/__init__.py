"""L1 小模型层（零 token 候选）。

对外只暴露一个入口 `analyze_hazards` 与结果类型；检测器/跟踪器是实现细节。
"""

from .hazard import analyze_hazards
from .types import (
    Detection,
    EvidenceFrame,
    SmallModelEvent,
    SmallModelResult,
    Track,
    TrackPoint,
)

__all__ = [
    "analyze_hazards",
    "Detection",
    "EvidenceFrame",
    "SmallModelEvent",
    "SmallModelResult",
    "Track",
    "TrackPoint",
]
