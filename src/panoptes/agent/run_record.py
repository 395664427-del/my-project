"""运行记录与复现包（011 FR-070/085；contracts/run-record.schema.json）。

记录必须回答五件事：谁、什么意图/计划、用了哪些版本、基于哪些证据、花了多少成本、
哪里降级。记录本身不含 prompt 原文、工具原文或凭证；只存哈希与摘要。
"""

from __future__ import annotations

import hashlib
import json
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..platform.db import Database, now_iso
from ..platform.security import gen_id
from . import run_events


def _safe_reasoning(reasoning: dict) -> dict:
    """只保留可审计字段；丢弃任何 prompt 原文、工具原文或凭证。"""
    allowed = ("schema_version", "question_contract", "question_type", "evaluation_tags",
               "plan_version", "current_answer_version", "execution_status", "evidence_status",
               "premise_status", "slots", "observations", "rounds", "time_assertions",
               "coverage", "termination", "model_calls", "cost", "versions", "degradations",
               "claims", "citations", "budget", "ignored_premises", "chain", "counts", "notes")
    return {key: reasoning[key] for key in allowed if key in reasoning}


def hash_bytes(raw: bytes) -> str:
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def hash_file(path: str | Path) -> str:
    target = Path(path)
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def build_record(*, run_id: str, tenant_id: str, user_id: str,
                 intent: dict, plan: dict, steps: list[dict], versions: dict,
                 evidence_ids: list[str] | None = None,
                 claim_ids: list[str] | None = None,
                 cost: dict | None = None, degradations: list[dict] | None = None,
                 input_hashes: list[str] | None = None,
                 command: str = "", args: list[str] | None = None,
                 conversation_id: str = "", task_id: str = "",
                 reasoning: dict | None = None) -> dict:
    safe_steps = []
    for step in steps:
        safe_steps.append({
            "step_id": str(step.get("step_id") or ""),
            "capability_id": str(step.get("capability_id") or step.get("use") or ""),
            "status": str(step.get("status") or "pending"),
            "latency_ms": float(step.get("latency_ms") or 0.0),
            "observation_ids": list(step.get("observation_ids") or []),
            "error_code": str(step.get("error_code") or ""),
            "attempt": int(step.get("attempt") or 1),
        })
    safe_degradations = []
    for item in degradations or []:
        safe_degradations.append({
            "code": str(item.get("code") or "degraded"),
            "reason": str(item.get("reason") or "unspecified"),
            "step": str(item.get("step") or ""),
            "capability": str(item.get("capability") or ""),
            "impact": str(item.get("impact") or ""),
        })
    plan_block = {
        "plan_id": str(plan.get("plan_id") or ""),
        "level": str(plan.get("level") or "A0"),
        "status": str(plan.get("status") or "completed"),
        **{k: v for k, v in plan.items() if k not in ("plan_id", "level", "status")},
    }
    if reasoning:
        # 011 的 run-record 契约禁止顶层扩展字段；深推理字段放进 `plan`
        # （该对象允许扩展）。这里只保留结构化轨迹，**不写 prompt 原文/凭证**。
        plan_block["reasoning"] = _safe_reasoning(reasoning)
    return {
        "run_id": run_id,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "conversation_id": conversation_id,
        "task_id": task_id,
        "intent": {
            "intent": str(intent.get("intent") or "clarify"),
            "slots": intent.get("slots") or {},
            **{k: v for k, v in intent.items() if k not in ("intent", "slots")},
        },
        "plan": plan_block,
        "steps": safe_steps,
        "versions": {
            "pack": str(versions.get("pack") or "none"),
            "recipe": str(versions.get("recipe") or "none"),
            "model": str(versions.get("model") or "none"),
            "prompt": str(versions.get("prompt") or "none"),
            "capability": str(versions.get("capability") or "none"),
        },
        "evidence_ids": list(dict.fromkeys(evidence_ids or [])),
        "claim_ids": list(dict.fromkeys(claim_ids or [])),
        "cost": {
            "input_tokens": int((cost or {}).get("input_tokens") or 0),
            "output_tokens": int((cost or {}).get("output_tokens") or 0),
            "calls": int((cost or {}).get("calls") or 0),
            "amount": float((cost or {}).get("amount") or 0.0),
            "currency": str((cost or {}).get("currency") or "USD"),
        },
        "degradations": safe_degradations,
        "input_hashes": list(input_hashes or []),
        "replay": {
            "command": command or "panoptes agent replay",
            "args": [str(a) for a in (args or [])],
            "requires_versions": {
                str(k): str(v) for k, v in (versions or {}).items() if v
            },
        },
        "created_at": now_iso(),
    }


def _legacy_get(db: Database, tenant_id: str, user_id: str, run_id: str) -> dict | None:
    row = db.one(
        "SELECT record_json FROM agent_run_records WHERE run_id = ?"
        " AND tenant_id = ? AND user_id = ?",
        (run_id, tenant_id, user_id),
    )
    if not row:
        return None
    try:
        return json.loads(dict(row)["record_json"])
    except (TypeError, ValueError):
        return None


def _run_trace_id(record: dict) -> str:
    stable = f"{record['tenant_id']}\0{record['user_id']}\0{record['run_id']}"
    return "trc_runrecord_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _event_run_id(record: dict) -> str:
    # V14 still has UNIQUE(run_id, seq) across legacy and 041 rows. Give the 041
    # adapter a deterministic physical namespace while preserving the public id
    # inside every snapshot and in the legacy API projection.
    return "run_trace_" + hashlib.sha256(str(record["run_id"]).encode("utf-8")).hexdigest()[:24]


def trace_id_for_run(db: Database, tenant_id: str, user_id: str, run_id: str) -> str | None:
    physical_id = _event_run_id({"run_id": run_id})
    row = db.one(
        "SELECT trace_id FROM agent_run_events WHERE run_id IN (?, ?)"
        " AND tenant_id = ? AND user_id = ? AND trace_id IS NOT NULL ORDER BY seq LIMIT 1",
        (run_id, physical_id, tenant_id, user_id),
    )
    return str(dict(row)["trace_id"]) if row and dict(row).get("trace_id") else None


