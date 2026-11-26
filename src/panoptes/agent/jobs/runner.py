"""Durable investigation jobs with lease/revision fencing.

Legacy ``InvestigationState`` jobs and 043 ``InvestigationSession`` commands share
this runner and the existing ``investigation_jobs`` table.  Session commands are
executed only through the T020 facade; 041 remains the sole event/cost trace.

A lease is the pair ``(owner, fencing_token)``.  The token is stored alongside the
owner in the existing ``lease_owner`` column so no schema migration is needed.
Every snapshot/terminal write checks that pair plus ``last_consistent_version``.
Consequently an expired worker cannot overwrite a newer worker even when both use
the same process/thread owner name.  SQLite uses BEGIN IMMEDIATE; PostgreSQL uses
row locks/advisory idempotency locks (PostgreSQL behavior is not covered by the
043 SQLite fault-injection suite).
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Callable, Mapping

from ...platform.db import Database

TERMINAL = ("succeeded", "failed", "cancelled")
ACTIVE = ("queued", "running", "cancelling")


class JobCancelled(RuntimeError):
    """The runner stopped at a consistent state."""


class JobLeaseLost(JobCancelled):
    """The worker no longer owns the expected lease/token/revision."""


class JobIdempotencyConflict(ValueError):
    """The same HTTP idempotency key was reused for another request body."""

    code = "idempotency_conflict"


@dataclass(frozen=True)
class JobLease:
    job_id: str
    owner: str
    fencing_token: str
    expected_revision: int

    @property
    def column_value(self) -> str:
        return _lease_column(self.owner, self.fencing_token)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write(db: Database, sql: str, params: tuple = ()) -> None:
    with db.tx() as cur:
        cur.execute(sql, params)


def _job_id() -> str:
    return f"job_{uuid.uuid4().hex[:16]}"


def _inv_id() -> str:
    return f"inv_{uuid.uuid4().hex[:16]}"


def _lease_column(owner: str, token: str) -> str:
    return f"{owner}:{token}" if token else str(owner or "")


def _lease_parts(value: Any) -> tuple[str, str]:
    raw = str(value or "")
    if ":" not in raw:
        return raw, ""
    owner, token = raw.rsplit(":", 1)
    if len(token) == 32 and all(char in "0123456789abcdef" for char in token):
        return owner, token
    return raw, ""


def _public_job(row: Mapping[str, Any] | Any) -> dict[str, Any]:
    item = dict(row)
    owner, token = _lease_parts(item.get("lease_owner"))
    item["lease_owner"] = owner
    item["lease_fencing_token"] = token
    return item


def _raw_job(db: Database, job_id: str) -> dict[str, Any] | None:
    row = db.one("SELECT * FROM investigation_jobs WHERE job_id = ?", (job_id,))
    return dict(row) if row is not None else None


def _select_in_tx(db: Database, cur: Any, sql: str, params: tuple) -> Any:
    """Use the locked cursor on a real DB, with a small legacy FakeDB fallback."""

    result = cur.execute(sql, params)
    if hasattr(result, "fetchone"):
        return result.fetchone()
    if hasattr(cur, "fetchone"):
        return cur.fetchone()
    return db.one(sql, params)


def _changed(cur: Any, result: Any) -> bool:
    count = getattr(result, "rowcount", getattr(cur, "rowcount", 1))
    return count is None or int(count) == 1


def _for_update(db: Database) -> str:
    return " FOR UPDATE" if getattr(db, "dialect", "") == "postgresql" else ""


def _fingerprint(params: Mapping[str, Any]) -> str:
    raw = json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_job(
    db: Database,
    *,
    tenant_id: str,
    user_id: str,
    video_id: str,
    question: str,
    preset: str,
    lang: str,
    max_steps: int,
    catalog_override: str = "",
    model_profile_id: str = "",
    investigation_id: str = "",
    conversation_id: str = "",
    idempotency_key: str = "",
    session_command: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Accept one job; duplicate HTTP keys replay the original resource.

    ``session_command`` is a T020 command envelope (turn/cancel/resume/rebuild),
    not another execution plan.  The same key and canonical params return the
    existing job; the same key with different params raises
    ``JobIdempotencyConflict`` before any provider call.
    """

    inv = investigation_id or _inv_id()
    job = _job_id()
    now = _now()
    params = {
        "video_id": video_id,
        "question": question,
        "preset": preset,
        "lang": lang,
        "max_steps": int(max_steps),
        "catalog": catalog_override,
        "model_profile_id": model_profile_id,
        "conversation_id": str(conversation_id or ""),
    }
    if investigation_id:
        params["requested_investigation_id"] = investigation_id
    if session_command is not None:
        params["session_command"] = dict(session_command)
    request_hash = _fingerprint(params)
    key = str(idempotency_key or "")
    with db.tx() as cur:
        if key and getattr(db, "dialect", "") == "postgresql":
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtext(?))",
                (f"{tenant_id}\0{user_id}\0{key}",),
            )
        if key:
            existing = _select_in_tx(
                db,
                cur,
                "SELECT * FROM investigation_jobs WHERE tenant_id = ? AND user_id = ?"
                " AND idempotency_key = ? ORDER BY created_at LIMIT 1" + _for_update(db),
                (tenant_id, user_id, key),
            )
            if existing is not None:
                stored = dict(existing)
                old_params = json.loads(stored.get("params_json") or "{}")
                if _fingerprint(old_params) != request_hash:
                    raise JobIdempotencyConflict("idempotency_conflict")
                return {
                    "job_id": stored["job_id"],
                    "investigation_id": stored["investigation_id"],
                    "status": stored["status"],
                    "resumable": True,
                    "idempotent_replay": True,
                }
        result = cur.execute(
            "INSERT INTO investigation_jobs (job_id, investigation_id, tenant_id, user_id,"
            " status, params_json, updated_at, created_at, idempotency_key)"
            " VALUES (?,?,?,?, 'queued', ?, ?, ?, ?)",
            (job, inv, tenant_id, user_id, json.dumps(params, ensure_ascii=False), now, now, key),
        )
        if not _changed(cur, result):
            raise RuntimeError("investigation_job_accept_failed")
    return {"job_id": job, "investigation_id": inv, "status": "queued", "resumable": True}


