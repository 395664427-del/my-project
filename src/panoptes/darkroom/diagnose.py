"""059 T033: 6D degradation diagnosis & sub-pixel parallax probe for ROI crops."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Sequence

import cv2
import numpy as np


@dataclass(frozen=True)
class DegradationProfile:
    """Six-dimensional degradation summary + inter-frame parallax for an ROI burst."""

    blur_laplacian: float
    motion_blur_ratio: float
    noise_mad: float
    exposure_clip: float
    low_light_luma: float
    blockiness_8x8: float
    subpixel_parallax_px: float
    burst_count: int
    recommended_action: str  # lucky_clahe | map_sr | passthrough

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _to_gray_f32(frame: Any) -> np.ndarray | None:
    arr = np.asarray(frame)
    if arr.size == 0 or arr.ndim < 2:
        return None
    if arr.ndim == 3 and arr.shape[2] >= 3:
        gray = cv2.cvtColor(arr[:, :, :3].astype(np.uint8, copy=False), cv2.COLOR_BGR2GRAY)
    elif arr.ndim == 3:
        gray = arr[:, :, 0].astype(np.uint8, copy=False)
    else:
        gray = arr.astype(np.uint8, copy=False)
    return gray.astype(np.float32)


def _frame_degradation_metrics(gray: np.ndarray) -> dict[str, float]:
    lap = float(cv2.Laplacian(gray, cv2.CV_32F).var()) if gray.size >= 16 else 0.0
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    sx = float(np.mean(np.abs(gx))) + 1e-6
    sy = float(np.mean(np.abs(gy))) + 1e-6
    motion_aniso = max(sx / sy, sy / sx)

    # High-pass residual MAD estimates Gaussian/compression noise
    blurred = cv2.GaussianBlur(gray, (3, 3), 0.8)
    resid = np.abs(gray - blurred)
    med_res = float(np.median(resid))
    noise_mad = max(0.0, 1.4826 * med_res)

    clip_hi = float((gray >= 250.0).mean())
    clip_lo = float((gray <= 5.0).mean())
    exposure_clip = min(1.0, clip_hi + clip_lo)
    low_light_luma = round(max(0.0, 1.0 - float(np.mean(gray)) / 128.0), 4)

    # 8x8 block boundary discontinuities vs inner-block differences (JPEG/H.264 macroblock artifacts)
    h, w = gray.shape
    blockiness = 0.0
    if h >= 16 and w >= 16:
        b_cols = np.abs(gray[:, 8::8] - gray[:, 7:-1:8])
        i_cols = np.abs(gray[:, 1:-1] - gray[:, :-2])
        b_mean = float(np.mean(b_cols)) if b_cols.size else 0.0
        i_mean = float(np.mean(i_cols)) if i_cols.size else 1.0
        blockiness = round(max(0.0, min(1.0, (b_mean - i_mean) / max(4.0, i_mean))), 4)

    return {
        "blur_laplacian": round(lap, 3),
        "motion_blur_ratio": round(motion_aniso, 4),
        "noise_mad": round(noise_mad, 4),
        "exposure_clip": round(exposure_clip, 4),
        "low_light_luma": low_light_luma,
        "blockiness_8x8": blockiness,
    }


def estimate_subpixel_parallax(frames_bgr: Sequence[Any]) -> float:
    """Measure median sub-pixel shift across burst using Hann-windowed phase correlation."""
    grays = [g for f in frames_bgr if (g := _to_gray_f32(f)) is not None]
    if len(grays) < 2:
        return 0.0
    ref = grays[0]
    h, w = ref.shape
    if h < 12 or w < 12:
        return 0.0
    hann = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
    ref_z = (ref - float(np.mean(ref))) * hann
    if float(np.std(ref_z)) < 0.5:
        return 0.0
    shifts: list[float] = []
    for cand in grays[1:]:
        if cand.shape != ref.shape:
            cand_r = cv2.resize(cand, (w, h), interpolation=cv2.INTER_AREA)
        else:
            cand_r = cand
        c_z = (cand_r - float(np.mean(cand_r))) * hann
        if float(np.std(c_z)) < 0.5:
            continue
        (dx, dy), resp = cv2.phaseCorrelate(ref_z, c_z)
        if math.isfinite(dx) and math.isfinite(dy) and math.isfinite(resp) and resp >= 0.15:
            shifts.append(math.hypot(float(dx), float(dy)))
    if not shifts:
        return 0.0
    shifts.sort()
    return round(float(shifts[len(shifts) // 2]), 4)


def diagnose_burst(frames_bgr: Sequence[Any]) -> DegradationProfile:
    """Diagnose 6D image degradations + sub-pixel parallax across an ROI crop burst."""
    if not frames_bgr:
        return DegradationProfile(
            blur_laplacian=0.0,
            motion_blur_ratio=1.0,
            noise_mad=0.0,
            exposure_clip=0.0,
            low_light_luma=0.0,
            blockiness_8x8=0.0,
            subpixel_parallax_px=0.0,
            burst_count=0,
            recommended_action="passthrough",
        )
    grays = [g for f in frames_bgr if (g := _to_gray_f32(f)) is not None]
    if not grays:
        return DegradationProfile(
            blur_laplacian=0.0,
            motion_blur_ratio=1.0,
            noise_mad=0.0,
            exposure_clip=0.0,
            low_light_luma=0.0,
            blockiness_8x8=0.0,
            subpixel_parallax_px=0.0,
            burst_count=len(frames_bgr),
            recommended_action="passthrough",
        )
    metrics_list = [_frame_degradation_metrics(g) for g in grays]
    n = float(len(metrics_list))
    avg = {
        k: sum(float(m[k]) for m in metrics_list) / n
        for k in metrics_list[0]
    }
    parallax = estimate_subpixel_parallax(frames_bgr)
    action = "lucky_clahe" if (parallax < 0.15 or len(grays) < 2) else "map_sr"
    return DegradationProfile(
        blur_laplacian=round(avg["blur_laplacian"], 3),
        motion_blur_ratio=round(avg["motion_blur_ratio"], 4),
        noise_mad=round(avg["noise_mad"], 4),
        exposure_clip=round(avg["exposure_clip"], 4),
        low_light_luma=round(avg["low_light_luma"], 4),
        blockiness_8x8=round(avg["blockiness_8x8"], 4),
        subpixel_parallax_px=parallax,
        burst_count=len(grays),
        recommended_action=action,
    )


__all__ = ["DegradationProfile", "diagnose_burst", "estimate_subpixel_parallax"]
