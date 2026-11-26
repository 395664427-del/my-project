"""043 T167 offline tests for measured, fail-closed boundary refinement.

The fixtures are synthetic typed evidence, not quality or accuracy evidence.  No
decoder, model gateway, runtime, store, or coverage writer is invoked.
"""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from panoptes.agent.session.boundaries import (
    BoundaryObservation,
    BoundaryRefinement,
    BoundaryRefinementPolicy,
    CandidateBoundary,
    refine_boundary,
)
from panoptes.agent.session.contracts import Window
from panoptes.evidence.graph import Observation
from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    FrameAcquisitionCounts,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    SourceFrameReason,
    TimingMethod,
    build_timing_evidence,
    legacy_unverified_frame,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads(
    (ROOT / "specs/043-unified-investigation-session/contracts/temporal-segmentation.schema.json")
    .read_text(encoding="utf-8"),
)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
BASE = CodecTimeBase(numerator=1, denominator=90_000)
START_PTS = -90_000
VFR_TICKS = [-90_000, -86_400, -79_200, -72_000, -57_600, -36_000, 0]
TIMES = [BASE.seconds(tick - START_PTS) for tick in VFR_TICKS]


def _artifact(name: str) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=name,
        kind="source_frame",
        sha256=hashlib.sha256(name.encode("utf-8")).hexdigest(),
    )


def _frame(
    index: int,
    *,
    ticks: int | None = None,
    source_id: str = "video",
    timebase_id: str = "tb_video",
    timebase_version: str = "pts-v1",
    decode_status: str = "decoded",
) -> SourceFrameLocator:
    actual_ticks = VFR_TICKS[index] if ticks is None else ticks
    return SourceFrameLocator(
        source_id=source_id,
        stream_index=0,
        timebase_id=timebase_id,
        timebase_version=timebase_version,
        presentation_index=index,
        decode_index=index,
        pts_ticks=actual_ticks,
        codec_time_base=BASE,
        source_start_pts_ticks=START_PTS,
        pts_time_s=BASE.seconds(actual_ticks),
        normalized_t_s=BASE.seconds(actual_ticks - START_PTS),
        frame_artifact_ref=_artifact(f"frame_{index}") if decode_status == "decoded" else None,
        decode_status=decode_status,
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=decode_status == "decoded",
    )


def _frames() -> list[SourceFrameLocator]:
    return [_frame(index) for index in range(len(VFR_TICKS))]


def _manifest(
    frames: list[SourceFrameLocator],
    *,
    origin: str = "independent_decoder",
    validity: str = "valid",
) -> SourceFrameLocatorManifest:
    timing = build_timing_evidence(
        timing_id="tim_boundary",
        frames=frames,
        frame_manifest_ref=_artifact("decode_manifest"),
        method=TimingMethod(
            capability_id="media.decode.pts",
            capability_version="1.0.0",
            parameters_hash="boundary-test-v1",
        ),
        origin=origin,
        fps_mode="unknown" if origin == "current_attempt" else "vfr",
    ).model_copy(update={"validity": validity})
    decoded_count = sum(frame.decode_status == "decoded" for frame in frames)
    acquisition = None
    if origin == "current_attempt":
        acquisition = FrameAcquisitionCounts(
            decoded_frame_count=decoded_count,
            model_input_frame_count=decoded_count,
            retry_model_input_frame_count=0,
            semantic_success_frame_count=decoded_count,
            actual_input_manifest_ref=_artifact("actual_inputs"),
        )
    return SourceFrameLocatorManifest(timing=timing, frames=frames, acquisition=acquisition)