def _trace_events(db: Database, tenant_id: str, user_id: str, run_id: str) -> list[dict]:
    trace_id = trace_id_for_run(db, tenant_id, user_id, run_id)
    if not trace_id:
        return []
    events: list[dict] = []
    after = 0
    while True:
        page = run_events.read_trace(
            db, tenant_id, user_id, trace_id, after_seq=after, limit=1000,
        )
        if not page:
            break
        events.extend(page)
        after = int(page[-1]["seq"])
        if len(page) < 1000:
            break
    return events


def _safe_snapshot(record: dict) -> dict:
    def walk(value: Any, parent: str = "") -> Any:
        if isinstance(value, dict):
            out = {}
            for key, child in value.items():
                normalized = "prompt_version" if key == "prompt" and parent in {
                    "versions", "requires_versions",
                } else key
                if normalized != key and normalized in value:
                    raise ValueError("conflicting prompt version fields in RunRecord snapshot")
                out[normalized] = walk(child, normalized)
            return out
        if isinstance(value, list):
            return [walk(child, parent) for child in value]
        return copy.deepcopy(value)

    return walk(record)


def _restore_snapshot(snapshot: dict) -> dict:
    def walk(value: Any, parent: str = "") -> Any:
        if isinstance(value, dict):
            out = {}
            for key, child in value.items():
                restored = "prompt" if key == "prompt_version" and parent in {
                    "versions", "requires_versions",
                } else key
                out[restored] = walk(child, restored)
            return out
        if isinstance(value, list):
            return [walk(child, parent) for child in value]
        return copy.deepcopy(value)

    return walk(snapshot)


def _snapshot_from_event(event: dict) -> dict | None:
    payload = event.get("payload") or {}
    candidates = [payload.get("requested_args"), payload.get("actual_args"), payload.get("result")]
    for candidate in candidates:
        if isinstance(candidate, dict) and isinstance(candidate.get("run_record"), dict):
            return _restore_snapshot(candidate["run_record"])
    return None


def _latest_snapshot(events: list[dict]) -> dict | None:
    for event in reversed(events):
        snapshot = _snapshot_from_event(event)
        if snapshot is not None:
            return snapshot
    return None


def _event_time(record: dict) -> str:
    plan = record.get("plan") or {}
    return str(plan.get("updated_at") or plan.get("created_at") or record.get("created_at") or now_iso())


def _next_revision(events: list[dict]) -> int:
    revisions = [int(event["working_set_revision"]) for event in events
                 if event.get("working_set_revision") is not None]
    return max(revisions, default=0) + 1


def _origin(record: dict, *, legacy: bool, source_id: str,
            extra_losses: list[dict] | None = None) -> dict:
    if not legacy:
        return {
            "kind": "runtime", "source": "runtime", "source_id": None,
            "source_run_id": None, "source_seq": None, "migration_id": None, "losses": [],
        }
    return _legacy_origin(record, source_id, 1, _legacy_base_losses(source_id) + list(extra_losses or []))


def _command(record: dict, *, event_type: str, payload: dict, trace_id: str,
             invocation_id: str | None, turn_id: str | None, revision: int | None,
             occurred_at: str, caused_by: str | None, legacy: bool, source_id: str,
             parent_invocation_id: str | None = None, key_suffix: str = "") -> dict:
    digest = hashlib.sha256(run_events.canonical_bytes({
        "trace": trace_id, "type": event_type, "payload": payload, "cause": caused_by,
        "invocation": invocation_id, "suffix": key_suffix,
    })).hexdigest()
    return {
        "schema_version": run_events.TRACE_CONTRACT_VERSION,
        "trace_id": trace_id,
        "event_type": event_type,
        "tenant_id": str(record["tenant_id"]), "user_id": str(record["user_id"]),
        "run_id": _event_run_id(record), "turn_id": turn_id,
        "invocation_id": invocation_id, "parent_invocation_id": parent_invocation_id,
        "working_set_revision": revision,
        "idempotency_key": f"runrecord.{digest}",
        "occurred_at": occurred_at,
        "caused_by_event_id": caused_by,
        "producer": {"component": "run_record.adapter", "version": "1"},
        "origin": _origin(record, legacy=legacy, source_id=source_id),
        "payload": payload,
    }


def _planned_command(record: dict, *, trace_id: str, events: list[dict], snapshot_kind: str,
                     legacy: bool, revision: int | None = None) -> dict:
    safe_record = _safe_snapshot(record)
    args = {"run_record": safe_record, "snapshot_kind": snapshot_kind}
    args_hash = run_events.canonical_hash(args)
    digest = hashlib.sha256(run_events.canonical_bytes(args)).hexdigest()
    turn_id = None if legacy else "turn_" + hashlib.sha256(
        f"{trace_id}\0{record.get('conversation_id') or record['run_id']}".encode("utf-8")
    ).hexdigest()[:24]
    current_revision = None if legacy else (revision or _next_revision(events))
    plan = record.get("plan") or {}
    awaiting = str(plan.get("status") or "") == "awaiting_confirmation"
    unknown_usage = _legacy_usage({})
    versions = record.get("versions") or {}
    capability_id = str((record.get("steps") or [{}])[0].get("capability_id") or "agent.run")
    capability_id = "".join(ch if ch.isalnum() or ch in "_.-" else "-" for ch in capability_id.lower())
    if not capability_id or not capability_id[0].isalpha():
        capability_id = "agent.run"
    payload = {
        "capability": {
            "capability_id": capability_id,
            "capability_version": str(versions.get("capability") or "unknown"),
            "provider_id": "panoptes.run_record", "provider_version": "1",
            "parameters_hash": args_hash,
        },
        "requested_args": args, "requested_args_hash": args_hash,
        "why": {
            "zh": "记录 RunRecord 计划快照；planned 本身不表示已经执行。",
            "en": "Record the RunRecord plan snapshot; planned alone does not assert execution.",
        },
        "expected_evidence_gain": {
            "zh": "保留可回放的计划与版本信息，不制造实际覆盖。",
            "en": "Preserve replayable plan/version data without fabricating actual coverage.",
        },
        "planned_cost": {
            "estimated_usage": unknown_usage, "estimated_budget_left": None,
            "money": {"amount": None, "currency": None},
        },
        "coverage_intent": [], "permission": "read",
        "confirmation": {
            "required": awaiting, "status": "pending" if awaiting else "not_required",
            "confirmed_by": None, "confirmed_at": None,
            "reason_code": "awaiting_confirmation" if awaiting else None,
        },
        "plan_status": "proposed" if awaiting else "approved",
        "plan_revision": current_revision or 1,
    }
    return _command(
        record, event_type="planned", payload=payload, trace_id=trace_id,
        invocation_id=("call_legacy_" if legacy else "call_") + digest[:24],
        turn_id=turn_id, revision=current_revision, occurred_at=_event_time(record),
        caused_by=None, legacy=legacy, source_id=f"{record['run_id']}:{snapshot_kind}",
        key_suffix=snapshot_kind,
    )


