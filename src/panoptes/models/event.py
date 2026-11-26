"""事件模型与产品红线。

**产品红线（宪法「产品红线」）**：报告只出"初步线索 / 建议人工复核"，不做责任认定。
本模块的 `Event` 刻意**不含**任何责任归属字段；`Entity.role` 只是角色标签。
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .candidate import GapTrigger, LadderLevel
from .evidence import (
    Evidence,
    InvalidReason,
    MeasurementValidity,
    MeasurementVerdict,
    PostImpactCue,
)
from .scene import CalibrationStatus, CameraMode, SceneType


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
    """已确认——必须有与本事件类型一致的测量收口。

    collision 要求 verdict=collision；near_miss 要求 verdict=near_miss。
    险情被收口只表示“这起未接触险情已确认”，**不表示发生了碰撞**。
    """


class EventLabel(str, Enum):
    """两级标签（宪法「评测契约」）：事件 vs 险情，分开算指标。"""

    EVENT = "event"
    """事件级：有实质后果（发生接触/碰撞）。"""

    NEAR_MISS = "near_miss"
    """险情级：无接触的危险行为。"""


class PerceptionSummary(BaseModel):
    """事件级感知摘要（完整轨迹/序列在 `perception.json`，避免事件文件膨胀）。"""

    model_config = ConfigDict(extra="forbid")

    scene_route_id: str = ""
    camera_mode: CameraMode = CameraMode.UNKNOWN
    scene_type: SceneType = SceneType.UNKNOWN
    calibration_status: CalibrationStatus = CalibrationStatus.UNCALIBRATED
    measurement_validity: MeasurementValidity = MeasurementValidity.UNKNOWN
    invalid_reason: InvalidReason | None = None
    track_ids: list[int] = Field(default_factory=list)
    gap_min_px: float | None = Field(default=None, ge=0.0)
    gap_min_m: float | None = Field(default=None, ge=0.0)
    ttc_min_s: float | None = Field(default=None, ge=0.0)
    post_impact_cue: list[PostImpactCue] = Field(default_factory=list)
    perception_ref: str = ""

    @model_validator(mode="after")
    def _invalid_needs_reason(self) -> PerceptionSummary:
        if (
            self.measurement_validity is MeasurementValidity.INVALID
            and self.invalid_reason is None
        ):
            raise ValueError("measurement_validity=invalid 时必须给出 invalid_reason")
        return self


class Event(BaseModel):
    """定型后的事件（schema 对齐设计文档 §6.1 并补充双语与疑似语义）。"""

    model_config = ConfigDict(extra="forbid")

    schema_version: str = "3.0"
    """事件 JSON 版本；读取器同时接受 1.x/2.x/3.x（008 event-v3.md）。"""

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
    perception: PerceptionSummary | None = None
    """008 感知摘要；旧事件为 null，报告写“场景/标定未提供”。"""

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

    # hazard 场景的周边情况（来自 VLM 复核）；空字符串表示模型未提供，
    # 报告回退到实体列表 + "周边未完整覆盖"，不编造。
    surroundings_zh: str = ""
    surroundings_en: str = ""

    # 大模型对"看到了什么"与"可能来源"的原始结构化片段。与 surroundings 分开，
    # 报告才能把"现象 / 周边 / 来源"写成三行，而不是一段混在一起的模型长文。
    observation_zh: str = ""
    observation_en: str = ""
    source_zh: str = ""
    source_en: str = ""

    category_zh: str = ""
    category_en: str = ""
    """报告结论分类（如“道路交通事故 · 机动车—机动车碰撞（追尾）”）。
    由场景包的 taxonomy 词表生成；旧产物为空，界面不得自行编造。"""
    category_code: str = ""
    """机器可读分类码：`<type>:<form>:<party>`，供统计与回归使用。"""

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
            m = self.evidence.measurement
            if self.type is EventType.COLLISION and (
                m.verdict is not MeasurementVerdict.COLLISION
            ):
                raise ValueError(
                    "collision 型事件必须由测量判据收口"
                    "（measurement.verdict 必须为 collision）"
                )
            # v3 严格门禁只对**新测量**生效；旧事件（validity=unknown）保持原状态，
            # 不能因为缺少新字段就被自动降级（event-v3 §4 兼容规则）。
            if self.type is EventType.COLLISION and m.validity is not MeasurementValidity.UNKNOWN:
                if not m.collision_gate_passed:
                    raise ValueError(
                        "confirmed collision 必须同时满足：测量有效、冲击转折、"
                        "强碰撞后证据（急减速/停止/倒地/抛洒物）、身份可分、跟踪覆盖≥0.70"
                    )
                if self.t_contact_est is None:
                    raise ValueError("confirmed collision 必须有接触时刻 t_contact_est")
                if not (self.t_start <= self.t_contact_est <= self.t_end):
                    raise ValueError("t_contact_est 必须落在 [t_start, t_end] 内")
                if not self.evidence.frames or not self.evidence.model_quotes:
                    raise ValueError("confirmed collision 必须有帧引用与模型原话（证据三元组）")

        if self.perception is not None and self.evidence.measurement is not None:
            m = self.evidence.measurement
            if (
                m.validity is not MeasurementValidity.UNKNOWN
                and self.perception.measurement_validity is not m.validity
            ):
                raise ValueError("perception.measurement_validity 与 measurement.validity 不一致")
            if m.verdict is MeasurementVerdict.INVALID and (
                self.state is ConfirmationState.CONFIRMED
            ):
                raise ValueError("测量无效的事件不得 confirmed（应为 suspected/measurement-invalid）")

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
