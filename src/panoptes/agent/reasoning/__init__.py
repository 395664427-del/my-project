"""012 视频深度推理：外化的取证循环。

不是新模型，也不是“让大模型自由思考”。这一层做四件事：
把长视频变得可寻址（分段索引）、把看过的内容变成可复用证据（记忆）、
用有界循环决定下一步看哪里（控制器）、把结论与覆盖范围一起交付（回答契约）。

模块边界：
- `budget`/`models`/`ports` 是纯数据与协议，不依赖 ffmpeg、数据库或网关；
- `question`/`locate`/`assess`/`coverage`/`link`/`count` 是确定性算法；
- `observe`/`compose`/`controller` 通过端口调用外部能力，单测可注入桩。
"""

from __future__ import annotations

from .budget import ReasoningBudget
from .models import (
    CoverageReport,
    EvidenceSlot,
    QuestionType,
    ReasoningState,
    RoundTrace,
    Termination,
)

__all__ = [
    "CoverageReport",
    "EvidenceSlot",
    "QuestionType",
    "ReasoningBudget",
    "ReasoningState",
    "RoundTrace",
    "Termination",
]
