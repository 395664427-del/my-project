"""043 T069/T070/T082: actual frame coverage and compensation counterexamples."""

from __future__ import annotations

import base64
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from panoptes.agent import agent_runtime
from panoptes.agent.loop import runtime
from panoptes.evidence.coverage import Control, CoverageCube
from panoptes.evidence.graph import ArtifactRef, Window
from panoptes.media.source_frames import (
    ArtifactRef as MediaArtifactRef,
    CodecTimeBase,
    LocalizedText,
    SourceFrameLocator,
    SourceFrameReason,
    legacy_unverified_frame,
)

T0 = datetime(2026, 11, 16, tzinfo=timezone.utc)
VALID_CONTROL = Control(
    status="valid",
    control_id="ctrl_dense",
    evidence_ids=["obs_control"],
    reason_code=None,
)


def artifact(index: int) -> ArtifactRef:
    return ArtifactRef(
        artifact_id=f"art_{index}",
        kind="source_frame",
        sha256=f"{index + 1:064x}",
    )


def measured_frame(t: float, index: int) -> SourceFrameLocator:
    ticks = round(t * 1_000_000)
    return SourceFrameLocator(
        source_id="video",
        stream_index=0,
        timebase_id="tb_video",
        timebase_version="1",
        presentation_index=index,
        decode_index=index,
        pts_ticks=ticks,
        codec_time_base=CodecTimeBase(numerator=1, denominator=1_000_000),
        source_start_pts_ticks=0,
        pts_time_s=ticks / 1_000_000,
        normalized_t_s=ticks / 1_000_000,
        frame_artifact_ref=MediaArtifactRef(
            artifact_id=f"art_{index}",
            kind="source_frame",
            sha256=f"{index + 1:064x}",
        ),
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )


def unverified_frame(t: float, index: int) -> SourceFrameLocator:
    return legacy_unverified_frame(
        source_id="video",
        timebase_id="tb_video",
        timebase_version="1",
        presentation_index=index,
        normalized_t_s=t,
        frame_artifact_ref=MediaArtifactRef(
            artifact_id=f"art_{index}",
            kind="source_frame",
            sha256=f"{index + 1:064x}",
        ),
        reason=SourceFrameReason(
            code="legacy_unverified",
            text=LocalizedText(zh="未验证的旧时间戳", en="Unverified legacy timestamp"),
        ),
    )


def make_observation(
    times: list[float],
    *,
    tool: str = "dense_frames",
    end: float | None = None,
    frame_kind: str = "measured",
    roi=None,
    decoded_count: int | None = None,
    model_input_count: int | None = None,
    semantic_success_count: int | None = None,
    model_input_indices: list[int] | None = None,
    semantic_success_indices: list[int] | None = None,
    semantic_status: str = "succeeded",
):
    end = float(end if end is not None else max(times) + 0.5)
    model_input_count = len(times) if model_input_count is None else model_input_count
    semantic_success_count = (
        len(times) if semantic_success_count is None else semantic_success_count
    )
    if semantic_status == "succeeded" and model_input_indices is None:
        model_input_indices = list(range(model_input_count))
    if semantic_status == "succeeded" and semantic_success_indices is None:
        semantic_success_indices = list(range(semantic_success_count))
    if frame_kind == "measured":
        frames = [measured_frame(t, index) for index, t in enumerate(times)]
    elif frame_kind == "unverified":
        frames = [unverified_frame(t, index) for index, t in enumerate(times)]
    elif frame_kind == "null":
        frames = [None for _ in times]
    elif frame_kind == "legacy":
        frames = None
    else:
        raise AssertionError(frame_kind)
    return runtime.observation_from_frames(
        investigation_id="inv_case",
        tenant_id="tenant",
        user_id="user",
        observation_id="obs_actual",
        tool_invocation_id="call_actual",
        source_id="video",
        timebase_id="tb_video",
        timebase_version="1",
        window=Window(
            t_start=0.0,
            t_end=end,
            timebase_id="tb_video",
            timebase_version="1",
        ),
        roi=roi or runtime.full_frame_roi(),
        modality="visual",
        method=runtime.method_for_tool(tool, {"end": end}),
        timestamps=times,
        decoded_frame_count=len(times) if decoded_count is None else decoded_count,
        model_input_frame_count=model_input_count,
        semantic_success_frame_count=semantic_success_count,
        source_frames=frames,
        frame_artifact_refs=[artifact(index) for index in range(len(times))],
        model_input_indices=model_input_indices,
        semantic_success_indices=semantic_success_indices,
        observation_type="tool_output" if tool == "measure_gap_window" else "visual",
        semantic_status=semantic_status,
        validity="unknown" if semantic_status == "failed" else "valid",
        validity_reason_code="vision_failed" if semantic_status == "failed" else None,
        question_text="是否发生了目标事件？ / Did the target event occur?",
        created_at=T0,
    )


