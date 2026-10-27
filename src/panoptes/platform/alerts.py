"""风险预警与处置闭环（011 FR-038–044）。

状态机白名单是代码，不是提示词：

    open → acknowledged → dispatched → reviewing → resolved
      │         │              │           └→ escalated
      └→ false_positive ←──────┘

每次转换写 `alert_transitions`（追加式）；反馈写 `alert_feedback` 进入评测，但
**不改写历史 Claim**。高风险/低置信度自动进入人工复核队列。
"""

from __future__ import annotations

import json
from typing import Any

from .db import Database, now_iso
from .security import gen_id

STATUSES = ("open", "acknowledged", "dispatched", "reviewing",
            "false_positive", "resolved", "escalated")

TRANSITIONS: dict[str, set[str]] = {
    "open": {"acknowledged", "false_positive", "escalated"},
    "acknowledged": {"dispatched", "false_positive", "escalated"},
    "dispatched": {"reviewing", "false_positive", "escalated"},
    "reviewing": {"resolved", "false_positive", "escalated"},
    "escalated": {"reviewing", "resolved", "false_positive"},
    "false_positive": set(),
    "resolved": set(),
}


class AlertError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def needs_review(*, severity: str, confidence: float | None, status: str = "open") -> bool:
    return status not in ("resolved", "false_positive") and (
        severity == "high" or (confidence is not None and confidence < 0.5))


def _loads(raw: str, default: Any) -> Any:
    try:
        return json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default


def _alert_dict(row: Any) -> dict:
    data = dict(row)
    confidence = _loads(data.get("review_json", ""), {}).get("confidence")
    return {
        "alert_id": data["alert_id"],
        "tenant_id": data["tenant_id"],
        "user_id": data["user_id"],
        "pack_id": data.get("pack_id", ""),
        "task_id": data.get("task_id", ""),
        "event_id": data.get("event_id", ""),
        "risk_type": data.get("risk_type", ""),
        "severity": data.get("severity", "medium"),
        "claim_ids": _loads(data.get("claim_ids_json", ""), []),
        "citation_ids": _loads(data.get("citation_ids_json", ""), []),
        "recommendation": {
            "zh": data.get("recommendation_zh", ""),
            "en": data.get("recommendation_en", ""),
        },
        "assignee": data.get("assignee", ""),
        "queue": data.get("queue", ""),
        "status": data.get("status", "open"),
        "review": _loads(data.get("review_json", ""), {}),
        "review_required": needs_review(
            severity=data.get("severity", "medium"), confidence=confidence,
            status=data.get("status", "open")),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
    }


def create_alert(db: Database, *, tenant_id: str, user_id: str, risk_type: str,
                 severity: str, recommendation_zh: str, recommendation_en: str,
                 pack_id: str = "", task_id: str = "", event_id: str = "",
                 claim_ids: list[str] | None = None,
                 citation_ids: list[str] | None = None,
                 assignee: str = "", queue: str = "",
                 confidence: float | None = None) -> dict:
    if severity not in ("low", "medium", "high"):
        raise AlertError("validation_failed", "severity must be low/medium/high")
    if not recommendation_zh.strip() or not recommendation_en.strip():
        raise AlertError("bilingual_missing", "recommendation requires zh/en")
    alert_id = gen_id("alert_")
    now = now_iso()
    review = {"confidence": confidence, "required": needs_review(
        severity=severity, confidence=confidence)}
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO alerts (alert_id, tenant_id, user_id, pack_id, task_id, event_id,"
            " risk_type, severity, claim_ids_json, citation_ids_json, recommendation_zh,"
            " recommendation_en, assignee, queue, status, review_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (alert_id, tenant_id, user_id, pack_id, task_id, event_id, risk_type, severity,
             json.dumps(claim_ids or [], ensure_ascii=False),
             json.dumps(citation_ids or [], ensure_ascii=False),
             recommendation_zh, recommendation_en, assignee, queue, "open",
             json.dumps(review, ensure_ascii=False), now, now),
        )
    alert = get_alert(db, tenant_id, user_id, alert_id)
    assert alert is not None
    return alert


def get_alert(db: Database, tenant_id: str, user_id: str, alert_id: str) -> dict | None:
    row = db.one(
        "SELECT * FROM alerts WHERE alert_id = ? AND tenant_id = ? AND user_id = ?",
        (alert_id, tenant_id, user_id),
    )
    return _alert_dict(row) if row else None


def list_alerts(db: Database, tenant_id: str, user_id: str, *, status: str = "",
                queue: str = "", review_only: bool = False, limit: int = 100) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    if status:
        clauses.append("status = ?")
        params.append(status)
    if queue:
        clauses.append("queue = ?")
        params.append(queue)
    params.append(max(1, min(int(limit or 100), 500)))
    rows = db.query(
        f"SELECT * FROM alerts WHERE {' AND '.join(clauses)}"
        " ORDER BY created_at DESC LIMIT ?",
        tuple(params),
    )
    items = [_alert_dict(row) for row in rows]
    if review_only:
        items = [item for item in items if item["review_required"]]
    return items


