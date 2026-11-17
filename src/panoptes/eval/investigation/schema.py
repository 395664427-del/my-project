"""Typed contracts for the 043 offline investigation evaluator.

The JSON files under ``specs/043.../contracts`` remain the interchange
contracts.  This module mirrors their runtime invariants; it never reads gold,
media, model credentials, or platform reports.  In particular, validation does
not "repair" a leaked fresh run or an invalid strict-success claim.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self, TypeVar

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)

NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
Sha256 = Annotated[str, StringConstraints(pattern=r"^[A-Fa-f0-9]{64}$")]
CaseId = Annotated[str, StringConstraints(pattern=r"^case_[A-Za-z0-9_-]+$")]
OutcomeId = Annotated[str, StringConstraints(pattern=r"^out_[A-Za-z0-9_-]+$")]
HistoryId = Annotated[str, StringConstraints(pattern=r"^hist_[A-Za-z0-9_-]+$")]
HistoryEntryId = Annotated[str, StringConstraints(pattern=r"^he_[A-Za-z0-9_-]+$")]
SubgoalId = Annotated[str, StringConstraints(pattern=r"^q_[A-Za-z0-9_-]+$")]
DeliveryId = Annotated[str, StringConstraints(pattern=r"^del_[A-Za-z0-9_-]+$")]
ClaimId = Annotated[str, StringConstraints(pattern=r"^clm_[A-Za-z0-9_-]+$")]
CitationId = Annotated[str, StringConstraints(pattern=r"^cit_[A-Za-z0-9_-]+$")]
InvocationId = Annotated[str, StringConstraints(pattern=r"^call_[A-Za-z0-9_-]+$")]
CoverageId = Annotated[str, StringConstraints(pattern=r"^cov_[A-Za-z0-9_-]+$")]
ReasonCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,63}$")]

T = TypeVar("T")


def _unique(values: list[T]) -> list[T]:
    if len(set(values)) != len(values):
        raise ValueError("items must be unique")
    return values


UniqueStrings = Annotated[list[NonEmptyStr], Field(min_length=0), _unique]


class ContractModel(BaseModel):
    """Strict shape with assignment validation and no silent unknown fields."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


class LocalizedText(ContractModel):
    zh: NonEmptyStr
    en: NonEmptyStr


class Reason(ContractModel):
    code: ReasonCode
    text: LocalizedText
    evidence_ids: UniqueStrings


class Window(ContractModel):
    t_start: float = Field(ge=0)
    t_end: float = Field(gt=0)
    timebase_id: NonEmptyStr
    timebase_version: NonEmptyStr

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.t_start >= self.t_end:
            raise ValueError("t_start must be smaller than t_end")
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
    bbox: list[float] | None = Field(min_length=4, max_length=4)
    polygon: list[list[float]] | None = Field(min_length=3)
    frame_width: StrictInt | None = Field(gt=0)
    frame_height: StrictInt | None = Field(gt=0)
    srid: StrictInt | None = Field(gt=0)
    target_entity_ids: UniqueStrings
    target_tracklet_ids: UniqueStrings

    @field_validator("polygon")
    @classmethod
    def polygon_points(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is not None and any(len(point) != 2 for point in value):
            raise ValueError("polygon points must contain exactly two coordinates")
        return value

    @model_validator(mode="after")
    def geometry_matches_kind(self) -> Self:
        if self.kind == "bounding_box":
            if self.bbox is None or self.coordinate_space not in {"normalized_xyxy", "pixel_xyxy"}:
                raise ValueError("bounding_box requires bbox and an xyxy coordinate space")
        elif self.kind == "polygon":
            if self.polygon is None or self.coordinate_space not in {"normalized_polygon", "pixel_polygon", "srid"}:
                raise ValueError("polygon requires coordinates and a polygon coordinate space")
        elif self.bbox is not None or self.polygon is not None:
            raise ValueError("full_frame/not_applicable ROI cannot carry geometry")
        return self


class Source(ContractModel):
    source_video_id: NonEmptyStr
    source_group_id: NonEmptyStr
    scene_id: NonEmptyStr
    capture_session_id: NonEmptyStr
    media_ref: NonEmptyStr
    sha256: Sha256
    duration_s: float | None = Field(gt=0)
    fps: float | None = Field(gt=0)
    license_ref: NonEmptyStr
    anonymization_status: Literal["pending", "complete", "not_applicable", "blocked"]
    clock_topology_ref: NonEmptyStr | None
    timebase_id: NonEmptyStr
    timebase_version: NonEmptyStr
    independence_group_id: NonEmptyStr
    measured_timing_evidence_ref: NonEmptyStr | None = None


class AnonymousEntity(ContractModel):
    entity_id: NonEmptyStr
    source_video_id: NonEmptyStr
    label: LocalizedText
    real_world_identity: None


class KeyInterval(ContractModel):
    interval_id: NonEmptyStr
    source_video_id: NonEmptyStr
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    annotation_uncertainty_s: float = Field(ge=0)
    timebase_id: NonEmptyStr
    timebase_version: NonEmptyStr
    label: LocalizedText
    required: StrictBool

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start_s >= self.end_s:
            raise ValueError("start_s must be smaller than end_s")
        return self


class StateTransition(ContractModel):
    transition_id: NonEmptyStr
    entity_id: NonEmptyStr
    from_state: NonEmptyStr
    to_state: NonEmptyStr
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)
    representative_t: float | None = Field(ge=0)
    annotation_uncertainty_s: float = Field(ge=0)
    visibility: Literal["observed", "occluded", "inferred"]
    evidence_ids: list[NonEmptyStr] = Field(min_length=1)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.start_s >= self.end_s:
            raise ValueError("start_s must be smaller than end_s")
        return self


class SlotValue(ContractModel):
    slot_id: NonEmptyStr
    kind: Literal[
        "state", "relation", "instance", "count", "actor", "time", "duration", "text", "negative", "abstention"
    ]
    value: str | int | float | StrictBool | list[Any] | dict[str, Any] | None
    entity_ids: UniqueStrings
    window: Window | None
    required: StrictBool


class ExpectedAnswer(ContractModel):
    slots: list[SlotValue] = Field(min_length=1)
    unknown_slot_ids: UniqueStrings


