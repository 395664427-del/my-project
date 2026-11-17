"""Approval-gated learning queues (033 P7; 043 T094 / FR-056).

The three queues are negative memory, conflict samples and criterion suggestions.
A write is only a ``pending_review`` candidate.  Human approval records *who*,
*when* and *which exact scope* was approved; a separate activation then makes an
eligible record ``active``.  In particular, ``approved`` is not itself a
behavioural read permission.

Negative memory is fail-closed at both write and read time.  It must retain a
record id, evidence ids and a real index generation.  Pending, approved-but-not-
active, rejected, withdrawn, stale, disabled and provenance-incomplete records
cannot affect skipping, tool selection or answers.  The store is an in-memory,
append-only audit implementation, not a replacement for the persistent review
UI/store.  Historical Claims are never mutated.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import time
import uuid
from collections.abc import Iterable, Mapping
from typing import Any

KINDS: tuple[str, ...] = ("negative_memory", "conflict", "criterion_suggestion")
STATUSES: tuple[str, ...] = (
    "pending_review", "approved", "active", "rejected", "withdrawn", "stale", "disabled",
)
REQUIRED_PROVENANCE = ("run_id", "investigation_id", "evidence_ids", "version")
_NEGATIVE_KINDS = frozenset({"negative", "negative_memory"})
_SCOPE_KEYS = (
    "tenant_id", "user_id", "video_id", "subject", "question_id", "pack_id", "media_kind",
)
_DISABLED_VALUES = frozenset({"0", "false", "off"})


class LearningError(ValueError):
    """Invalid learning input, transition, approval or idempotent replay."""

    def __init__(self, message: str, *, code: str = "learning_error") -> None:
        self.code = str(code)
        super().__init__(message)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _text(value: Any) -> str:
    return str(value or "").strip()


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _has_scope_value(value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(_has_scope_value(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_scope_value(item) for item in value)
    return _text(value) != ""


def _require_scope(value: Any, *, code: str) -> dict[str, Any]:
    scope = _mapping(value)
    if not scope or not _has_scope_value(scope):
        raise LearningError("批准/生效范围不能为空 / a non-empty scope is required", code=code)
    return copy.deepcopy(scope)


def _require_provenance(source: Mapping[str, Any]) -> dict[str, Any]:
    missing: list[str] = []
    for field in REQUIRED_PROVENANCE:
        value = source.get(field)
        if field == "evidence_ids":
            if not isinstance(value, (list, tuple)) or not any(_text(item) for item in value):
                missing.append(field)
        elif not _text(value):
            missing.append(field)
    if missing:
        raise LearningError(
            "缺出处不落库：" + ",".join(missing), code="provenance_required",
        )
    result = {field: copy.deepcopy(source[field]) for field in REQUIRED_PROVENANCE}
    result["evidence_ids"] = [
        _text(item) for item in result["evidence_ids"] if _text(item)
    ]
    for field in ("index_generation", "index_version"):
        if _text(source.get(field)):
            result[field] = _text(source[field])
    return result


def _record_id(record: Mapping[str, Any]) -> str:
    return _text(record.get("record_id") or record.get("case_id") or record.get("id"))


def _evidence_ids(record: Mapping[str, Any]) -> list[str]:
    provenance = _mapping(record.get("provenance"))
    values = record.get("evidence_ids")
    if not values:
        values = provenance.get("evidence_ids")
    if not isinstance(values, (list, tuple)):
        return []
    return [_text(item) for item in values if _text(item)]


def _index_generation(record: Mapping[str, Any]) -> str:
    coverage = _mapping(record.get("coverage"))
    provenance = _mapping(record.get("provenance"))
    scope = _mapping(record.get("scope"))
    for container in (record, coverage, provenance, scope):
        for field in ("index_generation", "index_version"):
            value = _text(container.get(field))
            if value:
                return value
    return ""


def _index_generations(record: Mapping[str, Any]) -> set[str]:
    coverage = _mapping(record.get("coverage"))
    provenance = _mapping(record.get("provenance"))
    scope = _mapping(record.get("scope"))
    values: set[str] = set()
    for container in (record, coverage, provenance, scope):
        for field in ("index_generation", "index_version"):
            value = _text(container.get(field))
            if value:
                values.add(value)
    return values


def _require_index_generation(record: Mapping[str, Any]) -> str:
    values = _index_generations(record)
    if not values:
        raise LearningError("负记忆必须有索引代际", code="index_generation_required")
    if len(values) != 1:
        raise LearningError("负记忆索引代际声明互相冲突", code="index_generation_mismatch")
    generation = next(iter(values))
    if generation.lower() in {"none", "unknown", "null"}:
        raise LearningError("负记忆必须有真实索引代际", code="index_generation_required")
    return generation


def _approval(record: Mapping[str, Any]) -> tuple[str, str, dict[str, Any], str]:
    approval = _mapping(record.get("approval"))
    reviewer = _text(
        record.get("approved_by") or record.get("reviewer")
        or approval.get("approved_by") or approval.get("reviewer")
    )
    approved_at = _text(record.get("approved_at") or approval.get("approved_at"))
    scope = _mapping(
        record.get("approval_scope") or approval.get("approval_scope") or approval.get("scope")
    )
    status = _text(record.get("approval_status") or approval.get("status"))
    return reviewer, approved_at, scope, status


def _scope_time(scope: Mapping[str, Any]) -> tuple[float, float] | None:
    value = scope.get("time")
    if not isinstance(value, Mapping):
        return None
    try:
        return float(value.get("start_s") or 0.0), float(value.get("end_s") or 0.0)
    except (TypeError, ValueError):
        return None


def _assert_scope_alignment(approval_scope: Mapping[str, Any], record_scope: Mapping[str, Any]) -> None:
    for key in _SCOPE_KEYS:
        approved = _text(approval_scope.get(key))
        actual = _text(record_scope.get(key))
        if approved and actual and approved != actual:
            raise LearningError(
                f"批准范围与记录范围不一致：{key}", code="approval_scope_mismatch",
            )
    approved_time = _scope_time(approval_scope)
    actual_time = _scope_time(record_scope)
    if approved_time is not None and actual_time is not None and approved_time != actual_time:
        raise LearningError("批准时间窗与记录时间窗不一致", code="approval_scope_mismatch")


def _context_value(context: Mapping[str, Any], key: str) -> str:
    if key == "subject":
        return _text(
            context.get("subject") or context.get("subject_id") or context.get("target_id")
        )
    return _text(context.get(key))


def _validate_negative_memory(
    record: Mapping[str, Any], *,
    current_index_generation: str | None,
    context: Mapping[str, Any] | None,
    require_active: bool,
) -> None:
    if not isinstance(record, Mapping) or _text(record.get("kind")) not in _NEGATIVE_KINDS:
        raise LearningError("不是负记忆 / not negative memory", code="invalid_kind")
    if not _record_id(record):
        raise LearningError("负记忆必须有 record_id", code="record_id_required")
    if not _evidence_ids(record):
        raise LearningError("负记忆必须有证据", code="evidence_required")
    generation = _require_index_generation(record)
    record_scope = _require_scope(record.get("scope"), code="scope_required")
    for key in ("tenant_id", "user_id", "video_id"):
        direct = _text(record.get(key))
        scoped = _text(record_scope.get(key))
        if direct and scoped and direct != scoped:
            raise LearningError(f"记录范围声明互相冲突：{key}", code="approval_scope_mismatch")

    status = _text(record.get("status") or record.get("lifecycle_status")) or "pending_review"
    validity = _text(record.get("validity"))
    if require_active and status != "active":
        raise LearningError("负记忆尚未激活", code="not_active")
    if status in {"pending_review", "approved", "rejected", "withdrawn", "stale", "disabled"}:
        if require_active:
            raise LearningError(f"负记忆状态不可读：{status}", code="not_active")
    if validity in {"stale", "withdrawn", "invalid"}:
        raise LearningError(f"负记忆已失效：{validity}", code="memory_inactive")
    if record.get("stale") or record.get("withdrawn") or _text(record.get("withdrawn_at")):
        raise LearningError("负记忆已撤回或过期", code="memory_inactive")

    reviewer, approved_at, approval_scope, approval_status = _approval(record)
    if approval_status != "approved":
        raise LearningError("负记忆缺少人工 approved", code="approval_required")
    if not reviewer:
        raise LearningError("审批人不能为空", code="reviewer_required")
    if not approved_at:
        raise LearningError("审批时间不能为空", code="approval_time_required")
    approval_scope = _require_scope(approval_scope, code="approval_scope_required")
    _assert_scope_alignment(approval_scope, record_scope)

    if current_index_generation is not None:
        current = _text(current_index_generation)
        if not current or current.lower() in {"none", "unknown", "null"}:
            raise LearningError("当前索引代际未知", code="current_index_generation_required")
        if generation != current:
            raise LearningError("负记忆属于旧索引代际", code="stale_index_generation")

    if context:
        for key in ("tenant_id", "user_id", "video_id"):
            expected = _context_value(context, key)
            if not expected:
                continue
            actual = _text(record.get(key) or record_scope.get(key))
            approved = _text(approval_scope.get(key))
            if actual != expected or approved != expected:
                raise LearningError(f"负记忆越出批准范围：{key}", code="approval_scope_mismatch")
        approved_subject = _text(
            approval_scope.get("subject") or approval_scope.get("subject_id")
            or record_scope.get("subject") or record_scope.get("subject_id")
        )
        expected_subject = _context_value(context, "subject")
        subject_check = expected_subject or bool(context.get("subject_scope_required"))
        if subject_check and (approved_subject or expected_subject):
            record_subject = _text(record_scope.get("subject") or record_scope.get("subject_id"))
            if (not expected_subject or not approved_subject or not record_subject
                    or approved_subject != expected_subject or record_subject != expected_subject):
                raise LearningError("负记忆主体不在批准范围内", code="subject_scope_mismatch")


def negative_memory_active(
    record: Mapping[str, Any], *,
    current_index_generation: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> bool:
    """Return whether a negative-memory record may affect current behaviour.

    ``current_index_generation=None`` performs the structural read check used by
    the store.  Runtime readers must pass the actual current generation and their
    tenant/user/video (and, when applicable, subject) context; an unknown current
    generation therefore fails closed.
    """

    try:
        _validate_negative_memory(
            record,
            current_index_generation=current_index_generation,
            context=context,
            require_active=True,
        )
    except (LearningError, TypeError, ValueError):
        return False
    return True


def enabled(settings: Any = None) -> bool:
    """Whether learning is enabled; an explicit off value returns factory behaviour."""

    raw = getattr(settings, "learning_off", None) if settings is not None else None
    if raw is None:
        raw = os.environ.get("PANOPTES_LEARNING_OFF")
    if raw is None:
        return True
    if isinstance(raw, bool):
        return not raw
    return str(raw).strip().lower() not in _DISABLED_VALUES


def active_cases(
    store: "LearningStore", kind: str = "", *, current_index_generation: str | None = None,
) -> list[dict[str, Any]]:
    """Return only currently active, fully auditable cases when learning is enabled."""

    if not enabled():
        return []
    return store.active(kind, current_index_generation=current_index_generation)


def propose(
    kind: str, *, payload: Mapping[str, Any], provenance: Mapping[str, Any],
    scope: Mapping[str, Any], reason_zh: str, reason_en: str,
    claims: Iterable[Mapping[str, Any]] = (), index_generation: str = "",
) -> dict[str, Any]:
    """Create a pending candidate; this function never grants behavioural effect."""

    if kind not in KINDS:
        raise LearningError(f"未知队列：{kind}", code="invalid_kind")
    if not _text(reason_zh) or not _text(reason_en):
        raise LearningError("候选必须给双语理由", code="bilingual_reason_required")
    source = _require_provenance(provenance)
    case_id = f"case_{uuid.uuid4().hex[:12]}"
    row: dict[str, Any] = {
        "case_id": case_id,
        "record_id": case_id,
        "kind": kind,
        "status": "pending_review",
        "approval_status": "pending_review",
        "payload": copy.deepcopy(dict(payload or {})),
        "scope": copy.deepcopy(dict(scope or {})),
        "reason_zh": _text(reason_zh)[:300],
        "reason_en": _text(reason_en)[:300],
        "provenance": source,
        "evidence_ids": list(source["evidence_ids"]),
        "claim_ids": [
            _text(item.get("claim_id")) for item in claims if _text(item.get("claim_id"))
        ],
        "version": 1,
        "rollback_pointer": "",
        "created_at": _now(),
        "history": [],
    }
    if kind == "negative_memory":
        row["scope"] = _require_scope(row["scope"], code="scope_required")
        generation = _text(index_generation) or _index_generation(row)
        if not generation:
            raise LearningError("负记忆候选必须携带索引代际", code="index_generation_required")
        row["index_generation"] = generation
        coverage = _mapping(row["payload"].get("coverage"))
        coverage.setdefault("index_version", generation)
        row["coverage"] = coverage
        _require_index_generation(row)
    return row


def _request_fingerprint(operation: str, case_id: str, body: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        {"operation": operation, "case_id": case_id, "body": body},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class LearningStore:
    """Thread-safe append-only queue with scoped, idempotent human approval."""

    def __init__(self) -> None:
        self._cases: dict[str, dict[str, Any]] = {}
        self._requests: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _clear_grant(row: dict[str, Any]) -> None:
        for field in (
            "approved_by", "approved_at", "approval_scope", "approval", "approval_note",
            "activated_at", "activated_by", "rejected_at", "withdrawn_by",
        ):
            row.pop(field, None)
        row["approval_status"] = "pending_review"
        row["withdrawn"] = False
        row["withdrawn_at"] = ""
        row["stale"] = False
        row.pop("validity", None)

    def add(self, case: Mapping[str, Any]) -> dict[str, Any]:
        cid = _record_id(case)
        if not cid:
            raise LearningError("case_id 不能为空", code="record_id_required")
        with self._lock:
            if cid in self._cases:
                raise LearningError(f"case 已存在：{cid}", code="duplicate_record")
            row = copy.deepcopy(dict(case))
            row["case_id"] = cid
            row["record_id"] = cid
            row.setdefault("history", [])
            if _text(row.get("kind")) in _NEGATIVE_KINDS:
                # Every write enters at pending_review, including imported rows that
                # claim to be active.  Only approve()+activate() can grant effect.
                self._clear_grant(row)
                row["status"] = "pending_review"
                _require_scope(row.get("scope"), code="scope_required")
                if not _evidence_ids(row):
                    raise LearningError("负记忆必须有证据", code="evidence_required")
                _require_index_generation(row)
            else:
                row.setdefault("status", "pending_review")
                row.setdefault("approval_status", "pending_review")
            self._cases[cid] = row
            return copy.deepcopy(row)

    def get(self, case_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._cases.get(_text(case_id))
            if row is None:
                raise LearningError(f"case 不存在：{case_id}", code="record_not_found")
            return copy.deepcopy(row)

    def _row_locked(self, case_id: str) -> dict[str, Any]:
        row = self._cases.get(_text(case_id))
        if row is None:
            raise LearningError(f"case 不存在：{case_id}", code="record_not_found")
        return row

    def _replay_locked(self, key: str, fingerprint: str) -> dict[str, Any] | None:
        if not key:
            return None
        previous = self._requests.get(key)
        if previous is None:
            return None
        if previous["fingerprint"] != fingerprint:
            raise LearningError(
                "同一 Idempotency-Key 不能用于不同审批请求。",
                code="idempotency_conflict",
            )
        return copy.deepcopy(previous["result"])

    def _remember_locked(self, key: str, fingerprint: str, result: Mapping[str, Any]) -> None:
        if key:
            self._requests[key] = {
                "fingerprint": fingerprint,
                "result": copy.deepcopy(dict(result)),
            }

    @staticmethod
    def _transition_locked(
        row: dict[str, Any], *, status: str, actor: str, note: str,
    ) -> None:
        if status not in STATUSES:
            raise LearningError(f"未知状态：{status}", code="invalid_status")
        if not _text(actor):
            raise LearningError("状态迁移必须记录 actor", code="reviewer_required")
        previous_version = int(row.get("version") or 1)
        history = list(row.get("history") or [])
        history.append({
            "version": previous_version,
            "status": row.get("status"),
            "at": _now(),
            "actor": _text(actor),
            "note": _text(note)[:300],
        })
        row["status"] = status
        row["version"] = previous_version + 1
        row["history"] = history
        row["updated_at"] = _now()
        row["rollback_pointer"] = f"{_record_id(row)}@v{previous_version}"

    def approve(
        self, case_id: str, *, reviewer: str, note: str = "",
        approval_scope: Mapping[str, Any] | None = None, approved_at: str = "",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Record human approval, without activating the candidate."""

        reviewer = _text(reviewer)
        if not reviewer:
            raise LearningError("人审必须记录 reviewer", code="reviewer_required")
        if approved_at is not None and not isinstance(approved_at, str):
            raise LearningError("approved_at 必须是时间字符串", code="approval_time_required")
        request_body = {
            "reviewer": reviewer,
            "note": _text(note),
            "approval_scope": copy.deepcopy(dict(approval_scope or {})),
            # Empty means server-assigned and is stable across exact replays.
            "approved_at": approved_at or "",
        }
        fingerprint = _request_fingerprint("approve", _text(case_id), request_body)
        with self._lock:
            replay = self._replay_locked(_text(idempotency_key), fingerprint)
            if replay is not None:
                return replay
            row = self._row_locked(case_id)
            negative = _text(row.get("kind")) in _NEGATIVE_KINDS
            if negative:
                scope = _require_scope(approval_scope, code="approval_scope_required")
                _assert_scope_alignment(scope, _mapping(row.get("scope")))
            else:
                scope = copy.deepcopy(
                    approval_scope if approval_scope is not None else row.get("scope") or {}
                )
            if row.get("status") == "approved":
                old_scope = _mapping(row.get("approval_scope"))
                same = (
                    _text(row.get("reviewer")) == reviewer and old_scope == scope
                    and _text(row.get("approval_note")) == _text(note)
                    and (not approved_at or _text(row.get("approved_at")) == approved_at)
                )
                if same:
                    result = copy.deepcopy(row)
                    self._remember_locked(_text(idempotency_key), fingerprint, result)
                    return result
                raise LearningError("记录已由不同审批请求处理", code="approval_conflict")
            if row.get("status") != "pending_review":
                raise LearningError("只有 pending_review 可审批", code="invalid_transition")
            if negative and (not _evidence_ids(row) or not _index_generation(row)):
                raise LearningError("负记忆出处不完整", code="provenance_required")
            timestamp = approved_at or _now()
            if not _text(timestamp):
                raise LearningError("审批时间不能为空", code="approval_time_required")
            self._transition_locked(row, status="approved", actor=reviewer, note=note)
            row.update({
                "approval_status": "approved",
                "reviewer": reviewer,
                "approved_by": reviewer,
                "approved_at": timestamp,
                "approval_scope": copy.deepcopy(scope),
                "approval_note": _text(note),
                "approval": {
                    "status": "approved",
                    "approved_by": reviewer,
                    "approved_at": timestamp,
                    "scope": copy.deepcopy(scope),
                },
            })
            result = copy.deepcopy(row)
            self._remember_locked(_text(idempotency_key), fingerprint, result)
            return result

    def activate(
        self, case_id: str, *, current_index_generation: str = "", actor: str = "system",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Activate an approved record after revalidating evidence, scope and index."""

        request_body = {
            "current_index_generation": _text(current_index_generation),
            "actor": _text(actor),
        }
        fingerprint = _request_fingerprint("activate", _text(case_id), request_body)
        with self._lock:
            replay = self._replay_locked(_text(idempotency_key), fingerprint)
            if replay is not None:
                return replay
            row = self._row_locked(case_id)
            negative = _text(row.get("kind")) in _NEGATIVE_KINDS
            if negative and not _text(current_index_generation):
                raise LearningError(
                    "激活必须核验当前索引代际", code="current_index_generation_required",
                )
            current = _text(current_index_generation) or _index_generation(row)
            if row.get("status") not in {"approved", "active"}:
                raise LearningError("只有 approved 可激活", code="invalid_transition")
            candidate = copy.deepcopy(row)
            candidate["status"] = "active"
            candidate["validity"] = "active"
            if _text(candidate.get("kind")) in _NEGATIVE_KINDS:
                _validate_negative_memory(
                    candidate,
                    current_index_generation=current,
                    context=None,
                    require_active=True,
                )
            elif not _approval(candidate)[3] == "approved":
                raise LearningError("缺少审批事实", code="approval_required")
            if row.get("status") == "active":
                result = copy.deepcopy(row)
                self._remember_locked(_text(idempotency_key), fingerprint, result)
                return result
            self._transition_locked(row, status="active", actor=actor, note="审批范围与代际复核通过")
            row["activated_at"] = _now()
            row["activated_by"] = _text(actor)
            row["validity"] = "active"
            result = copy.deepcopy(row)
            self._remember_locked(_text(idempotency_key), fingerprint, result)
            return result

    def reject(
        self, case_id: str, *, reviewer: str, note: str = "", rejected_at: str = "",
    ) -> dict[str, Any]:
        with self._lock:
            row = self._row_locked(case_id)
            if row.get("status") != "pending_review":
                raise LearningError("只有 pending_review 可拒绝", code="invalid_transition")
            self._transition_locked(row, status="rejected", actor=reviewer, note=note)
            row.update({
                "approval_status": "rejected", "reviewer": _text(reviewer),
                "rejected_at": rejected_at or _now(),
            })
            return copy.deepcopy(row)

    def mark_stale(self, case_id: str, *, reviewer: str, note: str = "") -> dict[str, Any]:
        with self._lock:
            row = self._row_locked(case_id)
            if row.get("status") == "withdrawn":
                raise LearningError("撤回记录不能改为 stale 或复活", code="invalid_transition")
            self._transition_locked(
                row, status="stale", actor=reviewer, note=note or "索引代际或指纹失效",
            )
            row.update({"stale": True, "validity": "stale", "reviewer": _text(reviewer)})
            return copy.deepcopy(row)

    def withdraw(
        self, case_id: str, *, reviewer: str, note: str = "", withdrawn_at: str = "",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        """Append a withdrawal fact; later idempotent replays never resurrect it."""

        request_body = {
            "reviewer": _text(reviewer), "note": _text(note), "withdrawn_at": withdrawn_at or "",
        }
        fingerprint = _request_fingerprint("withdraw", _text(case_id), request_body)
        with self._lock:
            replay = self._replay_locked(_text(idempotency_key), fingerprint)
            if replay is not None:
                return replay
            row = self._row_locked(case_id)
            if row.get("status") == "withdrawn":
                if (_text(row.get("withdrawn_by")) == _text(reviewer)
                        and _text(row.get("withdrawal_note")) == _text(note)
                        and (not withdrawn_at or _text(row.get("withdrawn_at")) == withdrawn_at)):
                    result = copy.deepcopy(row)
                    self._remember_locked(_text(idempotency_key), fingerprint, result)
                    return result
                raise LearningError("记录已由其他撤回请求处理", code="withdrawal_conflict")
            self._transition_locked(
                row, status="withdrawn", actor=reviewer, note=note or "撤回负记忆",
            )
            timestamp = withdrawn_at or _now()
            row.update({
                "withdrawn": True,
                "withdrawn_at": timestamp,
                "withdrawn_by": _text(reviewer),
                "withdrawal_note": _text(note),
                "reviewer": _text(reviewer),
                "validity": "withdrawn",
            })
            result = copy.deepcopy(row)
            self._remember_locked(_text(idempotency_key), fingerprint, result)
            return result

    def disable(self, case_id: str, *, reviewer: str, note: str = "") -> dict[str, Any]:
        """Disable returns to factory behaviour while preserving the audit history."""

        with self._lock:
            row = self._row_locked(case_id)
            if row.get("status") == "withdrawn":
                raise LearningError("撤回记录不能停用后复活", code="invalid_transition")
            self._transition_locked(
                row, status="disabled", actor=reviewer, note=note or "停用：回出厂判据",
            )
            row["reviewer"] = _text(reviewer)
            return copy.deepcopy(row)

    def rollback(self, case_id: str, *, reviewer: str, note: str = "") -> dict[str, Any]:
        with self._lock:
            row = self._row_locked(case_id)
            pointer = _text(row.get("rollback_pointer"))
            if not pointer:
                raise LearningError("没有可回滚的版本", code="rollback_unavailable")
            if row.get("status") == "withdrawn":
                raise LearningError("撤回记录不能复活", code="invalid_transition")
            self._transition_locked(
                row, status="pending_review", actor=reviewer,
                note=note or f"回滚到 {pointer}，需重新审批",
            )
            self._clear_grant(row)
            row["reviewer"] = _text(reviewer)
            return copy.deepcopy(row)

    def active(
        self, kind: str = "", *, current_index_generation: str | None = None,
    ) -> list[dict[str, Any]]:
        if kind and kind not in KINDS:
            raise LearningError(f"未知队列：{kind}", code="invalid_kind")
        with self._lock:
            rows = [
                copy.deepcopy(item) for item in self._cases.values()
                if item.get("status") == "active" and (not kind or item.get("kind") == kind)
                and (
                    _text(item.get("kind")) not in _NEGATIVE_KINDS
                    or negative_memory_active(
                        item, current_index_generation=current_index_generation,
                    )
                )
            ]
        return sorted(rows, key=lambda item: _record_id(item))

    def all(self) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(item) for item in self._cases.values()]


__all__ = [
    "KINDS", "LearningError", "LearningStore", "REQUIRED_PROVENANCE", "STATUSES",
    "active_cases", "enabled", "negative_memory_active", "propose",
]
