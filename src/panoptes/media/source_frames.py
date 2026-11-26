"""Measured source-frame timing for 043.

Raw codec PTS and normalized media time are deliberately separate. Container FPS and
frame numbers are hints only; only measured anchors or verified CFR interpolation may
support precise boundaries. Unknown errors stay null and never become zero.
"""
from __future__ import annotations

import math
import statistics
from fractions import Fraction
from functools import reduce
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

_CLOCKS = Literal["decoded_pts", "packet_pts", "verified_cfr", "synthesized_unverified"]
_DECODE_STATUSES = Literal["decoded", "decode_error", "dropped", "unavailable"]
_TIME_CLOSE = dict(rel_tol=0.0, abs_tol=1e-6)


def _close(left: float, right: float) -> bool:
    return math.isclose(float(left), float(right), **_TIME_CLOSE)


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LocalizedText(ContractModel):
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class Reason(ContractModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    text: LocalizedText


class SourceFrameReason(ContractModel):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    text: LocalizedText


class ArtifactRef(ContractModel):
    artifact_id: str = Field(min_length=1)
    kind: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[A-Fa-f0-9]{64}$")


class CodecTimeBase(ContractModel):
    numerator: StrictInt = Field(gt=0)
    denominator: StrictInt = Field(gt=0)

    @property
    def seconds_per_tick(self) -> Fraction:
        return Fraction(self.numerator, self.denominator)

    def seconds(self, ticks: int) -> float:
        return float(ticks * self.seconds_per_tick)


class SourceFrameLocator(ContractModel):
    source_id: str = Field(min_length=1)
    stream_index: StrictInt = Field(ge=0)
    timebase_id: str = Field(min_length=1)
    timebase_version: str = Field(min_length=1)
    presentation_index: StrictInt = Field(ge=0)
    decode_index: StrictInt | None = Field(default=None, ge=0)
    pts_ticks: StrictInt | None = None
    codec_time_base: CodecTimeBase
    source_start_pts_ticks: StrictInt | None = None
    pts_time_s: float | None = None
    normalized_t_s: float | None = Field(default=None, ge=0)
    frame_artifact_ref: ArtifactRef | None
    decode_status: _DECODE_STATUSES
    seek_measurement_id: str | None = Field(default=None, pattern=r"^seek_[A-Za-z0-9_-]+$")
    clock_source: _CLOCKS
    calibration_ref: str | None
    estimated: StrictBool
    estimation_reason: SourceFrameReason | None
    boundary_eligible: StrictBool

    @model_validator(mode="after")
    def validate_clock_and_boundary(self) -> SourceFrameLocator:
        measured = self.clock_source in {"decoded_pts", "packet_pts"}
        if measured:
            if self.pts_ticks is None or self.source_start_pts_ticks is None:
                raise ValueError("measured PTS and source origin are required")
            if self.pts_time_s is None or self.normalized_t_s is None or self.estimated:
                raise ValueError("measured PTS requires raw/normalized time and estimated=false")
        if self.clock_source == "verified_cfr":
            if not self.calibration_ref or not self.estimated or self.normalized_t_s is None:
                raise ValueError("verified CFR requires calibration, estimation and normalized time")
        if self.clock_source == "synthesized_unverified":
            if not self.estimated or self.estimation_reason is None or self.boundary_eligible:
                raise ValueError("unverified synthesis requires a reason and cannot be boundary eligible")
        if self.decode_status == "decoded" and self.frame_artifact_ref is None:
            raise ValueError("decoded frames require an artifact reference")
        if self.decode_status != "decoded" and self.boundary_eligible:
            raise ValueError("non-decoded frames cannot be boundary eligible")
        if self.boundary_eligible and (
            self.normalized_t_s is None or self.clock_source == "synthesized_unverified"
        ):
            raise ValueError("boundary eligibility requires measured or verified time")
        if self.pts_ticks is not None:
            expected_raw = self.codec_time_base.seconds(self.pts_ticks)
            if self.pts_time_s is None or not _close(self.pts_time_s, expected_raw):
                raise ValueError("pts_time_s does not match ticks and codec time base")
            if self.source_start_pts_ticks is not None:
                expected_normalized = self.codec_time_base.seconds(
                    self.pts_ticks - self.source_start_pts_ticks,
                )
                if self.normalized_t_s is None or not _close(
                    self.normalized_t_s, expected_normalized,
                ):
                    raise ValueError("normalized time does not match measured source origin")
        return self


class FrameIntervalStats(ContractModel):
    min_s: float | None = Field(default=None, ge=0)
    max_s: float | None = Field(default=None, ge=0)
    mean_s: float | None = Field(default=None, ge=0)
    p50_s: float | None = Field(default=None, ge=0)
    p95_s: float | None = Field(default=None, ge=0)


class TimingMethod(ContractModel):
    capability_id: str = Field(pattern=r"^[a-z][a-z0-9_.-]{1,127}$")
    capability_version: str = Field(min_length=1)
    parameters_hash: str = Field(min_length=8)


class SourceTimingEvidence(ContractModel):
    timing_id: str = Field(pattern=r"^tim_[A-Za-z0-9_-]+$")
    source_id: str = Field(min_length=1)
    timebase_id: str = Field(min_length=1)
    timebase_version: str = Field(min_length=1)
    fps_mode: Literal["cfr", "vfr", "unknown"]
    first_pts_ticks: StrictInt | None
    last_pts_ticks: StrictInt | None
    source_start_time_s: float | None
    decoded_frame_count: StrictInt | None = Field(ge=0)
    measured_duration_s: float | None = Field(default=None, gt=0)
    frame_interval_stats: FrameIntervalStats
    duplicate_or_nonmonotonic_pts: StrictBool | None
    frame_manifest_ref: ArtifactRef
    method: TimingMethod
    validity: Literal["valid", "invalid", "unknown"]
    origin: Literal["independent_decoder", "current_attempt", "legacy_unverified"]

    @model_validator(mode="after")
    def validate_origin_and_cfr(self) -> SourceTimingEvidence:
        if self.origin == "independent_decoder" and self.validity != "valid":
            raise ValueError("independent decoder evidence must be valid")
        if self.origin == "legacy_unverified" and self.validity == "valid":
            raise ValueError("legacy unverified timing cannot be promoted to valid")
        if self.fps_mode == "cfr" and self.validity == "valid":
            required = (
                self.decoded_frame_count, self.first_pts_ticks,
                self.last_pts_ticks, self.source_start_time_s,
            )
            if any(value is None for value in required) or (self.decoded_frame_count or 0) < 1:
                raise ValueError("valid CFR timing requires measured counts, anchors and origin")
        return self


class SeekMeasurement(ContractModel):
    seek_measurement_id: str = Field(pattern=r"^seek_[A-Za-z0-9_-]+$")
    requested_t_s: float = Field(ge=0)
    landed_frame: SourceFrameLocator | None
    seek_mode: Literal["sequential", "accurate_seek", "keyframe_seek", "unknown"]
    signed_error_s: float | None
    abs_error_s: float | None = Field(default=None, ge=0)
    tolerance_ref: str = Field(min_length=1)
    validity: Literal["valid", "invalid", "unknown"]
    unknown_reason: Reason | None

    @model_validator(mode="after")
    def validate_measurement(self) -> SeekMeasurement:
        if self.validity == "valid":
            frame = self.landed_frame
            if frame is None or frame.normalized_t_s is None:
                raise ValueError("valid seek requires a landed frame with measured time")
            if frame.seek_measurement_id != self.seek_measurement_id:
                raise ValueError("landed frame is linked to a different seek")
            if frame.decode_status != "decoded" or frame.clock_source == "synthesized_unverified":
                raise ValueError("valid seek requires decoded measured or verified timing")
            if self.signed_error_s is None or self.abs_error_s is None or self.unknown_reason:
                raise ValueError("valid seek requires signed/absolute errors and no unknown reason")
            expected = frame.normalized_t_s - self.requested_t_s
            if not _close(self.signed_error_s, expected) or not _close(
                self.abs_error_s, abs(expected),
            ):
                raise ValueError("seek signed/absolute errors do not match landed frame")
        else:
            if self.signed_error_s is not None or self.abs_error_s is not None:
                raise ValueError("failed or unknown seek errors must be null")
            if self.unknown_reason is None:
                raise ValueError("failed or unknown seek requires a reason")
        return self


class FrameAcquisitionCounts(ContractModel):
    decoded_frame_count: StrictInt = Field(ge=0)
    model_input_frame_count: StrictInt = Field(ge=0)
    retry_model_input_frame_count: StrictInt = Field(ge=0)
    semantic_success_frame_count: StrictInt = Field(ge=0)
    actual_input_manifest_ref: ArtifactRef | None

    @model_validator(mode="after")
    def validate_counts(self) -> FrameAcquisitionCounts:
        total_input = self.model_input_frame_count + self.retry_model_input_frame_count
        if self.semantic_success_frame_count > total_input:
            raise ValueError("semantic success cannot exceed model inputs including retries")
        if total_input > 0 and self.actual_input_manifest_ref is None:
            raise ValueError("model inputs require an actual-input manifest reference")
        return self


class SourceFrameLocatorManifest(ContractModel):
    schema_version: Literal["1.0.0"] = "1.0.0"
    timing: SourceTimingEvidence
    frames: list[SourceFrameLocator] = Field(min_length=1)
    seeks: list[SeekMeasurement] = Field(default_factory=list)
    acquisition: FrameAcquisitionCounts | None = None

    @model_validator(mode="after")
    def validate_manifest(self) -> SourceFrameLocatorManifest:
        timing = self.timing
        presentation = [frame.presentation_index for frame in self.frames]
        if presentation != sorted(presentation) or len(set(presentation)) != len(presentation):
            raise ValueError("frames must be unique and sorted in presentation order")
        decode_indices = [frame.decode_index for frame in self.frames if frame.decode_index is not None]
        if len(set(decode_indices)) != len(decode_indices):
            raise ValueError("decode indices must be unique")
        for frame in self.frames:
            if (
                frame.source_id != timing.source_id
                or frame.timebase_id != timing.timebase_id
                or frame.timebase_version != timing.timebase_version
            ):
                raise ValueError("frame and timing source/timebase identities differ")
        starts = {frame.source_start_pts_ticks for frame in self.frames}
        if len(starts) != 1:
            raise ValueError("all frames require one shared source origin")
        source_start = next(iter(starts))
        decoded = [frame for frame in self.frames if frame.decode_status == "decoded"]
        if timing.decoded_frame_count != len(decoded):
            raise ValueError("timing decoded count does not match actual decoded frames")
        pts_frames = [frame for frame in self.frames if frame.pts_ticks is not None]
        pts = [int(frame.pts_ticks) for frame in pts_frames]
        duplicates = any(right <= left for left, right in zip(pts, pts[1:], strict=False))
        if timing.duplicate_or_nonmonotonic_pts is not duplicates:
            raise ValueError("duplicate/nonmonotonic PTS flag does not match frames")
        if timing.validity == "valid" and duplicates:
            raise ValueError("valid timing cannot contain duplicate or nonmonotonic PTS")
        if timing.origin == "independent_decoder" and any(
            frame.clock_source == "synthesized_unverified" for frame in self.frames
        ):
            raise ValueError("independent decode cannot contain unverified synthetic clocks")
        if timing.origin == "current_attempt" and self.acquisition is None:
            raise ValueError("current-attempt timing requires acquisition counts")
        if self.acquisition and self.acquisition.decoded_frame_count != len(decoded):
            raise ValueError("acquisition and timing decoded counts differ")
        if pts_frames:
            first, last = pts_frames[0], pts_frames[-1]
            if timing.first_pts_ticks != first.pts_ticks or timing.last_pts_ticks != last.pts_ticks:
                raise ValueError("timing first/last PTS anchors do not match frames")
            if source_start is not None and timing.source_start_time_s is not None:
                expected_start = first.codec_time_base.seconds(source_start)
                if not _close(timing.source_start_time_s, expected_start):
                    raise ValueError("source start seconds do not match source PTS origin")
        if timing.fps_mode == "cfr" and timing.validity == "valid":
            if len(pts) < 2:
                raise ValueError("one frame cannot prove CFR")
            deltas = [right - left for left, right in zip(pts, pts[1:], strict=False)]
            if any(delta <= 0 for delta in deltas):
                raise ValueError("CFR requires positive presentation PTS deltas")
            reduce(math.gcd, deltas)  # Compute the measured tick quantum; drops may be multiples.
        def frame_key(frame: SourceFrameLocator) -> tuple[str, str, str, int]:
            return (
                frame.source_id,
                frame.timebase_id,
                frame.timebase_version,
                frame.presentation_index,
            )

        for seek in self.seeks:
            if seek.landed_frame is not None and not any(
                frame_key(seek.landed_frame) == frame_key(frame) for frame in self.frames
            ):
                raise ValueError("seek landed frame is outside this source manifest")
        return self

    def canonical_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=False)


