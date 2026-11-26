"""双数据库方言：占位符、冲突更新、事务、迁移版本。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform import repo  # noqa: E402

pytestmark = pytest.mark.unit


def test_sqlite_migrations_and_placeholders(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    assert db.dialect == "sqlite"
    assert db.schema["to"] >= 2
    tenant = repo.create_tenant(db, "甲")
    user = repo.create_user(db, tenant_id=tenant["id"], username="u1", password="Passw0rd-123")
    assert repo.get_user_by_username(db, "u1")["id"] == user["id"]
    # 冲突更新（settings 的 ON CONFLICT）
    repo.put_settings(db, {"k": 1})
    repo.put_settings(db, {"k": 2})
    assert repo.get_settings_map(db)["k"] == 2


def test_sqlite_tx_rolls_back(tmp_path: Path):
    db = Database(tmp_path / "t.db")
    tenant = repo.create_tenant(db, "甲")
    with pytest.raises(RuntimeError):
        with db.tx() as cur:
            cur.execute("INSERT INTO audit (id, ts, action) VALUES (?,?,?)",
                        ("a_x", "now", "test"))
            raise RuntimeError("boom")
    assert db.one("SELECT 1 AS x FROM audit WHERE id = 'a_x'") is None
    assert repo.get_tenant(db, tenant["id"])


def test_pg_statement_split_keeps_ddl_after_comments():
    from panoptes.platform.migrations import _pg_schema, _split_statements

    stmts = _split_statements(_pg_schema())
    joined = "\n".join(stmts)
    # 前置中文注释不能让建表语句被整块丢掉（model_profiles 曾被漏建）。
    assert "CREATE TABLE IF NOT EXISTS model_profiles" in joined
    assert "CREATE TABLE IF NOT EXISTS model_configs" in joined
    assert "CREATE INDEX IF NOT EXISTS idx_mp_owner" in joined
    assert all(not s.lstrip().startswith("--") for s in stmts)
    assert "PRAGMA" not in joined
    assert "AUTOINCREMENT" not in joined


def test_pg_dialect_placeholder_translation_when_configured():
    url = os.environ.get("PANOPTES_TEST_PG_URL", "")
    if not url:
        pytest.skip("PANOPTES_TEST_PG_URL 未设置")
    db = Database(url)
    assert db.dialect == "postgresql"
    assert db.schema["to"] >= 2
    tenant = repo.create_tenant(db, "pg 测试")
    assert repo.get_tenant(db, tenant["id"])["name"] == "pg 测试"
    repo.put_settings(db, {"pg_case": 1})
    repo.put_settings(db, {"pg_case": 2})
    assert repo.get_settings_map(db)["pg_case"] == 2
