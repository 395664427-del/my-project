"""045 T003 & T008: openjiuwen AgentRail package and 041 RailTraceEmitter.

All Rails execute strictly inside the single ``SessionRuntimeAdapter`` /
``HarnessRuntime`` ``ReActAgent`` loop (Constitution X).  They never introduce a
second Agent loop, a static planner, or a second ``RunStore`` (Constitution XII).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Mapping

from ... import run_events

VALID_RAIL_IDS = frozenset({
    "task_planning_rail",
    "task_completion_rail",
    "subagent_rail",
    "skill_use_rail",
    "visual_working_memory",
})

VALID_HOOK_EVENTS = frozenset({
    "BEFORE_INVOKE",
    "BEFORE_MODEL_CALL",
    "AFTER_MODEL_CALL",
    "BEFORE_TOOL_CALL",
    "AFTER_TOOL_CALL",
    "AFTER_INVOKE",
    "ON_GET_CONTEXT_WINDOW",
})


class RailTraceEmitter:
    """Append 045 Rail/VisualWorkingMemory interventions to the sole 041 TraceEvent ledger."""

    def __init__(
        self,
        *,
        db: Any = None,
        tenant_id: str = "",
        user_id: str = "",
        trace_id: str = "",
        run_id: str = "",
        turn_id: str = "",
        investigation_id: str = "",
    ) -> None:
        self.db = db
        self.tenant_id = str(tenant_id or "")
        self.user_id = str(user_id or "")
        self.trace_id = str(trace_id or "")
        self.run_id = str(run_id or "")
        self.turn_id = str(turn_id or "")
        self.investigation_id = str(investigation_id or "")
        self.events: list[dict[str, Any]] = []

    def emit(
        self,
        *,
        rail_id: str,
        hook_event: str,
        working_set_revision: int,
        action_taken: str,
        reason: Mapping[str, Any] | None = None,
        changes: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if rail_id not in VALID_RAIL_IDS:
            raise ValueError(f"unsupported rail_id: {rail_id}")
        if hook_event not in VALID_HOOK_EVENTS:
            raise ValueError(f"unsupported hook_event: {hook_event}")
        rev = max(0, int(working_set_revision))
        payload = {
            "rail_id": rail_id,
            "hook_event": hook_event,
            "working_set_revision": rev,
            "action_taken": str(action_taken or "noop"),
            "reason": dict(reason or {}),
        }
        self.events.append(payload)

        if self.db is not None and self.tenant_id and self.user_id and self.trace_id and self.run_id:
            try:
                now_str = datetime.now(UTC).isoformat().replace("+00:00", "Z")
                existing = run_events.read_trace(
                    self.db, self.tenant_id, self.user_id, self.trace_id, after_seq=0, limit=500,
                )
                if existing:
                    last_ev = existing[-1]
                    from_rev = max(0, rev)
                    to_rev = from_rev + 1
                    reason_obj = dict(reason or {})
                    code = str(reason_obj.get("code") or f"{rail_id}.{action_taken}")[:64]
                    zh = str(reason_obj.get("zh") or f"Rail {rail_id} 执行 {action_taken}。")
                    en = str(reason_obj.get("en") or f"Rail {rail_id} executed {action_taken}.")
                    ev = {
                        "contract_version": run_events.TRACE_CONTRACT_VERSION,
                        "trace_id": self.trace_id,
                        "run_id": self.run_id,
                        "turn_id": self.turn_id or last_ev["turn_id"],
                        "tenant_id": self.tenant_id,
                        "user_id": self.user_id,
                        "event_type": "revised",
                        "actor": {"kind": "session_service", "id": f"rail.{rail_id}"},
                        "invocation_id": None,
                        "parent_invocation_id": None,
                        "working_set_revision": to_rev,
                        "idempotency_key": f"rail.{rail_id}.{hook_event}.{uuid.uuid4().hex[:16]}",
                        "occurred_at": now_str,
                        "caused_by_event_id": last_ev["event_id"],
                        "payload": {
                            "subject": {
                                "kind": "working_set",
                                "id": self.investigation_id or self.trace_id,
                            },
                            "from_revision": from_rev,
                            "to_revision": to_rev,
                            "supersedes_event_ids": [last_ev["event_id"]],
                            "reason": {
                                "code": code,
                                "text": {"zh": zh, "en": en},
                                "evidence_refs": [],
                            },
                            "evidence_refs": [],
                            "changes": {
                                "rail_trace": payload,
                                **dict(changes or {}),
                            },
                        },
                    }
                    run_events.append_trace_event(self.db, ev)
            except Exception:  # noqa: BLE001 - 审计增强不得打断主推理环
                pass
        return payload


__all__ = [
    "RailTraceEmitter",
    "VALID_HOOK_EVENTS",
    "VALID_RAIL_IDS",
]