def transition_alert(db: Database, tenant_id: str, user_id: str, alert_id: str,
                     target: str, *, actor: str, note: str = "",
                     assignee: str = "", queue: str = "") -> dict:
    current = get_alert(db, tenant_id, user_id, alert_id)
    if not current:
        raise AlertError("not_found", alert_id)
    if target not in STATUSES:
        raise AlertError("validation_failed", "unknown status")
    if target not in TRANSITIONS.get(current["status"], set()):
        raise AlertError(
            "invalid_transition", f"{current['status']} -> {target}")
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "UPDATE alerts SET status = ?, assignee = COALESCE(NULLIF(?, ''), assignee),"
            " queue = COALESCE(NULLIF(?, ''), queue), updated_at = ?"
            " WHERE alert_id = ? AND tenant_id = ? AND user_id = ?",
            (target, assignee, queue, now, alert_id, tenant_id, user_id),
        )
        cur.execute(
            "INSERT INTO alert_transitions (alert_id, tenant_id, from_status, to_status,"
            " actor, user_id, note, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (alert_id, tenant_id, current["status"], target, actor, user_id, note[:500], now),
        )
    fresh = get_alert(db, tenant_id, user_id, alert_id)
    assert fresh is not None
    return fresh


def list_transitions(db: Database, tenant_id: str, alert_id: str, limit: int = 100) -> list[dict]:
    rows = db.query(
        "SELECT from_status, to_status, actor, user_id, note, created_at"
        " FROM alert_transitions WHERE alert_id = ? AND tenant_id = ?"
        " ORDER BY created_at, id LIMIT ?",
        (alert_id, tenant_id, max(1, min(int(limit or 100), 500))),
    )
    return [dict(row) for row in rows]


def record_feedback(db: Database, *, tenant_id: str, user_id: str, alert_id: str,
                    verdict: str, note: str = "", eval_hint: str = "") -> dict:
    """反馈进入评测队列；**不修改历史 Claim/Alert 文案**。"""
    if verdict not in ("true_positive", "false_positive", "needs_more_evidence"):
        raise AlertError("validation_failed", "verdict")
    if not get_alert(db, tenant_id, user_id, alert_id):
        raise AlertError("not_found", alert_id)
    feedback_id = gen_id("fb_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO alert_feedback (feedback_id, tenant_id, user_id, alert_id,"
            " verdict, note, eval_hint, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (feedback_id, tenant_id, user_id, alert_id, verdict, note[:1000],
             eval_hint[:200], now_iso()),
        )
    return {"feedback_id": feedback_id, "alert_id": alert_id, "verdict": verdict}


def list_feedback(db: Database, tenant_id: str, user_id: str, *, alert_id: str = "",
                  limit: int = 100) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    if alert_id:
        clauses.append("alert_id = ?")
        params.append(alert_id)
    params.append(max(1, min(int(limit or 100), 500)))
    rows = db.query(
        f"SELECT * FROM alert_feedback WHERE {' AND '.join(clauses)}"
        " ORDER BY created_at DESC LIMIT ?",
        tuple(params),
    )
    return [dict(row) for row in rows]


def sync_task_events(db: Database, *, tenant_id: str, user_id: str, task: dict,
                     package: dict, recommendations: dict | None = None) -> list[dict]:
    """把任务事件同步成预警（幂等：同 task+event 只建一条）。"""
    created: list[dict] = []
    for event in package.get("events") or []:
        event_id = str(event.get("event_id") or "")
        if not event_id:
            continue
        existing = db.one(
            "SELECT alert_id FROM alerts WHERE tenant_id = ? AND user_id = ?"
            " AND task_id = ? AND event_id = ?",
            (tenant_id, user_id, task.get("id", ""), event_id),
        )
        if existing:
            continue
        severity = str(event.get("severity") or "medium")
        name_zh = str(event.get("name_zh") or "风险事件")
        name_en = str(event.get("name_en") or "Risk event")
        rec = (recommendations or {}).get(name_zh) or {}
        created.append(create_alert(
            db, tenant_id=tenant_id, user_id=user_id,
            risk_type=str(event.get("type") or event.get("category_code") or "event"),
            severity=severity,
            recommendation_zh=str(rec.get("zh") or f"{name_zh}：建议人工复核证据帧与测量值。"),
            recommendation_en=str(rec.get("en") or f"{name_en}: review evidence frames and measurements."),
            pack_id=str(task.get("pack") or ""), task_id=str(task.get("id") or ""),
            event_id=event_id,
            confidence=event.get("confidence") if isinstance(event.get("confidence"), (int, float)) else None,
            queue="high_risk_review" if severity == "high" else "",
        ))
    return created
