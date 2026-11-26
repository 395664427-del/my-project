"""059 T033: Physical Digital Darkroom (`L_phys`).

Two deterministic physical modes (non-hallucinating visual-aid outputs ONLY):
1. Fast short-circuit (`subpixel_parallax_px < 0.15` or single-frame): Lucky sharp-frame
   selection + gentle contrast CLAHE on Luma + mild unsharp masking (`<= 150ms`).
2. Multi-frame 2x MAP physical restoration (`subpixel_parallax_px >= 0.15` & burst >= 2):
   - 2x Lanczos upsampling of reference + aligned neighbors;
   - Sub-pixel alignment via phase correlation + affine ECC refinement (fallback to phase);
   - Huber IRLS robust weighted fusion enforcing a strict ``timeout_s=4.0`` wall deadline;
   - On timeout, falls back honestly to the sharpest native frame with ``darkroom_timeout``.
"""
from __future__ import annotations

import time
from typing import Any, Sequence

import cv2
import numpy as np

from .diagnose import DegradationProfile, diagnose_burst

_DEFAULT_TIMEOUT_S = 4.0
_PARALLAX_SHORT_CIRCUIT_PX = 0.15


def _sharpness_score(frame_bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY) if frame_bgr.ndim == 3 else frame_bgr
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _apply_clahe_unsharp(frame_bgr: np.ndarray, *, low_light_boost: float = 0.0) -> np.ndarray:
    img = np.asarray(frame_bgr, dtype=np.uint8)
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clip = 2.0 + min(2.0, max(0.0, float(low_light_boost)) * 1.5)
    clahe = cv2.createCLAHE(clipLimit=clip, tileGridSize=(8, 8))
    l_eq = clahe.apply(l_ch)
    merged = cv2.cvtColor(cv2.merge((l_eq, a_ch, b_ch)), cv2.COLOR_LAB2BGR)
    blur = cv2.GaussianBlur(merged, (0, 0), 1.0)
    sharpened = cv2.addWeighted(merged, 1.35, blur, -0.35, 0.0)
    return np.clip(sharpened, 0, 255).astype(np.uint8)


def _align_to_reference_2x(
    ref_gray_2x: np.ndarray,
    src_bgr_2x: np.ndarray,
    *,
    deadline: float,
) -> np.ndarray | None:
    if time.monotonic() >= deadline:
        return None
    h, w = ref_gray_2x.shape
    src_gray = cv2.cvtColor(src_bgr_2x, cv2.COLOR_BGR2GRAY)
    # Initial translation estimate via phase correlation on downsampled patches
    r_f = ref_gray_2x.astype(np.float32)
    s_f = src_gray.astype(np.float32)
    r_f -= float(np.mean(r_f))
    s_f -= float(np.mean(s_f))
    (dx, dy), resp = cv2.phaseCorrelate(r_f, s_f)
    if not (np.isfinite(dx) and np.isfinite(dy) and resp >= 0.05):
        dx, dy = 0.0, 0.0
    warp = np.array([[1.0, 0.0, float(dx)], [0.0, 1.0, float(dy)]], dtype=np.float32)
    if time.monotonic() < deadline and h >= 24 and w >= 24:
        try:
            criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 12, 1e-3)
            _, ecc_warp = cv2.findTransformECC(
                ref_gray_2x,
                src_gray,
                warp,
                cv2.MOTION_EUCLIDEAN,
                criteria,
            )
            if np.all(np.isfinite(ecc_warp)):
                warp = ecc_warp.astype(np.float32)
        except cv2.error:
            pass
    if time.monotonic() >= deadline:
        return None
    return cv2.warpAffine(
        src_bgr_2x,
        warp,
        (w, h),
        flags=cv2.INTER_LANCZOS4 | cv2.WARP_INVERSE_MAP,
        borderMode=cv2.BORDER_REPLICATE,
    )


