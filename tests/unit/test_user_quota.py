"""056 T039：每用户存储/并发配额（SUM 用量、0=不限、非负校验、claim 每用户谓词）。"""

from __future__ import annotations

import pytest

from panoptes.platform import repo
from panoptes.platform.db import Database


def _db(tmp_path):
    return Database(tmp_path / "t.db")


def _setup(tmp_path):
    db = _db(tmp_path)
    t = repo.create_tenant(db, "T")
    u = repo.create_user(db, tenant_id=t["id"], username="u", password="Nimei1234!")
    return db, t, u


def test_storage_usage_sums_all_kinds_excludes_soft_deleted(tmp_path):
    db, t, u = _setup(tmp_path)
    repo.upsert_storage_object(db, tenant_id=t["id"], user_id=u["id"], kind="original_video",
                               object_key="k1", size_bytes=100)
    repo.upsert_storage_object(db, tenant_id=t["id"], user_id=u["id"], kind="normalized_video",
                               object_key="k2", size_bytes=200)
    repo.upsert_storage_object(db, tenant_id=t["id"], user_id=u["id"], kind="analysis_video",
                               object_key="k3", size_bytes=50)
    assert repo.storage_usage_bytes(db, user_id=u["id"]) == 350
    # 软删不计入
    with db.tx() as cur:
        cur.execute("UPDATE storage_objects SET deleted_at='2026-11-24T00:00:00' WHERE object_key='k3'")
    assert repo.storage_usage_bytes(db, user_id=u["id"]) == 300
    # 他人用量不串
    other = repo.create_user(db, tenant_id=t["id"], username="o", password="Nimei1234!")
    assert repo.storage_usage_bytes(db, user_id=other["id"]) == 0


def test_update_user_quota_keys_nonnegative(tmp_path):
    db, t, u = _setup(tmp_path)
    updated = repo.update_user(db, u["id"], {"storage_quota_bytes": 1000, "max_running_tasks": 2})
    assert updated["storage_quota_bytes"] == 1000 and updated["max_running_tasks"] == 2
    # 0 = 不限
    updated = repo.update_user(db, u["id"], {"storage_quota_bytes": 0, "max_running_tasks": 0})
    assert updated["storage_quota_bytes"] == 0 and updated["max_running_tasks"] == 0
    with pytest.raises(ValueError):
        repo.update_user(db, u["id"], {"storage_quota_bytes": -1})
    with pytest.raises(ValueError):
        repo.update_user(db, u["id"], {"max_running_tasks": -5})


def _mk_task(db, t, u, video_id):
    return repo.create_task(db, tenant_id=t["id"], user_id=u["id"], video_id=video_id,
                            mode="scan", concern="", pack="traffic", strictness="normal",
                            lang="zh", model_source="", model_label="", model_fast="",
                            model_strong="")


def test_claim_respects_per_user_max_running(tmp_path):
    db, t, u = _setup(tmp_path)
    v = repo.create_video(db, tenant_id=t["id"], user_id=u["id"], name="n", rel_path="uploads/n",
                          size_bytes=1, probe={"duration_s": 1.0, "fps": 25.0, "n_frames": 25,
                                               "width": 320, "height": 240})
    repo.update_user(db, u["id"], {"max_running_tasks": 1})
    _mk_task(db, t, u, v["id"])
    _mk_task(db, t, u, v["id"])
    first = repo.claim_next_task(db, worker_id="w1", lease_seconds=60)
    assert first is not None
    # 该用户已有 1 个 running（上限 1）→ 第二个 queued 不被领取
    second = repo.claim_next_task(db, worker_id="w2", lease_seconds=60)
    assert second is None
    # 另一用户不受限
    u2 = repo.create_user(db, tenant_id=t["id"], username="u2", password="Nimei1234!")
    _mk_task(db, t, u2, v["id"])
    third = repo.claim_next_task(db, worker_id="w3", lease_seconds=60)
    assert third is not None and third["user_id"] == u2["id"]


def test_claim_zero_means_unlimited(tmp_path):
    db, t, u = _setup(tmp_path)
    v = repo.create_video(db, tenant_id=t["id"], user_id=u["id"], name="n", rel_path="uploads/n",
                          size_bytes=1, probe={"duration_s": 1.0, "fps": 25.0, "n_frames": 25,
                                               "width": 320, "height": 240})
    # 056 M5：新注册默认 max_running_tasks=2（运营默认）；显式置 0 = 不限。
    # 本例显式置 0 验证"0=不限"语义不变（2 个任务均可领取）。
    repo.update_user(db, u["id"], {"max_running_tasks": 0})
    _mk_task(db, t, u, v["id"])
    _mk_task(db, t, u, v["id"])
    assert repo.claim_next_task(db, worker_id="w1", lease_seconds=60) is not None
    assert repo.claim_next_task(db, worker_id="w2", lease_seconds=60) is not None


def test_new_user_gets_operational_default_quota(tmp_path):
    """056 M5 / 062：新注册默认 100GiB 存储 / 2 并发（运营默认，管理员可改）。"""
    db, t, u = _setup(tmp_path)
    assert u["storage_quota_bytes"] == 100 * 1024**3
    assert u["max_running_tasks"] == 2
    # 默认 2 并发：第 3 个 running 被挡（0=不限 语义见上例）。
    v = repo.create_video(db, tenant_id=t["id"], user_id=u["id"], name="n", rel_path="uploads/n",
                          size_bytes=1, probe={"duration_s": 1.0, "fps": 25.0, "n_frames": 25,
                                               "width": 320, "height": 240})
    for _ in range(3):
        _mk_task(db, t, u, v["id"])
    assert repo.claim_next_task(db, worker_id="w1", lease_seconds=60) is not None
    assert repo.claim_next_task(db, worker_id="w2", lease_seconds=60) is not None
    assert repo.claim_next_task(db, worker_id="w3", lease_seconds=60) is None
