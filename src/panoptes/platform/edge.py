"""边缘同步与冲突（011 FR-054）。

原则：**冲突不覆盖**。同一条 Observation 在边缘与中心内容不同，说明两边的
证据/参数/版本不一致；此时保留双方，并写 `edge_sync_conflicts` 供人工核对。
同步失败不得让本地证据丢失，也不得重复产生副作用。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..evidence import store
from ..evidence.models import Observation
from .db import Database, now_iso
from .security import gen_id


def _fingerprint(observation: dict) -> str:
    source = observation.get("source") or {}
    time = observation.get("time") or {}
    # 只比较证据语义字段；uri/hash 的空串与省略不算内容差异。
    material = {
        "source_type": source.get("type"),
        "source_id": source.get("id"),
        "start_s": time.get("start_s"),
        "end_s": time.get("end_s"),
        "modality": observation.get("modality"),
        "content": observation.get("content"),
        "method": observation.get("method"),
        "confidence": observation.get("confidence"),
    }
    raw = json.dumps(material, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _conflict_id(observation_id: str, remote_hash: str) -> str:
    return "obs_" + hashlib.sha1(
        f"{observation_id}:{remote_hash}".encode("utf-8")).hexdigest()[:16]


def merge_batch(db: Database, *, tenant_id: str, user_id: str,
                observations: list[dict]) -> dict:
    """把边缘批次合并到中心；返回 accepted/duplicates/conflicts/rejected。"""
    accepted = duplicates = conflicts = 0
    rejected: list[dict] = []
    conflict_rows: list[dict] = []
    for raw in observations or []:
        if not isinstance(raw, dict):
            rejected.append({"reason": "not_an_object"})
            continue
        payload = dict(raw)
        payload["tenant_id"] = tenant_id
        payload["user_id"] = user_id
        try:
            obs = Observation.model_validate(payload)
        except Exception as exc:  # noqa: BLE001 - 远端数据不可信，逐条拒绝
            rejected.append({"observation_id": raw.get("observation_id", ""),
                             "reason": "invalid_observation",
                             "detail": str(exc)[:200]})
            continue
        existing = store.get_observation(db, tenant_id, user_id, obs.observation_id)
        if not existing:
            store.create_observation(db, obs, run_id=str(raw.get("run_id") or ""),
                                     task_id=str(raw.get("task_id") or ""),
                                     video_id=str(raw.get("video_id") or ""))
            accepted += 1
            continue
        local_fp = _fingerprint(existing)
        remote_fp = _fingerprint(obs.model_dump(mode="json"))
        if local_fp == remote_fp:
            duplicates += 1
            continue
        # 冲突：保留本地，同时把远端写成新的 Observation（不覆盖）。
        new_id = _conflict_id(obs.observation_id, remote_fp)
        conflict_obs = obs.model_copy(update={"observation_id": new_id})
        try:
            store.create_observation(db, conflict_obs,
                                     run_id=str(raw.get("run_id") or ""),
                                     task_id=str(raw.get("task_id") or ""),
                                     video_id=str(raw.get("video_id") or ""))
        except Exception as exc:  # noqa: BLE001 - 重复冲突批次幂等
            rejected.append({"observation_id": obs.observation_id,
                             "reason": "conflict_copy_failed", "detail": type(exc).__name__})
            continue
        conflicts += 1
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO edge_sync_conflicts (id, tenant_id, user_id, observation_id,"
                " reason, local_json, remote_json, resolved, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (gen_id("sync_"), tenant_id, user_id, obs.observation_id,
                 "content_mismatch",
                 json.dumps(existing, ensure_ascii=False, default=str),
                 json.dumps(obs.model_dump(mode="json", exclude_none=True),
                            ensure_ascii=False, default=str),
                 0, now_iso()),
            )
        conflict_rows.append({"observation_id": obs.observation_id,
                              "preserved_as": new_id})
    return {
        "accepted": accepted, "duplicates": duplicates,
        "conflicts": conflicts, "rejected": rejected,
        "conflict_observations": conflict_rows,
    }


def list_conflicts(db: Database, tenant_id: str, user_id: str, *, limit: int = 100) -> list[dict]:
    rows = db.query(
        "SELECT id, observation_id, reason, resolved, created_at"
        " FROM edge_sync_conflicts WHERE tenant_id = ? AND user_id = ?"
        " ORDER BY created_at DESC LIMIT ?",
        (tenant_id, user_id, max(1, min(int(limit or 100), 500))),
    )
    return [dict(row) for row in rows]


def resolve_conflict(db: Database, tenant_id: str, user_id: str, conflict_id: str,
                     *, note: str = "") -> dict | None:
    with db.tx() as cur:
        cur.execute(
            "UPDATE edge_sync_conflicts SET resolved = 1"
            " WHERE id = ? AND tenant_id = ? AND user_id = ?",
            (conflict_id, tenant_id, user_id),
        )
    row = db.one(
        "SELECT id, observation_id, reason, resolved, created_at"
        " FROM edge_sync_conflicts WHERE id = ? AND tenant_id = ? AND user_id = ?",
        (conflict_id, tenant_id, user_id),
    )
    if not row:
        return None
    data = dict(row)
    data["note"] = note
    return data


def edge_status(db: Database, tenant_id: str) -> dict[str, Any]:
    row = db.one(
        "SELECT COUNT(*) AS pending FROM edge_sync_conflicts"
        " WHERE tenant_id = ? AND resolved = 0",
        (tenant_id,),
    )
    return {"pending_conflicts": int((dict(row) if row else {}).get("pending") or 0)}

def enqueue_offline(db: Database, *, tenant_id: str, user_id: str,
                   observations: list[dict]) -> dict:
    """断网时只写本地 outbox；不尝试网络，也不丢证据。"""
    if not observations:
        raise ValueError("empty batch")
    batch_id = gen_id("edge_")
    now = now_iso()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO edge_sync_outbox (id, tenant_id, user_id, payload_json, status,"
            " attempts, last_error, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (batch_id, tenant_id, user_id, json.dumps(observations, ensure_ascii=False, default=str),
             "pending", 0, "", now, now),
        )
    return {"batch_id": batch_id, "status": "pending", "count": len(observations)}


def sync_pending(db: Database, *, tenant_id: str, user_id: str, limit: int = 10) -> dict:
    """恢复连接后显式同步；失败保留批次与错误，不静默丢弃。"""
    rows = db.query(
        "SELECT id, payload_json, attempts FROM edge_sync_outbox"
        " WHERE tenant_id = ? AND user_id = ? AND status = 'pending'"
        " ORDER BY created_at LIMIT ?",
        (tenant_id, user_id, max(1, min(int(limit or 10), 100))),
    )
    synced = 0
    failed = 0
    results = []
    for row in rows:
        data = dict(row)
        try:
            batch = json.loads(data.get("payload_json") or "[]")
            result = merge_batch(db, tenant_id=tenant_id, user_id=user_id,
                                 observations=batch if isinstance(batch, list) else [])
            with db.tx() as cur:
                cur.execute(
                    "UPDATE edge_sync_outbox SET status = 'synced', attempts = attempts + 1,"
                    " last_error = '', updated_at = ? WHERE id = ?",
                    (now_iso(), data["id"]),
                )
            synced += 1
            results.append({"batch_id": data["id"], "status": "synced", "result": result})
        except Exception as exc:  # noqa: BLE001 - 同步失败必须保留批次
            failed += 1
            with db.tx() as cur:
                cur.execute(
                    "UPDATE edge_sync_outbox SET status = 'failed', attempts = attempts + 1,"
                    " last_error = ?, updated_at = ? WHERE id = ?",
                    (type(exc).__name__, now_iso(), data["id"]),
                )
            results.append({"batch_id": data["id"], "status": "failed",
                            "error": type(exc).__name__})
    return {"synced": synced, "failed": failed, "results": results,
            "pending": outbox_status(db, tenant_id, user_id)["pending"]}


def outbox_status(db: Database, tenant_id: str, user_id: str) -> dict:
    rows = db.query(
        "SELECT status, COUNT(*) AS n FROM edge_sync_outbox"
        " WHERE tenant_id = ? AND user_id = ? GROUP BY status",
        (tenant_id, user_id),
    )
    counts = {dict(row)["status"]: int(dict(row)["n"]) for row in rows}
    return {"pending": counts.get("pending", 0), "failed": counts.get("failed", 0),
            "synced": counts.get("synced", 0), "counts": counts}
