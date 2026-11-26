"""保留期与 GC（003 收口，FR-039）。

**默认不自动清理**（`retention_days=0`）：保留策略是业务决策，不能因为"实现了一个 GC"
就替用户删东西。运维可为租户设置正数天数（例如 30），GC 才按终态任务的 `ended_at` 选择。

两条硬约束：
1. **dry-run 不写库、不删对象**；apply 才执行，且先删对象再标墓碑（幂等重试）；
2. **审计不清理**；源视频按 `video_retention_days` 单独决策（默认保留至用户删除）。

056 M3（SC-008 可审计）：
- `apply` 每次执行都写追加式审计（`gc_apply`，按受影响租户分行；无到期对象也留痕），
  detail 为 JSON：dry_run/retention_days/删了哪些任务/视频/对象键/字节数/失败清单 +
  双语说明（note_zh/note_en）。`__main__ gc --apply` 经本函数自然留审计。
- `plan(..., audit=True)` 可记 `gc_dry_run` 审计（只统计、不删除）；默认不写，
  保持 dry-run 纯只读。审计表只 INSERT，GC 永不清理审计（repo.purge_task_content 同口径）。
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import repo
from .db import Database

TERMINAL = ("succeeded", "failed", "canceled")

#: 审计 detail 里逐条清单的上限（超出只记数，避免单行审计无界膨胀）。
_AUDIT_LIST_CAP = 200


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


def _new_facts() -> dict:
    return {"tasks": [], "videos": [], "keys": [], "objects": 0, "bytes": 0,
            "removed": 0, "errors": [], "retention_days": 0, "video_retention_days": 0}


def _audit_detail(f: dict, *, dry_run: bool) -> str:
    """GC 审计 detail（JSON，双语说明；逐条清单封顶 _AUDIT_LIST_CAP）。"""
    tasks, videos, keys = f["tasks"], f["videos"], f["keys"]
    if dry_run:
        note_zh = (f"保留期 GC 试运行（dry-run）：只统计不删除——选中 {len(tasks)} 个任务 / "
                   f"{len(videos)} 个视频 / {f['objects']} 个对象（{f['bytes']} 字节）。")
        note_en = ("Retention GC dry run: counted only, nothing deleted — "
                   f"{len(tasks)} tasks / {len(videos)} videos / {f['objects']} objects "
                   f"({f['bytes']} bytes) selected.")
    else:
        note_zh = (f"保留期 GC 已执行：选中 {f['objects']} 个对象（{f['bytes']} 字节），"
                   f"实删 {f['removed']} 个；任务墓碑 {len(tasks)} 个 / 视频墓碑 {len(videos)} 个；"
                   f"任务保留 {f['retention_days']} 天 / 源视频保留 {f['video_retention_days']} 天。"
                   "审计追加式，不被 GC 清理。")
        note_en = ("Retention GC applied: "
                   f"{f['objects']} objects selected ({f['bytes']} bytes), "
                   f"{f['removed']} actually removed; {len(tasks)} task tombstones / "
                   f"{len(videos)} video tombstones; task retention {f['retention_days']} days / "
                   f"source-video retention {f['video_retention_days']} days. "
                   "Audit is append-only and never cleaned by GC.")
    return json.dumps({
        "dry_run": dry_run,
        "retention_days": f["retention_days"],
        "video_retention_days": f["video_retention_days"],
        "task_count": len(tasks), "tasks": tasks[:_AUDIT_LIST_CAP],
        "video_count": len(videos), "videos": videos[:_AUDIT_LIST_CAP],
        "objects": f["objects"], "bytes": f["bytes"],
        "object_keys": keys[:_AUDIT_LIST_CAP],
        "removed_objects": f["removed"],
        "errors": f["errors"][:_AUDIT_LIST_CAP],
        "note_zh": note_zh, "note_en": note_en,
    }, ensure_ascii=False)


def _write_gc_audit(db: Database, facts: dict[str, dict], *,
                    tenant_id: str | None, dry_run: bool) -> None:
    """按受影响租户写追加式审计；无到期对象也留一条（证明 GC 跑过）。"""
    action = "gc_dry_run" if dry_run else "gc_apply"
    if not facts:
        repo.audit(db, action=action, actor="system:retention",
                   tenant_id=tenant_id or "", target="gc", result="ok",
                   detail=_audit_detail(_new_facts(), dry_run=dry_run))
        return
    for tid, f in facts.items():
        repo.audit(db, action=action, actor="system:retention", tenant_id=tid,
                   target="gc", result="partial" if f["errors"] else "ok",
                   detail=_audit_detail(f, dry_run=dry_run))


def purge_expired_uploads(db: Database, settings, *, dry_run: bool = True) -> dict:
    """062：清扫过期分片上传会话与孤儿分片目录（TTL 由 settings.upload_session_ttl_h）。

    dry-run 只计数不写库不删目录；apply 先置 expired 再删目录（幂等）。
    孤儿目录 = 磁盘有目录但库无对应 uploading 会话（崩溃/手工残留），一并清扫。
    """
    cutoff = (datetime.now(timezone.utc)
              - timedelta(hours=int(getattr(settings, "upload_session_ttl_h", 24)))
              ).astimezone().isoformat(timespec="seconds")
    expired_rows = repo.list_expired_upload_sessions(db, cutoff_iso=cutoff)
    root = Path(settings.var_dir) / "tmp" / "chunked"
    orphans: list[Path] = []
    if root.is_dir():
        for up_dir in root.glob("*/*/*"):
            if not up_dir.is_dir():
                continue
            sess = repo.get_upload_session_by_id(db, up_dir.name)
            if sess is None or sess.get("status") != "uploading":
                orphans.append(up_dir)
    if dry_run:
        return {"upload_sessions_expired": len(expired_rows),
                "orphan_chunk_dirs": len(orphans), "removed_chunk_dirs": 0}
    repo.expire_upload_sessions(db, cutoff_iso=cutoff)
    removed = 0
    for sess in expired_rows:
        d = (root / sess["tenant_id"] / sess["user_id"] / sess["id"])
        shutil.rmtree(d, ignore_errors=True)
        removed += 1
    for d in orphans:
        shutil.rmtree(d, ignore_errors=True)
        removed += 1
    return {"upload_sessions_expired": len(expired_rows),
            "orphan_chunk_dirs": len(orphans), "removed_chunk_dirs": removed}


def plan(db: Database, storage, *, tenant_id: str | None = None, now: str | None = None,
         audit: bool = False, settings=None) -> dict:
    """dry-run：只统计，不删任何东西。`audit=True` 时额外记一条 gc_dry_run 审计
    （仍不删对象、不改任务/视频行）；默认 False 保持纯只读。
    062：传 settings 时附带过期分片上传会话/孤儿目录计数（仍不写不删）。"""
    tasks = expired_tasks(db, tenant_id=tenant_id, now=now)
    videos = expired_videos(db, tenant_id=tenant_id, now=now)
    facts: dict[str, dict] = {}
    objects = []
    for task in tasks:
        f = facts.setdefault(task["tenant_id"], _new_facts())
        f["retention_days"] = int(task.get("tenant_retention_days") or 0)
        f["tasks"].append(task["id"])
        objs = repo.list_storage_objects(db, tenant_id=task["tenant_id"], task_id=task["id"])
        objects.extend(objs)
        f["objects"] += len(objs)
        f["bytes"] += sum(int(o.get("size_bytes") or 0) for o in objs)
        f["keys"].extend(str(o.get("object_key") or "") for o in objs)
    for video in videos:
        f = facts.setdefault(video["tenant_id"], _new_facts())
        f["video_retention_days"] = int(video.get("tenant_video_days") or 0)
        f["videos"].append(video["id"])
        objs = repo.list_storage_objects(db, tenant_id=video["tenant_id"], video_id=video["id"])
        objects.extend(objs)
        f["objects"] += len(objs)
        f["bytes"] += sum(int(o.get("size_bytes") or 0) for o in objs)
        f["keys"].extend(str(o.get("object_key") or "") for o in objs)
    if audit:
        _write_gc_audit(db, facts, tenant_id=tenant_id, dry_run=True)
    out = {
        "dry_run": True,
        "tasks": [t["id"] for t in tasks],
        "videos": [v["id"] for v in videos],
        "objects": len(objects),
        "bytes": sum(int(o.get("size_bytes") or 0) for o in objects),
        "tenant_id": tenant_id or "",
        "note": "retention_days=0 的租户不会被选择；dry-run 不写库、不删除对象。",
    }
    if settings is not None:
        out["uploads"] = purge_expired_uploads(db, settings, dry_run=True)
    return out


def apply(db: Database, storage, *, tenant_id: str | None = None, now: str | None = None,
          settings=None) -> dict:
    """执行清理：先删对象（幂等），再标对象/任务墓碑并清任务级内容。

    056 M3：每次执行按受影响租户写 `gc_apply` 追加式审计（删了什么、保留期、
    失败清单、双语说明）；审计本身永不被 GC 清理。`__main__ gc --apply` 经此自然留痕。
    062：传 settings 时同时清扫过期分片上传会话与孤儿分片目录（计数进结果）。
    """
    result = plan(db, storage, tenant_id=tenant_id, now=now)
    removed_objects, errors = 0, []
    facts: dict[str, dict] = {}
    for task in expired_tasks(db, tenant_id=tenant_id, now=now):
        f = facts.setdefault(task["tenant_id"], _new_facts())
        f["retention_days"] = int(task.get("tenant_retention_days") or 0)
        f["tasks"].append(task["id"])
        objects = repo.list_storage_objects(db, tenant_id=task["tenant_id"], task_id=task["id"])
        for obj in objects:
            f["objects"] += 1
            f["bytes"] += int(obj.get("size_bytes") or 0)
            f["keys"].append(str(obj.get("object_key") or ""))
            try:
                storage.delete(obj["object_key"], scope=(task["tenant_id"], task["user_id"]))
            except Exception as exc:  # noqa: BLE001 - 单个对象失败不应中断整批
                err = {"key": obj["object_key"], "error": type(exc).__name__}
                errors.append(err)
                f["errors"].append(err)
                continue
            repo.soft_delete_storage_object(db, obj["object_key"])
            removed_objects += 1
            f["removed"] += 1
        repo.purge_task_content(db, task["tenant_id"], task["id"])
        repo.soft_delete_task(db, task["tenant_id"], task["id"])
    for video in expired_videos(db, tenant_id=tenant_id, now=now):
        f = facts.setdefault(video["tenant_id"], _new_facts())
        f["video_retention_days"] = int(video.get("tenant_video_days") or 0)
        f["videos"].append(video["id"])
        objects = repo.list_storage_objects(db, tenant_id=video["tenant_id"], video_id=video["id"])
        for obj in objects:
            f["objects"] += 1
            f["bytes"] += int(obj.get("size_bytes") or 0)
            f["keys"].append(str(obj.get("object_key") or ""))
            try:
                storage.delete(obj["object_key"], scope=(video["tenant_id"], video["user_id"]))
            except Exception as exc:  # noqa: BLE001
                err = {"key": obj["object_key"], "error": type(exc).__name__}
                errors.append(err)
                f["errors"].append(err)
                continue
            repo.soft_delete_storage_object(db, obj["object_key"])
            removed_objects += 1
            f["removed"] += 1
        repo.soft_delete_video(db, video["tenant_id"], video["id"])
    result.update({"dry_run": False, "removed_objects": removed_objects, "errors": errors})
    if settings is not None:
        result["uploads"] = purge_expired_uploads(db, settings, dry_run=False)
    _write_gc_audit(db, facts, tenant_id=tenant_id, dry_run=False)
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