def cube_with(observation, *, partition: str = "inspected", measurement_validity=None):
    cube = CoverageCube(coverage_cube_id="cc_case", investigation_id="inv_case")
    record = cube.commit(
        observation,
        coverage_id="cov_actual",
        question_id="q_target",
        question_text="是否发生了目标事件？ / Did the target event occur?",
        partition=partition,
        control=VALID_CONTROL,
        measurement_validity=measurement_validity,
        measurement_ids=["mea_gap"] if partition == "measured" else [],
        semantic_failure_code="vision_failed" if partition == "failed" else None,
    )
    return cube, record


def assess(cube: CoverageCube, *, roi=None, end: float = 10.0):
    roi = roi or runtime.full_frame_roi()
    return cube.assess_negative(
        claim_id="clm_negative",
        window=Window(
            t_start=0.0,
            t_end=end,
            timebase_id="tb_video",
            timebase_version="1",
        ),
        question_id="q_target",
        roi=roi,
        modality="visual",
        source_id="video",
    )


def test_dense_measured_positive_control_and_all_actual_metadata() -> None:
    times = [index * 0.5 for index in range(20)]
    observation = make_observation(times)
    cube, record = cube_with(observation)

    assert record.max_gap_s == pytest.approx(0.5)
    assert record.roi.kind == "full_frame"
    assert record.modality == "visual"
    assert record.method.capability_id == "vision.dense_frames"
    assert cube.question_texts["q_target"].startswith("是否发生")
    assert record.boundary_eligible is True
    assert record.legacy_unverified is False
    acquisition = cube.acquisition_for(record.coverage_id)
    assert acquisition is not None
    assert acquisition.decoded_frame_count == 20
    assert acquisition.model_input_frame_count == 20
    assert acquisition.semantic_success_frame_count == 20
    assert assess(cube).allowed is True


def test_101_seconds_12_frames_never_supports_strong_negative() -> None:
    times = [index * 101.0 / 12 for index in range(12)]
    observation = make_observation(times, end=101.0)
    cube, record = cube_with(observation)

    result = assess(cube, end=101.0)
    assert len(record.timestamps) == 12
    assert record.max_gap_s == pytest.approx(101.0 - times[-1])
    assert result.allowed is False
    assert result.density_ok is False
    assert "sampling_gap_too_large" in result.blockers


def test_roi_half_coverage_cannot_answer_full_frame_negative() -> None:
    half = runtime.full_frame_roi(
        kind="bounding_box",
        coordinate_space="normalized_xyxy",
        bbox=[0.0, 0.0, 0.5, 1.0],
    )
    observation = make_observation([index * 0.5 for index in range(20)], roi=half)
    cube, _record = cube_with(observation)

    assert assess(cube, roi=half).allowed is True
    full = assess(cube, roi=runtime.full_frame_roi())
    assert full.allowed is False
    assert full.time_ok is False
    assert "roi_coverage_insufficient" in full.blockers


def test_indexed_only_is_not_visual_or_negative_coverage() -> None:
    observation = make_observation(
        [index * 0.5 for index in range(20)],
        tool="scan",
        model_input_count=0,
        semantic_success_count=0,
        model_input_indices=[],
        semantic_success_indices=None,
        semantic_status="not_applicable",
    )
    cube, _record = cube_with(observation, partition="indexed")

    result = assess(cube)
    assert result.allowed is False
    assert result.time_ok is False
    assert cube.records[0].partition == "indexed"


def test_valid_deterministic_measurement_does_not_require_vlm_frames() -> None:
    observation = make_observation(
        [index * 0.5 for index in range(20)],
        tool="measure_gap_window",
        model_input_count=0,
        semantic_success_count=0,
        model_input_indices=[],
        semantic_status="not_applicable",
    )
    cube, _record = cube_with(
        observation,
        partition="measured",
        measurement_validity="valid",
    )
    assert assess(cube).allowed is True


def test_invalid_measurement_compensation_removes_measured_success() -> None:
    observation = make_observation(
        [index * 0.5 for index in range(20)],
        tool="measure_gap_window",
        model_input_count=0,
        semantic_success_count=0,
        model_input_indices=[],
        semantic_status="not_applicable",
    )
    cube, record = cube_with(
        observation,
        partition="measured",
        measurement_validity="valid",
    )
    compensation = cube.compensate_failure(
        record.coverage_id,
        coverage_id="cov_invalid_measurement",
        failure_code="measurement_postprocess_failed",
        semantic_status="not_applicable",
        measurement_validity="invalid",
        as_of=T0,
    )

    projection = cube.project(
        window=observation.window,
        question_id="q_target",
        roi=observation.roi,
        modality="visual",
        source_id="video",
    )
    assert compensation.partition == "failed"
    assert compensation.derivation == "compensation"
    assert compensation.measurement_validity == "invalid"
    assert not projection.partitions["measured"]
    assert not projection.partitions["inspected"]
    assert len(projection.partitions["failed"]) == 1
    assert assess(cube).allowed is False


