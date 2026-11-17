"""Source-frame PTS and per-attempt model-input/semantic-success attestation."""
from __future__ import annotations

from fractions import Fraction
import math
from typing import Any

from .common import RunnerError, canonical_sha256, require, valid_hex, valid_id


def _finite_number(value: Any) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(float(value)))


def _strict_indices(values: Any) -> bool:
    return (isinstance(values, list)
            and all(isinstance(item, int) and not isinstance(item, bool) and item >= 0 for item in values)
            and len(set(values)) == len(values))


def validate_frame_locator(frame: dict[str, Any], *, source_sha256: str,
                           timebase_version: str) -> list[str]:
    errors: list[str] = []
    if frame.get("source_sha256") != source_sha256 or not valid_hex(source_sha256):
        errors.append("SOURCE_SHA_MISMATCH")
    if frame.get("timebase_version") != timebase_version or not timebase_version:
        errors.append("TIMEBASE_VERSION_MISMATCH")
    index = frame.get("decode_index")
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        errors.append("DECODE_INDEX_INVALID")
    pts = frame.get("pts")
    if not _finite_number(pts):
        errors.append("REAL_PTS_REQUIRED")
    try:
        time_base = Fraction(str(frame.get("time_base")))
        if time_base <= 0:
            raise ValueError
    except (ValueError, ZeroDivisionError):
        errors.append("TIME_BASE_INVALID")
        time_base = Fraction(1, 1)
    for key in ("source_start_offset_s", "media_time_s"):
        if not _finite_number(frame.get(key)):
            errors.append(f"{key.upper()}_INVALID")
    if frame.get("decode_status") != "decoded":
        errors.append("DECODE_NOT_CONFIRMED")
    if frame.get("seek_status") != "verified":
        errors.append("SEEK_NOT_VERIFIED")
    if frame.get("clock_source") != "decoded_pts" or frame.get("estimated") is not False:
        errors.append("ESTIMATED_TIME_NOT_CERTIFIED")
    if not errors:
        expected = float(Fraction(str(pts)) * time_base - Fraction(str(frame["source_start_offset_s"])))
        if abs(float(frame["media_time_s"]) - expected) > 1e-6:
            errors.append("MEDIA_TIME_PTS_MISMATCH")
    return errors


def validate_attempt_attestation(attempt: dict[str, Any], *, source_sha256: str,
                                 timebase_version: str,
                                 model_input_frames_per_call: int | None = None) -> list[str]:
    errors: list[str] = []
    for key in ("call_id", "logical_call_id"):
        if not valid_id(attempt.get(key)):
            errors.append(f"{key.upper()}_INVALID")
    index = attempt.get("http_attempt_index")
    if not isinstance(index, int) or isinstance(index, bool) or index < 1:
        errors.append("HTTP_ATTEMPT_INDEX_INVALID")
    if not isinstance(attempt.get("compatibility"), bool):
        errors.append("COMPATIBILITY_FLAG_INVALID")
    if not isinstance(attempt.get("visual"), bool):
        errors.append("VISUAL_FLAG_INVALID")
    frames = attempt.get("decoded_frames")
    if not isinstance(frames, list):
        return errors + ["DECODED_FRAME_MANIFEST_MISSING"]
    decode_indices: list[int] = []
    for frame in frames:
        if not isinstance(frame, dict):
            errors.append("FRAME_LOCATOR_INVALID")
            continue
        errors.extend(validate_frame_locator(
            frame, source_sha256=source_sha256, timebase_version=timebase_version))
        decode_indices.append(frame.get("decode_index"))
    if len(set(decode_indices)) != len(decode_indices):
        errors.append("DUPLICATE_DECODE_INDEX")
    model_input = attempt.get("model_input_indices")
    semantic = attempt.get("semantic_success_indices")
    if not _strict_indices(model_input):
        errors.append("MODEL_INPUT_MANIFEST_INVALID")
        model_input = []
    if not _strict_indices(semantic):
        errors.append("SEMANTIC_SUCCESS_MANIFEST_INVALID")
        semantic = []
    if not set(model_input).issubset(set(decode_indices)):
        errors.append("MODEL_INPUT_NOT_DECODED")
    if not set(semantic).issubset(set(model_input)):
        errors.append("SEMANTIC_SUCCESS_NOT_MODEL_INPUT")
    if attempt.get("visual") is True and not model_input:
        errors.append("VISUAL_MODEL_INPUT_MISSING")
    if model_input_frames_per_call is not None and len(model_input) > model_input_frames_per_call:
        errors.append("MODEL_INPUT_FRAMES_PER_CALL_OVERSHOOT")
    return list(dict.fromkeys(errors))


