"""043 unified session budget projection.

This module consumes cost entries already recorded by the 041 trace. It does not
execute tools, write trace events, price calls, or maintain another cost source.
Every projected entry retains its invocation and trace-event provenance.

Unknown is not zero: one unknown entry makes the corresponding aggregate and its
remaining budget null. A numeric zero is emitted only for explicitly known zero
usage (or for the empty, known-zero starting ledger).
"""
from __future__ import annotations

import copy
import hashlib
import math
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

DIMENSIONS = (
    "model_calls",
    "input_tokens",
    "output_tokens",
    "cpu_s",
    "wall_s",
    "decoded_frames",
    "storage_bytes",
)
DIMENSION_UNITS = {
    "model_calls": "calls",
    "input_tokens": "tokens",
    "output_tokens": "tokens",
    "cpu_s": "seconds",
    "wall_s": "seconds",
    "decoded_frames": "frames",
    "storage_bytes": "bytes",
}
COST_KINDS = frozenset({
    "direct_model", "indirect_model", "tool", "local_compute", "media_decode", "storage",
})
APPROVAL_KINDS = frozenset({"user", "tenant_policy"})
_TRACE_CONTRACT = "panoptes.trace_event@1"
_LATE_MERGE_POLICY = "audit_only_no_working_set_merge"
_ID_PATTERNS = {
    "investigation_id": re.compile(r"^inv_[A-Za-z0-9_-]+$"),
    "budget_ledger_id": re.compile(r"^bl_[A-Za-z0-9_-]+$"),
    "tool_invocation_id": re.compile(r"^call_[A-Za-z0-9_-]+$"),
    "entry_id": re.compile(r"^cost_[A-Za-z0-9_-]+$"),
}
_DEGRADATION_CODE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")


