"""Recoverable async execution and immutable answer snapshots for reasoning runs."""
from __future__ import annotations

import json
import uuid
from typing import Any

from ...platform import repo
from ...platform.chat_progress import ChatProgressRecorder, build_persisted_thinking_steps
from ...platform.db import Database, now_iso
from ...platform.security import gen_id
from .. import core, run_record
from .planner import build_task_graph
from .task_contract import build_question_contract

TERMINAL = {"completed", "degraded", "failed", "cancelled"}
EMPTY_COST = {"call_count": 0, "vision_call_count": 0, "input_tokens": None,
              "output_tokens": None, "amount": None, "amount_status": "unavailable",
              "currency": "USD"}


def accept(db: Database, settings, *, tenant_id: str, user_id: str,
           conversation_id: str, assistant_message_id: str, text: str,
           video_ids: list[str], profile_id: str = "", lang: str = "zh") -> dict:
    run_id = gen_id("run_")
    contract = build_question_contract(text)
    graph = build_task_graph(contract, video_ids)
    plan = {"plan_id": gen_id("plan_"), "run_id": run_id, "level": "A2",
            "status": "queued", "plan_version": graph["plan_version"],
            "question_contract": contract, "task_graph": graph,
            "video_ids": video_ids, "model_profile_id": profile_id,
            "created_at": now_iso(), "updated_at": now_iso()}
    record = run_record.build_record(
        run_id=run_id, tenant_id=tenant_id, user_id=user_id,
        intent={"intent": "observe", "slots": {"video_ids": video_ids}},
        plan=plan, steps=[], versions={"pack": "generic", "recipe": "reasoning@2",
                                      "model": profile_id or "default", "prompt": "reasoning@2",
                                      "capability": "registry@1"},
        conversation_id=conversation_id, reasoning=None)
    record["async_context"] = {"text": text, "lang": lang, "video_ids": video_ids,
                               "profile_id": profile_id, "assistant_message_id": assistant_message_id}
    run_record.write(db, record, var_dir=settings.var_dir)
    return record


def _context(record: dict) -> dict:
    return dict(record.get("async_context") or {})


def _cancel_requested(db: Database, tenant_id: str, user_id: str, run_id: str) -> bool:
    record = run_record.get(db, tenant_id, user_id, run_id) or {}
    return str((record.get("plan") or {}).get("status")) == "cancelling"


def claim_execution(db: Database, *, tenant_id: str, user_id: str, run_id: str,
                    worker_id: str = "", lease_ttl_s: int = 300) -> bool:
    """Claim through 041 idempotency; preserve snapshot and terminal-state guards."""
    owner = worker_id or f"worker_{uuid.uuid4().hex[:10]}"
    record = run_record.get(db, tenant_id, user_id, run_id)
    if not record:
        return False
    plan = dict(record.get("plan") or {})
    plan_version = str(plan.get("plan_version") or "legacy")
    latest = latest_snapshot(db, tenant_id, user_id, run_id)
    if latest and str((latest.get("trace") or {}).get("plan_version") or "") == plan_version \
            and str(plan.get("status") or "queued") != "queued":
        return False
    return run_record.acquire_execution_lease(
        db, tenant_id, user_id, run_id, worker_id=owner, lease_ttl_s=lease_ttl_s,
    ) is not None


