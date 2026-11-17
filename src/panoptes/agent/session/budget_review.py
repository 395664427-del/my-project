"""043 T111 review-cost attribution over the single T016 BudgetLedger.

This module is a *reporting adapter*, not another cost ledger.  Actual usage is
read only from T016 entries projected from 041 terminal invocation events.  The
small amount of extra data supplied here is attribution metadata: which target
Claim and actual review inputs caused which already-recorded cost entries.

A reviewer VLM call therefore cannot inherit the producer's whole-video cost.
Its direct/indirect model entries must be explicitly linked to a target Claim,
actual input manifests/evidence, and a reviewer version.  Pixel/audio/artifact
and human reads use the same rule.  Failed, cancelled and late reviews remain
chargeable; unknown usage stays ``None`` and makes the affected ratio unknown.
"""
from __future__ import annotations

import copy
import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from .budget import DIMENSIONS, BudgetLedger

ATTRIBUTION_TARGET = 0.95
ReviewOperation = Literal[
    "direct_vlm",
    "indirect_vlm",
    "pixel_read",
    "audio_read",
    "raw_artifact_read",
    "human_review",
    "investigation",
]
ReviewStatus = Literal["succeeded", "failed", "cancelled", "late_rejected"]
REVIEW_OPERATIONS = frozenset({
    "direct_vlm",
    "indirect_vlm",
    "pixel_read",
    "audio_read",
    "raw_artifact_read",
    "human_review",
    "investigation",
})
REVIEW_STATUSES = frozenset({"succeeded", "failed", "cancelled", "late_rejected"})
_FAILED_STATUSES = frozenset({"failed", "cancelled", "late_rejected"})
_NON_MODEL_OPERATIONS = frozenset({"pixel_read", "audio_read", "raw_artifact_read", "human_review"})
_MODEL_KIND = {"direct_vlm": "direct_model", "indirect_vlm": "indirect_model"}


