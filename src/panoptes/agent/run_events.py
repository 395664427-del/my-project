"""Append-only, database-backed reasoning events for reconnect and multi-worker recovery."""
from __future__ import annotations

import json
from typing import Any

from ..platform.db import Database, now_iso
from ..platform.security import gen_id

EVENT_TYPES = {
    "run_accepted", "waiting_index", "confirmation_required", "run_confirmed",
    "plan_created", "plan_updated", "task_started", "task_completed", "routing_decided",
    "hypothesis_updated", "answer_snapshot_ready", "artifact_ready", "report_ready",
    "user_correction_recorded", "feedback_recorded", "round_started", "locate_completed",
    "observation_recorded", "link_completed", "assess_completed", "model_call_completed",
    "cost_updated", "cancellation_requested", "run_cancelled", "answer_ready",
    "run_completed", "run_degraded", "run_failed",
    "plan_recorded", "plan_revised", "plan_executed", "memory_reuse",
    # 030 Playbook：逐节点执行 / 偏离 / 流终态 / Claim 越级 / 评测
    "node.started", "node.finished", "node.degraded", "node.skipped",
    "deviation", "flow.finished", "claim.ceiling_rejected",
    "eval.started", "eval.sample.finished", "eval.finished",
    # 032 勘查循环：受理 / 逐步 / 预算 / 复核 / 覆盖 / 收口 / 回滚 / 恢复
    "investigation_started", "investigation_step_completed",
    "investigation_budget_warning", "investigation_budget_extended",
    "investigation_verified", "investigation_coverage_updated",
    "investigation_answer_ready", "investigation_terminated",
    "investigation_rolled_back", "investigation_resumed",
}
NULL_ROUND_TYPES = {
    "run_accepted", "waiting_index", "confirmation_required", "run_confirmed",
    "plan_created", "plan_updated", "hypothesis_updated", "answer_snapshot_ready",
    "artifact_ready", "report_ready", "user_correction_recorded", "feedback_recorded",
    "cancellation_requested", "run_cancelled", "answer_ready", "run_completed",
    "run_degraded", "run_failed",
    "node.started", "node.finished", "node.degraded", "node.skipped",
    "deviation", "flow.finished", "claim.ceiling_rejected",
    "eval.started", "eval.sample.finished", "eval.finished",
}
REQUIRED_ROUND_TYPES = {"round_started", "locate_completed", "link_completed", "assess_completed"}
SAFE_PAYLOAD_KEYS = {
    "status", "execution_status", "evidence_status", "premise_status", "answer_version",
    "plan_version", "task_id", "node_id", "candidate_id", "observation_id", "claim_id",
    "citation_id", "artifact_id", "report_id", "feedback_id", "correction_id", "model_call_id",
    "round_index", "frames_observed", "slot_filled", "slot_total", "new_evidence_groups",
    "marginal_gain", "decision", "reason", "code", "cost", "current_round", "next_cursor",
    "source_answer_version", "target_answer_version", "action", "progress", "message",
    "artifact_version", "report_version", "kind", "template_version", "verification_status",
    "review_status", "corroboration_group", "affected_node_ids", "links",
    "scene", "steps", "planned", "actual", "tool", "summaries", "negative_windows",
    "index_version", "dropped_windows", "kept_windows", "source", "honored",
    # 030 Playbook 逐节点 / 偏离 / 覆盖 / 评测载荷
    "flow_id", "flow_version", "ir_hash", "node_type", "node_status", "claim_ceiling",
    "requested_ceiling", "deviation_kind", "deviations", "coverage", "unwatched_ranges",
    "cost_usd", "frames", "latency_ms", "duration_ms", "error", "error_code",
    "degraded", "degradations", "eval_id", "sample_id", "metrics", "unverified",
    "gt_status", "patch", "ops", "version", "proposed_version", "stage",
    "result", "severity", "issues", "count", "total", "passed",
    # 032 勘查循环的载荷键。**不登记即被 `_safe_payload` 静默丢弃**，
    # 新增字段必须先加到这里，否则轨迹与前端都看不到。
    "investigation_id", "job_id", "op", "step_index", "budget_used", "budget_total",
    "budget_left", "coverage_delta", "role", "prompt_version", "invariant",
    "violated", "retry_index", "snapshot_id", "extension_reason", "ack_estimate",
    "gaps_count", "corrections_count", "findings_count", "degraded_tools",
    "is_projection", "free_signal_passed", "review_verdict", "coverage_partition",
}


def _safe_payload(payload: dict | None) -> dict:
    safe: dict[str, Any] = {}
    for key, value in (payload or {}).items():
        if key not in SAFE_PAYLOAD_KEYS:
            continue
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        if len(encoded) <= 12000:
            safe[key] = value
    return safe


def append(db: Database, *, tenant_id: str, user_id: str, run_id: str,
           event_type: str, payload: dict | None = None,
           round_index: int | None = None) -> dict:
    if event_type not in EVENT_TYPES:
        raise ValueError("unsupported run event type")
    if event_type in REQUIRED_ROUND_TYPES and (round_index is None or round_index < 1):
        raise ValueError("round event requires a positive round_index")
    if event_type in NULL_ROUND_TYPES:
        round_index = None
    created_at = now_iso()
    event_id = gen_id("evt_")
    safe = _safe_payload(payload)
    with db.tx() as cur:
        cur.execute("SELECT COALESCE(MAX(seq), 0) AS seq FROM agent_run_events WHERE run_id = ?",
                    (run_id,))
        row = cur.fetchone()
        seq = int(dict(row)["seq"] if isinstance(row, dict) else row[0]) + 1
        cur.execute(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (event_id, run_id, tenant_id, user_id, seq, event_type, round_index,
             json.dumps(safe, ensure_ascii=False), created_at))
    return {"schema_version": "reasoning.run_event@1", "event_id": event_id,
            "run_id": run_id, "seq": seq, "type": event_type, "round_index": round_index,
            "payload": safe, "created_at": created_at}


def _from_row(row: dict) -> dict:
    return {"schema_version": "reasoning.run_event@1", "event_id": row["event_id"],
            "run_id": row["run_id"], "seq": int(row["seq"]), "type": row["type"],
            "round_index": row["round_index"], "payload": json.loads(row["payload_json"] or "{}"),
            "created_at": row["created_at"]}


def list_events(db: Database, tenant_id: str, user_id: str, run_id: str, *,
                after_seq: int = 0, limit: int = 500) -> list[dict]:
    rows = db.query(
        "SELECT * FROM agent_run_events WHERE run_id = ? AND tenant_id = ? AND user_id = ?"
        " AND seq > ? ORDER BY seq LIMIT ?",
        (run_id, tenant_id, user_id, max(0, int(after_seq)), max(1, min(int(limit), 1000))))
    return [_from_row(dict(row)) for row in rows]


def last_seq(db: Database, tenant_id: str, user_id: str, run_id: str) -> int:
    row = db.one("SELECT COALESCE(MAX(seq), 0) AS seq FROM agent_run_events"
                 " WHERE run_id = ? AND tenant_id = ? AND user_id = ?",
                 (run_id, tenant_id, user_id))
    return int(dict(row)["seq"] if row else 0)
