"""043 T166 contract tests for source-frame locator manifests."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    FrameAcquisitionCounts,
    Reason,
    SeekMeasurement,
    SourceFrameLocator,
    SourceFrameLocatorManifest,
    TimingMethod,
    build_timing_evidence,
    measure_seek,
    validate_manifest_dict,
)

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads(
    (ROOT / "specs/043-unified-investigation-session/contracts/source-frame-locator.schema.json")
    .read_text(encoding="utf-8"),
)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
SHA = "02" * 32


def _artifact(name: str) -> ArtifactRef:
    return ArtifactRef(artifact_id=name, kind="source_frame", sha256=SHA)


def _frame(
    index: int,
    *,
    ticks: int | None = None,
    decode_index: int | None = None,
    decode_status: str = "decoded",
) -> SourceFrameLocator:
    base = CodecTimeBase(numerator=1, denominator=90_000)
    actual_ticks = -90_000 + index * 3_000 if ticks is None else ticks
    return SourceFrameLocator(
        source_id="video_contract",
        stream_index=0,
        timebase_id="tb_contract",
        timebase_version="pts-v1",
        presentation_index=index,
        decode_index=index if decode_index is None else decode_index,
        pts_ticks=actual_ticks,
        codec_time_base=base,
        source_start_pts_ticks=-90_000,
        pts_time_s=base.seconds(actual_ticks),
        normalized_t_s=base.seconds(actual_ticks + 90_000),
        frame_artifact_ref=_artifact(f"frame_{index}") if decode_status == "decoded" else None,
        decode_status=decode_status,
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=decode_status == "decoded",
    )


def _manifest(*, origin: str = "independent_decoder") -> SourceFrameLocatorManifest:
    frames = [_frame(0), _frame(1), _frame(2)]
    seek = measure_seek(
        seek_measurement_id="seek_contract",
        requested_t_s=0.0,
        landed_frame=frames[0],
        seek_mode="accurate_seek",
        tolerance_ref="seek-contract-v1",
    )
    frames[0] = seek.landed_frame
    timing = build_timing_evidence(
        timing_id="tim_contract",
        frames=frames,
        frame_manifest_ref=_artifact("independent_decode"),
        method=TimingMethod(
            capability_id="media.decode.pts",
            capability_version="1.0.0",
            parameters_hash="contract-decode-v1",
        ),
        origin=origin,
        fps_mode="cfr" if origin == "independent_decoder" else "unknown",
    )
    acquisition = FrameAcquisitionCounts(
        decoded_frame_count=3,
        model_input_frame_count=2,
        retry_model_input_frame_count=1,
        semantic_success_frame_count=3,
        actual_input_manifest_ref=_artifact("actual_inputs"),
    ) if origin == "current_attempt" else None
    return SourceFrameLocatorManifest(
        timing=timing,
        frames=frames,
        seeks=[seek],
        acquisition=acquisition,
    )


def test_negative_origin_pts_and_seek_match_json_schema() -> None:
    manifest = _manifest()
    payload = manifest.canonical_payload()
    assert payload["timing"]["first_pts_ticks"] == -90_000
    assert payload["timing"]["source_start_time_s"] == -1.0
    assert payload["frames"][0]["normalized_t_s"] == 0.0
    assert not list(VALIDATOR.iter_errors(payload))
    assert validate_manifest_dict(payload) == manifest


def test_bframes_use_distinct_presentation_and_decode_order() -> None:
    manifest = _manifest()
    manifest.frames[0] = manifest.frames[0].model_copy(update={"decode_index": 2})
    manifest.frames[1] = manifest.frames[1].model_copy(update={"decode_index": 0})
    manifest.frames[2] = manifest.frames[2].model_copy(update={"decode_index": 1})
    validate_manifest_dict(manifest.canonical_payload())
    assert [frame.presentation_index for frame in manifest.frames] == [0, 1, 2]
    assert [frame.decode_index for frame in manifest.frames] == [2, 0, 1]


def test_dropped_frame_is_not_counted_as_decoded_or_model_input() -> None:
    manifest = _manifest()
    manifest.frames.append(_frame(3, decode_status="dropped"))
    manifest.timing = build_timing_evidence(
        timing_id="tim_contract",
        frames=manifest.frames,
        frame_manifest_ref=_artifact("independent_decode"),
        method=manifest.timing.method,
        origin="independent_decoder",
        fps_mode="cfr",
    )
    manifest.acquisition = FrameAcquisitionCounts(
        decoded_frame_count=3,
        model_input_frame_count=2,
        retry_model_input_frame_count=1,
        semantic_success_frame_count=3,
        actual_input_manifest_ref=_artifact("actual_inputs"),
    )
    payload = manifest.canonical_payload()
    assert payload["timing"]["decoded_frame_count"] == 3
    assert payload["acquisition"]["decoded_frame_count"] == 3
    assert payload["acquisition"]["model_input_frame_count"] == 2
    assert payload["acquisition"]["retry_model_input_frame_count"] == 1
    assert not list(VALIDATOR.iter_errors(payload))


def test_current_attempt_requires_acquisition_and_real_input_reference() -> None:
    manifest = _manifest(origin="current_attempt")
    manifest.acquisition = FrameAcquisitionCounts(
        decoded_frame_count=3,
        model_input_frame_count=2,
        retry_model_input_frame_count=1,
        semantic_success_frame_count=3,
        actual_input_manifest_ref=_artifact("actual_inputs"),
    )
    assert not list(VALIDATOR.iter_errors(manifest.canonical_payload()))

    missing = manifest.canonical_payload()
    missing["acquisition"] = None
    assert list(VALIDATOR.iter_errors(missing))
    with pytest.raises(ValueError, match="requires acquisition"):
        validate_manifest_dict(missing)

    with pytest.raises(ValueError, match="semantic success cannot exceed"):
        FrameAcquisitionCounts(
            decoded_frame_count=3,
            model_input_frame_count=1,
            retry_model_input_frame_count=0,
            semantic_success_frame_count=2,
            actual_input_manifest_ref=_artifact("actual_inputs"),
        )


def test_duplicate_pts_fails_closed_instead_of_claiming_cfr() -> None:
    frames = [_frame(0), _frame(1, ticks=-90_000), _frame(2)]
    with pytest.raises(ValueError, match="independent decoder evidence must be valid"):
        build_timing_evidence(
            timing_id="tim_duplicate",
            frames=frames,
            frame_manifest_ref=_artifact("independent_decode"),
            method=TimingMethod(
                capability_id="media.decode.pts",
                capability_version="1.0.0",
                parameters_hash="contract-decode-v1",
            ),
            origin="independent_decoder",
            fps_mode="cfr",
        )


def test_unknown_seek_errors_are_null_and_formula_is_checked() -> None:
    unknown = SeekMeasurement(
        seek_measurement_id="seek_unknown",
        requested_t_s=10.0,
        landed_frame=None,
        seek_mode="unknown",
        signed_error_s=None,
        abs_error_s=None,
        tolerance_ref="seek-contract-v1",
        validity="unknown",
        unknown_reason=Reason(
            code="seek_unreachable",
            text={"zh": "无法到达请求时刻", "en": "The requested time could not be reached"},
        ),
    )
    assert unknown.signed_error_s is None and unknown.abs_error_s is None

    landed = _frame(2).model_copy(update={"seek_measurement_id": "seek_bad"})
    with pytest.raises(ValueError, match="signed/absolute errors"):
        SeekMeasurement(
            seek_measurement_id="seek_bad",
            requested_t_s=0.0,
            landed_frame=landed,
            seek_mode="accurate_seek",
            signed_error_s=0.0,
            abs_error_s=0.0,
            tolerance_ref="seek-contract-v1",
            validity="valid",
            unknown_reason=None,
        )


def test_vfr_is_not_rewritten_as_cfr() -> None:
    frames = [_frame(0), _frame(1, ticks=-87_000), _frame(2, ticks=-81_000)]
    timing = build_timing_evidence(
        timing_id="tim_vfr",
        frames=frames,
        frame_manifest_ref=_artifact("independent_decode"),
        method=TimingMethod(
            capability_id="media.decode.pts",
            capability_version="1.0.0",
            parameters_hash="contract-decode-v1",
        ),
        origin="independent_decoder",
        fps_mode="vfr",
    )
    manifest = SourceFrameLocatorManifest(timing=timing, frames=frames)
    assert manifest.timing.fps_mode == "vfr"
    assert manifest.frames[2].normalized_t_s == 0.1
    assert not list(VALIDATOR.iter_errors(manifest.canonical_payload()))


def test_eof_uses_measured_frames_not_container_duration() -> None:
    manifest = _manifest()
    payload = manifest.canonical_payload()
    # A fictitious container value is deliberately absent: only decoded PTS defines EOF.
    assert payload["timing"]["measured_duration_s"] == pytest.approx(0.1)
    assert payload["frames"][-1]["normalized_t_s"] == pytest.approx(2 / 30)
    assert "container_duration_s" not in payload["timing"]


def test_seek_and_frame_timebase_mismatches_are_rejected() -> None:
    payload = _manifest().canonical_payload()
    payload["frames"][1]["timebase_version"] = "other-pts-version"
    with pytest.raises(ValueError, match="identities differ"):
        validate_manifest_dict(payload)

    payload = _manifest().canonical_payload()
    payload["seeks"][0]["landed_frame"]["source_id"] = "another_video"
    with pytest.raises(ValueError, match="outside this source manifest"):
        validate_manifest_dict(payload)