def get_job(db: Database, tenant_id: str, user_id: str, job_id: str) -> dict[str, Any] | None:
    row = db.one(
        "SELECT * FROM investigation_jobs WHERE job_id = ? AND tenant_id = ? AND user_id = ?",
        (job_id, tenant_id, user_id),
    )
    return _public_job(row) if row is not None else None


def job_for_investigation(
    db: Database,
    tenant_id: str,
    user_id: str,
    investigation_id: str,
) -> dict[str, Any] | None:
    row = db.one(
        "SELECT * FROM investigation_jobs WHERE investigation_id = ? AND tenant_id = ?"
        " AND user_id = ? ORDER BY created_at DESC LIMIT 1",
        (investigation_id, tenant_id, user_id),
    )
    return _public_job(row) if row is not None else None


def _lease_is_live(job: Mapping[str, Any]) -> bool:
    raw = str(job.get("lease_until") or "")
    if not raw:
        return False
    try:
        until = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        return until.timestamp() > time.time()
    except ValueError:
        return False


def mark_running(
    db: Database,
    job_id: str,
    owner: str,
    *,
    expected_revision: int | None = None,
    fencing_token: str | None = None,
) -> JobLease | None:
    """Atomically acquire/refresh a lease and issue its fencing token.

    A running live lease can only be refreshed by presenting its exact token.
    An expired lease may be replaced.  Cancellation and terminal states never
    acquire a lease, so a cancelled queued job cannot start a new provider call.
    """

    token = str(fencing_token or uuid.uuid4().hex)
    supplied = _lease_column(owner, token) if fencing_token is not None else ""
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600))
    with db.tx() as cur:
        row = _select_in_tx(
            db,
            cur,
            "SELECT * FROM investigation_jobs WHERE job_id = ?" + _for_update(db),
            (job_id,),
        )
        if row is None:
            return None
        job = dict(row)
        if job["status"] not in ("queued", "running"):
            return None
        actual_revision = int(job.get("last_consistent_version") or 0)
        expected = actual_revision if expected_revision is None else int(expected_revision)
        if expected != actual_revision:
            return None
        old_lease = str(job.get("lease_owner") or "")
        old_until = str(job.get("lease_until") or "")
        if supplied and old_lease != supplied:
            # resume_job deliberately clears the lease.  A token from before that
            # transition must not be reissued on the queued job.
            return None
        if old_lease and not supplied and _lease_is_live(job):
            return None
        column = _lease_column(owner, token)
        result = cur.execute(
            "UPDATE investigation_jobs SET status='running', lease_owner=?, lease_until=?,"
            " updated_at=? WHERE job_id=? AND status IN ('queued','running')"
            " AND last_consistent_version=? AND lease_owner=? AND lease_until=?",
            (
                column,
                until,
                _now(),
                job_id,
                expected,
                old_lease,
                old_until,
            ),
        )
        if not _changed(cur, result):
            return None
    return JobLease(job_id=job_id, owner=owner, fencing_token=token, expected_revision=expected)


