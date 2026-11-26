"""059 US6 / T033: Digital Darkroom — physical & GT-gated visual aid enhancement.

Strict Constitutional Guardrails (Constitution III / VII / VIII):
- Produces **visual-aid reading cards** (`physical_visual_aid` / `neural_visual_aid`),
  NEVER truth frames and NEVER allowed into physical geometry measurement, masks, or Re-ID;
- Always pairs ``RAW NATIVE | ENHANCED`` side-by-side and preserves native ``raw_frames``
  as the mandatory anchor for independent verification (`verify.py`);
- Physical darkroom short-circuits ``< 0.15 px`` sub-pixel parallax bursts into fast
  Lucky + CLAHE (<=150ms) and respects a hard 4s budget before degrading honestly;
- Neural darkroom forbids ``face_restoration`` / ``biometric_id`` models unconditionally
  and fail-closes when weights are absent or GT gate has not passed.
"""
from .diagnose import DegradationProfile, diagnose_burst, estimate_subpixel_parallax
from .l_phys import apply_physical_darkroom
from .neural_gate import evaluate_neural_gate, is_forbidden_biometric_model
from .pipeline import DarkroomResult, build_paired_comparison_panel, enhance_roi_burst

__all__ = [
    "DarkroomResult",
    "DegradationProfile",
    "apply_physical_darkroom",
    "build_paired_comparison_panel",
    "diagnose_burst",
    "enhance_roi_burst",
    "estimate_subpixel_parallax",
    "evaluate_neural_gate",
    "is_forbidden_biometric_model",
]
