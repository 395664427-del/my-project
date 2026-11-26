"""产物清单与对象同步：白名单、幂等、失败不伪造。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import artifacts, repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.storage import LocalStorage  # noqa: E402

pytestmark = pytest.mark.unit


def _setup(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1", password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})
    task = repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
                            mode="analyze", concern="", pack="traffic", strictness="normal",
                            lang="zh", model_source="user", model_label="x", model_fast="f",
                            model_strong="s")
    run = tmp_path / "run"
    (run / "frames").mkdir(parents=True)
    (run / "report.md").write_text("zh report", encoding="utf-8")
    (run / "report.zh.md").write_text("zh report", encoding="utf-8")
    (run / "report.en.md").write_text("en report", encoding="utf-8")
    (run / "events.json").write_text("[]", encoding="utf-8")
    (run / "frames" / "f_1.jpg").write_bytes(b"jpg")
    (run / "secret.txt").write_text("not whitelisted", encoding="utf-8")
    return db, tenant, user, task, run


def test_manifest_whitelist_and_keys(tmp_path: Path):
    db, tenant, user, task, run = _setup(tmp_path)
    manifest = artifacts.build_manifest(run, tenant_id=tenant["id"], user_id=user["id"],
                                        task_id=task["id"])
    assert "report.md" in manifest and "report.en.md" in manifest
    assert "frames/f_1.jpg" in manifest
    assert "secret.txt" not in manifest
    assert manifest["report.md"]["key"].startswith(f"tasks/{tenant['id']}/{user['id']}/{task['id']}/")
    assert len(manifest["report.md"]["sha256"]) == 64


def test_sync_is_idempotent_and_records_objects(tmp_path: Path):
    db, tenant, user, task, run = _setup(tmp_path)
    storage = LocalStorage(tmp_path / "objects")
    first = artifacts.sync_to_storage(db, storage, task, run)
    assert first["ok"] and first["prefix"]
    second = artifacts.sync_to_storage(db, storage, task, run)
    assert second["ok"] and second["manifest"] == first["manifest"]
    rows = repo.list_storage_objects(db, tenant_id=tenant["id"], task_id=task["id"])
    assert len(rows) == len(first["manifest"])
    assert all(row["object_key"] in {v["key"] for v in first["manifest"].values()} for row in rows)


class _BrokenStorage(LocalStorage):
    def put(self, key, data, *, content_type="", scope=None):
        raise RuntimeError("disk full")


def test_sync_failure_is_reported_not_faked(tmp_path: Path):
    db, tenant, user, task, run = _setup(tmp_path)
    result = artifacts.sync_to_storage(db, _BrokenStorage(tmp_path / "objects"), task, run)
    assert result["ok"] is False
    assert result["errors"]
    assert result["manifest"] == {}
    assert repo.list_storage_objects(db, tenant_id=tenant["id"], task_id=task["id"]) == []
