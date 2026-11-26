"""Recursive credential, signed-URL, and raw-reasoning redaction."""
from __future__ import annotations

import re
from copy import deepcopy
from typing import Any
from urllib.parse import parse_qsl, urlsplit

_SECRET_KEYS = {
    "api_key", "apikey", "authorization", "token", "secret", "password",
    "access_token", "refresh_token", "credential", "credentials", "reasoning_content",
}
_SECRET_KEY_MARKERS = ("api_key", "authorization", "access_token", "refresh_token", "reasoning_content")
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}")
_TOKEN = re.compile(r"\baaas_[A-Za-z0-9_-]{8,}")
_SIGNED_QUERY = re.compile(
    r"(?i)(?:X-Amz-Signature|X-Amz-Credential|Signature|sig|token|access_token|api_key)=",
)


def redact_text(value: str) -> str:
    text = _BEARER.sub("Bearer [REDACTED]", value)
    text = _TOKEN.sub("[REDACTED_TOKEN]", text)
    if "://" in text:
        # Keep diagnostics without preserving signed query material.
        text = re.sub(r"https?://[^\s\"'<>]+", _redact_url_match, text)
    return text


def _redact_url_match(match: re.Match[str]) -> str:
    raw = match.group(0)
    trailing = ""
    while trailing != raw and raw and raw[-1] in ".,);]}":
        trailing = raw[-1] + trailing
        raw = raw[:-1]
    try:
        parts = urlsplit(raw)
        query = parse_qsl(parts.query, keep_blank_values=True)
        if not any(_SIGNED_QUERY.match(f"{key}=") for key, _ in query):
            return raw + trailing
        return "[REDACTED_URL]" + trailing
    except ValueError:
        return "[REDACTED_URL]" + trailing


def sanitize(value: Any) -> Any:
    """Return a deep-sanitized value without mutating the source."""
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            normalized = str(key).lower()
            if normalized in _SECRET_KEYS:
                result[str(key)] = "[REDACTED]"
            else:
                result[str(key)] = sanitize(item)
        return result
    if isinstance(value, (list, tuple)):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return deepcopy(value)


def secret_findings(value: Any, path: str = "$") -> list[str]:
    findings: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).lower()
            if normalized in _SECRET_KEYS:
                if item != "[REDACTED]":
                    findings.append(f"{path}.{key}:secret_field")
            else:
                findings.extend(secret_findings(item, f"{path}.{key}"))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            findings.extend(secret_findings(item, f"{path}[{index}]"))
    elif isinstance(value, str):
        if _BEARER.search(value):
            findings.append(f"{path}:bearer_token")
        if _TOKEN.search(value):
            findings.append(f"{path}:access_token")
        if _SIGNED_QUERY.search(value):
            findings.append(f"{path}:signed_url_material")
        for marker in _SECRET_KEY_MARKERS:
            if marker in value and "reasoning_content" in value:
                findings.append(f"{path}:raw_reasoning_reference")
                break
    return findings


def assert_sanitized(value: Any) -> None:
    findings = secret_findings(value)
    if findings:
        raise ValueError("sensitive material remains: " + ", ".join(findings[:8]))


__all__ = ["assert_sanitized", "redact_text", "sanitize", "secret_findings"]