def _percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = math.floor(position)
    upper = math.ceil(position)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def build_timing_evidence(
    *,
    timing_id: str,
    frames: list[SourceFrameLocator],
    frame_manifest_ref: ArtifactRef,
    method: TimingMethod,
    origin: Literal["independent_decoder", "current_attempt", "legacy_unverified"],
    fps_mode: Literal["cfr", "vfr", "unknown"] | None = None,
) -> SourceTimingEvidence:
    """Build timing from actual locators, never from container FPS or duration."""
    if not frames:
        raise ValueError("at least one source frame is required")
    first = frames[0]
    pts_frames = [frame for frame in frames if frame.pts_ticks is not None]
    pts = [int(frame.pts_ticks) for frame in pts_frames]
    intervals = [
        first.codec_time_base.seconds(right - left)
        for left, right in zip(pts, pts[1:], strict=False)
    ]
    positive = [value for value in intervals if value > 0]
    duplicates = any(right <= left for left, right in zip(pts, pts[1:], strict=False))
    decoded_count = sum(frame.decode_status == "decoded" for frame in frames)
    source_start = first.source_start_pts_ticks
    source_start_time = (
        first.codec_time_base.seconds(source_start) if source_start is not None else None
    )
    normalized_last = next(
        (frame.normalized_t_s for frame in reversed(frames) if frame.normalized_t_s is not None),
        None,
    )
    duration = (
        normalized_last + min(positive)
        if normalized_last is not None and positive else None
    )
    validity = "valid" if origin == "independent_decoder" and not duplicates else "unknown"
    if origin == "legacy_unverified":
        validity = "unknown"
    inferred_mode = fps_mode or ("vfr" if origin != "legacy_unverified" else "unknown")
    stats = FrameIntervalStats(
        min_s=min(positive) if positive else None,
        max_s=max(positive) if positive else None,
        mean_s=statistics.fmean(positive) if positive else None,
        p50_s=_percentile(positive, 0.5),
        p95_s=_percentile(positive, 0.95),
    )
    return SourceTimingEvidence(
        timing_id=timing_id,
        source_id=first.source_id,
        timebase_id=first.timebase_id,
        timebase_version=first.timebase_version,
        fps_mode=inferred_mode,
        first_pts_ticks=pts[0] if pts else None,
        last_pts_ticks=pts[-1] if pts else None,
        source_start_time_s=source_start_time,
        decoded_frame_count=decoded_count,
        measured_duration_s=duration,
        frame_interval_stats=stats,
        duplicate_or_nonmonotonic_pts=duplicates,
        frame_manifest_ref=frame_manifest_ref,
        method=method,
        validity=validity,
        origin=origin,
    )


