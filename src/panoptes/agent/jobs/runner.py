"""调查作业（033 P0-7）：受理即持久化、可取消、可恢复。

**为什么不是"再包一层线程"**：同步执行时请求断线就丢，取消只能改已存状态，
运行中的 planner/工具无法中断。作业化把一次勘查变成：

- `POST /api/investigations`（async）→ 事务写 queued job + investigation_id，202；
- runner 领取（lease）→ 每步把 state/observation/coverage 快照写回 job；
- 取消 = 写 `cancelling`，runner 在**下一步开始前**检查并停在一致状态；
- 恢复 = 从 `state_json` 重建 `InvestigationState`，用同一内核续跑，已完成部分不重跑。

本版不引入 broker：复用 SQLite 与进程内线程，lease 只做"同一 job 不被重复领取"。
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any, Callable

from ...platform.db import Database

TERMINAL = ("succeeded", "failed", "cancelled")
ACTIVE = ("queued", "running", "cancelling")


class JobCancelled(RuntimeError):
    """runner 在一致状态处主动停止。"""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _write(db: Database, sql: str, params: tuple = ()) -> None:
    with db.tx() as cur:
        cur.execute(sql, params)


def _job_id() -> str:
    return f"job_{uuid.uuid4().hex[:16]}"


def _inv_id() -> str:
    return f"inv_{uuid.uuid4().hex[:16]}"


def create_job(db: Database, *, tenant_id: str, user_id: str, video_id: str,
               question: str, preset: str, lang: str, max_steps: int,
               catalog_override: str = "", model_profile_id: str = "",
               investigation_id: str = "", conversation_id: str = "") -> dict[str, Any]:
    inv = investigation_id or _inv_id()
    job = _job_id()
    now = _now()
    params = {
        "video_id": video_id, "question": question, "preset": preset, "lang": lang,
        "max_steps": int(max_steps), "catalog": catalog_override,
        "model_profile_id": model_profile_id,
        "conversation_id": str(conversation_id or ""),
    }
    _write(db,
        "INSERT INTO investigation_jobs (job_id, investigation_id, tenant_id, user_id,"
        " status, params_json, updated_at, created_at)"
        " VALUES (?,?,?,?, 'queued', ?, ?, ?)",
        (job, inv, tenant_id, user_id, json.dumps(params, ensure_ascii=False), now, now))
    return {"job_id": job, "investigation_id": inv, "status": "queued", "resumable": True}


def get_job(db: Database, tenant_id: str, user_id: str, job_id: str) -> dict[str, Any] | None:
    row = db.one(
        "SELECT * FROM investigation_jobs WHERE job_id = ? AND tenant_id = ? AND user_id = ?",
        (job_id, tenant_id, user_id))
    return dict(row) if row is not None else None


def job_for_investigation(db: Database, tenant_id: str, user_id: str,
                          investigation_id: str) -> dict[str, Any] | None:
    row = db.one(
        "SELECT * FROM investigation_jobs WHERE investigation_id = ? AND tenant_id = ?"
        " AND user_id = ? ORDER BY created_at DESC LIMIT 1",
        (investigation_id, tenant_id, user_id))
    return dict(row) if row is not None else None


def mark_running(db: Database, job_id: str, owner: str) -> None:
    until = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 600))
    _write(db, 
        "UPDATE investigation_jobs SET status='running', lease_owner=?, lease_until=?,"
        " updated_at=? WHERE job_id=? AND status IN ('queued','running')",
        (owner, until, _now(), job_id))


def persist_state(db: Database, job_id: str, state: Any) -> None:
    payload = json.dumps(state.to_dict(), ensure_ascii=False)
    _write(db, 
        "UPDATE investigation_jobs SET state_json=?, last_consistent_version=?,"
        " updated_at=? WHERE job_id=?",
        (payload, int(state.raw.get("state_version") or 0), _now(), job_id))


def request_cancel(db: Database, tenant_id: str, user_id: str, job_id: str) -> bool:
    job = get_job(db, tenant_id, user_id, job_id)
    if job is None:
        return False
    if job["status"] in TERMINAL:
        return False
    _write(db, 
        "UPDATE investigation_jobs SET status='cancelling', cancel_requested_at=?,"
        " updated_at=? WHERE job_id=? AND status IN ('queued','running')",
        (_now(), _now(), job_id))
    return True


def _finish(db: Database, job_id: str, status: str, *, error: str = "") -> None:
    _write(db, 
        "UPDATE investigation_jobs SET status=?, error=?, lease_owner='', lease_until='',"
        " updated_at=? WHERE job_id=?",
        (status, error[:500], _now(), job_id))


def run_job(db: Database, settings: Any, job_id: str, *,
            resolved: Any = None, tenant_id: str = "", user_id: str = "",
            initial_state: Any = None,
            sleep: Callable[[float], None] = time.sleep) -> dict[str, Any]:
    """执行或恢复一个作业。同步函数，调用方负责放到后台线程。"""
    from ..loop import service as investigation_service
    from ..loop.state import InvestigationState
    from ..tools import registry as tools_registry

    job = db.one("SELECT * FROM investigation_jobs WHERE job_id = ?", (job_id,))
    if job is None:
        return {"status": "missing"}
    job = dict(job)
    if job["status"] in TERMINAL and initial_state is None:
        return job
    params = json.loads(job.get("params_json") or "{}")
    tenant = tenant_id or str(job["tenant_id"])
    user = user_id or str(job["user_id"])
    mark_running(db, job_id, owner=f"pid:{threading.get_ident()}")

    if initial_state is None and job.get("state_json"):
        try:
            initial_state = InvestigationState.from_dict(json.loads(job["state_json"]))
        except Exception:  # noqa: BLE001 - 坏快照按新作业处理，不猜
            initial_state = None

    def should_cancel() -> bool:
        row = db.one("SELECT status FROM investigation_jobs WHERE job_id = ?", (job_id,))
        return bool(row is not None and str(row["status"]) in ("cancelling", "cancelled"))

    def on_state(state: Any) -> None:
        persist_state(db, job_id, state)

    video = db.one("SELECT * FROM videos WHERE id = ? AND tenant_id = ? AND user_id = ?",
                   (params.get("video_id"), tenant, user))
    if video is None:
        _finish(db, job_id, "failed", error="video_not_found")
        return {"status": "failed", "error": "video_not_found"}
    try:
        result = investigation_service.run_once(
            db=db, settings=settings, tenant_id=tenant, user_id=user,
            video=dict(video), question=str(params.get("question") or ""),
            preset=str(params.get("preset") or "standard"),
            lang=str(params.get("lang") or "zh"),
            max_steps=int(params.get("max_steps") or 0),
            catalog_override=str(params.get("catalog") or ""),
            resolved=resolved, investigation_id=str(job["investigation_id"]),
            conversation_id=str(params.get("conversation_id") or ""),
            initial_state=initial_state, should_cancel=should_cancel, on_state=on_state)
    except investigation_service.InvestigationCancelled:
        _finish(db, job_id, "cancelled")
        return {"status": "cancelled"}
    except Exception as exc:  # noqa: BLE001 - 作业失败必须落库并可恢复
        _finish(db, job_id, "failed", error=f"{type(exc).__name__}: {exc}")
        return {"status": "failed", "error": str(exc)}
    persist_state(db, job_id, result.state)
    _finish(db, job_id, "succeeded")
    return {"status": "succeeded", "investigation_id": result.state.investigation_id}


def start_job_thread(db: Database, settings: Any, job_id: str, **kwargs: Any) -> None:
    thread = threading.Thread(
        target=run_job, args=(db, settings, job_id), kwargs=kwargs, daemon=True,
        name=f"investigation-{job_id}")
    thread.start()


__all__ = [
    "ACTIVE",
    "JobCancelled",
    "TERMINAL",
    "create_job",
    "get_job",
    "job_for_investigation",
    "mark_running",
    "persist_state",
    "request_cancel",
    "run_job",
    "start_job_thread",
]