def _state_payload(state: Any) -> tuple[str, int]:
    if hasattr(state, "to_dict"):
        payload = state.to_dict()
    elif hasattr(state, "model_dump"):
        payload = state.model_dump(mode="json")
    elif isinstance(state, Mapping):
        payload = dict(state)
    else:
        raise TypeError("job state must be serializable")
    raw = getattr(state, "raw", {})
    revision = raw.get("state_version") if isinstance(raw, Mapping) else None
    revision = revision or getattr(state, "revision", None) or payload.get("revision")
    revision = revision or payload.get("state_version") or 0
    return json.dumps(payload, ensure_ascii=False), int(revision)


def persist_state(
    db: Database,
    job_id: str,
    state: Any,
    *,
    owner: str = "",
    fencing_token: str = "",
    expected_revision: int | None = None,
) -> bool:
    """CAS one consistent snapshot; stale workers return False without writing."""

    payload, revision = _state_payload(state)
    if bool(owner) != bool(fencing_token):
        raise ValueError("owner and fencing_token are required together")
    with db.tx() as cur:
        row = _select_in_tx(
            db,
            cur,
            "SELECT * FROM investigation_jobs WHERE job_id = ?" + _for_update(db),
            (job_id,),
        )
        if row is None:
            return False
        job = dict(row)
        actual = int(job.get("last_consistent_version") or 0)
        expected = actual if expected_revision is None else int(expected_revision)
        if actual != expected:
            return False
        if "lease_owner" in job:
            if str(job.get("lease_owner") or "") != _lease_column(owner, fencing_token):
                return False
        result = cur.execute(
            "UPDATE investigation_jobs SET state_json=?, last_consistent_version=?,"
            " updated_at=? WHERE job_id=? AND last_consistent_version=?"
            + (" AND lease_owner=?" if owner else ""),
            (
                payload,
                revision,
                _now(),
                job_id,
                expected,
                *([_lease_column(owner, fencing_token)] if owner else []),
            ),
        )
        return _changed(cur, result)


def request_cancel(db: Database, tenant_id: str, user_id: str, job_id: str) -> bool:
    """Durably stop new calls; repeated cancellation of the same job is harmless."""

    job = get_job(db, tenant_id, user_id, job_id)
    if job is None:
        return False
    if job["status"] in ("cancelling", "cancelled"):
        return True
    if job["status"] in TERMINAL:
        return False
    _write(
        db,
        "UPDATE investigation_jobs SET status='cancelling', cancel_requested_at=?,"
        " updated_at=? WHERE job_id=? AND tenant_id=? AND user_id=?"
        " AND status IN ('queued','running')",
        (_now(), _now(), job_id, tenant_id, user_id),
    )
    return True


