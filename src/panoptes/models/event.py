"""事件模型与产品红线。

**产品红线（宪法「产品红线」）**：报告只出"初步线索 / 建议人工复核"，不做责任认定。
本模块的 `Event` 刻意**不含**任何责任归属字段；`Entity.role` 只是角色标签。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .candidate import GapTrigger, LadderLevel
from .evidence import Evidence, MeasurementVerdict


class EventType(str, Enum):
    COLLISION = "collision"
    SCRATCH = "scratch"
    NEAR_MISS = "near_miss"
    ABNORMAL_STOP = "abnormal_stop"


class Severity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class ConfirmationState(str, Enum):
    SUSPECTED = "suspected"
    """疑似——L4 定量测量尚未完成，**不得**定型为碰撞（宪法 Principle I）。"""

    CONFIRMED = "confirmed"
    """已定型——必须有测量收口。"""


class EventLabel(str, Enum):
    """两级标签（宪法「评测契约」）：事件 vs 险情，分开算指标。"""

    EVENT = "event"
    """事件级：有实质后果（发生接触/碰撞）。"""

    NEAR_MISS = "near_miss"
    """险情级：无接触的危险行为。"""


class Event(BaseModel):
    """定型后的事件（schema 对齐设计文档 §6.1 并补充双语与疑似语义）。"""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    video_id: str
    type: EventType
    severity: Severity
    label: EventLabel

    t_start: float = Field(ge=0.0)
    t_end: float = Field(gt=0.0)
    t_contact_est: float | None = Field(default=None, ge=0.0)

    entities: list = Field(default_factory=list)
    """list[Entity]；用宽松类型避免循环导入时的解析顺序问题。"""

    evidence: Evidence = Field(default_factory=Evidence)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str = ""
    human_review: bool = True

    state: ConfirmationState = ConfirmationState.SUSPECTED
    trigger: GapTrigger | None = None
    reached_level: LadderLevel | None = None

    # 双语字段（宪法 Principle IV：agent 产物同样双语）
    name_zh: str = ""
    name_en: str = ""
    guidance_zh: str = ""
    guidance_en: str = ""

    limitations: list[str] = Field(default_factory=list)
    """矛盾与局限：时序矛盾、降级影响、低置信度、未完成的验证等。"""

    contradictions: list[str] = Field(default_factory=list)
    """模型口供与测量结论的冲突记录（并列展示，以测量为准）。"""

    @model_validator(mode="after")
    def _enforce_constitution_invariants(self) -> Event:
        # 双语完备：事件名与处置指引必须双份（宪法 Principle IV）
        missing = [
            k
            for k, v in (
                ("name_zh", self.name_zh),
                ("name_en", self.name_en),
                ("guidance_zh", self.guidance_zh),
                ("guidance_en", self.guidance_en),
            )
            if not v
        ]
        if missing:
            raise ValueError(f"双语字段缺失（宪法 Principle IV 硬约束）：{missing}")

        # 疑似语义：collision 定型必须由测量收口（宪法 Principle I）
        if self.state is ConfirmationState.CONFIRMED:
            if self.evidence.measurement is None:
                raise ValueError("已定型事件必须有 L4 测量结论（宪法 Principle I）")
            if self.type is EventType.COLLISION and (
                self.evidence.measurement.verdict is not MeasurementVerdict.COLLISION
            ):
                raise ValueError(
                    "collision 型事件必须由测量判据收口"
                    "（measurement.verdict 必须为 collision）"
                )

        # 标签与类型一致性：近险类必须标 near_miss，反之亦然
        if self.type is EventType.NEAR_MISS and self.label is not EventLabel.NEAR_MISS:
            raise ValueError("near_miss 类型的事件必须用 near_miss 标签")
        return self

    @property
    def reportable(self) -> bool:
        """是否可进入报告正文——三元组证据齐备才行（宪法 Principle I / SC-007）。"""
        return self.evidence.is_complete

    @property
    def t_center(self) -> float:
        return (self.t_start + self.t_end) / 2.0

    @property
    def anchor_time(self) -> float:
        """时间定位误差的判定基准：优先用接触估计时刻，否则用区间中心。"""
        return self.t_contact_est if self.t_contact_est is not None else self.t_center
