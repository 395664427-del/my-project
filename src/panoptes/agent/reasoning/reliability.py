"""Expected-failure reporting; confidence is not silently treated as calibrated probability."""
from __future__ import annotations


def failure_envelope(*, coverage: dict, model_calls: list[dict], measurement_count: int = 0) -> dict:
    reasons = []
    if not coverage.get("negation_eligible", False):
        reasons.append("limited_negation_scope")
    if coverage.get("gaps"):
        reasons.append("unobserved_ranges")
    if any(call.get("status") in ("failed", "timed_out") for call in model_calls):
        reasons.append("model_failure")
    if not measurement_count:
        reasons.append("measurement_unverified")
    return {"expected_failure_modes": reasons,
            "confidence_calibrated": False,
            "safe_to_negate": not reasons and coverage.get("negation_eligible", False)}
