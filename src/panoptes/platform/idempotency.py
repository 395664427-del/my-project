"""提交幂等与指纹去重（003 收口，FR-021）。

两种保护，职责不同：

- **`Idempotency-Key`**（客户端指定）：同 Key 同请求 → 返回原任务（200）；同 Key 不同请求 → 409。
  作用域 `(tenant_id, user_id, key)`，保留 24 h。用于"客户端重试"这一确定性场景。
- **服务端指纹**（客户端没给 Key 时）：10 分钟内同用户、同视频、同参数的重复提交返回已有任务，
  并标 `X-Panoptes-Deduplicated: true`。用于"用户连点两次提交"。

两者都**不**拦截失败/取消的任务（那些允许立即重提），也**不**影响显式 rerun。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from . import repo
from .db import Database

KEY_MAX_LEN = 128
KEY_TTL_HOURS = 24
DEDUPE_WINDOW_MINUTES = 10

#: 进入指纹的字段（顺序固定，保证同一请求得到同一哈希）
FINGERPRINT_FIELDS = ("video_id", "mode", "concern", "pack", "strictness", "lang",
                      "model_profile_id")


def key_problem(raw: str | None) -> str:
    """客户端 Key 合法性；返回空串 = 合法。"""
    if raw is None:
        return ""
    value = str(raw)
    if not value.strip() or len(value) > KEY_MAX_LEN:
        return "idempotency_key_invalid"
    return ""


def normalize(body: dict) -> dict:
    """把提交体规范成稳定形状（缺省值显式化）。"""
    return {
        "video_id": str(body.get("video_id") or ""),
        "mode": str(body.get("mode") or "auto"),
        "concern": str(body.get("concern") or ""),
        "pack": str(body.get("pack") or "traffic"),
        "strictness": str(body.get("strictness") or "normal"),
        "lang": str(body.get("lang") or ""),
        "model_profile_id": str(body.get("model_profile_id") or ""),
    }


def fingerprint(body: dict) -> str:
    canonical = json.dumps(normalize(body), ensure_ascii=False, separators=(",", ":"),
                           sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def lookup(db: Database, *, tenant_id: str, user_id: str, key: str) -> dict | None:
    """取未过期的幂等记录；过期即删（惰性 GC，不依赖定时任务）。"""
    row = repo.get_idempotency(db, tenant_id, user_id, key)
    if not row:
        return None
    try:
        expires = datetime.fromisoformat(str(row.get("expires_at") or ""))
        if expires <= datetime.now(expires.tzinfo):
            repo.delete_expired_idempotency(db, row["expires_at"])
            return None
    except ValueError:
        return None
    return row


def remember(db: Database, *, tenant_id: str, user_id: str, key: str,
             request_hash: str, task_id: str) -> dict:
    expires = (datetime.now().astimezone() + timedelta(hours=KEY_TTL_HOURS)).isoformat(timespec="seconds")
    return repo.put_idempotency(
        db, tenant_id=tenant_id, user_id=user_id, key=key,
        request_hash=request_hash, task_id=task_id, expires_at=expires,
    )


def find_dedupe(db: Database, *, tenant_id: str, user_id: str, request_hash: str) -> dict | None:
    since = (datetime.now().astimezone() - timedelta(minutes=DEDUPE_WINDOW_MINUTES)).isoformat(timespec="seconds")
    return repo.find_dedupe_task(db, tenant_id, user_id, request_hash, since)