def _append_planned(db: Database, record: dict, *, trace_id: str, events: list[dict],
                    snapshot_kind: str, legacy: bool) -> dict:
    command = _planned_command(record, trace_id=trace_id, events=events,
                               snapshot_kind=snapshot_kind, legacy=legacy)
    return run_events.append_trace_event(
        db, tenant_id=str(record["tenant_id"]), user_id=str(record["user_id"]), event=command,
    )


def _latest_event(events: list[dict], event_type: str) -> dict | None:
    return next((event for event in reversed(events) if event["event_type"] == event_type), None)


def _terminal_reason(record: dict, status: str, refs: list[dict]) -> dict | None:
    if status == "succeeded":
        return None
    return _legacy_reason(
        "run_record_terminal", "运行记录进入非成功终态，详细降级与错误摘要在结果快照中保留。",
        "The run record reached a non-success terminal state; degradation and error summaries remain in the result snapshot.",
        refs,
    )


def _finish_commands(record: dict, *, trace_id: str, events: list[dict], legacy: bool) -> list[dict]:
    plan_status = str((record.get("plan") or {}).get("status") or record.get("status") or "completed")
    run_status = {
        "completed": "succeeded", "degraded": "partial", "failed": "failed",
        "cancelled": "cancelled", "canceled": "cancelled",
    }.get(plan_status)
    if run_status is None:
        return []
    executed = _latest_event(events, "executed")
    refs = _legacy_evidence_refs(record)
    safe_record = _safe_snapshot(record)
    commands: list[dict] = []
    cause = _latest_event(events, "planned")
    started_at = None
    invocation_finished = None
    if executed is not None:
        started_at = executed["payload"]["started_at"]
        attempt = int(executed["payload"]["attempt"])
        invocation_status = "failed" if run_status in {"failed", "cancelled"} else "succeeded"
        terminal_reason = None
        degradations = []
        if invocation_status == "failed":
            terminal_reason = _terminal_reason(record, invocation_status, refs)
        if run_status == "partial":
            degradations.append(_terminal_reason(record, "degraded", refs))
        invocation_payload = {
            "scope": "invocation", "attempt": attempt, "status": invocation_status,
            "started_at": started_at, "ended_at": _event_time(record),
            "actual_cost": _legacy_actual_cost(
                record, entry_id="cost_" + hashlib.sha256(
                    f"{record['run_id']}\0{attempt}".encode("utf-8")
                ).hexdigest()[:24],
            ),
            "coverage_refs": [], "evidence_refs": refs,
            "terminal_reason": terminal_reason, "degradations": degradations,
            "result": {"run_record": safe_record},
        }
        invocation_finished = _command(
            record, event_type="finished", payload=invocation_payload, trace_id=trace_id,
            invocation_id=executed["invocation_id"], turn_id=executed.get("turn_id"),
            revision=executed.get("working_set_revision"), occurred_at=_event_time(record),
            caused_by=executed["event_id"], legacy=bool(executed["origin"]["kind"] == "legacy_migration"),
            source_id=f"{record['run_id']}:invocation_finished",
            parent_invocation_id=executed.get("parent_invocation_id"), key_suffix=plan_status,
        )
        commands.append(invocation_finished)
        # The invocation-finish command receives its server event_id only on append.
        # The run-finish command therefore cites the already-persisted execution.
        cause = executed
    elif cause is None:
        return []
    run_legacy = legacy or executed is None
    run_payload = {
        "scope": "run", "attempt": None, "status": run_status,
        "started_at": started_at, "ended_at": _event_time(record),
        "actual_cost": None if executed is not None else _legacy_actual_cost(
            record, entry_id="cost_legacy_" + hashlib.sha256(
                str(record["run_id"]).encode("utf-8")
            ).hexdigest()[:24],
        ),
        "coverage_refs": [], "evidence_refs": refs,
        "terminal_reason": _terminal_reason(record, run_status, refs),
        "degradations": [], "result": {"run_record": safe_record},
    }
    commands.append(_command(
        record, event_type="finished", payload=run_payload, trace_id=trace_id,
        invocation_id=None,
        turn_id=None if run_legacy else (executed or cause).get("turn_id"),
        revision=None if run_legacy else (executed or cause).get("working_set_revision"),
        occurred_at=_event_time(record), caused_by=cause["event_id"], legacy=run_legacy,
        source_id=f"{record['run_id']}:run_finished", key_suffix=plan_status,
    ))
    return commands


def _append_terminal(db: Database, record: dict, *, trace_id: str, events: list[dict],
                     legacy: bool) -> list[dict]:
    appended = []
    for command in _finish_commands(record, trace_id=trace_id, events=events, legacy=legacy):
        appended.append(run_events.append_trace_event(
            db, tenant_id=str(record["tenant_id"]), user_id=str(record["user_id"]), event=command,
        ))
        events = events + [appended[-1]]
    return appended