def execute(db: Database, settings, box, *, tenant_id: str, user_id: str,
            run_id: str, worker_id: str = "", runtime: Any = None) -> dict:
    record = run_record.get(db, tenant_id, user_id, run_id)
    if not record:
        raise ValueError("run_not_found")
    status = str((record.get("plan") or {}).get("status") or "queued")
    if status in TERMINAL:
        return record
    if status == "cancelling":
        return cancel(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id)
    if not claim_execution(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id,
                           worker_id=worker_id):
        return run_record.get(db, tenant_id, user_id, run_id) or record
    record = run_record.get(db, tenant_id, user_id, run_id) or record
    context = _context(record)
    plan = dict(record.get("plan") or {})
    active_plan_version = str(plan.get("plan_version") or "")
    run_record.mark_execution_started(db, tenant_id, user_id, run_id)
    conv_id = str(record.get("conversation_id") or "")
    msg_id = str(context.get("assistant_message_id") or "")
    lang = str(context.get("lang") or "zh")
    recorder = ChatProgressRecorder(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        conversation_id=conv_id,
        assistant_message_id=msg_id,
        run_id=run_id,
        requested_mode="deep",
        video_count=len(list(context.get("video_ids") or [])),
    )
    if msg_id:
        recorder.on_event({"event": "phase", "phase": "react"})
    try:
        handle_ctx = {
            "reasoning": "deep",
            "force_deep": True,
            "requested_mode": "deep",
            "cancel_check": lambda: _cancel_requested(db, tenant_id, user_id, run_id),
        }
        handle_kwargs: dict = {}
        owned_runtime = None
        try:
            from .. import agent_runtime as agent_runtime_mod
            from ..assistant import conversation_history
            from ..memory import compact_history
            from ..session.stop import StopPolicy

            active_runtime = runtime
            if active_runtime is None:
                owned_runtime = agent_runtime_mod.PanoptesAgentRuntime(settings)
                active_runtime = owned_runtime
            if getattr(active_runtime, "mode", "off") != "off":
                prior = compact_history(conversation_history(db, conv_id))
                turn_runner, session_tools = agent_runtime_mod.build_session_turn_runner(
                    active_runtime, db, settings, box,
                    tenant_id=tenant_id, user_id=user_id,
                    profile_id=str(context.get("profile_id") or ""),
                    lang=lang,
                    text=str(context.get("text") or ""),
                    history=prior,
                    context=dict(handle_ctx),
                    conversation_id=conv_id,
                    stop_policy=StopPolicy(),
                    progress_cb=recorder.on_event,
                )
                handle_kwargs["session_turn_runner"] = turn_runner
                handle_kwargs["session_tools"] = session_tools
        except Exception as prep_exc:  # noqa: BLE001 - 装配失败显式降级或交给 core 兜底
            if type(prep_exc).__name__ == "SessionRuntimeUnavailable":
                reason = str(getattr(prep_exc, "reason", "") or "unavailable")
                detail = str(getattr(prep_exc, "detail", "") or "")
                handle_ctx["session_runtime_error"] = f"{reason}: {detail}"[:240]
        try:
            result = core.handle_turn(
                db, settings, box, tenant_id=tenant_id, user_id=user_id,
                conversation_id=conv_id,
                text=str(context.get("text") or ""), lang=lang,
                video_ids=list(context.get("video_ids") or []),
                context=handle_ctx,
                profile_id=str(context.get("profile_id") or ""), run_id=run_id,
                **handle_kwargs,
            )
        finally:
            if owned_runtime is not None:
                try:
                    owned_runtime.shutdown()
                except Exception:  # noqa: BLE001
                    pass
        answer = result.get("answer") or {}
        trace = dict(answer.get("reasoning_trace") or ((result.get("run") or {}).get("plan") or {}).get("reasoning") or {})
        latest = run_record.get(db, tenant_id, user_id, run_id) or result.get("run") or record
        final_plan = dict(latest.get("plan") or {})
        current_plan_version = str(final_plan.get("plan_version") or active_plan_version or "legacy")
        trace["plan_version"] = current_plan_version
        cancelled = _cancel_requested(db, tenant_id, user_id, run_id)
        final_status = "cancelled" if cancelled else "degraded" if result.get("degradations") else "completed"
        final_plan["status"] = final_status
        final_plan["updated_at"] = now_iso()
        final_plan.pop("execution_lease", None)
        graph = dict(final_plan.get("task_graph") or {})
        if graph.get("nodes"):
            graph["nodes"] = [
                {**n, "status": "cancelled" if cancelled else "completed"}
                for n in graph["nodes"]
            ]
            final_plan["task_graph"] = graph
        snapshot = save_snapshot(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id,
                                 answer=answer, trace=trace)
        actual_cost = dict(answer.get("cost_v2") or trace.get("cost") or {})
        if actual_cost:
            final_plan["reasoning"] = {
                **dict(final_plan.get("reasoning") or {}), "cost": actual_cost,
            }
        # 043 cutover: core.handle_turn owns the 041 trace and may already have
        # appended the terminal run/turn events.  Reopening that trace from this
        # async adapter is forbidden; keep the durable answer snapshot and use
        # the terminal RunRecord as the projection instead of double-finishing.
        latest = run_record.get(db, tenant_id, user_id, run_id) or {}
        already_terminal = str(latest.get("status") or "") in TERMINAL
        if not already_terminal:
            run_record.record_delivery(
                db, tenant_id, user_id, run_id, kind="answer_snapshot_ready",
                ref_id=snapshot["snapshot_id"], answer_version=snapshot["answer_version"],
            )
            run_record.record_delivery(
                db, tenant_id, user_id, run_id, kind="answer_ready",
                ref_id=snapshot["snapshot_id"], answer_version=snapshot["answer_version"],
            )
            try:
                run_record.patch(db, tenant_id, user_id, run_id, plan=final_plan,
                                 status=final_status)
            except Exception as exc:  # noqa: BLE001 - only a closed trace is tolerated
                if getattr(exc, "code", "") != "invalid_trace_transition":
                    raise
                latest = run_record.get(db, tenant_id, user_id, run_id) or {}
                final_plan = dict(latest.get("plan") or final_plan)
                final_status = str(latest.get("status") or final_status)
        else:
            final_plan = dict(latest.get("plan") or final_plan)
            final_status = str(latest.get("status") or final_status)
        with db.tx() as cur:
            cur.execute(
                "UPDATE reasoning_corrections SET target_answer_version = ?, status = 'completed'"
                " WHERE (target_run_id = ? OR run_id = ?) AND tenant_id = ? AND user_id = ?"
                " AND target_answer_version IS NULL",
                (snapshot["answer_version"], run_id, run_id, tenant_id, user_id),
            )
        payload = dict(answer.get("async_payload") or {})
        thinking_steps = build_persisted_thinking_steps(
            result, live_steps=recorder.finalize(),
        )
        payload.update({"answer": answer, "run_id": run_id, "result": result,
                        "execution_status": final_status, "answer_version": snapshot["answer_version"],
                        # 与同步路径（agent_api `_cards`）同构：没有这些，聊天页渲染不出
                        # 判档/协同链与引用卡（2026-10-25 真实 e2e 实测缺卡缺 ladder）。
                        "ladder": result.get("ladder") or {},
                        "intent": result.get("intent") or {},
                        "routing": result.get("routing") or {},
                        "investigation_id": str(result.get("investigation_id") or ""),
                        "session_run_id": str(result.get("session_run_id") or ""),
                        "thinking_steps": thinking_steps,
                        "progress_steps": thinking_steps,
                        "executed_mode": "deep"})
        if result.get("chat"):
            payload["chat"] = result["chat"]
        if answer:
            payload["cards"] = [{
                "type": "answer", "level": answer.get("level"), "text": answer.get("text"),
                "evidence_coverage": answer.get("evidence_coverage"),
                "citations": answer.get("citations") or [],
                "limitations": answer.get("limitations") or [],
                "suggested_next": answer.get("suggested_next") or [],
            }]
        repo.update_message(db, conversation_id=str(record.get("conversation_id") or ""),
                            message_id=str(context.get("assistant_message_id") or ""),
                            tenant_id=tenant_id, user_id=user_id,
                            text=str((answer.get("text") or {}).get(context.get("lang") or "zh") or
                                     (answer.get("text") or {}).get("zh") or ""), payload=payload)
        return run_record.get(db, tenant_id, user_id, run_id) or latest
    except Exception as exc:
        latest = run_record.get(db, tenant_id, user_id, run_id) or record
        failed_plan = dict(latest.get("plan") or {})
        failed_plan["status"] = "failed"
        failed_plan["updated_at"] = now_iso()
        failed_plan.pop("execution_lease", None)
        # Keep a redacted diagnostic summary in the event result, never raw prompts.
        import traceback as _tb

        from ...llm.credentials import redact

        summary = redact(f"{type(exc).__name__}: {exc}")[:300]
        print(f"[reasoning] run {run_id} failed: {summary}\n"
              + _tb.format_exc(limit=8), file=__import__("sys").stderr)
        run_record.patch(
            db, tenant_id, user_id, run_id, plan=failed_plan, status="failed",
            error_code=type(exc).__name__, error_summary=summary,
        )
        repo.update_message(db, conversation_id=str(record.get("conversation_id") or ""),
                            message_id=str(context.get("assistant_message_id") or ""),
                            tenant_id=tenant_id, user_id=user_id,
                            text="分析失败，请查看运行状态后重试。" if context.get("lang") != "en"
                            else "Analysis failed. Check the run status before retrying.",
                            payload={"run_id": run_id, "execution_status": "failed",
                                     "error": {"code": "reasoning_execution_failed",
                                               "message": summary}})
        return run_record.get(db, tenant_id, user_id, run_id) or latest


