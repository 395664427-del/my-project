"""043 T168 domain-neutral temporal segmentation and evidence-confidence policy.

``TemporalSegmentationResult`` is typed tool output.  ``observation_payload``
projects it into the existing typed Observation envelope, while
``build_writeback_references`` only validates and returns references to an
existing EvidenceGraph/Coverage plus InstanceLedger values.  No store, executor,
provider call or second authority is implemented here.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from pydantic import AwareDatetime, Field, StrictBool, model_validator

from panoptes.evidence.coverage import CoverageObservation
from panoptes.evidence.graph import (
    EvidenceGraph,
    Measurement,
    Observation,
    ObservationPayload,
    Relation,
)
from panoptes.media.source_frames import (
    ArtifactRef,
    SourceFrameLocator,
    SourceTimingEvidence,
)

from .actions import (
    ActionState,
    ActivityStatus,
    BoundaryUncertainty,
    ContentVerificationStatus,
    EndVisibility,
    EvidenceConfidence,
    InstanceBoundary,
    InstanceLedgerEntry,
    LedgerPhase,
    LedgerPhaseEvidence,
    LimitingFactor,
    LocalizedText,
    OutcomeStatus,
    PhaseEvidence,
    Reason,
)
from .contracts import NonEmptyStr, SessionContractModel, Window

ResolutionStatus = Literal["resolved", "other", "content_undeterminable", "observation_unavailable"]
CONFIDENCE_POLICY_REF = "043.temporal-segmentation.evidence-confidence@1"
_FACTOR_ORDER: tuple[str, ...] = (
    "boundary_uncertain",
    "partial_occlusion",
    "attribution_uncertain",
    "sparse_evidence",
    "indirect_evidence",
    "conflicting_evidence",
    "content_not_reviewed",
)
_CONTENT_UNKNOWN_CODES = {
    "ambiguous_visible_evidence",
    "conflicting_visible_evidence",
    "not_observed_in_covered_scope",
}
_UNAVAILABLE_CODES = {
    "sampling_gap",
    "decode_failed",
    "vision_failed",
    "provider_missing",
    "roi_missing",
    "outside_clip",
    "unverified_timing",
    "boundary_review_failed",
}


def _add_estimation_reason_evidence_ids(value: Any) -> None:
    """Adapt T166 SourceFrameReason to this schema's common Reason shape."""

    if isinstance(value, dict):
        reason = value.get("estimation_reason")
        if isinstance(reason, dict):
            reason.setdefault("evidence_ids", [])
            if reason.get("code") not in _CONTENT_UNKNOWN_CODES | _UNAVAILABLE_CODES | {
                "other_taxonomy", "review_complete",
            }:
                reason["code"] = "unverified_timing"
        for child in value.values():
            _add_estimation_reason_evidence_ids(child)
    elif isinstance(value, list):
        for child in value:
            _add_estimation_reason_evidence_ids(child)


def _unique(values: Iterable[str], label: str) -> tuple[str, ...]:
    result = tuple(values)
    if len(set(result)) != len(result):
        raise ValueError(f"{label} must be unique")
    return result


def _window_contains(outer: Window, inner: Window) -> bool:
    return (
        outer.timebase_id == inner.timebase_id
        and outer.timebase_version == inner.timebase_version
        and outer.t_start <= inner.t_start
        and inner.t_end <= outer.t_end
    )


def _is_other_category(category_id: str) -> bool:
    return category_id == "other" or category_id.endswith(".other")


class MethodRef(SessionContractModel):
    capability_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,127}$")
    capability_version: NonEmptyStr
    provider_id: NonEmptyStr
    provider_version: NonEmptyStr
    parameters_hash: str = Field(min_length=8)


class SourceTimingRef(SessionContractModel):
    timing_id: str = Field(pattern=r"^tim_[A-Za-z0-9_-]+$")
    source_id: NonEmptyStr
    timebase_id: NonEmptyStr
    timebase_version: NonEmptyStr
    fps_mode: Literal["cfr", "vfr", "unknown"]
    frame_manifest_ref: ArtifactRef
    validity: Literal["valid", "invalid", "unknown"]
    origin: Literal["independent_decoder", "current_attempt", "legacy_unverified"]

    @model_validator(mode="after")
    def _origin_cannot_be_promoted(self) -> SourceTimingRef:
        if self.origin == "independent_decoder" and self.validity != "valid":
            raise ValueError("independent decoder timing reference must be valid")
        if self.origin == "legacy_unverified" and self.validity == "valid":
            raise ValueError("legacy unverified timing cannot be promoted to valid")
        return self

    @classmethod
    def from_evidence(cls, evidence: SourceTimingEvidence) -> SourceTimingRef:
        return cls(
            timing_id=evidence.timing_id,
            source_id=evidence.source_id,
            timebase_id=evidence.timebase_id,
            timebase_version=evidence.timebase_version,
            fps_mode=evidence.fps_mode,
            frame_manifest_ref=evidence.frame_manifest_ref,
            validity=evidence.validity,
            origin=evidence.origin,
        )