def apply_physical_darkroom(
    frames_bgr: Sequence[np.ndarray],
    *,
    profile: DegradationProfile | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
) -> tuple[list[np.ndarray], dict[str, Any]]:
    """Run L_phys restoration returning enhanced visual-aid frames + structured metadata."""
    started = time.monotonic()
    budget_s = max(0.05, float(timeout_s))
    deadline = started + budget_s
    valid = [np.asarray(f, dtype=np.uint8) for f in frames_bgr if np.asarray(f).size > 0]
    if not valid:
        return [], {
            "method": "l_phys.empty",
            "evidence_role": "physical_visual_aid",
            "subpixel_parallax_px": 0.0,
            "short_circuit_lucky_clahe": False,
            "scale_factor": 1.0,
            "timed_out": False,
            "elapsed_ms": 0.0,
            "degradation_reason": "no_frames",
        }

    prof = profile or diagnose_burst(valid)
    sharpest_idx = max(range(len(valid)), key=lambda i: _sharpness_score(valid[i]))
    sharpest = valid[sharpest_idx]

    # Case 1: < 0.15px sub-pixel parallax or single frame -> fast Lucky + CLAHE short-circuit (<= 150ms)
    if float(prof.subpixel_parallax_px) < _PARALLAX_SHORT_CIRCUIT_PX or len(valid) < 2:
        enhanced = [_apply_clahe_unsharp(f, low_light_boost=prof.low_light_luma) for f in valid]
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
        return enhanced, {
            "method": "l_phys.lucky_clahe",
            "evidence_role": "physical_visual_aid",
            "subpixel_parallax_px": float(prof.subpixel_parallax_px),
            "short_circuit_lucky_clahe": True,
            "lucky_reference_index": sharpest_idx,
            "scale_factor": 1.0,
            "timed_out": False,
            "elapsed_ms": elapsed_ms,
            "degradation_reason": None,
            "diagnosis": prof.to_dict(),
        }

    # Case 2: >= 0.15px sub-pixel parallax -> 2x Lanczos + ECC alignment + Huber MAP fusion <= 4s
    ref_bgr = valid[sharpest_idx]
    h0, w0 = ref_bgr.shape[:2]
    max_scale = 2.0 if max(w0, h0) <= 640 else 1.5
    w2 = max(16, int(round(w0 * max_scale)))
    h2 = max(16, int(round(h0 * max_scale)))
    ref_2x = cv2.resize(ref_bgr, (w2, h2), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)
    ref_gray_2x = cv2.cvtColor(ref_2x.astype(np.uint8), cv2.COLOR_BGR2GRAY)

    aligned_stack: list[np.ndarray] = [ref_2x]
    timed_out = False
    for idx, frm in enumerate(valid):
        if idx == sharpest_idx:
            continue
        if time.monotonic() >= deadline:
            timed_out = True
            break
        up = cv2.resize(frm, (w2, h2), interpolation=cv2.INTER_LANCZOS4)
        warped = _align_to_reference_2x(ref_gray_2x, up, deadline=deadline)
        if warped is None:
            timed_out = True
            break
        aligned_stack.append(warped.astype(np.float32))

    if timed_out and len(aligned_stack) <= 1:
        elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
        return [sharpest.copy() for _ in valid], {
            "method": "l_phys.timeout_native_fallback",
            "evidence_role": "physical_visual_aid",
            "subpixel_parallax_px": float(prof.subpixel_parallax_px),
            "short_circuit_lucky_clahe": False,
            "lucky_reference_index": sharpest_idx,
            "scale_factor": 1.0,
            "timed_out": True,
            "elapsed_ms": elapsed_ms,
            "degradation_reason": "darkroom_timeout",
            "diagnosis": prof.to_dict(),
        }

    # Robust IRLS Huber fusion around reference frame (rejects ghosting/occlusion outliers)
    stack = np.stack(aligned_stack, axis=0)
    median_est = np.median(stack, axis=0)
    huber_delta = 18.0
    diff = np.abs(stack - median_est[None, ...])
    weights = np.where(diff <= huber_delta, 1.0, huber_delta / np.maximum(diff, 1e-4))
    fused = np.sum(stack * weights, axis=0) / np.maximum(np.sum(weights, axis=0), 1e-4)
    # Gentle edge-preserving unsharp + CLAHE on fused luminance
    fused_u8 = _apply_clahe_unsharp(np.clip(fused, 0, 255).astype(np.uint8), low_light_boost=prof.low_light_luma)
    out_frames = [fused_u8 if i == sharpest_idx else _apply_clahe_unsharp(cv2.resize(f, (w2, h2), interpolation=cv2.INTER_LANCZOS4), low_light_boost=prof.low_light_luma) for i, f in enumerate(valid)]
    elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
    return out_frames, {
        "method": "l_phys.map_sr",
        "evidence_role": "physical_visual_aid",
        "subpixel_parallax_px": float(prof.subpixel_parallax_px),
        "short_circuit_lucky_clahe": False,
        "lucky_reference_index": sharpest_idx,
        "aligned_frames": len(aligned_stack),
        "scale_factor": round(max_scale, 2),
        "timed_out": timed_out,
        "elapsed_ms": elapsed_ms,
        "degradation_reason": "darkroom_timeout_partial" if timed_out else None,
        "diagnosis": prof.to_dict(),
    }


__all__ = ["apply_physical_darkroom"]