def test_vlm_failure_and_unknown_rollback_leave_no_successful_coverage() -> None:
    failed_observation = make_observation(
        [0.0, 0.5, 1.0],
        semantic_status="failed",
        model_input_count=3,
        semantic_success_count=0,
        model_input_indices=[0, 1, 2],
    )
    failed_cube, _ = cube_with(failed_observation, partition="failed")
    assert failed_cube.records[0].semantic_status == "failed"
    assert failed_cube.records[0].semantic_failure_code == "vision_failed"

    success_observation = make_observation([index * 0.5 for index in range(20)])
    cube, record = cube_with(success_observation)
    compensation = cube.compensate_failure(
        record.coverage_id,
        coverage_id="cov_unknown_compensation",
        failure_code="vision_parse_failed",
        semantic_status="unknown",
        rollback="unknown",
        as_of=T0,
    )
    projection = cube.project(
        window=success_observation.window,
        question_id="q_target",
        roi=success_observation.roi,
        modality="visual",
        source_id="video",
    )
    assert compensation.record_status == "withdrawn"
    assert not projection.partitions["inspected"]
    assert not projection.partitions["failed"]
    assert len(projection.partitions["unknown"]) == 1
    assert projection.partitions["unknown"][0].max_gap_s is None


def test_null_source_frame_is_legacy_and_cannot_pass_precise_or_negative_gates() -> None:
    observation = make_observation(
        [index * 0.5 for index in range(20)],
        frame_kind="null",
    )
    cube, record = cube_with(observation)

    assert all(point.source_frame is None for point in record.timestamps)
    assert record.legacy_unverified is True
    assert record.boundary_eligible is False
    result = assess(cube)
    assert result.allowed is False
    assert "source_frame_unverified" in result.blockers


def test_unverified_pts_locator_is_not_promoted_to_precise_evidence() -> None:
    observation = make_observation(
        [index * 0.5 for index in range(20)],
        frame_kind="unverified",
    )
    cube, record = cube_with(observation)

    assert all(point.source_frame is not None for point in record.timestamps)
    assert all(point.source_frame.pts_ticks is None for point in record.timestamps)
    assert all(
        point.source_frame.clock_source == "synthesized_unverified"
        for point in record.timestamps
    )
    assert record.boundary_eligible is False
    assert "source_frame_unverified" in assess(cube).blockers


def test_null_pts_is_rejected_for_a_measured_clock() -> None:
    with pytest.raises(ValidationError, match="PTS"):
        SourceFrameLocator(
            source_id="video",
            stream_index=0,
            timebase_id="tb_video",
            timebase_version="1",
            presentation_index=0,
            decode_index=0,
            pts_ticks=None,
            codec_time_base=CodecTimeBase(numerator=1, denominator=1_000_000),
            source_start_pts_ticks=0,
            pts_time_s=None,
            normalized_t_s=0.0,
            frame_artifact_ref=MediaArtifactRef(
                artifact_id="art_null_pts",
                kind="source_frame",
                sha256="a" * 64,
            ),
            decode_status="decoded",
            seek_measurement_id=None,
            clock_source="decoded_pts",
            calibration_ref=None,
            estimated=False,
            estimation_reason=None,
            boundary_eligible=False,
        )


def test_decoded_model_input_and_semantic_success_are_distinct() -> None:
    observation = make_observation(
        [index * 0.25 for index in range(12)],
        model_input_count=4,
        semantic_success_count=2,
        model_input_indices=[0, 3, 6, 9],
        semantic_success_indices=[3, 9],
    )
    cube, record = cube_with(observation)

    acquisition = cube.acquisition_for(record.coverage_id)
    assert acquisition is not None
    assert (
        acquisition.decoded_frame_count,
        acquisition.model_input_frame_count,
        acquisition.semantic_success_frame_count,
    ) == (12, 4, 2)
    assert [point.t for point in record.timestamps] == [0.75, 2.25]
    assert record.max_gap_s == pytest.approx(1.5)
    source = cube.source_observations[record.coverage_id]
    assert source.payload.fields["model_input_indices"] == [0, 3, 6, 9]
    assert source.payload.fields["semantic_success_indices"] == [3, 9]


def test_semantic_success_cannot_exceed_actual_model_input() -> None:
    with pytest.raises(ValueError, match="semantic success cannot exceed"):
        make_observation(
            [0.0, 0.5, 1.0],
            model_input_count=1,
            semantic_success_count=2,
            model_input_indices=[0],
            semantic_success_indices=[0, 1],
        )


