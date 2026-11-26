"""意图/槽位模型（011 FR-002–005；data-model §4）。

`intent` 严格限定在 spec 的八类：search / observe / analyze / compare / report /
act / clarify / unsupported。A0“直接回答”不是第九类意图，而是 `observe` 的
`Scope.none + general_question=true` 形态——这样意图集合不漂移，档位由
Answer Ladder 单独决定。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

IntentName = Literal["search", "observe", "analyze", "compare", "report", "act",
                     "clarify", "unsupported"]
IntentLayer = Literal["rule", "small_model", "strong_model"]
ScopeName = Literal["conversation", "video", "library", "task", "none"]
OutputKind = Literal["answer", "results", "brief", "report", "dossier", "action"]
Modality = Literal["text", "image", "video", "none"]


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class Slots(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: ScopeName = "video"
    video_ids: list[str] = Field(default_factory=list)
    task_id: str = ""
    time_range: dict[str, Any] | None = None
    camera_id: str = ""
    site_id: str = ""
    targets: list[str] = Field(default_factory=list)
    event_type: str = ""
    pack: str = ""
    query: str = ""
    modality: Modality = "text"
    output: OutputKind = "answer"
    strictness: str = "normal"
    general_question: bool = False
    requested_ladder: str = ""
    #: 012：问题类型 T1–T8（空 = 未判定）；由规则优先、模型兜底。
    question_type: str = ""
    #: 用户显式要求深推理（逐帧/仔细看/深度）；不是自动推断。
    deep_reasoning: bool = False
    #: 用户给定的本次成本上限（USD）；None = 用平台预算。
    max_cost_usd: float | None = None


class IntentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentName
    slots: Slots = Field(default_factory=Slots)
    missing_slots: list[str] = Field(default_factory=list)
    hard_constraints: dict[str, Any] = Field(default_factory=dict)
    soft_constraints: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    layer: IntentLayer = "rule"
    need_clarification: bool = False
    unsupported_reason: LocalizedText | None = None

    def as_dict(self) -> dict:
        return self.model_dump(mode="json", exclude_none=True)


def localized(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)
