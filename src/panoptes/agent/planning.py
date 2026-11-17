"""043: legacy response labels and per-tool-invocation confirmation adapters.

There is no Answer-Ladder planner in this module.  The former ``plan_for``,
``_recipe_for`` and ``_generic_steps`` production surface has been removed rather
than retained as a second planner.  ``LadderDecision`` and ``_scope`` remain only
for old response/run-record projections.

Persistence and confirmation accept exactly one concrete tool invocation with its
arguments, reason, expected evidence gain, estimated cost, coverage and permission.
A Recipe DAG, intent/level plan, static operation list or second answer executor is
not a valid confirmation subject.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..platform.db import Database, now_iso
from .confirmation import ConfirmationError, issue_plan_token, scope_hash, verify_plan_token
from .intent_models import IntentRecord, LocalizedText, localized


class LadderError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


@dataclass
class LadderDecision:
    """Legacy response metadata; never consumed to choose an executor."""

    level: str
    reason: LocalizedText
    estimated_calls: int
    estimated_cost_usd: float
    estimated_duration_s: float
    watched_frames: int

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "reason": self.reason.model_dump(mode="json"),
            "estimated_calls": self.estimated_calls,
            "estimated_cost_usd": self.estimated_cost_usd,
            "estimated_duration_s": self.estimated_duration_s,
            "watched_frames": self.watched_frames,
        }


def _scope(intent: IntentRecord) -> dict:
    """Project an old IntentRecord for response compatibility, not for execution."""

    return {
        "video_ids": list(intent.slots.video_ids),
        "task_id": intent.slots.task_id,
        "scope": intent.slots.scope,
        "time_range": intent.slots.time_range,
        "camera_id": intent.slots.camera_id,
        "site_id": intent.slots.site_id,
        "targets": list(intent.slots.targets),
        "query": intent.slots.query,
    }


def _localized_mapping(value: Any) -> bool:
    return isinstance(value, Mapping) and all(
        isinstance(value.get(language), str) and bool(value[language].strip())
        for language in ("zh", "en")
    )


def _invocation(plan: Mapping[str, Any], *, require_confirmation: bool = False) -> dict[str, Any]:
    """Validate the sole legal persistence/confirmation subject."""

    if plan.get("kind") != "tool_invocation":
        raise ConfirmationError(
            "confirmation_expired",
            "a concrete tool_invocation is required",
        )
    forbidden = {"steps", "recipe_id", "ops", "shape", "path", "executor", "level"}
    if forbidden.intersection(plan):
        raise ConfirmationError(
            "confirmation_expired",
            "recipe/level/operation plans cannot be persisted or confirmed",
        )
    value = plan.get("tool_invocation")
    if not isinstance(value, Mapping):
        raise ConfirmationError("confirmation_expired", "tool_invocation must be an object")
    if any(not str(value.get(key) or "").strip() for key in (
        "invocation_id", "question_id", "capability_id", "permission",
    )):
        raise ConfirmationError("confirmation_expired", "tool invocation identity is incomplete")
    if not isinstance(value.get("arguments"), Mapping):
        raise ConfirmationError("confirmation_expired", "tool arguments must be an object")
    if not _localized_mapping(value.get("why")) or not _localized_mapping(
        value.get("expected_evidence_gain")
    ):
        raise ConfirmationError(
            "confirmation_expired",
            "each invocation needs bilingual why and expected evidence gain",
        )
    if not isinstance(value.get("estimated_usage"), Mapping) or not value["estimated_usage"]:
        raise ConfirmationError("confirmation_expired", "an explicit cost estimate is required")
    coverage = value.get("coverage_intent")
    if not isinstance(coverage, (Mapping, list, tuple)) or not coverage:
        raise ConfirmationError("confirmation_expired", "coverage intent is required")
    confirmation = value.get("confirmation")
    if not isinstance(confirmation, Mapping):
        raise ConfirmationError("confirmation_expired", "invocation confirmation state is required")
    if require_confirmation and not (
        confirmation.get("required") is True
        and confirmation.get("status") == "pending"
        and plan.get("status") == "awaiting_confirmation"
        and plan.get("confirm_required") is True
    ):
        raise ConfirmationError(
            "confirmation_expired",
            "the concrete invocation is not awaiting confirmation",
        )
    return dict(value)


def tool_invocation_plan(
    invocation: Mapping[str, Any],
    *,
    plan_id: str,
    run_id: str,
    conversation_id: str,
    scope: Mapping[str, Any],
    created_at: str = "",
) -> dict[str, Any]:
    """Build the old plan response around one real 041 invocation, never a Recipe."""

    confirmation = invocation.get("confirmation") or {}
    pending = bool(confirmation.get("required")) and confirmation.get("status") == "pending"
    plan = {
        "plan_id": str(plan_id),
        "run_id": str(run_id),
        "conversation_id": str(conversation_id),
        "kind": "tool_invocation",
        "tool_invocation": dict(invocation),
        "scope": dict(scope),
        "status": "awaiting_confirmation" if pending else "approved",
        "confirm_required": pending,
        "version": int(invocation.get("working_set_revision") or 1),
        "created_at": created_at or now_iso(),
        "updated_at": now_iso(),
    }
    _invocation(plan, require_confirmation=pending)
    return plan


def persist_plan(db: Database, plan: dict, *, tenant_id: str, user_id: str) -> dict:
    """Persist only a concrete invocation projection; never a static level plan."""

    _invocation(plan)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO agent_plans (plan_id, tenant_id, user_id, run_id, conversation_id,"
            " level, status, version, plan_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                plan["plan_id"], tenant_id, user_id, plan.get("run_id", ""),
                plan.get("conversation_id", ""), "tool_invocation",
                plan.get("status", "draft"), int(plan.get("version") or 1),
                json.dumps(plan, ensure_ascii=False, default=str),
                plan.get("created_at") or now_iso(), now_iso(),
            ),
        )
    return plan


def get_plan(db: Database, tenant_id: str, user_id: str, plan_id: str) -> dict | None:
    row = db.one(
        "SELECT plan_json FROM agent_plans WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
        (plan_id, tenant_id, user_id),
    )
    if not row:
        return None
    try:
        return json.loads(dict(row)["plan_json"])
    except (TypeError, ValueError):
        return None


def issue_confirmation(db: Database, plan: dict, *, tenant_id: str, user_id: str,
                       secret: bytes, ttl_s: int = 900) -> dict:
    """Issue a token bound to the complete concrete invocation and its cost/scope."""

    _invocation(plan, require_confirmation=True)
    plan_hash = scope_hash(plan)
    token = issue_plan_token(
        secret, plan_id=plan["plan_id"], tenant_id=tenant_id, user_id=user_id,
        plan_hash=plan_hash, ttl_s=ttl_s,
    )
    from datetime import datetime, timedelta, timezone

    expires = (datetime.now(timezone.utc) + timedelta(seconds=max(60, int(ttl_s)))).isoformat(
        timespec="seconds")
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_plans SET confirmation_hash = ?, confirmation_expires_at = ?,"
            " updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
            (plan_hash, expires, now_iso(), plan["plan_id"], tenant_id, user_id),
        )
    return {
        "confirmation_token": token,
        "plan_hash": plan_hash,
        "expires_in_s": max(60, int(ttl_s)),
        "one_time": True,
        "tool_invocation_id": plan["tool_invocation"]["invocation_id"],
    }


def confirm_plan(db: Database, *, tenant_id: str, user_id: str, plan_id: str,
                 token: str, secret: bytes) -> dict:
    """Confirm only the stored concrete invocation; no Recipe/level fallback exists."""

    plan = get_plan(db, tenant_id, user_id, plan_id)
    if not plan:
        raise ConfirmationError("not_found", plan_id)
    _invocation(plan, require_confirmation=True)
    payload = verify_plan_token(secret, token)
    if not payload:
        raise ConfirmationError("confirmation_expired")
    if (payload.get("p") != plan_id or payload.get("t") != tenant_id
            or payload.get("u") != user_id):
        raise ConfirmationError("confirmation_expired")
    current_hash = scope_hash(plan)
    row = db.one(
        "SELECT confirmation_hash FROM agent_plans WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
        (plan_id, tenant_id, user_id),
    )
    stored = str(dict(row).get("confirmation_hash") or "") if row else ""
    if not stored or stored != payload.get("h") or current_hash != stored:
        raise ConfirmationError("confirmation_expired", "plan scope changed")
    approved = {
        **plan,
        "tool_invocation": {
            **plan["tool_invocation"],
            "confirmation": {
                **plan["tool_invocation"]["confirmation"],
                "status": "approved",
            },
        },
        "status": "approved",
        "confirm_required": False,
        "confirmed_at": now_iso(),
        "updated_at": now_iso(),
    }
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_plans SET status = 'approved', plan_json = ?, confirmation_hash = '',"
            " updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
            (json.dumps(approved, ensure_ascii=False, default=str), now_iso(),
             plan_id, tenant_id, user_id),
        )
    return approved


def replan(plan: dict, changes: dict, *, reason: str) -> dict:
    """Project a new invocation revision; reusing the old invocation id is invalid."""

    _invocation(plan)
    new = {**plan, **changes}
    new.pop("confirmed_at", None)
    new["status"] = "awaiting_confirmation"
    new["confirm_required"] = True
    invocation = _invocation(new, require_confirmation=True)
    if invocation["invocation_id"] == plan["tool_invocation"]["invocation_id"]:
        raise ConfirmationError(
            "confirmation_expired",
            "a revised invocation needs a new invocation id",
        )
    new["version"] = int(plan.get("version") or 1) + 1
    new["diff_from_previous"] = {
        "reason": reason,
        "from_version": int(plan.get("version") or 1),
        "from_invocation_id": plan["tool_invocation"]["invocation_id"],
        "to_invocation_id": invocation["invocation_id"],
    }
    new["updated_at"] = now_iso()
    return new


def save_replan(db: Database, plan: dict, *, tenant_id: str, user_id: str) -> dict:
    _invocation(plan, require_confirmation=True)
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_plans SET status = ?, version = ?, plan_json = ?,"
            " confirmation_hash = '', updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
            (plan["status"], int(plan.get("version") or 1),
             json.dumps(plan, ensure_ascii=False, default=str), now_iso(),
             plan["plan_id"], tenant_id, user_id),
        )
    return plan


def ladder_payload(intent: IntentRecord, decision: LadderDecision, plan: dict,
                   confirmation: dict | None = None) -> dict:
    """Old response envelope; it cannot make a plan executable."""

    payload = {
        "intent": intent.as_dict(),
        "ladder": decision.as_dict(),
        "plan": plan,
        "evidence_coverage": {},
    }
    if confirmation:
        payload["confirmation"] = confirmation
    return payload


__all__ = [
    "LadderDecision",
    "LadderError",
    "confirm_plan",
    "get_plan",
    "issue_confirmation",
    "ladder_payload",
    "localized",
    "persist_plan",
    "replan",
    "save_replan",
    "tool_invocation_plan",
]
