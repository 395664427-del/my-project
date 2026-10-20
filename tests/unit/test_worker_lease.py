"""任务租约：原子领取、续租、过期重排与上限。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402

pytestmark = pytest.mark.unit


def _setup(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1", password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="a.mp4",
                              rel_path="uploads/a.mp4", size_bytes=1, probe={})

    def make() -> dict:
        return repo.create_task(
            db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
            mode="scan", concern="", pack="traffic", strictness="normal", lang="zh",
            model_source="none", model_label="", model_fast="", model_strong="")

    return db, tenant, make


def test_claim_is_exclusive_and_renewable(tmp_path: Path):
    db, tenant, make = _setup(tmp_path)
    task = make()
    claimed = repo.claim_next_task(db, worker_id="w1", lease_seconds=60)
    assert claimed and claimed["id"] == task["id"]
    row = repo.get_task(db, tenant["id"], task["id"])
    assert row["status"] == "running" and row["lease_owner"] == "w1"
    assert repo.claim_next_task(db, worker_id="w2", lease_seconds=60) is None
    assert repo.renew_lease(db, task["id"], "w1", 60) is True
    assert repo.renew_lease(db, task["id"], "w2", 60) is False


def test_tenant_concurrency_limits_claims(tmp_path: Path):
    db, tenant, make = _setup(tmp_path)
    repo.update_tenant(db, tenant["id"], {"max_running_tasks": 1})
    make()
    make()
    assert repo.claim_next_task(db, worker_id="w1", lease_seconds=60)
    assert repo.claim_next_task(db, worker_id="w1", lease_seconds=60) is None


def test_expired_lease_requeues_then_fails(tmp_path: Path):
    db, tenant, make = _setup(tmp_path)
    task = make()
    repo.claim_next_task(db, worker_id="w1", lease_seconds=60)
    with db.tx() as cur:
        cur.execute("UPDATE tasks SET lease_until = ? WHERE id = ?",
                    ("2000-01-01T00:00:00+00:00", task["id"]))
    first = repo.release_expired_leases(db)
    assert first["requeued"] == [task["id"]]
    row = repo.get_task(db, tenant["id"], task["id"])
    assert row["status"] == "queued" and row["attempts"] == 1

    repo.claim_next_task(db, worker_id="w2", lease_seconds=60)
    with db.tx() as cur:
        cur.execute("UPDATE tasks SET lease_until = ? WHERE id = ?",
                    ("2000-01-01T00:00:00+00:00", task["id"]))
    second = repo.release_expired_leases(db)
    assert second["failed"] == [task["id"]]
    row = repo.get_task(db, tenant["id"], task["id"])
    assert row["status"] == "failed" and row["error"] == "lease_expired"


def test_fencing_rejects_stale_worker(tmp_path: Path):
    db, tenant, make = _setup(tmp_path)
    task = make()
    repo.claim_next_task(db, worker_id="w1", lease_seconds=60)
    assert repo.finish_task_if_owner(db, task["id"], "w2", status="succeeded", ended_at="now") is False
    assert repo.finish_task_if_owner(db, task["id"], "w1", status="succeeded", ended_at="now") is True
    assert repo.get_task(db, tenant["id"], task["id"])["status"] == "succeeded"