def _observation(frame: SourceFrameLocator, observation_id: str, semantic_status: str) -> Observation:
    assert frame.normalized_t_s is not None
    artifacts = [frame.frame_artifact_ref.model_dump(mode="json")] if frame.frame_artifact_ref else []
    validity = {"state": "valid", "reason_code": None}
    if semantic_status != "succeeded":
        validity = {"state": "unknown", "reason_code": None}
    return Observation.model_validate({
        "observation_id": observation_id,
        "investigation_id": "inv_boundary",
        "tenant_id": "tenant",
        "user_id": "user",
        "observation_type": "visual",
        "tool_invocation_id": "call_boundary",
        "source_id": frame.source_id,
        "content_hash": "content-hash",
        "timebase_id": frame.timebase_id,
        "window": {
            "t_start": max(0.0, frame.normalized_t_s - 0.25),
            "t_end": frame.normalized_t_s + 0.5,
            "timebase_id": frame.timebase_id,
            "timebase_version": frame.timebase_version,
        },
        "timestamps": [{
            "t": frame.normalized_t_s,
            "frame_no": frame.presentation_index,
            "observation_id": observation_id,
            "source_frame": frame.model_dump(mode="json"),
        }],
        "roi": {
            "kind": "full_frame",
            "coordinate_space": "not_applicable",
            "bbox": None,
            "polygon": None,
            "frame_width": 640,
            "frame_height": 360,
            "srid": None,
            "target_entity_ids": [],
            "target_tracklet_ids": [],
        },
        "modality": "visual",
        "method": {
            "capability_id": "vision.boundary_review",
            "capability_version": "1.0.0",
            "provider_id": "offline-fixture",
            "provider_version": "1",
            "parameters_hash": "boundary-review-v1",
        },
        "raw_artifact_refs": artifacts,
        "payload": {"summary": None, "quotes": [], "fields": {"synthetic": True}},
        "validity": validity,
        "semantic_status": semantic_status,
        "created_at": NOW + timedelta(seconds=frame.presentation_index),
        "supersedes": [],
    })


def _review(
    frame: SourceFrameLocator,
    phase: str,
    *,
    observation_id: str | None = None,
    semantic_status: str = "succeeded",
    visibility: str = "visible",
    candidate_supported: bool | None = True,
) -> BoundaryObservation:
    observation_id = observation_id or f"obs_f{frame.presentation_index}"
    return BoundaryObservation(
        observation=_observation(frame, observation_id, semantic_status),
        source_frame=frame,
        phase=phase,
        visibility=visibility,
        candidate_supported=candidate_supported,
    )


def _reviews(frames: list[SourceFrameLocator], phases: list[str]) -> list[BoundaryObservation]:
    return [_review(frame, phase) for frame, phase in zip(frames, phases, strict=True)]


def _candidate(
    manifest: SourceFrameLocatorManifest,
    provisional_t_s: float,
    *,
    start: float = 0.0,
    end: float = 1.1,
    timebase_id: str = "tb_video",
    timebase_version: str = "pts-v1",
) -> CandidateBoundary:
    return CandidateBoundary(
        boundary_id="bnd_transition",
        kind="transition",
        provisional_t_s=provisional_t_s,
        candidate_neighborhood=Window(
            t_start=start,
            t_end=end,
            timebase_id=timebase_id,
            timebase_version=timebase_version,
        ),
        evidence_ids=("obs_candidate_hint",),
    )


def _refine(
    candidate: CandidateBoundary,
    manifest: SourceFrameLocatorManifest,
    reviews: list[BoundaryObservation],
    *,
    max_iterations: int = 6,
) -> BoundaryRefinement:
    return BoundaryRefinementPolicy(max_iterations=max_iterations).refine(
        review_id="brev_transition",
        candidate=candidate,
        manifest=manifest,
        reviews=reviews,
    )


def _assert_schema(review: BoundaryRefinement) -> None:
    errors = list(VALIDATOR.descend(review.schema_payload(), SCHEMA["$defs"]["BoundaryReview"]))
    assert not errors, [f"{list(error.absolute_path)}: {error.message}" for error in errors]


