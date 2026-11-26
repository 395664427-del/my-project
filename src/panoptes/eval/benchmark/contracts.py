"""Typed contracts for the isolated 044 benchmark harness.

These models mirror the versioned JSON Schemas and keep cross-field rules next to
 the data. They never create a production provider, agent tool, or run store.
"""
from __future__ import annotations

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LocalizedReason(ContractModel):
    reason_code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    detail_zh: str = Field(min_length=1)
    detail_en: str = Field(min_length=1)


class Arm(ContractModel):
    role: Literal["our", "external"]
    model_profile_id: str = Field(min_length=1)
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    provider_version: str | None = None


class CaseRef(ContractModel):
    case_id: str = Field(min_length=1)
    source_content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    question_hash: str = Field(min_length=8)


class Provenance(ContractModel):
    producer: str = Field(min_length=1)
    version: str = Field(min_length=1)
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: str


class Sanitization(ContractModel):
    credentials_removed: Literal[True]
    signed_urls_removed: Literal[True]
    reasoning_text_removed: Literal[True]


class AnswerArtifact(ContractModel):
    artifact_id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    side: Literal["our", "external"]
    kind: Literal["answer", "report"]
    text: str
    content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    structured_facets: dict[str, Any] | None
    source_refs: list[str]
    provenance: Provenance
    sanitization: Sanitization
    supersedes: list[str]

    @model_validator(mode="after")
    def content_hash_matches(self) -> "AnswerArtifact":
        actual = hashlib.sha256(self.text.encode("utf-8")).hexdigest()
        if actual != self.content_sha256:
            raise ValueError("answer content_sha256 does not match its immutable text")
        return self


class Usage(ContractModel):
    model_calls: float | None = Field(default=None, ge=0)
    input_tokens: float | None = Field(default=None, ge=0)
    output_tokens: float | None = Field(default=None, ge=0)
    cpu_s: float | None = Field(default=None, ge=0)
    wall_s: float | None = Field(default=None, ge=0)
    decoded_frames: float | None = Field(default=None, ge=0)
    storage_bytes: float | None = Field(default=None, ge=0)


COST_DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes", "media_decode_s",
)


class ComparisonCost(ContractModel):
    usage: Usage
    unknown_dimensions: list[str]
    not_comparable_dimensions: list[str]
    media_decode_s: float | None = Field(default=None, ge=0)
    attribution_status: Literal["complete", "partial", "unknown", "not_comparable"]

    @model_validator(mode="after")
    def unknown_is_null(self) -> "ComparisonCost":
        for name in self.unknown_dimensions:
            if name not in COST_DIMENSIONS:
                raise ValueError(f"unsupported cost dimension: {name}")
            if name != "media_decode_s" and getattr(self.usage, name) is not None:
                raise ValueError(f"unknown {name} must be null")
        if "media_decode_s" in self.unknown_dimensions and self.media_decode_s is not None:
            raise ValueError("unknown media_decode_s must be null")
        for name in COST_DIMENSIONS[:-1]:
            if getattr(self.usage, name) is None and name not in self.unknown_dimensions:
                raise ValueError(f"null {name} must be declared unknown")
        if self.media_decode_s is None and "media_decode_s" not in self.unknown_dimensions:
            raise ValueError("null media_decode_s must be declared unknown")
        return self