def _finish(
    db: Database,
    job_id: str,
    status: str,
    *,
    error: str = "",
    owner: str = "",
    fencing_token: str = "",
    expected_revision: int | None = None,
) -> bool:
    """CAS a terminal/queued transition; a loser cannot clear the winner's lease."""

    if bool(owner) != bool(fencing_token):
        raise ValueError("owner and fencing_token are required together")
    with db.tx() as cur:
        row = _select_in_tx(
            db,
            cur,
            "SELECT * FROM investigation_jobs WHERE job_id = ?" + _for_update(db),
            (job_id,),
        )
        if row is None:
            return False
        job = dict(row)
        actual = int(job.get("last_consistent_version") or 0)
        expected = actual if expected_revision is None else int(expected_revision)
        if actual != expected:
            return False
        if "lease_owner" in job:
            if str(job.get("lease_owner") or "") != _lease_column(owner, fencing_token):
                return False
        result = cur.execute(
            "UPDATE investigation_jobs SET status=?, error=?, lease_owner='', lease_until='',"
            " updated_at=? WHERE job_id=? AND last_consistent_version=?"
            + (" AND lease_owner=?" if owner else ""),
            (
                status,
                error[:500],
                _now(),
                job_id,
                expected,
                *([_lease_column(owner, fencing_token)] if owner else []),
            ),
        )
        return _changed(cur, result)


def resume_job(
    db: Database,
    tenant_id: str,
    user_id: str,
    job_id: str,
    *,
    expected_revision: int | None = None,
) -> dict[str, Any] | None:
    """Requeue failed/cancelled work and invalidate every prior lease token."""

    with db.tx() as cur:
        row = _select_in_tx(
            db,
            cur,
            "SELECT * FROM investigation_jobs WHERE job_id = ? AND tenant_id = ? AND user_id = ?"
            + _for_update(db),
            (job_id, tenant_id, user_id),
        )
        if row is None:
            return None
        job = dict(row)
        actual = int(job.get("last_consistent_version") or 0)
        expected = actual if expected_revision is None else int(expected_revision)
        if expected != actual:
            return None
        if job["status"] == "queued":
            return _public_job(job)
        if job["status"] not in ("failed", "cancelled"):
            return None
        result = cur.execute(
            "UPDATE investigation_jobs SET status='queued', error='', lease_owner='', lease_until='',"
            " cancel_requested_at='', resume_count=resume_count+1, updated_at=?"
            " WHERE job_id=? AND tenant_id=? AND user_id=?"
            " AND status IN ('failed','cancelled') AND last_consistent_version=?",
            (_now(), job_id, tenant_id, user_id, expected),
        )
        if not _changed(cur, result):
            return None
    return get_job(db, tenant_id, user_id, job_id)


def _session_return(result: Any, status: str, **extra: Any) -> dict[str, Any]:
    value = {
        "status": status,
        "investigation_id": result.investigation_id,
        "run_id": result.run_id,
        "turn_id": result.turn_id,
        "session_status": result.session["status"],
        "working_set_revision": result.working_set_revision,
        "trace_ref": result.trace_ref,
        "recovery_status": result.recovery_status,
        "replayed_events": result.replayed_events,
        "side_effect_replays": result.side_effect_replays,
        "audit_only_cost_entries": list(result.audit_only_cost_entries),
    }
    value.update(extra)
    return value