class ReviewCostError(ValueError):
    """A fail-closed review-cost attribution error with a stable reason code."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _strings(values: Iterable[str], *, field: str) -> tuple[str, ...]:
    if isinstance(values, (str, bytes)):
        raise ReviewCostError(f"invalid_{field}")
    result = tuple(values)
    if any(not isinstance(item, str) or not item for item in result):
        raise ReviewCostError(f"invalid_{field}")
    if len(set(result)) != len(result):
        raise ReviewCostError(f"duplicate_{field}")
    return result


def _window(value: Mapping[str, Any], *, field: str) -> None:
    try:
        start = float(value["t_start"])
        end = float(value["t_end"])
    except (KeyError, TypeError, ValueError):
        raise ReviewCostError(f"invalid_{field}") from None
    if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
        raise ReviewCostError(f"invalid_{field}")
    if not value.get("timebase_id") or not value.get("timebase_version"):
        raise ReviewCostError(f"invalid_{field}")


def _inside(actual: Mapping[str, Any], claimed: Mapping[str, Any]) -> bool:
    try:
        return (
            actual.get("timebase_id") == claimed.get("timebase_id")
            and actual.get("timebase_version") == claimed.get("timebase_version")
            and float(actual["t_start"]) >= float(claimed["t_start"]) - 1e-9
            and float(actual["t_end"]) <= float(claimed["t_end"]) + 1e-9
        )
    except (KeyError, TypeError, ValueError):
        return False


@dataclass(frozen=True)
class ClaimReviewScope:
    """Claim identity plus evidence of the actual inputs used by a reviewer.

    ``actual_evidence_ids`` must be a subset of the Claim's evidence.  Whenever
    windows are supplied, each actual window must fit inside a claimed window on
    the same timebase.  Input manifests may refer to request/model-input bundles,
    so even a failed VLM call can prove its intended *actual* scope without
    pretending that an Observation was produced.
    """

    claim_id: str
    claim_revision: int
    claim_evidence_ids: tuple[str, ...] = ()
    actual_evidence_ids: tuple[str, ...] = ()
    actual_input_manifest_refs: tuple[str, ...] = ()
    claim_windows: tuple[Mapping[str, Any], ...] = ()
    actual_windows: tuple[Mapping[str, Any], ...] = ()
    actual_modalities: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.claim_id, str) or not self.claim_id:
            raise ReviewCostError("claim_identity_required")
        if isinstance(self.claim_revision, bool) or not isinstance(self.claim_revision, int) \
                or self.claim_revision < 1:
            raise ReviewCostError("invalid_claim_revision")
        for field in (
            "claim_evidence_ids",
            "actual_evidence_ids",
            "actual_input_manifest_refs",
            "actual_modalities",
        ):
            object.__setattr__(self, field, _strings(getattr(self, field), field=field))
        if not set(self.actual_evidence_ids).issubset(set(self.claim_evidence_ids)):
            raise ReviewCostError("review_evidence_outside_claim")
        if not self.claim_evidence_ids and not self.actual_input_manifest_refs:
            raise ReviewCostError("claim_scope_required")
        for field in ("claim_windows", "actual_windows"):
            windows = tuple(getattr(self, field))
            if any(not isinstance(item, Mapping) for item in windows):
                raise ReviewCostError(f"invalid_{field}")
            for value in windows:
                _window(value, field=field)
            object.__setattr__(self, field, tuple(copy.deepcopy(windows)))
        if self.actual_windows and not self.claim_windows:
            raise ReviewCostError("review_window_outside_claim")
        if any(not any(_inside(actual, claimed) for claimed in self.claim_windows)
               for actual in self.actual_windows):
            raise ReviewCostError("review_window_outside_claim")

    @classmethod
    def from_value(cls, value: ClaimReviewScope | Mapping[str, Any]) -> ClaimReviewScope:
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise ReviewCostError("claim_scope_required")
        try:
            return cls(**dict(value))
        except TypeError:
            raise ReviewCostError("invalid_claim_scope") from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "claim_revision": self.claim_revision,
            "claim_evidence_ids": list(self.claim_evidence_ids),
            "actual_evidence_ids": list(self.actual_evidence_ids),
            "actual_input_manifest_refs": list(self.actual_input_manifest_refs),
            "claim_windows": copy.deepcopy(list(self.claim_windows)),
            "actual_windows": copy.deepcopy(list(self.actual_windows)),
            "actual_modalities": list(self.actual_modalities),
        }


@dataclass(frozen=True)
class ReviewCostAttribution:
    """Link existing T016 entries to one Claim-scoped actual review operation."""

    invocation_id: str
    operation: ReviewOperation
    scope: ClaimReviewScope | Mapping[str, Any]
    cost_entry_ids: tuple[str, ...]
    reviewer_id: str
    reviewer_version: str
    status: ReviewStatus = "succeeded"
    parent_invocation_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.invocation_id, str) or not self.invocation_id.startswith("call_"):
            raise ReviewCostError("invalid_invocation_id")
        if self.operation not in REVIEW_OPERATIONS:
            raise ReviewCostError("invalid_review_operation")
        object.__setattr__(self, "scope", ClaimReviewScope.from_value(self.scope))
        object.__setattr__(self, "cost_entry_ids", _strings(self.cost_entry_ids, field="cost_entry_ids"))
        if not self.cost_entry_ids:
            raise ReviewCostError("review_cost_entries_required")
        if not isinstance(self.reviewer_id, str) or not self.reviewer_id:
            raise ReviewCostError("reviewer_identity_required")
        if not isinstance(self.reviewer_version, str) or not self.reviewer_version:
            raise ReviewCostError("reviewer_version_required")
        if self.status not in REVIEW_STATUSES:
            raise ReviewCostError("invalid_review_status")
        if self.parent_invocation_id is not None and (
            not isinstance(self.parent_invocation_id, str)
            or not self.parent_invocation_id.startswith("call_")
        ):
            raise ReviewCostError("invalid_parent_invocation_id")
        if self.operation == "indirect_vlm" and self.parent_invocation_id is None:
            raise ReviewCostError("indirect_review_parent_required")

    @classmethod
    def from_value(
        cls,
        value: ReviewCostAttribution | Mapping[str, Any],
    ) -> ReviewCostAttribution:
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise ReviewCostError("invalid_review_attribution")
        try:
            return cls(**dict(value))
        except TypeError:
            raise ReviewCostError("invalid_review_attribution") from None

    def to_dict(self) -> dict[str, Any]:
        return {
            "invocation_id": self.invocation_id,
            "operation": self.operation,
            "scope": self.scope.to_dict(),
            "cost_entry_ids": list(self.cost_entry_ids),
            "reviewer_id": self.reviewer_id,
            "reviewer_version": self.reviewer_version,
            "status": self.status,
            "parent_invocation_id": self.parent_invocation_id,
        }


def _usage(entries: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    rows = list(entries)
    values: dict[str, int | float | None] = {}
    for dimension in DIMENSIONS:
        if not rows:
            values[dimension] = 0
            continue
        total: int | float | None = None
        for entry in rows:
            value = entry["usage"][dimension]
            if value is None or dimension in entry["unknown_dimensions"]:
                total = None
                break
            total = value if total is None else total + value
        values[dimension] = total
    return {
        "usage": values,
        "unknown_dimensions": [dimension for dimension in DIMENSIONS if values[dimension] is None],
        "entry_count": len(rows),
    }


def _terminal_event_facts(events: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for event in events:
        invocation_id = event.get("invocation_id")
        payload = event.get("payload")
        if not isinstance(invocation_id, str) or not isinstance(payload, Mapping):
            continue
        if event.get("event_type") == "finished" and payload.get("scope") == "invocation":
            result[invocation_id] = {
                "status": payload.get("status"),
                "parent_invocation_id": event.get("parent_invocation_id"),
                "event_id": event.get("event_id"),
            }
        elif event.get("event_type") == "rejected" and payload.get("rejection_kind") == "late_result":
            result[invocation_id] = {
                "status": "late_rejected",
                "parent_invocation_id": event.get("parent_invocation_id"),
                "event_id": event.get("event_id"),
            }
    return result


def _validate_attributions(
    entries: list[dict[str, Any]],
    attributions: Iterable[ReviewCostAttribution | Mapping[str, Any]],
    events: Iterable[Mapping[str, Any]],
) -> tuple[list[ReviewCostAttribution], dict[str, ReviewCostAttribution], list[str]]:
    by_entry = {entry["entry_id"]: entry for entry in entries}
    rows = [ReviewCostAttribution.from_value(value) for value in attributions]
    linked: dict[str, ReviewCostAttribution] = {}
    facts = _terminal_event_facts(events)
    unknown_model_versions: list[str] = []
    for row in rows:
        model_entries = 0
        for entry_id in row.cost_entry_ids:
            if entry_id in linked:
                raise ReviewCostError("shared_review_cost_requires_entry_allocation")
            entry = by_entry.get(entry_id)
            if entry is None:
                raise ReviewCostError("review_cost_entry_not_found")
            if entry["tool_invocation_id"] != row.invocation_id:
                raise ReviewCostError("review_invocation_mismatch")
            expected_kind = _MODEL_KIND.get(row.operation)
            if expected_kind is not None and entry["kind"] in {"direct_model", "indirect_model"} \
                    and entry["kind"] != expected_kind:
                raise ReviewCostError("review_operation_model_kind_mismatch")
            if expected_kind is not None and entry["kind"] == expected_kind:
                model_entries += 1
                if entry["prompt_version"] is None:
                    unknown_model_versions.append(entry_id)
                elif entry["prompt_version"] != row.reviewer_version:
                    raise ReviewCostError("reviewer_version_mismatch")
            if row.operation in _NON_MODEL_OPERATIONS and entry["kind"] in {"direct_model", "indirect_model"}:
                raise ReviewCostError("review_operation_model_kind_mismatch")
            linked[entry_id] = row
        if row.operation in _MODEL_KIND and model_entries == 0:
            raise ReviewCostError("reviewer_model_entry_required")
        fact = facts.get(row.invocation_id)
        if fact is not None:
            if fact["status"] != row.status:
                raise ReviewCostError("review_status_mismatch")
            if fact["parent_invocation_id"] != row.parent_invocation_id:
                raise ReviewCostError("review_parent_mismatch")
        elif row.status == "late_rejected":
            raise ReviewCostError("late_review_trace_required")
        if row.operation == "direct_vlm" or row.operation == "indirect_vlm":
            scope = row.scope
            if not scope.actual_input_manifest_refs and not scope.actual_evidence_ids:
                raise ReviewCostError("actual_reviewer_input_scope_required")
        if row.operation == "audio_read" and not set(row.scope.actual_modalities).intersection({"audio", "asr"}):
            raise ReviewCostError("actual_audio_scope_required")
        if row.operation == "pixel_read" and not set(row.scope.actual_modalities).intersection({"visual", "ocr"}):
            raise ReviewCostError("actual_pixel_scope_required")
    return rows, linked, list(dict.fromkeys(unknown_model_versions))


def _dimension_report(
    investigation: Mapping[str, Any],
    attributed: Mapping[str, Any],
    target: float,
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for dimension in DIMENSIONS:
        total = investigation["usage"][dimension]
        linked = attributed["usage"][dimension]
        unknown = total is None or linked is None
        ratio = None if unknown or not total else linked / total
        result[dimension] = {
            "total": total,
            "attributed": linked,
            "attribution_rate": ratio,
            "unit_dimension_unknown": unknown,
            "meets_target": None if ratio is None else ratio >= target,
        }
    return result


def build_review_cost_proof(
    ledger: BudgetLedger,
    attributions: Iterable[ReviewCostAttribution | Mapping[str, Any]] = (),
    *,
    trace_events: Iterable[Mapping[str, Any]] = (),
    target: float = ATTRIBUTION_TARGET,
) -> dict[str, Any]:
    """Build an SC-019 proof from an already projected T016 ledger.

    The ledger is not mutated.  ``trace_events`` is optional provenance used to
    cross-check terminal status/parent links; it is never treated as another
    source of numeric usage.  Attribution ratios are calculated independently
    for every real unit, and the conservative overall rate is their minimum.
    Zero-total and unknown dimensions have ``null`` ratios, never 0 or 1.
    """

    if isinstance(target, bool) or not isinstance(target, (int, float)) \
            or not math.isfinite(float(target)) or not 0 < float(target) <= 1:
        raise ReviewCostError("invalid_attribution_target")
    target = float(target)
    entries = ledger.entries
    rows, linked, unknown_model_versions = _validate_attributions(entries, attributions, trace_events)
    linked_ids = set(linked)
    attributed_entries = [entry for entry in entries if entry["entry_id"] in linked_ids]
    review_entries = [
        entry for entry in attributed_entries
        if linked[entry["entry_id"]].operation != "investigation"
    ]
    failed_entries = [
        entry for entry in review_entries
        if linked[entry["entry_id"]].status in _FAILED_STATUSES
    ]
    investigation = _usage(entries)
    attributed = _usage(attributed_entries)
    dimensions = _dimension_report(investigation, attributed, target)
    positive_rates = [row["attribution_rate"] for row in dimensions.values()
                      if row["attribution_rate"] is not None]
    below_target = any(row["meets_target"] is False for row in dimensions.values())
    has_unknown = any(row["unit_dimension_unknown"] for row in dimensions.values())
    no_measurable_usage = not any(
        isinstance(value, (int, float)) and value > 0 for value in investigation["usage"].values()
    )
    overall_rate = None if has_unknown or not positive_rates else min(positive_rates)
    if below_target:
        meets_target: bool | None = False
        status = "below_target"
    elif has_unknown or no_measurable_usage:
        meets_target = None
        status = "unknown"
    else:
        meets_target = all(row["meets_target"] is not False for row in dimensions.values())
        status = "passed" if meets_target else "below_target"

    direct_entries = [entry for entry in review_entries if linked[entry["entry_id"]].operation == "direct_vlm"]
    indirect_entries = [entry for entry in review_entries if linked[entry["entry_id"]].operation == "indirect_vlm"]
    by_kind = {
        kind: _usage([entry for entry in review_entries if entry["kind"] == kind])
        for kind in sorted({entry["kind"] for entry in review_entries})
    }
    by_operation = {
        operation: _usage([
            entry for entry in review_entries
            if linked[entry["entry_id"]].operation == operation
        ])
        for operation in sorted({row.operation for row in rows if row.operation != "investigation"})
    }
    # T016 already rejects unknown/null mismatches.  This counter is therefore a
    # proof of the input invariant, not a second interpretation of missing usage.
    unknown_as_zero = sum(
        1
        for entry in entries
        for dimension in DIMENSIONS
        if (dimension in entry["unknown_dimensions"]) != (entry["usage"][dimension] is None)
    )
    return {
        "schema_version": "043-review-cost-proof@1",
        "budget_ledger_id": ledger.budget_ledger_id,
        "investigation_id": ledger.investigation_id,
        "target": target,
        "status": status,
        "meets_target": meets_target,
        "attribution_rate": overall_rate,
        "attribution_basis": "minimum_of_positive_known_dimension_rates",
        "dimensions": dimensions,
        "investigation": investigation,
        "attributed": attributed,
        "review": _usage(review_entries),
        "failed_review": _usage(failed_entries),
        "reviewer_vlm": {
            "direct": _usage(direct_entries),
            "indirect": _usage(indirect_entries),
        },
        "by_kind": by_kind,
        "by_operation": by_operation,
        "attributions": [row.to_dict() for row in rows],
        "review_entry_ids": [entry["entry_id"] for entry in review_entries],
        "unattributed_entry_ids": [entry["entry_id"] for entry in entries if entry["entry_id"] not in linked_ids],
        "unknown_model_version_entry_ids": unknown_model_versions,
        "unknown_usage_written_as_zero_count": unknown_as_zero,
        "second_cost_ledger_created": False,
        "whole_video_cost_copied_to_reviewer": False,
    }


def project_review_costs(
    ledger: BudgetLedger,
    trace_events: Iterable[Mapping[str, Any]],
    attributions: Iterable[ReviewCostAttribution | Mapping[str, Any]],
    *,
    target: float = ATTRIBUTION_TARGET,
) -> dict[str, Any]:
    """Consume actual 041 events through T016, then build their review proof."""

    events = list(trace_events)
    ledger.consume_trace_events(events)
    return build_review_cost_proof(
        ledger,
        attributions,
        trace_events=events,
        target=target,
    )


__all__ = [
    "ATTRIBUTION_TARGET",
    "REVIEW_OPERATIONS",
    "REVIEW_STATUSES",
    "ClaimReviewScope",
    "ReviewCostAttribution",
    "ReviewCostError",
    "ReviewOperation",
    "ReviewStatus",
    "build_review_cost_proof",
    "project_review_costs",
]
