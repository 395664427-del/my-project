"""Typed 043 evidence objects and deterministic, in-memory graph gates.

This module is a domain library only: it does not persist anything, invoke a
provider, or adapt a production runtime.  Evidence objects are immutable;
``EvidenceGraph`` is a mutable *projection* of append-only facts.  A Claim
revision therefore never mutates the preceding Claim.

JSON Schema proves shape.  The graph methods below additionally prove the
cross-reference rules that JSON Schema cannot express, notably the mechanism
subject/object/window binding.  An unrelated measurement elsewhere in the graph
is never sufficient to create a mechanism edge.
"""

from __future__ import annotations

import copy
from datetime import datetime
from typing import Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)


class EvidenceError(ValueError):
    """A fail-closed evidence or revision rule violation."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


IdPattern = r"^[A-Za-z0-9_-]+$"
ReasonCode = r"^[a-z][a-z0-9_]{1,63}$"
ClaimType = Literal[
    "scene_attribute",
    "temporal_localization",
    "unique_entity_count",
    "action_count_attribution",
    "holding_handover",
    "mechanism",
    "cross_source_association",
    "negative",
    "high_risk_event",
    "other",
]


class LocalizedText(ContractModel):
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)

    @field_validator("zh", "en")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("localized text must be non-blank in zh and en")
        return value


class Reason(ContractModel):
    code: str = Field(pattern=ReasonCode)
    text: LocalizedText
    evidence_ids: list[str] = Field(default_factory=list)


class Window(ContractModel):
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)
    timebase_id: str = Field(min_length=1)
    timebase_version: str = Field(min_length=1)

    @model_validator(mode="after")
    def _ordered(self) -> Window:
        if self.t_end <= self.t_start:
            raise ValueError("window must be non-empty and ordered")
        return self


class ROI(ContractModel):
    kind: Literal["full_frame", "bounding_box", "polygon", "not_applicable"]
    coordinate_space: Literal[
        "normalized_xyxy",
        "pixel_xyxy",
        "normalized_polygon",
        "pixel_polygon",
        "srid",
        "not_applicable",
    ]
    bbox: list[float] | None = Field(default=None, min_length=4, max_length=4)
    polygon: list[list[float]] | None = Field(default=None, min_length=3)
    frame_width: int | None = Field(default=None, gt=0)
    frame_height: int | None = Field(default=None, gt=0)
    srid: int | None = Field(default=None, gt=0)
    target_entity_ids: list[str] = Field(default_factory=list)
    target_tracklet_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _coordinates_match_kind(self) -> ROI:
        if self.kind == "bounding_box":
            if self.bbox is None or self.coordinate_space not in {"normalized_xyxy", "pixel_xyxy"}:
                raise ValueError("bounding_box ROI requires bbox and an xyxy coordinate space")
            x0, y0, x1, y1 = self.bbox
            if not (x1 > x0 and y1 > y0):
                raise ValueError("bbox must have positive area")
        elif self.kind == "polygon":
            if self.polygon is None or self.coordinate_space not in {
                "normalized_polygon",
                "pixel_polygon",
                "srid",
            }:
                raise ValueError("polygon ROI requires polygon coordinates")
            if any(len(point) != 2 for point in self.polygon):
                raise ValueError("polygon points must be coordinate pairs")
        elif self.bbox is not None or self.polygon is not None:
            raise ValueError("full_frame/not_applicable ROI cannot carry crop coordinates")
        return self


class ArtifactRef(ContractModel):
    artifact_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[A-Fa-f0-9]{64}$")


class CodecTimeBase(ContractModel):
    numerator: int = Field(ge=1)
    denominator: int = Field(ge=1)


class SourceFrameReason(ContractModel):
    code: str = Field(pattern=ReasonCode)
    text: LocalizedText


class SourceFrameLocator(ContractModel):
    source_id: str = Field(min_length=1)
    stream_index: int = Field(ge=0)
    timebase_id: str = Field(min_length=1)
    timebase_version: str = Field(min_length=1)
    presentation_index: int = Field(ge=0)
    decode_index: int | None = Field(default=None, ge=0)
    pts_ticks: int | None = None
    codec_time_base: CodecTimeBase
    source_start_pts_ticks: int | None = None
    pts_time_s: float | None = Field(default=None, allow_inf_nan=False)
    normalized_t_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    frame_artifact_ref: ArtifactRef | None
    decode_status: Literal["decoded", "decode_error", "dropped", "unavailable"]
    seek_measurement_id: str | None = Field(default=None, pattern=r"^seek_[A-Za-z0-9_-]+$")
    clock_source: Literal["decoded_pts", "packet_pts", "verified_cfr", "synthesized_unverified"]
    calibration_ref: str | None
    estimated: bool
    estimation_reason: SourceFrameReason | None
    boundary_eligible: bool

    @model_validator(mode="after")
    def _clock_is_verified(self) -> SourceFrameLocator:
        if self.clock_source in {"decoded_pts", "packet_pts"}:
            if self.pts_ticks is None or self.pts_time_s is None or self.normalized_t_s is None:
                raise ValueError("PTS clocks require ticks, raw PTS seconds and normalized time")
            if self.estimated:
                raise ValueError("decoded/packet PTS cannot be marked estimated")
        if self.clock_source == "verified_cfr":
            if not self.calibration_ref or not self.estimated or self.normalized_t_s is None:
                raise ValueError("verified_cfr requires calibration, estimation flag and normalized time")
        if self.clock_source == "synthesized_unverified":
            if not self.estimated or self.estimation_reason is None or self.boundary_eligible:
                raise ValueError("unverified synthesized time cannot be boundary eligible")
        if self.decode_status == "decoded" and self.frame_artifact_ref is None:
            raise ValueError("decoded source frame requires its frame artifact")
        if self.decode_status != "decoded" and self.boundary_eligible:
            raise ValueError("a frame that was not decoded cannot be boundary eligible")
        if self.boundary_eligible and (
            self.normalized_t_s is None or self.clock_source == "synthesized_unverified"
        ):
            raise ValueError("boundary eligibility requires measured normalized time")
        if self.pts_ticks is not None:
            seconds_per_tick = self.codec_time_base.numerator / self.codec_time_base.denominator
            if self.pts_time_s is not None and abs(self.pts_time_s - self.pts_ticks * seconds_per_tick) > 1e-6:
                raise ValueError("raw PTS seconds do not match PTS ticks")
            if self.source_start_pts_ticks is not None and self.normalized_t_s is not None:
                expected = (self.pts_ticks - self.source_start_pts_ticks) * seconds_per_tick
                if abs(self.normalized_t_s - expected) > 1e-6:
                    raise ValueError("normalized time does not match measured source origin")
        return self


class ObservedInstant(ContractModel):
    t: float = Field(ge=0, allow_inf_nan=False)
    frame_no: int | None = Field(default=None, ge=0)
    observation_id: str = Field(pattern=r"^obs_[A-Za-z0-9_-]+$")
    source_frame: SourceFrameLocator | None

    @model_validator(mode="after")
    def _time_matches_locator(self) -> ObservedInstant:
        if self.source_frame is not None and self.source_frame.normalized_t_s is not None:
            if abs(self.source_frame.normalized_t_s - self.t) > 1e-6:
                raise ValueError("observed instant does not match source-frame normalized time")
        return self


class MethodRef(ContractModel):
    capability_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,127}$")
    capability_version: str = Field(min_length=1)
    provider_id: str = Field(min_length=1)
    provider_version: str = Field(min_length=1)
    parameters_hash: str = Field(min_length=8)


class ModelQuote(ContractModel):
    text: str = Field(min_length=1)
    lang: str = Field(min_length=2)
    model_profile_id: str = Field(min_length=1)
    prompt_version: str = Field(min_length=1)


class Acquisition(ContractModel):
    decoded_frame_count: int | None = Field(ge=0)
    model_input_frame_count: int | None = Field(ge=0)
    semantic_success_frame_count: int | None = Field(ge=0)
    actual_input_manifest_ref: ArtifactRef | None


class ObservationPayload(ContractModel):
    summary: Reason | None
    quotes: list[ModelQuote] = Field(default_factory=list)
    fields: dict[str, Any] = Field(default_factory=dict)
    acquisition: Acquisition | None = None

    @model_serializer(mode="wrap")
    def _omit_absent_acquisition(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if self.acquisition is None:
            data.pop("acquisition", None)
        return data


class ObservationValidity(ContractModel):
    state: Literal["valid", "invalid", "unknown"]
    reason_code: str | None = Field(default=None, pattern=ReasonCode)

    @model_validator(mode="after")
    def _invalid_has_reason(self) -> ObservationValidity:
        if self.state == "invalid" and not self.reason_code:
            raise ValueError("invalid observation requires reason_code")
        return self


class Observation(ContractModel):
    observation_id: str = Field(pattern=r"^obs_[A-Za-z0-9_-]+$")
    investigation_id: str = Field(pattern=r"^inv_[A-Za-z0-9_-]+$")
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    observation_type: Literal[
        "visual", "detection", "tracking", "ocr", "asr", "retrieval", "human", "tool_output"
    ]
    tool_invocation_id: str | None = Field(pattern=r"^call_[A-Za-z0-9_-]+$")
    source_id: str = Field(min_length=1)
    content_hash: str = Field(min_length=8)
    timebase_id: str = Field(min_length=1)
    window: Window
    timestamps: list[ObservedInstant] = Field(min_length=1)
    roi: ROI
    modality: Literal["visual", "audio", "ocr", "asr", "metadata"]
    method: MethodRef
    raw_artifact_refs: list[ArtifactRef] = Field(default_factory=list)
    payload: ObservationPayload
    validity: ObservationValidity
    semantic_status: Literal["pending", "succeeded", "failed", "not_applicable", "unknown"]
    created_at: AwareDatetime
    supersedes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _actual_frames_match_source(self) -> Observation:
        for point in self.timestamps:
            if not self.window.t_start <= point.t < self.window.t_end:
                raise ValueError("observation timestamp outside window")
            frame = point.source_frame
            if frame is not None and (
                frame.source_id != self.source_id
                or frame.timebase_id != self.timebase_id
                or frame.timebase_version != self.window.timebase_version
            ):
                raise ValueError("source frame and observation source/timebase mismatch")
        return self


class MeasurementTarget(ContractModel):
    entity_id: str = Field(min_length=1)
    tracklet_id: str = Field(min_length=1)
    role: Literal["subject", "object", "context"]


class MeasurementValue(ContractModel):
    name: str = Field(min_length=1)
    value: float | None = Field(allow_inf_nan=False)
    unit: Literal["px", "s", "count", "ratio", "normalized", "degree", "m", "unknown"]
    t_start: float = Field(ge=0, allow_inf_nan=False)
    t_end: float = Field(gt=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _ordered(self) -> MeasurementValue:
        if self.t_end <= self.t_start:
            raise ValueError("measurement value interval must be ordered")
        return self


class Measurement(ContractModel):
    measurement_id: str = Field(pattern=r"^mea_[A-Za-z0-9_-]+$")
    observation_id: str = Field(pattern=r"^obs_[A-Za-z0-9_-]+$")
    question_id: str = Field(pattern=r"^q_[A-Za-z0-9_-]+$")
    targets: list[MeasurementTarget] = Field(min_length=1)
    quantity: Literal[
        "gap", "direction_reversal", "duration", "count", "contact", "holding", "motion", "state", "other"
    ]
    values: list[MeasurementValue] = Field(default_factory=list)
    unit: Literal["px", "s", "count", "ratio", "normalized", "degree", "m", "unknown"]
    method: MethodRef
    window: Window
    validity: Literal["valid", "invalid", "unknown"]
    invalid_reason_code: str | None = Field(default=None, pattern=ReasonCode)
    limitations: list[dict[str, Any]] = Field(default_factory=list)
    calibration_ref: str | None
    evidence_ids: list[str] = Field(min_length=1)
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    supersedes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validity_and_targets(self) -> Measurement:
        if self.quantity in {"gap", "contact", "holding"}:
            subjects = [target for target in self.targets if target.role == "subject"]
            objects = [target for target in self.targets if target.role == "object"]
            if len(subjects) != 1 or len(objects) != 1 or len(self.targets) != 2:
                raise ValueError("relation measurement requires exactly one subject and one object")
        if self.validity == "valid":
            if not self.values or any(
                value.value is None or isinstance(value.value, bool) for value in self.values
            ):
                raise ValueError("valid measurement requires at least one real numeric value and no null values")
            if self.invalid_reason_code is not None:
                raise ValueError("valid measurement cannot carry invalid_reason_code")
        if self.validity == "invalid" and not self.invalid_reason_code:
            raise ValueError("invalid measurement requires invalid_reason_code")
        for value in self.values:
            if value.t_start < self.window.t_start or value.t_end > self.window.t_end:
                raise ValueError("measurement value interval outside measurement window")
        return self


class EntityEndpoint(ContractModel):
    entity_id: str = Field(min_length=1)
    tracklet_id: str = Field(min_length=1)


class TimeOrder(ContractModel):
    subject_window: Window | None
    object_window: Window | None
    order: Literal["before", "overlap", "after", "unknown"]
    tolerance_s: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    evidence_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _before_is_real(self) -> TimeOrder:
        if self.order == "before":
            if self.subject_window is None or self.object_window is None:
                raise ValueError("before order requires both action and result windows")
            if self.tolerance_s is None or not self.evidence_ids:
                raise ValueError("before order requires explicit tolerance and timing evidence")
            if self.subject_window.t_end > self.object_window.t_start + self.tolerance_s + 1e-9:
                raise ValueError("subject window does not precede object window")
        return self


class AlternativeExplanation(ContractModel):
    hypothesis_id: str = Field(pattern=r"^hyp_[A-Za-z0-9_-]+$")
    status: Literal["not_excluded", "falsified", "supported", "undetermined"]
    evidence_ids: list[str] = Field(default_factory=list)
    reason: Reason | None


class AlternativeQuery(ContractModel):
    description: LocalizedText
    windows: list[Window] = Field(min_length=1)
    rois: list[ROI] = Field(min_length=1)
    methods: list[MethodRef] = Field(min_length=1)


class AlternativeSearch(ContractModel):
    status: Literal["identified", "none_identified"]
    query: AlternativeQuery
    evidence_ids: list[str] = Field(default_factory=list)
    unknowns: list[dict[str, Any]] = Field(default_factory=list)
    evaluated_at: AwareDatetime

    @model_validator(mode="after")
    def _actual_search_outcome(self) -> AlternativeSearch:
        if self.status == "none_identified" and not (self.evidence_ids or self.unknowns):
            raise ValueError("none_identified requires search evidence and/or explicit unknowns")
        return self


class Relation(ContractModel):
    relation_id: str = Field(pattern=r"^rel_[A-Za-z0-9_-]+$")
    relation_type: Literal[
        "holding", "contact", "handover", "temporal", "mechanism", "appearance_candidate", "speaker_candidate"
    ]
    subject: EntityEndpoint | None
    object: EntityEndpoint | None
    predicate: str = Field(min_length=1)
    window: Window
    time_order: TimeOrder
    evidence_ids: list[str] = Field(min_length=1)
    mechanism_evidence_ids: list[str] = Field(default_factory=list)
    alternative_explanations: list[AlternativeExplanation] = Field(default_factory=list)
    alternative_search: AlternativeSearch | None
    validity: Literal["valid", "invalid", "unknown"]
    method: MethodRef
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    supersedes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _mechanism_shape(self) -> Relation:
        if self.relation_type in {"holding", "handover", "mechanism"}:
            if self.subject is None or self.object is None:
                raise ValueError("holding/handover/mechanism requires explicit subject and object")
        if self.relation_type != "mechanism":
            return self
        if self.validity != "valid":
            raise ValueError("mechanism relation must be valid")
        if not self.predicate.strip() or self.predicate.strip().lower() == "related_to":
            raise ValueError("mechanism predicate must describe an action relation")
        if self.time_order.order != "before":
            raise ValueError("mechanism requires subject-before-object time order")
        if not self.mechanism_evidence_ids:
            raise ValueError("mechanism requires bound mechanism evidence")
        if self.alternative_search is None:
            raise ValueError("mechanism requires an alternative-explanation search")
        if self.alternative_search.status == "identified" and not self.alternative_explanations:
            raise ValueError("identified alternatives must be preserved")
        if self.alternative_search.status == "none_identified" and self.alternative_explanations:
            raise ValueError("none_identified cannot be combined with invented alternatives")
        return self


class EvidenceEdge(ContractModel):
    """059 T019: Directed evidence refinement or lineage edge."""

    kind: Literal["refines", "corroborates", "supersedes"] = "refines"
    src: str = Field(min_length=1)
    dst: str = Field(min_length=1)
    bookmark_id: str | None = None
    purpose: Literal["verify", "fill_gap", "explore"] = "verify"


class ClaimPolicy(ContractModel):
    claim_type: ClaimType
    policy_ref: str = Field(min_length=1)
    measurement_requirement: Literal["required", "optional", "not_applicable"]
    measurement_not_applicable_reason: Reason | None
    negative_assessment_ref: str | None
    triplet_required: bool

    @model_validator(mode="after")
    def _measurement_policy_is_honest(self) -> ClaimPolicy:
        if self.measurement_requirement == "not_applicable":
            if self.measurement_not_applicable_reason is None:
                raise ValueError("not_applicable measurement requires a bilingual reason")
        elif self.measurement_not_applicable_reason is not None:
            raise ValueError("not-applicable reason is only valid for not_applicable policy")
        if self.claim_type == "high_risk_event" and (
            not self.triplet_required or self.measurement_requirement != "required"
        ):
            raise ValueError("high_risk_event requires the full evidence triplet")
        return self


class Reviewer(ContractModel):
    kind: Literal["deterministic", "model", "sensor", "human"]
    reviewer_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    context_hash: str | None


class Correction(ContractModel):
    from_claim_ids: list[str] = Field(min_length=1)
    to_claim_id: str = Field(pattern=r"^clm_[A-Za-z0-9_-]+$")
    reason: LocalizedText
    basis_evidence_ids: list[str] = Field(min_length=1)
    reviewer: Reviewer


class Conflict(ContractModel):
    code: Literal[
        "measurement_quote_conflict", "source_conflict", "entity_conflict", "criteria_conflict", "other"
    ]
    left_evidence_ids: list[str] = Field(min_length=1)
    right_evidence_ids: list[str] = Field(min_length=1)
    resolution_policy: Literal["measurement_first", "preserve_conflict", "manual_review"]
    reason: LocalizedText


class Scope(ContractModel):
    source_ids: list[str] = Field(min_length=1)
    windows: list[Window] = Field(min_length=1)
    rois: list[ROI] = Field(min_length=1)


class Claim(ContractModel):
    claim_id: str = Field(pattern=r"^clm_[A-Za-z0-9_-]+$")
    claim_key: str = Field(pattern=r"^clk_[A-Za-z0-9_-]+$")
    revision: int = Field(ge=1)
    supersedes: list[str] = Field(default_factory=list)
    as_of: AwareDatetime
    recorded_at: AwareDatetime
    statement: LocalizedText
    claim_type: ClaimType
    status: Literal["confirmed", "suspected", "unreviewed"]
    lifecycle_state: Literal["active", "withdrawn"]
    scope: Scope
    question_ids: list[str] = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    citation_ids: list[str] = Field(default_factory=list)
    evidence_policy: ClaimPolicy
    verification_ids: list[str] = Field(default_factory=list)
    alternative_hypothesis_ids: list[str] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    body_eligible: bool
    correction: Correction | None

    @model_validator(mode="after")
    def _claim_policy_and_revision(self) -> Claim:
        if self.evidence_policy.claim_type != self.claim_type:
            raise ValueError("policy claim_type mismatch")
        if self.revision == 1 and self.supersedes:
            raise ValueError("initial Claim revision cannot supersede a predecessor")
        if self.revision > 1 and not self.supersedes:
            raise ValueError("Claim revision requires supersedes")
        if self.status == "confirmed" and (not self.evidence_ids or not self.verification_ids):
            raise ValueError("confirmed Claim requires evidence and verification")
        if self.lifecycle_state == "withdrawn" and self.body_eligible:
            raise ValueError("withdrawn Claim cannot be body eligible")
        if self.status == "unreviewed" and self.body_eligible:
            raise ValueError("unreviewed Claim cannot be body eligible")
        if self.body_eligible and (not self.evidence_ids or not self.citation_ids):
            raise ValueError("body-eligible Claim requires evidence and citations")
        if self.claim_type == "negative" and self.body_eligible and not self.evidence_policy.negative_assessment_ref:
            raise ValueError("body-eligible negative Claim requires negative_assessment_ref")
        if self.correction is not None:
            if self.correction.to_claim_id != self.claim_id:
                raise ValueError("correction to_claim_id mismatch")
            if not set(self.correction.from_claim_ids).issubset(set(self.supersedes)):
                raise ValueError("correction predecessors must appear in supersedes")
        return self


class EvidenceRef(ContractModel):
    kind: Literal["observation", "measurement", "relation", "coverage", "artifact", "human_review"]
    id: str = Field(min_length=1)


class CitationFrameRef(ContractModel):
    t: float = Field(ge=0, allow_inf_nan=False)
    frame_no: int | None = Field(default=None, ge=0)
    source_frame: SourceFrameLocator | None


class CitationLocator(ContractModel):
    source_id: str = Field(min_length=1)
    window: Window
    frame_refs: list[CitationFrameRef] = Field(default_factory=list)
    roi: ROI
    artifact_ref: ArtifactRef | None
    access_state: Literal["accessible", "inaccessible", "not_checked"]


class Citation(ContractModel):
    citation_id: str = Field(pattern=r"^cit_[A-Za-z0-9_-]+$")
    claim_id: str = Field(pattern=r"^clm_[A-Za-z0-9_-]+$")
    evidence_refs: list[EvidenceRef] = Field(min_length=1)
    locators: list[CitationLocator] = Field(min_length=1)
    content_support: Literal["not_checked", "supported", "unsupported", "undecidable"]
    verification_ids: list[str] = Field(default_factory=list)


def _same_window(left: Window, right: Window) -> bool:
    return (
        left.timebase_id == right.timebase_id
        and left.timebase_version == right.timebase_version
        and abs(left.t_start - right.t_start) <= 1e-9
        and abs(left.t_end - right.t_end) <= 1e-9
    )


def _endpoint_key(endpoint: EntityEndpoint) -> tuple[str, str]:
    return endpoint.entity_id, endpoint.tracklet_id


class EvidenceGraph(BaseModel):
    """In-memory append-only evidence projection, scoped to one owner/session."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.1.0"] = "1.1.0"
    evidence_graph_id: str = Field(pattern=r"^evg_[A-Za-z0-9_-]+$")
    investigation_id: str = Field(pattern=r"^inv_[A-Za-z0-9_-]+$")
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    as_of: AwareDatetime
    status: Literal["building", "active", "stale", "withdrawn"]
    policy_version: str = Field(min_length=1)
    observations: list[Observation] = Field(default_factory=list)
    measurements: list[Measurement] = Field(default_factory=list)
    relations: list[Relation] = Field(default_factory=list)
    claims: list[Claim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    verifications: list[dict[str, Any]] = Field(default_factory=list)
    head_claim_ids: list[str] = Field(default_factory=list)
    supersedes_graph_id: str | None = Field(default=None, pattern=r"^evg_[A-Za-z0-9_-]+$")

    def _touch(self, at: datetime) -> None:
        self.revision += 1
        if at > self.as_of:
            self.as_of = at

    def _require_known(self, evidence_ids: list[str]) -> None:
        known = self._evidence_index()
        for evidence_id in evidence_ids:
            if evidence_id not in known:
                raise EvidenceError(f"unknown_evidence_id:{evidence_id}")

    def _evidence_index(self) -> dict[str, Observation | Measurement | Relation | ArtifactRef]:
        result: dict[str, Observation | Measurement | Relation | ArtifactRef] = {}
        for item in self.observations:
            result[item.observation_id] = item
            for artifact in item.raw_artifact_refs:
                result[artifact.artifact_id] = artifact
        for item in self.measurements:
            result[item.measurement_id] = item
        for item in self.relations:
            result[item.relation_id] = item
        return result

    def add_observation(self, observation: Observation) -> None:
        if observation.observation_id in {item.observation_id for item in self.observations}:
            raise EvidenceError("duplicate_observation_id")
        if (
            observation.investigation_id != self.investigation_id
            or observation.tenant_id != self.tenant_id
            or observation.user_id != self.user_id
        ):
            raise EvidenceError("observation_owner_mismatch")
        known = {item.observation_id for item in self.observations}
        if any(old_id not in known for old_id in observation.supersedes):
            raise EvidenceError("unknown_superseded_observation")
        self.observations.append(observation)
        self._touch(observation.created_at)

    append_observation = add_observation

    def add_measurement(self, measurement: Measurement) -> None:
        if measurement.measurement_id in {item.measurement_id for item in self.measurements}:
            raise EvidenceError("duplicate_measurement_id")
        observations = {item.observation_id: item for item in self.observations}
        if measurement.observation_id not in observations:
            raise EvidenceError("unknown_measurement_observation")
        if observations[measurement.observation_id].timebase_id != measurement.window.timebase_id:
            raise EvidenceError("measurement_timebase_mismatch")
        self._require_known(measurement.evidence_ids)
        known = {item.measurement_id for item in self.measurements}
        if any(old_id not in known for old_id in measurement.supersedes):
            raise EvidenceError("unknown_superseded_measurement")
        self.measurements.append(measurement)
        self._touch(measurement.as_of)

    append_measurement = add_measurement

    @staticmethod
    def _measurement_targets(measurement: Measurement) -> set[tuple[str, str, str]]:
        return {(item.entity_id, item.tracklet_id, item.role) for item in measurement.targets}

    def _validate_mechanism_evidence(self, relation: Relation, evidence_id: str) -> None:
        evidence = self._evidence_index()[evidence_id]
        expected = {
            (relation.subject.entity_id, relation.subject.tracklet_id, "subject"),
            (relation.object.entity_id, relation.object.tracklet_id, "object"),
        }
        if isinstance(evidence, Measurement):
            if evidence.validity != "valid":
                raise EvidenceError("mechanism_evidence_invalid")
            targets = self._measurement_targets(evidence)
            evidence_window = evidence.window
        elif isinstance(evidence, Relation):
            if evidence.validity != "valid" or evidence.subject is None or evidence.object is None:
                raise EvidenceError("mechanism_evidence_invalid")
            targets = {
                (*_endpoint_key(evidence.subject), "subject"),
                (*_endpoint_key(evidence.object), "object"),
            }
            evidence_window = evidence.window
        elif isinstance(evidence, Observation):
            if evidence.validity.state != "valid" or evidence.semantic_status not in {
                "succeeded",
                "not_applicable",
            }:
                raise EvidenceError("mechanism_evidence_invalid")
            raw_targets = evidence.payload.fields.get("targets")
            if not isinstance(raw_targets, list):
                raise EvidenceError("mechanism_evidence_target_mismatch")
            try:
                targets = {
                    (item.entity_id, item.tracklet_id, item.role)
                    for item in (MeasurementTarget.model_validate(value) for value in raw_targets)
                }
            except (ValueError, TypeError):
                raise EvidenceError("mechanism_evidence_target_mismatch") from None
            evidence_window = evidence.window
        else:
            raise EvidenceError("mechanism_evidence_type_invalid")
        if targets != expected:
            raise EvidenceError("mechanism_evidence_target_mismatch")
        if not _same_window(evidence_window, relation.window):
            raise EvidenceError("mechanism_evidence_window_mismatch")

    def validate_mechanism(self, relation: Relation) -> None:
        """Runtime cross-reference gate; an unrelated global measurement is useless."""
        if relation.relation_type != "mechanism":
            return
        for evidence_id in relation.mechanism_evidence_ids:
            self._validate_mechanism_evidence(relation, evidence_id)

    def add_relation(self, relation: Relation) -> None:
        if relation.relation_id in {item.relation_id for item in self.relations}:
            raise EvidenceError("duplicate_relation_id")
        self._require_known(relation.evidence_ids)
        self._require_known(relation.time_order.evidence_ids)
        if relation.alternative_search is not None:
            self._require_known(relation.alternative_search.evidence_ids)
        for alternative in relation.alternative_explanations:
            self._require_known(alternative.evidence_ids)
        if relation.relation_type == "mechanism":
            self._require_known(relation.mechanism_evidence_ids)
            self.validate_mechanism(relation)
        known = {item.relation_id for item in self.relations}
        if any(old_id not in known for old_id in relation.supersedes):
            raise EvidenceError("unknown_superseded_relation")
        self.relations.append(relation)
        self._touch(relation.as_of)

    append_relation = add_relation

    def add_citation(self, citation: Citation) -> None:
        """Append a citation; its Claim may be appended in the same projection later."""
        if citation.citation_id in {item.citation_id for item in self.citations}:
            raise EvidenceError("duplicate_citation_id")
        self._require_known([ref.id for ref in citation.evidence_refs if ref.kind != "coverage"])
        self.citations.append(citation)

    append_citation = add_citation

    def _claim_measurements(self, claim: Claim) -> list[Measurement]:
        by_id = {item.measurement_id: item for item in self.measurements}
        measurements = [by_id[item] for item in claim.evidence_ids if item in by_id]
        return [
            item
            for item in measurements
            if item.validity == "valid"
            and item.question_id in claim.question_ids
            and any(_same_window(item.window, window) for window in claim.scope.windows)
        ]

    def _validate_body_claim(self, claim: Claim) -> None:
        if not claim.body_eligible:
            return
        measurements = self._claim_measurements(claim)
        if claim.evidence_policy.triplet_required and not measurements:
            raise EvidenceError("triplet_measurement_required")
        if claim.evidence_policy.measurement_requirement == "required" and not measurements:
            raise EvidenceError("measurement_required")
        observations = [item for item in self.observations if item.observation_id in claim.evidence_ids]
        if claim.evidence_policy.triplet_required:
            if not any(item.timestamps and item.roi for item in observations):
                raise EvidenceError("triplet_frames_required")
            if not any(item.payload.quotes for item in observations):
                raise EvidenceError("triplet_model_quote_required")
        if claim.claim_type == "mechanism":
            relations = [item for item in self.relations if item.relation_id in claim.evidence_ids]
            if not any(item.relation_type == "mechanism" for item in relations):
                raise EvidenceError("mechanism_relation_required")
            for relation in relations:
                if relation.relation_type == "mechanism":
                    self.validate_mechanism(relation)
        citations = {item.citation_id: item for item in self.citations}
        for citation_id in claim.citation_ids:
            citation = citations[citation_id]
            if citation.claim_id != claim.claim_id:
                raise EvidenceError("citation_claim_mismatch")
            if citation.content_support != "supported":
                raise EvidenceError("citation_content_not_supporting")
            if any(locator.access_state != "accessible" for locator in citation.locators):
                raise EvidenceError("citation_inaccessible")
        if any(item.resolution_policy == "preserve_conflict" for item in claim.conflicts):
            raise EvidenceError("unresolved_claim_conflict")

    def add_claim(self, claim: Claim) -> None:
        if claim.claim_type == "cross_source_association" and claim.status == "confirmed":
            raise EvidenceError("identity_confirmation_prohibited")
        if claim.claim_id in {item.claim_id for item in self.claims}:
            raise EvidenceError("duplicate_claim_id")
        self._require_known(claim.evidence_ids)
        if claim.correction is not None:
            self._require_known(claim.correction.basis_evidence_ids)
        for conflict in claim.conflicts:
            self._require_known(conflict.left_evidence_ids)
            self._require_known(conflict.right_evidence_ids)
        citation_ids = {item.citation_id for item in self.citations}
        if any(citation_id not in citation_ids for citation_id in claim.citation_ids):
            raise EvidenceError("unknown_citation_id")
        verification_ids = {item.get("verification_id") for item in self.verifications}
        if any(verification_id not in verification_ids for verification_id in claim.verification_ids):
            raise EvidenceError("unknown_verification_id")

        previous = [item for item in self.claims if item.claim_key == claim.claim_key]
        if not previous:
            if claim.revision != 1:
                raise EvidenceError("claim_initial_revision_invalid")
        else:
            head = max(previous, key=lambda item: item.revision)
            if claim.revision != head.revision + 1:
                raise EvidenceError("claim_revision_not_incremental")
            if head.claim_id not in claim.supersedes:
                raise EvidenceError("claim_supersedes_head_required")
            if claim.as_of < head.as_of:
                raise EvidenceError("claim_as_of_regression")
        self._validate_body_claim(claim)
        self.claims.append(claim)
        superseded = {old_id for item in self.claims for old_id in item.supersedes}
        self.head_claim_ids = [
            item.claim_id for item in self.claims if item.claim_id not in superseded
        ]
        self._touch(claim.as_of)

    append_claim = add_claim

    def merge_source_graph(self, child: EvidenceGraph) -> dict[str, Any]:
        """Atomically merge one accepted child graph without hiding its Claims.

        Child observation ownership is rebound to this parent projection; source
        ids, evidence ids, Claim status, conflicts and revision chains are kept.
        A preserved conflict makes the merged Claim ineligible for the parent body
        instead of silently deleting either side.  A cross-source association is
        always an anonymous candidate and can never be ``confirmed``.
        """

        if child.tenant_id != self.tenant_id or child.user_id != self.user_id:
            raise EvidenceError("source_graph_owner_mismatch")
        candidate = self.model_copy(deep=True)
        for observation in child.observations:
            rebound = observation.model_copy(update={"investigation_id": self.investigation_id})
            existing = next(
                (item for item in candidate.observations if item.observation_id == rebound.observation_id),
                None,
            )
            if existing == rebound:
                continue
            candidate.add_observation(rebound)
        for measurement in child.measurements:
            if any(item.measurement_id == measurement.measurement_id for item in candidate.measurements):
                existing = next(
                    item for item in candidate.measurements
                    if item.measurement_id == measurement.measurement_id
                )
                if existing != measurement:
                    raise EvidenceError("duplicate_measurement_id")
                continue
            candidate.add_measurement(measurement)
        for relation in child.relations:
            if any(item.relation_id == relation.relation_id for item in candidate.relations):
                existing = next(
                    item for item in candidate.relations if item.relation_id == relation.relation_id
                )
                if existing != relation:
                    raise EvidenceError("duplicate_relation_id")
                continue
            candidate.add_relation(relation)
        for citation in child.citations:
            if any(item.citation_id == citation.citation_id for item in candidate.citations):
                existing = next(
                    item for item in candidate.citations if item.citation_id == citation.citation_id
                )
                if existing != citation:
                    raise EvidenceError("duplicate_citation_id")
                continue
            candidate.add_citation(citation)

        parent_verifications = {
            str(item.get("verification_id")): item for item in candidate.verifications
        }
        for verification in child.verifications:
            verification_id = str(verification.get("verification_id"))
            if verification_id in parent_verifications:
                if parent_verifications[verification_id] != verification:
                    raise EvidenceError("duplicate_verification_id")
                continue
            candidate.verifications.append(copy.deepcopy(verification))

        merged_claims: list[Claim] = []
        conflict_ids: list[str] = []
        for original in child.claims:
            if original.claim_type == "cross_source_association" and original.status == "confirmed":
                raise EvidenceError("identity_confirmation_prohibited")
            claim = original
            if any(item.resolution_policy == "preserve_conflict" for item in original.conflicts):
                claim = original.model_copy(update={"body_eligible": False})
            existing = next((item for item in candidate.claims if item.claim_id == claim.claim_id), None)
            if existing == claim:
                merged_claims.append(claim)
                continue
            candidate.add_claim(claim)
            merged_claims.append(claim)
            for index, conflict in enumerate(claim.conflicts):
                conflict_ids.append(f"{claim.claim_id}:{conflict.code}:{index}")

        # Commit only after every child object has passed the normal graph gates.
        for name in type(self).model_fields:
            setattr(self, name, getattr(candidate, name))
        return {
            "claim_statuses": [claim.status for claim in merged_claims],
            "claim_ids": [claim.claim_id for claim in merged_claims],
            "conflict_ids": conflict_ids,
            "merged_claims": merged_claims,
            "evidence_ids": [item.observation_id for item in child.observations],
        }

    def independence_report(
        self,
        *,
        source_groups: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Count source evidence once; duplicate hashes/groups never inflate it."""

        groups = source_groups or {}
        seen_hashes: set[str] = set()
        seen_groups: set[str] = set()
        independent: list[str] = []
        duplicates: list[str] = []
        sources: list[str] = []
        for observation in self.observations:
            if observation.validity.state != "valid":
                continue
            group = groups.get(observation.source_id, observation.content_hash)
            if observation.content_hash in seen_hashes or group in seen_groups:
                duplicates.append(observation.observation_id)
                continue
            seen_hashes.add(observation.content_hash)
            seen_groups.add(group)
            independent.append(observation.observation_id)
            sources.append(observation.source_id)
        return {
            "independent_evidence_ids": independent,
            "duplicate_evidence_ids": duplicates,
            "independent_evidence_count": len(independent),
            "independent_source_ids": sources,
        }

    def claims_as_of(self, cutoff: datetime | str) -> list[Claim]:
        """Restore the visible Claim heads at a knowledge-system cutoff."""
        if isinstance(cutoff, str):
            cutoff = datetime.fromisoformat(cutoff.replace("Z", "+00:00"))
        visible = [item for item in self.claims if item.as_of <= cutoff]
        superseded = {old_id for item in visible for old_id in item.supersedes}
        return sorted(
            (item for item in visible if item.claim_id not in superseded),
            key=lambda item: (item.claim_key, item.revision),
        )


__all__ = [
    "Acquisition",
    "AlternativeExplanation",
    "AlternativeQuery",
    "AlternativeSearch",
    "ArtifactRef",
    "Citation",
    "CitationFrameRef",
    "CitationLocator",
    "Claim",
    "ClaimPolicy",
    "ClaimType",
    "CodecTimeBase",
    "Conflict",
    "Correction",
    "EntityEndpoint",
    "EvidenceEdge",
    "EvidenceError",
    "EvidenceGraph",
    "EvidenceRef",
    "LocalizedText",
    "Measurement",
    "MeasurementTarget",
    "MeasurementValue",
    "MethodRef",
    "ModelQuote",
    "Observation",
    "ObservationPayload",
    "ObservationValidity",
    "ObservedInstant",
    "ROI",
    "Reason",
    "Relation",
    "Reviewer",
    "Scope",
    "SourceFrameLocator",
    "SourceFrameReason",
    "TimeOrder",
    "Window",
]