def _run_session_command(
    db: Database,
    job: Mapping[str, Any],
    lease: JobLease,
    service: Any,
    command: Mapping[str, Any],
    *,
    persist: Callable[[Any], None],
    finish: Callable[[str, str], bool],
    cancel_requested: Callable[[], bool],
) -> dict[str, Any]:
    """Execute a T020 command through the sole Session facade."""

    kind = str(command.get("kind") or "turn")
    investigation_id = str(job["investigation_id"])
    if cancel_requested():
        if finish("cancelled", ""):
            return {"status": "cancelled", "lease_acquired": True}
        return {"status": "fenced", "lease_lost": True}

    def externally_cancelled(session_id: str) -> bool:
        return session_id == investigation_id and cancel_requested()

    session = service.with_cancellation_provider(externally_cancelled)
    initial = session.store.current_working_set(investigation_id)
    if initial is not None:
        persist(initial)
    expected = int(
        command.get("expected_working_set_revision")
        or session.store.get_session(investigation_id)["working_set_revision"]
    )
    key = str(command.get("idempotency_key") or job.get("idempotency_key") or f"job-{lease.job_id}-{kind}")
    if kind == "turn":
        result = session.turn(
            investigation_id,
            task_contract=command["task_contract"],
            question_graph=command.get("question_graph"),
            delivery_state=command.get("delivery_state"),
            expected_working_set_revision=expected,
            idempotency_key=key,
        )
    elif kind == "cancel":
        result = session.cancel(
            investigation_id,
            expected_working_set_revision=expected,
            idempotency_key=key,
        )
    elif kind == "resume":
        result = session.resume(
            investigation_id,
            expected_working_set_revision=expected,
            idempotency_key=key,
        )
    elif kind == "rebuild":
        result = session.rebuild(investigation_id)
    else:
        raise ValueError("unsupported_session_command")

    current = session.store.current_working_set(investigation_id)
    if current is not None:
        persist(current)
    if result.recovery_status == "superseded":
        if finish("queued", "superseded"):
            return _session_return(result, "fenced", lease_lost=True)
        return {"status": "fenced", "lease_lost": True}
    if result.recovery_status == "replayed_incomplete":
        if finish("queued", "recovery_incomplete"):
            return _session_return(result, "queued")
        return {"status": "fenced", "lease_lost": True}
    session_status = str(result.session["status"])
    if session_status == "cancelled" or kind == "cancel":
        status = "cancelled"
    elif session_status == "failed":
        status = "failed"
    else:
        # A Session resume/rebuild command can itself finish successfully while
        # the Session is queued for a subsequent explicit turn.  No new turn is
        # started here, and completed tool/artifact side effects are not replayed.
        status = "succeeded"
    if not finish(status, ""):
        return {"status": "fenced", "lease_lost": True}
    return _session_return(result, status, lease_acquired=True)