class Failure(ContractModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    retryable: bool
    detail_zh: str = Field(min_length=1)
    detail_en: str = Field(min_length=1)


ATTEMPT_STATUSES = (
    "planned", "running", "completed", "partial", "failed", "timed_out",
    "cancelled", "invalid_output", "blocked",
)
TERMINAL_ATTEMPT_STATUSES = set(ATTEMPT_STATUSES[2:])


class PairedAttempt(ContractModel):
    pair_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    attempt_index: int = Field(ge=1)
    source_content_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    question_hash: str = Field(min_length=8)
    our_attempt_id: str = Field(min_length=1)
    external_attempt_id: str = Field(min_length=1)
    our_answer: AnswerArtifact | None
    external_answer: AnswerArtifact | None
    our_status: str
    external_status: str
    our_denominator_included: Literal[True]
    external_denominator_included: Literal[True]
    our_cost: ComparisonCost
    external_cost: ComparisonCost
    our_failure: Failure | None
    external_failure: Failure | None

    @model_validator(mode="after")
    def status_and_artifacts_are_honest(self) -> "PairedAttempt":
        for side, status, answer, failure in (
            ("our", self.our_status, self.our_answer, self.our_failure),
            ("external", self.external_status, self.external_answer, self.external_failure),
        ):
            if status not in ATTEMPT_STATUSES:
                raise ValueError(f"unsupported {side} status: {status}")
            if status == "completed" and answer is None:
                raise ValueError(f"{side} completed attempt requires an answer artifact")
            if status in {"planned", "running", "blocked"} and answer is not None:
                raise ValueError(f"{side} {status} cannot expose a completed answer")
            if status in {"failed", "timed_out", "cancelled", "invalid_output", "blocked"} and failure is None:
                raise ValueError(f"{side} {status} requires a typed failure")
            if answer is not None and answer.side != side:
                raise ValueError(f"{side} answer artifact has the wrong side")
        return self


class BenchmarkRun(ContractModel):
    schema_version: Literal["044-benchmark-run@1"]
    run_id: str = Field(pattern=r"^bmk_[A-Za-z0-9_-]+$")
    dataset_id: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    protocol_mode: Literal["fresh_independent", "non_independent_regression"]
    case_refs: list[CaseRef] = Field(min_length=1)
    our_arm: Arm
    external_arm: Arm
    scoring_version: str = Field(min_length=8)
    budget_ref: str | None = None
    cost_approval_ref: str | None = None
    attempts: list[PairedAttempt]
    status: Literal["draft", "ready", "running", "completed", "partial", "blocked", "cancelled"]
    created_at: str
    started_at: str | None
    ended_at: str | None

    @model_validator(mode="after")
    def completed_is_conserved(self) -> "BenchmarkRun":
        if self.our_arm.role != "our" or self.external_arm.role != "external":
            raise ValueError("benchmark arm roles are reversed or invalid")
        if self.status == "completed":
            if not self.attempts:
                raise ValueError("completed run requires attempts")
            for attempt in self.attempts:
                if attempt.our_status not in TERMINAL_ATTEMPT_STATUSES or attempt.external_status not in TERMINAL_ATTEMPT_STATUSES:
                    raise ValueError("completed run contains a non-terminal paired attempt")
        return self


class Facet(ContractModel):
    verdict: Literal["agree", "conflict", "unknown"]
    score: float | None = Field(default=None, ge=0, le=1)
    our_refs: list[str]
    external_refs: list[str]
    reason_code: str | None = None
    detail_zh: str | None = None
    detail_en: str | None = None

    @model_validator(mode="after")
    def unknown_has_no_score(self) -> "Facet":
        if self.verdict == "unknown" and self.score is not None:
            raise ValueError("unknown facet cannot have a numeric score")
        if self.verdict in {"conflict", "unknown"} and not (self.reason_code and self.detail_zh and self.detail_en):
            raise ValueError("conflict/unknown facet requires a localized reason")
        return self


class SimilarityFacets(ContractModel):
    conclusion: Facet
    entities: Facet
    detection_count: Facet
    unique_tracklet_count: Facet
    candidate_entity_count: Facet
    state: Facet
    action_outcome: Facet


class TextSimilarity(ContractModel):
    kind: Literal["lexical_similarity_not_semantic"]
    score: float = Field(ge=0, le=1)
    algorithm: Literal["deterministic_token_jaccard_v1"]


class TimeComparison(ContractModel):
    iou: float | None = Field(default=None, ge=0, le=1)
    center_mae_s: float | None = Field(default=None, ge=0)
    boundary_mae_s: float | None = Field(default=None, ge=0)
    alignment_ref: str | None
    match_policy: Literal["one_to_one_half_open_v1"] = "one_to_one_half_open_v1"
    status: Literal["comparable", "missing_one_side", "untrusted_timebase", "not_applicable"]

    @model_validator(mode="after")
    def comparable_requires_alignment(self) -> "TimeComparison":
        if self.status == "comparable" and not self.alignment_ref:
            raise ValueError("comparable time metrics require an alignment reference")
        if self.status != "comparable" and any(value is not None for value in (self.iou, self.center_mae_s, self.boundary_mae_s)):
            raise ValueError("non-comparable time metrics must be null")
        return self


class Difference(ContractModel):
    kind: Literal["conclusion", "entity", "count", "state", "time", "measurement", "coverage", "compliance", "run_failure", "unavailable"]
    our_refs: list[str]
    external_refs: list[str]
    reason_code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    detail_zh: str = Field(min_length=1)
    detail_en: str = Field(min_length=1)
    needs_adjudication: bool


class SimilarityResult(ContractModel):
    schema_version: Literal["044-similarity-result@1"]
    similarity_id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    rules_version: str = Field(min_length=8)
    facets: SimilarityFacets
    text_similarity: TextSimilarity | None
    time_comparison: TimeComparison
    differences: list[Difference]
    disclaimer: dict[str, str]

    @model_validator(mode="after")
    def disclaimer_is_fixed(self) -> "SimilarityResult":
        if self.disclaimer != {"zh": "相似不代表正确", "en": "Similarity is not correctness"}:
            raise ValueError("similarity disclaimer must be fixed and bilingual")
        return self


class Scorecard(ContractModel):
    classification: Literal[
        "complete_correct", "partial_correct", "appropriate_abstain", "false_abstain",
        "incorrect_answer", "false_confidence", "evidence_valid_reasoning_invalid",
        "answer_correct_evidence_invalid", "failed",
    ]
    strict_success: bool
    false_confidence: bool
    denominator_included: Literal[True]
    rules_version: Literal["043-investigation-score@1"]
    violations: list[str]


class Dimension(ContractModel):
    our: float | bool | None
    external: float | bool | None
    status: Literal["comparable", "unknown", "not_comparable"]

    @model_validator(mode="after")
    def comparable_has_values(self) -> "Dimension":
        if self.status == "comparable" and (self.our is None or self.external is None):
            raise ValueError("comparable dimension requires values on both sides")
        if self.status != "comparable" and (self.our is not None or self.external is not None):
            raise ValueError("unknown/not-comparable dimension values must be null")
        return self


class QualityDimensions(ContractModel):
    semantic: Dimension
    time: Dimension
    measurement: Dimension
    evidence: Dimension
    cost: Dimension


class QualityOutcome(ContractModel):
    schema_version: Literal["044-quality-outcome@1"]
    quality_id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    protocol_mode: Literal["fresh_independent", "non_independent_regression"]
    our_scorecard: Scorecard
    external_scorecard: Scorecard
    dimensions: QualityDimensions
    comparison: Literal["our_win", "external_win", "tie", "both_correct", "both_wrong", "undecidable"]
    difference_kind: Literal[
        "both_correct", "both_wrong", "semantic_advantage", "evidence_advantage",
        "measurement_disagreement", "coverage_disagreement", "compliance_disagreement",
        "run_failure", "undecidable",
    ]
    adjudication_refs: list[str]
    independent_quality_claim: bool
    limitations: list[LocalizedReason]

    @model_validator(mode="after")
    def independence_is_proven(self) -> "QualityOutcome":
        if self.protocol_mode == "non_independent_regression" and self.independent_quality_claim:
            raise ValueError("regression cannot make an independent quality claim")
        if self.independent_quality_claim and (self.protocol_mode != "fresh_independent" or not self.adjudication_refs):
            raise ValueError("independent quality claim requires fresh protocol and adjudication references")
        return self


class AuditItem(ContractModel):
    dimension: Literal[
        "planning", "execution", "tool_invocation", "evidence", "coverage",
        "measurement", "lifecycle", "stop_delivery", "report_compliance",
    ]
    status: Literal["pass", "fail", "not_run"]
    required: bool
    evidence_refs: list[str]
    violation_codes: list[str]
    detail_zh: str = Field(min_length=1)
    detail_en: str = Field(min_length=1)

    @model_validator(mode="after")
    def status_has_evidence(self) -> "AuditItem":
        if self.status == "pass" and (not self.evidence_refs or self.violation_codes):
            raise ValueError("pass requires evidence and no violations")
        if self.status == "fail" and not self.violation_codes:
            raise ValueError("fail requires violation codes")
        return self


AUDIT_DIMENSIONS = (
    "planning", "execution", "tool_invocation", "evidence", "coverage",
    "measurement", "lifecycle", "stop_delivery", "report_compliance",
)


class HarnessAudit(ContractModel):
    schema_version: Literal["044-harness-audit@1"]
    audit_id: str = Field(min_length=1)
    our_attempt_id: str = Field(min_length=1)
    rules_version: str = Field(min_length=8)
    items: list[AuditItem] = Field(min_length=9, max_length=9)
    maturity_decision: Literal["mechanism_pass", "real_run_pass", "independent_quality_pass", "blocked", "not_run"]
    overall_limitations: list[LocalizedReason]

    @model_validator(mode="after")
    def all_dimensions_and_maturity_are_consistent(self) -> "HarnessAudit":
        dimensions = [item.dimension for item in self.items]
        if set(dimensions) != set(AUDIT_DIMENSIONS) or len(set(dimensions)) != 9:
            raise ValueError("all nine audit dimensions must appear exactly once")
        if self.maturity_decision in {"mechanism_pass", "real_run_pass", "independent_quality_pass"}:
            for item in self.items:
                if item.required and item.status != "pass":
                    raise ValueError("a passing maturity decision cannot have failed/not-run required items")
        return self


ScoreValue = int | str | None


class ReviewDimensions(ContractModel):
    completeness: ScoreValue
    evidence: ScoreValue
    clarity: ScoreValue
    limitations: ScoreValue
    delivery: ScoreValue
    bilingual: ScoreValue
    compliance: ScoreValue

    @model_validator(mode="after")
    def scores_are_in_rubric(self) -> "ReviewDimensions":
        for name in ("completeness", "evidence", "clarity", "limitations", "delivery", "bilingual", "compliance"):
            value = getattr(self, name)
            if isinstance(value, int) and not 1 <= value <= 5:
                raise ValueError(f"{name} score must be between 1 and 5")
            if isinstance(value, str) and value not in {"pass", "fail", "not_run"}:
                raise ValueError(f"{name} score has an invalid rubric value")
        return self


class BlindItem(ContractModel):
    blind_id: str = Field(min_length=1)
    answer_artifact_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    blind_view_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    deidentification_status: Literal["passed", "failed"]
    source_identifier_findings: list[str]
    sealed_source_mapping_ref: str = Field(min_length=1)


class Review(ContractModel):
    review_id: str = Field(min_length=1)
    blind_id: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    dimensions: ReviewDimensions
    created_at: str
    supersedes: list[str]


class Adjudication(ContractModel):
    adjudication_id: str = Field(min_length=1)
    blind_id: str = Field(min_length=1)
    review_refs: list[str] = Field(min_length=2)
    dimensions: ReviewDimensions
    reason_zh: str = Field(min_length=1)
    reason_en: str = Field(min_length=1)
    adjudicator_id: str = Field(min_length=1)
    created_at: str


class ReportReviewSet(ContractModel):
    schema_version: Literal["044-report-review@1"]
    review_set_id: str = Field(min_length=1)
    rubric_version: str = Field(min_length=8)
    blind_items: list[BlindItem] = Field(min_length=1)
    reviews: list[Review]
    adjudications: list[Adjudication]
    source_reveal: dict[str, Any] | None
    formal_conclusion_allowed: bool

    @model_validator(mode="after")
    def formal_review_is_independent(self) -> "ReportReviewSet":
        if not self.formal_conclusion_allowed:
            return self
        if self.source_reveal is None or not self.adjudications:
            raise ValueError("formal conclusion requires adjudication and source reveal")
        if any(item.deidentification_status != "passed" for item in self.blind_items):
            raise ValueError("formal conclusion requires all blind items to be deidentified")
        for item in self.blind_items:
            reviewers = {review.reviewer_id for review in self.reviews if review.blind_id == item.blind_id}
            if len(reviewers) < 2:
                raise ValueError(f"blind item {item.blind_id} requires two different reviewers")
        return self


class EgressGrant(ContractModel):
    grant_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    approval_ref: str = Field(min_length=8)
    storage_key: str = Field(pattern=r"^tasks/[^/]+/[^/]+/[^/]+/.+$")
    url_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expires_at: str
    status: Literal["created", "active", "deleted", "delete_failed", "expired"]
    quarantine_ref: str | None
    deleted_at: str | None
    deletion_error: LocalizedReason | None

    @model_validator(mode="after")
    def cleanup_is_proven(self) -> "EgressGrant":
        if self.status == "delete_failed" and not (self.quarantine_ref and self.deletion_error):
            raise ValueError("delete_failed requires quarantine and a localized error")
        if self.status == "deleted" and not self.deleted_at:
            raise ValueError("deleted grant requires deleted_at")
        return self


class SseStats(ContractModel):
    event_count: int = Field(ge=0)
    response_bytes: int = Field(ge=0)
    answer_chars: int = Field(ge=0)
    reasoning_chars_discarded: int = Field(ge=0)
    reasoning_bytes_discarded: int = Field(ge=0)
    empty_choices_seen: bool
    done_seen: bool


class ExternalCallManifest(ContractModel):
    schema_version: Literal["044-external-call-manifest@1"]
    external_attempt_id: str = Field(min_length=1)
    public_request_id: str | None
    endpoint_fingerprint: str = Field(min_length=8)
    model: Literal["vlx-vr"]
    parameters_hash: str = Field(min_length=8)
    egress_grant: EgressGrant
    status: Literal[
        "prepared", "streaming", "content_finished", "completed", "failed", "timed_out",
        "cancel_requested", "stop_sent", "stop_failed", "cancelled", "invalid_output",
    ]
    answer_artifact_ref: str | None
    sse_stats: SseStats
    stop_status: Literal["not_requested", "requested", "succeeded", "failed"]
    stop_error: LocalizedReason | None
    late_result_status: Literal["none", "rejected_cancelled", "rejected_superseded", "rejected_revision"]
    usage: dict[str, Any] | None
    created_at: str
    ended_at: str | None

    @model_validator(mode="after")
    def completed_requires_done_answer_and_cleanup(self) -> "ExternalCallManifest":
        if self.status == "completed":
            if not self.public_request_id or not self.answer_artifact_ref:
                raise ValueError("completed external call requires public request and answer refs")
            if not self.sse_stats.done_seen or self.sse_stats.answer_chars < 1:
                raise ValueError("completed external call requires DONE and non-empty answer")
            if self.egress_grant.status != "deleted":
                raise ValueError("completed external call requires confirmed egress deletion")
        return self


__all__ = [name for name in list(globals()) if not name.startswith("_")]
