"""计划确认令牌（011 FR-007/013/084）。

令牌 = `v1.<base64url(payload)>.<hmac>`；payload 只含计划/租户/用户/范围哈希/过期。
**一次性**由数据库状态保证：确认成功后计划状态从 `awaiting_confirmation` 变为
`approved`，同一令牌再次提交会被拒绝（不是靠客户端自觉）。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


class ConfirmationError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def scope_hash(plan: dict[str, Any]) -> str:
    """范围/目标/成本指纹；任何改变都需要重新确认（FR-084）。"""
    material = {
        "level": plan.get("level"),
        "scope": plan.get("scope") or {},
        "steps": [
            {"id": s.get("id") or s.get("step_id"), "use": s.get("use")}
            for s in (plan.get("steps") or [])
        ],
        "estimated_cost": plan.get("estimated_cost") or {},
        "estimated_duration_s": plan.get("estimated_duration_s"),
        "pack_id": plan.get("pack_id"),
        "recipe_id": plan.get("recipe_id"),
    }
    raw = json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_plan_token(secret: bytes, *, plan_id: str, tenant_id: str, user_id: str,
                     plan_hash: str, ttl_s: int = 900) -> str:
    payload = {
        "p": plan_id, "t": tenant_id, "u": user_id, "h": plan_hash,
        "e": int(time.time()) + max(60, int(ttl_s)),
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    sig = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"v1.{body}.{sig}"


def verify_plan_token(secret: bytes, token: str) -> dict | None:
    try:
        version, body, sig = str(token or "").split(".", 2)
        if version != "v1":
            return None
        expected = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return None
        data = json.loads(_b64d(body).decode("utf-8"))
        if int(data.get("e") or 0) <= int(time.time()):
            return None
        if not all(str(data.get(k) or "") for k in ("p", "t", "u", "h")):
            return None
        return data
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