def test_vfr_negative_pts_refinement_is_iterative_asymmetric_and_schema_valid() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state", "before_state", "before_state", "process", "process", "after_state", "after_state"]

    result = _refine(_candidate(manifest, 0.45), manifest, _reviews(frames, phases))

    assert result.execution_status == "performed"
    assert result.decision == "localized"
    assert result.iterations == 2
    assert result.coverage_commit_eligible
    assert result.stop_reason.code == "review_complete"
    assert result.before_frame.presentation_index == 2
    assert result.center_frame.presentation_index == 3
    assert result.after_frame.presentation_index == 5
    assert result.before_frame.presentation_index < result.center_frame.presentation_index < result.after_frame.presentation_index
    assert result.uncertainty.lower_s == pytest.approx(TIMES[2])
    assert result.uncertainty.upper_s == pytest.approx(TIMES[5])
    center_t = result.center_frame.normalized_t_s
    assert result.uncertainty.upper_s - center_t > center_t - result.uncertainty.lower_s
    assert result.refined_boundary.t_start == result.uncertainty.lower_s
    assert result.refined_boundary.t_end == result.uncertainty.upper_s
    assert result.before_frame.pts_time_s < 0  # Raw negative PTS was not rewritten as media time.
    assert result.uncertainty.review_id == result.review_id
    assert result.uncertainty.unknown_reason is None
    assert len(result.revisions) == result.iterations
    assert result.revisions[0].revised_neighborhood.t_end == pytest.approx(TIMES[4])
    actual_ids = {
        item.observation.observation_id
        for revision in result.revisions
        for item in revision.actual_observations
    }
    assert set(result.observation_ids) == actual_ids
    assert {result.before_observation.observation.observation_id,
            result.center_observation.observation.observation_id,
            result.after_observation.observation.observation_id} <= actual_ids
    assert result.as_review().candidate_boundary_id == "bnd_transition"
    assert not result.as_review().coverage_commit_eligible
    _assert_schema(result)


def test_tool_window_and_candidate_evidence_are_not_boundary_truth() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    candidate = _candidate(manifest, 0.45)

    result = _refine(candidate, manifest, [])

    assert result.execution_status == "failed"
    assert result.decision == "undeterminable"
    assert result.stop_reason.code == "sampling_gap"
    assert result.refined_boundary is None
    assert not result.coverage_commit_eligible
    assert result.observation_ids == ()
    assert result.candidate_neighborhood == candidate.candidate_neighborhood
    _assert_schema(result)


def test_wrong_candidate_timebase_fails_before_review() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2
    candidate = _candidate(manifest, 0.45, timebase_version="another-timebase")

    result = _refine(candidate, manifest, _reviews(frames, phases))

    assert result.execution_status == "failed"
    assert result.iterations == 0
    assert result.stop_reason.code == "unverified_timing"
    assert result.decision != "localized"
    assert result.refined_boundary is None
    assert not result.coverage_commit_eligible
    _assert_schema(result)


def test_observation_from_another_source_cannot_be_substituted() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2
    reviews = _reviews(frames, phases)
    foreign = _frame(4, source_id="another_video")
    reviews[4] = _review(foreign, "process", observation_id="obs_foreign")

    result = _refine(_candidate(manifest, 0.45), manifest, reviews)

    assert result.execution_status == "failed"
    assert result.stop_reason.code == "boundary_review_failed"
    assert result.decision != "localized"
    assert result.refined_boundary is None
    assert "obs_foreign" in result.observation_ids
    assert not result.coverage_commit_eligible
    _assert_schema(result)


def test_estimated_unverified_frames_never_localize() -> None:
    frames = [
        legacy_unverified_frame(
            source_id="video",
            timebase_id="tb_video",
            timebase_version="pts-v1",
            presentation_index=index,
            normalized_t_s=index / 10,
            frame_artifact_ref=_artifact(f"legacy_{index}"),
            reason=SourceFrameReason(
                code="frame_no_over_fps",
                text={"zh": "仅有序号除标称帧率", "en": "Only frame number divided by nominal FPS"},
            ),
        )
        for index in range(7)
    ]
    manifest = _manifest(frames, origin="current_attempt")
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2

    result = _refine(_candidate(manifest, 0.45), manifest, _reviews(frames, phases))

    assert result.execution_status == "failed"
    assert result.stop_reason.code == "unverified_timing"
    assert result.decision != "localized"
    assert result.refined_boundary is None
    assert not result.coverage_commit_eligible
    _assert_schema(result)


@pytest.mark.parametrize("decode_status", ["decode_error", "dropped", "unavailable"])
def test_decode_failure_is_not_a_successful_boundary(decode_status: str) -> None:
    frames = _frames()
    frames[4] = _frame(4, decode_status=decode_status)
    manifest = _manifest(frames)
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2

    result = _refine(_candidate(manifest, 0.45), manifest, _reviews(frames, phases))

    assert result.execution_status == "failed"
    assert result.stop_reason.code == "decode_failed"
    assert result.decision != "localized"
    assert result.refined_boundary is None
    assert not result.coverage_commit_eligible
    _assert_schema(result)