class SegmentCategory(SessionContractModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{0,127}$")
    label: LocalizedText


class AlternativeExplanation(SessionContractModel):
    hypothesis_id: str = Field(pattern=r"^hyp_[A-Za-z0-9_-]+$")
    status: Literal["not_excluded", "falsified", "supported", "undetermined"]
    evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _unique_references(self) -> AlternativeExplanation:
        _unique(self.evidence_ids, "alternative evidence_ids")
        return self


class CandidateBoundary(SessionContractModel):
    boundary_id: str = Field(pattern=r"^bnd_[A-Za-z0-9_-]+$")
    kind: Literal["start", "end", "transition"]
    provisional_t_s: float = Field(ge=0)
    candidate_neighborhood: Window
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _candidate_is_evidence_backed(self) -> CandidateBoundary:
        _unique(self.evidence_ids, "candidate boundary evidence_ids")
        neighborhood = self.candidate_neighborhood
        if not neighborhood.t_start <= self.provisional_t_s < neighborhood.t_end:
            raise ValueError("provisional boundary must be inside its candidate neighborhood")
        return self


class BoundaryReview(SessionContractModel):
    """The exact temporal-schema projection of T167's refinement review."""

    review_id: str = Field(pattern=r"^brev_[A-Za-z0-9_-]+$")
    candidate_boundary_id: str = Field(pattern=r"^bnd_[A-Za-z0-9_-]+$")
    execution_status: Literal["performed", "not_performed", "failed"]
    decision: Literal["localized", "rejected", "undeterminable"] | None
    before_frame: SourceFrameLocator | None = None
    center_frame: SourceFrameLocator | None = None
    after_frame: SourceFrameLocator | None = None
    observation_ids: tuple[str, ...] = ()
    refined_boundary: Window | None = None
    uncertainty: BoundaryUncertainty | None = None
    iterations: int = Field(default=0, ge=0)
    stop_reason: Reason

    @model_validator(mode="after")
    def _localized_review_has_real_ordered_reads(self) -> BoundaryReview:
        _unique(self.observation_ids, "boundary review observation_ids")
        for observation_id in self.observation_ids:
            if not observation_id.startswith("obs_"):
                raise ValueError("boundary review observation ids must use obs_ prefix")
        if self.execution_status == "not_performed":
            if self.decision is not None or self.refined_boundary is not None:
                raise ValueError("not_performed review cannot have a decision or refined boundary")
            if self.iterations != 0:
                raise ValueError("not_performed review requires iterations=0")
            if self.uncertainty is not None and self.uncertainty.review_id is not None:
                raise ValueError("not_performed review cannot claim reviewed uncertainty")
        if self.execution_status == "failed":
            if self.decision not in {None, "undeterminable"} or self.refined_boundary is not None:
                raise ValueError("failed review cannot produce a localized boundary")
        if self.execution_status == "performed" and self.decision == "localized":
            frames = (self.before_frame, self.center_frame, self.after_frame)
            if any(frame is None for frame in frames):
                raise ValueError("localized review requires before/center/after source frames")
            if len(self.observation_ids) < 3:
                raise ValueError("localized review requires at least three actual Observation reads")
            if self.refined_boundary is None or self.uncertainty is None or self.iterations < 1:
                raise ValueError("localized review requires refined boundary, uncertainty and iterations")
            uncertainty = self.uncertainty
            if uncertainty.review_id != self.review_id or uncertainty.unknown_reason is not None:
                raise ValueError("localized uncertainty must reference its review_id without unknown_reason")
            before, center, after = frames
            assert before is not None and center is not None and after is not None
            identities = {
                (frame.source_id, frame.timebase_id, frame.timebase_version)
                for frame in (before, center, after)
            }
            if len(identities) != 1:
                raise ValueError("localized review frames must share source and timebase")
            if not before.presentation_index < center.presentation_index < after.presentation_index:
                raise ValueError("localized review frames must satisfy before<center<after")
            if not all(frame.boundary_eligible for frame in (before, center, after)):
                raise ValueError("localized review requires boundary-eligible actual frames")
            times = (before.normalized_t_s, center.normalized_t_s, after.normalized_t_s)
            if any(value is None for value in times) or not times[0] < times[1] < times[2]:
                raise ValueError("localized review frame times must be strictly ordered")
            if (
                uncertainty.lower_s is None
                or uncertainty.upper_s is None
                or uncertainty.lower_s >= uncertainty.upper_s
            ):
                raise ValueError("localized review requires supported non-zero-width uncertainty")
            if uncertainty.lower_frame != before or uncertainty.upper_frame != after:
                raise ValueError("localized uncertainty frames must be the reviewed before/after frames")
            if (
                abs(self.refined_boundary.t_start - uncertainty.lower_s) > 1e-6
                or abs(self.refined_boundary.t_end - uncertainty.upper_s) > 1e-6
            ):
                raise ValueError("refined boundary and uncertainty must describe the same interval")
            if self.stop_reason.code != "review_complete":
                raise ValueError("localized review stop_reason must be review_complete")
        if self.decision != "localized" and self.refined_boundary is not None:
            raise ValueError("only localized reviews may retain a refined boundary")
        if self.uncertainty is not None and self.uncertainty.review_id is not None:
            if self.uncertainty.review_id != self.review_id:
                raise ValueError("review uncertainty review_id mismatch")
        return self

    @classmethod
    def from_refinement(cls, value: Any) -> BoundaryReview:
        """Duck-type T167's public projection without importing its module."""

        review = value.as_review() if callable(getattr(value, "as_review", None)) else value
        if isinstance(review, cls):
            return review
        if hasattr(review, "model_dump"):
            review = review.model_dump(mode="python")
        if not isinstance(review, dict) and callable(getattr(value, "schema_payload", None)):
            review = value.schema_payload()
        return cls.model_validate(review)

    def schema_payload(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json", exclude_none=False)
        _add_estimation_reason_evidence_ids(payload)
        return payload

    @property
    def coverage_commit_eligible(self) -> bool:
        """A review projection alone never authorizes successful coverage."""

        return False


def _continuous_process(direct_evidence: tuple[PhaseEvidence, ...]) -> bool:
    frames = [
        frame
        for item in direct_evidence
        if item.evidence_mode == "process"
        for frame in item.source_frames
    ]
    if len(frames) < 2 or not all(frame.boundary_eligible for frame in frames):
        return False
    ordered = sorted(frames, key=lambda frame: frame.presentation_index)
    keys = [frame.presentation_index for frame in ordered]
    if len(set(keys)) != len(keys):
        return False
    times = [frame.normalized_t_s for frame in ordered]
    return all(
        right is not None and left is not None and right > left
        for left, right in zip(times, times[1:], strict=False)
    )


def _producer_metadata(
    producer_score: float | None,
    producer_score_semantics: Literal["uncalibrated", "calibrated", "not_provided"] | None,
    calibration_ref: str | None,
) -> tuple[float | None, Literal["uncalibrated", "calibrated", "not_provided"], str | None]:
    if producer_score_semantics is None:
        producer_score_semantics = "not_provided" if producer_score is None else "uncalibrated"
    if producer_score_semantics == "not_provided":
        if producer_score is not None or calibration_ref is not None:
            raise ValueError("not_provided producer score/calibration must be null")
    elif producer_score is None:
        raise ValueError("producer score semantics require producer_score")
    if producer_score_semantics == "uncalibrated":
        calibration_ref = None
    return producer_score, producer_score_semantics, calibration_ref


def compute_policy_confidence(
    *,
    resolution_status: ResolutionStatus,
    activity_status: ActivityStatus,
    end_visibility: EndVisibility,
    direct_evidence: tuple[PhaseEvidence, ...],
    content_verification_status: ContentVerificationStatus,
    limiting_factors: Iterable[LimitingFactor] = (),
    boundary_uncertain: bool = False,
    policy_ref: str = CONFIDENCE_POLICY_REF,
    producer_score: float | None = None,
    producer_score_semantics: Literal["uncalibrated", "calibrated", "not_provided"] | None = None,
    calibration_ref: str | None = None,
) -> EvidenceConfidence:
    """Compute high/medium/low solely from evidence and verification facts.

    There is intentionally no ``level`` input.  A producer score is retained only
    as calibrated/uncalibrated metadata and has no effect on this function's level.
    """

    score, semantics, calibration = _producer_metadata(
        producer_score, producer_score_semantics, calibration_ref,
    )
    if resolution_status in {"content_undeterminable", "observation_unavailable"}:
        unavailable = resolution_status == "observation_unavailable"
        return EvidenceConfidence(
            level="not_applicable",
            policy_ref=policy_ref,
            basis=(LocalizedText(
                zh="观测不可用，证据等级不适用" if unavailable else "内容不可判定，证据等级不适用",
                en="Observation unavailable; confidence not applicable" if unavailable
                else "Content undeterminable; confidence not applicable",
            ),),
            direct_continuous_evidence=False,
            content_verification_status=content_verification_status,
            limiting_factors=(),
            calibration_ref=calibration,
            producer_score=score,
            producer_score_semantics=semantics,
        )
    if content_verification_status == "unsupported":
        raise ValueError("resolved/other cannot use content-unsupported evidence")

    direct_continuous = _continuous_process(direct_evidence)
    factors = set(limiting_factors)
    if boundary_uncertain:
        factors.add("boundary_uncertain")
    if end_visibility == "occluded":
        factors.add("partial_occlusion")
    if content_verification_status == "not_performed":
        factors.add("content_not_reviewed")
    if direct_evidence and not direct_continuous:
        factors.add("sparse_evidence")
    ordered_factors = tuple(
        factor for factor in _FACTOR_ORDER if factor in factors
    )

    if activity_status == "candidate":
        level = "low"
        basis = LocalizedText(
            zh="仅支持候选，政策等级为低", en="Candidate-only evidence maps to low policy confidence",
        )
    elif not direct_evidence:
        raise ValueError("resolved/other requires direct evidence")
    elif not direct_continuous:
        raise ValueError("resolved non-candidate requires direct continuous process evidence")
    elif content_verification_status == "undecidable":
        raise ValueError("undecidable non-candidate content must be content_undeterminable")
    elif content_verification_status == "supported" and not ordered_factors:
        level = "high"
        basis = LocalizedText(
            zh="直接连续证据且内容复核支持", en="Direct continuous evidence with supporting content review",
        )
    elif not factors.intersection({"sparse_evidence", "indirect_evidence", "conflicting_evidence"}):
        level = "medium"
        basis = LocalizedText(
            zh="直接证据存在但仍有登记的边界、遮挡、归因或复核限制",
            en="Direct evidence remains limited by registered boundary, occlusion, attribution or review limits",
        )
    else:
        raise ValueError("sparse/indirect/conflicting non-candidate evidence cannot be resolved as medium/high")
    return EvidenceConfidence(
        level=level,
        policy_ref=policy_ref,
        basis=(basis,),
        direct_continuous_evidence=direct_continuous,
        content_verification_status=content_verification_status,
        limiting_factors=ordered_factors,
        calibration_ref=calibration,
        producer_score=score,
        producer_score_semantics=semantics,
    )


class TemporalSegment(ActionState):
    segment_id: str = Field(pattern=r"^seg_[A-Za-z0-9_-]+$")
    window: Window
    start_uncertainty: BoundaryUncertainty | None = None
    end_uncertainty: BoundaryUncertainty | None = None
    category: SegmentCategory
    coverage_refs: tuple[str, ...] = ()
    alternative_explanations: tuple[AlternativeExplanation, ...] = ()
    resolution_status: ResolutionStatus
    reason: Reason | None = None
    confidence: EvidenceConfidence

    @model_validator(mode="after")
    def _resolution_reason_timebase_and_policy(self) -> TemporalSegment:
        _unique(self.coverage_refs, "segment coverage_refs")
        for coverage_id in self.coverage_refs:
            if not coverage_id.startswith("cov_"):
                raise ValueError("coverage_refs must use cov_ prefix")
        identities = {
            (frame.source_id, frame.timebase_id, frame.timebase_version)
            for item in self.direct_evidence
            for frame in item.source_frames
        }
        if len(identities) > 1:
            raise ValueError("segment direct evidence must share source and timebase")
        if identities:
            _, timebase_id, timebase_version = next(iter(identities))
            if (self.window.timebase_id, self.window.timebase_version) != (timebase_id, timebase_version):
                raise ValueError("segment window timebase does not match direct evidence")

        status = self.resolution_status
        reason = self.reason
        if status == "resolved":
            if self.activity_status == "undeterminable":
                raise ValueError("undeterminable activity must use content_undeterminable or observation_unavailable")
            if reason is not None:
                raise ValueError("resolved segment reason must be null")
            if _is_other_category(self.category.id):
                raise ValueError("other category must use resolution_status=other")
        elif status == "other":
            if not _is_other_category(self.category.id):
                raise ValueError("other resolution requires a taxonomy other category")
            if reason is None or reason.code != "other_taxonomy" or not reason.evidence_ids:
                raise ValueError("other requires an evidence-backed other_taxonomy reason")
            if self.activity_status == "undeterminable" or self.outcome_status == "undeterminable":
                raise ValueError("other cannot absorb undeterminable activity or outcome")
        elif status == "content_undeterminable":
            if reason is None or reason.code not in _CONTENT_UNKNOWN_CODES:
                raise ValueError("content_undeterminable requires an ambiguity/conflict/negative reason")
            if not self.direct_evidence or not reason.evidence_ids:
                raise ValueError("content_undeterminable requires readable direct evidence and evidence-backed reason")
        else:
            if reason is None or reason.code not in _UNAVAILABLE_CODES:
                raise ValueError("observation_unavailable requires a specific acquisition/capability reason")
            if self.activity_observed is not None or self.outcome_observed is not None:
                raise ValueError("observation_unavailable cannot fabricate activity/outcome observations")
            if self.outcome_status in {"succeeded", "failed"}:
                raise ValueError("observation_unavailable cannot assert outcome achievement/failure")
            if reason.code == "outside_clip":
                if self.end_visibility != "outside_clip":
                    raise ValueError("outside_clip reason requires matching end_visibility")
            elif self.end_visibility not in {"unknown", "occluded", "cut"}:
                raise ValueError("observation_unavailable has incompatible end_visibility")
        if status in {"content_undeterminable", "observation_unavailable"}:
            if self.activity_status != "undeterminable":
                raise ValueError("unknown/unavailable content requires activity_status=undeterminable")
        if self.activity_status == "undeterminable" and reason is None:
            raise ValueError("undeterminable activity requires a bilingual reason")
        if self.end_visibility in {"occluded", "outside_clip", "cut"} and self.end_uncertainty is None:
            raise ValueError("occluded/outside_clip/cut endings require end_uncertainty")

        expected = compute_policy_confidence(
            resolution_status=self.resolution_status,
            activity_status=self.activity_status,
            end_visibility=self.end_visibility,
            direct_evidence=self.direct_evidence,
            content_verification_status=self.confidence.content_verification_status,
            limiting_factors=self.confidence.limiting_factors,
            boundary_uncertain=self.start_uncertainty is not None or self.end_uncertainty is not None,
            policy_ref=self.confidence.policy_ref,
            producer_score=self.confidence.producer_score,
            producer_score_semantics=self.confidence.producer_score_semantics,
            calibration_ref=self.confidence.calibration_ref,
        )
        if expected != self.confidence:
            raise ValueError("confidence must equal deterministic evidence-policy output")
        return self


def build_segment(
    *,
    segment_id: str,
    window: Window,
    category: SegmentCategory,
    activity_status: ActivityStatus,
    activity_observed: StrictBool | None,
    outcome_observed: StrictBool | None,
    outcome_status: OutcomeStatus,
    end_visibility: EndVisibility,
    direct_evidence: tuple[PhaseEvidence, ...],
    coverage_refs: tuple[str, ...] = (),
    alternative_explanations: tuple[AlternativeExplanation, ...] = (),
    resolution_status: ResolutionStatus,
    reason: Reason | None,
    content_verification_status: ContentVerificationStatus,
    limiting_factors: Iterable[LimitingFactor] = (),
    start_uncertainty: BoundaryUncertainty | None = None,
    end_uncertainty: BoundaryUncertainty | None = None,
    confidence_policy_ref: str = CONFIDENCE_POLICY_REF,
    producer_score: float | None = None,
    producer_score_semantics: Literal["uncalibrated", "calibrated", "not_provided"] | None = None,
    calibration_ref: str | None = None,
) -> TemporalSegment:
    # Validate the action/result matrix before assigning any confidence level so
    # malformed lifecycles cannot be masked by a policy error or producer score.
    ActionState(
        activity_status=activity_status,
        activity_observed=activity_observed,
        outcome_observed=outcome_observed,
        outcome_status=outcome_status,
        end_visibility=end_visibility,
        direct_evidence=direct_evidence,
    )
    confidence = compute_policy_confidence(
        resolution_status=resolution_status,
        activity_status=activity_status,
        end_visibility=end_visibility,
        direct_evidence=direct_evidence,
        content_verification_status=content_verification_status,
        limiting_factors=limiting_factors,
        boundary_uncertain=start_uncertainty is not None or end_uncertainty is not None,
        policy_ref=confidence_policy_ref,
        producer_score=producer_score,
        producer_score_semantics=producer_score_semantics,
        calibration_ref=calibration_ref,
    )
    return TemporalSegment(
        segment_id=segment_id,
        window=window,
        start_uncertainty=start_uncertainty,
        end_uncertainty=end_uncertainty,
        category=category,
        activity_status=activity_status,
        activity_observed=activity_observed,
        outcome_observed=outcome_observed,
        outcome_status=outcome_status,
        end_visibility=end_visibility,
        direct_evidence=direct_evidence,
        coverage_refs=coverage_refs,
        alternative_explanations=alternative_explanations,
        resolution_status=resolution_status,
        reason=reason,
        confidence=confidence,
    )


class TemporalSegmentationResult(SessionContractModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    result_id: str = Field(pattern=r"^tsr_[A-Za-z0-9_-]+$")
    investigation_id: str = Field(pattern=r"^inv_[A-Za-z0-9_-]+$")
    tenant_id: NonEmptyStr
    user_id: NonEmptyStr
    source_timing: SourceTimingRef
    scope: Window
    category_taxonomy_ref: NonEmptyStr
    criteria_ref: NonEmptyStr
    review_policy_ref: NonEmptyStr
    candidate_boundaries: tuple[CandidateBoundary, ...] = ()
    boundary_reviews: tuple[BoundaryReview, ...] = ()
    segments: tuple[TemporalSegment, ...] = Field(min_length=1)
    observation_ids: tuple[str, ...] = ()
    coverage_observation_ids: tuple[str, ...] = ()
    uncovered_windows: tuple[Window, ...] = ()
    unknowns: tuple[Reason, ...] = ()
    validity: Literal["valid", "invalid", "unknown"]
    method: MethodRef
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _source_references_and_ordered_partition(self) -> TemporalSegmentationResult:
        _unique(self.observation_ids, "result observation_ids")
        _unique(self.coverage_observation_ids, "result coverage_observation_ids")
        for observation_id in self.observation_ids:
            if not observation_id.startswith("obs_"):
                raise ValueError("result observation_ids must use obs_ prefix")
        for coverage_id in self.coverage_observation_ids:
            if not coverage_id.startswith("cov_"):
                raise ValueError("result coverage_observation_ids must use cov_ prefix")
        if (self.scope.timebase_id, self.scope.timebase_version) != (
            self.source_timing.timebase_id, self.source_timing.timebase_version,
        ):
            raise ValueError("scope and source timing timebase mismatch")

        segment_ids = _unique((item.segment_id for item in self.segments), "segment_id")
        del segment_ids
        previous: TemporalSegment | None = None
        for segment in self.segments:
            if not _window_contains(self.scope, segment.window):
                raise ValueError("segment window must be inside scope on the same timebase")
            if previous is not None and segment.window.t_start < previous.window.t_end:
                raise ValueError("segments must be sorted and must not overlap")
            previous = segment
            if not set(segment.coverage_refs).issubset(self.coverage_observation_ids):
                raise ValueError("segment coverage_refs must be included in result coverage_observation_ids")
            for evidence in segment.direct_evidence:
                for frame in evidence.source_frames:
                    if (frame.source_id, frame.timebase_id, frame.timebase_version) != (
                        self.source_timing.source_id,
                        self.source_timing.timebase_id,
                        self.source_timing.timebase_version,
                    ):
                        raise ValueError("segment frame and result source/timebase mismatch")
                if evidence.evidence_id.startswith("obs_") and evidence.evidence_id not in self.observation_ids:
                    raise ValueError("direct Observation evidence must be included in result observation_ids")

        candidates = {item.boundary_id: item for item in self.candidate_boundaries}
        if len(candidates) != len(self.candidate_boundaries):
            raise ValueError("candidate boundary_id must be unique")
        for candidate in candidates.values():
            if not _window_contains(self.scope, candidate.candidate_neighborhood):
                raise ValueError("candidate neighborhood must be inside scope on the same timebase")
            for evidence_id in candidate.evidence_ids:
                if evidence_id.startswith("obs_") and evidence_id not in self.observation_ids:
                    raise ValueError("candidate Observation evidence must be in result observation_ids")
        review_ids = _unique((item.review_id for item in self.boundary_reviews), "review_id")
        for review in self.boundary_reviews:
            candidate = candidates.get(review.candidate_boundary_id)
            if candidate is None:
                raise ValueError("boundary review references an unknown candidate")
            if not set(review.observation_ids).issubset(self.observation_ids):
                raise ValueError("boundary review Observation reads must be in result observation_ids")
            for frame in (review.before_frame, review.center_frame, review.after_frame):
                if frame is not None:
                    if (frame.source_id, frame.timebase_id, frame.timebase_version) != (
                        self.source_timing.source_id,
                        self.source_timing.timebase_id,
                        self.source_timing.timebase_version,
                    ):
                        raise ValueError("review frame and result source/timebase mismatch")
                    if frame.normalized_t_s is not None:
                        if not candidate.candidate_neighborhood.t_start <= frame.normalized_t_s < candidate.candidate_neighborhood.t_end:
                            raise ValueError("review frame must be inside candidate neighborhood")
            if review.refined_boundary is not None and not _window_contains(
                candidate.candidate_neighborhood, review.refined_boundary,
            ):
                raise ValueError("refined boundary must remain inside candidate neighborhood")
        for segment in self.segments:
            for uncertainty in (segment.start_uncertainty, segment.end_uncertainty):
                if uncertainty is not None:
                    for frame in (uncertainty.lower_frame, uncertainty.upper_frame):
                        if frame is not None and (frame.source_id, frame.timebase_id, frame.timebase_version) != (
                            self.source_timing.source_id,
                            self.source_timing.timebase_id,
                            self.source_timing.timebase_version,
                        ):
                            raise ValueError("uncertainty frame and result source/timebase mismatch")
                    if uncertainty.review_id is not None and uncertainty.review_id not in review_ids:
                        raise ValueError("segment uncertainty must reference an actual boundary review")
            if segment.reason is not None:
                for evidence_id in segment.reason.evidence_ids:
                    if evidence_id.startswith("obs_") and evidence_id not in self.observation_ids:
                        raise ValueError("reason Observation evidence must be in result observation_ids")
            for alternative in segment.alternative_explanations:
                for evidence_id in alternative.evidence_ids:
                    if evidence_id.startswith("obs_") and evidence_id not in self.observation_ids:
                        raise ValueError("alternative Observation evidence must be in result observation_ids")
        for reason in self.unknowns:
            for evidence_id in reason.evidence_ids:
                if evidence_id.startswith("obs_") and evidence_id not in self.observation_ids:
                    raise ValueError("unknown Observation evidence must be in result observation_ids")
        previous_uncovered: Window | None = None
        for window in self.uncovered_windows:
            if not _window_contains(self.scope, window):
                raise ValueError("uncovered window must be inside scope on the same timebase")
            if previous_uncovered is not None and window.t_start < previous_uncovered.t_end:
                raise ValueError("uncovered windows must be sorted and non-overlapping")
            if any(window.t_start < segment.window.t_end and segment.window.t_start < window.t_end for segment in self.segments):
                raise ValueError("uncovered windows cannot duplicate a represented segment")
            previous_uncovered = window
        return self

    def canonical_payload(self) -> dict[str, Any]:
        payload = self.model_dump(mode="json", exclude_none=False)
        _add_estimation_reason_evidence_ids(payload)
        return payload


def observation_payload(result: TemporalSegmentationResult) -> ObservationPayload:
    """Project the typed tool result into the existing Observation payload slot."""

    return ObservationPayload(
        summary=None,
        quotes=[],
        fields={"temporal_segmentation": result.canonical_payload()},
    )


def _empty_ledger_phase(segment: TemporalSegment) -> LedgerPhase:
    return LedgerPhase(
        evidence_ids=(),
        source_frames=(),
        observation_status="unavailable" if segment.resolution_status == "observation_unavailable" else "unknown",
        unknown_reason=segment.reason,
    )


def _ledger_phase(segment: TemporalSegment, mode: str) -> LedgerPhase:
    items = [item for item in segment.direct_evidence if item.evidence_mode == mode]
    if not items:
        return _empty_ledger_phase(segment)
    return LedgerPhase(
        evidence_ids=tuple(item.evidence_id for item in items),
        source_frames=tuple(frame for item in items for frame in item.source_frames),
        observation_status="observed",
        unknown_reason=None,
    )


def segment_to_instance(
    result: TemporalSegmentationResult,
    segment: TemporalSegment,
    *,
    actor_entity_id: str | None = None,
    actor_candidate_ids: tuple[str, ...] = (),
    measurement_id: str | None = None,
    merged_from: tuple[str, ...] = (),
    split_reason: str | None = None,
    ordinal_map: dict[str, Any] | None = None,
) -> InstanceLedgerEntry:
    """Project a segment to the existing ledger shape; T077 owns attribution rules."""

    evidence_ids = tuple(dict.fromkeys(item.evidence_id for item in segment.direct_evidence))
    if not evidence_ids and segment.reason is not None:
        evidence_ids = segment.reason.evidence_ids
    if not evidence_ids:
        raise ValueError("InstanceLedger projection requires typed evidence, not an invented instance")
    unknowns = (segment.reason,) if segment.reason is not None and (
        segment.activity_status == "undeterminable" or segment.outcome_status == "undeterminable"
    ) else ()
    review_ids = tuple(dict.fromkeys(
        uncertainty.review_id
        for uncertainty in (segment.start_uncertainty, segment.end_uncertainty)
        if uncertainty is not None and uncertainty.review_id is not None
    ))
    return InstanceLedgerEntry(
        instance_id="inst_" + segment.segment_id.removeprefix("seg_"),
        kind=segment.category.id,
        t_start=segment.window.t_start,
        t_end=segment.window.t_end,
        actor_entity_id=actor_entity_id,
        actor_candidate_ids=actor_candidate_ids,
        action_criteria_ref=result.criteria_ref,
        measurement_id=measurement_id,
        evidence_ids=evidence_ids,
        alternative_hypothesis_ids=tuple(item.hypothesis_id for item in segment.alternative_explanations),
        merged_from=merged_from,
        split_reason=split_reason,
        boundary=InstanceBoundary(start=segment.start_uncertainty, end=segment.end_uncertainty),
        ordinal_map=ordinal_map or {},
        activity_status=segment.activity_status,
        activity_observed=segment.activity_observed,
        outcome_observed=segment.outcome_observed,
        outcome_status=segment.outcome_status,
        end_visibility=segment.end_visibility,
        direct_evidence=segment.direct_evidence,
        phase_evidence=LedgerPhaseEvidence(
            before_state=_ledger_phase(segment, "before_state"),
            process=_ledger_phase(segment, "process"),
            after_state=_ledger_phase(segment, "after_state"),
            counter_evidence=_ledger_phase(segment, "counter_evidence"),
        ),
        state_confidence=segment.confidence,
        boundary_refinement_ids=review_ids,
        unknowns=unknowns,
    )


class WritebackReferences(SessionContractModel):
    result_id: str
    evidence_graph_id: str
    evidence_graph_revision: int = Field(ge=1)
    observation_ids: tuple[str, ...] = ()
    coverage_observation_ids: tuple[str, ...] = ()
    instances: tuple[InstanceLedgerEntry, ...] = ()


def _validity_state(observation: Observation) -> str | None:
    validity = observation.validity
    if isinstance(validity, dict):
        return validity.get("state")
    return getattr(validity, "state", None)


def _observation_has_frames(observation: Observation, evidence: PhaseEvidence) -> bool:
    for frame in evidence.source_frames:
        matched = False
        for point in observation.timestamps:
            actual = point.source_frame
            if actual is None:
                continue
            if (
                actual.source_id,
                actual.timebase_id,
                actual.timebase_version,
                actual.presentation_index,
            ) == (
                frame.source_id,
                frame.timebase_id,
                frame.timebase_version,
                frame.presentation_index,
            ):
                matched = True
                break
        if not matched:
            return False
    return True


def _validate_observation_frames(observation: Observation, evidence: PhaseEvidence) -> None:
    if observation.semantic_status != "succeeded":
        raise ValueError(f"observation semantic status does not support {evidence.evidence_id}")
    if _validity_state(observation) != "valid":
        raise ValueError(f"observation validity does not support {evidence.evidence_id}")
    if not _observation_has_frames(observation, evidence):
        raise ValueError(f"source frame for {evidence.evidence_id} is absent from typed Observation")


def _validate_direct_evidence(
    evidence: PhaseEvidence,
    observations: dict[str, Observation],
    measurements: dict[str, Measurement],
    relations: dict[str, Relation],
) -> None:
    evidence_id = evidence.evidence_id
    if evidence_id in observations:
        _validate_observation_frames(observations[evidence_id], evidence)
        return
    if evidence_id in measurements:
        measurement = measurements[evidence_id]
        if measurement.validity != "valid":
            raise ValueError("direct measurement evidence must be valid")
        observation = observations.get(measurement.observation_id)
        if observation is None:
            raise ValueError("direct measurement must resolve its typed Observation")
        _validate_observation_frames(observation, evidence)
        return
    if evidence_id in relations:
        relation = relations[evidence_id]
        if relation.validity != "valid":
            raise ValueError("direct relation evidence must be valid")
        linked = [observations[item] for item in relation.evidence_ids if item in observations]
        if not linked:
            raise ValueError("direct relation must resolve at least one typed Observation")
        if not any(
            observation.semantic_status == "succeeded"
            and _validity_state(observation) == "valid"
            and _observation_has_frames(observation, evidence)
            for observation in linked
        ):
            raise ValueError("relation source frames are absent from valid linked typed Observations")
        return
    raise ValueError(f"unknown typed direct evidence reference: {evidence_id}")


def build_writeback_references(
    result: TemporalSegmentationResult,
    *,
    evidence_graph: EvidenceGraph,
    coverage_records: Iterable[CoverageObservation],
    taxonomy_category_ids: Iterable[str],
) -> WritebackReferences:
    """Validate existing typed facts and return references without writing anywhere."""

    if not isinstance(evidence_graph, EvidenceGraph):
        raise TypeError("evidence_graph must be the existing typed EvidenceGraph")
    if (
        evidence_graph.investigation_id != result.investigation_id
        or evidence_graph.tenant_id != result.tenant_id
        or evidence_graph.user_id != result.user_id
    ):
        raise ValueError("EvidenceGraph and temporal result owner/session mismatch")
    taxonomy = set(taxonomy_category_ids)
    if not taxonomy:
        raise ValueError("taxonomy category ids are required")
    if any(segment.category.id not in taxonomy for segment in result.segments):
        raise ValueError("segment category is absent from the versioned taxonomy")

    observations = {item.observation_id: item for item in evidence_graph.observations}
    measurements = {item.measurement_id: item for item in evidence_graph.measurements}
    relations = {item.relation_id: item for item in evidence_graph.relations}
    missing_observations = set(result.observation_ids) - set(observations)
    if missing_observations:
        raise ValueError(f"unknown typed Observation references: {sorted(missing_observations)}")
    for observation_id in result.observation_ids:
        observation = observations[observation_id]
        if (
            observation.investigation_id != result.investigation_id
            or observation.tenant_id != result.tenant_id
            or observation.user_id != result.user_id
            or observation.source_id != result.source_timing.source_id
            or observation.timebase_id != result.source_timing.timebase_id
            or observation.window.timebase_version != result.source_timing.timebase_version
        ):
            raise ValueError("Observation and temporal result owner/source/timebase mismatch")

    records = tuple(coverage_records)
    if any(not isinstance(item, CoverageObservation) for item in records):
        raise TypeError("coverage_records must contain typed CoverageObservation values")
    coverage = {item.coverage_id: item for item in records}
    missing_coverage = set(result.coverage_observation_ids) - set(coverage)
    if missing_coverage:
        raise ValueError(f"unknown CoverageObservation references: {sorted(missing_coverage)}")
    for coverage_id in result.coverage_observation_ids:
        record = coverage[coverage_id]
        if (
            record.investigation_id != result.investigation_id
            or record.tenant_id != result.tenant_id
            or record.user_id != result.user_id
            or record.source_id != result.source_timing.source_id
            or record.timebase_id != result.source_timing.timebase_id
            or record.window.timebase_version != result.source_timing.timebase_version
        ):
            raise ValueError("CoverageObservation and temporal result owner/source/timebase mismatch")
        if record.record_status != "committed":
            raise ValueError("only committed CoverageObservation references participate in writeback")

    for review in result.boundary_reviews:
        if review.execution_status != "performed" or review.decision != "localized":
            continue
        review_observations = [observations[item] for item in review.observation_ids]
        for frame in (review.before_frame, review.center_frame, review.after_frame):
            assert frame is not None
            probe = PhaseEvidence(
                evidence_id=review.review_id,
                evidence_mode="process",
                source_frames=(frame,),
            )
            if not any(
                observation.semantic_status == "succeeded"
                and _validity_state(observation) == "valid"
                and _observation_has_frames(observation, probe)
                for observation in review_observations
            ):
                raise ValueError("localized boundary review lacks a matching actual Observation read")

    for segment in result.segments:
        for evidence in segment.direct_evidence:
            _validate_direct_evidence(evidence, observations, measurements, relations)
        needs_valid_control = (
            segment.activity_observed is False
            or segment.outcome_observed is False
            or (segment.reason is not None and segment.reason.code == "not_observed_in_covered_scope")
        )
        if needs_valid_control:
            controlled = [
                coverage[item] for item in segment.coverage_refs
                if coverage[item].partition in {"inspected", "measured"}
                and coverage[item].semantic_status == "succeeded"
                and coverage[item].control.status == "valid"
            ]
            if not controlled:
                raise ValueError("negative observation requires successful inspected/measured coverage with a valid control")
        if segment.confidence.level == "high":
            high_coverage = [
                coverage[item] for item in segment.coverage_refs
                if coverage[item].partition in {"inspected", "measured"}
                and coverage[item].semantic_status == "succeeded"
            ]
            if not high_coverage:
                raise ValueError("high policy confidence requires inspected/measured successful coverage")

    instances = tuple(
        segment_to_instance(result, segment)
        for segment in result.segments
        if segment.direct_evidence or (segment.reason is not None and segment.reason.evidence_ids)
    )
    return WritebackReferences(
        result_id=result.result_id,
        evidence_graph_id=evidence_graph.evidence_graph_id,
        evidence_graph_revision=evidence_graph.revision,
        observation_ids=result.observation_ids,
        coverage_observation_ids=result.coverage_observation_ids,
        instances=instances,
    )


__all__ = [
    "AlternativeExplanation",
    "BoundaryReview",
    "CONFIDENCE_POLICY_REF",
    "CandidateBoundary",
    "MethodRef",
    "ResolutionStatus",
    "SegmentCategory",
    "SourceTimingRef",
    "TemporalSegment",
    "TemporalSegmentationResult",
    "WritebackReferences",
    "build_segment",
    "build_writeback_references",
    "compute_policy_confidence",
    "observation_payload",
    "segment_to_instance",
]
