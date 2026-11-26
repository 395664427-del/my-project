"""043 EvidenceUnit reuse with a strict seven-item generation fingerprint.

The V29 :mod:`panoptes.agent.loop.evidence_units` table remains the only evidence-
unit store.  This module adds the missing production gate: a ``match`` is reusable
only when question/window/method, acceptance policy, approval/withdrawal state and
all seven fingerprint items still match.  A match never invokes media or model
callbacks; every mismatch/stale path fully reacquires both.

Unknown acquisition cost is deliberately ``None`` rather than zero.  Only the
reuse path can claim the narrower fact "no new media/model computation".
"""
from __future__ import annotations

import copy
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from ...evidence import memory as memory_guard
from ..loop import evidence_units as unit_store
from ..loop import fingerprint as fingerprint_mod
from .budget import DIMENSIONS

FINGERPRINT_ITEMS: tuple[str, ...] = fingerprint_mod.FINGERPRINT_ITEMS
_STATUSES = frozenset({"match", "mismatch", "stale"})


def _fingerprint(value: Any) -> dict[str, Any]:
    """Use T091's single alias/canonicalization implementation."""
    return fingerprint_mod.canonical(value)


def canonical_fingerprint(value: Any, *, source_id: str | None = None) -> dict[str, Any]:
    """Return the schema shape and reject missing/unverifiable items.

    ``source_id`` is ownership metadata, not an eighth fingerprint item.  Index
    generation may be the explicit ``"none"`` only when no index exists; readiness
    labels such as ``ready``/``missing`` are never accepted as generations.
    """
    normalized = _fingerprint(value)
    if source_id is not None:
        normalized["source_id"] = str(source_id).strip()
    source = normalized.get("source_id")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("source_id is required")
    normalized["source_id"] = source.strip()
    unknown = fingerprint_mod.unknown_items(normalized)
    if unknown:
        raise ValueError(f"{unknown[0]} is required or unverifiable")
    return normalized


def fingerprint_changes(previous: Any, current: Any) -> tuple[str, ...]:
    """Compare the seven items through T091, including incomplete legacy values."""
    return fingerprint_mod.fingerprint_changes(previous, current)


def unknown_cost() -> dict[str, Any]:
    """Cost shape shared by BUILD/QUERY when a provider did not meter usage."""
    return {
        "status": "unknown",
        "usage": {dimension: None for dimension in DIMENSIONS},
        "unknown_dimensions": list(DIMENSIONS),
    }


def reuse_cost() -> dict[str, Any]:
    """Known-zero new media/model work; unrelated dimensions remain unknown."""
    known_zero = {"model_calls", "input_tokens", "output_tokens", "decoded_frames"}
    return {
        "status": "reuse_no_new_media_or_model",
        "usage": {
            dimension: (0 if dimension in known_zero else None)
            for dimension in DIMENSIONS
        },
        "unknown_dimensions": [
            dimension for dimension in DIMENSIONS if dimension not in known_zero
        ],
    }


@dataclass(frozen=True)
class ReuseDecision:
    status: str
    reason_code: str
    unit: Mapping[str, Any] | None = None
    changed_items: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.status not in _STATUSES:
            raise ValueError(f"unsupported reuse status: {self.status}")

    @property
    def reusable(self) -> bool:
        return self.status == "match"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason_code": self.reason_code,
            "unit": copy.deepcopy(self.unit),
            "changed_items": list(self.changed_items),
            "reusable": self.reusable,
        }


