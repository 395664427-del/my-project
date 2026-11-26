"""Safe bilingual errors for 043 InvestigationSession.

The envelope intentionally contains no raw prompt, chain of thought, credential, signed
URL, media or untrusted tool output. Details are restricted to the public API whitelist.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ...i18n.strings import t

_HTTP_STATUS: dict[str, int] = {
    "not_found": 404,
    "revision_conflict": 409,
    "superseded": 409,
    "budget_exceeded": 429,
    "trace_upstream_unavailable": 503,
    "provider_unavailable": 503,
    "provider_timeout": 504,
}
_DEFAULT_HTTP_STATUS = 422
_SAFE_LIST_FIELDS = {"question_ids", "capability_gaps", "alternatives", "field_errors"}
_SAFE_SCALAR_FIELDS = {"expected_revision", "actual_revision", "trace_ref"}


def _safe_details(value: dict[str, Any] | None) -> dict[str, Any]:
    if not value:
        return {}
    unknown = set(value) - (_SAFE_LIST_FIELDS | _SAFE_SCALAR_FIELDS)
    if unknown:
        raise ValueError("unsafe_session_error_details")
    result: dict[str, Any] = {}
    for key in _SAFE_LIST_FIELDS:
        items = value.get(key)
        if items is None:
            continue
        if not isinstance(items, list) or any(not isinstance(item, (str, dict)) for item in items):
            raise ValueError("unsafe_session_error_details")
        result[key] = items
    for key in _SAFE_SCALAR_FIELDS:
        item = value.get(key)
        if item is None:
            continue
        if key == "trace_ref":
            if not isinstance(item, dict) or set(item) - {
                "trace_id", "run_id", "contract_version", "last_event_id", "last_seq",
            }:
                raise ValueError("unsafe_session_error_details")
        elif not isinstance(item, int) or isinstance(item, bool) or item < 0:
            raise ValueError("unsafe_session_error_details")
        result[key] = item
    return result


@dataclass(frozen=True)
class SessionError(ValueError):
    """A public error with stable code, HTTP status and bilingual safe messages."""

    code: str
    status: int | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.code or not self.code.replace("_", "").isalnum():
            raise ValueError("invalid_session_error_code")
        object.__setattr__(self, "details", _safe_details(self.details))
        object.__setattr__(self, "status", self.status or _HTTP_STATUS.get(
            self.code, _DEFAULT_HTTP_STATUS,
        ))
        ValueError.__init__(self, self.code)

    def message(self, lang: str = "zh") -> str:
        key = f"session.error.{self.code}"
        try:
            return t(key, "en" if str(lang).lower().startswith("en") else "zh")
        except KeyError:
            # Unknown codes remain machine-readable; never echo arbitrary input.
            return self.code

    def to_envelope(self, *, lang: str = "zh", request_id: str = "") -> dict[str, Any]:
        error: dict[str, Any] = {
            "code": self.code,
            "message": self.message(lang),
            "request_id": request_id,
            "lang": "en" if str(lang).lower().startswith("en") else "zh",
            "detail_zh": self.message("zh"),
            "detail_en": self.message("en"),
        }
        error.update(self.details)
        return {"error": error}


class SessionNotFound(SessionError):
    def __init__(self) -> None:
        super().__init__("not_found", status=404)


class RevisionConflict(SessionError):
    def __init__(self, *, expected: int, actual: int) -> None:
        super().__init__(
            "revision_conflict",
            status=409,
            details={"expected_revision": expected, "actual_revision": actual},
        )


class CostApprovalRequired(SessionError):
    def __init__(self) -> None:
        super().__init__("cost_approval_required", status=422)


class TraceUpstreamUnavailable(SessionError):
    def __init__(self) -> None:
        super().__init__("trace_upstream_unavailable", status=503)


__all__ = [
    "CostApprovalRequired",
    "RevisionConflict",
    "SessionError",
    "SessionNotFound",
    "TraceUpstreamUnavailable",
]
