"""V13 迁移：分段 / 记忆摘要 / 负记忆表与 `index_records.segment_id`。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from panoptes.platform.db import Database


def _columns(db: Database, table: str) -> set[str]:
    rows = db.query(f"PRAGMA table_info({table})")
    return {str(dict(row)["name"]) for row in rows}


def test_v13_tables_and_column_exist(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    version = db.one("SELECT MAX(version) AS v FROM schema_meta")
    assert int(dict(version)["v"]) >= 13
    for table in ("temporal_segments", "memory_summaries", "negative_findings"):
        assert _columns(db, table), f"缺少表 {table}"
    assert "segment_id" in _columns(db, "index_records")


def test_segment_check_constraint_rejects_inverted_range(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO temporal_segments (segment_id, tenant_id, user_id, video_id,"
                " level, t_start, t_end, method, version, created_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?)",
                ("seg_x", "t1", "u1", "v1", "segment", 9.0, 1.0, "m", "v", "now"),
            )


def test_memory_summary_requires_bilingual_content(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO memory_summaries (summary_id, tenant_id, user_id, kind,"
                " content_zh, content_en, version, created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                ("mem_x", "t1", "u1", "working", "只有中文", "", "v", "now"),
            )