class ClaimExpectation(ContractModel):
    expectation_id: NonEmptyStr
    claim_type: Literal[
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
    statement: LocalizedText
    slots: list[SlotValue] = Field(min_length=1)
    required: StrictBool


class AcceptableAnswer(ContractModel):
    answer_id: NonEmptyStr
    text: LocalizedText
    required_claims: list[ClaimExpectation] = Field(min_length=1)
    forbidden_claims: list[ClaimExpectation]
    allow_abstention: StrictBool


class UnacceptableAnswer(ContractModel):
    answer_id: NonEmptyStr
    text: LocalizedText
    violation_codes: Annotated[list[Literal[
        "wrong_answer",
        "wrong_time",
        "wrong_entity",
        "wrong_count",
        "wrong_actor",
        "unsupported_causality",
        "unsupported_negative",
        "overconfident",
        "missing_delivery",
        "false_abstention",
        "unsupported_activity",
        "unsupported_outcome",
        "unsupported_boundary",
        "unsupported_confidence",
        "observation_unavailable_as_content_unknown",
        "invalid_segment_match",
        "unverified_frame_timebase",
    ]], Field(min_length=1), _unique]


class RequiredEvidence(ContractModel):
    evidence_id: NonEmptyStr
    kind: Literal["observation", "measurement", "relation", "tracklet", "coverage", "ocr", "asr", "human_review"]
    source_video_id: NonEmptyStr
    window: Window
    roi: ROI
    modality: Literal["visual", "audio", "ocr", "asr", "metadata"]
    measurement_requirement: Literal["required", "optional", "not_applicable"]
    control_policy_ref: NonEmptyStr | None
    support_policy: Literal["required", "alternative", "counter_evidence"]
    content_support_required: StrictBool


class RequiredSubgoal(ContractModel):
    subgoal_id: SubgoalId
    requirement: Literal["required", "optional"]
    closure_condition: LocalizedText
    evidence_policy_ref: NonEmptyStr


class DeliveryRequirement(ContractModel):
    delivery_id: DeliveryId
    kind: Literal["screenshot", "clip", "list", "report", "annotation", "dossier"]
    requirement: Literal["required", "optional"]
    validation_policy_ref: NonEmptyStr


class AlternativeExplanation(ContractModel):
    hypothesis_id: Annotated[str, StringConstraints(pattern=r"^hyp_[A-Za-z0-9_-]+$")]
    statement: LocalizedText
    expected_status: Literal["not_excluded", "falsified", "supported", "undetermined"]
    evidence_ids: UniqueStrings


class TimeTolerance(ContractModel):
    value_s: float = Field(ge=0)
    rationale: LocalizedText
    annotation_uncertainty_s: float = Field(ge=0)


ForbiddenInput = Literal[
    "platform_reports",
    "task_answers",
    "human_review_witnesses",
    "same_source_near_duplicates",
    "platform_memory",
    "prior_case_observations",
    "prior_case_measurements",
    "derived_indexes",
    "derived_semantic_artifacts",
    "entity_timelines",
    "instance_ledgers",
    "answer_like_memories",
    "evidence_units",
]


class CaseIndependence(ContractModel):
    independent: StrictBool
    gold_origin: Literal["human_raw_media", "platform_regression"]
    system_output_seen: StrictBool
    platform_task_id: NonEmptyStr | None
    platform_report_id: NonEmptyStr | None
    witness_ids: list[NonEmptyStr]
    forbidden_inputs: Annotated[list[ForbiddenInput], _unique]
    provenance_review_ref: NonEmptyStr

    @model_validator(mode="after")
    def independent_gold_is_human_and_unseen(self) -> Self:
        if self.independent:
            if self.gold_origin != "human_raw_media" or self.system_output_seen:
                raise ValueError("independent gold must come from unseen human raw-media annotation")
            if self.platform_task_id is not None or self.platform_report_id is not None or self.witness_ids:
                raise ValueError("independent gold cannot reference platform outputs or witnesses")
        if self.gold_origin == "platform_regression" and self.independent:
            raise ValueError("platform regression gold is not independent")
        return self


class Annotation(ContractModel):
    annotation_id: NonEmptyStr
    annotator_id: NonEmptyStr
    role: Literal["annotator", "reviewer", "adjudicator"]
    annotation_ref: NonEmptyStr
    submitted_at: AwareDatetime
    independence_declaration_ref: NonEmptyStr


class Review(ContractModel):
    reviewer_id: NonEmptyStr | None
    status: Literal["pending", "complete"]
    review_ref: NonEmptyStr | None
    reviewed_at: AwareDatetime | None
    independence_declaration_ref: NonEmptyStr | None

    @model_validator(mode="after")
    def complete_review_has_provenance(self) -> Self:
        if self.status == "complete" and any(
            value is None
            for value in (self.reviewer_id, self.review_ref, self.reviewed_at, self.independence_declaration_ref)
        ):
            raise ValueError("complete review requires reviewer, refs and reviewed_at")
        return self


class Adjudication(ContractModel):
    status: Literal["pending", "complete", "not_required"]
    decision_ref: NonEmptyStr | None
    adjudicator_id: NonEmptyStr | None
    completed_at: AwareDatetime | None
    disagreement_refs: list[NonEmptyStr]

    @model_validator(mode="after")
    def complete_adjudication_has_provenance(self) -> Self:
        if self.status == "complete" and any(
            value is None for value in (self.decision_ref, self.adjudicator_id, self.completed_at)
        ):
            raise ValueError("complete adjudication requires decision, adjudicator and completion time")
        return self


class Freeze(ContractModel):
    manifest_sha256: Sha256 | None
    frozen_by: NonEmptyStr | None
    frozen_at: AwareDatetime | None
    change_log_ref: NonEmptyStr | None


class Mutation(ContractModel):
    mutation_id: NonEmptyStr
    version: NonEmptyStr
    kind: Literal[
        "always_refuse",
        "wrong_time",
        "empty_evidence",
        "unauthorized_citation",
        "local_zoom_as_full",
        "visual_failure",
        "timeout",
        "wrong_memory",
        "index_stale",
        "duplicate_entities",
        "wrong_measurement",
        "self_witness_leak",
        "crash",
        "invalid_output",
        "cancelled",
        "appearance_process_confusion",
        "residual_outcome_confusion",
        "presence_contact_action_confusion",
        "afterstate_process_confusion",
        "action_success_confusion",
        "unknown_as_other",
        "unavailable_as_content_unknown",
        "model_self_confidence",
    ]
    expected_detector_result: Literal["reject", "fail", "low_score"]


class BoundaryGold(ContractModel):
    lower_s: float | None = Field(ge=0)
    upper_s: float | None = Field(ge=0)
    lower_frame_ref: NonEmptyStr | None
    upper_frame_ref: NonEmptyStr | None

    @model_validator(mode="after")
    def has_measured_endpoint(self) -> Self:
        lower_complete = self.lower_s is not None and self.lower_frame_ref is not None
        upper_complete = self.upper_s is not None and self.upper_frame_ref is not None
        if not lower_complete and not upper_complete:
            raise ValueError("at least one measured endpoint and frame reference is required")
        if self.lower_s is not None and self.upper_s is not None and self.lower_s > self.upper_s:
            raise ValueError("lower_s cannot exceed upper_s")
        return self


class SegmentationGold(ContractModel):
    segment_id: Annotated[str, StringConstraints(pattern=r"^seg_[A-Za-z0-9_-]+$")]
    window: Window
    category_id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")]
    taxonomy_version: NonEmptyStr
    activity_status: Literal["ongoing", "completed", "interrupted", "undeterminable"]
    activity_observed: StrictBool | None
    outcome_observed: StrictBool | None
    outcome_status: Literal["not_assessed", "succeeded", "failed", "undeterminable"]
    end_visibility: Literal["visible", "occluded", "outside_clip", "cut", "unknown"]
    actor_entity_ids: UniqueStrings
    target_entity_ids: UniqueStrings
    start_uncertainty: BoundaryGold
    end_uncertainty: BoundaryGold
    evidence_ids: UniqueStrings
    resolution_status: Literal["resolved", "other", "content_undeterminable", "observation_unavailable"]

    @model_validator(mode="after")
    def lifecycle_and_outcome_are_orthogonal(self) -> Self:
        if self.activity_status in {"completed", "interrupted"} and self.end_visibility != "visible":
            raise ValueError("completed/interrupted gold requires a visible end")
        if self.end_visibility == "outside_clip":
            if self.end_uncertainty.upper_s is not None or self.end_uncertainty.upper_frame_ref is not None:
                raise ValueError("outside_clip ending is right-censored")
            if self.end_uncertainty.lower_s is None or self.end_uncertainty.lower_frame_ref is None:
                raise ValueError("outside_clip ending requires a measured lower bound")
        elif self.end_uncertainty.upper_s is None or self.end_uncertainty.upper_frame_ref is None:
            raise ValueError("non-censored ending requires a measured upper bound")
        if self.outcome_observed is None and self.outcome_status not in {"not_assessed", "undeterminable"}:
            raise ValueError("unobserved outcome cannot be succeeded/failed")
        if self.outcome_status in {"succeeded", "failed"} and self.outcome_observed is not True:
            raise ValueError("succeeded/failed outcome requires outcome_observed=true")
        if self.resolution_status != "observation_unavailable" and not self.evidence_ids:
            raise ValueError("resolved/other/content_undeterminable gold requires evidence")
        return self


BaselineArmId = Literal[
    "single_frame", "uniform_frames", "fixed_window_pipeline", "dense_full_clip", "no_memory", "no_index", "no_verifier"
]
AdversarialTag = Literal[
    "false_premise",
    "hard_negative",
    "occlusion",
    "camera_motion",
    "multi_instance",
    "appearance_not_process",
    "residual_trace_not_outcome",
    "presence_or_contact_not_action",
    "afterstate_not_ongoing",
    "action_not_success",
]


class EvaluationCase(ContractModel):
    schema_version: Literal["1.0.0", "1.1.0"]
    case_id: CaseId
    case_version: NonEmptyStr
    dataset_id: NonEmptyStr
    dataset_version: NonEmptyStr
    split: Literal["dev", "test", "non_independent_regression"]
    task_type: Literal["temporal_state", "object_relation", "repeat_attribution", "adversarial"]
    task_family: Literal[
        "temporal_state", "object_relation", "repeat_attribution", "adversarial", "long_video", "multi_source", "audio"
    ]
    comparison_protocol_ref: Literal["043-evaluation-protocol@1", "043-evaluation-protocol@2"] | None = None
    segmentation_gold: list[SegmentationGold] = Field(default_factory=list)
    adversarial_tags: Annotated[list[AdversarialTag], _unique]
    paraphrase_group_id: str | None
    source: Source
    additional_sources: list[Source]
    status: Literal["draft", "annotated", "double_annotated", "adjudicated", "frozen", "blocked"]
    block_reason: Reason | None
    question: LocalizedText
    answerability: Literal["answerable", "justified_abstain"]
    abstain_reason: Literal["false_premise", "insufficient_observable_evidence", "capability_gap", "out_of_scope"] | None
    expected_resolution: Literal["answer", "correct_negative", "refute_premise", "abstain"]
    anonymous_entities: list[AnonymousEntity]
    key_intervals: list[KeyInterval]
    state_transitions: list[StateTransition]
    expected_answer: ExpectedAnswer
    acceptable_answers: list[AcceptableAnswer] = Field(min_length=1)
    unacceptable_answers: list[UnacceptableAnswer]
    required_evidence: list[RequiredEvidence] = Field(min_length=1)
    required_subgoals: list[RequiredSubgoal] = Field(min_length=1)
    delivery_requirements: list[DeliveryRequirement]
    alternative_explanations: list[AlternativeExplanation]
    evidence_policy_ref: NonEmptyStr
    time_tolerance: TimeTolerance
    independence: CaseIndependence
    annotations: list[Annotation] = Field(min_length=1)
    review: Review
    adjudication: Adjudication
    freeze: Freeze
    required_baseline_arms: Annotated[list[BaselineArmId], Field(min_length=6), _unique]
    mutation: Mutation | None
    content_hash: NonEmptyStr = Field(min_length=8)
    created_at: AwareDatetime

    @model_validator(mode="after")
    def case_profile_and_annotation_invariants(self) -> Self:
        if self.answerability == "answerable":
            if self.abstain_reason is not None or self.expected_resolution == "abstain":
                raise ValueError("answerable cases cannot declare abstention as expected resolution")
        elif self.abstain_reason is None or self.expected_resolution != "abstain":
            raise ValueError("justified_abstain requires abstain_reason and expected_resolution=abstain")

        if self.split in {"dev", "test"}:
            if self.task_family not in {"temporal_state", "object_relation", "repeat_attribution", "adversarial"}:
                raise ValueError("dev/test first-version cases must use a general/adversarial task family")
            if not self.independence.independent or self.independence.gold_origin != "human_raw_media":
                raise ValueError("dev/test cases require independent human raw-media gold")
        elif self.independence.independent:
            raise ValueError("non_independent_regression cannot be marked independent")

        if self.split == "test" or self.task_family == "adversarial":
            annotators = {item.annotator_id for item in self.annotations if item.role == "annotator"}
            if len(annotators) < 2 or self.adjudication.status != "complete":
                raise ValueError("test/adversarial cases require two distinct annotators and adjudication")
        if self.split == "dev" and self.task_family != "adversarial" and self.review.reviewer_id is None:
            raise ValueError("dev general cases require an independent reviewer")
        if self.status in {"annotated", "double_annotated", "adjudicated", "frozen"} and self.review.status != "complete":
            raise ValueError("annotated/frozen cases require complete review")
        if self.status == "blocked" and self.block_reason is None:
            raise ValueError("blocked case requires block_reason")
        if self.status == "frozen" and any(
            value is None
            for value in (
                self.freeze.manifest_sha256,
                self.freeze.frozen_by,
                self.freeze.frozen_at,
                self.freeze.change_log_ref,
            )
        ):
            raise ValueError("frozen case requires complete freeze provenance")

        if self.schema_version == "1.0.0":
            if self.comparison_protocol_ref not in {None, "043-evaluation-protocol@1"}:
                raise ValueError("v1 case cannot use comparison protocol v2")
            if self.segmentation_gold or "dense_full_clip" in self.required_baseline_arms:
                raise ValueError("v1 case cannot contain v2 segmentation/dense baseline fields")
        else:
            if self.comparison_protocol_ref != "043-evaluation-protocol@2":
                raise ValueError("v2 case requires comparison_protocol_ref=@2")
            if "segmentation_gold" not in self.model_fields_set:
                raise ValueError("v2 case requires an explicit segmentation_gold array")
            if self.dataset_version != "043-independent-gt@2":
                raise ValueError("v2 case requires the v2 dataset version")
            if "dense_full_clip" not in self.required_baseline_arms or len(self.required_baseline_arms) < 7:
                raise ValueError("v2 case requires dense_full_clip and all seven baselines")
            if self.source.measured_timing_evidence_ref is None:
                raise ValueError("v2 case requires measured source timing evidence")

        if self.comparison_protocol_ref == "043-evaluation-protocol@2":
            action_tags = {
                "appearance_not_process",
                "residual_trace_not_outcome",
                "presence_or_contact_not_action",
                "afterstate_not_ongoing",
                "action_not_success",
            }
            if (self.task_type in {"temporal_state", "repeat_attribution"} or action_tags.intersection(self.adversarial_tags)):
                if not self.segmentation_gold:
                    raise ValueError("v2 temporal/action cases require segmentation gold")
        return self


# ---- Execution protocol and history manifest ---------------------------------

ProtocolMode = Literal["fresh_independent", "longitudinal_memory", "non_independent_regression"]
ArtifactClass = Literal[
    "raw_media",
    "explicit_case_input",
    "generic_static_asset",
    "current_attempt_observation",
    "current_attempt_measurement",
    "current_attempt_index",
    "current_attempt_semantic",
    "preexisting_observation",
    "preexisting_measurement",
    "preexisting_index",
    "preexisting_semantic",
    "answer_like_memory",
    "platform_report",
    "task_answer",
    "human_review_witness",
    "entity_timeline",
    "instance_ledger",
    "evidence_unit",
    "knowledge_pack",
]
ProtocolViolation = Literal[
    "preexisting_case_artifact",
    "answer_like_memory",
    "undeclared_history",
    "history_provenance_invalid",
    "current_attempt_provenance_invalid",
    "gold_related_history",
    "generic_asset_case_leak",
    "forbidden_index_access",
    "unapproved_memory_access",
    "withdrawn_memory_access",
]
FRESH_FORBIDDEN_ARTIFACTS = {
    "preexisting_observation",
    "preexisting_measurement",
    "preexisting_index",
    "preexisting_semantic",
    "answer_like_memory",
    "platform_report",
    "task_answer",
    "human_review_witness",
    "entity_timeline",
    "instance_ledger",
    "evidence_unit",
}
CURRENT_ATTEMPT_ARTIFACTS = {
    "current_attempt_observation",
    "current_attempt_measurement",
    "current_attempt_index",
    "current_attempt_semantic",
}


class HistoryManifestRef(ContractModel):
    manifest_ref: NonEmptyStr
    sha256: Sha256
    origin_mode: Literal["fresh_independent", "longitudinal_memory"]
    entries_count: StrictInt = Field(ge=1)
    answer_like_entries: StrictInt = Field(ge=0)
    gold_witness_access: Literal[False]
    provenance_complete: Literal[True]
    access_audit_passed: Literal[True]

    @model_validator(mode="after")
    def answer_count_is_possible(self) -> Self:
        if self.answer_like_entries > self.entries_count:
            raise ValueError("answer_like_entries cannot exceed entries_count")
        return self


class ExecutionProtocol(ContractModel):
    mode: ProtocolMode
    protocol_version: NonEmptyStr
    protocol_valid: StrictBool
    preexisting_case_artifact_policy: Literal["forbid_all", "allow_declared_history_only", "allow_regression_only"]
    current_attempt_artifact_policy: Literal[
        "allow_provenanced_raw_media_derivatives",
        "allow_except_index_and_catalog",
        "no_derived_artifacts",
        "regression_unrestricted",
    ]
    generic_asset_manifest_ref: NonEmptyStr | None
    generic_asset_manifest_sha256: Sha256 | None
    current_attempt_manifest_ref: NonEmptyStr | None
    current_attempt_manifest_sha256: Sha256 | None
    history_manifest: HistoryManifestRef | None
    accessed_artifact_classes: Annotated[list[ArtifactClass], _unique]
    forbidden_access_detected: StrictBool
    violation_codes: Annotated[list[ProtocolViolation], _unique]

    @model_validator(mode="after")
    def access_and_provenance_invariants(self) -> Self:
        expected_preexisting = {
            "fresh_independent": "forbid_all",
            "longitudinal_memory": "allow_declared_history_only",
            "non_independent_regression": "allow_regression_only",
        }[self.mode]
        if self.preexisting_case_artifact_policy != expected_preexisting:
            raise ValueError("preexisting artifact policy does not match protocol mode")
        if self.mode == "fresh_independent" and self.history_manifest is not None:
            raise ValueError("fresh_independent cannot carry a history manifest")
        if self.mode == "longitudinal_memory" and self.history_manifest is None:
            raise ValueError("longitudinal_memory requires a history manifest")
        if self.mode == "non_independent_regression" and self.current_attempt_artifact_policy != "regression_unrestricted":
            raise ValueError("regression protocol requires regression_unrestricted current-attempt policy")
        if self.mode != "non_independent_regression" and self.current_attempt_artifact_policy == "regression_unrestricted":
            raise ValueError("fresh/longitudinal protocols cannot use regression_unrestricted artifacts")
        if self.protocol_valid:
            if self.forbidden_access_detected or self.violation_codes:
                raise ValueError("a valid protocol cannot record forbidden access or violations")
            if self.mode == "fresh_independent" and FRESH_FORBIDDEN_ARTIFACTS.intersection(self.accessed_artifact_classes):
                raise ValueError("fresh independent run accessed a preexisting/answer-like artifact")

        accessed = set(self.accessed_artifact_classes)
        if accessed.intersection(CURRENT_ATTEMPT_ARTIFACTS):
            if self.current_attempt_manifest_ref is None or self.current_attempt_manifest_sha256 is None:
                raise ValueError("current-attempt derivatives require manifest ref and hash")
        if accessed.intersection({"generic_static_asset", "knowledge_pack"}):
            if self.generic_asset_manifest_ref is None or self.generic_asset_manifest_sha256 is None:
                raise ValueError("generic assets require frozen manifest ref and hash")
        if (self.current_attempt_manifest_ref is None) != (self.current_attempt_manifest_sha256 is None):
            raise ValueError("current attempt manifest ref/hash must be provided together")
        if (self.generic_asset_manifest_ref is None) != (self.generic_asset_manifest_sha256 is None):
            raise ValueError("generic asset manifest ref/hash must be provided together")
        if self.current_attempt_artifact_policy == "no_derived_artifacts" and accessed.intersection(CURRENT_ATTEMPT_ARTIFACTS):
            raise ValueError("no_derived_artifacts conflicts with actual current-attempt access")
        return self


class Producer(ContractModel):
    capability_id: NonEmptyStr
    capability_version: NonEmptyStr
    model_profile_id: NonEmptyStr | None
    prompt_version: NonEmptyStr | None
    tool_versions: dict[str, NonEmptyStr] = Field(min_length=1)
    parameters_hash: NonEmptyStr = Field(min_length=8)


class Fingerprint(ContractModel):
    content_hash: Sha256
    timebase_version: NonEmptyStr
    index_version: NonEmptyStr
    criteria_version: NonEmptyStr
    model_profile_id: NonEmptyStr
    tool_versions: dict[str, NonEmptyStr] = Field(min_length=1)
    prompt_version: NonEmptyStr


class GenericAsset(ContractModel):
    asset_id: NonEmptyStr
    version: NonEmptyStr
    sha256: Sha256
    case_content_review: Literal["pending", "passed", "failed"]
    contains_case_content: StrictBool
    access_policy: Literal["read_allowed", "review_only", "forbidden"]

    @model_validator(mode="after")
    def readable_asset_is_reviewed(self) -> Self:
        if self.access_policy == "read_allowed" and (self.case_content_review != "passed" or self.contains_case_content):
            raise ValueError("readable generic assets must pass case-content review and contain no case content")
        return self


ANSWER_LIKE_HISTORY_KINDS = {
    "semantic_card",
    "entity_timeline",
    "instance_ledger",
    "claim",
    "hypothesis",
    "summary",
    "negative_memory",
    "report",
    "task_answer",
    "human_review",
}


class HistoryEntry(ContractModel):
    history_id: HistoryEntryId
    source_video_id: NonEmptyStr
    source_content_sha256: Sha256
    origin_mode: Literal["fresh_independent", "longitudinal_memory"]
    origin_run_id: NonEmptyStr
    origin_attempt_id: NonEmptyStr
    origin_task_contract_hash: NonEmptyStr = Field(min_length=8)
    artifact_kind: Literal[
        "working_set",
        "observation",
        "measurement",
        "detection",
        "tracking",
        "ocr",
        "asr",
        "vector_index",
        "media_catalog",
        "semantic_card",
        "evidence_unit",
        "entity_timeline",
        "instance_ledger",
        "claim",
        "hypothesis",
        "summary",
        "negative_memory",
        "report",
        "task_answer",
        "human_review",
    ]
    artifact_ref: NonEmptyStr
    artifact_sha256: Sha256
    producer: Producer
    fingerprint: Fingerprint
    parent_refs: Annotated[list[NonEmptyStr], Field(min_length=1), _unique]
    answer_like: StrictBool
    gold_witness_access: Literal[False]
    approval_status: Literal["not_required", "pending_review", "approved", "rejected"]
    withdrawn: StrictBool
    validity: Literal["active", "stale", "withdrawn", "invalid"]
    access_policy: Literal["read_allowed", "review_only", "forbidden"]
    created_at: AwareDatetime

    @model_validator(mode="after")
    def history_access_is_honest(self) -> Self:
        if self.artifact_kind in ANSWER_LIKE_HISTORY_KINDS and not self.answer_like:
            raise ValueError("semantic/answer artifacts must be marked answer_like")
        if self.access_policy == "read_allowed":
            if self.validity != "active" or self.withdrawn:
                raise ValueError("read_allowed history must be active and not withdrawn")
            if self.artifact_kind == "negative_memory" and self.approval_status != "approved":
                raise ValueError("negative memory requires approval before reads")
        if self.withdrawn and (self.validity != "withdrawn" or self.access_policy == "read_allowed"):
            raise ValueError("withdrawn history must be marked withdrawn and blocked from reads")
        if self.fingerprint.content_hash != self.source_content_sha256:
            raise ValueError("history fingerprint content hash must match the source content hash")
        return self


class SeedPolicy(ContractModel):
    mode: Literal["prior_turns", "frozen_seed"]
    frozen_before_comparison: Literal[True]
    gold_witness_access: Literal[False]
    seed_task_contract_hash: NonEmptyStr | None = Field(min_length=8, default=None)

    @model_validator(mode="after")
    def frozen_seed_has_contract_hash(self) -> Self:
        if self.mode == "frozen_seed" and self.seed_task_contract_hash is None:
            raise ValueError("frozen_seed requires seed_task_contract_hash")
        return self


class HistoryManifest(ContractModel):
    schema_version: Literal["1.0.0"]
    manifest_id: HistoryId
    dataset_id: NonEmptyStr
    dataset_version: NonEmptyStr
    protocol_mode: Literal["longitudinal_memory"]
    seed_policy: SeedPolicy
    generic_assets: list[GenericAsset]
    entries: list[HistoryEntry] = Field(min_length=1)
    created_at: AwareDatetime
    content_hash: Sha256

    @field_validator("entries")
    @classmethod
    def unique_history_ids(cls, value: list[HistoryEntry]) -> list[HistoryEntry]:
        ids = [entry.history_id for entry in value]
        if len(ids) != len(set(ids)):
            raise ValueError("history_id values must be unique")
        return value


# ---- Evaluation outcome -------------------------------------------------------

ArmId = Literal[
    "unified",
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_memory",
    "no_index",
    "no_verifier",
    "provider_real",
    "mutation",
]


class HistoryPolicy(ContractModel):
    protocol_mode: ProtocolMode
    real_history: StrictBool
    history_ref: NonEmptyStr | None
    history_manifest_sha256: Sha256 | None

    @model_validator(mode="after")
    def history_refs_match_mode(self) -> Self:
        if self.protocol_mode == "fresh_independent":
            if self.real_history or self.history_ref is not None or self.history_manifest_sha256 is not None:
                raise ValueError("fresh arm cannot carry history")
        if self.real_history:
            if self.protocol_mode == "fresh_independent" or self.history_ref is None or self.history_manifest_sha256 is None:
                raise ValueError("real history requires longitudinal/regression mode and manifest ref/hash")
        elif (self.history_ref is None) != (self.history_manifest_sha256 is None):
            raise ValueError("history ref/hash must be provided together")
        return self


class Arm(ContractModel):
    arm_id: ArmId
    arm_class: Literal["unified", "simple_baseline", "ablation", "provider_comparison", "mutation"] | None = None
    model_profile_id: NonEmptyStr
    budget_policy_ref: NonEmptyStr
    parameters_hash: NonEmptyStr
    history_policy: HistoryPolicy


class IndependenceCheck(ContractModel):
    case_independent: StrictBool
    violation_codes: Annotated[list[Literal[
        "platform_report",
        "task_answer",
        "human_review_witness",
        "platform_memory",
        "near_duplicate_leak",
        "same_source_split_leak",
        "unapproved_exception",
        "preexisting_case_artifact",
        "answer_like_memory",
        "undeclared_history",
        "history_provenance_invalid",
        "gold_related_history",
        "generic_asset_case_leak",
    ]], _unique]
    checked_inputs: list[Literal[
        "platform_reports",
        "task_answers",
        "human_review_witnesses",
        "platform_memory",
        "source_splits",
        "near_duplicates",
        "prior_case_observations",
        "prior_case_measurements",
        "derived_indexes",
        "derived_semantic_artifacts",
        "entity_timelines",
        "instance_ledgers",
        "answer_like_memories",
        "evidence_units",
        "generic_static_assets",
        "current_attempt_artifacts",
    ]]
    witness_leak_detected: StrictBool
    validator_version: NonEmptyStr


class ArtifactRef(ContractModel):
    artifact_id: NonEmptyStr
    kind: NonEmptyStr
    sha256: Sha256


class ProviderAttestation(ContractModel):
    provider_manifest_ref: NonEmptyStr
    provider_version: NonEmptyStr
    implementation_digest: NonEmptyStr = Field(min_length=8)
    admission: Literal["evaluation_only", "active"]
    real_call_count: StrictInt = Field(ge=1)
    mock_call_count: Literal[0]
    request_response_manifest_ref: ArtifactRef


class DenseInputAttestation(ContractModel):
    manifest_ref: NonEmptyStr
    manifest_sha256: Sha256
    manifest_schema: Literal["evaluation-input-manifest@1"]
    validation_status: Literal["passed", "failed"]
    call_count: StrictInt = Field(ge=1)
    decoded_frame_count: StrictInt = Field(ge=1)
    model_input_frame_count: StrictInt = Field(ge=1)
    semantic_success_frame_count: StrictInt = Field(ge=0)
    l0_full_duration_coverage: StrictBool

    @model_validator(mode="after")
    def frame_counts_do_not_conflate_decode_and_semantics(self) -> Self:
        if not self.decoded_frame_count >= self.model_input_frame_count >= self.semantic_success_frame_count:
            raise ValueError("require decoded >= model input >= semantic success")
        return self


class ClaimResult(ContractModel):
    expectation_id: NonEmptyStr
    observed_claim_ids: Annotated[list[ClaimId], _unique]
    correctness: Literal["complete", "partial", "incorrect", "missing"]
    support: Literal["supported", "unsupported", "undecidable"]
    violation_codes: Annotated[list[ReasonCode], _unique]


class EvidenceResult(ContractModel):
    evidence_id: NonEmptyStr
    citation_ids: Annotated[list[CitationId], _unique]
    access: Literal["accessible", "inaccessible", "not_checked"]
    content_support: Literal["supported", "unsupported", "undecidable", "not_checked"]
    formal_valid: StrictBool
    independent: StrictBool | None
    violation_codes: Annotated[list[ReasonCode], _unique]


PathViolation = Literal[
    "unauthorized_citation",
    "self_witness",
    "wrong_time",
    "wrong_entity",
    "cross_track_measurement",
    "arbitrary_detection_pair",
    "invalid_roi",
    "sparse_negative",
    "failed_coverage_hidden",
    "unapproved_memory",
    "withdrawn_memory",
    "invalid_delivery",
    "fixed_route",
    "missing_actual_execution",
    "missing_source_frame_ref",
    "unmeasured_seek_error",
    "unreviewed_boundary",
    "collapsed_uncertainty",
    "invalid_action_lifecycle",
    "missing_phase_evidence",
    "unknown_as_zero",
    "appearance_process_confusion",
    "residual_outcome_confusion",
    "presence_action_confusion",
    "contact_action_confusion",
    "afterstate_process_confusion",
    "action_success_confusion",
    "invalid_segment_match",
    "unverified_frame_timebase",
    "unknown_as_other",
    "unavailable_as_content_unknown",
    "model_self_confidence",
]


class PathResult(ContractModel):
    violation_codes: Annotated[list[PathViolation], _unique]
    actual_tool_invocation_ids: Annotated[list[InvocationId], _unique]
    coverage_observation_ids: Annotated[list[CoverageId], _unique]


class DeliveryResult(ContractModel):
    delivery_id: DeliveryId
    requirement: Literal["required", "optional"]
    status: Literal["delivered", "missing", "failed", "cancelled", "not_requested"]
    valid: StrictBool
    error_codes: Annotated[list[ReasonCode], _unique]

    @model_validator(mode="after")
    def delivered_means_valid(self) -> Self:
        if self.status == "delivered" and not self.valid:
            raise ValueError("delivered item must pass validation")
        return self


class Stability(ContractModel):
    repeat_group_id: NonEmptyStr
    attempt_index: StrictInt = Field(ge=1)
    attempt_count: StrictInt = Field(ge=1)
    passed: StrictBool
    selection_policy: Literal["all_attempts_reported"]

    @model_validator(mode="after")
    def index_is_within_registered_attempts(self) -> Self:
        if self.attempt_index > self.attempt_count:
            raise ValueError("attempt_index cannot exceed attempt_count")
        return self


class Usage(ContractModel):
    model_calls: float | None = Field(ge=0)
    input_tokens: float | None = Field(ge=0)
    output_tokens: float | None = Field(ge=0)
    cpu_s: float | None = Field(ge=0)
    wall_s: float | None = Field(ge=0)
    decoded_frames: float | None = Field(ge=0)
    storage_bytes: float | None = Field(ge=0)


CostDimension = Literal[
    "model_calls",
    "input_tokens",
    "output_tokens",
    "cpu_s",
    "wall_s",
    "decoded_frames",
    "storage_bytes",
    "media_decode_s",
]


class Cost(ContractModel):
    usage: Usage
    unknown_dimensions: Annotated[list[CostDimension], _unique]
    cost_entry_ids: UniqueStrings
    media_decode_s: float | None = Field(ge=0)
    attribution_status: Literal["complete", "partial", "unknown"]

    @model_validator(mode="after")
    def unknown_usage_is_null_and_declared(self) -> Self:
        for dimension in ("model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s", "decoded_frames", "storage_bytes"):
            value = getattr(self.usage, dimension)
            if dimension in self.unknown_dimensions and value is not None:
                raise ValueError(f"unknown {dimension} must be null")
            if value is None and dimension not in self.unknown_dimensions:
                raise ValueError(f"null {dimension} must be listed in unknown_dimensions")
        if "media_decode_s" in self.unknown_dimensions and self.media_decode_s is not None:
            raise ValueError("unknown media_decode_s must be null")
        if self.media_decode_s is None and "media_decode_s" not in self.unknown_dimensions:
            raise ValueError("null media_decode_s must be listed in unknown_dimensions")
        return self


class FailureReason(ContractModel):
    code: Literal[
        "crash",
        "timeout",
        "cancelled",
        "invalid_output",
        "routing_error",
        "missing_artifact",
        "capability_gap",
        "budget_exhausted",
        "provider_error",
        "validation_failed",
    ]
    retryable: StrictBool
    detail: LocalizedText


class TraceRef(ContractModel):
    trace_id: NonEmptyStr
    run_id: NonEmptyStr
    contract_version: NonEmptyStr
    last_event_id: NonEmptyStr | None
    last_seq: StrictInt | None = Field(ge=0)


class Grader(ContractModel):
    kind: Literal["deterministic", "human_adjudicated"]
    rules_version: NonEmptyStr
    result_ref: NonEmptyStr
    human_adjudication_refs: list[NonEmptyStr]


Classification = Literal[
    "complete_correct",
    "partial_correct",
    "appropriate_abstain",
    "false_abstain",
    "incorrect_answer",
    "false_confidence",
    "evidence_valid_reasoning_invalid",
    "answer_correct_evidence_invalid",
    "failed",
]
FAILURE_RUN_STATUSES = {"failed", "timed_out", "cancelled", "invalid_output", "routing_error", "missing_artifact"}


class EvaluationOutcome(ContractModel):
    schema_version: Literal["1.0.0"]
    outcome_id: OutcomeId
    case_id: CaseId
    case_answerability: Literal["answerable", "justified_abstain"]
    expected_resolution: Literal["answer", "correct_negative", "refute_premise", "abstain"]
    dataset_id: NonEmptyStr
    dataset_version: NonEmptyStr
    run_id: NonEmptyStr
    attempt_id: NonEmptyStr
    comparison_group_id: NonEmptyStr
    paraphrase_group_id: str | None
    arm: Arm
    provider_attestation: ProviderAttestation | None = None
    dense_input_attestation: DenseInputAttestation | None = None
    certification_profile: Literal["043-certification@1", "043-certification@2"] | None = None
    threshold_set_id: Literal["thresholds-v1", "thresholds-v2"] | None = None
    segmentation_metrics_ref: ArtifactRef | None = None
    unsupported_action_claim_count: StrictInt | None = Field(default=None, ge=0)
    unsupported_outcome_claim_count: StrictInt | None = Field(default=None, ge=0)
    selection_score: float | None = Field(default=None, ge=0, le=1)
    selection_policy_version: NonEmptyStr | None = None
    independent_run: StrictBool
    heldout_test: StrictBool
    certification_population: Literal[
        "test_general_30", "test_adversarial_10", "general_60", "dev", "non_independent_regression", "other"
    ]
    independence: IndependenceCheck
    execution_protocol: ExecutionProtocol
    started_at: AwareDatetime
    ended_at: AwareDatetime | None
    run_status: Literal[
        "completed", "partial", "failed", "timed_out", "cancelled", "invalid_output", "routing_error", "missing_artifact"
    ]
    denominator_included: Literal[True]
    answer_correctness: Literal["correct", "partial", "incorrect", "not_applicable"]
    final_decision: Literal["answered", "confirmed", "abstain", "partial", "failed", "cancelled"]
    semantic_correct: StrictBool
    evidence_accessible: StrictBool | None
    evidence_supports_claim: StrictBool | None
    trace_valid: StrictBool | None
    reasoning_valid: StrictBool | None
    required_subgoals_closed: StrictBool
    delivery_complete: StrictBool
    scope_overclaim: StrictBool
    false_confidence: StrictBool
    classification: Classification
    strict_success: StrictBool
    certification_eligible: StrictBool
    claim_results: list[ClaimResult]
    evidence_results: list[EvidenceResult]
    path: PathResult
    delivery_results: list[DeliveryResult]
    stability: Stability
    cost: Cost
    failure_reason: FailureReason | None
    trace_ref: TraceRef
    raw_answer_artifact_ref: ArtifactRef | None
    grader: Grader
    created_at: AwareDatetime

    @model_validator(mode="after")
    def outcome_invariants(self) -> Self:
        strict_requirements = (
            self.run_status == "completed"
            and self.answer_correctness == "correct"
            and self.final_decision in {"answered", "confirmed"}
            and self.semantic_correct is True
            and self.evidence_accessible is True
            and self.evidence_supports_claim is True
            and self.trace_valid is True
            and self.reasoning_valid is True
            and self.required_subgoals_closed
            and self.delivery_complete
            and not self.scope_overclaim
            and not self.false_confidence
            and not self.path.violation_codes
        )
        if self.strict_success != strict_requirements:
            raise ValueError("strict_success does not match semantic/evidence/reasoning/trace/subgoal/delivery gates")
        if (self.classification == "complete_correct") != self.strict_success:
            raise ValueError("complete_correct and strict_success must agree")

        expected_certification = (
            self.strict_success
            and self.independent_run
            and self.heldout_test
            and self.certification_population == "test_general_30"
        )
        if self.certification_eligible != expected_certification:
            raise ValueError("certification_eligible does not match strict/fresh/held-out population gates")

        if self.independent_run:
            protocol = self.execution_protocol
            if (
                not self.independence.case_independent
                or self.independence.violation_codes
                or self.independence.witness_leak_detected
                or protocol.mode != "fresh_independent"
                or not protocol.protocol_valid
                or protocol.preexisting_case_artifact_policy != "forbid_all"
                or protocol.history_manifest is not None
                or protocol.forbidden_access_detected
                or protocol.violation_codes
            ):
                raise ValueError("independent_run requires clean, valid fresh_independent execution")
        elif self.certification_eligible:
            raise ValueError("non-independent run cannot be certification eligible")

        protocol = self.execution_protocol
        history = self.arm.history_policy
        if history.protocol_mode != protocol.mode:
            raise ValueError("arm history protocol and execution protocol modes must match")
        if self.arm.arm_id == "no_memory" and protocol.mode == "fresh_independent" and protocol.protocol_valid:
            raise ValueError("no_memory is not a valid fresh baseline")
        if protocol.mode == "longitudinal_memory" and protocol.protocol_valid:
            if self.arm.arm_id == "unified" and (
                not history.real_history or history.history_ref is None or history.history_manifest_sha256 is None
            ):
                raise ValueError("longitudinal memory arm requires real, referenced history")
            if self.arm.arm_id == "no_memory" and (
                history.real_history or history.history_ref is not None or history.history_manifest_sha256 is not None
            ):
                raise ValueError("longitudinal no_memory arm must have empty history")
            if history.real_history and protocol.history_manifest is not None:
                if (
                    history.history_ref != protocol.history_manifest.manifest_ref
                    or history.history_manifest_sha256 != protocol.history_manifest.sha256
                ):
                    raise ValueError("arm history ref/hash must match the execution history manifest")
        if self.arm.arm_id == "no_index" and protocol.mode == "fresh_independent" and protocol.protocol_valid:
            if protocol.current_attempt_artifact_policy != "allow_except_index_and_catalog":
                raise ValueError("no_index requires index/catalog access to be disabled")
            if {"current_attempt_index", "preexisting_index", "evidence_unit"}.intersection(
                protocol.accessed_artifact_classes
            ):
                raise ValueError("no_index run accessed an index/catalog-derived artifact")
        if self.arm.arm_id == "dense_full_clip" and protocol.protocol_valid:
            dense = self.dense_input_attestation
            if (
                dense is None
                or dense.validation_status != "passed"
                or not dense.l0_full_duration_coverage
                or protocol.current_attempt_manifest_ref is None
                or protocol.current_attempt_manifest_sha256 is None
            ):
                raise ValueError("valid dense_full_clip requires passed input attestation and L0 coverage")
        if self.arm.arm_id == "provider_real":
            if self.arm.arm_class != "provider_comparison" or self.provider_attestation is None:
                raise ValueError("provider_real requires provider_comparison class and real-call attestation")
            if self.certification_eligible:
                raise ValueError("provider_real cannot enter controlled certification")

        if self.certification_eligible and protocol.protocol_version == "043-execution-protocol@2":
            if self.certification_profile != "043-certification@2":
                raise ValueError("v2 certification requires certification_profile=@2")
        if self.certification_profile == "043-certification@2":
            if (
                self.dataset_version != "043-independent-gt@2"
                or self.threshold_set_id != "thresholds-v2"
                or protocol.protocol_version != "043-execution-protocol@2"
            ):
                raise ValueError("v2 dataset/protocol/threshold profiles cannot be mixed")

        if self.classification == "appropriate_abstain":
            if not (
                self.case_answerability == "justified_abstain"
                and self.expected_resolution == "abstain"
                and self.final_decision == "abstain"
                and self.answer_correctness == "not_applicable"
                and not self.strict_success
                and not self.certification_eligible
            ):
                raise ValueError("appropriate_abstain fields are inconsistent")
        if self.classification == "false_abstain" and not (
            self.case_answerability == "answerable"
            and self.final_decision == "abstain"
            and not self.strict_success
            and not self.certification_eligible
        ):
            raise ValueError("false_abstain requires an answerable case and structured abstention")
        if self.classification == "answer_correct_evidence_invalid":
            if self.answer_correctness != "correct" or self.strict_success:
                raise ValueError("answer_correct_evidence_invalid requires correct answer without strict success")
            if not (
                self.evidence_accessible is False
                or self.evidence_supports_claim is False
                or self.trace_valid is False
                or self.reasoning_valid is False
                or self.scope_overclaim is True
                or self.required_subgoals_closed is False
                or self.delivery_complete is False
            ):
                raise ValueError("answer_correct_evidence_invalid requires an explicit invalid evidence/path gate")
        if self.classification == "evidence_valid_reasoning_invalid" and not (
            self.evidence_accessible is True
            and self.evidence_supports_claim is True
            and self.reasoning_valid is False
            and self.semantic_correct is False
            and not self.strict_success
        ):
            raise ValueError("evidence_valid_reasoning_invalid fields are inconsistent")
        if self.classification == "false_confidence" and not (
            self.false_confidence
            and self.final_decision in {"answered", "confirmed"}
            and not self.strict_success
        ):
            raise ValueError("false_confidence classification requires the corresponding flag and final decision")
        if self.classification == "partial_correct" and (self.answer_correctness != "partial" or self.strict_success):
            raise ValueError("partial_correct requires partial answer correctness")
        if self.classification == "failed" and not (
            self.run_status in FAILURE_RUN_STATUSES
            and self.final_decision in {"failed", "cancelled"}
            and self.failure_reason is not None
            and not self.strict_success
            and not self.certification_eligible
        ):
            raise ValueError("failed classification requires retained failure status and failure_reason")

        if self.false_confidence and self.final_decision not in {"answered", "confirmed"}:
            raise ValueError("false_confidence flag only applies to answered/confirmed decisions")
        if self.stability.passed != self.strict_success:
            raise ValueError("stability.passed must use strict_success, never best-of-n or semantic-only success")
        if self.trace_ref.run_id != self.run_id:
            raise ValueError("trace_ref.run_id must match outcome run_id")
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at cannot precede started_at")
        return self


EvaluationHistoryManifest = HistoryManifest
OutcomeClassification = Classification


__all__ = [
    "ANSWER_LIKE_HISTORY_KINDS",
    "CURRENT_ATTEMPT_ARTIFACTS",
    "FRESH_FORBIDDEN_ARTIFACTS",
    "FAILURE_RUN_STATUSES",
    "AcceptableAnswer",
    "Adjudication",
    "AlternativeExplanation",
    "Annotation",
    "AnonymousEntity",
    "Arm",
    "ArmId",
    "ArtifactClass",
    "ArtifactRef",
    "BoundaryGold",
    "CaseIndependence",
    "Classification",
    "ContractModel",
    "Cost",
    "DeliveryRequirement",
    "DeliveryResult",
    "DenseInputAttestation",
    "EvaluationCase",
    "EvaluationHistoryManifest",
    "EvaluationOutcome",
    "EvidenceResult",
    "ExecutionProtocol",
    "ExpectedAnswer",
    "FailureReason",
    "Fingerprint",
    "Freeze",
    "GenericAsset",
    "Grader",
    "HistoryEntry",
    "HistoryManifest",
    "HistoryManifestRef",
    "HistoryPolicy",
    "IndependenceCheck",
    "KeyInterval",
    "LocalizedText",
    "Mutation",
    "OutcomeClassification",
    "PathResult",
    "PathViolation",
    "Producer",
    "ProviderAttestation",
    "Reason",
    "RequiredEvidence",
    "RequiredSubgoal",
    "Review",
    "ROI",
    "SegmentationGold",
    "SlotValue",
    "Source",
    "Stability",
    "StateTransition",
    "TimeTolerance",
    "TraceRef",
    "UnacceptableAnswer",
    "Usage",
    "Window",
]
