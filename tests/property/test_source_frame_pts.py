"""043 T166 property tests for measured source PTS, seek and acquisition counts."""
from __future__ import annotations

import random

import pytest

from panoptes.media.source_frames import (
    ArtifactRef,
    CodecTimeBase,
    SourceFrameLocator,
    SourceFrameReason,
    interpolate_verified_cfr,
    legacy_unverified_frame,
    measure_seek,
)

SHA = "02" * 32


def _artifact(name: str = "frame") -> ArtifactRef:
    return ArtifactRef(artifact_id=name, kind="source_frame", sha256=SHA)


def _frame(index: int, *, start: int = -90_000, step: int = 3_000) -> SourceFrameLocator:
    ticks = start + index * step
    base = CodecTimeBase(numerator=1, denominator=90_000)
    return SourceFrameLocator(
        source_id="video_property",
        stream_index=0,
        timebase_id="tb_property",
        timebase_version="pts-v1",
        presentation_index=index,
        decode_index=index,
        pts_ticks=ticks,
        codec_time_base=base,
        source_start_pts_ticks=start,
        pts_time_s=base.seconds(ticks),
        normalized_t_s=base.seconds(ticks - start),
        frame_artifact_ref=_artifact(f"frame_{index}"),
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="decoded_pts",
        calibration_ref=None,
        estimated=False,
        estimation_reason=None,
        boundary_eligible=True,
    )


def test_pts_normalization_property_with_negative_and_nonzero_origins() -> None:
    rng = random.Random(20261116)
    for _ in range(100):
        start = rng.randint(-500_000, 500_000)
        step = rng.choice([1_000, 3_000, 3_003, 36_000])
        index = rng.randint(0, 500)
        frame = _frame(index, start=start, step=step)
        base = frame.codec_time_base
        assert frame.pts_time_s == pytest.approx(base.seconds(frame.pts_ticks))
        assert frame.normalized_t_s == pytest.approx(base.seconds(step * index))
        assert frame.normalized_t_s >= 0


def test_verified_cfr_interpolation_requires_anchor_and_exact_tick() -> None:
    anchor = _frame(4)
    interpolated = interpolate_verified_cfr(
        anchor,
        presentation_index=7,
        fps_num=30,
        fps_den=1,
        frame_artifact_ref=_artifact("frame_7"),
        calibration_ref="cfr-anchor-v1",
    )
    assert interpolated.normalized_t_s == pytest.approx(7 / 30)
    assert interpolated.estimated is True
    assert interpolated.boundary_eligible is True
    assert interpolated.clock_source == "verified_cfr"

    with pytest.raises(ValueError, match="measured anchor"):
        interpolate_verified_cfr(
            legacy_unverified_frame(
                source_id="video_property",
                timebase_id="tb_property",
                timebase_version="pts-v1",
                presentation_index=0,
                normalized_t_s=0.0,
                frame_artifact_ref=_artifact("legacy"),
                reason=SourceFrameReason(
                    code="legacy_unverified",
                    text={"zh": "旧时间未验证", "en": "Legacy timing is unverified"},
                ),
            ),
            presentation_index=1,
            fps_num=30,
            fps_den=1,
            frame_artifact_ref=_artifact("bad"),
            calibration_ref="cfr-anchor-v1",
        )


def test_legacy_frame_no_over_fps_never_becomes_boundary_evidence() -> None:
    legacy = legacy_unverified_frame(
        source_id="video_property",
        timebase_id="tb_property",
        timebase_version="legacy-v1",
        presentation_index=30,
        normalized_t_s=1.0,
        frame_artifact_ref=_artifact("legacy"),
        reason=SourceFrameReason(
            code="frame_no_over_fps",
            text={"zh": "仅有序号除标称帧率", "en": "Only frame number divided by nominal FPS"},
        ),
    )
    assert legacy.estimated is True
    assert legacy.boundary_eligible is False
    assert legacy.pts_ticks is None


def test_seek_signed_and_absolute_errors_are_recomputed() -> None:
    landed = _frame(6)
    measured = measure_seek(
        seek_measurement_id="seek_property",
        requested_t_s=0.15,
        landed_frame=landed,
        seek_mode="accurate_seek",
        tolerance_ref="seek-property-v1",
    )
    assert measured.signed_error_s == pytest.approx(0.05)
    assert measured.abs_error_s == pytest.approx(0.05)
    assert measured.landed_frame.seek_measurement_id == "seek_property"