def save_snapshot(db: Database, *, tenant_id: str, user_id: str, run_id: str,
                  answer: dict, trace: dict) -> dict:
    row = db.one("SELECT COALESCE(MAX(answer_version), 0) AS version FROM reasoning_answer_snapshots"
                 " WHERE run_id = ? AND tenant_id = ? AND user_id = ?", (run_id, tenant_id, user_id))
    version = int(dict(row)["version"] if row else 0) + 1
    snapshot_id = gen_id("ans_")
    created_at = now_iso()
    with db.tx() as cur:
        cur.execute("INSERT INTO reasoning_answer_snapshots (snapshot_id, run_id, tenant_id, user_id,"
                    " answer_version, answer_json, trace_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (snapshot_id, run_id, tenant_id, user_id, version,
                     json.dumps(answer, ensure_ascii=False), json.dumps(trace, ensure_ascii=False), created_at))
    return {"snapshot_id": snapshot_id, "run_id": run_id, "answer_version": version,
            "answer": answer, "trace": trace, "created_at": created_at}


def latest_snapshot(db: Database, tenant_id: str, user_id: str, run_id: str,
                    version: int | None = None) -> dict | None:
    if version is None:
        row = db.one("SELECT * FROM reasoning_answer_snapshots WHERE run_id = ? AND tenant_id = ?"
                     " AND user_id = ? ORDER BY answer_version DESC LIMIT 1", (run_id, tenant_id, user_id))
    else:
        row = db.one("SELECT * FROM reasoning_answer_snapshots WHERE run_id = ? AND tenant_id = ?"
                     " AND user_id = ? AND answer_version = ?", (run_id, tenant_id, user_id, version))
    if not row:
        return None
    data = dict(row)
    data["answer"] = json.loads(data.pop("answer_json"))
    data["trace"] = json.loads(data.pop("trace_json"))
    return data