def run_job(
    db: Database,
    settings: Any,
    job_id: str,
    *,
    resolved: Any = None,
    tenant_id: str = "",
    user_id: str = "",
    initial_state: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    session_service: Any = None,
) -> dict[str, Any]:
    """Execute/recover one leased job; callers provide the background thread."""

    from ..loop import service as investigation_service
    from ..loop.state import InvestigationState

    job = _raw_job(db, job_id)
    if job is None:
        return {"status": "missing"}
    if job["status"] in TERMINAL and initial_state is None:
        return _public_job(job)
    params = json.loads(job.get("params_json") or "{}")
    tenant = tenant_id or str(job["tenant_id"])
    user = user_id or str(job["user_id"])
    owner = f"pid:{threading.get_ident()}:{uuid.uuid4().hex[:12]}"
    expected_revision = int(job.get("last_consistent_version") or 0)
    lease = mark_running(db, job_id, owner=owner, expected_revision=expected_revision)
    if lease is None:
        current = _raw_job(db, job_id)
        return {
            "status": str(current["status"]) if current is not None else "missing",
            "lease_acquired": False,
        }
    revision = lease.expected_revision

    def cancel_requested() -> bool:
        row = db.one("SELECT status FROM investigation_jobs WHERE job_id = ?", (job_id,))
        return bool(row is not None and str(dict(row)["status"]) in ("cancelling", "cancelled"))

    def should_cancel() -> bool:
        current = _raw_job(db, job_id)
        if current is None:
            return True
        if str(current.get("lease_owner") or "") != lease.column_value:
            return True
        return str(current["status"]) in ("cancelling", "cancelled")

    def persist(state: Any) -> None:
        nonlocal revision
        if not persist_state(
            db,
            job_id,
            state,
            owner=lease.owner,
            fencing_token=lease.fencing_token,
            expected_revision=revision,
        ):
            raise JobLeaseLost("job_lease_or_revision_fenced")
        revision = int(getattr(state, "revision", None) or revision)
        if hasattr(state, "raw"):
            revision = int(state.raw.get("state_version") or revision)
        if isinstance(state, Mapping):
            revision = int(state.get("revision") or state.get("state_version") or revision)

    def finish(status: str, error: str = "") -> bool:
        return _finish(
            db,
            job_id,
            status,
            error=error,
            owner=lease.owner,
            fencing_token=lease.fencing_token,
            expected_revision=revision,
        )

    try:
        if params.get("session_command") is not None:
            if session_service is None:
                if not finish("failed", "session_service_required"):
                    return {"status": "fenced", "lease_lost": True}
                return {"status": "failed", "error": "session_service_required"}
            return _run_session_command(
                db,
                job,
                lease,
                session_service,
                params["session_command"],
                persist=persist,
                finish=finish,
                cancel_requested=cancel_requested,
            )

        if initial_state is None and job.get("state_json"):
            try:
                initial_state = InvestigationState.from_dict(json.loads(job["state_json"]))
            except Exception:  # noqa: BLE001 - corrupt legacy snapshots are not guessed
                initial_state = None

        video = db.one(
            "SELECT * FROM videos WHERE id = ? AND tenant_id = ? AND user_id = ?",
            (params.get("video_id"), tenant, user),
        )
        if video is None:
            if not finish("failed", "video_not_found"):
                return {"status": "fenced", "lease_lost": True}
            return {"status": "failed", "error": "video_not_found"}
        result = investigation_service.run_once(
            db=db,
            settings=settings,
            tenant_id=tenant,
            user_id=user,
            video=dict(video),
            question=str(params.get("question") or ""),
            preset=str(params.get("preset") or "standard"),
            lang=str(params.get("lang") or "zh"),
            max_steps=int(params.get("max_steps") or 0),
            catalog_override=str(params.get("catalog") or ""),
            resolved=resolved,
            investigation_id=str(job["investigation_id"]),
            conversation_id=str(params.get("conversation_id") or ""),
            initial_state=initial_state,
            should_cancel=should_cancel,
            on_state=persist,
        )
        persist(result.state)
        if not finish("succeeded"):
            return {"status": "fenced", "lease_lost": True}
        return {"status": "succeeded", "investigation_id": result.state.investigation_id}
    except investigation_service.InvestigationCancelled:
        if not finish("cancelled"):
            return {"status": "fenced", "lease_lost": True}
        return {"status": "cancelled"}
    except JobLeaseLost:
        return {"status": "fenced", "lease_lost": True}
    except Exception as exc:  # noqa: BLE001 - durable failure, preserving prior snapshots
        if not finish("failed", f"{type(exc).__name__}: {exc}"):
            return {"status": "fenced", "lease_lost": True}
        return {"status": "failed", "error": str(exc)}


def start_job_thread(db: Database, settings: Any, job_id: str, **kwargs: Any) -> None:
    thread = threading.Thread(
        target=run_job,
        args=(db, settings, job_id),
        kwargs=kwargs,
        daemon=True,
        name=f"investigation-{job_id}",
    )
    thread.start()


__all__ = [
    "ACTIVE",
    "JobCancelled",
    "JobIdempotencyConflict",
    "JobLease",
    "JobLeaseLost",
    "TERMINAL",
    "create_job",
    "get_job",
    "job_for_investigation",
    "mark_running",
    "persist_state",
    "request_cancel",
    "resume_job",
    "run_job",
    "start_job_thread",
]
