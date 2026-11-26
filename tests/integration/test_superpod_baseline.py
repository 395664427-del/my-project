"""US6 基线对比：写入 superpod_baselines、按 run 读取、缺基线时给具体缺口。"""

from __future__ import annotations

from panoptes.platform import migrations
from panoptes.platform import superpod as superpod_index
from panoptes.platform.db import Database


def test_baseline_roundtrip(tmp_path):
    db = Database(tmp_path / "sp.db")
    migrations.apply(db)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO superpod_runs (run_id, tenant_id, user_id, media_kind, media_id,"
            " mode, status, plan_hash, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            ("spr_abcdef", "t", "u", "video", "v", "scan", "succeeded", "a" * 32,
             "2026-10-29T00:00:00+00:00"))
    metrics = {"recall_at_k": None, "wall_s": 12.0, "calls": 0,
               "note_zh": "未标注：recall 为 null"}
    record = superpod_index.record_baseline(db, run_id="spr_abcdef",
                                            baseline_kind="serial_012", metrics=metrics)
    assert record["comparison_id"].startswith("cmp_")
    rows = superpod_index.list_baselines(db, "spr_abcdef")
    assert len(rows) == 1
    assert rows[0]["metrics"]["recall_at_k"] is None
    assert rows[0]["baseline_kind"] == "serial_012"


def test_missing_baseline_is_empty_list(tmp_path):
    db = Database(tmp_path / "sp.db")
    migrations.apply(db)
    assert superpod_index.list_baselines(db, "spr_missing") == []