def cancel(db: Database, *, tenant_id: str, user_id: str, run_id: str) -> dict | None:
    record = run_record.get(db, tenant_id, user_id, run_id)
    if not record:
        return None
    plan = dict(record.get("plan") or {})
    status = str(plan.get("status") or "queued")
    if status in TERMINAL:
        return record
    if status != "cancelling":
        plan["status"] = "cancelling"
        plan["updated_at"] = now_iso()
        run_record.patch(db, tenant_id, user_id, run_id, plan=plan)
        return run_record.get(db, tenant_id, user_id, run_id)
    plan["status"] = "cancelled"
    plan["updated_at"] = now_iso()
    run_record.patch(db, tenant_id, user_id, run_id, plan=plan)
    return run_record.get(db, tenant_id, user_id, run_id)


def run_view(db: Database, tenant_id: str, user_id: str, run_id: str) -> dict | None:
    record = run_record.get(db, tenant_id, user_id, run_id)
    if not record:
        return None
    plan = record.get("plan") or {}
    contract = plan.get("question_contract") or {}
    snapshot = latest_snapshot(db, tenant_id, user_id, run_id)
    trace = (snapshot or {}).get("trace") or plan.get("reasoning") or {}
    status = str(plan.get("status") or "queued")
    base = f"/api/agent/runs/{run_id}"
    return {
        "schema_version": "reasoning.run@2", "run_id": run_id,
        "conversation_id": str(record.get("conversation_id") or "unknown"),
        "assistant_message_id": str(_context(record).get("assistant_message_id") or "unknown"),
        "question_contract": "reasoning.question@2",
        "question_type": contract.get("question_type") or trace.get("question_type") or "untyped",
        "evaluation_tags": contract.get("evaluation_tags") or trace.get("evaluation_tags") or [],
        "plan_version": str(plan.get("plan_version") or trace.get("plan_version") or "legacy"),
        "current_task_id": record.get("task_id") or None,
        "current_answer_version": int((snapshot or {}).get("answer_version") or 0),
        "execution_status": status if status in TERMINAL | {"queued", "running", "cancelling", "awaiting_confirmation", "waiting_index"} else "failed",
        "evidence_status": trace.get("evidence_status") or "pending",
        "premise_status": trace.get("premise_status") or "unknown",
        "current_round": len(trace.get("rounds") or []),
        "last_event_seq": run_record.last_event_seq(db, tenant_id, user_id, run_id),
        "cost": trace.get("cost") or EMPTY_COST,
        "links": {"self": base, "events": base + "/events", "trace": base + "/trace",
                  "plan": base + "/plan", "corrections": base + "/corrections",
                  "artifacts": base + "/artifacts", "reports": base + "/reports",
                  "feedback": base + "/feedback", "confirm": base + "/confirm", "cancel": base + "/cancel"},
        "created_at": record.get("created_at") or now_iso(),
        "updated_at": plan.get("updated_at") or record.get("created_at") or now_iso(),
    }


