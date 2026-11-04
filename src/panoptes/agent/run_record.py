"""运行记录与复现包（011 FR-070/085；contracts/run-record.schema.json）。

记录必须回答五件事：谁、什么意图/计划、用了哪些版本、基于哪些证据、花了多少成本、
哪里降级。记录本身不含 prompt 原文、工具原文或凭证；只存哈希与摘要。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..platform.db import Database, now_iso
from ..platform.security import gen_id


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


def write(db: Database, record: dict, *, var_dir: str | Path | None = None) -> dict:
    """写库 + 可选写入复现包 JSON（`var/agent_runs/<run_id>.json`）。"""
    run_id = str(record.get("run_id") or "")
    if not run_id.startswith("run_"):
        raise ValueError("run_id 必须以 run_ 开头")
    existing = get(db, str(record.get("tenant_id") or ""), str(record.get("user_id") or ""), run_id)
    if existing:
        # Async acceptance writes the queued record first; completion replaces that
        # mutable run summary while events and answer snapshots remain append-only.
        record["created_at"] = existing.get("created_at") or record.get("created_at")
        if existing.get("async_context") and not record.get("async_context"):
            record["async_context"] = existing["async_context"]
        # record 自带 run_id/tenant_id/user_id，而 patch 已按位置收这三个参数；
        # 不剔除会撞成 "multiple values for argument 'run_id'"（异步完成路径实测踩中）。
        fields = {k: v for k, v in record.items()
                  if k not in ("run_id", "tenant_id", "user_id")}
        patch(db, str(record.get("tenant_id") or ""), str(record.get("user_id") or ""),
              run_id, **fields)
    else:
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO agent_run_records (run_id, tenant_id, user_id, conversation_id,"
                " task_id, status, record_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    run_id, record.get("tenant_id", ""), record.get("user_id", ""),
                    record.get("conversation_id", ""), record.get("task_id", ""),
                    str((record.get("plan") or {}).get("status") or "completed"),
                    _dumps(record), record.get("created_at") or now_iso(),
                ),
            )
    if var_dir:
        target = Path(var_dir) / "agent_runs"
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{run_id}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


def patch(db: Database, tenant_id: str, user_id: str, run_id: str, **fields) -> dict | None:
    """更新一条运行记录（只允许覆盖顶层字段；用于确认后补 task_id/status）。"""
    record = get(db, tenant_id, user_id, run_id)
    if not record:
        return None
    updated = {**record, **fields}
    # 显式传入的 status 优先：否则 plan.status 为 running 时会把终态又写回 running。
    status = str(fields.get("status") or (updated.get("plan") or {}).get("status")
                 or updated.get("status") or "completed")
    # task_id 是独立列：`latest_for_task` 按列查询，只写 record_json 会让
    # “报告页按 task 找 Agent 运行”永远 404。
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_run_records SET status = ?, task_id = ?, conversation_id = ?,"
            " record_json = ? WHERE run_id = ? AND tenant_id = ? AND user_id = ?",
            (status, str(updated.get("task_id") or ""),
             str(updated.get("conversation_id") or ""), _dumps(updated),
             run_id, tenant_id, user_id),
        )
    return updated


#: 任务终态 → 运行记录终态。任务与运行记录是同一次执行的两个视角：
#: 任务落了终态而记录停在 running，报告页就会永远显示"执行中"（2026-10-26 实测）。
_TASK_TO_RUN_STATUS = {"succeeded": "completed", "failed": "failed", "canceled": "canceled"}
_STEP_TERMINAL = {"succeeded", "failed", "skipped", "degraded"}


def sync_task_status(db: Database, *, tenant_id: str, user_id: str, task_id: str,
                     status: str) -> int:
    """任务落终态时同步它关联的 Agent 运行记录（返回更新的记录数）。

    统计/监测任务由对话入口直接建任务，没有 A3 的"计划确认"路径去补终态；
    这里把 `tasks._finish` 变成唯一收口点，避免两套状态各说各话。
    已是终态的记录不覆盖（A3 计划路径自己写过，不能倒着改回）。
    """
    target = _TASK_TO_RUN_STATUS.get(status)
    if not target or not task_id:
        return 0
    rows = db.query(
        "SELECT run_id, record_json FROM agent_run_records"
        " WHERE tenant_id = ? AND user_id = ? AND task_id = ?",
        (tenant_id, user_id, task_id),
    )
    changed = 0
    for row in rows:
        row = dict(row)
        try:
            record = json.loads(row["record_json"])
        except (TypeError, ValueError):
            continue
        plan = dict(record.get("plan") or {})
        if str(plan.get("status") or "") in ("completed", "failed", "canceled"):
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
        # 顶层 status 也要落到终态：不写的话记录会永远显示 running，
        # 而 plan.status 已是 completed——前端两个字段各说各话（2026-11-01 实测）。
        patch(db, tenant_id, user_id, str(row["run_id"]), status=target,
              plan=plan, steps=steps)
        changed += 1
    return changed


def get(db: Database, tenant_id: str, user_id: str, run_id: str) -> dict | None:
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


def latest_for_task(db: Database, tenant_id: str, user_id: str, task_id: str) -> dict | None:
    row = db.one(
        "SELECT record_json FROM agent_run_records WHERE tenant_id = ? AND user_id = ?"
        " AND task_id = ? ORDER BY created_at DESC LIMIT 1",
        (tenant_id, user_id, task_id),
    )
    if not row:
        return None
    try:
        return json.loads(dict(row)["record_json"])
    except (TypeError, ValueError):
        return None


def list_runs(db: Database, tenant_id: str, user_id: str, *, limit: int = 50) -> list[dict]:
    rows = db.query(
        "SELECT run_id, task_id, conversation_id, status, created_at"
        " FROM agent_run_records WHERE tenant_id = ? AND user_id = ?"
        " ORDER BY created_at DESC LIMIT ?",
        (tenant_id, user_id, max(1, min(int(limit or 50), 200))),
    )
    return [dict(row) for row in rows]


def new_run_id() -> str:
    return gen_id("run_")
