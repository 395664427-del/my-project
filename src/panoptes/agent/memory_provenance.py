"""记忆出处与撤回传播（033 T105 / FR-060/061）。

两条硬约束：

1. **缺出处不落库**：写入记忆前必须先 `validate_source()`（run/evidence/version
   三项齐全），否则拒绝；
2. **撤回可传播**：撤回写入 `memory_withdrawals`（append-only），检索侧用
   `NOT EXISTS` 过滤；平台报告不缓存撤回状态，因此撤回后要求**重新渲染/重跑**，
   由调用方按 `propagation` 执行——这里不假装已经改了历史报告。

`withdraw()` 幂等：重复撤回返回 `already=True`，不产生第二条记录。

**报告传播（033 T118）**：`affected_reports()` 找出 `reasoning_reports` 里引用了该记录
的报告，`mark_reports_stale()` 把它们的 `status` 置为 `stale`（只改状态，不改写历史正文）。
任务目录里的 `report*.md/html` 由平台层 `platform/memory_withdraw.py` 扫描并写
`report.stale.json` 标记文件——**不伪造"已重渲染"**。
"""

from __future__ import annotations

import sqlite3
import time
from typing import Any

KINDS = ("event", "entity", "timeline", "negative")
REQUIRED_SOURCE_FIELDS = ("run_id", "evidence_ids", "version")


def validate_source(source: Any) -> tuple[bool, str]:
    """出处校验：run_id 非空、evidence_ids 非空、version 非空。"""
    if not isinstance(source, dict):
        return False, "source_not_object"
    for field in REQUIRED_SOURCE_FIELDS:
        value = source.get(field)
        if field == "evidence_ids":
            if not isinstance(value, list) or not value:
                return False, "missing_evidence_ids"
        elif not str(value or "").strip():
            return False, f"missing_{field}"
    return True, ""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _kind(kind: str) -> str:
    value = str(kind or "")
    if value not in KINDS:
        raise ValueError(f"unsupported_kind:{value}")
    return value


def is_withdrawn(db: Any, *, tenant_id: str, user_id: str, kind: str,
                 record_id: str) -> bool:
    rows = db.query(
        "SELECT 1 AS ok FROM memory_withdrawals WHERE tenant_id = ? AND user_id = ?"
        " AND record_kind = ? AND record_id = ? LIMIT 1",
        (tenant_id, user_id, _kind(kind), str(record_id)))
    return bool(rows)


def list_withdrawals(db: Any, *, tenant_id: str, user_id: str,
                     kind: str = "") -> list[dict[str, Any]]:
    sql = ("SELECT withdrawal_id, record_kind, record_id, reason, withdrawn_at"
           " FROM memory_withdrawals WHERE tenant_id = ? AND user_id = ?")
    params: list[Any] = [tenant_id, user_id]
    if kind:
        sql += " AND record_kind = ?"
        params.append(_kind(kind))
    sql += " ORDER BY withdrawn_at DESC"
    return [dict(row) for row in db.query(sql, tuple(params))]


def withdraw(db: Any, *, tenant_id: str, user_id: str, kind: str, record_id: str,
             reason: str = "", clock: Any = None) -> dict[str, Any]:
    """撤回一条记忆；返回是否新撤回 + 需要传播的动作清单。"""
    record_id = str(record_id or "").strip()
    if not record_id:
        raise ValueError("record_id_required")
    kind = _kind(kind)
    if is_withdrawn(db, tenant_id=tenant_id, user_id=user_id, kind=kind,
                    record_id=record_id):
        return {"withdrawn": False, "already": True, "kind": kind,
                "record_id": record_id, "propagation": _propagation()}
    import uuid

    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_withdrawals (withdrawal_id, tenant_id, user_id,"
            " record_kind, record_id, reason, withdrawn_at) VALUES (?,?,?,?,?,?,?)",
            (f"wdr_{uuid.uuid4().hex[:12]}", tenant_id, user_id, kind, record_id,
             str(reason or "")[:500], (clock or _now)()))
    return {"withdrawn": True, "already": False, "kind": kind,
            "record_id": record_id, "propagation": _propagation()}


def _like_escape(value: str) -> str:
    """LIKE 转义：记录 id 里可能含 `%`/`_`，不转义会误伤别的报告。"""
    return str(value).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def affected_reports(db: Any, *, tenant_id: str, user_id: str,
                     record_id: str) -> list[dict[str, Any]]:
    """`reasoning_reports` 里正文引用了该记录的报告（逐版本）。"""
    needle = _like_escape(str(record_id or ""))
    if not needle:
        return []
    rows = db.query(
        "SELECT report_id, report_version, run_id, status FROM reasoning_reports"
        " WHERE tenant_id = ? AND user_id = ? AND report_json LIKE ? ESCAPE '\\'"
        " ORDER BY report_id, report_version",
        (tenant_id, user_id, f"%{needle}%"))
    return [dict(row) for row in rows]


def mark_reports_stale(db: Any, *, tenant_id: str, user_id: str, record_id: str,
                       reason: str = "") -> list[dict[str, Any]]:
    """把引用该记录的报告标 `stale`；幂等（已是 stale 的不重复写）。"""
    marked: list[dict[str, Any]] = []
    for row in affected_reports(db, tenant_id=tenant_id, user_id=user_id,
                                record_id=record_id):
        already = str(row.get("status") or "") == "stale"
        if not already:
            with db.tx() as cur:
                cur.execute(
                    "UPDATE reasoning_reports SET status = 'stale'"
                    " WHERE report_id = ? AND report_version = ?"
                    " AND tenant_id = ? AND user_id = ?",
                    (row["report_id"], int(row["report_version"]), tenant_id, user_id))
        marked.append({**row, "status": "stale", "already_stale": already,
                       "reason": str(reason or "")[:200]})
    return marked


def _propagation() -> dict[str, Any]:
    """撤回后的传播要求；平台报告不缓存状态，必须重渲染/重跑。"""
    return {
        "recall_filtered": True,
        "report_rerender_required": True,
        "rerun_required": True,
        "note_zh": "检索已过滤该条；历史报告需重渲染/重跑，系统不伪造已更新",
        "note_en": "recall filters it out; historical reports must be re-rendered or "
                   "re-run; the system does not pretend they were updated",
    }


__all__ = ["KINDS", "REQUIRED_SOURCE_FIELDS", "affected_reports", "is_withdrawn",
           "list_withdrawals", "mark_reports_stale", "validate_source", "withdraw"]