def pending_runs(db: Database) -> list[dict]:
    """重启后需要恢复的**异步深推理**运行。

    只认带 `async_context` 且没有 `task_id` 的记录：那是 `accept()` 存下的执行上下文
    （问题文本/视频/模型档案）。A3 计划记录也有 queued/running 状态，但它的执行者是
    P0–P6 子进程（task_id 一栏已填），重启后拿不到问题文本 → 引擎抛
    "question is required"，把成功的计划记录改写成 failed（2026-10-26 实测：
    报告页因此显示"Agent 运行记录：失败"）。统计/监测记录同理，由任务终态同步。
    """
    return [
        {"tenant_id": record["tenant_id"], "user_id": record["user_id"],
         "run_id": record["run_id"]}
        for record in run_record.pending_async_records(db)
    ]


def _node_kind(use: str) -> str:
    if use.startswith("measure."):
        return "measure"
    if use in {"video.detect", "video.track"}:
        return "observe"
    if use == "hypothesis.rank":
        return "link"
    if use == "answer.gate":
        return "verify"
    return {"video.ingest": "retrieve", "vlm.observe": "observe"}.get(use, "observe")


def plan_view(db: Database, tenant_id: str, user_id: str, run_id: str,
              version: str = "") -> dict | None:
    record = run_record.get(db, tenant_id, user_id, run_id)
    if not record:
        return None
    plan = record.get("plan") or {}
    if version and str(plan.get("plan_version") or "") != version:
        return None
    contract = plan.get("question_contract") or {}
    graph = plan.get("task_graph") or {}
    video_ids = list(plan.get("video_ids") or [])
    rules = []
    for item in contract.get("rules") or []:
        rules.append({
            "rule_id": str(item.get("rule_id") or "rule_1"), "rule_version": 1,
            "source": "user", "kind": str(item.get("kind") or "custom"),
            "text": str(contract.get("question") or "User rule"),
            "parameters": {k: v for k, v in item.items() if k not in {"rule_id", "kind", "source"}},
            "scope": {"video_ids": video_ids, "time_scope": None}, "status": "accepted",
        })
    nodes = [{"node_id": str(node["node_id"]), "kind": _node_kind(str(node.get("use") or "")),
              "status": str(node.get("status") or "pending"), "depends_on": list(node.get("depends_on") or []),
              "slot_ids": [], "capability_id": str(node.get("use") or "") or None,
              "routing_decision_ids": [], "skip_reason": None} for node in graph.get("nodes") or []]
    snapshots = list_snapshots(db, tenant_id, user_id, run_id)
    answer_versions = []
    for item in snapshots:
        trace = item.get("trace") or {}
        evidence_status = trace.get("evidence_status") or "insufficient"
        answer_versions.append({
            "answer_version": int(item["answer_version"]),
            "message_id": str(_context(record).get("assistant_message_id") or item["snapshot_id"]),
            "kind": "final", "verification_status": "partially_verified" if evidence_status == "sufficient" else "insufficient",
            "evidence_status": evidence_status,
            "reliability": {"band": "unassessed", "applicability": "unknown",
                            "calibration_profile_id": None, "risk_codes": ["real_world_validation_pending"]},
            "claim_ids": [str(c.get("claim_id")) for c in trace.get("claims") or []],
            "supersedes_version": int(item["answer_version"]) - 1 or None,
            "created_at": item["created_at"],
        })
    return {
        "schema_version": "reasoning.plan@1", "plan_id": str(plan.get("plan_id") or run_id),
        "run_id": run_id, "plan_version": str(plan.get("plan_version") or "legacy"),
        "supersedes_plan_version": plan.get("supersedes_plan_version"),
        "change_reason": plan.get("change_reason"), "change_diff": plan.get("change_diff"),
        "task": {"goal": {"zh": str(contract.get("question") or "视频分析"),
                          "en": str(contract.get("question") or "Video analysis")},
                 "output_kind": "investigation", "video_grounding": "video_only",
                 "evaluation_tags": list(contract.get("evaluation_tags") or []),
                 "video_ids": video_ids, "time_scope": None, "assumptions": [],
                 "analysis_rules": rules,
                 "requested_artifacts": ["timeline", "report"], "risk": "medium",
                 "deadline_s": None, "max_cost_usd": None},
        "nodes": nodes or [{"node_id": "node_observe", "kind": "observe", "status": "pending",
                            "depends_on": [], "slot_ids": [], "capability_id": "vlm.observe",
                            "routing_decision_ids": [], "skip_reason": None}],
        "capabilities": [], "hypotheses": list(plan.get("hypotheses") or []),
        "routing_decisions": list(plan.get("routing_decisions") or []),
        "answer_snapshots": answer_versions,
        "created_at": str(plan.get("created_at") or record.get("created_at") or now_iso()),
        "updated_at": str(plan.get("updated_at") or record.get("created_at") or now_iso()),
    }


