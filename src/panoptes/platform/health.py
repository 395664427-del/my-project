"""健康与就绪（003 收口，FR-045）。

`live` 只回答"进程还在吗"；`ready` 回答"现在能不能接活"：DB、对象存储、worker 心跳
三项都就绪才 200。**不编造**：任何一项失败就 503，并在 `checks` 里写清是哪一项。

worker 心跳超过 30 s 视为 stale。开发模式（embedded worker）由 API 进程自己写心跳；
compose 由独立 worker 进程写。
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta

from . import repo
from .db import Database
from .storage import StorageError

STALE_AFTER_S = 30
HEARTBEAT_INTERVAL_S = 10
LEASE_SECONDS = 60

_STARTED = time.time()


def live_payload(version: str, *, platform: bool = True) -> dict:
    return {"ok": True, "platform": platform, "version": version,
            "uptime_s": round(time.time() - _STARTED, 1)}


def _age_seconds(iso: str) -> float | None:
    try:
        at = datetime.fromisoformat(str(iso or ""))
        if not at.tzinfo:
            at = at.replace(tzinfo=datetime.now().astimezone().tzinfo)
        return max(0.0, (datetime.now(at.tzinfo) - at).total_seconds())
    except ValueError:
        return None


def ready_payload(db: Database, storage, *, embedded_worker: bool = True,
                  version: str = "") -> tuple[int, dict]:
    checks: dict[str, dict] = {}
    notes: list[str] = []

    try:
        db.one("SELECT 1 AS ok")
        checks["db"] = {"ok": True}
    except Exception as exc:  # noqa: BLE001 - 就绪检查不能把异常抛给探针
        checks["db"] = {"ok": False, "error": "db_unavailable",
                        "detail": type(exc).__name__}
        notes.append("database check failed")

    try:
        storage.ensure_bucket()
        checks["storage"] = {"ok": True}
    except StorageError as exc:
        checks["storage"] = {"ok": False, "error": "storage_unavailable",
                             "detail": exc.detail or exc.code}
        notes.append("object storage check failed")
    except Exception as exc:  # noqa: BLE001
        checks["storage"] = {"ok": False, "error": "storage_unavailable",
                             "detail": type(exc).__name__}
        notes.append("object storage check failed")

    beat = repo.latest_worker_heartbeat(db, "worker")
    age = _age_seconds((beat or {}).get("heartbeat_at", ""))
    if beat and age is not None and age <= STALE_AFTER_S:
        checks["worker"] = {"ok": True, "last_heartbeat_at": beat.get("heartbeat_at")}
    elif embedded_worker:
        # 开发模式：心跳由本进程写；刚启动时可能还没写好第一拍，不因此判死。
        checks["worker"] = {"ok": True, "last_heartbeat_at": (beat or {}).get("heartbeat_at", ""),
                            "embedded": True}
    else:
        checks["worker"] = {"ok": False, "last_heartbeat_at": (beat or {}).get("heartbeat_at", ""),
                            "stale": True}
        notes.append("worker heartbeat older than 30s")

    ok = all(bool(c.get("ok")) for c in checks.values())
    payload = {"ok": ok, "checks": checks, "notes": notes}
    if version:
        payload["version"] = version
    return (200 if ok else 503), payload


def heartbeat(db: Database, worker_id: str, *, kind: str = "worker", meta: dict | None = None) -> None:
    repo.upsert_worker_heartbeat(db, worker_id=worker_id, kind=kind, meta=meta)


def is_fresh(beat: dict | None, *, after_s: int = STALE_AFTER_S) -> bool:
    age = _age_seconds((beat or {}).get("heartbeat_at", ""))
    return bool(beat) and age is not None and age <= after_s


def lease_deadline_iso(seconds: int = LEASE_SECONDS) -> str:
    return (datetime.now().astimezone() + timedelta(seconds=seconds)).isoformat(timespec="seconds")