def measure_seek(
    *,
    seek_measurement_id: str,
    requested_t_s: float,
    landed_frame: SourceFrameLocator,
    seek_mode: Literal["sequential", "accurate_seek", "keyframe_seek", "unknown"],
    tolerance_ref: str,
) -> SeekMeasurement:
    if landed_frame.normalized_t_s is None:
        raise ValueError("cannot measure seek against unknown normalized time")
    landed = landed_frame.model_copy(update={"seek_measurement_id": seek_measurement_id})
    error = landed.normalized_t_s - requested_t_s
    return SeekMeasurement(
        seek_measurement_id=seek_measurement_id,
        requested_t_s=requested_t_s,
        landed_frame=landed,
        seek_mode=seek_mode,
        signed_error_s=error,
        abs_error_s=abs(error),
        tolerance_ref=tolerance_ref,
        validity="valid",
        unknown_reason=None,
    )


def interpolate_verified_cfr(
    anchor: SourceFrameLocator,
    *,
    presentation_index: int,
    fps_num: int,
    fps_den: int,
    frame_artifact_ref: ArtifactRef,
    calibration_ref: str,
) -> SourceFrameLocator:
    """Interpolate only from a measured anchor using an explicit CFR calibration."""
    if anchor.clock_source not in {"decoded_pts", "packet_pts"}:
        raise ValueError("CFR interpolation requires a measured anchor")
    if anchor.pts_ticks is None or anchor.source_start_pts_ticks is None:
        raise ValueError("CFR anchor lacks PTS or source origin")
    if fps_num <= 0 or fps_den <= 0 or presentation_index == anchor.presentation_index:
        raise ValueError("invalid CFR rate or unchanged presentation index")
    ticks_per_frame = (
        Fraction(fps_den, fps_num) / anchor.codec_time_base.seconds_per_tick
    )
    delta = presentation_index - anchor.presentation_index
    tick_delta = ticks_per_frame * delta
    if tick_delta.denominator != 1:
        raise ValueError("CFR interpolation would create a fractional PTS tick")
    pts_ticks = anchor.pts_ticks + tick_delta.numerator
    normalized = anchor.codec_time_base.seconds(pts_ticks - anchor.source_start_pts_ticks)
    if normalized < 0:
        raise ValueError("interpolated frame precedes measured source origin")
    return SourceFrameLocator(
        source_id=anchor.source_id,
        stream_index=anchor.stream_index,
        timebase_id=anchor.timebase_id,
        timebase_version=anchor.timebase_version,
        presentation_index=presentation_index,
        decode_index=None,
        pts_ticks=pts_ticks,
        codec_time_base=anchor.codec_time_base,
        source_start_pts_ticks=anchor.source_start_pts_ticks,
        pts_time_s=anchor.codec_time_base.seconds(pts_ticks),
        normalized_t_s=normalized,
        frame_artifact_ref=frame_artifact_ref,
        decode_status="decoded",
        seek_measurement_id=None,
        clock_source="verified_cfr",
        calibration_ref=calibration_ref,
        estimated=True,
        estimation_reason=None,
        boundary_eligible=anchor.boundary_eligible,
    )


