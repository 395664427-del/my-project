"""运行记录：DB（API 进程）与 JSONL（引擎子进程）两种落点（FR-039/045）。

引擎跑在独立子进程，**没有 DB 连接**，所以它只写 `agent_run.jsonl`；主进程在任务
结束（成功/失败/取消）时读取并导入 `agent_runs/agent_steps/agent_decisions`。
两边用同一个事件形状，避免"引擎记一套、平台记另一套"。

记录里只放摘要：工具名、耗时、状态、计数。完整 prompt、工具原文与凭证不落盘
（FR-029 / 宪法 Principle VIII）。
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .. import run_events

if TYPE_CHECKING:  # pragma: no cover
    from ..db import Database

VALID_STATUS = ("running", "succeeded", "failed", "degraded")
VALID_STEP_KIND = ("model", "tool", "stage", "decision")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_run_id(prefix: str = "run") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _clip(value: Any, limit: int = 500) -> str:
    return str(value or "")[:limit]


def _json_dict(value: Any, limit: int = 4000) -> str:
    try:
        raw = json.dumps(value or {}, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        raw = "{}"
    return raw[:limit]


@dataclass
class RunRecord:
    id: str
    role: str
    engine_path: str
    tenant_id: str = ""
    user_id: str = ""
    task_id: str = ""
    conversation_id: str = ""
    sdk_version: str = ""
    model: str = ""
    model_tier: str = "fast"
    prompt_version: str = ""
    pack: str = ""
    status: str = "running"
    failure_reason: str = ""
    usage: dict | None = None
    started_at: str = ""
    ended_at: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id, "role": self.role, "engine_path": self.engine_path,
            "tenant_id": self.tenant_id, "user_id": self.user_id,
            "task_id": self.task_id, "conversation_id": self.conversation_id,
            "sdk_version": self.sdk_version, "model": self.model,
            "model_tier": self.model_tier, "prompt_version": self.prompt_version,
            "pack": self.pack, "status": self.status,
            "failure_reason": self.failure_reason, "usage": self.usage or {},
            "started_at": self.started_at or now_iso(), "ended_at": self.ended_at,
        }


def _runlog_runtime_trace_id(record: RunRecord) -> str:
    stable = f"{record.tenant_id}\0{record.user_id}\0{record.id}"
    return "trc_runlog_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _runlog_public_run_id(run_id: str) -> str:
    if run_id.startswith("run_"):
        return run_id
    return "run_legacy_" + hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:24]


def _runlog_adapter_command(run: dict, *, tenant_id: str, user_id: str, event_type: str,
                            payload: dict, trace_id: str, invocation_id: str | None,
                            turn_id: str | None, revision: int | None, occurred_at: str,
                            caused_by: str | None, legacy: bool, source: str,
                            source_id: str, key_suffix: str = "") -> dict:
    digest = hashlib.sha256(run_events.canonical_bytes({
        "trace": trace_id, "type": event_type, "payload": payload,
        "invocation": invocation_id, "cause": caused_by, "suffix": key_suffix,
    })).hexdigest()
    if legacy:
        origin = {
            "kind": "legacy_migration", "source": source, "source_id": source_id,
            "source_run_id": str(run.get("source_run_id") or run.get("id") or run.get("run_id") or ""), "source_seq": 1,
            "migration_id": _RUNLOG_MIGRATION_ID,
            "losses": _runlog_base_losses(source, source_id, str(run.get("sdk_version") or "")),
        }
    else:
        origin = {
            "kind": "runtime", "source": "runtime", "source_id": None,
            "source_run_id": None, "source_seq": None, "migration_id": None, "losses": [],
        }
    return {
        "schema_version": run_events.TRACE_CONTRACT_VERSION,
        "trace_id": trace_id, "event_type": event_type,
        "tenant_id": tenant_id, "user_id": user_id,
        "run_id": str(run.get("id") or run.get("run_id") or ""), "turn_id": turn_id,
        "invocation_id": invocation_id, "parent_invocation_id": None,
        "working_set_revision": revision, "idempotency_key": f"runlog.{digest}",
        "occurred_at": occurred_at, "caused_by_event_id": caused_by,
        "producer": {"component": "harness.runlog.adapter", "version": "1"},
        "origin": origin, "payload": payload,
    }


def _runlog_turn_id(trace_id: str, record: RunRecord) -> str:
    stable = f"{trace_id}\0{record.conversation_id or record.id}"
    return "turn_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _runlog_method(record: RunRecord, args: dict) -> dict:
    role = "".join(ch if ch.isalnum() or ch in "_.-" else "-" for ch in record.role.lower())
    if not role or not role[0].isalpha():
        role = "agent"
    return {
        "capability_id": f"agent.{role}", "capability_version": record.sdk_version or "unknown",
        "provider_id": record.engine_path, "provider_version": record.sdk_version or "unknown",
        "parameters_hash": run_events.canonical_hash(args),
    }


def _runlog_planned_runtime(record: RunRecord) -> tuple[dict, dict]:
    args = {"run": record.as_dict(), "snapshot_kind": "run_start"}
    unknown = _runlog_usage({})
    payload = {
        "capability": _runlog_method(record, args), "requested_args": args,
        "requested_args_hash": run_events.canonical_hash(args),
        "why": {"zh": "受理一次 Harness 运行。", "en": "Accept one Harness run."},
        "expected_evidence_gain": {
            "zh": "记录真实运行配置，随后由 executed 单独证明开始。",
            "en": "Record the real run configuration; executed separately proves the start.",
        },
        "planned_cost": {
            "estimated_usage": unknown, "estimated_budget_left": None,
            "money": {"amount": None, "currency": None},
        },
        "coverage_intent": [], "permission": "spend" if record.model else "read",
        "confirmation": {
            "required": False, "status": "not_required", "confirmed_by": None,
            "confirmed_at": None, "reason_code": None,
        },
        "plan_status": "approved", "plan_revision": 1,
    }
    return payload, args


def _runlog_observed_payload(executed: dict, typed: dict, *, evidence_id: str,
                             refs: list[dict] | None = None) -> dict:
    content_hash = run_events.canonical_hash(typed)
    return {
        "executed_event_id": executed["event_id"],
        "observations": [{
            "evidence": {"kind": "observation", "id": evidence_id, "content_hash": content_hash},
            "observation_type": "tool_output", "source_id": str(typed.get("name") or typed.get("subject") or ""),
            "content_hash": content_hash, "validity": "valid",
            "semantic_status": "failed" if typed.get("status") not in (None, "ok", "succeeded") else "succeeded",
            "typed_payload": typed, "artifact_refs": list(refs or []),
        }],
        "coverage_delta": [],
    }


def _runlog_terminal_reason(code: str, zh: str, en: str) -> dict:
    return {"code": code, "text": {"zh": zh, "en": en}, "evidence_refs": []}


def _runlog_runtime_usage(record: RunRecord, usage: dict, ended_at: str) -> dict:
    values = dict(usage)
    try:
        started = datetime.fromisoformat(record.started_at.replace("Z", "+00:00"))
        ended = datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
        values["wall_s"] = max(0.0, (ended - started).total_seconds())
    except (TypeError, ValueError):
        pass
    return values


class DbRunLog:
    """平台进程的运行记录写入器。"""

    def __init__(self, db: "Database") -> None:
        self.db = db
        self._records: dict[str, RunRecord] = {}

    def start(self, record: RunRecord) -> str:
        if not record.tenant_id or not record.user_id:
            raise ValueError("agent run requires tenant_id and user_id")
        self._records[record.id] = record
        trace_id = _runlog_runtime_trace_id(record)
        turn_id = _runlog_turn_id(trace_id, record)
        invocation_id = "call_" + hashlib.sha256(
            f"{trace_id}\0{record.id}".encode("utf-8")
        ).hexdigest()[:24]
        planned, args = _runlog_planned_runtime(record)
        run = {**record.as_dict(), "id": _runlog_public_run_id(record.id),
               "source_run_id": record.id}
        planned_event = run_events.append_trace_event(
            self.db, tenant_id=record.tenant_id, user_id=record.user_id,
            event=_runlog_adapter_command(
                run, tenant_id=record.tenant_id, user_id=record.user_id,
                event_type="planned", payload=planned, trace_id=trace_id,
                invocation_id=invocation_id, turn_id=turn_id, revision=1,
                occurred_at=record.started_at or now_iso(), caused_by=None,
                legacy=False, source="runtime", source_id=f"{record.id}:run_start",
            ),
        )
        started_at = record.started_at or now_iso()
        record.started_at = started_at
        executed = {
            "capability": planned["capability"], "attempt": 1, "engine": record.engine_path,
            "started_at": started_at, "actual_args": args,
            "actual_args_hash": run_events.canonical_hash(args), "status": "started",
        }
        run_events.append_trace_event(
            self.db, tenant_id=record.tenant_id, user_id=record.user_id,
            event=_runlog_adapter_command(
                run, tenant_id=record.tenant_id, user_id=record.user_id,
                event_type="executed", payload=executed, trace_id=trace_id,
                invocation_id=invocation_id, turn_id=turn_id, revision=1,
                occurred_at=started_at, caused_by=planned_event["event_id"],
                legacy=False, source="runtime", source_id=f"{record.id}:run_started",
            ),
        )
        return record.id

    def _trace_for_run(self, run_id: str, tenant_id: str = "", user_id: str = "") -> tuple[str, list[dict]]:
        clauses = ["run_id = ?", "trace_id IS NOT NULL"]
        params: list[Any] = [run_id]
        if tenant_id:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        row = self.db.one(
            f"SELECT trace_id, tenant_id, user_id FROM agent_run_events WHERE {' AND '.join(clauses)}"
            " ORDER BY seq LIMIT 1",
            tuple(params),
        )
        if not row and not run_id.startswith("run_"):
            params[0] = _runlog_public_run_id(run_id)
            row = self.db.one(
                f"SELECT trace_id, tenant_id, user_id FROM agent_run_events WHERE {' AND '.join(clauses)}"
                " ORDER BY seq LIMIT 1",
                tuple(params),
            )
        if not row:
            return "", []
        data = dict(row)
        trace_id = str(data["trace_id"])
        owner_tenant = tenant_id or str(data["tenant_id"])
        owner_user = user_id or str(data["user_id"])
        events: list[dict] = []
        after = 0
        while True:
            page = run_events.read_trace(
                self.db, owner_tenant, owner_user, trace_id, after_seq=after, limit=1000,
            )
            if not page:
                break
            events.extend(page)
            after = int(page[-1]["seq"])
            if len(page) < 1000:
                break
        return trace_id, events

    def _record_for_run(self, run_id: str) -> RunRecord | None:
        if run_id in self._records:
            return self._records[run_id]
        _trace_id, events = self._trace_for_run(run_id)
        for event in events:
            args = (event["payload"].get("requested_args") or {})
            raw = args.get("run")
            if isinstance(raw, dict):
                record = RunRecord(**{key: raw.get(key, "") for key in RunRecord.__dataclass_fields__})
                self._records[run_id] = record
                return record
        return None

    def _append_observed(self, run_id: str, typed: dict, *, evidence_id: str,
                         refs: list[dict] | None = None) -> None:
        trace_id, events = self._trace_for_run(run_id)
        executed = next((event for event in reversed(events) if event["event_type"] == "executed"), None)
        record = self._record_for_run(run_id)
        if executed is None or record is None:
            raise ValueError("agent run has no accepted execution")
        run = {**record.as_dict(), "id": _runlog_public_run_id(record.id),
               "source_run_id": record.id}
        occurred_at = now_iso()
        command = _runlog_adapter_command(
            run, tenant_id=record.tenant_id, user_id=record.user_id,
            event_type="observed", payload=_runlog_observed_payload(executed, typed, evidence_id=evidence_id, refs=refs),
            trace_id=trace_id, invocation_id=executed["invocation_id"],
            turn_id=executed.get("turn_id"), revision=executed.get("working_set_revision"),
            occurred_at=occurred_at, caused_by=executed["event_id"], legacy=False,
            source="runtime", source_id=f"{run_id}:{typed.get('record_kind')}:{typed.get('seq')}",
            key_suffix=evidence_id,
        )
        run_events.append_trace_event(
            self.db, tenant_id=record.tenant_id, user_id=record.user_id, event=command,
        )

    def step(self, run_id: str, **fields: Any) -> None:
        _trace_id, events = self._trace_for_run(run_id)
        seq = 1 + sum(1 for event in events if event["event_type"] == "observed"
                      and any((obs.get("typed_payload") or {}).get("record_kind") == "step"
                              for obs in (event["payload"].get("observations") or [])))
        kind = str(fields.get("kind") or "tool")
        if kind not in VALID_STEP_KIND:
            kind = "tool"
        payload = fields.get("payload") if isinstance(fields.get("payload"), dict) else {}
        typed = {
            "record_kind": "step", "seq": seq, "kind": kind,
            "name": _clip(fields.get("name"), 120), "stage": _clip(fields.get("stage"), 20),
            "status": _clip(fields.get("status") or "ok", 20),
            "latency_ms": float(fields.get("latency_ms") or 0),
            "cost_tokens": int(fields.get("cost_tokens") or 0),
            "cost_kind": _clip(fields.get("cost_kind") or "zero_token", 20),
            "summary": _clip(fields.get("summary"), 500), "error": _clip(fields.get("error"), 500),
            "usage_available": payload.get("usage_available"),
            "observation_ids": list(payload.get("observation_ids") or []),
            "notes": list(payload.get("notes") or []),
        }
        refs = _runlog_evidence(typed["observation_ids"])
        evidence_id = "obs_" + hashlib.sha256(
            f"{run_id}\0step\0{seq}".encode("utf-8")
        ).hexdigest()[:24]
        self._append_observed(run_id, typed, evidence_id=evidence_id, refs=refs)

    def decision(self, run_id: str, **fields: Any) -> None:
        _trace_id, events = self._trace_for_run(run_id)
        seq = 1 + sum(1 for event in events if event["event_type"] == "observed"
                      and any((obs.get("typed_payload") or {}).get("record_kind") == "decision"
                              for obs in (event["payload"].get("observations") or [])))
        evidence = fields.get("evidence") if isinstance(fields.get("evidence"), dict) else {}
        refs = _runlog_evidence(list(evidence.get("observation_ids") or []))
        typed = {
            "record_kind": "decision", "seq": seq, "stage": _clip(fields.get("stage"), 20),
            "subject": _clip(fields.get("subject"), 120),
            "decision": _clip(fields.get("decision"), 40),
            "reason": _clip(fields.get("reason"), 1000),
            "triggers": list(fields.get("triggers") or []),
            "from_tier": _clip(fields.get("from_tier"), 10),
            "to_tier": _clip(fields.get("to_tier"), 10),
            "observation_ids": list(evidence.get("observation_ids") or []),
            "evidence_summary": {
                key: evidence[key] for key in ("window", "confidence") if key in evidence
            },
            "status": "succeeded",
        }
        evidence_id = "obs_" + hashlib.sha256(
            f"{run_id}\0decision\0{seq}".encode("utf-8")
        ).hexdigest()[:24]
        self._append_observed(run_id, typed, evidence_id=evidence_id, refs=refs)

    def finish(self, run_id: str, status: str, *, failure_reason: str = "",
               usage: dict | None = None) -> None:
        trace_id, events = self._trace_for_run(run_id)
        executed = next((event for event in reversed(events) if event["event_type"] == "executed"), None)
        record = self._record_for_run(run_id)
        if executed is None or record is None:
            raise ValueError("agent run has no accepted execution")
        status = status if status in VALID_STATUS else "failed"
        ended_at = now_iso()
        record.status = status
        record.failure_reason = _clip(failure_reason, 2000)
        record.usage = dict(usage or {})
        record.ended_at = ended_at
        run = {**record.as_dict(), "id": _runlog_public_run_id(record.id),
               "source_run_id": record.id}
        run_status = {"succeeded": "succeeded", "degraded": "partial"}.get(status, "failed")
        invocation_status = "succeeded" if status == "succeeded" else "failed"
        reason = None
        if invocation_status == "failed":
            reason = _runlog_terminal_reason(
                "agent_run_failed", "Harness 运行失败或降级。",
                "The Harness run failed or was degraded.",
            )
        values = _runlog_runtime_usage(record, record.usage or {}, ended_at)
        actual_cost = _runlog_cost(
            run, values,
            entry_id="cost_" + hashlib.sha256(f"{run_id}\0invocation".encode("utf-8")).hexdigest()[:24],
            kind="direct_model" if record.model else "tool", capability_id="agent.run",
        )
        cause = next((event for event in reversed(events)
                      if event["event_type"] in {"executed", "observed"}), executed)
        invocation_payload = {
            "scope": "invocation", "attempt": int(executed["payload"]["attempt"]),
            "status": invocation_status, "started_at": executed["payload"]["started_at"],
            "ended_at": ended_at, "actual_cost": actual_cost,
            "coverage_refs": [], "evidence_refs": [], "terminal_reason": reason,
            "degradations": [reason] if status == "degraded" and reason else [],
            "result": {"run": run},
        }
        run_events.append_trace_event(
            self.db, tenant_id=record.tenant_id, user_id=record.user_id,
            event=_runlog_adapter_command(
                run, tenant_id=record.tenant_id, user_id=record.user_id,
                event_type="finished", payload=invocation_payload, trace_id=trace_id,
                invocation_id=executed["invocation_id"], turn_id=executed.get("turn_id"),
                revision=executed.get("working_set_revision"), occurred_at=ended_at,
                caused_by=cause["event_id"], legacy=False, source="runtime",
                source_id=f"{run_id}:invocation_finished", key_suffix=status,
            ),
        )
        run_payload = {
            "scope": "run", "attempt": None, "status": run_status,
            "started_at": executed["payload"]["started_at"], "ended_at": ended_at,
            "actual_cost": None, "coverage_refs": [], "evidence_refs": [],
            "terminal_reason": reason if run_status != "succeeded" else None,
            "degradations": [], "result": {"run": run},
        }
        run_events.append_trace_event(
            self.db, tenant_id=record.tenant_id, user_id=record.user_id,
            event=_runlog_adapter_command(
                run, tenant_id=record.tenant_id, user_id=record.user_id,
                event_type="finished", payload=run_payload, trace_id=trace_id,
                invocation_id=None, turn_id=executed.get("turn_id"),
                revision=executed.get("working_set_revision"), occurred_at=ended_at,
                caused_by=executed["event_id"], legacy=False, source="runtime",
                source_id=f"{run_id}:run_finished", key_suffix=status,
            ),
        )

    def get(self, run_id: str, *, tenant_id: str = "", user_id: str = "") -> dict | None:
        _trace_id, events = self._trace_for_run(run_id, tenant_id, user_id)
        if events:
            record = self._record_for_run(run_id)
            if record is None:
                return None
            out = record.as_dict()
            steps: list[dict] = []
            decisions: list[dict] = []
            import_context: dict = {}
            for event in events:
                if event["event_type"] == "observed":
                    for observation in event["payload"].get("observations") or []:
                        typed = dict(observation.get("typed_payload") or {})
                        kind = typed.pop("record_kind", "")
                        if kind == "step":
                            steps.append({
                                "id": f"{run_id}_s{typed.get('seq')}", "run_id": run_id,
                                **typed, "created_at": event["occurred_at"],
                            })
                        elif kind == "decision":
                            observations = typed.pop("observation_ids", [])
                            evidence_summary = typed.pop("evidence_summary", {})
                            decisions.append({
                                "id": f"{run_id}_d{typed.get('seq')}", "run_id": run_id,
                                **typed,
                                "evidence": {**evidence_summary, "observation_ids": observations},
                                "created_at": event["occurred_at"],
                            })
                elif event["event_type"] == "finished" and event["payload"].get("scope") == "run":
                    result = event["payload"].get("result") or {}
                    final_run = result.get("run")
                    if isinstance(final_run, dict):
                        out.update(final_run)
                    if isinstance(result.get("import_context"), dict):
                        import_context = dict(result["import_context"])
            out["tenant_id"] = tenant_id or str(events[0]["tenant_id"])
            out["user_id"] = user_id or str(events[0]["user_id"])
            if import_context.get("task_id"):
                out["task_id"] = str(import_context["task_id"])
            out["steps"] = sorted(steps, key=lambda item: int(item.get("seq") or 0))
            out["decisions"] = sorted(decisions, key=lambda item: int(item.get("seq") or 0))
            out["usage"] = dict(out.get("usage") or {})
            return out

        clauses = ["id = ?"]
        params: list[Any] = [run_id]
        if tenant_id:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if user_id:
            clauses.append("user_id = ?")
            params.append(user_id)
        row = self.db.one(
            f"SELECT * FROM agent_runs WHERE {' AND '.join(clauses)}", tuple(params),
        )
        if not row:
            return None
        out = dict(row)
        out["usage"] = json.loads(out.pop("usage_json", "{}") or "{}")
        out["steps"] = [dict(r) for r in self.db.query(
            "SELECT * FROM agent_steps WHERE run_id = ? ORDER BY seq", (run_id,))]
        out["decisions"] = [dict(r) for r in self.db.query(
            "SELECT * FROM agent_decisions WHERE run_id = ? ORDER BY seq", (run_id,))]
        for st in out["steps"]:
            st.pop("payload_json", None)
        for dec in out["decisions"]:
            for key in ("triggers_json", "evidence_json"):
                raw = dec.pop(key, "[]" if key == "triggers_json" else "{}")
                try:
                    dec[key[:-5]] = json.loads(raw or "null")
                except (TypeError, ValueError):
                    dec[key[:-5]] = None
        return out

    def list(self, *, tenant_id: str, user_id: str, task_id: str = "",
             role: str = "", limit: int = 20) -> list[dict]:
        rows = self.db.query(
            "SELECT DISTINCT run_id FROM agent_run_events WHERE tenant_id = ? AND user_id = ?"
            " AND trace_id IS NOT NULL AND producer_json LIKE '%harness.runlog%'",
            (tenant_id, user_id),
        )
        traced_ids = {str(dict(row)["run_id"]) for row in rows}
        records = []
        for run_id in traced_ids:
            record = self.get(run_id, tenant_id=tenant_id, user_id=user_id)
            if not record:
                continue
            if task_id and str(record.get("task_id") or "") != task_id:
                continue
            if role and str(record.get("role") or "") != role:
                continue
            records.append(record)
        clauses = ["tenant_id = ?", "user_id = ?"]
        params: list[Any] = [tenant_id, user_id]
        if task_id:
            clauses.append("task_id = ?")
            params.append(task_id)
        if role:
            clauses.append("role = ?")
            params.append(role)
        legacy_rows = self.db.query(
            f"SELECT * FROM agent_runs WHERE {' AND '.join(clauses)}",
            tuple(params),
        )
        for row in legacy_rows:
            item = dict(row)
            if str(item["id"]) in traced_ids:
                continue
            item["usage"] = json.loads(item.pop("usage_json", "{}") or "{}")
            records.append(item)
        records.sort(key=lambda item: str(item.get("started_at") or ""), reverse=True)
        return records[:max(1, min(int(limit or 20), 1000))]

    def counts(self, role: str = "", *, tenant_id: str = "", user_id: str = "") -> dict:
        if tenant_id and user_id:
            records = self.list(tenant_id=tenant_id, user_id=user_id, role=role, limit=1000)
        else:
            # Legacy administrative status did not require an owner. Preserve that
            # read-only aggregate while including new 041 runs when globally visible.
            records = []
            owners = self.db.query(
                "SELECT DISTINCT tenant_id, user_id FROM agent_run_events"
                " WHERE trace_id IS NOT NULL AND producer_json LIKE '%harness.runlog%'"
            )
            for owner in owners:
                data = dict(owner)
                records.extend(self.list(
                    tenant_id=str(data["tenant_id"]), user_id=str(data["user_id"]),
                    role=role, limit=1000,
                ))
            clauses, params = [], []
            if role:
                clauses.append("role = ?")
                params.append(role)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            for row in self.db.query(f"SELECT * FROM agent_runs {where}", tuple(params)):
                item = dict(row)
                item["usage"] = json.loads(item.pop("usage_json", "{}") or "{}")
                records.append(item)
        failures = [record for record in records if str(record.get("failure_reason") or "")]
        failures.sort(key=lambda item: str(item.get("ended_at") or ""), reverse=True)
        return {
            "runs": len(records),
            "ok": sum(record.get("status") == "succeeded" for record in records),
            "failed": sum(record.get("status") == "failed" for record in records),
            "degraded": sum(record.get("status") == "degraded" for record in records),
            "last_error": str((failures[0] if failures else {}).get("failure_reason") or ""),
            "last_failure_at": str((failures[0] if failures else {}).get("ended_at") or ""),
        }


def import_agent_run(db: "Database", *, tenant_id: str, user_id: str, task_id: str,
                     payload: dict) -> int:
    """Import a JSONL spool through 041 only; never DELETE/UPSERT legacy rows."""
    run = dict(payload.get("run") or {})
    source_run_id = str(run.get("id") or run.get("run_id") or "")
    if not source_run_id or not tenant_id or not user_id:
        return 0
    existing = db.one(
        "SELECT tenant_id, user_id, trace_id FROM agent_run_events WHERE run_id IN (?, ?)"
        " ORDER BY seq LIMIT 1",
        (source_run_id, _runlog_public_run_id(source_run_id)),
    )
    if existing:
        row = dict(existing)
        if str(row["tenant_id"]) != tenant_id or str(row["user_id"]) != user_id:
            return 0
    legacy_run = db.one("SELECT tenant_id, user_id FROM agent_runs WHERE id = ?", (source_run_id,))
    if legacy_run and (str(legacy_run["tenant_id"]) != tenant_id
                       or str(legacy_run["user_id"]) != user_id):
        return 0
    steps = list(payload.get("steps") or [])
    decisions = list(payload.get("decisions") or [])
    trace_id = _runlog_trace_id(source_run_id, tenant_id, user_id)
    public_run_id = _runlog_public_run_id(source_run_id)
    event_run = {**run, "id": public_run_id, "source_run_id": source_run_id}
    invocation_id = _runlog_invocation_id(source_run_id, "run")
    args = {"run": run, "import_context": {"task_id": task_id}}
    args_hash = run_events.canonical_hash(args)
    started_at = str(run.get("started_at") or "")
    ended_at = str(run.get("ended_at") or started_at or _RUNLOG_UNKNOWN_TIME)
    planned_payload = {
        "capability": None, "requested_args": args, "requested_args_hash": args_hash,
        "why": {
            "zh": "导入旧 JSONL spool；归属来自鉴权任务，不证明文件内 tenant/user。",
            "en": "Import a legacy JSONL spool; ownership comes from the authenticated task, not file tenant/user fields.",
        },
        "expected_evidence_gain": None, "planned_cost": None, "coverage_intent": [],
        "permission": "read",
        "confirmation": {
            "required": False, "status": "not_required", "confirmed_by": None,
            "confirmed_at": None, "reason_code": None,
        },
        "plan_status": "approved", "plan_revision": 1,
    }

    def append(event_type: str, event_payload: dict, *, at: str,
               invocation: str | None, cause: str | None, source_id: str) -> dict:
        return run_events.append_trace_event(
            db, tenant_id=tenant_id, user_id=user_id,
            event=_runlog_adapter_command(
                event_run, tenant_id=tenant_id, user_id=user_id,
                event_type=event_type, payload=event_payload, trace_id=trace_id,
                invocation_id=invocation, turn_id=None, revision=None, occurred_at=at,
                caused_by=cause, legacy=True, source="harness_jsonl", source_id=source_id,
            ),
        )

    planned = append(
        "planned", planned_payload, at=started_at or _RUNLOG_UNKNOWN_TIME,
        invocation=invocation_id, cause=None, source_id=f"{source_run_id}:run_start",
    )
    executed = None
    if started_at:
        executed = append(
            "executed",
            {
                "capability": None, "attempt": 1,
                "engine": str(run.get("engine_path") or "unknown"), "started_at": started_at,
                "actual_args": args, "actual_args_hash": args_hash, "status": "started",
            },
            at=started_at, invocation=invocation_id, cause=planned["event_id"],
            source_id=f"{source_run_id}:run_started",
        )
    observed_events = []
    if executed is not None:
        for index, step in enumerate(steps, 1):
            body = step.get("payload") if isinstance(step.get("payload"), dict) else {}
            typed = {
                "record_kind": "step", "seq": int(step.get("seq") or index),
                "kind": str(step.get("kind") or "tool"), "name": str(step.get("name") or ""),
                "stage": str(step.get("stage") or ""), "status": str(step.get("status") or "ok"),
                "latency_ms": float(step.get("latency_ms") or 0),
                "cost_tokens": int(step.get("cost_tokens") or 0),
                "cost_kind": str(step.get("cost_kind") or "zero_token"),
                "summary": str(step.get("summary") or "")[:500],
                "error": str(step.get("error") or "")[:500],
                "usage_available": body.get("usage_available"),
                "observation_ids": list(body.get("observation_ids") or []),
                "notes": list(body.get("notes") or []),
            }
            refs = _runlog_evidence(typed["observation_ids"])
            observed_events.append(append(
                "observed",
                _runlog_observed_payload(
                    executed, typed,
                    evidence_id="obs_" + hashlib.sha256(
                        f"{source_run_id}\0step\0{index}".encode("utf-8")
                    ).hexdigest()[:24],
                    refs=refs,
                ),
                at=str(step.get("ts") or step.get("created_at") or ended_at),
                invocation=invocation_id, cause=executed["event_id"],
                source_id=f"{source_run_id}/step/{index}",
            ))
        for index, decision in enumerate(decisions, 1):
            evidence = decision.get("evidence") if isinstance(decision.get("evidence"), dict) else {}
            typed = {
                "record_kind": "decision", "seq": int(decision.get("seq") or index),
                "stage": str(decision.get("stage") or ""),
                "subject": str(decision.get("subject") or ""),
                "decision": str(decision.get("decision") or ""),
                "reason": str(decision.get("reason") or "")[:1000],
                "triggers": list(decision.get("triggers") or []),
                "from_tier": str(decision.get("from_tier") or ""),
                "to_tier": str(decision.get("to_tier") or ""),
                "observation_ids": list(evidence.get("observation_ids") or []),
                "evidence_summary": {
                    key: evidence[key] for key in ("window", "confidence") if key in evidence
                },
                "status": "succeeded",
            }
            refs = _runlog_evidence(typed["observation_ids"])
            observed_events.append(append(
                "observed",
                _runlog_observed_payload(
                    executed, typed,
                    evidence_id="obs_" + hashlib.sha256(
                        f"{source_run_id}\0decision\0{index}".encode("utf-8")
                    ).hexdigest()[:24],
                    refs=refs,
                ),
                at=str(decision.get("ts") or decision.get("created_at") or ended_at),
                invocation=invocation_id, cause=executed["event_id"],
                source_id=f"{source_run_id}/decision/{index}",
            ))

    source_status = str(run.get("status") or "failed")
    run_status = {"succeeded": "succeeded", "degraded": "partial"}.get(source_status, "failed")
    reason = None
    if source_status != "succeeded":
        reason = _runlog_terminal_reason(
            "legacy_run_terminal", "旧 spool 运行未完整成功或发生降级。",
            "The legacy spool run failed, crashed, or was degraded.",
        )
    if executed is not None:
        invocation_payload = {
            "scope": "invocation", "attempt": 1,
            "status": "succeeded" if source_status == "succeeded" else "failed",
            "started_at": started_at, "ended_at": ended_at,
            "actual_cost": _runlog_cost(
                event_run, dict(run.get("usage") or {}),
                entry_id="cost_legacy_" + hashlib.sha256(f"{source_run_id}:run".encode()).hexdigest()[:24],
                kind="direct_model" if run.get("model") else "tool", capability_id="agent.run",
            ),
            "coverage_refs": [], "evidence_refs": [], "terminal_reason": reason,
            "degradations": [reason] if source_status == "degraded" and reason else [],
            "result": {"run": run},
        }
        cause = observed_events[-1] if observed_events else executed
        append(
            "finished", invocation_payload, at=ended_at, invocation=invocation_id,
            cause=cause["event_id"], source_id=f"{source_run_id}:invocation_finished",
        )
    result = {"run": run, "steps": steps, "decisions": decisions,
              "import_context": {"task_id": task_id}}
    run_payload = {
        "scope": "run", "attempt": None, "status": run_status,
        "started_at": started_at or None, "ended_at": ended_at,
        "actual_cost": None if executed is not None else _runlog_cost(
            event_run, dict(run.get("usage") or {}),
            entry_id="cost_legacy_" + hashlib.sha256(f"{source_run_id}:run".encode()).hexdigest()[:24],
            kind="direct_model" if run.get("model") else "tool", capability_id="agent.run",
        ),
        "coverage_refs": [], "evidence_refs": [], "terminal_reason": reason,
        "degradations": [], "result": result,
    }
    append(
        "finished", run_payload, at=ended_at, invocation=None,
        cause=(executed or planned)["event_id"], source_id=f"{source_run_id}:run_end",
    )
    return len(steps) + len(decisions)


class JsonlRunLog:
    """引擎子进程的运行记录：一行一个事件，主进程结束时导入。"""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _write(self, event: dict) -> None:
        line = json.dumps({**event, "ts": now_iso()}, ensure_ascii=False, default=str)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")

    def start(self, record: RunRecord) -> str:
        self._write({"type": "run_start", "run": record.as_dict()})
        return record.id

    def step(self, run_id: str, **fields: Any) -> None:
        self._write({"type": "step", "run_id": run_id, **fields})

    def decision(self, run_id: str, **fields: Any) -> None:
        self._write({"type": "decision", "run_id": run_id, **fields})

    def finish(self, run_id: str, status: str, *, failure_reason: str = "",
               usage: dict | None = None) -> None:
        self._write({"type": "run_end", "run_id": run_id,
                     "status": status if status in VALID_STATUS else "failed",
                     "failure_reason": _clip(failure_reason, 2000),
                     "usage": usage or {}})


def read_agent_run(path: Path | str) -> dict:
    """读取引擎 JSONL；返回 `{run, steps, decisions}`，无文件返回空字典。"""
    p = Path(path)
    if not p.is_file():
        return {}
    run: dict = {}
    steps: list[dict] = []
    decisions: list[dict] = []
    ended = False
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        if kind == "run_start" and isinstance(event.get("run"), dict):
            run = dict(event["run"])
            steps, decisions = [], []
        elif kind == "step":
            steps.append(event)
        elif kind == "decision":
            decisions.append(event)
        elif kind == "run_end":
            ended = True
            run["status"] = event.get("status") or run.get("status") or "failed"
            run["failure_reason"] = event.get("failure_reason") or ""
            run["usage"] = event.get("usage") or run.get("usage") or {}
            run["ended_at"] = event.get("ts") or run.get("ended_at") or ""
    if not run:
        return {}
    if not ended:
        # 进程被杀/崩溃：没有 run_end 的 run 不能留在 "running" 假装还在跑。
        run["status"] = "failed"
        run["failure_reason"] = (
            run.get("failure_reason") or "engine ended before run_end (crashed or killed)")
    return {"run": run, "steps": steps, "decisions": decisions}


# ---------------------------------------------------------------------------
# 041 T016 · deterministic, loss-aware projection of JSONL spool and DB rows.
# No writer calls and no physical backfill are performed by this projection.
# ---------------------------------------------------------------------------
_RUNLOG_MIGRATION_ID = "legacy_runlog@1"
_RUNLOG_UNKNOWN_TIME = "1970-01-01T00:00:00Z"


def _runlog_loss(code: str, path: str, policy: str = "null_not_fabricated") -> dict:
    return {"code": code, "source_path": path, "policy": policy}


def _runlog_base_losses(source: str, path: str, sdk_version: str) -> list[dict]:
    losses = [
        _runlog_loss("turn_id_unavailable", f"{path}.turn_id"),
        _runlog_loss("working_set_revision_unavailable", f"{path}.working_set_revision"),
        _runlog_loss("invocation_id_unavailable", f"{path}.invocation_id"),
        _runlog_loss("parent_invocation_id_unavailable", f"{path}.parent_invocation_id"),
        _runlog_loss("idempotency_key_synthesized", path, "original_preserved"),
        _runlog_loss("occurred_at_approximated", f"{path}.ts"),
        _runlog_loss("prompt_or_raw_payload_already_dropped", path, "summary_only"),
    ]
    if source == "harness_jsonl":
        losses.append(_runlog_loss("tenant_user_from_import_context", path, "original_preserved"))
    else:
        losses.append(_runlog_loss("sequence_scope_changed", path, "summary_only"))
    if not sdk_version:
        losses.append(_runlog_loss("producer_version_unavailable", "$.run.sdk_version"))
    return losses


def _runlog_trace_id(run_id: str, tenant_id: str, user_id: str) -> str:
    stable = f"{tenant_id}\0{user_id}\0{run_id}"
    return "trc_legacy_" + hashlib.sha256(stable.encode("utf-8")).hexdigest()[:24]


def _runlog_invocation_id(run_id: str, suffix: str) -> str:
    return "call_legacy_" + hashlib.sha256(f"{run_id}\0{suffix}".encode("utf-8")).hexdigest()[:24]


def _runlog_event(run: dict, *, tenant_id: str, user_id: str, source: str,
                  event_type: str, source_id: str, source_seq: int, occurred_at: str,
                  payload: dict, invocation_id: str | None, parent_invocation_id: str | None,
                  caused_by_event_id: str | None, extra_losses: list[dict] | None = None) -> dict:
    run_id = str(run.get("id") or run.get("run_id") or "")
    trace_id = _runlog_trace_id(run_id, tenant_id, user_id)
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
        "run_id": _runlog_public_run_id(run_id),
        "turn_id": None,
        "invocation_id": invocation_id,
        "parent_invocation_id": parent_invocation_id,
        "working_set_revision": None,
        "idempotency_key": f"legacy.runlog.{digest}",
        "occurred_at": occurred_at,
        "recorded_at": occurred_at,
        "caused_by_event_id": caused_by_event_id,
        "producer": {"component": "harness.runlog.legacy_adapter", "version": "1"},
        "origin": {
            "kind": "legacy_migration", "source": source, "source_id": source_id,
            "source_run_id": run_id, "source_seq": source_seq,
            "migration_id": _RUNLOG_MIGRATION_ID,
            "losses": _runlog_base_losses(source, source_id, str(run.get("sdk_version") or ""))
            + list(extra_losses or []),
        },
        "payload": payload,
    }
    event["request_hash"] = run_events.trace_request_hash(event)
    return event


def _runlog_planned(zh: str, en: str) -> dict:
    return {
        "capability": None, "requested_args": None, "requested_args_hash": None,
        "why": {"zh": zh, "en": en}, "expected_evidence_gain": None,
        "planned_cost": None, "coverage_intent": [], "permission": "read",
        "confirmation": {
            "required": False, "status": "not_required", "confirmed_by": None,
            "confirmed_at": None, "reason_code": None,
        },
        "plan_status": "proposed", "plan_revision": 1,
    }


def _runlog_reason(code: str, zh: str, en: str, refs: list[dict] | None = None) -> dict:
    return {"code": code, "text": {"zh": zh, "en": en}, "evidence_refs": list(refs or [])}


def _runlog_usage(values: dict, *, available: bool = True) -> dict:
    usage = {name: None for name in run_events.USAGE_DIMENSIONS}
    unknown = set(run_events.USAGE_DIMENSIONS)
    mapping = {
        "model_calls": ("model_calls", "calls", "call_count"),
        "input_tokens": ("input_tokens",), "output_tokens": ("output_tokens",),
        "cpu_s": ("cpu_s",), "wall_s": ("wall_s",),
        "decoded_frames": ("decoded_frames",), "storage_bytes": ("storage_bytes",),
    }
    for dimension, keys in mapping.items():
        for key in keys:
            if key not in values or values.get(key) is None:
                continue
            if dimension in {"input_tokens", "output_tokens"} and not available:
                continue
            value = values[key]
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
                usage[dimension] = value
                unknown.discard(dimension)
            break
    usage["unknown_dimensions"] = [name for name in run_events.USAGE_DIMENSIONS if name in unknown]
    return usage


def _runlog_cost(run: dict, values: dict, *, entry_id: str, kind: str,
                 capability_id: str, wall_s: float | None = None) -> dict:
    source = dict(values)
    if wall_s is not None:
        source["wall_s"] = wall_s
    available = source.get("usage_available", True) is not False
    totals = _runlog_usage(source, available=available)
    entry = {
        "entry_id": entry_id, "kind": kind, "capability_id": capability_id,
        "model_profile_id": str(run.get("model") or "") or None,
        "prompt_version": str(run.get("prompt_version") or "") or None,
        "usage": dict(totals),
    }
    amount = source.get("amount") if available else None
    return {
        "entries": [entry], "totals": totals, "budget_left": None,
        "money": {
            "amount": amount if isinstance(amount, (int, float)) and amount >= 0 else None,
            "currency": str(source.get("currency") or "") or None,
        },
    }


def _runlog_refs(values: list[Any]) -> list[dict]:
    refs = []
    for value in values:
        observation_id = str(value)
        if observation_id.startswith("obs_") and len(observation_id) > 4:
            refs.append({"kind": "observation", "id": observation_id})
    return refs[:256]


def _runlog_evidence(values: list[Any]) -> list[dict]:
    # Keep typed references unique without inventing links from arbitrary windows/text.
    out: list[dict] = []
    seen: set[str] = set()
    for ref in _runlog_refs(values):
        key = json.dumps(ref, sort_keys=True)
        if key not in seen:
            out.append(ref)
            seen.add(key)
    return out


def project_legacy_runlog(payload: dict, *, tenant_id: str, user_id: str,
                          source: str = "harness_jsonl") -> list[dict]:
    """Project all four spool record types without trusting spool ownership.

    `run_start` may support an actual run-level start. A step's `ts` is only its
    completion timestamp, so a legacy step finish deliberately has started_at=null.
    """
    if source not in {"harness_jsonl", "harness_db"}:
        raise ValueError("unsupported RunLog source")
    if not tenant_id or not user_id:
        raise ValueError("RunLog migration requires authenticated tenant_id and user_id")
    run = dict(payload.get("run") or {})
    run_id = str(run.get("id") or run.get("run_id") or "")
    if not run_id:
        raise ValueError("invalid legacy RunLog run")
    steps = list(payload.get("steps") or [])
    decisions = list(payload.get("decisions") or [])
    if any(str(step.get("type") or "step") != "step" for step in steps):
        raise ValueError("unsupported RunLog spool type")
    if any(str(decision.get("type") or "decision") != "decision" for decision in decisions):
        raise ValueError("unsupported RunLog spool type")

    started_at = str(run.get("started_at") or "")
    ended_at = str(run.get("ended_at") or _RUNLOG_UNKNOWN_TIME)
    events: list[dict] = []
    run_invocation = _runlog_invocation_id(run_id, "run")

    def add(event_type: str, source_id: str, event_payload: dict, *, at: str,
            invocation_id: str | None, parent_invocation_id: str | None = None,
            caused_by_event_id: str | None = None, losses: list[dict] | None = None) -> dict:
        event = _runlog_event(
            run, tenant_id=tenant_id, user_id=user_id, source=source,
            event_type=event_type, source_id=source_id, source_seq=len(events) + 1,
            occurred_at=at, payload=event_payload, invocation_id=invocation_id,
            parent_invocation_id=parent_invocation_id, caused_by_event_id=caused_by_event_id,
            extra_losses=losses,
        )
        events.append(event)
        return event

    run_plan = add(
        "planned", f"{run_id}:run_start",
        _runlog_planned("旧 RunLog 的运行受理记录。", "Legacy RunLog run acceptance record."),
        at=started_at or _RUNLOG_UNKNOWN_TIME, invocation_id=run_invocation,
        losses=[_runlog_loss("planned_arguments_unavailable", "$.run", "summary_only")],
    )
    run_executed = None
    if started_at:
        run_executed = add(
            "executed", f"{run_id}:run_started",
            {
                "capability": None, "attempt": 1,
                "engine": str(run.get("engine_path") or "unknown"),
                "started_at": started_at, "actual_args": None, "actual_args_hash": None,
                "status": "started",
            },
            at=started_at, invocation_id=run_invocation, caused_by_event_id=run_plan["event_id"],
            losses=[_runlog_loss("actual_arguments_unavailable", "$.run", "summary_only")],
        )
    cause = run_executed or run_plan

    for index, step in enumerate(steps, 1):
        invocation_id = _runlog_invocation_id(run_id, f"step:{index}")
        step_name = str(step.get("name") or f"step_{index}")
        status = str(step.get("status") or "ok")
        planned = add(
            "planned", f"{run_id}/step/{index}:planned",
            _runlog_planned("旧 RunLog 步骤摘要，计划参数不可恢复。",
                            "Legacy RunLog step summary; planned arguments are unrecoverable."),
            at=str(step.get("ts") or step.get("created_at") or ended_at),
            invocation_id=invocation_id, parent_invocation_id=run_invocation,
            losses=[_runlog_loss("planned_arguments_unavailable", f"$.steps[{index - 1}]", "summary_only")],
        )
        if status == "running":
            continue
        evidence = step.get("payload") if isinstance(step.get("payload"), dict) else {}
        refs = _runlog_evidence(list(evidence.get("observation_ids") or []))
        kind = str(step.get("kind") or "tool")
        terminal = "succeeded" if status in {"ok", "succeeded"} else "failed"
        latency = float(step.get("latency_ms") or 0.0) / 1000.0
        model_calls = 1 if kind == "model" else None
        cost_values = {"model_calls": model_calls, "usage_available": evidence.get("usage_available", True)}
        result = {
            "seq": int(step.get("seq") or index), "kind": kind, "name": step_name,
            "stage": str(step.get("stage") or ""), "source_status": status,
            "summary": str(step.get("summary") or "")[:500],
            "error": str(step.get("error") or "")[:500],
            "cost_tokens": int(step.get("cost_tokens") or 0),
            "cost_kind": str(step.get("cost_kind") or "zero_token"),
            "usage_available": evidence.get("usage_available"),
            "observation_ids": list(evidence.get("observation_ids") or []),
        }
        terminal_reason = None
        degradations = []
        if terminal == "failed":
            terminal_reason = _runlog_reason(
                "legacy_step_failed", "旧步骤失败或降级；精确开始不可恢复。",
                "The legacy step failed or was degraded; its exact start is unrecoverable.", refs,
            )
        if status == "degraded":
            degradations.append(_runlog_reason(
                "legacy_step_degraded", "旧步骤标记为 degraded。",
                "The legacy step was marked degraded.", refs,
            ))
        add(
            "finished", f"{run_id}/step/{index}:finished",
            {
                "scope": "invocation", "attempt": 1, "status": terminal,
                "started_at": None,
                "ended_at": str(step.get("ts") or step.get("created_at") or ended_at),
                "actual_cost": _runlog_cost(
                    run, cost_values,
                    entry_id=f"cost_legacy_{hashlib.sha256(f'{run_id}:step:{index}'.encode()).hexdigest()[:24]}",
                    kind="direct_model" if kind == "model" else "tool",
                    capability_id="agent.step", wall_s=latency,
                ),
                "coverage_refs": [], "evidence_refs": refs,
                "terminal_reason": terminal_reason, "degradations": degradations,
                "result": result,
            },
            at=str(step.get("ts") or step.get("created_at") or ended_at),
            invocation_id=invocation_id, parent_invocation_id=run_invocation,
            caused_by_event_id=planned["event_id"],
            losses=[
                _runlog_loss("actual_arguments_unavailable", f"$.steps[{index - 1}]", "summary_only"),
                _runlog_loss("cost_attribution_unavailable", f"$.steps[{index - 1}].cost_tokens", "summary_only"),
                _runlog_loss("coverage_unavailable", f"$.steps[{index - 1}]"),
                _runlog_loss("plan_execution_ambiguous", f"$.steps[{index - 1}]", "summary_only"),
            ],
        )

    for index, decision in enumerate(decisions, 1):
        evidence = decision.get("evidence") if isinstance(decision.get("evidence"), dict) else {}
        refs = _runlog_evidence(list(evidence.get("observation_ids") or []))
        add(
            "revised", f"{run_id}/decision/{index}",
            {
                "subject": {"kind": "hypothesis", "id": str(decision.get("subject") or f"decision_{index}")},
                "from_revision": None, "to_revision": None, "supersedes_event_ids": [],
                "reason": _runlog_reason(
                    "legacy_decision", "旧 RunLog 裁决摘要，不反推 revision。",
                    "Legacy RunLog decision summary; no revision is inferred.", refs,
                ),
                "evidence_refs": refs,
                "changes": {
                    "stage": str(decision.get("stage") or ""),
                    "decision": str(decision.get("decision") or ""),
                    "reason": str(decision.get("reason") or "")[:1000],
                    "triggers": list(decision.get("triggers") or []),
                    "from_tier": str(decision.get("from_tier") or ""),
                    "to_tier": str(decision.get("to_tier") or ""),
                },
                "as_of": str(decision.get("ts") or decision.get("created_at") or ended_at),
                "state_effect": "new_revision_only",
            },
            at=str(decision.get("ts") or decision.get("created_at") or ended_at),
            invocation_id=None, caused_by_event_id=cause["event_id"],
            losses=[_runlog_loss("evidence_links_unavailable", f"$.decisions[{index - 1}].evidence", "summary_only")],
        )

    status = {
        "succeeded": "succeeded", "degraded": "partial", "failed": "failed",
        "cancelled": "cancelled", "canceled": "cancelled",
    }.get(str(run.get("status") or "failed"), "failed")
    reason = None
    if status != "succeeded":
        reason = _runlog_reason(
            "legacy_run_terminal", "旧运行终态按现存 run_end/崩溃语义保留。",
            "The legacy terminal state is preserved from run_end or crash semantics.",
        )
    usage = dict(run.get("usage") or {})
    add(
        "finished", f"{run_id}:run_end",
        {
            "scope": "run", "attempt": None, "status": status,
            "started_at": started_at or None, "ended_at": ended_at,
            "actual_cost": _runlog_cost(
                run, usage,
                entry_id="cost_legacy_" + hashlib.sha256(f"{run_id}:run".encode()).hexdigest()[:24],
                kind="direct_model" if run.get("model") else "tool", capability_id="agent.run",
            ),
            "coverage_refs": [], "evidence_refs": [], "terminal_reason": reason,
            "degradations": [],
            "result": {
                "source_status": str(run.get("status") or "failed"),
                "failure_reason": str(run.get("failure_reason") or "")[:2000],
                "usage_available": usage.get("usage_available"),
                "step_count": len(steps), "decision_count": len(decisions),
            },
        },
        at=ended_at, invocation_id=None, caused_by_event_id=cause["event_id"],
        losses=[
            _runlog_loss("actual_arguments_unavailable", "$.run", "summary_only"),
            _runlog_loss("cost_attribution_unavailable", "$.run.usage", "summary_only"),
            _runlog_loss("coverage_unavailable", "$.run"),
        ],
    )
    return events