class BudgetError(ValueError):
    """A deterministic, machine-readable budget contract violation."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class SpendDecision:
    """Pure preflight result; it never executes or approves the spend itself."""

    allowed: bool
    requires_confirmation: bool
    reason_code: str
    approval_matched: bool = False
    unknown_fields: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return self.allowed


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _instant(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise BudgetError("invalid_timestamp") from None
    if parsed.tzinfo is None:
        raise BudgetError("invalid_timestamp")
    return parsed


def _timestamp(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise BudgetError("invalid_timestamp")
    _instant(value)
    return value


def _later_timestamp(current: str, candidate: str) -> str:
    return candidate if _instant(candidate) >= _instant(current) else current


def _number(value: Any, *, code: str) -> int | float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetError(code)
    if not math.isfinite(float(value)) or value < 0:
        raise BudgetError(code)
    return value


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID_PATTERNS[field].fullmatch(value):
        raise BudgetError("invalid_trace_cost_source")
    return value


def _localized_text(value: Any) -> dict[str, str]:
    if not isinstance(value, Mapping) or set(value) != {"zh", "en"}:
        raise BudgetError("bilingual_reason_required")
    result = {key: value[key] for key in ("zh", "en")}
    if any(not isinstance(text, str) or not text.strip() for text in result.values()):
        raise BudgetError("bilingual_reason_required")
    return result


def _normalize_usage(
    value: Any,
    *,
    allow_missing: bool = False,
) -> tuple[dict[str, int | float | None], list[str]]:
    """Validate the 041 Usage shape and its unknown/number correspondence."""
    if not isinstance(value, Mapping):
        raise BudgetError("invalid_usage")
    allowed = set(DIMENSIONS) | {"unknown_dimensions"}
    if set(value) - allowed:
        raise BudgetError("invalid_usage")
    raw_unknown = value.get("unknown_dimensions", [])
    if not isinstance(raw_unknown, (list, tuple)) \
            or any(item not in DIMENSIONS for item in raw_unknown) \
            or len(set(raw_unknown)) != len(raw_unknown):
        raise BudgetError("invalid_usage")
    unknown = set(raw_unknown)
    if not allow_missing and any(dimension not in value for dimension in DIMENSIONS):
        raise BudgetError("invalid_usage")

    usage: dict[str, int | float | None] = {}
    for dimension in DIMENSIONS:
        if dimension not in value:
            unknown.add(dimension)
            usage[dimension] = None
            continue
        number = value[dimension]
        if number is not None:
            number = _number(number, code="invalid_usage")
        if (dimension in unknown) != (number is None):
            raise BudgetError("usage_unknown_mismatch")
        usage[dimension] = number
    ordered_unknown = [dimension for dimension in DIMENSIONS if dimension in unknown]
    return usage, ordered_unknown


def _sum_dimension(entries: list[dict[str, Any]], dimension: str) -> int | float | None:
    if not entries:
        return 0
    values: list[int | float] = []
    for entry in entries:
        value = entry["usage"][dimension]
        if value is None or dimension in entry["unknown_dimensions"]:
            return None
        values.append(value)
    if all(isinstance(value, int) and not isinstance(value, bool) for value in values):
        return sum(values)
    return math.fsum(float(value) for value in values)


#: 052 D9（2026-11-20 SC-006 地铁 1800s 回归发现）：turn_completed 服务命令把完整
#: ``ledger.snapshot()`` 嵌进 041 trace 载荷（``changes.session_service.budget_ledger``），
#: 长会话 entries 超过通用 256 数组上限后被 fail-closed 拒绝，整轮在收尾崩溃。
#: 快照边界改为**求和不变的滚动聚合**：最早的明细按 kind 折叠成聚合条目，仅保留最近
#: ``_SNAPSHOT_DETAIL_LIMIT`` 条明细。全量逐调用明细的事实源仍是 041
#: invocation-finished 事件（本模块只是消费方，不重复记录）；聚合条目保留每维度
#: 求和与「任一 unknown 毒化该维度」的语义，恢复后的账本重算出相同余额。
_SNAPSHOT_DETAIL_LIMIT = 200


def _rolled_up_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bounded, sum-invariant snapshot view of cost entries.

    In-memory ``_entries`` is untouched (live dedup keeps full entry ids); only the
    serialized snapshot is projected. Deterministic entry ids make repeated snapshots
    of the same head idempotent.
    """
    if len(entries) <= _SNAPSHOT_DETAIL_LIMIT:
        return entries
    keep = entries[-_SNAPSHOT_DETAIL_LIMIT:]
    head = entries[:-_SNAPSHOT_DETAIL_LIMIT]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for entry in head:
        grouped.setdefault(str(entry.get("kind") or "tool"), []).append(entry)
    rolled: list[dict[str, Any]] = []
    for kind, group in grouped.items():
        usage: dict[str, Any] = {}
        unknown: list[str] = []
        for dimension in DIMENSIONS:
            values = [entry.get("usage", {}).get(dimension) for entry in group]
            poisoned = any(
                value is None or dimension in entry.get("unknown_dimensions", ())
                for entry, value in zip(group, values, strict=True)
            )
            if poisoned:
                usage[dimension] = None
                unknown.append(dimension)
            elif all(isinstance(value, int) and not isinstance(value, bool) for value in values):
                usage[dimension] = sum(values)
            else:
                usage[dimension] = math.fsum(float(value) for value in values)
        digest = hashlib.sha1("|".join(
            sorted(str(entry.get("entry_id") or "") for entry in group),
        ).encode()).hexdigest()[:12]
        rolled.append({
            "entry_id": f"cost_rollup_{digest}",
            "tool_invocation_id": "rolled_up",
            "trace_event_id": "rolled_up",
            "kind": kind,
            "capability_id": "rollup.multiple",
            "model_profile_id": None,
            "prompt_version": None,
            "usage": usage,
            "unknown_dimensions": unknown,
            "recorded_at": group[-1].get("recorded_at"),
            "rolled_up_count": len(group),
        })
    return [*rolled, *keep]


