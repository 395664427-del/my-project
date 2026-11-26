"""数据模型（pydantic v2）。

分层与宪法对应：
- `profile` / `signal` / `candidate`：P0-P2 的输入输出，其中 `signal` **结构上不含
  事件定性字段**（宪法 Principle II 的可验证保证）。
- `evidence`：证据链三元组与 L4 测量（宪法 Principle I）。
- `event`：定型事件与疑似语义（宪法 Principle I）。
- `budget`：降级账簿（宪法 Principle V）。
- `report`：六章报告结构（宪法 Principle IV / V）。
"""

from .budget import DEGRADE_ORDER, BudgetLedger, DegradeEvent, DegradeStep
from .candidate import (
    LADDER_ORDER,
    TRIGGER_TARGET,
    Candidate,
    CandidateSource,
    ControlWindowResult,
    GapTrigger,
    LadderLevel,
    Window,
    WindowKind,
)
from .event import ConfirmationState, Event, EventLabel, EventType, PerceptionSummary, Severity
from .evidence import (
    Entity,
    Evidence,
    InvalidReason,
    Measurement,
    MeasurementValidity,
    MeasurementVerdict,
    PostImpactCue,
    anchor_deficiencies,
    is_anchored,
    register_anchor_terms,
)
from .profile import AnalysisPlan, VideoProfile
from .scene import (
    CalibrationStatus,
    CameraMode,
    DayNight,
    LensType,
    SceneProfile,
    SceneSource,
    SceneType,
)
from .report import REPORT_SECTIONS, Report, RunStats
from .signal import FreeSignalResult, SpikeMoment

__all__ = [
    "AnalysisPlan",
    "BudgetLedger",
    "CalibrationStatus",
    "CameraMode",
    "Candidate",
    "CandidateSource",
    "ConfirmationState",
    "DayNight",
    "ControlWindowResult",
    "DEGRADE_ORDER",
    "DegradeEvent",
    "DegradeStep",
    "Entity",
    "Event",
    "EventLabel",
    "EventType",
    "Evidence",
    "FreeSignalResult",
    "GapTrigger",
    "InvalidReason",
    "LADDER_ORDER",
    "LadderLevel",
    "LensType",
    "Measurement",
    "MeasurementValidity",
    "MeasurementVerdict",
    "PerceptionSummary",
    "PostImpactCue",
    "REPORT_SECTIONS",
    "Report",
    "RunStats",
    "SceneProfile",
    "SceneSource",
    "SceneType",
    "Severity",
    "SpikeMoment",
    "TRIGGER_TARGET",
    "VideoProfile",
    "Window",
    "WindowKind",
    "anchor_deficiencies",
    "is_anchored",
    "register_anchor_terms",
]
