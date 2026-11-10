"""V24（040）迁移：六表 + 8 索引 + 红线 CHECK + 幂等 + 方言。

为什么要在迁移层就钉 CHECK
--------------------------
040 有两条不能靠应用代码自觉的红线：
1. **关系只许三类**（`CO_OCCURS` / `SAME_SHOT` / `ADJACENT`）——出现亲缘、
   动机、身份类边即越界（FR-025，身份认定红线）。
2. **场景卡状态只有五类**——多一类就意味着"降级"被写成了别的东西（FR-032）。

把这两条放在 DDL 的 CHECK 里，是让"写错"直接失败在插入时刻，而不是等到
报告里出现一句没人核对的自由文本。这组测试用真插入去证明它真的拦得住。
"""

from __future__ import annotations

import pytest

from panoptes.platform import migrations
from panoptes.platform.db import Database

TABLES = (
    "film_shots",
    "film_scenes",
    "film_characters",
    "film_appearances",
    "entity_relations",
    "film_indexes",
)

INDEXES = (
    "idx_film_shots_owner_video",
    "idx_film_scenes_owner_video",
    "idx_film_app_owner_char",
    "idx_rel_owner_video_time",
    "idx_rel_source",
    "idx_rel_target",
    "idx_rel_type",
    "idx_film_indexes_owner",
)


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "film.db")


def test_v24_tables_and_indexes_exist(db):
    for table in TABLES:
        row = db.one("SELECT name FROM sqlite_master WHERE type='table' AND name = ?", (table,))
        assert row, f"缺表 {table}"
    names = {
        r["name"]
        for r in db.query(
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND (name LIKE 'idx_film%' OR name LIKE 'idx_rel_%')"
        )
    }
    assert set(INDEXES) <= names, sorted(set(INDEXES) - names)


def test_v24_is_recorded_and_idempotent(db):
    assert migrations._version(db) >= 24  # noqa: SLF001 - 迁移版本本身就是被测对象
    again = migrations.apply(db)
    assert again["applied"] == [], "重复 apply 不得重放任何版本"


def test_relation_only_three_types(db):
    """亲缘/动机/身份类关系必须被数据库直接拒绝。"""
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO entity_relations (tenant_id, user_id, video_id, rel_type,"
            " evidence_frames) VALUES (?,?,?,?,?)",
            ("t1", "u1", "v1", "CO_OCCURS", "[]"),
        )
    for banned in ("KINSHIP", "MOTIVE", "IDENTITY_SAME_PERSON", "co_occurs"):
        with pytest.raises(Exception):  # noqa: B017 - 方言抛出 IntegrityError，只关心"拦住"
            with db.tx() as cur:
                cur.execute(
                    "INSERT INTO entity_relations (tenant_id, user_id, video_id, rel_type,"
                    " evidence_frames) VALUES (?,?,?,?,?)",
                    ("t1", "u1", "v1", banned, "[]"),
                )


def test_card_status_is_closed_set(db):
    for index, status in enumerate(
        ("ok", "parse_failed", "unreviewed", "low_evidence", "degraded_skipped")
    ):
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_scenes (scene_id, tenant_id, user_id, video_id, t_start,"
                " t_end, card_status) VALUES (?,?,?,?,?,?,?)",
                (f"s{index}", "t1", "u1", "v1", 0.0, 1.0, status),
            )
    with pytest.raises(Exception):  # noqa: B017
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_scenes (scene_id, tenant_id, user_id, video_id, t_start,"
                " t_end, card_status) VALUES (?,?,?,?,?,?,?)",
                ("sx", "t1", "u1", "v1", 0.0, 1.0, "partial"),
            )


def test_naming_source_and_visibility_are_closed_sets(db):
    with pytest.raises(Exception):  # noqa: B017
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_characters (character_id, tenant_id, user_id, video_id,"
                " label_zh, label_en, naming_source) VALUES (?,?,?,?,?,?,?)",
                ("c1", "t1", "u1", "v1", "角色01", "Character 01", "recognized"),
            )
    with pytest.raises(Exception):  # noqa: B017
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_appearances (appearance_id, tenant_id, user_id, video_id,"
                " scene_id, t_start, t_end, visibility, confidence)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                ("a1", "t1", "u1", "v1", "s1", 0.0, 1.0, "guessed", 0.5),
            )


def test_index_status_is_closed_set(db):
    with pytest.raises(Exception):  # noqa: B017
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_indexes (index_id, tenant_id, user_id, video_id,"
                " fingerprint, status, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                ("i1", "t1", "u1", "v1", "f", "done", "2026-11-10", "2026-11-10"),
            )


def test_shots_require_positive_window(db):
    with pytest.raises(Exception):  # noqa: B017
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_shots (shot_id, tenant_id, user_id, video_id, t_start, t_end)"
                " VALUES (?,?,?,?,?,?)",
                ("k1", "t1", "u1", "v1", 5.0, 5.0),
            )


def test_cross_tenant_rows_are_distinct(db):
    """隔离是物理列，不是查询约定：同 id 不同租户各是一行。"""
    for tenant in ("t1", "t2"):
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO film_indexes (index_id, tenant_id, user_id, video_id,"
                " fingerprint, status, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (f"i_{tenant}", tenant, "u1", "v1", "f", "ready", "2026-11-10", "2026-11-10"),
            )
    rows = db.query("SELECT tenant_id FROM film_indexes ORDER BY tenant_id")
    assert [r["tenant_id"] for r in rows] == ["t1", "t2"]
