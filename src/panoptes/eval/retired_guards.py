"""043 T173: fail-closed zero-call guards and denominator preservation for legacy evaluators."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def count_model_calls(rows: Sequence[Mapping[str, Any]]) -> int:
    """Count total real model calls across evaluation result rows."""
    total = 0
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        for key in ("calls", "model_calls", "gateway_calls"):
            value = row.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                total += max(0, int(value))
                break
    return total


def normalize_evaluator_status(
    *,
    model_calls: int,
    retired: bool = False,
    requested_mode: str = "measured",
) -> str:
    """Enforce zero-call and retirement gates across evaluators.

    Any evaluator with ``model_calls == 0`` MUST NOT report ``measured`` or
    ``passed``; it MUST report ``blocked(no_model_call)`` (or ``retired`` when
    a retired legacy executor is invoked without opting into migration).
    """
    if retired:
        return "retired"
    if requested_mode == "dry_run":
        return "dry_run"
    if int(model_calls or 0) <= 0:
        return "blocked(no_model_call)"
    return "measured"


def unverified_metrics(
    keys: Sequence[str],
    *,
    cases_total: int,
    errors: int = 0,
    model_calls: int = 0,
) -> dict[str, Any]:
    """Return unverified placeholders while preserving the full denominator count."""
    payload: dict[str, Any] = {
        "cases": max(0, int(cases_total)),
        "errors_in_denominator": max(0, int(errors)),
        "model_calls": max(0, int(model_calls)),
    }
    for key in keys:
        payload[str(key)] = "unverified"
    return payload
