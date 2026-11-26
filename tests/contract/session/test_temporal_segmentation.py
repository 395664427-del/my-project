"""043 T168 temporal action/result and segmentation contract tests.

All fixtures are synthetic typed evidence.  They exercise deterministic policy and
cross-reference gates only; no media decoder, model, provider, store or second
execution path is involved.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from panoptes.agent.session.actions import BoundaryUncertainty, PhaseEvidence, Reason
from panoptes.agent.session.boundaries import (
    BoundaryRefinement,
    BoundaryUncertainty as RefinedBoundaryUncertainty,
    CandidateBoundary as RefinedCandidateBoundary,
)
from panoptes.agent.session.segmentation import (
    AlternativeExplanation,
    BoundaryReview,
    CandidateBoundary,
    MethodRef,
    SegmentCategory,
    SourceTimingRef,
    TemporalSegmentationResult,
    build_segment,
    build_writeback_references,
    compute_policy_confidence,
    observation_payload,
)
from panoptes.agent.session.contracts import LocalizedText, Reason as SessionReason, Window
from panoptes.evidence.coverage import CoverageObservation
from panoptes.evidence.graph import (
    ArtifactRef as GraphArtifactRef,
    EvidenceGraph,
    MethodRef as GraphMethodRef,
    Observation,
    ObservationPayload,
    ObservedInstant,
    ROI,
    SourceFrameLocator as GraphSourceFrameLocator,
    Window as GraphWindow,
)
from panoptes.media.source_frames import ArtifactRef, CodecTimeBase, SourceFrameLocator

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads(
    (ROOT / "specs/043-unified-investigation-session/contracts/temporal-segmentation.schema.json")
    .read_text(encoding="utf-8"),
)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
SHA = "02" * 32
NOW = datetime(2026, 11, 16, 4, 0, tzinfo=UTC)


def _text(zh: str = "证据", en: str = "Evidence") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "review_complete", *, evidence: bool = True) -> Reason:
    return Reason(
        code=code,
        text=_text("复核完成", "Review complete"),
        evidence_ids=("obs_process",) if evidence else (),
    )


def _frame(index: int) -> SourceFrameLocator:
    ticks = 90_000 + index * 90_000
    base = CodecTimeBase(numerator=1, denominator=90_000)
    return SourceFrameLocator(
        source_id="video_fixture",
        stream_index=0,
        timebase_id="tb_fixture",
        timebase_version="pts-v1",
        presentation_index=index,
        decode_index=index,
        pts_ticks=ticks,
        codec_time_base=base,
        source_start_pts_ticks=90_000,
        pts_time_s=base.seconds(ticks),
        normalized_t_s=float(index),
        frame_artifact_ref=ArtifactRef(
            artifact_id=f"frame_{index}", kind="source_frame", sha256=SHA,
        ),
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )


def _phase(evidence_id: str, mode: str, *indices: int) -> PhaseEvidence:
    return PhaseEvidence(
        evidence_id=evidence_id,
        evidence_mode=mode,
        source_frames=tuple(_frame(index) for index in indices),
    )


def _completed_evidence() -> tuple[PhaseEvidence, ...]:
    return (
        _phase("obs_before", "before_state", 0),
        _phase("obs_process", "process", 1, 2),
        _phase("obs_after", "after_state", 3),
    )


def _unknown_end_uncertainty() -> BoundaryUncertainty:
    return BoundaryUncertainty(
        lower_s=0.0,
        upper_s=4.0,
        lower_frame=None,
        upper_frame=None,
        review_id=None,
        unknown_reason=_reason("ambiguous_visible_evidence", evidence=False),
    )


def _window() -> Window:
    return Window(t_start=0.0, t_end=4.0, timebase_id="tb_fixture", timebase_version="pts-v1")


def _category(category_id: str = "generic_action") -> SegmentCategory:
    return SegmentCategory(id=category_id, label=_text("通用动作", "Generic action"))


def _segment(**overrides):
    payload = {
        "segment_id": "seg_fixture",
        "window": _window(),
        "category": _category(),
        "activity_status": "completed",
        "activity_observed": True,
        "outcome_observed": None,
        "outcome_status": "not_assessed",
        "end_visibility": "visible",
        "direct_evidence": _completed_evidence(),
        "coverage_refs": ("cov_fixture",),
        "alternative_explanations": (),
        "resolution_status": "resolved",
        "reason": None,
        "content_verification_status": "supported",
        "limiting_factors": (),
        "producer_score": None,
    }
    payload.update(overrides)
    return build_segment(**payload)


def _result(segment=None) -> TemporalSegmentationResult:
    return TemporalSegmentationResult(
        result_id="tsr_fixture",
        investigation_id="inv_fixture",
        tenant_id="tenant_fixture",
        user_id="user_fixture",
        source_timing=SourceTimingRef(
            timing_id="tim_fixture",
            source_id="video_fixture",
            timebase_id="tb_fixture",
            timebase_version="pts-v1",
            fps_mode="cfr",
            frame_manifest_ref=ArtifactRef(
                artifact_id="decode_manifest", kind="frame_manifest", sha256=SHA,
            ),
            validity="valid",
            origin="independent_decoder",
        ),
        scope=_window(),
        category_taxonomy_ref="generic-actions-v1",
        criteria_ref="generic-action-evidence-v1",
        review_policy_ref="boundary-review-v1",
        candidate_boundaries=(),
        boundary_reviews=(),
        segments=(segment or _segment(),),
        observation_ids=("obs_before", "obs_process", "obs_after"),
        coverage_observation_ids=("cov_fixture",),
        uncovered_windows=(),
        unknowns=(),
        validity="valid",
        method=MethodRef(
            capability_id="video.temporal.segment",
            capability_version="1.0.0",
            provider_id="prv_fixture",
            provider_version="1.0.0",
            parameters_hash="segment-fixture-v1",
        ),
        created_at=NOW,
    )


def _graph_observation(evidence: PhaseEvidence) -> Observation:
    frames = tuple(
        GraphSourceFrameLocator.model_validate(frame.model_dump(mode="python"))
        for frame in evidence.source_frames
    )
    return Observation(
        observation_id=evidence.evidence_id,
        investigation_id="inv_fixture",
        tenant_id="tenant_fixture",
        user_id="user_fixture",
        observation_type="visual",
        tool_invocation_id="call_fixture",
        source_id="video_fixture",
        content_hash="fixture-content-hash",
        timebase_id="tb_fixture",
        window=GraphWindow.model_validate(_window().model_dump(mode="python")),
        timestamps=[
            ObservedInstant(
                t=frame.normalized_t_s,
                frame_no=frame.presentation_index,
                observation_id=evidence.evidence_id,
                source_frame=frame,
            )
            for frame in frames
        ],
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=GraphMethodRef(
            capability_id="video.observe",
            capability_version="1.0.0",
            provider_id="prv_fixture",
            provider_version="1.0.0",
            parameters_hash="observe-fixture-v1",
        ),
        raw_artifact_refs=[
            GraphArtifactRef.model_validate(frame.frame_artifact_ref.model_dump(mode="python"))
            for frame in frames
        ],
        payload=ObservationPayload(summary=None, quotes=[], fields={}),
        validity={"state": "valid", "reason_code": None},
        semantic_status="succeeded",
        created_at=NOW,
        supersedes=[],
    )


def _typed_graph_and_coverage(result: TemporalSegmentationResult) -> tuple[EvidenceGraph, CoverageObservation]:
    segment = result.segments[0]
    observations = [_graph_observation(item) for item in segment.direct_evidence]
    graph = EvidenceGraph(
        evidence_graph_id="evg_fixture",
        investigation_id="inv_fixture",
        tenant_id="tenant_fixture",
        user_id="user_fixture",
        revision=1,
        as_of=NOW,
        status="active",
        policy_version="evidence-v1",
        observations=observations,
    )
    timestamps = [point for observation in observations for point in observation.timestamps]
    points = sorted(point.t for point in timestamps)
    gaps = [points[0], *(right - left for left, right in zip(points, points[1:], strict=False)), 4.0 - points[-1]]
    coverage = CoverageObservation(
        coverage_id="cov_fixture",
        investigation_id="inv_fixture",
        tenant_id="tenant_fixture",
        user_id="user_fixture",
        working_set_revision=1,
        question_id="q_fixture",
        observation_ids=[observation.observation_id for observation in observations],
        tool_invocation_id="call_fixture",
        source_id="video_fixture",
        timebase_id="tb_fixture",
        window=GraphWindow.model_validate(_window().model_dump(mode="python")),
        timestamps=timestamps,
        max_gap_s=max(gaps),
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=observations[0].method,
        partition="inspected",
        semantic_status="succeeded",
        semantic_failure_code=None,
        measurement_validity="not_applicable",
        measurement_ids=[],
        control={"status": "not_required", "control_id": None, "evidence_ids": [], "reason_code": None},
        record_status="committed",
        revision=1,
        supersedes=[],
        as_of=NOW,
        created_at=NOW,
        derivation="tool_result",
    )
    return graph, coverage


def test_completed_positive_matches_schema_and_does_not_invent_outcome() -> None:
    result = _result()
    segment = result.segments[0]
    assert segment.activity_status == "completed"
    assert segment.outcome_observed is None
    assert segment.outcome_status == "not_assessed"
    assert segment.confidence.level == "high"
    assert segment.confidence.direct_continuous_evidence is True
    assert not list(VALIDATOR.iter_errors(result.canonical_payload()))


@pytest.mark.parametrize("missing", ["before_state", "process", "after_state"])
def test_completed_requires_each_phase(missing: str) -> None:
    evidence = tuple(item for item in _completed_evidence() if item.evidence_mode != missing)
    with pytest.raises(ValidationError, match="completed"):
        _segment(direct_evidence=evidence)


def test_after_state_alone_cannot_be_upgraded_to_ongoing() -> None:
    with pytest.raises(ValidationError, match="ongoing.*process"):
        _segment(
            activity_status="ongoing",
            end_visibility="occluded",
            direct_evidence=(_phase("obs_after", "after_state", 3),),
            limiting_factors=("partial_occlusion",),
        )


def test_presence_or_contact_context_cannot_be_upgraded_to_action() -> None:
    with pytest.raises(ValidationError, match="ongoing.*process"):
        _segment(
            activity_status="ongoing",
            end_visibility="unknown",
            direct_evidence=(
                _phase("obs_before", "before_state", 0),
                _phase("obs_context", "context", 1),
            ),
        )


def test_attempt_cannot_be_upgraded_to_successful_outcome() -> None:
    with pytest.raises(ValidationError, match="outcome_status"):
        _segment(outcome_status="succeeded")


def test_outcome_success_needs_explicit_observation_not_activity_completion() -> None:
    segment = _segment(outcome_observed=True, outcome_status="succeeded")
    assert segment.outcome_status == "succeeded"
    with pytest.raises(ValidationError, match="outcome_observed"):
        _segment(
            activity_status="candidate",
            end_visibility="unknown",
            outcome_observed=True,
            outcome_status="succeeded",
            direct_evidence=(
                _phase("obs_before", "before_state", 0),
                _phase("obs_process", "process", 1, 2),
            ),
        )


def test_interrupted_positive_and_occlusion_control() -> None:
    segment = _segment(activity_status="interrupted")
    assert segment.activity_status == "interrupted"
    with pytest.raises(ValidationError, match="interrupted.*visible"):
        _segment(
            activity_status="interrupted",
            end_visibility="occluded",
            limiting_factors=("partial_occlusion",),
        )


def test_occluded_visible_process_can_be_ongoing_but_not_high() -> None:
    payload = {
        "activity_status": "ongoing",
        "end_visibility": "occluded",
        "direct_evidence": (_phase("obs_process", "process", 1, 2),),
        "limiting_factors": ("partial_occlusion",),
    }
    with pytest.raises(ValidationError, match="end_uncertainty"):
        _segment(**payload)
    segment = _segment(**payload, end_uncertainty=_unknown_end_uncertainty())
    assert segment.activity_status == "ongoing"
    assert segment.end_visibility == "occluded"
    assert segment.confidence.level == "medium"
    assert "partial_occlusion" in segment.confidence.limiting_factors


def test_other_is_a_taxonomy_decision_not_an_unknown_or_failure_bucket() -> None:
    other = _segment(
        category=_category("other"),
        resolution_status="other",
        reason=_reason("other_taxonomy"),
    )
    assert other.resolution_status == "other"
    with pytest.raises(ValidationError, match="other"):
        _segment(
            category=_category("other"),
            resolution_status="other",
            activity_status="undeterminable",
            activity_observed=None,
            end_visibility="unknown",
            reason=_reason("other_taxonomy"),
        )
    with pytest.raises(ValidationError, match="other_taxonomy"):
        _segment(
            category=_category("other"),
            resolution_status="other",
            reason=_reason("sampling_gap"),
        )


def test_content_undeterminable_requires_actual_readable_evidence() -> None:
    segment = _segment(
        activity_status="undeterminable",
        activity_observed=None,
        end_visibility="unknown",
        resolution_status="content_undeterminable",
        reason=_reason("ambiguous_visible_evidence"),
        content_verification_status="undecidable",
    )
    assert segment.confidence.level == "not_applicable"
    with pytest.raises(ValidationError, match="content_undeterminable.*readable"):
        _segment(
            activity_status="undeterminable",
            activity_observed=None,
            end_visibility="unknown",
            direct_evidence=(),
            resolution_status="content_undeterminable",
            reason=_reason("ambiguous_visible_evidence", evidence=False),
            content_verification_status="undecidable",
        )


@pytest.mark.parametrize("code", ["sampling_gap", "decode_failed", "vision_failed", "provider_missing"])
def test_acquisition_and_provider_gaps_are_observation_unavailable(code: str) -> None:
    segment = _segment(
        activity_status="undeterminable",
        activity_observed=None,
        end_visibility="unknown",
        direct_evidence=(),
        coverage_refs=(),
        resolution_status="observation_unavailable",
        reason=_reason(code, evidence=False),
        content_verification_status="not_performed",
    )
    assert segment.resolution_status == "observation_unavailable"
    assert segment.activity_observed is None
    assert segment.outcome_observed is None
    assert segment.confidence.level == "not_applicable"


def test_provider_missing_cannot_be_relabelled_content_undeterminable() -> None:
    with pytest.raises(ValidationError, match="content_undeterminable"):
        _segment(
            activity_status="undeterminable",
            activity_observed=None,
            end_visibility="unknown",
            resolution_status="content_undeterminable",
            reason=_reason("provider_missing", evidence=False),
            content_verification_status="not_performed",
        )


def test_unavailable_cannot_fabricate_a_negative_observation() -> None:
    with pytest.raises(ValidationError, match="cannot fabricate"):
        _segment(
            activity_status="undeterminable",
            activity_observed=False,
            outcome_observed=None,
            end_visibility="unknown",
            direct_evidence=(_phase("obs_counter", "counter_evidence", 1),),
            resolution_status="observation_unavailable",
            reason=_reason("vision_failed"),
            content_verification_status="not_performed",
        )


def test_model_self_score_never_changes_policy_confidence() -> None:
    common = {
        "activity_status": "candidate",
        "activity_observed": None,
        "end_visibility": "unknown",
        "direct_evidence": (_phase("obs_process", "process", 1),),
        "limiting_factors": ("sparse_evidence",),
    }
    low_score = _segment(**common, producer_score=0.01)
    high_score = _segment(**common, producer_score=0.99)
    assert low_score.confidence.level == high_score.confidence.level == "low"
    assert low_score.confidence.basis == high_score.confidence.basis
    assert high_score.confidence.producer_score_semantics == "uncalibrated"


def test_confidence_is_deterministic_and_does_not_accept_a_level_argument() -> None:
    with pytest.raises(TypeError, match="level"):
        compute_policy_confidence(
            resolution_status="resolved",
            activity_status="completed",
            end_visibility="visible",
            direct_evidence=_completed_evidence(),
            content_verification_status="supported",
            level="high",
        )


def test_unreviewed_direct_evidence_cannot_be_high() -> None:
    segment = _segment(content_verification_status="not_performed")
    assert segment.confidence.level == "medium"
    assert "content_not_reviewed" in segment.confidence.limiting_factors


def test_segments_are_ordered_non_overlapping_and_on_the_source_timebase() -> None:
    first = _segment(segment_id="seg_first", window=Window(
        t_start=0.0, t_end=2.0, timebase_id="tb_fixture", timebase_version="pts-v1",
    ))
    second = _segment(segment_id="seg_second", window=Window(
        t_start=1.5, t_end=3.5, timebase_id="tb_fixture", timebase_version="pts-v1",
    ))
    with pytest.raises(ValidationError, match="overlap"):
        TemporalSegmentationResult.model_validate({
            **_result().model_dump(mode="python"), "segments": (first, second),
        })
    with pytest.raises(ValidationError, match="timebase"):
        _segment(window=Window(
            t_start=0.0, t_end=4.0, timebase_id="tb_other", timebase_version="pts-v1",
        ))


def test_candidate_boundary_requires_real_evidence() -> None:
    with pytest.raises(ValidationError):
        CandidateBoundary(
            boundary_id="bnd_empty",
            kind="transition",
            provisional_t_s=1.0,
            candidate_neighborhood=_window(),
            evidence_ids=(),
        )


def test_t167_failed_review_projects_wide_uncertainty_without_fake_precision() -> None:
    candidate = RefinedCandidateBoundary(
        boundary_id="bnd_fixture",
        kind="transition",
        provisional_t_s=1.0,
        candidate_neighborhood=_window(),
        evidence_ids=("obs_process",),
    )
    uncertainty = RefinedBoundaryUncertainty(
        lower_s=0.0,
        upper_s=3.0,
        lower_frame=_frame(0),
        upper_frame=_frame(3),
        review_id="brev_fixture",
        unknown_reason=SessionReason(
            code="sampling_gap",
            text=_text("缺少相邻帧", "Adjacent frames are missing"),
            evidence_ids=(),
        ),
    )
    refinement = BoundaryRefinement(
        review_id="brev_fixture",
        candidate_boundary_id="bnd_fixture",
        execution_status="failed",
        decision="undeterminable",
        before_frame=None,
        center_frame=None,
        after_frame=None,
        observation_ids=(),
        refined_boundary=None,
        uncertainty=uncertainty,
        iterations=0,
        stop_reason=SessionReason(
            code="sampling_gap",
            text=_text("缺少相邻帧", "Adjacent frames are missing"),
            evidence_ids=(),
        ),
        candidate_boundary=candidate,
        candidate_neighborhood=_window(),
        revisions=(),
    )
    review = BoundaryReview.from_refinement(refinement)
    assert review.coverage_commit_eligible is False
    segment = _segment(
        activity_status="undeterminable",
        activity_observed=None,
        end_visibility="unknown",
        direct_evidence=(),
        coverage_refs=(),
        resolution_status="observation_unavailable",
        reason=_reason("sampling_gap", evidence=False),
        content_verification_status="not_performed",
        end_uncertainty=review.uncertainty,
    )
    result = TemporalSegmentationResult.model_validate({
        **_result().model_dump(mode="python"),
        "segments": (segment,),
        "candidate_boundaries": (CandidateBoundary.model_validate(
            candidate.model_dump(mode="python"),
        ),),
        "boundary_reviews": (review,),
    })
    assert result.segments[0].end_uncertainty == review.uncertainty
    assert review.refined_boundary is None
    assert not list(VALIDATOR.iter_errors(result.canonical_payload()))


def test_writeback_is_typed_observation_payload_and_existing_graph_coverage_refs() -> None:
    result = _result()
    graph, coverage = _typed_graph_and_coverage(result)
    revision = graph.revision
    payload = observation_payload(result)
    assert isinstance(payload, ObservationPayload)
    assert payload.fields["temporal_segmentation"]["result_id"] == "tsr_fixture"
    refs = build_writeback_references(
        result,
        evidence_graph=graph,
        coverage_records=(coverage,),
        taxonomy_category_ids={"generic_action", "other"},
    )
    assert refs.evidence_graph_id == "evg_fixture"
    assert refs.coverage_observation_ids == ("cov_fixture",)
    assert len(refs.instances) == 1
    instance = refs.instances[0]
    assert instance.activity_status == "completed"
    assert instance.outcome_status == "not_assessed"
    assert instance.actor_entity_id is None
    assert instance.phase_evidence.process.evidence_ids == ("obs_process",)
    assert graph.revision == revision


def test_negative_observation_writeback_requires_a_valid_control() -> None:
    segment = _segment(
        activity_status="candidate",
        activity_observed=False,
        end_visibility="unknown",
        direct_evidence=(_phase("obs_before", "counter_evidence", 0),),
        limiting_factors=("sparse_evidence",),
    )
    result = TemporalSegmentationResult.model_validate({
        **_result(segment).model_dump(mode="python"),
        "observation_ids": ("obs_before",),
    })
    graph, coverage = _typed_graph_and_coverage(result)
    with pytest.raises(ValueError, match="valid control"):
        build_writeback_references(
            result,
            evidence_graph=graph,
            coverage_records=(coverage,),
            taxonomy_category_ids={"generic_action", "other"},
        )
    controlled = CoverageObservation.model_validate({
        **coverage.model_dump(mode="python"),
        "control": {
            "status": "valid",
            "control_id": "ctl_fixture",
            "evidence_ids": ["obs_before"],
            "reason_code": None,
        },
    })
    refs = build_writeback_references(
        result,
        evidence_graph=graph,
        coverage_records=(controlled,),
        taxonomy_category_ids={"generic_action", "other"},
    )
    assert refs.instances[0].activity_observed is False


def test_writeback_rejects_unregistered_taxonomy_and_failed_observation() -> None:
    result = _result()
    graph, coverage = _typed_graph_and_coverage(result)
    with pytest.raises(ValueError, match="taxonomy"):
        build_writeback_references(
            result,
            evidence_graph=graph,
            coverage_records=(coverage,),
            taxonomy_category_ids={"other"},
        )
    graph.observations[0] = graph.observations[0].model_copy(update={"semantic_status": "failed"})
    with pytest.raises(ValueError, match="semantic"):
        build_writeback_references(
            result,
            evidence_graph=graph,
            coverage_records=(coverage,),
            taxonomy_category_ids={"generic_action", "other"},
        )


def test_alternative_explanations_remain_references_not_vote_based_upgrades() -> None:
    segment = _segment(
        alternative_explanations=(AlternativeExplanation(
            hypothesis_id="hyp_fixture", status="not_excluded", evidence_ids=("obs_process",),
        ),),
    )
    assert segment.activity_status == "completed"
    assert segment.outcome_status == "not_assessed"
    assert segment.alternative_explanations[0].status == "not_excluded"