def legacy_unverified_frame(
    *,
    source_id: str,
    timebase_id: str,
    timebase_version: str,
    presentation_index: int,
    normalized_t_s: float | None,
    frame_artifact_ref: ArtifactRef | None,
    reason: SourceFrameReason,
) -> SourceFrameLocator:
    """Compatibility projection only; never eligible for precise boundaries or negatives."""
    return SourceFrameLocator(
        source_id=source_id,
        stream_index=0,
        timebase_id=timebase_id,
        timebase_version=timebase_version,
        presentation_index=presentation_index,
        decode_index=None,
        pts_ticks=None,
        codec_time_base=CodecTimeBase(numerator=1, denominator=1),
        source_start_pts_ticks=None,
        pts_time_s=None,
        normalized_t_s=normalized_t_s,
        frame_artifact_ref=frame_artifact_ref,
        decode_status="decoded" if frame_artifact_ref else "unavailable",
        seek_measurement_id=None,
        clock_source="synthesized_unverified",
        calibration_ref=None,
        estimated=True,
        estimation_reason=reason,
        boundary_eligible=False,
    )


def validate_manifest_dict(payload: dict[str, Any]) -> SourceFrameLocatorManifest:
    """Parse and fully validate an independent/current-attempt manifest."""
    return SourceFrameLocatorManifest.model_validate(payload)


__all__ = [
    "ArtifactRef",
    "CodecTimeBase",
    "FrameAcquisitionCounts",
    "FrameIntervalStats",
    "LocalizedText",
    "Reason",
    "SeekMeasurement",
    "SourceFrameLocator",
    "SourceFrameLocatorManifest",
    "SourceFrameReason",
    "SourceTimingEvidence",
    "TimingMethod",
    "build_timing_evidence",
    "interpolate_verified_cfr",
    "legacy_unverified_frame",
    "measure_seek",
    "validate_manifest_dict",
]
