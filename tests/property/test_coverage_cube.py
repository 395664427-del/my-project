"""043 T015: deterministic property tests for the six-partition coverage cube."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from panoptes.evidence.coverage import CoverageCube, CoverageObservation
from panoptes.evidence.graph import ROI, EvidenceError, Window

ROOT = Path(__file__).parents[2]
SCHEMA_PATH = ROOT / "specs/043-unified-investigation-session/contracts/coverage-observation.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
T0 = "2026-11-16T00:00:00+00:00"
T1 = "2026-11-16T00:01:00+00:00"
T2 = "2026-11-16T00:02:00+00:00"
PARTITIONS = {"inspected", "measured", "sampled", "indexed", "failed", "unknown"}


def window(start: float = 0.0, end: float = 10.0) -> dict:
    return {
        "t_start": start,
        "t_end": end,
        "timebase_id": "tb_video",
        "timebase_version": "1",
    }


def roi(*, entity: str = "ent_a", audio: bool = False, bbox: bool = False) -> dict:
    kind = "not_applicable" if audio else ("bounding_box" if bbox else "full_frame")
    coordinate_space = "not_applicable"
    coordinates = None
    if bbox and not audio:
        coordinate_space = "normalized_xyxy"
        coordinates = [0.1, 0.1, 0.4, 0.4]
    return {
        "kind": kind,
        "coordinate_space": coordinate_space,
        "bbox": coordinates,
        "polygon": None,
        "frame_width": None if audio else 640,
        "frame_height": None if audio else 360,
        "srid": None,
        "target_entity_ids": [] if audio else [entity],
        "target_tracklet_ids": [] if audio else [f"trk_{entity}"],
    }


def method() -> dict:
    return {
        "capability_id": "vision.inspect",
        "capability_version": "1.0.0",
        "provider_id": "offline-fixture",
        "provider_version": "1",
        "parameters_hash": "abcdef123456",
    }


def source_frame(t: float) -> dict:
    return {
        "source_id": "video",
        "stream_index": 0,
        "timebase_id": "tb_video",
        "timebase_version": "1",
        "presentation_index": round(t * 1000),
        "decode_index": round(t * 1000),
        "pts_ticks": round(t * 1_000_000),
        "codec_time_base": {"numerator": 1, "denominator": 1_000_000},
        "source_start_pts_ticks": 0,
        "pts_time_s": t,
        "normalized_t_s": t,
        "frame_artifact_ref": {
            "artifact_id": "art_frame",
            "kind": "frame",
            "sha256": "a" * 64,
        },
        "decode_status": "decoded",
        "seek_measurement_id": None,
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": True,
    }


def instant(t: float, observation_id: str, *, verified: bool = True) -> dict:
    return {
        "t": t,
        "frame_no": round(t * 1000),
        "observation_id": observation_id,
        "source_frame": source_frame(t) if verified else None,
    }


def expected_gap(times: list[float], start: float, end: float) -> float:
    points = sorted(times)
    if not points:
        return end - start
    return max(
        [points[0] - start, *(b - a for a, b in zip(points, points[1:], strict=False)), end - points[-1]]
    )


def coverage_dict(
    coverage_id: str = "cov_1",
    *,
    start: float = 0.0,
    end: float = 10.0,
    times: list[float] | None = None,
    partition: str = "sampled",
    question_id: str = "q_1",
    roi_value: dict | None = None,
    modality: str = "visual",
    semantic_status: str | None = None,
    measurement_validity: str | None = None,
    control_status: str = "valid",
    derivation: str = "tool_result",
    supersedes: list[str] | None = None,
    verified_frames: bool = True,
    as_of: str = T0,
) -> dict:
    points = list(times) if times is not None else [start, (start + end) / 2]
    observation_id = f"obs_{coverage_id.removeprefix('cov_')}"
    if semantic_status is None:
        semantic_status = {
            "failed": "failed",
            "indexed": "not_applicable",
        }.get(partition, "succeeded")
    if measurement_validity is None:
        measurement_validity = "valid" if partition == "measured" else (
            "unknown" if partition == "failed" else "not_applicable"
        )
    return {
        "schema_version": "1.1.0",
        "coverage_id": coverage_id,
        "investigation_id": "inv_case",
        "tenant_id": "tenant",
        "user_id": "user",
        "working_set_revision": 1,
        "question_id": question_id,
        "observation_ids": [observation_id],
        "tool_invocation_id": "call_1",
        "source_id": "video",
        "timebase_id": "tb_video",
        "window": window(start, end),
        "timestamps": [instant(t, observation_id, verified=verified_frames) for t in points],
        "max_gap_s": expected_gap(points, start, end),
        "roi": roi_value or roi(),
        "modality": modality,
        "method": method(),
        "partition": partition,
        "semantic_status": semantic_status,
        "semantic_failure_code": "vision_failed" if semantic_status == "failed" else None,
        "measurement_validity": measurement_validity,
        "measurement_ids": ["mea_1"] if partition == "measured" else [],
        "control": {
            "status": control_status,
            "control_id": "ctrl_1" if control_status == "valid" else None,
            "evidence_ids": ["obs_control"] if control_status == "valid" else [],
            "reason_code": "control_pending" if control_status == "pending" else None,
        },
        "record_status": "committed",
        "revision": 1,
        "supersedes": supersedes or [],
        "as_of": as_of,
        "created_at": as_of,
        "derivation": derivation,
    }


def cube() -> CoverageCube:
    return CoverageCube(coverage_cube_id="cube_case", investigation_id="inv_case")


def project(cube: CoverageCube, **overrides):
    values = {
        "window": Window(**window()),
        "question_id": "q_1",
        "roi": ROI(**roi()),
        "modality": "visual",
        "source_id": "video",
    }
    values.update(overrides)
    return cube.project(**values)


def test_coverage_schema_and_cross_field_counterexamples() -> None:
    raw = coverage_dict()
    assert VALIDATOR.is_valid(raw), [item.message for item in VALIDATOR.iter_errors(raw)]
    typed = CoverageObservation(**raw)
    assert VALIDATOR.is_valid(typed.model_dump(mode="json")), [
        item.message for item in VALIDATOR.iter_errors(typed.model_dump(mode="json"))
    ]

    bad_shape = dict(raw)
    del bad_shape["modality"]
    assert not VALIDATOR.is_valid(bad_shape)
    bad_partition = dict(raw)
    bad_partition["partition"] = "watched"
    assert not VALIDATOR.is_valid(bad_partition)

    bad_measured = coverage_dict(partition="measured")
    bad_measured["measurement_validity"] = "invalid"
    assert not VALIDATOR.is_valid(bad_measured)
    with pytest.raises(ValidationError, match="valid measurement"):
        CoverageObservation(**bad_measured)

    pending = coverage_dict(semantic_status="pending")
    assert not VALIDATOR.is_valid(pending), "pending semantic work cannot be committed"
    with pytest.raises(ValidationError, match="pending"):
        CoverageObservation(**pending)


def test_actual_max_gap_includes_both_window_ends() -> None:
    raw = coverage_dict(start=0.0, end=10.0, times=[2.0])
    observation = CoverageObservation(**raw)
    assert observation.max_gap_s == pytest.approx(8.0)

    raw["max_gap_s"] = 3.0
    with pytest.raises(ValidationError, match="max_gap_s mismatch"):
        CoverageObservation(**raw)

    outside = coverage_dict(start=0.0, end=10.0, times=[10.0])
    outside["max_gap_s"] = 0.0
    with pytest.raises(ValidationError, match="outside window"):
        CoverageObservation(**outside)


def test_unknown_is_complement_and_no_seventh_partition_is_allowed() -> None:
    coverage = cube()
    coverage.append(CoverageObservation(**coverage_dict(start=10.0, end=20.0, times=[10.0, 15.0])))
    result = project(coverage, window=Window(**window(0.0, 30.0)))

    assert set(result.partitions) == PARTITIONS
    assert [(item.t_start, item.t_end) for item in result.partitions["sampled"]] == [(10.0, 20.0)]
    assert [(item.t_start, item.t_end) for item in result.partitions["unknown"]] == [
        (0.0, 10.0),
        (20.0, 30.0),
    ]
    assert all(item.max_gap_s is None for item in result.partitions["unknown"])

    unknown = coverage_dict("cov_unknown", partition="unknown")
    unknown.update(
        observation_ids=[],
        timestamps=[],
        max_gap_s=None,
        semantic_status="unknown",
        measurement_validity="unknown",
        derivation="complement",
    )
    with pytest.raises(EvidenceError, match="unknown_is_derived"):
        coverage.append(CoverageObservation(**unknown))


def test_all_six_partitions_balance_and_keep_actual_metadata() -> None:
    coverage = cube()
    for index, partition in enumerate(("inspected", "measured", "sampled", "indexed", "failed")):
        start = float(index * 2)
        coverage.append(
            CoverageObservation(
                **coverage_dict(
                    f"cov_{partition}",
                    start=start,
                    end=start + 2.0,
                    times=[start, start + 1.0],
                    partition=partition,
                )
            )
        )
    result = project(coverage)
    assert set(result.partitions) == PARTITIONS
    assert not result.partitions["unknown"]
    for partition in PARTITIONS - {"unknown"}:
        segment = result.partitions[partition][0]
        assert segment.question_id == "q_1"
        assert segment.roi.kind == "full_frame"
        assert segment.modality == "visual"
        assert segment.coverage_ids
        assert segment.max_gap_s == pytest.approx(1.0)


def test_compensation_rolls_back_success_without_deleting_history_and_retry_restores() -> None:
    coverage = cube()
    original = CoverageObservation(
        **coverage_dict("cov_success", partition="inspected", times=[0.0, 1.0, 2.0, 3.0, 4.0])
    )
    coverage.append(original)
    compensation = coverage.compensate_failure(
        "cov_success",
        coverage_id="cov_compensation",
        failure_code="vision_parse_failed",
        as_of=T1,
    )
    assert compensation.partition == "failed"
    assert compensation.derivation == "compensation"
    assert compensation.supersedes == ["cov_success"]
    assert [item.coverage_id for item in coverage.records] == ["cov_success", "cov_compensation"]

    rolled_back = project(coverage)
    assert not rolled_back.partitions["inspected"]
    assert len(rolled_back.partitions["failed"]) == 1
    assert [item.coverage_id for item in coverage.failed_history] == ["cov_compensation"]

    retry = coverage_dict(
        "cov_retry",
        partition="inspected",
        times=[0.0, 1.0, 2.0, 3.0, 4.0],
        derivation="retry",
        supersedes=["cov_compensation"],
        as_of=T2,
    )
    coverage.append(CoverageObservation(**retry))
    restored = project(coverage)
    assert len(restored.partitions["inspected"]) == 1
    assert not restored.partitions["failed"]
    assert [item.coverage_id for item in coverage.failed_history] == ["cov_compensation"]

    with pytest.raises(EvidenceError, match="coverage_already_superseded"):
        coverage.compensate_failure(
            "cov_success",
            coverage_id="cov_second_compensation",
            failure_code="late_failure",
            as_of=T2,
        )


def test_priority_is_scoped_to_same_question_roi_and_modality() -> None:
    coverage = cube()
    coverage.append(CoverageObservation(**coverage_dict("cov_inspected", partition="inspected")))
    coverage.append(CoverageObservation(**coverage_dict("cov_other_q", partition="failed", question_id="q_2")))
    other_question = project(coverage, question_id="q_2")
    assert len(other_question.partitions["failed"]) == 1
    assert not other_question.partitions["inspected"]

    other_roi = roi(entity="ent_b")
    coverage.append(CoverageObservation(**coverage_dict("cov_other_roi", partition="failed", roi_value=other_roi)))
    other_roi_result = project(coverage, roi=ROI(**other_roi))
    assert len(other_roi_result.partitions["failed"]) == 1
    assert not other_roi_result.partitions["inspected"]

    audio_roi = roi(audio=True)
    coverage.append(
        CoverageObservation(
            **coverage_dict("cov_audio", partition="failed", roi_value=audio_roi, modality="audio")
        )
    )
    audio = project(coverage, roi=ROI(**audio_roi), modality="audio")
    assert len(audio.partitions["failed"]) == 1
    assert not audio.partitions["inspected"]

    same_key = project(coverage)
    assert len(same_key.partitions["inspected"]) == 1
    assert not same_key.partitions["failed"], "a different key must not participate in priority resolution"


@pytest.mark.parametrize("partition", ["sampled", "inspected"])
def test_101_seconds_12_frames_cannot_support_strong_negative(partition: str) -> None:
    times = [index * 101.0 / 12 for index in range(12)]
    coverage = cube()
    coverage.append(
        CoverageObservation(
            **coverage_dict("cov_sparse", start=0.0, end=101.0, times=times, partition=partition)
        )
    )
    scope = Window(**window(0.0, 101.0))
    result = project(coverage, window=scope)
    segment = result.partitions[partition][0]
    assert len(segment.timestamps) == 12
    assert segment.max_gap_s == pytest.approx(expected_gap(times, 0.0, 101.0))

    assessment = coverage.assess_negative(
        claim_id="clm_negative",
        window=scope,
        question_id="q_1",
        roi=ROI(**roi()),
        modality="visual",
        source_id="video",
    )
    assert assessment.allowed is False
    assert assessment.density_ok is False
    assert "sampling_gap_too_large" in assessment.blockers
    if partition == "sampled":
        assert assessment.time_ok is False


def test_dense_but_unverified_source_frames_and_bad_control_block_negative() -> None:
    coverage = cube()
    coverage.append(
        CoverageObservation(
            **coverage_dict(
                "cov_legacy",
                partition="inspected",
                times=[index * 0.5 for index in range(20)],
                verified_frames=False,
            )
        )
    )
    assessment = coverage.assess_negative(
        claim_id="clm_negative",
        window=Window(**window()),
        question_id="q_1",
        roi=ROI(**roi()),
        modality="visual",
        source_id="video",
    )
    assert assessment.allowed is False
    assert "source_frame_unverified" in assessment.blockers

    controlled = cube()
    controlled.append(
        CoverageObservation(
            **coverage_dict(
                "cov_pending_control",
                partition="inspected",
                times=[index * 0.5 for index in range(20)],
                control_status="pending",
            )
        )
    )
    assessment = controlled.assess_negative(
        claim_id="clm_negative",
        window=Window(**window()),
        question_id="q_1",
        roi=ROI(**roi()),
        modality="visual",
        source_id="video",
    )
    assert assessment.control_ok is False
    assert assessment.allowed is False


def test_indexed_only_and_failed_or_unknown_ranges_block_negative() -> None:
    for partition in ("indexed", "failed"):
        coverage = cube()
        coverage.append(CoverageObservation(**coverage_dict(partition=partition)))
        assessment = coverage.assess_negative(
            claim_id="clm_negative",
            window=Window(**window()),
            question_id="q_1",
            roi=ROI(**roi()),
            modality="visual",
            source_id="video",
        )
        assert assessment.allowed is False
        assert assessment.time_ok is False

    empty = cube()
    assessment = empty.assess_negative(
        claim_id="clm_negative",
        window=Window(**window()),
        question_id="q_1",
        roi=ROI(**roi()),
        modality="visual",
        source_id="video",
    )
    assert assessment.unknown_failed_clear is False
    assert assessment.allowed is False


def _overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    return min(a_end, b_end) - max(a_start, b_start) > 1e-9


def _merged_seconds(segments) -> float:
    intervals = sorted((item.t_start, item.t_end) for values in segments for item in values)
    merged: list[list[float]] = []
    for start, end in intervals:
        if merged and start <= merged[-1][1] + 1e-9:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return sum(end - start for start, end in merged)


def test_random_overlapping_sequences_preserve_projection_invariants() -> None:
    rng = random.Random(4315)
    for case in range(80):
        coverage = cube()
        for index in range(rng.randint(1, 10)):
            start = round(rng.uniform(0.0, 18.0), 3)
            end = round(rng.uniform(start + 0.1, 20.0), 3)
            times = sorted(
                start + (end - start) * fraction
                for fraction in (0.0, rng.uniform(0.1, 0.8))
            )
            partition = rng.choice(("inspected", "measured", "sampled", "indexed", "failed"))
            coverage.append(
                CoverageObservation(
                    **coverage_dict(
                        f"cov_{case}_{index}",
                        start=start,
                        end=end,
                        times=times,
                        partition=partition,
                    )
                )
            )
        result = project(coverage, window=Window(**window(0.0, 20.0)))
        partitions = result.partitions
        assert set(partitions) == PARTITIONS
        all_segments = list(partitions.values())
        assert _merged_seconds(all_segments) == pytest.approx(20.0)

        names = sorted(partitions)
        for left_index, left in enumerate(names):
            for right in names[left_index + 1 :]:
                for a in partitions[left]:
                    for b in partitions[right]:
                        assert not _overlap(a.t_start, a.t_end, b.t_start, b.t_end), (left, right)

        for name, segments in partitions.items():
            for segment in segments:
                assert 0.0 <= segment.t_start < segment.t_end <= 20.0
                if name == "unknown":
                    assert not segment.coverage_ids
                    assert segment.max_gap_s is None
                    continue
                times = [point.t for point in segment.timestamps]
                assert segment.max_gap_s == pytest.approx(
                    expected_gap(times, segment.t_start, segment.t_end)
                )
                assert segment.coverage_ids


def test_null_pts_is_not_a_measured_source_clock() -> None:
    raw = coverage_dict(partition="inspected", times=[0.0, 0.5])
    raw["timestamps"][0]["source_frame"].update(
        pts_ticks=None,
        pts_time_s=None,
        normalized_t_s=None,
        boundary_eligible=False,
    )
    with pytest.raises(ValidationError, match="PTS"):
        CoverageObservation(**raw)


def test_withdrawn_compensation_restores_derived_unknown_not_a_new_fact_lane() -> None:
    coverage = cube()
    original = CoverageObservation(
        **coverage_dict("cov_success_unknown", partition="inspected", times=[0.0, 2.5, 5.0, 7.5])
    )
    coverage.append(original)
    compensation = coverage.compensate_failure(
        original.coverage_id,
        coverage_id="cov_unknown_compensation",
        failure_code="vision_parse_failed",
        semantic_status="unknown",
        rollback="unknown",
        as_of=T1,
    )

    assert compensation.record_status == "withdrawn"
    result = project(coverage)
    assert not result.partitions["inspected"]
    assert not result.partitions["failed"]
    assert [(item.t_start, item.t_end) for item in result.partitions["unknown"]] == [(0.0, 10.0)]
    assert result.partitions["unknown"][0].coverage_ids == []
    assert result.partitions["unknown"][0].max_gap_s is None
    assert coverage.failed_history == []
