"""030 T014/T061/T103：V21 迁移的方言键与可重复 apply。

这里不伪造 PostgreSQL 通过：没有 psycopg 或没有 `PANOPTES_TEST_PG_URL` 时，
真实 PG 实测明确 skip；SQLite 走真实文件库。DDL 同构性用静态检查补一层。
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from panoptes.platform import migrations
from panoptes.platform.db import Database

PG_URL_ENV = "PANOPTES_TEST_PG_URL"

V21_EXPECTED_TABLES = {
    "playbook_versions",
    "playbook_live",
    "playbook_harness_jobs",
    "playbook_datasets",
    "playbook_dataset_samples",
    "playbook_eval_runs",
    "playbook_eval_samples",
    "playbook_audit",
}

RECIPE_RUNS_COLUMNS = {
    "flow_id",
    "flow_version",
    "ir_hash",
    "claim_ceiling",
    "deviations_json",
    "face",
    "eval_run_id",
}


def _table_names(db: Database) -> set[str]:
    rows = db.query(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ) if db.dialect == "sqlite" else db.query(
        "SELECT table_name AS name FROM information_schema.tables"
    )
    return {str(dict(row).get("name")) for row in rows}


def _columns(db: Database, table: str) -> set[str]:
    rows = db.query(f"PRAGMA table_info({table})")
    return {str(dict(row).get("name")) for row in rows}


# ---------------------------------------------------------------------------
# T103：方言键必须是 Database.dialect 的真实取值 "postgresql"
# ---------------------------------------------------------------------------


def test_v20_and_v21_declare_the_dialect_keys_that_database_uses():
    # `Database.dialect` 对 postgres:// / postgresql:// 都返回 "postgresql"。
    assert Database("postgresql://u:p@127.0.0.1:1/none", migrate=False).dialect == "postgresql"
    assert Database("postgres://u:p@127.0.0.1:1/none", migrate=False).dialect == "postgresql"

    for name, tables in (("V20_TABLES", migrations.V20_TABLES),
                         ("V21_TABLES", migrations.V21_TABLES)):
        assert {"sqlite", "postgresql"} <= set(tables), f"{name} 缺方言键：{set(tables)}"
        assert "postgres" not in tables, f"{name} 仍有错误的 'postgres' 键（T103 回归）"
        assert tables["sqlite"], f"{name}['sqlite'] 不能为空"
        assert tables["postgresql"], f"{name}['postgresql'] 不能为空"


def test_v21_declares_every_table_for_both_dialects():
    for dialect in ("sqlite", "postgresql"):
        ddl = "\n".join(migrations.V21_TABLES[dialect])
        missing = sorted(table for table in V21_EXPECTED_TABLES if table not in ddl)
        assert not missing, f"{dialect} 缺少表：{missing}"


def test_v21_postgresql_ddl_has_no_sqlite_only_syntax():
    for stmt in migrations.V21_TABLES["postgresql"]:
        upper = stmt.upper()
        assert "AUTOINCREMENT" not in upper
        assert "PRAGMA" not in upper
    # 同构：两侧语句逐条相同（data-model §4.1 的取舍）。
    assert migrations.V21_TABLES["postgresql"] == migrations.V21_TABLES["sqlite"]


# ---------------------------------------------------------------------------
# T014/T061：SQLite 真实建表 + 幂等
# ---------------------------------------------------------------------------


@pytest.fixture()
def fresh_db(tmp_path: Path) -> Database:
    # migrate=False：先拿一个未迁移的库，再由测试显式 apply，验证 applied 列表。
    return Database(tmp_path / "playbook.db", migrate=False)


def test_sqlite_apply_creates_v21_tables_columns_and_indexes(fresh_db: Database):
    info = migrations.apply(fresh_db)
    assert info["dialect"] == "sqlite"
    assert 21 in info["applied"]
    assert info["to"] >= 21

    tables = _table_names(fresh_db)
    assert V21_EXPECTED_TABLES <= tables

    columns = _columns(fresh_db, "recipe_runs")
    assert RECIPE_RUNS_COLUMNS <= columns

    indexes = {
        str(dict(row).get("name"))
        for row in fresh_db.query(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
            " AND (name LIKE 'idx_playbook%' OR name LIKE 'idx_recipe_runs%')"
        )
    }
    assert {
        "idx_playbook_versions_flow",
        "idx_playbook_versions_hash",
        "idx_playbook_versions_created",
        "idx_recipe_runs_flow",
        "idx_recipe_runs_eval",
        "idx_playbook_audit_flow",
    } <= indexes


def test_sqlite_apply_is_idempotent(fresh_db: Database):
    first = migrations.apply(fresh_db)
    assert 21 in first["applied"]
    second = migrations.apply(fresh_db)
    assert second["applied"] == []
    assert second["to"] == first["to"]
    # 版本记录只写一次。
    rows = fresh_db.query("SELECT version FROM schema_meta ORDER BY version")
    versions = [int(dict(row)["version"]) for row in rows]
    assert versions.count(21) == 1


def test_v21_columns_match_data_model():
    assert [column for _, column, _ in migrations.V21_COLUMNS] == [
        "flow_id",
        "flow_version",
        "ir_hash",
        "claim_ceiling",
        "deviations_json",
        "face",
        "eval_run_id",
    ]
    assert {table for table, _, _ in migrations.V21_COLUMNS} == {"recipe_runs"}


def test_playbook_unique_constraints_hold(fresh_db: Database):
    migrations.apply(fresh_db)
    with fresh_db.tx() as cur:
        cur.execute(
            "INSERT INTO playbook_versions (id, tenant_id, flow_id, version, pack_id,"
            " semantic_hash, ir_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
            ("pbr_1", "t1", "demo.flow", "1.0.0", "demo_pack", "h1", "{}", "now"),
        )
    with pytest.raises(sqlite3.IntegrityError):  # UNIQUE (tenant_id, flow_id, version)
        with fresh_db.tx() as cur:
            cur.execute(
                "INSERT INTO playbook_versions (id, tenant_id, flow_id, version, pack_id,"
                " semantic_hash, ir_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                ("pbr_2", "t1", "demo.flow", "1.0.0", "demo_pack", "h2", "{}", "now"),
            )


# ---------------------------------------------------------------------------
# PostgreSQL：有驱动 + 显式 URL 才真跑；否则 skip（不得伪造通过）
# ---------------------------------------------------------------------------


def test_postgresql_v21_applies_when_driver_and_url_available():
    try:
        import psycopg  # noqa: F401
    except ImportError:  # pragma: no cover - 环境相关
        pytest.skip("psycopg 未安装：跳过 PostgreSQL 迁移实测（不伪造通过）")
    url = os.environ.get(PG_URL_ENV, "")
    if not url:
        pytest.skip(f"{PG_URL_ENV} 未设置：跳过 PostgreSQL 迁移实测（不伪造通过）")

    db = Database(url, migrate=False)
    assert db.dialect == "postgresql"
    info = migrations.apply(db)
    assert info["dialect"] == "postgresql"
    assert info["to"] >= 21
    again = migrations.apply(db)
    assert 21 not in again["applied"]