def _approval_parts(approval: Mapping[str, Any]) -> tuple[Any, Any, Any]:
    ref = approval.get("ref", approval.get("approval_ref"))
    kind = approval.get("kind", approval.get("approval_kind"))
    config_hash = approval.get("config_hash", approval.get("configuration_hash"))
    return ref, kind, config_hash


class BudgetLedger:
    """Loss-preserving 043 BudgetLedger backed only by 041 invocation costs."""

    def __init__(
        self,
        investigation_id: str,
        *,
        budget_ledger_id: str | None = None,
        limits: Mapping[str, Any] | None = None,
        near_limit_ratio: float = 0.8,
        as_of: str | None = None,
    ):
        _identifier(investigation_id, "investigation_id")
        self.investigation_id = investigation_id
        self.budget_ledger_id = budget_ledger_id or f"bl_{uuid.uuid4().hex}"
        _identifier(self.budget_ledger_id, "budget_ledger_id")
        if isinstance(near_limit_ratio, bool) \
                or not isinstance(near_limit_ratio, (int, float)) \
                or not 0 < float(near_limit_ratio) <= 1:
            raise BudgetError("invalid_near_limit_ratio")
        self.near_limit_ratio = float(near_limit_ratio)
        self.revision = 1
        self.as_of = _timestamp(as_of or _now_iso())
        self.status = "active"
        self.balance_state = "within_limit"
        self.stopped_by_budget = False
        self._limits = self._normalize_limits(limits or {})
        self._entries: list[dict[str, Any]] = []
        self._expansions: list[dict[str, Any]] = []
        self._degradations: list[dict[str, Any]] = []
        self._events: dict[str, list[dict[str, Any]]] = {}

    @staticmethod
    def _normalize_limits(limits: Mapping[str, Any]) -> dict[str, int | float | None]:
        if not isinstance(limits, Mapping) or set(limits) - set(DIMENSIONS):
            raise BudgetError("invalid_budget_limits")
        normalized: dict[str, int | float | None] = {}
        for dimension in DIMENSIONS:
            value = limits.get(dimension)
            if isinstance(value, Mapping):
                if "limit" not in value:
                    raise BudgetError("invalid_budget_limits")
                value = value["limit"]
            normalized[dimension] = (
                None if value is None else _number(value, code="invalid_budget_limits")
            )
        return normalized

    @property
    def entries(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._entries)

    @property
    def expansions(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._expansions)

    @property
    def degradations(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._degradations)

    @property
    def exhausted(self) -> bool:
        return self.status == "exhausted"

    def _aggregate(self) -> dict[str, int | float | None]:
        return {dimension: _sum_dimension(self._entries, dimension) for dimension in DIMENSIONS}

    def _project_limits(self) -> dict[str, dict[str, Any]]:
        used = self._aggregate()
        return {
            dimension: {
                "limit": self._limits[dimension],
                "used": used[dimension],
                "remaining": (
                    self._limits[dimension] - used[dimension]
                    if self._limits[dimension] is not None and used[dimension] is not None
                    else None
                ),
                "unit": DIMENSION_UNITS[dimension],
            }
            for dimension in DIMENSIONS
        }

    def _recompute(self) -> None:
        if self.status == "closed":
            return
        used = self._aggregate()
        exhausted = any(
            self._limits[dimension] is not None
            and used[dimension] is not None
            and self._limits[dimension] - used[dimension] <= 0
            for dimension in DIMENSIONS
        )
        if exhausted:
            self.status = "exhausted"
            self.balance_state = "exhausted"
            self.stopped_by_budget = True
            return

        # An approved expansion may move exhausted -> active. Closing preserves the
        # old conclusion and late audit costs never rewrite it.
        self.status = "active"
        self.stopped_by_budget = False
        if any(used[dimension] is None for dimension in DIMENSIONS):
            self.balance_state = "unknown"
            return
        near_limit = any(
            self._limits[dimension] is not None
            and self._limits[dimension] > 0
            and used[dimension] / self._limits[dimension] >= self.near_limit_ratio
            for dimension in DIMENSIONS
        )
        self.balance_state = "near_limit" if near_limit else "within_limit"

    def _touch(self, timestamp: str) -> None:
        timestamp = _timestamp(timestamp)
        self.revision += 1
        self.as_of = _later_timestamp(self.as_of, timestamp)

    @staticmethod
    def _cost_from_event(event: Mapping[str, Any]) -> tuple[Mapping[str, Any], bool] | None:
        event_type = event.get("event_type")
        payload = event.get("payload")
        if not isinstance(payload, Mapping):
            return None
        if event_type == "finished" and payload.get("scope") == "invocation":
            return payload.get("actual_cost"), False
        if event_type == "rejected" and payload.get("rejection_kind") == "late_result":
            late = payload.get("late_result")
            if payload.get("state_effect") != "audit_only" or not isinstance(late, Mapping) \
                    or late.get("merge_policy") != _LATE_MERGE_POLICY:
                raise BudgetError("invalid_late_audit")
            return late.get("actual_cost"), True
        # Turn/run totals and planned/executing/observed events are not additional
        # entry sources. In particular, an executing invocation may have no entry.
        return None

    def _normalize_event_entries(
        self,
        event: Mapping[str, Any],
        actual_cost: Any,
    ) -> list[dict[str, Any]]:
        if event.get("schema_version") != _TRACE_CONTRACT:
            raise BudgetError("invalid_trace_cost_source")
        event_id = event.get("event_id")
        invocation_id = _identifier(event.get("invocation_id"), "tool_invocation_id")
        if not isinstance(event_id, str) or not event_id:
            raise BudgetError("invalid_trace_cost_source")
        if not isinstance(actual_cost, Mapping) or not isinstance(actual_cost.get("entries"), list) \
                or not actual_cost["entries"]:
            raise BudgetError("terminal_cost_entries_required")
        timestamp = _timestamp(event.get("recorded_at", event.get("occurred_at")))
        normalized: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in actual_cost["entries"]:
            if not isinstance(raw, Mapping):
                raise BudgetError("invalid_cost_entry")
            required = {"entry_id", "kind", "capability_id", "model_profile_id", "prompt_version", "usage"}
            if set(raw) != required:
                raise BudgetError("invalid_cost_entry")
            entry_id = _identifier(raw["entry_id"], "entry_id")
            if entry_id in seen:
                raise BudgetError("cost_entry_conflict")
            seen.add(entry_id)
            kind = raw["kind"]
            capability_id = raw["capability_id"]
            if kind not in COST_KINDS or not isinstance(capability_id, str) or not capability_id:
                raise BudgetError("invalid_cost_entry")
            if kind == "indirect_model" and not event.get("parent_invocation_id"):
                raise BudgetError("indirect_model_parent_required")
            for field in ("model_profile_id", "prompt_version"):
                if raw[field] is not None and (not isinstance(raw[field], str) or not raw[field]):
                    raise BudgetError("invalid_cost_entry")
            usage, unknown = _normalize_usage(raw["usage"])
            normalized.append({
                "entry_id": entry_id,
                "tool_invocation_id": invocation_id,
                "trace_event_id": event_id,
                "kind": kind,
                "capability_id": capability_id,
                "model_profile_id": raw["model_profile_id"],
                "prompt_version": raw["prompt_version"],
                "usage": usage,
                "unknown_dimensions": unknown,
                "recorded_at": timestamp,
            })
        return normalized

    def consume_trace_event(self, event: Mapping[str, Any]) -> bool:
        """Project one 041 event; return False for non-cost events or exact replay.

        Only invocation-finished costs and audit-only late-result costs are read.
        The operation is atomic for the event: an invalid entry appends nothing.
        """
        if not isinstance(event, Mapping):
            raise BudgetError("invalid_trace_cost_source")
        extracted = self._cost_from_event(event)
        if extracted is None:
            return False
        actual_cost, late_audit = extracted
        normalized = self._normalize_event_entries(event, actual_cost)
        event_id = normalized[0]["trace_event_id"]

        previous = self._events.get(event_id)
        if previous is not None:
            if previous == normalized:
                return False
            raise BudgetError("trace_event_conflict")
        existing_ids = {entry["entry_id"] for entry in self._entries}
        if any(entry["entry_id"] in existing_ids for entry in normalized):
            raise BudgetError("cost_entry_conflict")
        if self.status == "closed" and not late_audit:
            raise BudgetError("budget_closed")

        self._entries.extend(copy.deepcopy(normalized))
        self._events[event_id] = copy.deepcopy(normalized)
        self._recompute()
        self._touch(normalized[-1]["recorded_at"])
        return True

    def consume_trace_events(self, events: list[Mapping[str, Any]]) -> int:
        """Consume a trace page in sequence order, returning newly projected events."""
        ordered = sorted(events, key=lambda event: (int(event.get("seq", 0)), str(event.get("event_id", ""))))
        return sum(1 for event in ordered if self.consume_trace_event(event))

    def can_answer(self) -> bool:
        """FR-028: a budget stop can never be presented as a complete answer."""
        return not self.stopped_by_budget

    def assert_answer_allowed(self, session_status: str) -> None:
        if session_status == "answered" and not self.can_answer():
            raise BudgetError("budget_stopped_cannot_answer")

    def close(self, session_status: str, *, at: str) -> None:
        """Close at a session terminal state; only late audit costs may follow."""
        if self.status == "closed":
            raise BudgetError("budget_closed")
        self.assert_answer_allowed(session_status)
        self._touch(at)
        self.status = "closed"
        self.balance_state = "closed"

    @staticmethod
    def _normalize_delta(delta: Any) -> dict[str, int | float]:
        if not isinstance(delta, Mapping) or not delta or set(delta) - set(DIMENSIONS):
            raise BudgetError("invalid_expansion")
        normalized = {dimension: 0 for dimension in DIMENSIONS}
        for dimension, value in delta.items():
            normalized[dimension] = _number(value, code="invalid_expansion")
        if not any(value > 0 for value in normalized.values()):
            raise BudgetError("invalid_expansion")
        return normalized

    def expand(
        self,
        *,
        delta: Mapping[str, Any],
        reason: Mapping[str, str],
        approval_source: str | None = None,
        approved_by: str | None = None,
        approved_at: str | None = None,
        approval: Mapping[str, Any] | None = None,
        config_hash: str | None = None,
    ) -> None:
        """Increase limits only with explicit user or approved tenant-policy approval."""
        if self.status == "closed":
            raise BudgetError("budget_closed")
        normalized_delta = self._normalize_delta(delta)
        normalized_reason = _localized_text(reason)
        approval_ref = None
        if approval is not None:
            if not isinstance(approval, Mapping):
                raise BudgetError("expansion_approval_required")
            approval_ref, approval_kind, approval_hash = _approval_parts(approval)
            if approval_source is not None and approval_source != approval_kind:
                raise BudgetError("expansion_approval_required")
            approval_source = approval_kind
            approved_by = approved_by or approval.get("approved_by") or approval.get("confirmed_by")
            approved_at = approved_at or approval.get("approved_at") or approval.get("confirmed_at")
            if config_hash is not None or approval_hash is not None:
                if not config_hash or approval_hash != config_hash or not approval_ref:
                    raise BudgetError("expansion_approval_required")
        elif config_hash is not None:
            raise BudgetError("expansion_approval_required")
        if approval_source not in APPROVAL_KINDS \
                or not isinstance(approved_by, str) or not approved_by.strip() \
                or not isinstance(approved_at, str) or not approved_at:
            raise BudgetError("expansion_approval_required")
        approved_at = _timestamp(approved_at)
        for dimension, increment in normalized_delta.items():
            if increment > 0 and self._limits[dimension] is None:
                raise BudgetError("expansion_limit_unknown")

        expansion = {
            "expansion_id": f"exp_{uuid.uuid4().hex}",
            "delta": normalized_delta,
            "reason": normalized_reason,
            "approval_source": approval_source,
            "approved_by": approved_by,
            "approved_at": approved_at,
        }
        for dimension, increment in normalized_delta.items():
            if increment:
                self._limits[dimension] += increment
        self._expansions.append(expansion)
        self._recompute()
        self._touch(approved_at)

    def record_degradation(
        self,
        *,
        code: str,
        parameter_changes: Mapping[str, Any],
        reason: Mapping[str, str],
        recorded_at: str,
    ) -> None:
        if self.status == "closed":
            raise BudgetError("budget_closed")
        if not isinstance(code, str) or not _DEGRADATION_CODE.fullmatch(code):
            raise BudgetError("invalid_degradation")
        if not isinstance(parameter_changes, Mapping) \
                or any(not isinstance(key, str) for key in parameter_changes) \
                or any(not isinstance(value, (str, int, float, bool, type(None)))
                       for value in parameter_changes.values()) \
                or any(isinstance(value, float) and not math.isfinite(value)
                       for value in parameter_changes.values()):
            raise BudgetError("invalid_degradation")
        record = {
            "code": code,
            "parameter_changes": copy.deepcopy(dict(parameter_changes)),
            "reason": _localized_text(reason),
            "recorded_at": _timestamp(recorded_at),
        }
        self._degradations.append(record)
        self._touch(recorded_at)

    @staticmethod
    def _policy_values(policy: Any) -> dict[str, Any]:
        if not isinstance(policy, Mapping):
            raise BudgetError("invalid_spend_policy")
        required = {
            "policy_ref", "threshold_amount", "estimated_amount", "currency",
            "balance_state", "approval_ref", "approval_kind",
        }
        if set(policy) != required or not isinstance(policy.get("policy_ref"), str) \
                or not policy["policy_ref"]:
            raise BudgetError("invalid_spend_policy")
        normalized = dict(policy)
        for field in ("threshold_amount", "estimated_amount"):
            if normalized[field] is not None:
                normalized[field] = _number(normalized[field], code="invalid_spend_policy")
        currency = normalized["currency"]
        if currency is not None and (not isinstance(currency, str) or not _CURRENCY.fullmatch(currency)):
            raise BudgetError("invalid_spend_policy")
        if normalized["balance_state"] not in {"known", "unknown"}:
            raise BudgetError("invalid_spend_policy")
        if normalized["approval_kind"] not in {*APPROVAL_KINDS, None}:
            raise BudgetError("invalid_spend_policy")
        approval_ref = normalized["approval_ref"]
        if approval_ref is not None and (not isinstance(approval_ref, str) or not approval_ref):
            raise BudgetError("invalid_spend_policy")
        return normalized

    @staticmethod
    def _approval_matches(
        policy: Mapping[str, Any],
        approval: Any,
        config_hash: str | None,
    ) -> bool:
        if not isinstance(approval, Mapping) or not isinstance(config_hash, str) or not config_hash:
            return False
        ref, kind, approval_hash = _approval_parts(approval)
        return (
            kind in APPROVAL_KINDS
            and isinstance(ref, str) and bool(ref)
            and ref == policy.get("approval_ref")
            and kind == policy.get("approval_kind")
            and approval_hash == config_hash
        )

    def authorize_spend(
        self,
        spend_policy: Mapping[str, Any],
        *,
        config_hash: str | None,
        approval: Mapping[str, Any] | None = None,
        essential: bool = False,
        estimated_usage: Mapping[str, Any] | None = None,
    ) -> SpendDecision:
        """Fail closed on unknown money/balance without config-matching approval.

        This is a pure policy check. Approval alone never bypasses a known numeric
        usage cap; that requires an explicit, separately approved expansion.
        """
        policy = self._policy_values(spend_policy)
        approval_matched = self._approval_matches(policy, approval, config_hash)
        if self.status == "closed":
            return SpendDecision(False, False, "budget_closed", approval_matched)
        if self.status == "exhausted" or self.stopped_by_budget:
            return SpendDecision(False, False, "budget_exhausted", approval_matched)

        estimated: dict[str, int | float | None] | None = None
        estimated_unknown: list[str] = []
        if estimated_usage is not None:
            estimated, estimated_unknown = _normalize_usage(estimated_usage, allow_missing=True)
        used = self._aggregate()
        if estimated is not None:
            for dimension in DIMENSIONS:
                limit = self._limits[dimension]
                if limit is None or used[dimension] is None or estimated[dimension] is None:
                    continue
                if used[dimension] + estimated[dimension] > limit:
                    return SpendDecision(False, False, "budget_limit_exceeded", approval_matched)

        unknown_fields = [
            field for field in ("threshold_amount", "estimated_amount", "currency")
            if policy[field] is None
        ]
        if policy["balance_state"] == "unknown":
            unknown_fields.append("balance_state")
        if self.balance_state == "unknown":
            unknown_fields.append("ledger_balance")
        unknown_fields.extend(
            dimension for dimension in estimated_unknown if dimension not in unknown_fields
        )
        unknown_fields = list(dict.fromkeys(unknown_fields))
        over_threshold = (
            policy["threshold_amount"] is not None
            and policy["estimated_amount"] is not None
            and policy["estimated_amount"] > policy["threshold_amount"]
        )
        needs_approval = bool(unknown_fields) or over_threshold
        if needs_approval and not approval_matched:
            if approval is not None:
                _, _, approval_hash = _approval_parts(approval)
                reason = "approval_config_mismatch" if approval_hash != config_hash else "approval_mismatch"
            elif over_threshold and not unknown_fields:
                reason = "spend_threshold_exceeded"
            else:
                reason = "spend_confirmation_required" if essential else "unapproved_nonessential_spend"
            return SpendDecision(False, True, reason, False, tuple(unknown_fields))
        return SpendDecision(
            True,
            False,
            "approved" if needs_approval else "within_spend_policy",
            approval_matched,
            tuple(unknown_fields),
        )

    def can_afford_model_call(self, calls: int = 1) -> bool:
        """Preflight check whether the unified ledger allows additional model calls."""
        if self.status in {"exhausted", "closed"} or self.stopped_by_budget:
            return False
        limit = self._limits.get("model_calls")
        if limit is None:
            return True
        used = self._aggregate().get("model_calls")
        if used is None:
            return limit >= max(1, int(calls))
        return (int(used) + max(1, int(calls))) <= int(limit)

    def snapshot(self) -> dict[str, Any]:
        """Return the exact 043 BudgetLedger shape, with no internal event cache.

        Entries are the bounded roll-up view (052 D9): per-dimension sums are
        invariant, full per-call detail stays in the 041 invocation events.
        """
        return {
            "budget_ledger_id": self.budget_ledger_id,
            "investigation_id": self.investigation_id,
            "revision": self.revision,
            "as_of": self.as_of,
            "limits": self._project_limits(),
            "entries": _rolled_up_entries(self.entries),
            "expansions": self.expansions,
            "degradations": self.degradations,
            "balance_state": self.balance_state,
            "stopped_by_budget": self.stopped_by_budget,
            "status": self.status,
        }

    def to_dict(self) -> dict[str, Any]:
        return self.snapshot()


__all__ = [
    "APPROVAL_KINDS",
    "COST_KINDS",
    "DIMENSIONS",
    "DIMENSION_UNITS",
    "BudgetError",
    "BudgetLedger",
    "SpendDecision",
]
