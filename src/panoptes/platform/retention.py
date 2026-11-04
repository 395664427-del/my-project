"""保留期与 GC（003 收口，FR-039）。

**默认不自动清理**（`retention_days=0`）：保留策略是业务决策，不能因为"实现了一个 GC"
就替用户删东西。运维可为租户设置正数天数（例如 30），GC 才按终态任务的 `ended_at` 选择。

两条硬约束：
1. **dry-run 不写库、不删对象**；apply 才执行，且先删对象再标墓碑（幂等重试）；
2. **审计不清理**；源视频按 `video_retention_days` 单独决策（默认保留至用户删除）。
"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import repo
from .db import Database

TERMINAL = ("succeeded", "failed", "canceled")


def _cutoff(days: int) -> str:
    return (datetime.now().astimezone() - timedelta(days=int(days))).isoformat(timespec="seconds")


def expired_tasks(db: Database, *, tenant_id: str | None = None, now: str | None = None) -> list[dict]:
    """选择"终态且 ended_at 早于租户保留期"的任务；`retention_days=0` 的租户永不选择。"""
    rows = db.query(
        "SELECT k.*, n.retention_days AS tenant_retention_days FROM tasks k"
        " JOIN tenants n ON n.id = k.tenant_id"
        " WHERE k.deleted_at IS NULL AND k.status IN ('succeeded','failed','canceled')"
        " AND n.retention_days > 0"
        + (" AND k.tenant_id = ?" if tenant_id else "")
        + " ORDER BY k.ended_at",
        (tenant_id,) if tenant_id else (),
    )
    out = []
    for raw in rows:
        task = dict(raw)
        days = int(task.get("tenant_retention_days") or 0)
        if days <= 0:
            continue
        cutoff = now or _cutoff(days)
        if (task.get("ended_at") or "") and str(task["ended_at"]) < cutoff:
            out.append(task)
    return out


def expired_videos(db: Database, *, tenant_id: str | None = None, now: str | None = None) -> list[dict]:
    rows = db.query(
        "SELECT v.*, n.video_retention_days AS tenant_video_days FROM videos v"
        " JOIN tenants n ON n.id = v.tenant_id"
        " WHERE v.deleted_at IS NULL AND n.video_retention_days > 0"
        + (" AND v.tenant_id = ?" if tenant_id else "")
        + " ORDER BY v.created_at",
        (tenant_id,) if tenant_id else (),
    )
    out = []
    for raw in rows:
        video = dict(raw)
        days = int(video.get("tenant_video_days") or 0)
        if days <= 0:
            continue
        cutoff = now or _cutoff(days)
        if (video.get("created_at") or "") and str(video["created_at"]) < cutoff:
            out.append(video)
    return out


def plan(db: Database, storage, *, tenant_id: str | None = None, now: str | None = None) -> dict:
    """dry-run：只统计，不删任何东西。"""
    tasks = expired_tasks(db, tenant_id=tenant_id, now=now)
    videos = expired_videos(db, tenant_id=tenant_id, now=now)
    objects = []
    for task in tasks:
        objects.extend(repo.list_storage_objects(db, tenant_id=task["tenant_id"], task_id=task["id"]))
    for video in videos:
        objects.extend(repo.list_storage_objects(db, tenant_id=video["tenant_id"], video_id=video["id"]))
    return {
        "dry_run": True,
        "tasks": [t["id"] for t in tasks],
        "videos": [v["id"] for v in videos],
        "objects": len(objects),
        "bytes": sum(int(o.get("size_bytes") or 0) for o in objects),
        "tenant_id": tenant_id or "",
        "note": "retention_days=0 的租户不会被选择；dry-run 不写库、不删除对象。",
    }


def apply(db: Database, storage, *, tenant_id: str | None = None, now: str | None = None) -> dict:
    """执行清理：先删对象（幂等），再标对象/任务墓碑并清任务级内容。"""
    result = plan(db, storage, tenant_id=tenant_id, now=now)
    removed_objects, errors = 0, []
    for task in expired_tasks(db, tenant_id=tenant_id, now=now):
        objects = repo.list_storage_objects(db, tenant_id=task["tenant_id"], task_id=task["id"])
        for obj in objects:
            try:
                storage.delete(obj["object_key"], scope=(task["tenant_id"], task["user_id"]))
            except Exception as exc:  # noqa: BLE001 - 单个对象失败不应中断整批
                errors.append({"key": obj["object_key"], "error": type(exc).__name__})
                continue
            repo.soft_delete_storage_object(db, obj["object_key"])
            removed_objects += 1
        repo.purge_task_content(db, task["tenant_id"], task["id"])
        repo.soft_delete_task(db, task["tenant_id"], task["id"])
    for video in expired_videos(db, tenant_id=tenant_id, now=now):
        objects = repo.list_storage_objects(db, tenant_id=video["tenant_id"], video_id=video["id"])
        for obj in objects:
            try:
                storage.delete(obj["object_key"], scope=(video["tenant_id"], video["user_id"]))
            except Exception as exc:  # noqa: BLE001
                errors.append({"key": obj["object_key"], "error": type(exc).__name__})
                continue
            repo.soft_delete_storage_object(db, obj["object_key"])
            removed_objects += 1
        repo.soft_delete_video(db, video["tenant_id"], video["id"])
    result.update({"dry_run": False, "removed_objects": removed_objects, "errors": errors})
    return result


def purge_superpod_crops(settings, task_id: str, *, dry_run: bool = True) -> dict:
    """清理并行分析的裁片/tile 图片，保留 JSON/JSONL 事实源（FR-058）。

    `superpod/artifacts/` 只放派生产物（概览图、裁片、tile），删掉不影响回放；
    `summary.json`/`results.jsonl` 等仍在，引用会变成失效地址并如实报错（不静默）。
    """
    root = settings.runs_dir / task_id / "superpod" / "artifacts"
    removed, kept, total_bytes = 0, 0, 0
    if root.is_dir():
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if dry_run:
                removed += 1
                total_bytes += size
                continue
            try:
                path.unlink()
                removed += 1
                total_bytes += size
            except OSError:
                kept += 1
    return {"task_id": task_id, "dry_run": dry_run, "removed_files": removed,
            "failed_files": kept, "bytes": total_bytes,
            "kept": "summary.json/results.jsonl 等事实源不在此目录"} if dry_run else {
        "task_id": task_id, "dry_run": False, "removed_files": removed,
        "failed_files": kept, "bytes": total_bytes}