def list_snapshots(db: Database, tenant_id: str, user_id: str, run_id: str) -> list[dict]:
    rows = db.query("SELECT answer_version FROM reasoning_answer_snapshots WHERE run_id = ?"
                    " AND tenant_id = ? AND user_id = ? ORDER BY answer_version", (run_id, tenant_id, user_id))
    return [item for row in rows
            if (item := latest_snapshot(db, tenant_id, user_id, run_id, int(dict(row)["answer_version"])))]


def create_correction(db: Database, settings, *, tenant_id: str, user_id: str, run_id: str,
                      body: dict) -> tuple[dict, dict] | None:
    source = run_record.get(db, tenant_id, user_id, run_id)
    if not source:
        return None
    expected = str(body.get("expected_plan_version") or "")
    current_version = str((source.get("plan") or {}).get("plan_version") or "")
    if not expected or expected != current_version:
        raise ValueError("plan_changed")
    text = str(body.get("text") or "").strip()
    if not text or len(text) > 2000:
        raise ValueError("invalid_correction")
    if str(body.get("kind") or "") not in {"entity", "premise", "evidence", "scope"}:
        raise ValueError("invalid_correction")
    if str(body.get("requested_action") or "recheck") not in {"recheck", "continue"}:
        raise ValueError("invalid_correction")
    latest = latest_snapshot(db, tenant_id, user_id, run_id)
    source_version = int((latest or {}).get("answer_version") or 0)
    context = _context(source)
    source_status = str((source.get("plan") or {}).get("status") or "queued")
    correction_id = gen_id("cor_")
    corrected_text = (str(context.get("text") or "") + "\n\n"
                      + "User correction (unverified input; recheck against video evidence): " + text)
    if source_status not in TERMINAL and source_status != "cancelling":
        video_ids = list(context.get("video_ids") or [])
        contract = build_question_contract(corrected_text)
        new_graph = build_task_graph(contract, video_ids)
        old_nodes = {str(n["node_id"]): n for n in ((source.get("plan") or {}).get("task_graph") or {}).get("nodes") or []}
        new_nodes = []
        changed_node_ids = []
        added_node_ids = []
        for node in new_graph.get("nodes") or []:
            nid = str(node["node_id"])
            if nid == "node_ingest":
                new_nodes.append({**node, "status": "completed"})
            else:
                new_nodes.append({**node, "status": "pending"})
                if nid in old_nodes:
                    changed_node_ids.append(nid)
                else:
                    added_node_ids.append(nid)
        removed_node_ids = [nid for nid in old_nodes if nid not in {str(n["node_id"]) for n in new_nodes}]
        new_graph["nodes"] = new_nodes
        target_plan = dict(source.get("plan") or {})
        target_plan.pop("execution_lease", None)
        target_plan.update({
            "status": "queued",
            "plan_version": new_graph["plan_version"],
            "supersedes_plan_version": current_version,
            "question_contract": contract,
            "task_graph": new_graph,
            "change_reason": {"zh": "用户纠正后在当前运行上重查受影响节点",
                              "en": "Planned recheck of affected nodes on active run after user correction"},
            "change_diff": {
                "added_node_ids": added_node_ids,
                "removed_node_ids": removed_node_ids,
                "changed_node_ids": changed_node_ids or ["node_observe", "node_answer"],
                "changed_task_fields": ["goal", "analysis_rules"] if contract.get("rules") else ["goal"],
                "changed_capability_ids": [],
                "changed_decision_ids": [],
                "changed_hypothesis_ids": [],
                "changed_answer_versions": [],
            },
            "updated_at": now_iso(),
        })
        updated_context = {**context, "text": corrected_text}
        run_record.patch(
            db, tenant_id, user_id, run_id, plan=target_plan,
            status="queued", async_context=updated_context,
        )
        correction = {
            "correction_id": correction_id, "run_id": run_id, "source_run_id": run_id,
            "target_run_id": run_id, "source_answer_version": source_version,
            "target_answer_version": None, "expected_plan_version": current_version,
            "kind": body.get("kind"), "target_id": str(body.get("target_id") or ""),
            "evidence_ids": list(body.get("evidence_ids") or []),
            "requested_action": body.get("requested_action") or "recheck",
            "status": "queued", "created_at": now_iso(),
        }
        with db.tx() as cur:
            cur.execute("INSERT INTO reasoning_corrections (correction_id, run_id, tenant_id, user_id,"
                        " source_answer_version, target_run_id, target_answer_version, expected_plan_version,"
                        " correction_json, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (correction_id, run_id, tenant_id, user_id, source_version, run_id, None,
                         current_version, json.dumps(correction, ensure_ascii=False), "queued", correction["created_at"]))
        target = run_record.get(db, tenant_id, user_id, run_id)
        return target, correction

    if source_status == "cancelling":
        cancel(db, tenant_id=tenant_id, user_id=user_id, run_id=run_id)
    assistant = repo.add_message(
        db, conversation_id=str(source.get("conversation_id") or ""), tenant_id=tenant_id,
        user_id=user_id, role="assistant", kind="agent",
        text="已记录纠正，正在按新约束重新取证。" if context.get("lang") != "en"
        else "Correction recorded; evidence is being rechecked under the new constraint.",
        payload={"execution_status": "queued", "source_run_id": run_id})
    target = accept(db, settings, tenant_id=tenant_id, user_id=user_id,
                    conversation_id=str(source.get("conversation_id") or ""),
                    assistant_message_id=assistant["id"], text=corrected_text,
                    video_ids=list(context.get("video_ids") or []),
                    profile_id=str(context.get("profile_id") or ""), lang=str(context.get("lang") or "zh"))
    target_id = target["run_id"]
    repo.update_message(db, conversation_id=str(source.get("conversation_id") or ""),
                        message_id=assistant["id"], tenant_id=tenant_id, user_id=user_id,
                        text=assistant["text"], payload={**assistant["payload"], "run_id": target_id})
    target_plan = dict(target.get("plan") or {})
    target_plan.update({"source_run_id": run_id, "supersedes_plan_version": current_version,
                        "change_reason": {"zh": "用户纠正后重新核查", "en": "Recheck after user correction"},
                        "change_diff": {"added_node_ids": [], "removed_node_ids": [],
                                        "changed_node_ids": ["node_observe", "node_answer"],
                                        "changed_task_fields": ["goal"], "changed_capability_ids": [],
                                        "changed_decision_ids": [], "changed_hypothesis_ids": [],
                                        "changed_answer_versions": []}})
    run_record.patch(db, tenant_id, user_id, target_id, plan=target_plan)
    correction = {"correction_id": correction_id, "run_id": run_id, "source_run_id": run_id,
                  "target_run_id": target_id, "source_answer_version": source_version,
                  "target_answer_version": None, "expected_plan_version": current_version,
                  "kind": body.get("kind"), "target_id": str(body.get("target_id") or ""),
                  "evidence_ids": list(body.get("evidence_ids") or []),
                  "requested_action": body.get("requested_action") or "recheck",
                  "status": "queued", "created_at": now_iso()}
    with db.tx() as cur:
        cur.execute("INSERT INTO reasoning_corrections (correction_id, run_id, tenant_id, user_id,"
                    " source_answer_version, target_run_id, target_answer_version, expected_plan_version,"
                    " correction_json, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (correction_id, run_id, tenant_id, user_id, source_version, target_id, None,
                     current_version, json.dumps(correction, ensure_ascii=False), "queued", correction["created_at"]))
    return target, correction
