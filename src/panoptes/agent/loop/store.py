"""状态持久化（032 · T028）。

**为什么只存"最新状态 + 步骤投影"**：状态本身是唯一真值（JSON），步骤表只用于
查询与展示——**绝不回读进转移**。一旦允许从步骤表反推状态，就会出现两份真相，
I4（足迹完整）也就无法断言。

租户纪律：所有读写都带 `tenant_id + user_id`；跨用户访问返回 None（与"不存在"同形）。
"""

from __future__ import annotations

import json
import time
from typing import Any

from ...platform.db import Database
from ...platform.security import gen_id
from .state import InvestigationState


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def save(db: Database, state: InvestigationState, *, tenant_id: str, user_id: str,
         conversation_id: str = "") -> None:
    """写入最新状态与新增步骤（幂等：同一 `state_version` 覆盖）。"""
    data = state.to_dict()
    scope = data.get("scope") or {}
    question = data.get("question") or {}
    conversation_id = str(conversation_id or scope.get("conversation_id") or "")
    now = _now()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id,"
            " conversation_id, role_id, status, preset, question_zh, question_en,"
            " state_version, job_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(investigation_id) DO UPDATE SET"
            " status=excluded.status, state_version=excluded.state_version,"
            " conversation_id=excluded.conversation_id, updated_at=excluded.updated_at",
            (state.investigation_id, tenant_id, user_id, str(scope.get("video_id") or ""),
             conversation_id, state.role_id, state.status,
             str((data.get("budget") or {}).get("preset") or "standard"),
             str(question.get("text") or ""), str(question.get("text") or ""),
             int(data.get("state_version") or 1), str((data.get("job") or {}).get("job_id") or ""),
             now, now),
        )
        cur.execute(
            "INSERT INTO investigation_states (investigation_id, tenant_id, user_id,"
            " state_version, status, state_json, updated_at) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(investigation_id) DO UPDATE SET"
            " state_version=excluded.state_version, status=excluded.status,"
            " state_json=excluded.state_json, updated_at=excluded.updated_at",
            (state.investigation_id, tenant_id, user_id, int(data.get("state_version") or 1),
             state.status, json.dumps(data, ensure_ascii=False), now),
        )
        # 步骤表只追加"尚未落库"的序号，避免每次全量重写。
        cur.execute(
            "SELECT COALESCE(MAX(step_seq), 0) AS m FROM investigation_steps"
            " WHERE investigation_id = ?", (state.investigation_id,))
        row = cur.fetchone()
        done = int((dict(row)["m"] if isinstance(row, dict) else row[0]) or 0)
        for step in state.steps:
            seq = int(step.get("step_seq") or 0)
            if seq <= done:
                continue
            cur.execute(
                "INSERT INTO investigation_steps (step_id, investigation_id, tenant_id, user_id,"
                " step_seq, phase, op, decision, rejection_code, cost_json, coverage_json, at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (gen_id("istp_"), state.investigation_id, tenant_id, user_id, seq,
                 str(step.get("phase") or "decide"), step.get("op"),
                 str(step.get("decision") or "accepted"), step.get("rejection_code"),
                 json.dumps(step.get("cost") or {}, ensure_ascii=False),
                 json.dumps(step.get("coverage_after") or {}, ensure_ascii=False),
                 str(step.get("at") or now)),
            )


def load(db: Database, investigation_id: str, *, tenant_id: str, user_id: str) -> InvestigationState | None:
    """按属主读取最新状态。跨用户/不存在一律返回 None（不泄露存在性）。"""
    rows = db.query(
        "SELECT state_json FROM investigation_states"
        " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?",
        (str(investigation_id), tenant_id, user_id),
    )
    if not rows:
        return None
    row = dict(rows[0])
    try:
        return InvestigationState.from_dict(json.loads(row["state_json"]))
    except (TypeError, ValueError):
        return None


def load_latest(db: Database, *, tenant_id: str, user_id: str, video_id: str,
                conversation_id: str) -> InvestigationState | None:
    """按"视频 + 会话"读上一轮账本（FR-053 / T097）。

    不能只按 `video_id` 查：同一用户在同一视频上可能开两个会话，按视频取最新
    会把另一个会话的覆盖/结论串进来。`conversation_id` 为空时直接返回 None——
    宁可不接续，也不猜。
    """
    conversation_id = str(conversation_id or "")
    if not conversation_id:
        return None
    rows = db.query(
        "SELECT investigation_id FROM investigations"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND conversation_id = ?"
        " ORDER BY updated_at DESC, created_at DESC LIMIT 1",
        (tenant_id, user_id, str(video_id or ""), conversation_id),
    )
    if not rows:
        return None
    return load(db, str(dict(rows[0])["investigation_id"]),
                tenant_id=tenant_id, user_id=user_id)


def list_recent(db: Database, *, tenant_id: str, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT investigation_id, video_id, role_id, status, state_version, created_at, updated_at"
        " FROM investigations WHERE tenant_id = ? AND user_id = ?"
        " ORDER BY created_at DESC LIMIT ?",
        (tenant_id, user_id, max(1, min(int(limit or 20), 200))),
    )
    return [dict(r) for r in rows]


def steps(db: Database, investigation_id: str, *, tenant_id: str, user_id: str) -> list[dict[str, Any]]:
    rows = db.query(
        "SELECT step_seq, phase, op, decision, rejection_code, cost_json, coverage_json, at"
        " FROM investigation_steps WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?"
        " ORDER BY step_seq ASC",
        (str(investigation_id), tenant_id, user_id),
    )
    out = []
    for row in rows:
        item = dict(row)
        item["cost"] = json.loads(item.pop("cost_json") or "{}")
        item["coverage_after"] = json.loads(item.pop("coverage_json") or "{}")
        out.append(item)
    return out


__all__ = ["list_recent", "load", "load_latest", "save", "steps"]