def _runtime_scope() -> agent_runtime._Scope:
    return agent_runtime._Scope(
        db=None,
        settings=SimpleNamespace(),
        tenant_id="tenant",
        user_id="user",
        lang="zh",
        context={},
        conversation_id="conversation",
        user_text="检查目标区域是否发生事件",
    )


def _runtime_video() -> dict:
    return {
        "id": "video",
        "duration_s": 10.0,
        "timebase_id": "tb_video",
        "timebase_version": "1",
        "content_hash": "abcdef1234567890",
    }


def _jpeg_inputs(count: int) -> list[str]:
    return [base64.b64encode(bytes([index + 1])).decode("ascii") for index in range(count)]


@pytest.mark.parametrize(
    ("tool", "partition"),
    [("scan", "sampled"), ("dense_frames", "inspected"), ("zoom", "inspected")],
)
def test_agent_runtime_commits_actual_visual_tool_coverage(tool: str, partition: str) -> None:
    scope = _runtime_scope()
    inputs = _jpeg_inputs(4)
    roi = (
        runtime.bounding_box_roi([10, 20, 30, 40], frame_width=100, frame_height=100)
        if tool == "zoom" else runtime.full_frame_roi()
    )
    working = agent_runtime._frame_coverage(
        scope,
        _runtime_video(),
        tool=tool,
        start_s=1.0,
        end_s=2.0,
        timestamps=[1.0, 1.25, 1.5, 1.75],
        frame_artifact_refs=agent_runtime._b64_frame_artifacts(inputs),
        model_input_frame_count=4,
        semantic_success_frame_count=4,
        question_text=scope.user_text,
        roi=roi,
    )
    record = scope.coverage_cube.records[-1]

    assert record.partition == partition
    assert record.roi == roi
    assert record.modality == "visual"
    assert record.max_gap_s == pytest.approx(0.25)
    assert record.legacy_unverified is True
    assert record.boundary_eligible is False
    assert working["coverage_cube"]["records"][-1]["coverage_id"] == record.coverage_id
    acquisition = scope.coverage_cube.acquisition_for(record.coverage_id)
    assert acquisition.decoded_frame_count == 4
    assert acquisition.model_input_frame_count == 4
    assert acquisition.semantic_success_frame_count == 4


def test_agent_runtime_commits_valid_measurement_not_just_decoded_frames() -> None:
    scope = _runtime_scope()
    inputs = _jpeg_inputs(3)
    agent_runtime._frame_coverage(
        scope,
        _runtime_video(),
        tool="measure_gap_window",
        start_s=2.0,
        end_s=3.0,
        timestamps=[2.0, 2.5, 3.0],
        frame_artifact_refs=agent_runtime._b64_frame_artifacts(inputs),
        model_input_frame_count=0,
        semantic_success_frame_count=0,
        semantic_status="not_applicable",
        measurement_validity="valid",
        measurement_ids=["mea_runtime_gap"],
    )
    record = scope.coverage_cube.records[-1]

    assert record.partition == "measured"
    assert record.semantic_status == "not_applicable"
    assert record.measurement_validity == "valid"
    assert record.measurement_ids == ["mea_runtime_gap"]
    assert record.method.capability_id == "measure.gap"
    assert record.max_gap_s == pytest.approx(0.5)
    acquisition = scope.coverage_cube.acquisition_for(record.coverage_id)
    assert acquisition.decoded_frame_count == 3
    assert acquisition.model_input_frame_count == 0
    assert acquisition.semantic_success_frame_count == 0


def test_agent_runtime_compensation_removes_legacy_and_typed_success() -> None:
    scope = _runtime_scope()
    inputs = _jpeg_inputs(4)
    working = agent_runtime._frame_coverage(
        scope,
        _runtime_video(),
        tool="zoom",
        start_s=1.0,
        end_s=2.0,
        timestamps=[1.0, 1.25, 1.5, 1.75],
        frame_artifact_refs=agent_runtime._b64_frame_artifacts(inputs),
        model_input_frame_count=4,
        semantic_success_frame_count=4,
    )
    target = working["coverage_id"]
    rolled_back = agent_runtime._note_tool_coverage(
        scope,
        _runtime_video(),
        tool="zoom",
        start_s=1.0,
        end_s=2.0,
        error="vision_parse_failed",
        compensate_coverage_id=target,
    )

    projection = scope.coverage_cube.project(
        window=scope.coverage_cube.records[0].window,
        question_id=scope.coverage_cube.records[0].question_id,
        roi=scope.coverage_cube.records[0].roi,
        modality="visual",
        source_id="video",
    )
    assert rolled_back["compensation_id"]
    assert not projection.partitions["inspected"]
    assert len(projection.partitions["failed"]) == 1
    assert rolled_back["coverage"]["partition_s"]["inspected"] == 0.0
    assert scope.coverage_cube.records[-1].derivation == "compensation"
