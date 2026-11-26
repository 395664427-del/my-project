"""跨轮上下文（011 FR-004/005）。

不新建“记忆库”：已确认的硬约束与所选范围随 assistant 消息的 `payload.agent`
落库，读取时取最近一条；用户明确修改（例如换视频/改时间范围）时由新槽位覆盖。
这样不会出现“记忆里有一套、界面显示另一套”的双写漂移。
"""

from __future__ import annotations

import json
from typing import Any

from ..platform.db import Database

STATE_KEY = "agent"


def prior_from_payload(payload: dict | None) -> dict:
    if not isinstance(payload, dict):
        return {}
    state = payload.get(STATE_KEY)
    if not isinstance(state, dict):
        return {}
    slots = state.get("slots") if isinstance(state.get("slots"), dict) else {}
    reasoning = state.get("reasoning") if isinstance(
        state.get("reasoning"), dict) else {}
    return {
        "video_ids": slots.get("video_ids") or [],
        "task_id": slots.get("task_id") or "",
        "time_range": slots.get("time_range"),
        "camera_id": slots.get("camera_id") or "",
        "site_id": slots.get("site_id") or "",
        "pack": slots.get("pack") or "",
        "question_type": slots.get("question_type") or "",
        "deep_reasoning": bool(slots.get("deep_reasoning")),
        "scanned_ranges": reasoning.get("scanned_ranges") or [],
        # T-20261110-02：Video Agent Loop 的覆盖图/未看区间（只有 map，不含像素）。
        "coverage": reasoning.get("coverage") or {},
        "unseen": reasoning.get("unseen") or [],
        "not_fine": reasoning.get("not_fine") or [],
        "evidence_budget": reasoning.get("evidence_budget") or {},
        "last_run_id": reasoning.get("last_run_id") or "",
        "last_claim_id": reasoning.get("last_claim_id") or "",
        "refuted_premises": reasoning.get("refuted_premises") or [],
        "hard_constraints": state.get("hard_constraints") or {},
        "soft_constraints": state.get("soft_constraints") or {},
    }


def prior_state(db: Database, tenant_id: str, user_id: str, conversation_id: str) -> dict:
    """取最近一条带 `payload.agent` 的 assistant 消息作为上轮状态。"""
    if not conversation_id:
        return {}
    rows = db.query(
        "SELECT payload_json FROM messages WHERE conversation_id = ? AND tenant_id = ?"
        " AND user_id = ? AND role = 'assistant' ORDER BY created_at DESC, id DESC LIMIT 20",
        (conversation_id, tenant_id, user_id),
    )
    for row in rows:
        try:
            payload = json.loads(dict(row).get("payload_json") or "{}")
        except (TypeError, ValueError):
            continue
        state = prior_from_payload(payload)
        if state:
            return state
    return {}


def state_payload(intent: dict, reasoning: dict | None = None) -> dict:
    """写入 assistant 消息 payload 的最小状态（不含租户/用户 id）。

    `reasoning` 是深推理的“工作记忆”摘要：看过哪些区间、题型、最近 Claim。
    只存区间与 id，不存观察原文，也不存 prompt。
    """
    slots = intent.get("slots") or {}
    payload = {
        "slots": {
            "video_ids": slots.get("video_ids") or [],
            "task_id": slots.get("task_id") or "",
            "time_range": slots.get("time_range"),
            "camera_id": slots.get("camera_id") or "",
            "site_id": slots.get("site_id") or "",
            "pack": slots.get("pack") or "",
            "question_type": slots.get("question_type") or "",
            "deep_reasoning": bool(slots.get("deep_reasoning")),
        },
        "hard_constraints": intent.get("hard_constraints") or {},
        "soft_constraints": intent.get("soft_constraints") or {},
    }
    if reasoning:
        payload["reasoning"] = {
            "scanned_ranges": reasoning.get("scanned_ranges") or [],
            # T-20261110-02：下一轮只带覆盖图 + 未看区间，不带历史像素。
            "coverage": reasoning.get("coverage") or {},
            "unseen": reasoning.get("unseen") or [],
            "not_fine": reasoning.get("not_fine") or [],
            "evidence_budget": reasoning.get("evidence_budget") or {},
            "question_type": reasoning.get("question_type") or "",
            "last_run_id": reasoning.get("last_run_id") or "",
            "last_claim_id": reasoning.get("last_claim_id") or "",
            "refuted_premises": reasoning.get("refuted_premises") or [],
        }
    return payload


def compact_history(history: list[dict[str, Any]], max_messages: int = 16) -> list[dict]:
    """只保留最近的用户/助手文本；工具轨迹与卡片不进入提示。"""
    out: list[dict] = []
    for item in history or []:
        role = item.get("role")
        content = str(item.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            out.append({"role": role, "content": content[:1500]})
    return out[-max(1, int(max_messages or 16)):]
