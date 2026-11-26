"""Paired honest costs and denominator helpers for external benchmarks."""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from panoptes.eval.investigation.outcomes import AttemptKey, reconcile_attempts, safe_ratio
from panoptes.eval.investigation.run import honest_cost


def our_cost(usage: Mapping[str, Any], **kwargs: Any) -> dict[str, Any]:
    return honest_cost(usage, **kwargs)


def external_cost(
    usage: Mapping[str, Any] | None,
    *,
    wall_s: float | None,
    not_comparable_dimensions: Iterable[str] = (),
) -> dict[str, Any]:
    """Normalize public provider usage without inventing internal costs."""
    public = dict(usage or {})
    public.setdefault("model_calls", 1)
    public["wall_s"] = wall_s
    unknown = set(public.pop("unknown_dimensions", ()))
    for name in ("input_tokens", "output_tokens", "cpu_s", "decoded_frames", "storage_bytes", "media_decode_s"):
        if public.get(name) is None:
            unknown.add(name)
    envelope = honest_cost(public, unknown_dimensions=unknown)
    envelope["not_comparable_dimensions"] = sorted(set(not_comparable_dimensions))
    if not public.get("input_tokens") and not public.get("output_tokens"):
        envelope["not_comparable_dimensions"] = sorted(set(envelope["not_comparable_dimensions"]) | {"provider_internal_tools"})
    return envelope


def paired_costs(our: Mapping[str, Any], external: Mapping[str, Any]) -> dict[str, Any]:
    return {"our_cost": our_cost(our), "external_cost": external}


def denominator_report(planned: Iterable[AttemptKey | Mapping[str, Any]], outcomes: Iterable[Any]):
    """Delegate denominator conservation to 043; never deduplicate failures."""
    return reconcile_attempts(planned, outcomes)


__all__ = ["denominator_report", "external_cost", "our_cost", "paired_costs", "safe_ratio"]
