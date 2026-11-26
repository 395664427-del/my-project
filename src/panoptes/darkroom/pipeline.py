"""059 US6 / T033: Digital Darkroom orchestration & paired RAW vs ENHANCED comparison cards."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
import os
from typing import Any, Callable, Sequence

import cv2
import numpy as np

from .diagnose import DegradationProfile, diagnose_burst
from .l_phys import apply_physical_darkroom
from .neural_gate import evaluate_neural_gate


@dataclass
class DarkroomResult:
    """Structured output preserving native truth frames alongside visual-aid cards."""

    ok: bool
    evidence_role: str
    method: str
    raw_frames_b64: list[str]
    enhanced_frames_b64: list[str]
    panel_frames_b64: list[str]
    subpixel_parallax_px: float
    short_circuit_lucky_clahe: bool
    scale_factor: float
    timed_out: bool
    degradation_reason: str | None
    gt_passed: bool
    forbidden_model_rejected: bool
    diagnosis: DegradationProfile
    meta: dict[str, Any] = field(default_factory=dict)


def _encode_jpg_b64(img: np.ndarray, *, quality: int = 86) -> str:
    arr = np.asarray(img, dtype=np.uint8)
    ok, buf = cv2.imencode(".jpg", arr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


def build_paired_comparison_panel(
    raw_bgr: np.ndarray,
    enhanced_bgr: np.ndarray,
    *,
    right_label: str = "ENHANCED (L_phys)",
) -> np.ndarray:
    """Create paired side-by-side ``LEFT: RAW NATIVE | RIGHT: ENHANCED`` visual-aid card."""
    raw = np.asarray(raw_bgr, dtype=np.uint8)
    enh = np.asarray(enhanced_bgr, dtype=np.uint8)
    if raw.ndim == 2:
        raw = cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
    if enh.ndim == 2:
        enh = cv2.cvtColor(enh, cv2.COLOR_GRAY2BGR)

    target_h = max(raw.shape[0], enh.shape[0], 96)
    target_w_left = max(96, int(round(raw.shape[1] * (target_h / max(1, raw.shape[0])))))
    target_w_right = max(96, int(round(enh.shape[1] * (target_h / max(1, enh.shape[0])))))
    left_resized = cv2.resize(raw, (target_w_left, target_h), interpolation=cv2.INTER_NEAREST)
    right_resized = cv2.resize(enh, (target_w_right, target_h), interpolation=cv2.INTER_LANCZOS4)

    banner_h = 22
    left_box = np.zeros((target_h + banner_h, target_w_left, 3), dtype=np.uint8)
    left_box[banner_h:, :, :] = left_resized
    cv2.putText(left_box, "RAW NATIVE", (6, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (180, 255, 180), 1, cv2.LINE_AA)

    right_box = np.zeros((target_h + banner_h, target_w_right, 3), dtype=np.uint8)
    right_box[banner_h:, :, :] = right_resized
    cv2.putText(right_box, str(right_label)[:26], (6, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (160, 210, 255), 1, cv2.LINE_AA)

    divider = np.full((target_h + banner_h, 3, 3), 230, dtype=np.uint8)
    return np.hstack([left_box, divider, right_box])


def enhance_roi_burst(
    frames_bgr: Sequence[np.ndarray],
    *,
    enhance: str = "physical",
    darkroom_mode: str | None = None,
    timeout_s: float = 4.0,
    neural_fn: Callable[[Sequence[np.ndarray]], list[np.ndarray]] | None = None,
    model_family: str = "generic_sr",
    weights_available: bool = False,
    gt_passed: bool = False,
    quality: int = 86,
) -> DarkroomResult:
    """Apply physical/conditional darkroom enhancement cleanly, keeping native raw frames primary."""
    req = str(enhance or "physical").strip().lower()
    if req not in {"none", "physical", "neural"}:
        req = "physical"
    raw_list = [np.asarray(f, dtype=np.uint8) for f in frames_bgr if np.asarray(f).size > 0]
    raw_b64 = [_encode_jpg_b64(f, quality=quality) for f in raw_list]
    prof = diagnose_burst(raw_list)
    mode = str(darkroom_mode or os.environ.get("PANOPTES_DARKROOM_MODE", "physical") or "physical").strip().lower()

    if req == "none" or mode == "off" or not raw_list:
        reason = "darkroom_disabled" if mode == "off" else None
        return DarkroomResult(
            ok=mode != "off" and bool(raw_list),
            evidence_role="native_observation",
            method="native_passthrough",
            raw_frames_b64=raw_b64,
            enhanced_frames_b64=[],
            panel_frames_b64=list(raw_b64),
            subpixel_parallax_px=float(prof.subpixel_parallax_px),
            short_circuit_lucky_clahe=False,
            scale_factor=1.0,
            timed_out=False,
            degradation_reason=reason,
            gt_passed=False,
            forbidden_model_rejected=False,
            diagnosis=prof,
            meta={
                "evidence_role": "native_observation",
                "method": "native_passthrough",
                "subpixel_parallax_px": float(prof.subpixel_parallax_px),
                "degradation_reason": reason,
            },
        )

    if req == "neural":
        gate = evaluate_neural_gate(
            darkroom_mode=mode,
            model_family=model_family,
            weights_available=weights_available,
            gt_passed=gt_passed,
        )
        if gate["prohibited"]:
            return DarkroomResult(
                ok=False,
                evidence_role="native_observation",
                method="rejected_forbidden_model",
                raw_frames_b64=raw_b64,
                enhanced_frames_b64=[],
                panel_frames_b64=list(raw_b64),
                subpixel_parallax_px=float(prof.subpixel_parallax_px),
                short_circuit_lucky_clahe=False,
                scale_factor=1.0,
                timed_out=False,
                degradation_reason=str(gate["reason_code"]),
                gt_passed=False,
                forbidden_model_rejected=True,
                diagnosis=prof,
                meta={
                    "evidence_role": "native_observation",
                    "method": "rejected_forbidden_model",
                    "degradation_reason": str(gate["reason_code"]),
                    "forbidden_model_rejected": True,
                    "subpixel_parallax_px": float(prof.subpixel_parallax_px),
                },
            )
        if gate["allowed"] and callable(neural_fn):
            enh_list = [np.asarray(f, dtype=np.uint8) for f in neural_fn(raw_list)]
            enh_b64 = [_encode_jpg_b64(f, quality=quality) for f in enh_list]
            panels = [
                _encode_jpg_b64(
                    build_paired_comparison_panel(r, e, right_label="ENHANCED (L_neural)"),
                    quality=quality,
                )
                for r, e in zip(raw_list, enh_list, strict=True)
            ]
            return DarkroomResult(
                ok=True,
                evidence_role="neural_visual_aid",
                method=f"l_neural.{model_family}",
                raw_frames_b64=raw_b64,
                enhanced_frames_b64=enh_b64,
                panel_frames_b64=panels,
                subpixel_parallax_px=float(prof.subpixel_parallax_px),
                short_circuit_lucky_clahe=False,
                scale_factor=2.0,
                timed_out=False,
                degradation_reason=None,
                gt_passed=True,
                forbidden_model_rejected=False,
                diagnosis=prof,
                meta={
                    "evidence_role": "neural_visual_aid",
                    "method": f"l_neural.{model_family}",
                    "subpixel_parallax_px": float(prof.subpixel_parallax_px),
                    "gt_passed": True,
                },
            )
        # Fail closed -> honest degradation to L_phys physical visual aid
        phys_frames, phys_meta = apply_physical_darkroom(raw_list, profile=prof, timeout_s=timeout_s)
        enh_b64 = [_encode_jpg_b64(f, quality=quality) for f in phys_frames]
        panels = [
            _encode_jpg_b64(
                build_paired_comparison_panel(r, e, right_label="ENHANCED (L_phys)"),
                quality=quality,
            )
            for r, e in zip(raw_list, phys_frames, strict=True)
        ]
        deg_reason = str(gate["reason_code"] or "neural_fallback_to_l_phys")
        phys_meta["degradation_reason"] = phys_meta.get("degradation_reason") or deg_reason
        return DarkroomResult(
            ok=True,
            evidence_role="physical_visual_aid",
            method=str(phys_meta.get("method") or "l_phys.lucky_clahe"),
            raw_frames_b64=raw_b64,
            enhanced_frames_b64=enh_b64,
            panel_frames_b64=panels,
            subpixel_parallax_px=float(phys_meta.get("subpixel_parallax_px") or 0.0),
            short_circuit_lucky_clahe=bool(phys_meta.get("short_circuit_lucky_clahe")),
            scale_factor=float(phys_meta.get("scale_factor") or 1.0),
            timed_out=bool(phys_meta.get("timed_out")),
            degradation_reason=phys_meta.get("degradation_reason"),
            gt_passed=False,
            forbidden_model_rejected=False,
            diagnosis=prof,
            meta=phys_meta,
        )

    # Physical path
    phys_frames, phys_meta = apply_physical_darkroom(raw_list, profile=prof, timeout_s=timeout_s)
    enh_b64 = [_encode_jpg_b64(f, quality=quality) for f in phys_frames]
    panels = [
        _encode_jpg_b64(
            build_paired_comparison_panel(r, e, right_label="ENHANCED (L_phys)"),
            quality=quality,
        )
        for r, e in zip(raw_list, phys_frames, strict=True)
    ]
    return DarkroomResult(
        ok=not bool(phys_meta.get("timed_out")) or bool(enh_b64),
        evidence_role="physical_visual_aid",
        method=str(phys_meta.get("method") or "l_phys"),
        raw_frames_b64=raw_b64,
        enhanced_frames_b64=enh_b64,
        panel_frames_b64=panels,
        subpixel_parallax_px=float(phys_meta.get("subpixel_parallax_px") or 0.0),
        short_circuit_lucky_clahe=bool(phys_meta.get("short_circuit_lucky_clahe")),
        scale_factor=float(phys_meta.get("scale_factor") or 1.0),
        timed_out=bool(phys_meta.get("timed_out")),
        degradation_reason=phys_meta.get("degradation_reason"),
        gt_passed=False,
        forbidden_model_rejected=False,
        diagnosis=prof,
        meta=phys_meta,
    )


__all__ = [
    "DarkroomResult",
    "build_paired_comparison_panel",
    "enhance_roi_burst",
]