def mark_execution_started(db: Database, tenant_id: str, user_id: str, run_id: str,
                           *, engine: str = "reasoning.execution") -> dict | None:
    """Append actual start only when the execution lease has been acquired."""
    record = get(db, tenant_id, user_id, run_id)
    if record is None:
        return None
    events = _trace_events(db, tenant_id, user_id, run_id)
    planned = _latest_event(events, "planned")
    if planned is None:
        return None
    existing = next(
        (event for event in reversed(events)
         if event["event_type"] == "executed"
         and event.get("caused_by_event_id") == planned["event_id"]),
        None,
    )
    if existing is not None:
        return existing
    args = {"run_record": _safe_snapshot(record)}
    payload = {
        "capability": planned["payload"]["capability"], "attempt": 1, "engine": engine,
        "started_at": now_iso(), "actual_args": args,
        "actual_args_hash": run_events.canonical_hash(args), "status": "started",
    }
    command = _command(
        record, event_type="executed", payload=payload, trace_id=planned["trace_id"],
        invocation_id=planned["invocation_id"], turn_id=planned.get("turn_id"),
        revision=planned.get("working_set_revision"), occurred_at=payload["started_at"],
        caused_by=planned["event_id"], legacy=bool(planned["origin"]["kind"] == "legacy_migration"),
        source_id=f"{run_id}:execution_started",
        parent_invocation_id=planned.get("parent_invocation_id"),
    )
    return run_events.append_trace_event(db, tenant_id=tenant_id, user_id=user_id, event=command)


def acquire_execution_lease(db: Database, tenant_id: str, user_id: str, run_id: str,
                            *, worker_id: str, lease_ttl_s: int = 300) -> dict | None:
    """Claim one plan revision through the 041 idempotency conflict gate.

    Competing workers compute the same revision-scoped key. Only the first append
    succeeds; a different lease body for that key conflicts without consuming seq.
    """
    record = get(db, tenant_id, user_id, run_id)
    if record is None:
        return None
    plan = dict(record.get("plan") or {})
    status = str(plan.get("status") or "queued")
    if status in {"completed", "degraded", "failed", "cancelled", "canceled", "cancelling"}:
        return None
    owner = worker_id or "worker_default"
    now = datetime.now(timezone.utc)
    now_text = now.isoformat(timespec="seconds")
    lease = dict(plan.get("execution_lease") or {})
    if lease.get("owner") == owner and str(lease.get("expires_at") or "") > now_text:
        return record
    if lease.get("owner") and lease.get("owner") != owner \
            and str(lease.get("expires_at") or "") > now_text:
        return None
    events = _trace_events(db, tenant_id, user_id, run_id)
    revision = _next_revision(events)
    plan_version = str(plan.get("plan_version") or "legacy")
    plan["status"] = "running"
    plan["updated_at"] = now_text
    plan["execution_lease"] = {
        "owner": owner, "plan_version": plan_version,
        "acquired_at": now_text,
        "expires_at": (now + timedelta(seconds=max(10, int(lease_ttl_s)))).isoformat(timespec="seconds"),
    }
    updated = {**record, "plan": plan, "status": "running"}
    trace_id = _run_trace_id(updated)
    command = _planned_command(
        updated, trace_id=trace_id, events=events, snapshot_kind="execution_lease",
        legacy=False, revision=revision,
    )
    command["idempotency_key"] = "runrecord.lease." + hashlib.sha256(
        f"{trace_id}\0{revision}\0{plan_version}".encode("utf-8")
    ).hexdigest()
    try:
        run_events.append_trace_event(db, tenant_id=tenant_id, user_id=user_id, event=command)
    except run_events.TraceEventError as exc:
        if exc.code == "idempotency_conflict":
            return None
        raise
    return updated


def record_delivery(db: Database, tenant_id: str, user_id: str, run_id: str, *,
                    kind: str, ref_id: str, answer_version: int) -> dict | None:
    """Record an existing immutable answer snapshot as a typed observed delivery."""
    events = _trace_events(db, tenant_id, user_id, run_id)
    for existing in events:
        if existing["event_type"] != "observed":
            continue
        for observation in existing["payload"].get("observations") or []:
            typed = observation.get("typed_payload") or {}
            if typed.get("delivery_kind") == kind and str(typed.get("ref_id") or "") == ref_id:
                return existing
    executed = _latest_event(events, "executed")
    if executed is None or kind not in {"answer_snapshot_ready", "answer_ready"}:
        return None
    record = get(db, tenant_id, user_id, run_id)
    if record is None:
        return None
    typed = {"delivery_kind": kind, "ref_id": ref_id, "answer_version": int(answer_version)}
    content_hash = run_events.canonical_hash(typed)
    payload = {
        "executed_event_id": executed["event_id"],
        "observations": [{
            "evidence": {"kind": "artifact", "id": f"artifact_{ref_id}", "content_hash": content_hash},
            "observation_type": "tool_output", "source_id": ref_id, "content_hash": content_hash,
            "validity": "valid", "semantic_status": "succeeded", "typed_payload": typed,
            "artifact_refs": [{"kind": "artifact", "id": f"artifact_{ref_id}", "content_hash": content_hash}],
        }],
        "coverage_delta": [],
    }
    command = _command(
        record, event_type="observed", payload=payload, trace_id=executed["trace_id"],
        invocation_id=executed["invocation_id"], turn_id=executed.get("turn_id"),
        revision=executed.get("working_set_revision"), occurred_at=now_iso(),
        caused_by=executed["event_id"], legacy=bool(executed["origin"]["kind"] == "legacy_migration"),
        source_id=f"{run_id}:{kind}", parent_invocation_id=executed.get("parent_invocation_id"),
        key_suffix=ref_id,
    )
    try:
        return run_events.append_trace_event(db, tenant_id=tenant_id, user_id=user_id, event=command)
    except run_events.TraceEventError as exc:
        # Async execution finishes the run inside core.handle_turn before the
        # answer snapshot exists.  The durable snapshot/answer record is still
        # written; reopening a finished trace is forbidden by the 041 transition
        # contract, so the delivery projection is simply not appended post-finish.
        if getattr(exc, "code", "") == "invalid_trace_transition":
            return None
        raise


