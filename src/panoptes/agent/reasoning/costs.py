"""Per-call model accounting; unknown usage and prices remain unknown."""
from __future__ import annotations

from dataclasses import dataclass, field

from ...platform.db import now_iso


@dataclass
class ModelCallRecord:
    model_call_id: str
    task_id: str
    purpose: str
    routing_decision_id: str
    model: str
    model_profile_id: str
    prompt_version: str
    status: str = "started"
    round_index: int | None = None
    frame_ids: list[str] = field(default_factory=list)
    input_tokens: int | None = None
    output_tokens: int | None = None
    amount: float | None = None
    amount_status: str = "unavailable"
    currency: str = "USD"
    started_at: str = ""
    ended_at: str | None = None
    error_code: str | None = None
    cancel_requested: bool = False

    @classmethod
    def started(cls, *, call_id: str, task_id: str, purpose: str,
                model: str = "unknown", model_profile_id: str = "default",
                prompt_version: str = "reasoning.observe@1", round_index: int | None = None,
                frame_ids: list[str] | None = None) -> "ModelCallRecord":
        return cls(model_call_id=call_id, task_id=task_id or "reasoning", purpose=purpose,
                   routing_decision_id=f"route_{call_id}", model=model,
                   model_profile_id=model_profile_id, prompt_version=prompt_version,
                   round_index=round_index, frame_ids=list(frame_ids or []), started_at=now_iso())

    def finish(self, *, input_tokens: int | None = None, output_tokens: int | None = None,
               amount: float | None = None, amount_status: str = "",
               error_code: str | None = None, timed_out: bool = False) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.amount = amount
        self.amount_status = amount_status or ("exact" if amount is not None else "unavailable")
        self.error_code = error_code
        self.status = "timed_out" if timed_out else "failed" if error_code else "succeeded"
        self.ended_at = now_iso()

    def as_dict(self) -> dict:
        return {
            "model_call_id": self.model_call_id, "round_index": self.round_index,
            "task_id": self.task_id, "routing_decision_id": self.routing_decision_id,
            "purpose": self.purpose, "model": self.model, "model_profile_id": self.model_profile_id,
            "prompt_version": self.prompt_version, "status": self.status,
            "frame_ids": list(dict.fromkeys(self.frame_ids)), "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens, "amount": self.amount,
            "amount_status": self.amount_status, "currency": "USD",
            "started_at": self.started_at or now_iso(), "ended_at": self.ended_at,
            "error_code": self.error_code, "cancel_requested": self.cancel_requested,
        }


class CostLedger:
    def __init__(self) -> None:
        self.calls: list[ModelCallRecord] = []

    def add(self, call: ModelCallRecord) -> ModelCallRecord:
        self.calls.append(call)
        return call

    def summary(self) -> dict:
        amounts = [call.amount for call in self.calls]
        known_amounts = [value for value in amounts if value is not None]
        amount_status = "unavailable" if not self.calls or len(known_amounts) != len(self.calls) else "exact"
        input_values = [call.input_tokens for call in self.calls if call.input_tokens is not None]
        output_values = [call.output_tokens for call in self.calls if call.output_tokens is not None]
        return {
            "call_count": len(self.calls),
            "vision_call_count": sum(call.purpose == "vision" for call in self.calls),
            "input_tokens": sum(input_values) if len(input_values) == len(self.calls) and self.calls else None,
            "output_tokens": sum(output_values) if len(output_values) == len(self.calls) and self.calls else None,
            "amount": round(sum(known_amounts), 6) if amount_status == "exact" else None,
            "amount_status": amount_status, "currency": "USD",
        }
