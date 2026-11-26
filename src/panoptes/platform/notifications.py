"""预警通知适配器（011 FR-040）。

只实现 Webhook 的实际投递；邮件/IM/SIEM 未配置时返回 `unsupported`，不假装发送。
所有载荷先脱敏（key/token/secret/password/password_hash），通知失败也不得影响
预警状态本身。
"""

from __future__ import annotations

import ipaddress
import json
from typing import Any
from urllib.parse import urlparse

import requests

_SECRET_KEYS = ("key", "token", "secret", "password", "credential", "authorization")


def redact_payload(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if any(token in str(k).lower() for token in _SECRET_KEYS):
                out[k] = "***"
            else:
                out[k] = redact_payload(v)
        return out
    if isinstance(value, list):
        return [redact_payload(item) for item in value]
    return value


def _public_http_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.endswith(".local"):
        return False
    try:
        address = ipaddress.ip_address(host)
        if address.is_private or address.is_loopback or address.is_link_local:
            return False
    except ValueError:
        pass
    return True


def dispatch(channel: str, payload: dict, *, target: str = "", timeout_s: float = 5.0) -> dict:
    """投递一次通知；返回 `{status, channel, reason}`，不抛异常。"""
    body = redact_payload(payload)
    if channel == "web":
        return {"status": "delivered", "channel": "web", "reason": "rendered in the console",
                "payload": body}
    if channel == "webhook":
        if not target or not _public_http_url(target):
            return {"status": "unsupported", "channel": "webhook",
                    "reason": "target must be a public http(s) URL"}
        try:
            response = requests.post(target, json=body, timeout=timeout_s)
            return {"status": "delivered" if response.ok else "failed",
                    "channel": "webhook", "http_status": response.status_code,
                    "reason": "" if response.ok else "non-2xx response"}
        except requests.RequestException as exc:
            return {"status": "failed", "channel": "webhook",
                    "reason": type(exc).__name__}
    if channel in ("email", "im", "siem"):
        return {"status": "unsupported", "channel": channel,
                "reason": "channel is not configured in this deployment"}
    return {"status": "unsupported", "channel": channel, "reason": "unknown channel"}


def payload_for_alert(alert: dict) -> dict:
    """通知载荷只含接收方有权看到的事实；不含原始视频路径、prompt 或凭证。"""
    return redact_payload({
        "alert_id": alert.get("alert_id"),
        "risk_type": alert.get("risk_type"),
        "severity": alert.get("severity"),
        "status": alert.get("status"),
        "recommendation": alert.get("recommendation"),
        "claim_ids": alert.get("claim_ids"),
        "citation_ids": alert.get("citation_ids"),
        "task_id": alert.get("task_id"),
        "event_id": alert.get("event_id"),
        "assignee": alert.get("assignee"),
    })


def dumps_safe(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)
