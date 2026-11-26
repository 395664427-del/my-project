"""写操作提案与一次性确认（011 FR-042/069/087）。

Agent/MCP/A2A 都只能“提案”；确认令牌只展示一次、只存哈希、只可使用一次。
执行由调用方（REST/MCP/A2A 适配器）在验证令牌后调用平台既有接口完成。
"""

from __future__ import annotations

import hashlib
import json
import secrets

from .db import Database, now_iso
from .security import gen_id

ALLOWED = ("start_analysis", "export_evidence", "disposition")


class ActionError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def propose(db: Database, *, tenant_id: str, user_id: str, action: str,
            payload: dict) -> dict:
    if action not in ALLOWED:
        raise ActionError("unsupported", action)
    request_id = gen_id("act_")
    token = secrets.token_urlsafe(24)
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO action_requests (request_id, tenant_id, user_id, action,"
            " payload_json, status, confirmation_hash, expires_at, result_json,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (request_id, tenant_id, user_id, action, json.dumps(payload, ensure_ascii=False),
             "proposed", digest, None, "{}", now, now),
        )
    return {"request_id": request_id, "action": action, "status": "proposed",
            "payload": payload, "confirmation_token": token, "one_time": True}


def verify(db: Database, *, tenant_id: str, user_id: str, request_id: str,
           token: str) -> tuple[dict, dict]:
    row = db.one(
        "SELECT * FROM action_requests WHERE request_id = ? AND tenant_id = ? AND user_id = ?",
        (request_id, tenant_id, user_id))
    if not row:
        raise ActionError("not_found", request_id)
    data = dict(row)
    if data.get("status") != "proposed":
        raise ActionError("confirmation_expired", "already handled")
    expected = hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()
    if not token or expected != data.get("confirmation_hash"):
        raise ActionError("confirmation_expired", "invalid token")
    payload = json.loads(data.get("payload_json") or "{}")
    return data, payload


def mark_executed(db: Database, request_id: str, result: dict) -> None:
    with db.tx() as cur:
        cur.execute(
            "UPDATE action_requests SET status = 'executed', result_json = ?,"
            " updated_at = ? WHERE request_id = ?",
            (json.dumps(result, ensure_ascii=False, default=str), now_iso(), request_id),
        )


def get(db: Database, tenant_id: str, user_id: str, request_id: str) -> dict | None:
    row = db.one(
        "SELECT request_id, action, payload_json, status, result_json, created_at, updated_at"
        " FROM action_requests WHERE request_id = ? AND tenant_id = ? AND user_id = ?",
        (request_id, tenant_id, user_id))
    if not row:
        return None
    data = dict(row)
    data["payload"] = json.loads(data.pop("payload_json") or "{}")
    data["result"] = json.loads(data.pop("result_json") or "{}")
    return data
