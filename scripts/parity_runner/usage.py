"""Append-only model/tool usage and fee reconciliation with honest unknowns."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from .acceptance import normalize_usage
from .common import RunnerError, require

_USAGE_KINDS = {"direct", "tool", "preplan", "react", "review", "compatibility"}
_TERMINAL = {"succeeded", "failed", "timed_out", "late"}


class UsageLedger:
    """Versioned observations per HTTP attempt; latest projection never double-counts late replies."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []
        self._event_ids: set[str] = set()

    def record(self, *, event_id: str, call_id: str, attempt_id: str, kind: str,
               status: str, usage: Any = None, fee: dict[str, Any] | None = None,
               late: bool = False) -> dict[str, Any]:
        require(bool(event_id and call_id and attempt_id), "USAGE_ID_REQUIRED",
                "usage 事件需要 event/call/attempt ID。",
                "Usage events require event/call/attempt IDs.")
        require(event_id not in self._event_ids, "USAGE_EVENT_DUPLICATE",
                "usage event_id 不得重复或重写。",
                "A usage event_id cannot be duplicated or rewritten.")
        require(kind in _USAGE_KINDS and status in _TERMINAL, "USAGE_EVENT_SHAPE_INVALID",
                "usage 类型或状态无效。", "The usage kind or status is invalid.")
        normalized = normalize_usage(usage)
        fee_out = self._fee(fee)
        event = {
            "seq": len(self._events) + 1,
            "event_id": event_id,
            "call_id": call_id,
            "attempt_id": attempt_id,
            "kind": kind,
            "status": status,
            "late": bool(late or status == "late"),
            "usage": normalized,
            "fee": fee_out,
        }
        self._event_ids.add(event_id)
        self._events.append(event)
        return dict(event)

    @staticmethod
    def _fee(value: dict[str, Any] | None) -> dict[str, Any]:
        if not isinstance(value, dict):
            return {"amount": None, "currency": None, "fee_available": False}
        amount = value.get("amount")
        currency = value.get("currency")
        try:
            valid_amount = not isinstance(amount, bool) and isinstance(amount, (int, float, Decimal, str))
            decimal = Decimal(str(amount)) if valid_amount else Decimal(0)
        except Exception:
            decimal = Decimal(0)
            valid_amount = False
        available = bool(valid_amount and decimal.is_finite() and decimal >= 0
                         and isinstance(currency, str) and currency.strip())
        return {
            "amount": str(decimal) if available else None,
            "currency": currency.strip().upper() if available else None,
            "fee_available": available,
        }

    def projection(self) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for event in self._events:
            latest[event["attempt_id"]] = event
        return sorted(latest.values(), key=lambda item: item["seq"])

    def summary(self) -> dict[str, Any]:
        projection = self.projection()
        known_input = 0
        known_output = 0
        unknown_usage = 0
        for event in projection:
            usage = event["usage"]
            if usage["usage_available"]:
                known_input += usage["input_tokens"]
                known_output += usage["output_tokens"]
            else:
                unknown_usage += 1
        currencies = {event["fee"]["currency"] for event in projection
                      if event["fee"]["fee_available"]}
        unknown_fees = sum(not event["fee"]["fee_available"] for event in projection)
        known_amount = sum((Decimal(event["fee"]["amount"]) for event in projection
                            if event["fee"]["fee_available"]), Decimal(0))
        complete_usage = unknown_usage == 0
        complete_fee = unknown_fees == 0 and len(currencies) <= 1
        return {
            "actual_model_calls": len({event["call_id"] for event in projection}),
            "actual_http_attempts": len(projection),
            "input_tokens": known_input if projection and complete_usage else (0 if not projection else None),
            "output_tokens": known_output if projection and complete_usage else (0 if not projection else None),
            "usage_available": complete_usage,
            "known_input_tokens": known_input,
            "known_output_tokens": known_output,
            "unknown_usage_attempts": unknown_usage,
            "amount": str(known_amount) if projection and complete_fee and currencies else (None if projection else "0"),
            "currency": next(iter(currencies)) if complete_fee and currencies else None,
            "fee_available": bool(projection) and complete_fee and bool(currencies),
            "known_amount": str(known_amount),
            "unknown_fee_attempts": unknown_fees,
            "late_events": sum(event["late"] for event in self._events),
            "late_attempts": sum(event["late"] for event in projection),
            "tool_attempts": sum(event["kind"] == "tool" for event in projection),
            "failed_attempts": sum(event["status"] in {"failed", "timed_out"} for event in projection),
            "events": [dict(event) for event in self._events],
        }

    def authorize(self, *, input_tokens: int = 0, output_tokens: int = 0,
                  amount: Decimal | int | str = 0,
                  caps: dict[str, Any]) -> None:
        """Pre-authorize new usage; unknown current usage can never prove cap compliance."""
        summary = self.summary()
        increments = {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "amount": Decimal(str(amount)),
        }
        for key, increment in increments.items():
            if key not in caps:
                continue
            require(not isinstance(increment, bool) and isinstance(increment, (int, Decimal))
                    and increment >= 0,
                    "USAGE_INCREMENT_INVALID", "新增 usage 必须是非负数。",
                    "A usage increment must be non-negative.")
            cap = Decimal(str(caps[key]))
            current = summary[key]
            if current is None:
                if increment > 0:
                    raise RunnerError("USAGE_UNKNOWN_CAP_UNPROVEN",
                                      "当前 usage 未知，不能证明新增动作不超 cap。",
                                      "Current usage is unknown; the proposed action cannot be proven within cap.")
                continue
            if Decimal(str(current)) + Decimal(str(increment)) > cap:
                raise RunnerError("USAGE_CAP_RESERVATION_DENIED",
                                  "新增 usage 会使 used>cap，已事前拒绝。",
                                  "Proposed usage would make used>cap and was denied.")

    def cap_violations(self, caps: dict[str, Any]) -> dict[str, list[str]]:
        summary = self.summary()
        result = {"overshoot": [], "unknown": []}
        for key, raw_cap in caps.items():
            if key not in {"input_tokens", "output_tokens", "amount"}:
                continue
            value = summary[key]
            if value is None:
                result["unknown"].append(key)
            elif Decimal(str(value)) > Decimal(str(raw_cap)):
                result["overshoot"].append(key)
        return result


def zero_model_usage(declared_model_calls: int, ledger: UsageLedger) -> dict[str, Any]:
    """Only an explicit zero-model unit with no attempts may report actual numeric zero."""
    summary = ledger.summary()
    require(declared_model_calls == 0 and summary["actual_model_calls"] == 0
            and summary["actual_http_attempts"] == 0,
            "ZERO_MODEL_ATTESTATION_INVALID",
            "只有明确零模型且无实际 attempt 才能记实际 0。",
            "Only a declared zero-model unit with no attempts can report actual zero.")
    return {
        "actual_model_calls": 0,
        "actual_http_attempts": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "usage_available": True,
        "amount": "0",
        "currency": None,
        "fee_available": False,
        "basis": "explicit_zero_model_unit_and_empty_ledger",
    }