def test_semantic_failure_rolls_back_to_previous_wider_revision() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state", "before_state", "before_state", "process", "process", "after_state", "after_state"]
    reviews = _reviews(frames, phases)
    reviews[5] = _review(frames[5], "after_state", semantic_status="failed")

    result = _refine(_candidate(manifest, 0.20), manifest, reviews)

    assert result.execution_status == "failed"
    assert result.decision == "undeterminable"
    assert result.stop_reason.code == "vision_failed"
    assert result.iterations == 2
    assert result.refined_boundary is None
    assert not result.coverage_commit_eligible
    assert result.revisions[0].uncertainty.review_id == result.review_id
    assert result.uncertainty.lower_s == pytest.approx(result.revisions[0].uncertainty.lower_s)
    assert result.uncertainty.upper_s == pytest.approx(result.revisions[0].uncertainty.upper_s)
    assert result.revisions[-1].center.observation.semantic_status == "failed"
    _assert_schema(result)


@pytest.mark.parametrize("visibility", ["occluded", "cut"])
def test_occlusion_and_shot_cut_preserve_the_wide_candidate_interval(visibility: str) -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2
    reviews = _reviews(frames, phases)
    reviews[4] = _review(frames[4], "process", visibility=visibility, candidate_supported=None)

    result = _refine(_candidate(manifest, 0.45), manifest, reviews)

    assert result.execution_status == "performed"
    assert result.decision == "undeterminable"
    assert result.stop_reason.code == "ambiguous_visible_evidence"
    assert result.refined_boundary is None
    assert result.uncertainty.lower_s == pytest.approx(TIMES[0])
    assert result.uncertainty.upper_s == pytest.approx(TIMES[-1])
    assert not result.coverage_commit_eligible
    _assert_schema(result)


def test_right_truncation_keeps_unknown_end_and_wide_interval() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    reviews = _reviews(frames, ["before_state"] * 5 + ["process", "process"])
    candidate = _candidate(manifest, TIMES[-1], start=TIMES[-2], end=TIMES[-1] + 0.1)

    result = _refine(candidate, manifest, reviews)

    assert result.execution_status == "performed"
    assert result.decision == "undeterminable"
    assert result.stop_reason.code == "outside_clip"
    assert result.after_frame is None
    assert result.refined_boundary is None
    assert result.uncertainty.lower_s == pytest.approx(TIMES[-2])
    assert result.uncertainty.upper_s == pytest.approx(TIMES[-1])
    assert result.revisions[-1].after is None
    assert not result.coverage_commit_eligible
    _assert_schema(result)


def test_explicit_counterevidence_can_reject_without_becoming_a_failure() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2
    reviews = _reviews(frames, phases)
    for index in (3, 4, 5):
        reviews[index] = _review(frames[index], phases[index], candidate_supported=False)

    result = _refine(_candidate(manifest, 0.45), manifest, reviews)

    assert result.execution_status == "performed"
    assert result.decision == "rejected"
    assert result.stop_reason.code == "not_observed_in_covered_scope"
    assert result.refined_boundary is None
    assert not result.coverage_commit_eligible
    _assert_schema(result)


def test_localized_record_cannot_be_constructed_without_actual_observation_revisions() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    phases = ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2
    result = _refine(_candidate(manifest, 0.45), manifest, _reviews(frames, phases))
    payload = result.model_dump(mode="python")
    payload["revisions"] = []

    with pytest.raises(ValidationError, match="actual Observation revisions"):
        BoundaryRefinement.model_validate(payload)


def test_pure_function_matches_policy_and_does_not_mutate_inputs() -> None:
    frames = _frames()
    manifest = _manifest(frames)
    candidate = _candidate(manifest, 0.45)
    reviews = _reviews(frames, ["before_state"] * 3 + ["process"] * 2 + ["after_state"] * 2)
    before = (
        candidate.model_dump(mode="json"),
        manifest.canonical_payload(),
        [item.model_dump(mode="json") for item in reviews],
    )

    result = refine_boundary(
        review_id="brev_transition",
        candidate=candidate,
        manifest=manifest,
        reviews=reviews,
        max_iterations=6,
    )

    assert result.decision == "localized"
    assert before == (
        candidate.model_dump(mode="json"),
        manifest.canonical_payload(),
        [item.model_dump(mode="json") for item in reviews],
    )
