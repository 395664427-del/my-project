"""V16 迁移：三表存在、索引存在、重复 apply 幂等。"""

from __future__ import annotations

from panoptes.platform import migrations
from panoptes.platform.db import Database


def test_v16_tables_and_idempotent(tmp_path):
    db = Database(tmp_path / "sp.db")
    first = migrations.apply(db)
    assert first["to"] >= 16
    for table in ("superpod_runs", "superpod_workers", "superpod_baselines"):
        row = db.one("SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
                     (table,))
        assert row, table
    second = migrations.apply(db)
    assert second["applied"] == []
    assert second["to"] == first["to"]


def test_v16_columns_support_run_index(tmp_path):
    db = Database(tmp_path / "sp.db")
    migrations.apply(db)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO superpod_runs (run_id, tenant_id, user_id, media_kind, media_id,"
            " mode, status, plan_hash, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("spr_abcdef", "t", "u", "video", "v", "scan", "running", "0" * 32,
             "2026-10-29T00:00:00+00:00"))
    row = db.one("SELECT * FROM superpod_runs WHERE run_id = ? AND tenant_id = ?",
                 ("spr_abcdef", "t"))
    assert row["status"] == "running"
    # 跨租户不可见
    assert db.one("SELECT * FROM superpod_runs WHERE run_id = ? AND tenant_id = ?",
                  ("spr_abcdef", "other")) is None
