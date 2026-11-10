"""F0：V25 迁移——唯一时基与空间断言表 + CHECK 约束。"""

from __future__ import annotations

import sqlite3

import pytest

from panoptes.platform import migrations
from panoptes.platform.db import Database


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "v25.db")


def _tables(db: Database) -> set[str]:
    with db.tx() as cur:
        rows = cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    return {str(row[0]) for row in rows}


def test_v25_tables_exist(db: Database) -> None:
    assert {"timebases", "spatial_assertions"} <= _tables(db)
    assert migrations._version(db) >= 25  # noqa: SLF001


def test_timebase_requires_positive_fps_and_frames(db: Database) -> None:
    with db.tx() as cur, pytest.raises(sqlite3.IntegrityError):
        cur.execute(
            "INSERT INTO timebases (timebase_id, tenant_id, user_id, video_id, content_hash,"
            " timebase_version, n_frames, fps_num, fps_den, created_at)"
            " VALUES ('tb1','t','u','v','h','v1', 0, 25, 1, 'now')")


def test_timebase_unique_per_owner_video_version(db: Database) -> None:
    row = ("tb1", "t", "u", "v", "h", "v1", 100, 25, 1, "now")
    sql = ("INSERT INTO timebases (timebase_id, tenant_id, user_id, video_id, content_hash,"
           " timebase_version, n_frames, fps_num, fps_den, created_at)"
           " VALUES (?,?,?,?,?,?,?,?,?,?)")
    with db.tx() as cur:
        cur.execute(sql, row)
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as cur:
            cur.execute(sql, ("tb2",) + row[1:])


def test_spatial_requires_srid_and_valid_span(db: Database) -> None:
    base = ("SELECT 1",)
    del base
    insert = ("INSERT INTO spatial_assertions (assertion_id, tenant_id, user_id, video_id,"
              " t_start_us, t_end_us, srid, source, created_at) VALUES (?,?,?,?,?,?,?,?,?)")
    with db.tx() as cur:
        cur.execute(insert, ("a1", "t", "u", "v", 0, 1_000_000, 4326, "telemetry", "now"))
    with pytest.raises(sqlite3.IntegrityError):  # srid=0
        with db.tx() as cur:
            cur.execute(insert, ("a2", "t", "u", "v", 0, 1_000_000, 0, "telemetry", "now"))
    with pytest.raises(sqlite3.IntegrityError):  # end < start
        with db.tx() as cur:
            cur.execute(insert, ("a3", "t", "u", "v", 2_000_000, 1_000_000, 4326,
                                 "telemetry", "now"))
    with pytest.raises(sqlite3.IntegrityError):  # source 越界
        with db.tx() as cur:
            cur.execute(insert, ("a4", "t", "u", "v", 0, 1, 4326, "vlm_guess", "now"))


def test_spatial_accuracy_must_be_non_negative(db: Database) -> None:
    insert = ("INSERT INTO spatial_assertions (assertion_id, tenant_id, user_id, video_id,"
              " t_start_us, t_end_us, srid, accuracy_m, source, created_at)"
              " VALUES (?,?,?,?,?,?,?,?,?,?)")
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as cur:
            cur.execute(insert, ("a5", "t", "u", "v", 0, 1, 4326, -1.0, "manual", "now"))