class FrameAttestationLedger:
    def __init__(self, *, source_sha256: str, timebase_version: str,
                 model_input_frames_per_call: int | None = None) -> None:
        require(valid_hex(source_sha256) and bool(timebase_version),
                "FRAME_ATTESTATION_SOURCE_INVALID",
                "帧 attestation 需要媒体 SHA 与时基版本。",
                "Frame attestation requires a media SHA and timebase version.")
        self.source_sha256 = source_sha256
        self.timebase_version = timebase_version
        self.per_call_cap = model_input_frames_per_call
        self._attempts: dict[str, dict[str, Any]] = {}

    def add(self, attempt: dict[str, Any]) -> None:
        call_id = str(attempt.get("call_id") or "")
        require(call_id not in self._attempts, "ATTESTATION_CALL_DUPLICATE",
                "attestation call_id 不得重复或重写。",
                "An attestation call_id cannot be duplicated or rewritten.")
        errors = validate_attempt_attestation(
            attempt, source_sha256=self.source_sha256,
            timebase_version=self.timebase_version,
            model_input_frames_per_call=self.per_call_cap)
        index = attempt.get("http_attempt_index")
        retry_of = attempt.get("retry_of")
        if index == 1:
            if retry_of is not None:
                errors.append("FIRST_ATTEMPT_RETRY_LINK_INVALID")
        else:
            previous = self._attempts.get(str(retry_of or ""))
            if previous is None:
                errors.append("RETRY_PARENT_MISSING")
            else:
                if previous["logical_call_id"] != attempt.get("logical_call_id"):
                    errors.append("RETRY_LOGICAL_CALL_MISMATCH")
                if previous["http_attempt_index"] + 1 != index:
                    errors.append("RETRY_SEQUENCE_INVALID")
        if errors:
            raise RunnerError("FRAME_ATTESTATION_INVALID",
                              "帧/PTS/模型输入 attestation 无效：" + ",".join(errors),
                              "Frame/PTS/model-input attestation is invalid: " + ",".join(errors))
        self._attempts[call_id] = dict(attempt)

    def summary(self, *, required_logical_call_ids: set[str] | None = None) -> dict[str, Any]:
        attempts = list(self._attempts.values())
        actual_logical = {attempt["logical_call_id"] for attempt in attempts}
        missing = sorted((required_logical_call_ids or set()) - actual_logical)
        return {
            "complete": not missing,
            "missing_logical_call_ids": missing,
            "logical_calls": len(actual_logical),
            "http_attempts": len(attempts),
            "decoded_frames": sum(len(attempt["decoded_frames"]) for attempt in attempts),
            "model_input_frames_without_retry": sum(
                len(attempt["model_input_indices"]) for attempt in attempts
                if attempt["http_attempt_index"] == 1),
            "model_input_frames_with_retries": sum(
                len(attempt["model_input_indices"]) for attempt in attempts),
            "semantic_success_frames": sum(
                len(attempt["semantic_success_indices"]) for attempt in attempts),
            "compatibility_attempts": sum(attempt["compatibility"] is True for attempt in attempts),
            "attempts_sha256": canonical_sha256(attempts),
        }
