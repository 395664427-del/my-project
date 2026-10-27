"""Observation / Claim / Citation 的契约模型（011 data-model §6）。

模型与 `specs/011-agentic-video-platform/contracts/*.schema.json` 一一对应；
**模型是运行期真值，schema 是跨语言契约**。两边由契约测试同时校验。

两条硬规则写在这里，而不是留给调用方：

1. `LocalizedText` 的 zh/en 都不得为空——缺翻在构造期就失败（宪法 Principle IV）。
2. `state=confirmed` 时需要至少两个**独立**证据；单证据例外必须显式给出理由，
   并且高风险 Claim 必须 `review.required=true`。这样“确认”不是一次布尔赋值，
   而是一次有门槛、可审计的状态迁移。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ObservationModality = Literal["visual", "audio", "text", "sensor", "structured", "human"]
SourceType = Literal["video", "frame", "clip", "task", "sensor", "web", "manual", "model"]
ClaimState = Literal["unverified", "suspected", "confirmed", "refuted"]
ReviewDecision = Literal["pending", "confirmed", "refuted", "needs_more_evidence"]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class LocalizedText(BaseModel):
    """所有用户可见文本的双语载体；缺一即失败。"""

    model_config = ConfigDict(extra="forbid")

    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)

    @field_validator("zh", "en")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not str(value or "").strip():
            raise ValueError("LocalizedText 的 zh/en 都不得为空")
        return value


class TimeRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_s: float = Field(default=0.0, ge=0.0)
    end_s: float = Field(default=0.0, ge=0.0)
    timezone: str = Field(default="UTC", min_length=1)
    alignment: Literal["exact", "estimated", "unknown"] = "unknown"
    error_s: float | None = Field(default=None, ge=0.0)

    @model_validator(mode="after")
    def _ordered(self) -> "TimeRange":
        if self.end_s < self.start_s:
            raise ValueError("TimeRange.end_s 必须 >= start_s")
        return self


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: SourceType
    id: str = Field(min_length=1)
    uri: str = ""
    hash: str = ""


class Region(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["bbox", "polygon", "full_frame", "point"]
    xyxy: list[float] | None = None
    polygon: list[list[float]] | None = None
    frame_size: list[int] | None = None

    @model_validator(mode="after")
    def _shape(self) -> "Region":
        if self.type == "bbox" and (not self.xyxy or len(self.xyxy) != 4):
            raise ValueError("bbox 需要 4 个坐标")
        if self.type == "polygon" and (not self.polygon or len(self.polygon) < 3):
            raise ValueError("polygon 至少需要 3 个点")
        return self


class ObservationContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: LocalizedText
    label: str = ""
    attributes: dict[str, Any] = Field(default_factory=dict)
    value: Any = None


class Method(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    params_hash: str = ""


class Confidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0.0, le=1.0)
    calibrated: bool = False
    source: Literal["model", "rule", "measurement", "human", "fusion"]


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame_path: str = ""
    clip_path: str = ""
    measurement_id: str = ""


class Observation(BaseModel):
    """模型/算法/检索/工具的一次原始输出。"""

    model_config = ConfigDict(extra="forbid")

    observation_id: str
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    source: Source
    time: TimeRange = Field(default_factory=TimeRange)
    region: Region | None = None
    modality: ObservationModality
    content: ObservationContent
    method: Method
    confidence: Confidence
    evidence_ref: EvidenceRef | None = None
    created_at: str = Field(default_factory=utc_now)
    extensions: dict[str, Any] | None = None

    @field_validator("observation_id")
    @classmethod
    def _id_prefix(cls, value: str) -> str:
        if not value.startswith("obs_"):
            raise ValueError("observation_id 必须以 obs_ 开头")
        return value


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    citation_id: str = Field(min_length=1)
    observation_id: str
    locator: dict[str, Any] = Field(default_factory=dict)
    label: LocalizedText | None = None
    accessible: bool = False
    checked_at: str | None = None

    @field_validator("observation_id")
    @classmethod
    def _obs_prefix(cls, value: str) -> str:
        if not value.startswith("obs_"):
            raise ValueError("citation.observation_id 必须以 obs_ 开头")
        return value


class ClaimSubject(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["event", "video", "entity", "task", "alert"]
    id: str = Field(min_length=1)


class ClaimMethod(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fusion: str = Field(min_length=1)
    version: str = Field(min_length=1)


class ClaimReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    required: bool
    reviewer: str | None = None
    reviewed_at: str | None = None
    decision: ReviewDecision = "pending"


class Claim(BaseModel):
    """一条可发布的结论项。"""

    model_config = ConfigDict(extra="forbid")

    claim_id: str
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    statement: LocalizedText
    subject: ClaimSubject
    predicate: str = Field(min_length=1)
    value: Any = None
    time: TimeRange | None = None
    state: ClaimState = "unverified"
    confidence: Confidence
    evidence_ids: list[str] = Field(default_factory=list)
    counter_evidence_ids: list[str] = Field(default_factory=list)
    method: ClaimMethod
    review: ClaimReview | None = None
    citations: list[Citation] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now)
    updated_at: str = Field(default_factory=utc_now)
    extensions: dict[str, Any] | None = None

    @field_validator("claim_id")
    @classmethod
    def _id_prefix(cls, value: str) -> str:
        if not value.startswith("claim_"):
            raise ValueError("claim_id 必须以 claim_ 开头")
        return value

    @field_validator("evidence_ids", "counter_evidence_ids")
    @classmethod
    def _evidence_prefixes(cls, values: list[str]) -> list[str]:
        for value in values:
            if not value.startswith("obs_"):
                raise ValueError("evidence id 必须以 obs_ 开头")
        return list(dict.fromkeys(values))

    def validate_publishable(self, *, min_evidence: int = 2, allow_single_evidence: bool = False,
                             single_evidence_reason: str = "", high_risk: bool = False) -> None:
        """发布前门槛；失败抛 `EvidenceRuleError`。"""
        if self.state == "confirmed":
            if len(self.evidence_ids) < 2 and not allow_single_evidence:
                raise EvidenceRuleError(
                    "confirmed_requires_two_evidence",
                    f"confirmed 需要至少两个独立证据，当前 {len(self.evidence_ids)} 个",
                )
            if len(self.evidence_ids) < 2 and allow_single_evidence and not single_evidence_reason.strip():
                raise EvidenceRuleError(
                    "single_evidence_reason_missing",
                    "单证据例外必须给出理由",
                )
        if high_risk and self.state == "confirmed":
            if self.review is None or not self.review.required:
                raise EvidenceRuleError(
                    "high_risk_review_required",
                    "高风险 confirmed Claim 必须进入人工复核",
                )
        if self.state == "confirmed" and not self.citations:
            raise EvidenceRuleError("confirmed_requires_citation", "confirmed Claim 必须有引用")


class EvidenceRuleError(ValueError):
    """证据门槛/状态机拒绝。调用方必须如实降级，不得忽略后继续发布。"""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


#: Claim 状态机允许的迁移。`confirmed -> refuted` 保留历史，所以允许。
CLAIM_TRANSITIONS: dict[str, set[str]] = {
    "unverified": {"suspected", "refuted"},
    "suspected": {"confirmed", "refuted"},
    "confirmed": {"refuted"},
    "refuted": set(),
}


def can_transition(current: str, target: str) -> bool:
    return target in CLAIM_TRANSITIONS.get(current, set())


def assert_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise EvidenceRuleError(
            "invalid_claim_transition", f"Claim 不允许从 {current} 迁移到 {target}")


def obs_contract(obs: Observation) -> dict[str, Any]:
    """输出与 JSON Schema 对齐的字典（去掉 None 可选字段）。"""
    return obs.model_dump(mode="json", exclude_none=True)


def claim_contract(claim: Claim) -> dict[str, Any]:
    return claim.model_dump(mode="json", exclude_none=True)