@dataclass(frozen=True)
class ReuseResult:
    status: str
    value: Any
    unit: Mapping[str, Any] | None = None
    reason_code: str = ""
    changed_items: tuple[str, ...] = ()
    media_recomputed: bool = False
    model_recomputed: bool = False
    cost_status: str = "reuse_no_new_media_or_model"
    unknown_cost: Mapping[str, Any] = field(default_factory=unknown_cost)

    def __post_init__(self) -> None:
        if self.status not in _STATUSES:
            raise ValueError(f"unsupported reuse status: {self.status}")

    @property
    def reused(self) -> bool:
        return self.status == "match"

    @property
    def decision(self) -> ReuseDecision:
        return ReuseDecision(self.status, self.reason_code, self.unit, self.changed_items)

    @classmethod
    def match(
        cls,
        *,
        unit: Mapping[str, Any],
        value: Any = None,
        reason_code: str = "fingerprint_match",
    ) -> ReuseResult:
        if value is None:
            value = copy.deepcopy(unit.get("answer"))
        return cls(
            status="match",
            reason_code=reason_code,
            unit=copy.deepcopy(unit),
            value=copy.deepcopy(value),
            media_recomputed=False,
            model_recomputed=False,
            cost_status="reuse_no_new_media_or_model",
            unknown_cost=reuse_cost(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.decision.to_dict(),
            "value": copy.deepcopy(self.value),
            "media_recomputed": self.media_recomputed,
            "model_recomputed": self.model_recomputed,
            "cost_status": self.cost_status,
            "unknown_cost": copy.deepcopy(dict(self.unknown_cost)),
        }


def evaluate_unit(
    unit: Mapping[str, Any] | None,
    current_fingerprint: Any,
    *,
    method: str | None = None,
    t_start: float | None = None,
    t_end: float | None = None,
    acceptance_policy_ref: str | None = None,
    withdrawn: Iterable[Any] = (),
) -> ReuseDecision:
    """Pure policy evaluation used by both the in-memory and V29 DB adapters."""
    if unit is None:
        return ReuseDecision("mismatch", "evidence_unit_missing")
    unit = copy.deepcopy(dict(unit))
    try:
        externally_withdrawn = memory_guard.record_is_withdrawn(
            unit, record_kind="evidence_unit", withdrawn=withdrawn
        ) if withdrawn else False
    except memory_guard.MemoryError:
        externally_withdrawn = True
    if (externally_withdrawn or unit.get("withdrawn")
            or (unit.get("provenance") or {}).get("withdrawn")):
        return ReuseDecision("stale", "evidence_unit_withdrawn", unit)
    approval = unit.get("approval_status", (unit.get("provenance") or {}).get("approval_status"))
    if approval != "approved":
        return ReuseDecision("stale", "memory_not_approved", unit)
    if acceptance_policy_ref is not None:
        accepted = unit.get("acceptance_policy_ref", (unit.get("provenance") or {}).get("acceptance_policy_ref"))
        if accepted != acceptance_policy_ref:
            return ReuseDecision("stale", "acceptance_policy_changed", unit)
    if method and str(unit.get("method") or "") != method:
        return ReuseDecision("mismatch", "method_mismatch", unit)
    if t_start is not None or t_end is not None:
        if t_start is None or t_end is None:
            return ReuseDecision("mismatch", "window_mismatch", unit)
        window = unit.get("window") or {}
        start = float(window.get("t_start", -1))
        end = float(window.get("t_end", -1))
        if (round(start, 3) != round(float(t_start), 3)
                or round(end, 3) != round(float(t_end), 3)):
            return ReuseDecision("mismatch", "window_mismatch", unit)
    status = str(unit.get("status") or "stale")
    validity = unit.get("validity") or {}
    if status != "match" or validity.get("valid") is False:
        return ReuseDecision("stale", "evidence_unit_stale", unit)
    unknown = tuple(dict.fromkeys((
        *fingerprint_mod.unknown_items(unit.get("fingerprint")),
        *fingerprint_mod.unknown_items(current_fingerprint),
    )))
    if unknown:
        return ReuseDecision("stale", "fingerprint_incomplete", unit, unknown)
    changed = fingerprint_changes(unit.get("fingerprint"), current_fingerprint)
    if changed:
        return ReuseDecision("stale", "fingerprint_changed", unit, changed)
    # A full current fingerprint is mandatory even if both dictionaries happen to
    # contain the same incomplete legacy values.
    try:
        canonical_fingerprint(current_fingerprint)
    except (TypeError, ValueError):
        return ReuseDecision("stale", "fingerprint_incomplete", unit, changed)
    return ReuseDecision("match", "fingerprint_match", unit)


def _reacquire(
    decision: ReuseDecision,
    current_fingerprint: Any,
    *,
    media: Callable[[], Any],
    model: Callable[[Any], Any],
) -> ReuseResult:
    del current_fingerprint  # The callbacks receive fresh scope through their closure.
    fresh_media = media()
    fresh_value = model(fresh_media)
    return ReuseResult(
        status=decision.status,
        reason_code=decision.reason_code,
        unit=decision.unit,
        changed_items=decision.changed_items,
        value=fresh_value,
        media_recomputed=True,
        model_recomputed=True,
        cost_status="reacquired_cost_unknown",
        unknown_cost=unknown_cost(),
    )


def reuse_or_recompute(
    unit: Mapping[str, Any] | None,
    current_fingerprint: Any,
    *,
    media: Callable[[], Any],
    model: Callable[[Any], Any],
    method: str | None = None,
    t_start: float | None = None,
    t_end: float | None = None,
    acceptance_policy_ref: str | None = None,
    withdrawn: Iterable[Any] = (),
) -> ReuseResult:
    """Short-circuit a true match; otherwise run media *and* model exactly once."""
    decision = evaluate_unit(
        unit,
        current_fingerprint,
        method=method,
        t_start=t_start,
        t_end=t_end,
        acceptance_policy_ref=acceptance_policy_ref,
        withdrawn=withdrawn,
    )
    if decision.reusable:
        assert decision.unit is not None
        return ReuseResult.match(unit=decision.unit, reason_code=decision.reason_code)
    return _reacquire(decision, current_fingerprint, media=media, model=model)


def resolve_evidence_unit(
    db: Any,
    *,
    tenant_id: str,
    user_id: str,
    video_id: str,
    question: str,
    fingerprint: Any,
    t_start: float | None = None,
    t_end: float | None = None,
    method: str = "",
    acceptance_policy_ref: str | None = None,
) -> ReuseDecision:
    """Lookup V29 with tenant+user scoping and the complete current fingerprint."""
    current = _fingerprint(fingerprint)
    hit = unit_store.lookup(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        video_id=video_id,
        question=question,
        t_start=t_start,
        t_end=t_end,
        method=method,
        fingerprint=current,
        acceptance_policy_ref=acceptance_policy_ref,
    )
    unit = None if hit is None else hit["unit"]
    if hit is not None and hit["status"] == "mismatch":
        return ReuseDecision("mismatch", str(hit.get("reason") or "scope_mismatch"), unit)
    return evaluate_unit(
        unit,
        current,
        method=method or None,
        t_start=t_start,
        t_end=t_end,
        acceptance_policy_ref=acceptance_policy_ref,
    )


def reuse_evidence_unit(
    *,
    db: Any,
    tenant_id: str,
    user_id: str,
    video_id: str,
    question: str,
    fingerprint: Any,
    media: Callable[[], Any],
    model: Callable[[Any], Any],
    t_start: float | None = None,
    t_end: float | None = None,
    method: str = "",
    acceptance_policy_ref: str | None = None,
) -> ReuseResult:
    """V29 production adapter; repeated hits perform zero media/model recomputation."""
    decision = resolve_evidence_unit(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        video_id=video_id,
        question=question,
        fingerprint=fingerprint,
        t_start=t_start,
        t_end=t_end,
        method=method,
        acceptance_policy_ref=acceptance_policy_ref,
    )
    if decision.reusable:
        assert decision.unit is not None
        return ReuseResult.match(unit=decision.unit, reason_code=decision.reason_code)
    return _reacquire(decision, fingerprint, media=media, model=model)


class EvidenceUnitReuse:
    """Small owner-scoped facade for callers that prefer an object API."""

    def __init__(self, db: Any, *, tenant_id: str, user_id: str) -> None:
        if not tenant_id or not user_id:
            raise ValueError("tenant_id and user_id are required")
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id

    def resolve(self, **kwargs: Any) -> ReuseDecision:
        return resolve_evidence_unit(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            **kwargs,
        )

    def reuse(self, **kwargs: Any) -> ReuseResult:
        return reuse_evidence_unit(
            db=self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            **kwargs,
        )


__all__ = [
    "FINGERPRINT_ITEMS",
    "EvidenceUnitReuse",
    "ReuseDecision",
    "ReuseResult",
    "canonical_fingerprint",
    "evaluate_unit",
    "fingerprint_changes",
    "resolve_evidence_unit",
    "reuse_evidence_unit",
    "reuse_or_recompute",
    "reuse_cost",
    "unknown_cost",
]
