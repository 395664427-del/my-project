"""043 T013：tenant+user 收窄的 InvestigationSession / WorkingSet 仓储。

041 仍是唯一 Trace writer。这里只在创建 revision 0 会话时调用其
``bootstrap_trace``，随后只校验已经提交的 TraceRef；绝不从事件表的最大
working_set_revision 推断会话 current，也不新建/追加另一份执行账。
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from ...platform.db import Database, now_iso_us
from ...platform.security import gen_id
from .. import run_events
from .state import LateMergeError, RevisionConflictError, TraceRef, WorkingSet, WorkingSetHistory


def _details(expected: int | None = None, actual: int | None = None) -> dict[str, Any]:
    return {
        "field_errors": [],
        "question_ids": [],
        "capability_gaps": [],
        "alternatives": [],
        "expected_revision": expected,
        "actual_revision": actual,
    }


class SessionStoreError(ValueError):
    """与 API 错误信封兼容、且不回显资源内容的安全仓储异常。"""

    status_code = 409
    http_status = 409
    code = "session_store_error"
    retryable = False
    default_message = {
        "zh": "调查会话请求被拒绝。",
        "en": "The investigation session request was rejected.",
    }

    def __init__(
        self,
        *,
        expected_revision: int | None = None,
        actual_revision: int | None = None,
        message: dict[str, str] | None = None,
    ) -> None:
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        self.message = message or dict(self.default_message)
        super().__init__(self.code)

    def as_dict(self, *, request_id: str | None = None) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": dict(self.message),
                "request_id": request_id,
                "retryable": self.retryable,
                "details": _details(self.expected_revision, self.actual_revision),
                "trace_ref": None,
            },
        }

    def to_dict(self, *, request_id: str | None = None) -> dict[str, Any]:
        return self.as_dict(request_id=request_id)


class SessionNotFound(SessionStoreError):
    """不存在、跨用户与跨租户共用同一个 404 形状。"""

    status_code = 404
    http_status = 404
    code = "not_found"
    default_message = {"zh": "资源不存在", "en": "Resource not found"}


class WorkingSetNotFound(SessionNotFound):
    """与 Session 缺失完全同形，避免通过错误暴露历史存在性。"""


class RevisionConflict(SessionStoreError, RevisionConflictError):
    status_code = 409
    http_status = 409
    code = "revision_conflict"
    default_message = {
        "zh": "会话修订已变化，请基于最新修订重试。",
        "en": "The session revision changed; retry against the latest revision.",
    }


class LateResultRejected(RevisionConflict, LateMergeError):
    code = "late_result_rejected"
    default_message = {
        "zh": "迟到结果不属于当前工作修订，已拒绝合并。",
        "en": "The late result belongs to another working revision and was not merged.",
    }


class TraceCursorError(SessionStoreError):
    status_code = 422
    http_status = 422
    code = "invalid_trace_cursor"
    default_message = {
        "zh": "TraceRef 未指向本属主已提交的匹配事件。",
        "en": "The TraceRef does not identify a matching committed event owned by this principal.",
    }


class TraceUpstreamUnavailable(SessionStoreError):
    status_code = 503
    http_status = 503
    code = "trace_upstream_unavailable"
    retryable = True
    default_message = {
        "zh": "旧会话尚未迁移到 041 Trace；保持只读，不创建备用账本。",
        "en": "This legacy session is not mapped to 041 Trace; it remains read-only without a fallback ledger.",
    }


class SessionStateError(SessionStoreError):
    code = "session_state_invalid"
    default_message = {
        "zh": "会话头与 WorkingSet 投影不一致，已停止写入。",
        "en": "The session head and WorkingSet projection disagree; the write was stopped.",
    }


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _state_hash(snapshot: WorkingSet) -> tuple[str, str]:
    state_json = _canonical_json(snapshot.model_dump(mode="json"))
    return state_json, hashlib.sha256(state_json.encode("utf-8")).hexdigest()


def _json_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return dict(value) if isinstance(value, dict) else {}


class InvestigationSessionStore:
    """构造时固定属主，所有内容读写都带 ``tenant_id + user_id``。"""

    def __init__(self, db: Database, *, tenant_id: str, user_id: str) -> None:
        tenant = str(tenant_id or "").strip()
        user = str(user_id or "").strip()
        if not tenant or not user:
            raise ValueError("InvestigationSessionStore requires tenant_id and user_id")
        self.db = db
        self.tenant_id = tenant
        self.user_id = user

    # ------------------------------------------------------------------ Session

    def create_session(
        self,
        *,
        investigation_id: str | None = None,
        trace_id: str | None = None,
        run_id: str | None = None,
        video_id: str = "",
        conversation_id: str | None = None,
        parent_investigation_id: str | None = None,
        role_id: str = "investigator",
        status: str = "created",
        preset: str = "standard",
        question_zh: str = "",
        question_en: str = "",
    ) -> dict[str, Any]:
        """创建 revision 0 头与 041 空游标；root 自指或继承父会话根。"""

        investigation_id = investigation_id or gen_id("inv_")
        trace_id = trace_id or gen_id("trc_")
        run_id = run_id or gen_id("run_")
        for pattern, value in (
            (r"inv_[A-Za-z0-9_-]+", investigation_id),
            (r"trc_[A-Za-z0-9_-]+", trace_id),
            (r"run_[A-Za-z0-9_-]+", run_id),
        ):
            if not re.fullmatch(pattern, value):
                raise ValueError("invalid session, trace, or run identifier")
        parent_id = str(parent_investigation_id or "") or None
        if parent_id == investigation_id:
            raise ValueError("a session cannot be its own parent")
        if parent_id is not None:
            parent = self.get_session(parent_id)  # 跨属主父级与不存在同形 404
            root_id = parent["root_investigation_id"]
            if not root_id:
                raise ValueError("the parent session has no recoverable root")
        else:
            root_id = investigation_id

        # 041 拥有自己的事务。采用 Trace-first：若后续 CAS/插入失败，空头不代表
        # 已创建 Session；调用方以同一个幂等标识重试，绝不写本地替代事件。
        run_events.bootstrap_trace(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            trace_id=trace_id,
            run_id=run_id,
        )
        cursor = TraceRef.empty(trace_id=trace_id, run_id=run_id)
        now = now_iso_us()
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id,"
                " conversation_id, role_id, status, preset, question_zh, question_en,"
                " state_version, job_id, created_at, updated_at, session_schema_version,"
                " parent_investigation_id, root_investigation_id, trace_ref_json,"
                " working_set_revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    investigation_id,
                    self.tenant_id,
                    self.user_id,
                    str(video_id or ""),
                    str(conversation_id or ""),
                    role_id,
                    status,
                    preset,
                    question_zh,
                    question_en,
                    1,
                    "",
                    now,
                    now,
                    "1.1.0",
                    parent_id,
                    root_id,
                    _canonical_json(cursor.model_dump(mode="json")),
                    0,
                ),
            )
        return self.get_session(investigation_id)

    def _session_from_row(self, row: Any) -> dict[str, Any]:
        item = dict(row)
        investigation_id = str(item["investigation_id"])
        parent_id = item.get("parent_investigation_id") or None
        # V30 不 UPDATE 旧行。旧根会话只在读取投影自指；旧子根无法证明时保持未知。
        item["root_investigation_id"] = item.get("root_investigation_id") or (
            investigation_id if parent_id is None else None
        )
        item["parent_investigation_id"] = parent_id
        item["conversation_id"] = item.get("conversation_id") or None
        item["trace_ref"] = _json_object(item.get("trace_ref_json"))
        item["working_set_revision"] = int(item.get("working_set_revision") or 0)
        item["revision"] = int(item.get("state_version") or 1)
        return item

    def get_session(self, investigation_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT * FROM investigations WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?",
            (str(investigation_id), self.tenant_id, self.user_id),
        )
        if row is None:
            raise SessionNotFound()
        return self._session_from_row(row)

    load_session = get_session

    def find_session(self, investigation_id: str) -> dict[str, Any] | None:
        row = self.db.one(
            "SELECT * FROM investigations WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?",
            (str(investigation_id), self.tenant_id, self.user_id),
        )
        return self._session_from_row(row) if row is not None else None

    def list_sessions(self, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.db.query(
            "SELECT * FROM investigations WHERE tenant_id = ? AND user_id = ?"
            " ORDER BY created_at DESC, investigation_id DESC LIMIT ?",
            (self.tenant_id, self.user_id, max(1, min(int(limit), 200))),
        )
        return [self._session_from_row(row) for row in rows]

    def _lock_session(self, cur: Any, investigation_id: str) -> dict[str, Any]:
        suffix = " FOR UPDATE" if self.db.dialect == "postgresql" else ""
        row = cur.execute(
            "SELECT * FROM investigations WHERE investigation_id = ? AND tenant_id = ?"
            f" AND user_id = ?{suffix}",
            (investigation_id, self.tenant_id, self.user_id),
        ).fetchone()
        if row is None:
            raise SessionNotFound()
        return dict(row)

    def _header_cursor(self, head: dict[str, Any]) -> TraceRef:
        raw = _json_object(head.get("trace_ref_json"))
        if not raw:
            raise TraceUpstreamUnavailable()
        try:
            return TraceRef.model_validate(raw)
        except ValueError as exc:
            raise TraceUpstreamUnavailable() from exc

    def _validate_cursor(
        self,
        cur: Any,
        *,
        head: dict[str, Any],
        cursor: TraceRef,
        allow_empty: bool = False,
    ) -> None:
        """校验特定已提交游标，不把 Trace head 最大值改写为 WorkingSet current。"""

        previous = self._header_cursor(head)
        if cursor.trace_id != previous.trace_id or cursor.contract_version != previous.contract_version:
            raise TraceCursorError()
        if previous.last_seq is None or cursor.last_seq is None:
            raise TraceCursorError()
        if cursor.last_seq < previous.last_seq:
            raise TraceCursorError()
        if cursor.last_seq == previous.last_seq and cursor.last_event_id != previous.last_event_id:
            raise TraceCursorError()
        if cursor.last_seq == 0:
            if not allow_empty or cursor.last_event_id is not None:
                raise TraceCursorError()
        elif cursor.last_event_id is None:
            raise TraceCursorError()

        trace_head_row = cur.execute(
            "SELECT last_seq FROM agent_trace_heads WHERE trace_id = ? AND tenant_id = ? AND user_id = ?",
            (cursor.trace_id, self.tenant_id, self.user_id),
        ).fetchone()
        if trace_head_row is None:
            raise TraceCursorError()
        trace_head = dict(trace_head_row)
        if int(trace_head["last_seq"]) < cursor.last_seq:
            raise TraceCursorError()
        if cursor.last_seq == 0:
            return
        event_row = cur.execute(
            "SELECT event_id FROM agent_run_events WHERE trace_id = ? AND tenant_id = ?"
            " AND user_id = ? AND seq = ? AND event_id = ? AND run_id = ? AND schema_version = ?",
            (
                cursor.trace_id,
                self.tenant_id,
                self.user_id,
                cursor.last_seq,
                cursor.last_event_id,
                cursor.run_id,
                cursor.contract_version,
            ),
        ).fetchone()
        if event_row is None:
            raise TraceCursorError()

    def update_session_head(
        self,
        investigation_id: str,
        *,
        expected_revision: int | None = None,
        expected_working_set_revision: int | None = None,
        trace_ref: TraceRef | dict[str, Any] | None = None,
        status: str | None = None,
        video_id: str | None = None,
        conversation_id: str | None = None,
        preset: str | None = None,
        question_zh: str | None = None,
        question_en: str | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """会话头 CAS；WorkingSet revision 本身只能由 append_working_set 推进。"""

        if expected_revision is None and expected_working_set_revision is None:
            raise ValueError("a session-head CAS requires an expected revision")
        with self.db.tx() as cur:
            head = self._lock_session(cur, str(investigation_id))
            actual_revision = int(head["state_version"])
            actual_working_set = int(head["working_set_revision"])
            self._header_cursor(head)  # 未映射 041 的旧会话整体只读，包括会话头。
            if expected_revision is not None and expected_revision != actual_revision:
                raise RevisionConflict(
                    expected_revision=expected_revision,
                    actual_revision=actual_revision,
                )
            if (
                expected_working_set_revision is not None
                and expected_working_set_revision != actual_working_set
            ):
                raise RevisionConflict(
                    expected_revision=expected_working_set_revision,
                    actual_revision=actual_working_set,
                )

            updates: dict[str, Any] = {}
            for column, value in (
                ("status", status),
                ("video_id", video_id),
                ("conversation_id", conversation_id),
                ("preset", preset),
                ("question_zh", question_zh),
                ("question_en", question_en),
                ("job_id", job_id),
            ):
                if value is not None:
                    updates[column] = value
            if trace_ref is not None:
                cursor = trace_ref if isinstance(trace_ref, TraceRef) else TraceRef.model_validate(trace_ref)
                self._validate_cursor(cur, head=head, cursor=cursor, allow_empty=actual_working_set == 0)
                updates["trace_ref_json"] = _canonical_json(cursor.model_dump(mode="json"))
            assignments = [f"{column} = ?" for column in updates]
            params: list[Any] = list(updates.values())
            assignments.extend(["state_version = state_version + 1", "updated_at = ?"])
            params.append(now_iso_us())
            cur.execute(
                f"UPDATE investigations SET {', '.join(assignments)}"
                " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?"
                " AND state_version = ? AND working_set_revision = ?",
                (
                    *params,
                    str(investigation_id),
                    self.tenant_id,
                    self.user_id,
                    actual_revision,
                    actual_working_set,
                ),
            )
        return self.get_session(str(investigation_id))

    cas_session_head = update_session_head

    def refresh_trace_ref(
        self,
        investigation_id: str,
        *,
        expected_revision: int,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        """从 041 读取当前 committed head，再以会话头 CAS 更新投影。"""

        session = self.get_session(investigation_id)
        if not session["trace_ref"]:
            raise TraceUpstreamUnavailable()
        try:
            previous = TraceRef.model_validate(session["trace_ref"])
        except ValueError as exc:
            raise TraceUpstreamUnavailable() from exc
        cursor = run_events.trace_ref(
            self.db,
            self.tenant_id,
            self.user_id,
            previous.trace_id,
            run_id=run_id or previous.run_id,
            allow_empty=session["working_set_revision"] == 0,
        )
        return self.update_session_head(
            investigation_id,
            expected_revision=expected_revision,
            trace_ref=cursor,
        )

    # --------------------------------------------------------------- WorkingSet

    def _working_set_from_row(self, row: Any) -> WorkingSet:
        item = dict(row)
        payload = json.loads(item["state_json"])
        # 旧 JSON 永不 UPDATE；可见性状态由行的只读投影提供。
        payload["status"] = item["status"]
        return WorkingSet.model_validate(payload)

    def get_working_set(
        self,
        investigation_id: str,
        *,
        revision: int | None = None,
    ) -> WorkingSet | None:
        if revision is None:
            return self.current_working_set(investigation_id)
        self.get_session(investigation_id)
        if revision == 0:
            return None
        row = self.db.one(
            "SELECT * FROM investigation_working_sets WHERE investigation_id = ?"
            " AND tenant_id = ? AND user_id = ? AND revision = ?",
            (str(investigation_id), self.tenant_id, self.user_id, int(revision)),
        )
        if row is None:
            raise WorkingSetNotFound()
        return self._working_set_from_row(row)

    load_working_set = get_working_set

    def find_working_set(self, investigation_id: str, *, revision: int) -> WorkingSet | None:
        try:
            return self.get_working_set(investigation_id, revision=revision)
        except SessionNotFound:
            return None

    def current_working_set(self, investigation_id: str) -> WorkingSet | None:
        session = self.get_session(investigation_id)
        revision = int(session["working_set_revision"])
        if revision == 0:
            return None
        return self.get_working_set(investigation_id, revision=revision)

    get_current_working_set = current_working_set

    def list_working_sets(self, investigation_id: str) -> list[WorkingSet]:
        self.get_session(investigation_id)
        rows = self.db.query(
            "SELECT * FROM investigation_working_sets WHERE investigation_id = ?"
            " AND tenant_id = ? AND user_id = ? ORDER BY revision",
            (str(investigation_id), self.tenant_id, self.user_id),
        )
        return [self._working_set_from_row(row) for row in rows]

    def working_set_history(self, investigation_id: str) -> WorkingSetHistory:
        snapshots = self.list_working_sets(investigation_id)
        if not snapshots:
            raise WorkingSetNotFound()
        return WorkingSetHistory(snapshots=tuple(snapshots))

    def append_working_set(
        self,
        snapshot: WorkingSet | dict[str, Any],
        *,
        expected_parent_revision: int,
        invocation_working_set_revision: int | None = None,
    ) -> WorkingSet:
        """以 expected_parent_revision CAS 追加唯一 current，并拒绝迟到合并。"""

        candidate = snapshot if isinstance(snapshot, WorkingSet) else WorkingSet.model_validate(snapshot)
        if (
            isinstance(expected_parent_revision, bool)
            or not isinstance(expected_parent_revision, int)
            or expected_parent_revision < 0
        ):
            raise ValueError("expected_parent_revision must be a non-negative integer")
        investigation_id = candidate.investigation_id
        if candidate.tenant_id != self.tenant_id or candidate.user_id != self.user_id:
            raise SessionNotFound()
        if candidate.status != "current":
            raise ValueError("an appended WorkingSet must have status=current")
        state_json, state_hash = _state_hash(candidate)
        cursor_json = _canonical_json(candidate.trace_cursor.model_dump(mode="json"))

        with self.db.tx() as cur:
            head = self._lock_session(cur, investigation_id)
            actual = int(head["working_set_revision"])
            if actual != expected_parent_revision:
                raise RevisionConflict(
                    expected_revision=expected_parent_revision,
                    actual_revision=actual,
                )
            if (
                invocation_working_set_revision is not None
                and invocation_working_set_revision != actual
            ):
                raise LateResultRejected(
                    expected_revision=invocation_working_set_revision,
                    actual_revision=actual,
                )
            if candidate.revision != actual + 1 or candidate.parent_revision != actual:
                raise RevisionConflict(expected_revision=actual, actual_revision=actual)

            current_row = cur.execute(
                "SELECT revision FROM investigation_working_sets WHERE investigation_id = ?"
                " AND tenant_id = ? AND user_id = ? AND status = 'current'",
                (investigation_id, self.tenant_id, self.user_id),
            ).fetchone()
            if actual == 0:
                if current_row is not None:
                    raise SessionStateError()
            elif current_row is None or int(dict(current_row)["revision"]) != actual:
                raise SessionStateError(
                    expected_revision=actual,
                    actual_revision=(
                        int(dict(current_row)["revision"]) if current_row is not None else None
                    ),
                )

            self._validate_cursor(cur, head=head, cursor=candidate.trace_cursor)
            if current_row is not None:
                superseded = cur.execute(
                    "UPDATE investigation_working_sets SET status = 'superseded'"
                    " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?"
                    " AND revision = ? AND status = 'current'",
                    (
                        investigation_id,
                        self.tenant_id,
                        self.user_id,
                        actual,
                    ),
                )
                if superseded.rowcount != 1:
                    raise SessionStateError(expected_revision=actual)

            cur.execute(
                "INSERT INTO investigation_working_sets (working_set_id, investigation_id,"
                " tenant_id, user_id, revision, parent_revision, as_of, trace_cursor_json,"
                " state_json, state_hash, status, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    candidate.working_set_id,
                    investigation_id,
                    self.tenant_id,
                    self.user_id,
                    candidate.revision,
                    actual,
                    candidate.as_of.isoformat(),
                    cursor_json,
                    state_json,
                    state_hash,
                    "current",
                    candidate.created_at.isoformat(),
                ),
            )
            updated = cur.execute(
                "UPDATE investigations SET working_set_revision = ?, trace_ref_json = ?,"
                " state_version = state_version + 1, updated_at = ?"
                " WHERE investigation_id = ? AND tenant_id = ? AND user_id = ?"
                " AND working_set_revision = ?",
                (
                    candidate.revision,
                    cursor_json,
                    now_iso_us(),
                    investigation_id,
                    self.tenant_id,
                    self.user_id,
                    actual,
                ),
            )
            if updated.rowcount != 1:
                raise RevisionConflict(expected_revision=actual, actual_revision=None)
        result = self.get_working_set(investigation_id, revision=candidate.revision)
        assert result is not None
        return result

    save_working_set = append_working_set

    def merge_invocation_result(
        self,
        snapshot: WorkingSet | dict[str, Any],
        *,
        invocation_working_set_revision: int,
        expected_parent_revision: int,
    ) -> WorkingSet:
        return self.append_working_set(
            snapshot,
            expected_parent_revision=expected_parent_revision,
            invocation_working_set_revision=invocation_working_set_revision,
        )

    def assert_current_revision(
        self,
        investigation_id: str,
        *,
        invocation_working_set_revision: int,
    ) -> None:
        actual = self.get_session(investigation_id)["working_set_revision"]
        if actual != invocation_working_set_revision:
            raise LateResultRejected(
                expected_revision=invocation_working_set_revision,
                actual_revision=actual,
            )


# 简洁别名保留给 043 service/API；不与 agent.harness.context.SessionStore 共用状态。
SessionStore = InvestigationSessionStore

__all__ = [
    "InvestigationSessionStore",
    "LateResultRejected",
    "RevisionConflict",
    "SessionNotFound",
    "SessionStateError",
    "SessionStore",
    "SessionStoreError",
    "TraceCursorError",
    "TraceUpstreamUnavailable",
    "WorkingSetNotFound",
]
