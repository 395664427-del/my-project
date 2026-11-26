"""Fail-closed L0 attestation gate for optional external visual calls."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any, Mapping

from .contracts import LocalizedReason


@dataclass(frozen=True)
class L0AttestationView:
    """Safe local-cost reference; contains no candidates or semantic L0 content."""

    attestation_sha256: str
    source_content_sha256: str
    duration_s: float
    frames_examined: int
    cpu_s: float
    wall_s: float
    model_calls: int
    control_ref: str


@dataclass(frozen=True)
class L0Decision:
    allowed: bool
    reasons: tuple[LocalizedReason, ...]
    attestation: L0AttestationView | None = None

    def require(self) -> L0AttestationView:
        if not self.allowed or self.attestation is None:
            codes = ", ".join(reason.reason_code for reason in self.reasons) or "l0_attestation_missing"
            raise L0BlockedError(codes, self.reasons)
        return self.attestation


class L0BlockedError(RuntimeError):
    def __init__(self, code: str, reasons: tuple[LocalizedReason, ...]) -> None:
        self.code = code
        self.reasons = reasons
        super().__init__(f"l0_blocked: {code}")


def _reason(code: str, zh: str, en: str) -> LocalizedReason:
    return LocalizedReason(reason_code=code, detail_zh=zh, detail_en=en)


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _intervals_cover(attestation: Mapping[str, Any], duration_s: float,
                     tolerance_s: float) -> tuple[bool, str | None]:
    raw = attestation.get("covered_intervals")
    if not isinstance(raw, (list, tuple)) or not raw:
        return False, "l0_intervals_missing"
    intervals: list[tuple[float, float]] = []
    for item in raw:
        if isinstance(item, Mapping):
            start, end = item.get("start_s"), item.get("end_s")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            start, end = item
        else:
            return False, "l0_interval_invalid"
        if not _finite_number(start) or not _finite_number(end):
            return False, "l0_interval_invalid"
        start_f, end_f = float(start), float(end)
        if start_f < -tolerance_s or end_f <= start_f or end_f > duration_s + tolerance_s:
            return False, "l0_interval_invalid"
        intervals.append((max(0.0, start_f), min(duration_s, end_f)))
    intervals.sort()
    cursor = 0.0
    for start, end in intervals:
        if start > cursor + tolerance_s:
            return False, "l0_coverage_gap"
        cursor = max(cursor, end)
    if abs(intervals[0][0]) > tolerance_s or cursor < duration_s - tolerance_s:
        return False, "l0_coverage_incomplete"
    return True, None


def validate_l0(attestation: Mapping[str, Any] | None, *,
                source_content_sha256: str, duration_s: float,
                tolerance_s: float = 1e-6) -> L0Decision:
    """Validate media binding, complete half-open coverage, control and local cost.

    A coverage ratio or a list of candidate events is not accepted as proof of
    full-duration L0 execution. Concrete covered intervals are required.
    """
    reasons: list[LocalizedReason] = []
    if not isinstance(attestation, Mapping):
        return L0Decision(False, (_reason(
            "l0_attestation_missing", "缺少零模型 L0 全时覆盖证明，禁止外部视觉调用。",
            "Zero-model L0 full-duration attestation is missing; external visual calling is blocked.",
        ),))
    if not _finite_number(duration_s) or duration_s <= 0:
        raise ValueError("duration_s must be a positive finite number")
    if tolerance_s < 0:
        raise ValueError("tolerance_s must be non-negative")

    if attestation.get("source_content_sha256") != source_content_sha256:
        reasons.append(_reason(
            "l0_media_mismatch", "L0 证明绑定的媒体内容哈希不匹配。",
            "The L0 attestation is bound to a different media content hash.",
        ))
    attested_duration = attestation.get("duration_s")
    if not _finite_number(attested_duration) or abs(float(attested_duration) - float(duration_s)) > tolerance_s:
        reasons.append(_reason(
            "l0_duration_mismatch", "L0 证明的媒体时长不一致。",
            "The L0 attestation duration does not match the media.",
        ))
    covered, coverage_code = _intervals_cover(attestation, float(duration_s), tolerance_s)
    if not covered:
        reasons.append(_reason(
            coverage_code or "l0_coverage_incomplete", "L0 没有覆盖 100% 视频时长。",
            "L0 did not cover 100% of the video duration.",
        ))
    model_calls = attestation.get("model_calls")
    if isinstance(model_calls, bool) or not isinstance(model_calls, int) or model_calls != 0:
        reasons.append(_reason(
            "l0_not_zero_model", "L0 证明必须明确记录零模型调用。",
            "L0 attestation must explicitly record zero model calls.",
        ))
    local_cost = attestation.get("local_cost")
    cpu_s = wall_s = None
    frames_examined = None
    if not isinstance(local_cost, Mapping):
        reasons.append(_reason(
            "l0_cost_missing", "缺少 L0 本地计算成本账本。",
            "The L0 local-compute cost ledger is missing.",
        ))
    else:
        cpu_s, wall_s = local_cost.get("cpu_s"), local_cost.get("wall_s")
        frames_examined = local_cost.get("frames_examined")
        if not _finite_number(cpu_s) or float(cpu_s) < 0 or not _finite_number(wall_s) or float(wall_s) < 0:
            reasons.append(_reason(
                "l0_cost_invalid", "L0 本地 CPU/墙钟成本无效或缺失。",
                "L0 local CPU/wall-clock cost is invalid or missing.",
            ))
        if isinstance(frames_examined, bool) or not isinstance(frames_examined, int) or frames_examined < 1:
            reasons.append(_reason(
                "l0_frames_missing", "L0 实际检查帧数无效或缺失。",
                "The actual L0 examined-frame count is invalid or missing.",
            ))
    control = attestation.get("control")
    control_ref = ""
    if not isinstance(control, Mapping) or control.get("valid") is not True:
        reasons.append(_reason(
            "l0_control_invalid", "L0 对照无效，不能据此放行外部视觉调用。",
            "The L0 control is invalid and cannot authorize an external visual call.",
        ))
    else:
        control_ref = str(control.get("ref") or "")
        if not control_ref:
            reasons.append(_reason(
                "l0_control_missing", "L0 对照缺少可追溯引用。",
                "The L0 control lacks a traceable reference.",
            ))
    if reasons:
        return L0Decision(False, tuple(reasons))

    canonical = json.dumps(attestation, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    view = L0AttestationView(
        attestation_sha256=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        source_content_sha256=source_content_sha256,
        duration_s=float(duration_s), frames_examined=int(frames_examined),
        cpu_s=float(cpu_s), wall_s=float(wall_s), model_calls=0,
        control_ref=control_ref,
    )
    return L0Decision(True, (), view)


def require_l0(attestation: Mapping[str, Any] | None, *,
               source_content_sha256: str, duration_s: float) -> L0AttestationView:
    return validate_l0(
        attestation, source_content_sha256=source_content_sha256, duration_s=duration_s,
    ).require()


__all__ = [
    "L0AttestationView", "L0BlockedError", "L0Decision", "require_l0", "validate_l0",
]