def _replay_bundle(record: dict, var_dir: str | Path | None) -> None:
    if not var_dir:
        return
    target = Path(var_dir) / "agent_runs"
    target.mkdir(parents=True, exist_ok=True)
    (target / f"{record['run_id']}.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def write(db: Database, record: dict, *, var_dir: str | Path | None = None) -> dict:
    """Translate a RunRecord command into 041 events; never update the old table."""
    run_id = str(record.get("run_id") or "")
    if not run_id.startswith("run_"):
        raise ValueError("run_id 必须以 run_ 开头")
    tenant_id, user_id = str(record.get("tenant_id") or ""), str(record.get("user_id") or "")
    if not tenant_id or not user_id:
        raise ValueError("run record requires tenant_id and user_id")
    trace_id = _run_trace_id(record)
    events = _trace_events(db, tenant_id, user_id, run_id)
    legacy_record = _legacy_get(db, tenant_id, user_id, run_id)
    legacy = bool(legacy_record and not events)
    if legacy_record and not record.get("created_at"):
        record["created_at"] = legacy_record.get("created_at")
    if legacy_record and legacy_record.get("async_context") and not record.get("async_context"):
        record["async_context"] = legacy_record["async_context"]
    if events:
        current = _latest_snapshot(events)
        if current is not None and run_events.canonical_hash(current) == run_events.canonical_hash(record):
            _replay_bundle(record, var_dir)
            return record

    executed = _latest_event(events, "executed")
    terminal = str((record.get("plan") or {}).get("status") or "") in {
        "completed", "degraded", "failed", "cancelled", "canceled",
    }
    needs_accept = not events and not legacy_record
    if terminal and executed is not None:
        _append_terminal(db, record, trace_id=trace_id, events=events, legacy=False)
    else:
        if needs_accept:
            accepted = _append_planned(db, record, trace_id=trace_id, events=events,
                                       snapshot_kind="run_accepted", legacy=False)
            events = events + [accepted]
        _append_planned(
            db, record, trace_id=trace_id, events=events,
            snapshot_kind="plan_created" if needs_accept else "plan_updated",
            legacy=legacy,
        )
        if terminal:
            events = _trace_events(db, tenant_id, user_id, run_id)
            _append_terminal(db, record, trace_id=trace_id, events=events, legacy=legacy)
    _replay_bundle(record, var_dir)
    return record


def patch(db: Database, tenant_id: str, user_id: str, run_id: str, **fields) -> dict | None:
    """Append a new plan/terminal snapshot instead of updating RunRecord history."""
    record = get(db, tenant_id, user_id, run_id)
    if not record:
        return None
    updated = {**record, **fields}
    updated.setdefault("created_at", record.get("created_at"))
    return write(db, updated)


#: 任务终态 → 运行记录终态。任务与运行记录是同一次执行的两个视角：
#: 任务落了终态而记录停在 running，报告页就会永远显示"执行中"（2026-10-26 实测）。
_TASK_TO_RUN_STATUS = {"succeeded": "completed", "failed": "failed", "canceled": "canceled"}
_STEP_TERMINAL = {"succeeded", "failed", "skipped", "degraded"}


def sync_task_status(db: Database, *, tenant_id: str, user_id: str, task_id: str,
                     status: str) -> int:
    """Append task-terminal snapshots for every matching 041/legacy run."""
    target = _TASK_TO_RUN_STATUS.get(status)
    if not target or not task_id:
        return 0
    changed = 0
    for record in _records_for_task(db, tenant_id, user_id, task_id):
        plan = dict(record.get("plan") or {})
        if str(plan.get("status") or "") in ("completed", "failed", "canceled", "cancelled", "degraded"):
            continue
        plan["status"] = target
        plan["updated_at"] = now_iso()
        step_state = ("succeeded" if target == "completed"
                      else "failed" if target == "failed" else "skipped")
        plan_steps = []
        for step in plan.get("steps") or []:
            step = dict(step)
            if str(step.get("status") or "pending") not in _STEP_TERMINAL:
                step["status"] = step_state
            plan_steps.append(step)
        if plan_steps:
            plan["steps"] = plan_steps
        steps = []
        for step in record.get("steps") or []:
            step = dict(step)
            if str(step.get("status") or "pending") not in _STEP_TERMINAL:
                step["status"] = step_state
            steps.append(step)
        patch(db, tenant_id, user_id, str(record["run_id"]), status=target,
              plan=plan, steps=steps)
        changed += 1
    return changed


def get(db: Database, tenant_id: str, user_id: str, run_id: str) -> dict | None:
    events = _trace_events(db, tenant_id, user_id, run_id)
    snapshot = _latest_snapshot(events)
    return snapshot if snapshot is not None else _legacy_get(db, tenant_id, user_id, run_id)


def _all_records(db: Database, tenant_id: str, user_id: str) -> list[dict]:
    rows = db.query(
        "SELECT DISTINCT trace_id FROM agent_run_events WHERE tenant_id = ? AND user_id = ?"
        " AND trace_id IS NOT NULL",
        (tenant_id, user_id),
    )
    traced_ids: set[str] = set()
    records: list[dict] = []
    for row in rows:
        trace_id = str(dict(row)["trace_id"])
        events: list[dict] = []
        after = 0
        while True:
            page = run_events.read_trace(
                db, tenant_id, user_id, trace_id, after_seq=after, limit=1000,
            )
            if not page:
                break
            events.extend(page)
            after = int(page[-1]["seq"])
            if len(page) < 1000:
                break
        record = _latest_snapshot(events)
        if record is not None:
            records.append(record)
            traced_ids.add(str(record["run_id"]))
    legacy_rows = db.query(
        "SELECT run_id, record_json FROM agent_run_records WHERE tenant_id = ? AND user_id = ?",
        (tenant_id, user_id),
    )
    for row in legacy_rows:
        data = dict(row)
        if str(data["run_id"]) in traced_ids:
            continue
        try:
            records.append(json.loads(data["record_json"]))
        except (TypeError, ValueError):
            continue
    records.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return records


def latest_for_task(db: Database, tenant_id: str, user_id: str, task_id: str) -> dict | None:
    return next((record for record in _all_records(db, tenant_id, user_id)
                 if str(record.get("task_id") or "") == task_id), None)


def _records_for_task(db: Database, tenant_id: str, user_id: str, task_id: str) -> list[dict]:
    return [record for record in _all_records(db, tenant_id, user_id)
            if str(record.get("task_id") or "") == task_id]


def list_runs(db: Database, tenant_id: str, user_id: str, *, limit: int = 50) -> list[dict]:
    records = _all_records(db, tenant_id, user_id)
    out = []
    for record in records[:max(1, min(int(limit or 50), 200))]:
        out.append({
            "run_id": record["run_id"], "task_id": str(record.get("task_id") or ""),
            "conversation_id": str(record.get("conversation_id") or ""),
            "status": str(record.get("status") or (record.get("plan") or {}).get("status")
                          or "completed"),
            "created_at": record.get("created_at"),
        })
    return out


def pending_async_records(db: Database) -> list[dict]:
    """Read queued async records from 041, with old rows as legacy fallback only."""
    owners = db.query(
        "SELECT DISTINCT tenant_id, user_id FROM agent_run_events WHERE trace_id IS NOT NULL"
        " UNION SELECT tenant_id, user_id FROM agent_run_records"
    )
    pending: list[dict] = []
    for row in owners:
        owner = dict(row)
        for record in _all_records(db, str(owner["tenant_id"]), str(owner["user_id"])):
            status = str((record.get("plan") or {}).get("status") or "")
            if status not in {"queued", "running", "cancelling"}:
                continue
            if record.get("async_context") and not record.get("task_id"):
                pending.append(record)
    pending.sort(key=lambda item: str(item.get("created_at") or ""))
    return pending


def last_event_seq(db: Database, tenant_id: str, user_id: str, run_id: str) -> int:
    row = db.one(
        "SELECT COALESCE(MAX(seq), 0) AS last_seq FROM agent_run_events"
        " WHERE run_id = ? AND tenant_id = ? AND user_id = ? AND trace_id IS NOT NULL",
        (_event_run_id({"run_id": run_id}), tenant_id, user_id),
    )
    legacy_seq = int(dict(row)["last_seq"] if row else 0)
    return legacy_seq or run_events.last_seq(db, tenant_id, user_id, run_id)


def _compat_event(event: dict) -> dict:
    payload = event.get("payload") or {}
    snapshot = _snapshot_from_event(event) or {}
    plan = snapshot.get("plan") or {}
    event_type = event["event_type"]
    if event_type == "planned":
        args = payload.get("requested_args") or {}
        kind = str(args.get("snapshot_kind") or "plan_updated")
        if str(plan.get("status") or "") == "cancelling":
            kind = "cancellation_requested"
        old_payload = {
            "plan_version": plan.get("plan_version") or plan.get("version") or 1,
            "status": plan.get("status") or "queued",
        }
    elif event_type == "executed":
        kind, old_payload = "task_started", {"status": "running"}
    elif event_type == "observed":
        observations = payload.get("observations") or []
        typed = (observations[0].get("typed_payload") if observations else {}) or {}
        kind = str(typed.get("delivery_kind") or "observation_recorded")
        old_payload = dict(typed)
    elif event_type == "rejected":
        kind = "claim.ceiling_rejected"
        old_payload = {"code": (payload.get("reason") or {}).get("code") or "rejected"}
    elif event_type == "revised":
        kind, old_payload = "plan_revised", dict(payload.get("changes") or {})
    else:
        scope = payload.get("scope")
        if scope == "invocation":
            kind = "task_completed"
        else:
            kind = {
                "succeeded": "run_completed", "partial": "run_degraded",
                "failed": "run_failed", "cancelled": "run_cancelled",
            }.get(payload.get("status"), "run_failed")
        old_payload = {
            "status": plan.get("status") or payload.get("status"),
            "code": (payload.get("terminal_reason") or {}).get("code") or "",
        }
        if snapshot.get("error_summary"):
            old_payload["message"] = snapshot["error_summary"]
    return {
        "schema_version": "reasoning.run_event@1", "event_id": event["event_id"],
        "run_id": event["run_id"], "seq": int(event["seq"]), "type": kind,
        "round_index": None, "payload": old_payload, "created_at": event["recorded_at"],
    }


def compat_events(db: Database, tenant_id: str, user_id: str, run_id: str, *,
                  after_seq: int = 0, limit: int = 500) -> list[dict]:
    """Project 041 events into the frozen reasoning.run_event@1 API shape."""
    events = _trace_events(db, tenant_id, user_id, run_id)
    if not events:
        return run_events.list_events(
            db, tenant_id, user_id, run_id, after_seq=after_seq, limit=limit,
        )
    matched = [event for event in events if int(event["seq"]) > max(0, int(after_seq))]
    projected = []
    for event in matched[:max(1, min(int(limit), 1000))]:
        item = _compat_event(event)
        item["run_id"] = run_id
        projected.append(item)
    return projected


def new_run_id() -> str:
    return gen_id("run_")


# ---------------------------------------------------------------------------
# 041 T015 · deterministic read-only projection of legacy RunRecord snapshots.
# These events are migration views, not proof of historical execution. Physical
# backfill is intentionally not performed here.
# ---------------------------------------------------------------------------
_LEGACY_MIGRATION_ID = "legacy_run_record@1"
_LEGACY_UNKNOWN_TIME = "1970-01-01T00:00:00Z"


def _legacy_loss(code: str, source_path: str, policy: str = "null_not_fabricated") -> dict:
    return {"code": code, "source_path": source_path, "policy": policy}


def _legacy_origin(record: dict, source_id: str, source_seq: int,
                   losses: list[dict]) -> dict:
    return {
        "kind": "legacy_migration", "source": "agent_run_record",
        "source_id": source_id, "source_run_id": str(record["run_id"]),
        "source_seq": source_seq, "migration_id": _LEGACY_MIGRATION_ID,
        "losses": losses,
    }


def _legacy_base_losses(source_path: str) -> list[dict]:
    return [
        _legacy_loss("turn_id_unavailable", f"{source_path}.turn_id"),
        _legacy_loss("working_set_revision_unavailable", f"{source_path}.working_set_revision"),
        _legacy_loss("invocation_id_unavailable", f"{source_path}.invocation_id"),
        _legacy_loss("parent_invocation_id_unavailable", f"{source_path}.parent_invocation_id"),
        _legacy_loss("idempotency_key_synthesized", source_path, "original_preserved"),
        _legacy_loss("occurred_at_approximated", f"{source_path}.created_at"),
        _legacy_loss("prompt_or_raw_payload_already_dropped", source_path, "summary_only"),
    ]


def _legacy_event(record: dict, *, trace_id: str, event_type: str, source_id: str,
                  source_seq: int, occurred_at: str, payload: dict,
                  invocation_id: str | None, parent_invocation_id: str | None,
                  caused_by_event_id: str | None, extra_losses: list[dict] | None = None) -> dict:
    tenant_id, user_id = str(record["tenant_id"]), str(record["user_id"])
    run_id = str(record["run_id"])
    stable = f"{tenant_id}\0{user_id}\0{trace_id}\0{source_id}\0{event_type}\0{source_seq}"
    digest = hashlib.sha256(stable.encode("utf-8")).hexdigest()
    event = {
        "schema_version": run_events.TRACE_CONTRACT_VERSION,
        "trace_id": trace_id,
        "event_id": f"evt_legacy_{digest[:24]}",
        "seq": source_seq,
        "event_type": event_type,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "run_id": run_id,
        "turn_id": None,
        "invocation_id": invocation_id,
        "parent_invocation_id": parent_invocation_id,
        "working_set_revision": None,
        "idempotency_key": f"legacy.runrecord.{digest}",
        "occurred_at": occurred_at,
        "recorded_at": occurred_at,
        "caused_by_event_id": caused_by_event_id,
        "producer": {"component": "run_record.legacy_adapter", "version": "1"},
        "origin": _legacy_origin(
            record, source_id, source_seq,
            _legacy_base_losses(source_id) + list(extra_losses or []),
        ),
        "payload": payload,
    }
    event["request_hash"] = run_events.trace_request_hash(event)
    return event


def _legacy_trace_id(record: dict) -> str:
    stable = f"{record['tenant_id']}\0{record['user_id']}\0{record['run_id']}"
    return "trc_legacy_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _legacy_invocation_id(record: dict, step_id: str) -> str:
    stable = f"{record['run_id']}\0{step_id}"
    return "call_legacy_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _legacy_planned_payload(status: str) -> dict:
    text = {
        "pending": ("旧快照只有待执行状态。", "The legacy snapshot contains only a pending step."),
        "running": ("旧快照只有 running 终态，精确开始不可恢复。",
                    "The legacy snapshot says running; its exact start is unrecoverable."),
        "planned": ("旧 RunRecord 计划快照。", "Legacy RunRecord plan snapshot."),
    }.get(status, ("旧 RunRecord 步骤快照。", "Legacy RunRecord step snapshot."))
    return {
        "capability": None, "requested_args": None, "requested_args_hash": None,
        "why": {"zh": text[0], "en": text[1]}, "expected_evidence_gain": None,
        "planned_cost": None, "coverage_intent": [], "permission": "read",
        "confirmation": {
            "required": False, "status": "not_required", "confirmed_by": None,
            "confirmed_at": None, "reason_code": None,
        },
        "plan_status": "proposed", "plan_revision": 1,
    }


def _legacy_reason(code: str, zh: str, en: str, evidence_refs: list[dict] | None = None) -> dict:
    return {
        "code": code, "text": {"zh": zh, "en": en},
        "evidence_refs": list(evidence_refs or []),
    }


def _legacy_evidence_refs(record: dict) -> list[dict]:
    refs = []
    for observation_id in record.get("evidence_ids") or []:
        value = str(observation_id)
        if value.startswith("obs_") and len(value) > 4:
            refs.append({"kind": "observation", "id": value})
    return refs[:256]


def _legacy_usage(cost: dict, *, usage_available: bool = True) -> dict:
    usage = {name: None for name in run_events.USAGE_DIMENSIONS}
    unknown = set(run_events.USAGE_DIMENSIONS)
    mapping = {
        "model_calls": ("calls", "call_count", "model_calls"),
        "input_tokens": ("input_tokens",),
        "output_tokens": ("output_tokens",),
        "cpu_s": ("cpu_s",),
        "wall_s": ("wall_s",),
        "decoded_frames": ("decoded_frames",),
        "storage_bytes": ("storage_bytes",),
    }
    for dimension, keys in mapping.items():
        for key in keys:
            if key not in cost or cost.get(key) is None:
                continue
            if dimension in {"input_tokens", "output_tokens"} and not usage_available:
                continue
            value = cost[key]
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                usage[dimension] = value
                unknown.discard(dimension)
            break
    usage["unknown_dimensions"] = [
        name for name in run_events.USAGE_DIMENSIONS if name in unknown
    ]
    return usage


def _legacy_actual_cost(record: dict, *, entry_id: str, capability_id: str = "agent.run") -> dict:
    cost = dict(record.get("cost") or {})
    reasoning_cost = dict((record.get("plan") or {}).get("reasoning", {}).get("cost") or {})
    # The 011 record schema uses numeric zero defaults. Newer reasoning cost data
    # is authoritative when present and uses null to distinguish unknown usage.
    cost.update(reasoning_cost)
    available = cost.get("usage_available", True) is not False
    totals = _legacy_usage(cost, usage_available=available)
    versions = dict(record.get("versions") or {})
    entry = {
        "entry_id": entry_id,
        "kind": "direct_model" if versions.get("model") not in (None, "", "none") else "tool",
        "capability_id": capability_id,
        "model_profile_id": str(versions.get("model") or "") or None,
        "prompt_version": str(versions.get("prompt") or "") or None,
        "usage": dict(totals),
    }
    amount = cost.get("amount") if available else None
    return {
        "entries": [entry], "totals": totals, "budget_left": None,
        "money": {
            "amount": amount if isinstance(amount, (int, float)) and amount >= 0 else None,
            "currency": str(cost.get("currency") or "") or None,
        },
    }


def project_legacy_record(record: dict) -> list[dict]:
    """Project the *current* legacy snapshot without inventing state transitions.

    Pending/running steps stay planned, skipped steps become pre-execution
    rejections, and terminal steps become loss-aware invocation finishes with no
    fabricated exact start or actual cost. No event is written to the database.
    """
    required = {"run_id", "tenant_id", "user_id", "plan", "steps", "created_at"}
    if not required.issubset(record):
        raise ValueError("invalid legacy RunRecord snapshot")
    trace_id = _legacy_trace_id(record)
    plan = dict(record.get("plan") or {})
    created_at = str(record.get("created_at") or plan.get("created_at") or _LEGACY_UNKNOWN_TIME)
    occurred_at = str(plan.get("updated_at") or created_at)
    events: list[dict] = []
    run_invocation = _legacy_invocation_id(record, "run")

    def add(event_type: str, source_id: str, payload: dict, *, at: str = occurred_at,
            invocation_id: str | None, parent_invocation_id: str | None = None,
            caused_by_event_id: str | None = None, losses: list[dict] | None = None) -> dict:
        event = _legacy_event(
            record, trace_id=trace_id, event_type=event_type, source_id=source_id,
            source_seq=len(events) + 1, occurred_at=at, payload=payload,
            invocation_id=invocation_id, parent_invocation_id=parent_invocation_id,
            caused_by_event_id=caused_by_event_id, extra_losses=losses,
        )
        events.append(event)
        return event

    run_plan = add(
        "planned", str(record["run_id"]), _legacy_planned_payload("planned"),
        at=created_at, invocation_id=run_invocation,
        losses=[_legacy_loss("planned_arguments_unavailable", "$.plan", "summary_only")],
    )
    step_causes: dict[str, str] = {}
    for index, step in enumerate(record.get("steps") or []):
        step_id = str(step.get("step_id") or f"step_{index + 1}")
        status = str(step.get("status") or "pending")
        if status not in {"pending", "running", "succeeded", "failed", "skipped", "degraded"}:
            raise ValueError(f"unsupported RunRecord step status: {status}")
        invocation_id = _legacy_invocation_id(record, step_id)
        planned = add(
            "planned", f"{record['run_id']}/{step_id}:planned",
            _legacy_planned_payload(status), at=created_at,
            invocation_id=invocation_id, parent_invocation_id=run_invocation,
            losses=[_legacy_loss("planned_arguments_unavailable", f"$.steps[{index}]", "summary_only")],
        )
        step_causes[step_id] = planned["event_id"]
        observations = [str(value) for value in step.get("observation_ids") or []]
        refs = [{"kind": "observation", "id": value} for value in observations
                if value.startswith("obs_") and len(value) > 4]
        result = {
            "source_status": status,
            "latency_ms": float(step.get("latency_ms") or 0.0),
            "observation_ids": observations,
            "error_code": str(step.get("error_code") or ""),
        }
        source_path = f"$.steps[{index}]"
        if status == "skipped":
            add(
                "rejected", f"{record['run_id']}/{step_id}:rejected",
                {
                    "rejection_kind": "pre_execution",
                    "reason": _legacy_reason(
                        "legacy_step_skipped", "旧步骤被跳过，未执行。",
                        "The legacy step was skipped and was not executed.", refs,
                    ),
                    "state_effect": "not_executed", "late_result": None,
                },
                invocation_id=invocation_id, parent_invocation_id=run_invocation,
                caused_by_event_id=planned["event_id"],
                losses=[_legacy_loss("actual_arguments_unavailable", source_path),
                        _legacy_loss("actual_cost_unavailable", source_path, "unknown_not_zero")],
            )
        elif status in {"succeeded", "failed", "degraded"}:
            terminal_status = "succeeded" if status == "succeeded" else "failed"
            terminal_reason = None
            degradations = []
            if status == "failed":
                terminal_reason = _legacy_reason(
                    "legacy_step_failed", "旧步骤失败；精确开始与成本不可恢复。",
                    "The legacy step failed; its exact start and cost are unrecoverable.", refs,
                )
            elif status == "degraded":
                terminal_reason = _legacy_reason(
                    "legacy_step_degraded", "旧步骤降级完成；按调用失败保守投影，原始 degraded 保留。",
                    "The legacy step was degraded; conservatively projected as failed with the source state preserved.",
                    refs,
                )
                degradations.append(_legacy_reason(
                    "legacy_step_degraded", "旧步骤降级完成；按调用失败保守投影，原始 degraded 保留。",
                    "The legacy step was degraded; conservatively projected as failed with the source state preserved.",
                    refs,
                ))
            add(
                "finished", f"{record['run_id']}/{step_id}:finished",
                {
                    "scope": "invocation", "attempt": int(step.get("attempt") or 1),
                    "status": terminal_status, "started_at": None, "ended_at": occurred_at,
                    "actual_cost": None, "coverage_refs": [], "evidence_refs": refs,
                    "terminal_reason": terminal_reason, "degradations": degradations,
                    "result": result,
                },
                invocation_id=invocation_id, parent_invocation_id=run_invocation,
                caused_by_event_id=planned["event_id"],
                losses=[
                    _legacy_loss("actual_arguments_unavailable", source_path),
                    _legacy_loss("actual_cost_unavailable", source_path, "unknown_not_zero"),
                    _legacy_loss("coverage_unavailable", source_path),
                    _legacy_loss("occurred_at_approximated", f"{source_path}.latency_ms"),
                    _legacy_loss("plan_execution_ambiguous", source_path, "summary_only"),
                ],
            )
        elif status == "running":
            events[-1]["origin"]["losses"].append(
                _legacy_loss("plan_execution_ambiguous", source_path, "summary_only")
            )
            events[-1]["request_hash"] = run_events.trace_request_hash(events[-1])

    plan_status = str(plan.get("status") or "")
    if plan_status in {"completed", "degraded", "failed", "canceled", "cancelled"}:
        status = {
            "completed": "succeeded", "degraded": "partial", "failed": "failed",
            "canceled": "cancelled", "cancelled": "cancelled",
        }[plan_status]
        refs = _legacy_evidence_refs(record)
        reason = None
        if status != "succeeded":
            reason = _legacy_reason(
                "legacy_run_terminal", "旧运行终态来自当前快照，被覆盖的历史不可恢复。",
                "The legacy run terminal comes from the current snapshot; overwritten history is unrecoverable.",
                refs,
            )
        add(
            "finished", f"{record['run_id']}:run_finished",
            {
                "scope": "run", "attempt": None, "status": status, "started_at": None,
                "ended_at": occurred_at,
                "actual_cost": _legacy_actual_cost(
                    record, entry_id="cost_legacy_" + hashlib.sha256(
                        str(record["run_id"]).encode("utf-8")
                    ).hexdigest()[:24],
                ),
                "coverage_refs": [], "evidence_refs": refs,
                "terminal_reason": reason, "degradations": [],
                "result": {"source_status": plan_status, "step_count": len(record.get("steps") or [])},
            },
            invocation_id=None, caused_by_event_id=run_plan["event_id"],
            losses=[
                _legacy_loss("cost_attribution_unavailable", "$.cost", "summary_only"),
                _legacy_loss("coverage_unavailable", "$.plan"),
                _legacy_loss("plan_execution_ambiguous", "$.plan", "summary_only"),
            ],
        )
    return events
