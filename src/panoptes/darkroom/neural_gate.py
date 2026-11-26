"""059 T033: Neural darkroom Constitution III & GT/weights fail-closed gate."""
from __future__ import annotations

import os
from typing import Any

# Constitution Principle III: face restoration & biometric identification models are strictly prohibited
_FORBIDDEN_MODEL_TOKENS = (
    "face_restoration",
    "biometric_id",
    "biometric",
    "codeformer",
    "gfpgan",
    "arcface",
    "face_id",
    "facial_recognition",
)


def is_forbidden_biometric_model(model_name: str) -> bool:
    """Return True if ``model_name`` matches forbidden biometric/face-restoration classes."""
    tok = str(model_name or "").strip().lower()
    if not tok:
        return False
    return any(bad in tok for bad in _FORBIDDEN_MODEL_TOKENS)


def evaluate_neural_gate(
    *,
    darkroom_mode: str | None = None,
    model_family: str = "generic_sr",
    weights_available: bool = False,
    gt_passed: bool = False,
) -> dict[str, Any]:
    """Fail-closed policy check before any L_neural execution.

    - Any ``face_restoration`` / ``biometric_id`` model is rejected unconditionally;
    - ``darkroom_mode == 'off'`` refuses enhancement;
    - ``darkroom_mode == 'physical'`` refuses ``L_neural`` with ``neural_gt_gate_not_passed``;
    - Missing weights or ``gt_passed=False`` fail-closes to ``L_phys`` fallback.
    """
    mode = str(darkroom_mode or os.environ.get("PANOPTES_DARKROOM_MODE", "physical") or "physical").strip().lower()
    if mode not in {"off", "physical", "neural"}:
        mode = "physical"

    if is_forbidden_biometric_model(model_family):
        return {
            "allowed": False,
            "reason_code": "constitution_forbidden_biometric_model",
            "fallback": "reject",
            "mode": mode,
            "model_family": str(model_family),
            "gt_passed": False,
            "prohibited": True,
        }

    if mode == "off":
        return {
            "allowed": False,
            "reason_code": "darkroom_disabled",
            "fallback": "raw_native",
            "mode": mode,
            "model_family": str(model_family),
            "gt_passed": False,
            "prohibited": False,
        }

    if mode == "physical":
        return {
            "allowed": False,
            "reason_code": "neural_gt_gate_not_passed",
            "fallback": "l_phys",
            "mode": mode,
            "model_family": str(model_family),
            "gt_passed": bool(gt_passed),
            "prohibited": False,
        }

    if not weights_available:
        return {
            "allowed": False,
            "reason_code": "neural_weights_missing",
            "fallback": "l_phys",
            "mode": mode,
            "model_family": str(model_family),
            "gt_passed": bool(gt_passed),
            "prohibited": False,
        }

    if not gt_passed:
        return {
            "allowed": False,
            "reason_code": "neural_gt_gate_not_passed",
            "fallback": "l_phys",
            "mode": mode,
            "model_family": str(model_family),
            "gt_passed": False,
            "prohibited": False,
        }

    return {
        "allowed": True,
        "reason_code": None,
        "fallback": None,
        "mode": mode,
        "model_family": str(model_family),
        "gt_passed": True,
        "prohibited": False,
    }


__all__ = ["evaluate_neural_gate", "is_forbidden_biometric_model"]
