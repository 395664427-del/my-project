"""保留期：默认不清理、dry-run 不改数据、apply 删终态。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import repo, retention  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.storage import LocalStorage, task_key  # noqa: E402

pytestmark = pytest.mark.unit


def _task(db, tenant, user, video, *, status="succeeded", ended_at=""):
    task = repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"],
                            video_id=video["id"], mode="scan", concern="", pack="traffic",
                            strictness="normal", lang="zh", model_source="none",
                            model_label="", model_fast="", model_strong="")
    repo.update_task(db, task["id"], status=status, ended_at=ended_at or "2024-01-01T00:00:00+00:00")
    return repo.get_task(db, tenant["id"], task["id"])


def _setup(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1", password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})
    return db, tenant, user, video


def test_zero_retention_never_selects(tmp_path: Path):
    db, tenant, user, video = _setup(tmp_path)
    _task(db, tenant, user, video)
    assert retention.expired_tasks(db) == []
    assert retention.plan(db, LocalStorage(tmp_path / "objects"))["tasks"] == []


def test_dry_run_does_not_delete(tmp_path: Path):
    db, tenant, user, video = _setup(tmp_path)
    repo.update_tenant(db, tenant["id"], {"retention_days": 1})
    task = _task(db, tenant, user, video)
    storage = LocalStorage(tmp_path / "objects")
    key = task_key(tenant["id"], user["id"], task["id"], "report.md")
    storage.put(key, b"report", scope=(tenant["id"], user["id"]))
    repo.upsert_storage_object(db, tenant_id=tenant["id"], user_id=user["id"], kind="report",
                               object_key=key, size_bytes=6, task_id=task["id"])
    report = retention.plan(db, storage)
    assert report["tasks"] == [task["id"]] and report["objects"] == 1
    assert db.one("SELECT 1 AS x FROM tasks WHERE id = ? AND deleted_at IS NULL", (task["id"],))
    assert storage.head(key, scope=(tenant["id"], user["id"]))


def test_apply_removes_objects_and_tombstones(tmp_path: Path):
    db, tenant, user, video = _setup(tmp_path)
    repo.update_tenant(db, tenant["id"], {"retention_days": 1})
    task = _task(db, tenant, user, video)
    storage = LocalStorage(tmp_path / "objects")
    key = task_key(tenant["id"], user["id"], task["id"], "report.md")
    storage.put(key, b"report", scope=(tenant["id"], user["id"]))
    repo.upsert_storage_object(db, tenant_id=tenant["id"], user_id=user["id"], kind="report",
                               object_key=key, size_bytes=6, task_id=task["id"])
    result = retention.apply(db, storage)
    assert result["removed_objects"] == 1
    assert repo.get_task(db, tenant["id"], task["id"]) is None
    assert storage.head(key, scope=(tenant["id"], user["id"])) is None


def test_running_tasks_are_never_selected(tmp_path: Path):
    db, tenant, user, video = _setup(tmp_path)
    repo.update_tenant(db, tenant["id"], {"retention_days": 1})
    _task(db, tenant, user, video, status="running")
    assert retention.expired_tasks(db) == []
