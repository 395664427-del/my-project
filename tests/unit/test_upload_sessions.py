"""062 T020：分片上传会话库层/迁移/配额回填/TTL 清扫（SC-001/SC-005）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from panoptes.platform import migrations, repo, retention
from panoptes.platform.db import Database


def _db(tmp_path: Path) -> Database:
    db = Database(tmp_path / "up.db")
    migrations.apply(db)
    return db


def _tenant_user(db: Database) -> tuple[str, str]:
    t = repo.create_tenant(db, "T")
    u = repo.create_user(db, tenant_id=t["id"], username="u", password="Nimei1234!")
    return t["id"], u["id"]


def test_v38_table_and_idempotent(tmp_path):
    db = _db(tmp_path)
    assert migrations._version(db) >= 38  # noqa: SLF001
    again = migrations.apply(db)
    assert 38 not in again["applied"]
    t, u = _tenant_user(db)
    sess = repo.create_upload_session(db, tenant_id=t, user_id=u, filename="a.mp4",
                                      total_size=9 * 1024**2, chunk_size=4 * 1024**2)
    assert sess["status"] == "uploading" and sess["received_chunks"] == []
    got = repo.get_upload_session(db, tenant_id=t, user_id=u, upload_id=sess["id"])
    assert got["total_size"] == 9 * 1024**2


def test_quota_backfill_only_legacy_default(tmp_path):
    db = Database(tmp_path / "q.db")
    migrations.apply(db)
    t = repo.create_tenant(db, "T")
    legacy = repo.create_user(db, tenant_id=t["id"], username="legacy", password="Nimei1234!",
                              storage_quota_bytes=migrations.LEGACY_STORAGE_QUOTA_BYTES)
    unlimited = repo.create_user(db, tenant_id=t["id"], username="unlimited", password="Nimei1234!",
                                 storage_quota_bytes=0)
    custom = repo.create_user(db, tenant_id=t["id"], username="custom", password="Nimei1234!",
                              storage_quota_bytes=12345)
    # 模拟 V38 回填（新库直接命中；旧库路径同 SQL）
    with db.tx() as cur:
        cur.execute("UPDATE users SET storage_quota_bytes = ? WHERE storage_quota_bytes = ?",
                    (migrations.DEFAULT_STORAGE_QUOTA_BYTES, migrations.LEGACY_STORAGE_QUOTA_BYTES))
    assert repo.get_user(db, legacy["id"])["storage_quota_bytes"] == 100 * 1024**3
    assert repo.get_user(db, unlimited["id"])["storage_quota_bytes"] == 0
    assert repo.get_user(db, custom["id"])["storage_quota_bytes"] == 12345
    # 新注册默认即 100GiB
    fresh = repo.create_user(db, tenant_id=t["id"], username="fresh", password="Nimei1234!")
    assert fresh["storage_quota_bytes"] == 100 * 1024**3


def test_mark_chunk_idempotent_and_bytes(tmp_path):
    db = _db(tmp_path)
    t, u = _tenant_user(db)
    total, chunk = 9 * 1024**2, 4 * 1024**2
    sess = repo.create_upload_session(db, tenant_id=t, user_id=u, filename="a.mp4",
                                      total_size=total, chunk_size=chunk)
    repo.mark_upload_chunk(db, tenant_id=t, user_id=u, upload_id=sess["id"], index=0, size=chunk)
    repo.mark_upload_chunk(db, tenant_id=t, user_id=u, upload_id=sess["id"], index=0, size=chunk)
    repo.mark_upload_chunk(db, tenant_id=t, user_id=u, upload_id=sess["id"], index=2, size=1024**2)
    got = repo.get_upload_session(db, tenant_id=t, user_id=u, upload_id=sess["id"])
    assert got["received_chunks"] == [0, 2]
    assert got["received_bytes"] == chunk + 1024**2  # 末片按实际期望重算
    # 双收窄：跨租户取不到
    assert repo.get_upload_session(db, tenant_id="t_other", user_id=u, upload_id=sess["id"]) is None


def test_finish_and_expire_sweep(tmp_path):
    db = _db(tmp_path)
    t, u = _tenant_user(db)
    sess = repo.create_upload_session(db, tenant_id=t, user_id=u, filename="a.mp4",
                                      total_size=10, chunk_size=4)
    done = repo.finish_upload_session(db, tenant_id=t, user_id=u, upload_id=sess["id"],
                                      status="completed", video_id="v_x")
    assert done["status"] == "completed" and done["video_id"] == "v_x"
    # 终态不可再 mark
    assert repo.mark_upload_chunk(db, tenant_id=t, user_id=u, upload_id=sess["id"],
                                  index=0, size=4) is None
    old = repo.create_upload_session(db, tenant_id=t, user_id=u, filename="b.mp4",
                                     total_size=10, chunk_size=4)
    cutoff = (datetime.now(timezone.utc) + timedelta(hours=1)).astimezone().isoformat(timespec="seconds")
    expired = repo.expire_upload_sessions(db, cutoff_iso=cutoff, tenant_id=t, user_id=u)
    assert [e["id"] for e in expired] == [old["id"]]
    assert repo.get_upload_session(db, tenant_id=t, user_id=u, upload_id=old["id"])["status"] == "expired"


def test_retention_purge_dry_run_and_orphans(tmp_path):
    db = _db(tmp_path)
    t, u = _tenant_user(db)

    class _S:
        var_dir = tmp_path
        upload_session_ttl_h = 24

    sess = repo.create_upload_session(db, tenant_id=t, user_id=u, filename="a.mp4",
                                      total_size=10, chunk_size=4)
    cdir = tmp_path / "tmp" / "chunked" / t / u / sess["id"]
    cdir.mkdir(parents=True)
    (cdir / "000000.part").write_bytes(b"xxxx")
    orphan = tmp_path / "tmp" / "chunked" / t / u / "up_orphan"
    orphan.mkdir(parents=True)
    (orphan / "000000.part").write_bytes(b"y")
    # dry-run：不写库不删目录
    dry = retention.purge_expired_uploads(db, _S, dry_run=True)
    assert dry["orphan_chunk_dirs"] == 1 and dry["removed_chunk_dirs"] == 0
    assert repo.get_upload_session(db, tenant_id=t, user_id=u, upload_id=sess["id"])["status"] == "uploading"
    assert orphan.exists()
    # 把会话弄旧 → apply 置 expired 并删目录（含孤儿）
    with db.tx() as cur:
        cur.execute("UPDATE upload_sessions SET updated_at = ? WHERE id = ?",
                    ("2020-01-01T00:00:00+00:00", sess["id"]))
    res = retention.purge_expired_uploads(db, _S, dry_run=False)
    assert res["upload_sessions_expired"] == 1 and res["removed_chunk_dirs"] == 2
    assert not cdir.exists() and not orphan.exists()
    assert repo.get_upload_session(db, tenant_id=t, user_id=u, upload_id=sess["id"])["status"] == "expired"


def test_v39_size_bytes_beyond_int32(tmp_path):
    """062 4GB 实跑修复：>2GiB 的 size_bytes 双方言可入库（PG 走 V39 BIGINT）。"""
    db = _db(tmp_path)
    assert migrations._version(db) >= 39  # noqa: SLF001
    t, u = _tenant_user(db)
    big = 5 * 1024**3
    v = repo.create_video(db, tenant_id=t, user_id=u, name="big.mkv",
                          rel_path="uploads/big.mkv", size_bytes=big,
                          probe={"duration_s": 96.0})
    assert v["size_bytes"] == big
    repo.upsert_storage_object(db, tenant_id=t, user_id=u, kind="original_video",
                               object_key="k/big", size_bytes=big, sha256="x" * 64,
                               content_type="video/x-matroska", video_id=v["id"])
    assert repo.storage_usage_bytes(db, user_id=u) == big
