"""043 T012：V30 只增迁移、逐版本补跑与旧数据只读兼容。"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from panoptes.platform import migrations
from panoptes.platform.db import Database

SESSION_COLUMNS = {
    "session_schema_version",
    "parent_investigation_id",
    "root_investigation_id",
    "trace_ref_json",
    "working_set_revision",
}
OBSERVATION_COLUMNS = {
    "tool_invocation_id",
    "timebase_id",
    "semantic_status",
    "validity_json",
}
CLAIM_COLUMNS = {
    "claim_key",
    "as_of",
    "supersedes_json",
    "lifecycle_state",
    "claim_type",
    "evidence_policy_json",
    "body_eligible",
}
V30_TABLES = {
    "investigation_working_sets",
    "investigation_evidence_edges",
    "investigation_coverage_observations",
    "investigation_delivery_items",
}


def _apply_only(db: Database, version: int) -> dict:
    original = migrations._needs  # noqa: SLF001 - 逐版本补跑是迁移公开语义的一部分

    def needs(inner: Database, candidate: int) -> bool:
        return candidate == version and original(inner, candidate)

    # apply() 在模块内读取 _needs；测试期间只开放一个版本，其他版本不动。
    with patch.object(migrations, "_needs", side_effect=needs):
        return migrations.apply(db)


def _legacy_db(path: Path) -> Database:
    original_needs = migrations._needs  # noqa: SLF001

    def needs(db: Database, version: int) -> bool:
        return False if version in {30, 31} else original_needs(db, version)

    with patch.object(migrations, "_needs", side_effect=needs):
        return Database(path)


def _insert_legacy(db: Database) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id,"
            " role_id, status, preset, question_zh, question_en, state_version, job_id,"
            " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "inv_legacy", "tenant_old", "user_old", "v_legacy", "investigator",
                "answered", "standard", "旧问题", "Legacy question", 3, "job_legacy",
                "2026-11-01T00:00:00Z", "2026-11-01T00:00:00Z",
            ),
        )
        cur.execute(
            "INSERT INTO observations (observation_id, tenant_id, user_id, run_id, task_id,"
            " video_id, source_type, source_id, t_start, t_end, modality, content_json,"
            " method_json, confidence_json, evidence_ref_json, region_json, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "obs_legacy", "tenant_old", "user_old", "run_legacy", "task_legacy",
                "v_legacy", "visual", "source_legacy", 1.0, 2.0, "visual", '{"safe":true}',
                "{}", "{}", "{}", "{}", "2026-11-01T00:00:00Z",
            ),
        )
        cur.execute(
            "INSERT INTO investigation_findings (finding_id, investigation_id, tenant_id,"
            " user_id, status, kind, t_start, t_end, statement_zh, statement_en, evidence_json,"
            " review_json, revision, deleted_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "fnd_legacy", "inv_legacy", "tenant_old", "user_old", "suspected", "conclusion",
                1.0, 2.0, "旧结论", "Legacy claim", '[{"kind":"observation","id":"obs_legacy"}]',
                "{}", 4, None, "2026-11-01T00:00:00Z",
            ),
        )
        cur.execute(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (
                "evt_legacy", "run_legacy", "tenant_old", "user_old", 1, "run_accepted", None,
                '{"status":"queued"}', "2026-11-01T00:00:00Z",
            ),
        )


def _columns(db: Database, table: str) -> set[str]:
    return {str(dict(row)["name"]) for row in db.query(f"PRAGMA table_info({table})")}


def _insert_working_set(
    db: Database,
    *,
    revision: int,
    status: str,
    token: str,
    tenant: str = "tenant_old",
    user: str = "user_old",
) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_working_sets (working_set_id, investigation_id, tenant_id,"
            " user_id, revision, parent_revision, as_of, trace_cursor_json, state_json, state_hash,"
            " status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"wrk_{token}", "inv_legacy", tenant, user, revision, revision - 1,
                "2026-11-16T00:00:00Z", "{}", "{}", "a" * 64, status, "2026-11-16T00:00:00Z",
            ),
        )


def _insert_finding(db: Database, *, finding_id: str, claim_key: str, tenant: str = "tenant_old") -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_findings (finding_id, investigation_id, tenant_id, user_id,"
            " status, kind, claim_key, revision, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (finding_id, "inv_legacy", tenant, "user_old", "suspected", "conclusion", claim_key, 1,
             "2026-11-16T00:00:00Z"),
        )


def test_v30_is_additive_idempotent_and_does_not_create_trace_storage(tmp_path: Path) -> None:
    db = _legacy_db(tmp_path / "legacy-v30.db")
    _insert_legacy(db)

    result = _apply_only(db, 30)
    assert result["applied"] == [30]
    assert _apply_only(db, 30)["applied"] == []

    assert SESSION_COLUMNS <= _columns(db, "investigations")
    assert OBSERVATION_COLUMNS <= _columns(db, "observations")
    assert CLAIM_COLUMNS <= _columns(db, "investigation_findings")
    for table in V30_TABLES:
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
    # V30 单独补跑不得偷建 041 的 Trace 头或为旧事件补 envelope。
    assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='agent_trace_heads'") is None
    assert "trace_id" not in _columns(db, "agent_run_events")

    session = dict(db.one("SELECT * FROM investigations WHERE investigation_id='inv_legacy'"))
    assert session["state_version"] == 3
    assert session["root_investigation_id"] is None  # 旧行不原地回填；读取投影才自指
    assert session["trace_ref_json"] == "{}"
    assert session["working_set_revision"] == 0
    observation = dict(db.one("SELECT * FROM observations WHERE observation_id='obs_legacy'"))
    assert observation["content_json"] == '{"safe":true}'
    assert observation["tool_invocation_id"] is None
    assert observation["timebase_id"] is None
    assert observation["validity_json"] is None
    claim = dict(db.one("SELECT * FROM investigation_findings WHERE finding_id='fnd_legacy'"))
    assert claim["claim_key"] == ""
    assert claim["revision"] == 4
    assert claim["supersedes_json"] == "[]"
    assert claim["lifecycle_state"] == "active"
    assert claim["body_eligible"] == 0
    legacy_event = dict(db.one("SELECT * FROM agent_run_events WHERE event_id='evt_legacy'"))
    assert legacy_event["payload_json"] == '{"status":"queued"}'


def test_v30_and_v31_backfill_compatibly_in_either_order(tmp_path: Path) -> None:
    for order in ((30, 31), (31, 30)):
        db = _legacy_db(tmp_path / f"order-{order[0]}-{order[1]}.db")
        _insert_legacy(db)
        assert _apply_only(db, order[0])["applied"] == [order[0]]
        assert _apply_only(db, order[1])["applied"] == [order[1]]
        assert migrations.apply(db)["applied"] == []
        assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='agent_trace_heads'")
        for table in V30_TABLES:
            assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,))
        assert dict(db.one("SELECT * FROM investigations WHERE investigation_id='inv_legacy'"))["state_version"] == 3


def test_v30_single_current_revision_and_claim_uniqueness_are_enforced_offline(tmp_path: Path) -> None:
    db = _legacy_db(tmp_path / "constraints.db")
    _insert_legacy(db)
    _apply_only(db, 30)
    _insert_working_set(db, revision=1, status="current", token="one")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_working_set(db, revision=1, status="superseded", token="duplicate-revision")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_working_set(
            db, revision=1, status="superseded", token="cross-owner-duplicate",
            tenant="tenant_other", user="user_other",
        )
    with pytest.raises(sqlite3.IntegrityError):
        _insert_working_set(db, revision=2, status="current", token="second-current")

    # 代码回滚/重放只停止新投影，不删除旧快照；重新执行迁移也不改历史。
    with db.tx() as cur:
        cur.execute(
            "UPDATE investigation_working_sets SET status='superseded'"
            " WHERE working_set_id='wrk_one' AND tenant_id='tenant_old' AND user_id='user_old'"
        )
    _insert_working_set(db, revision=2, status="current", token="two")
    before = [dict(row) for row in db.query("SELECT * FROM investigation_working_sets ORDER BY revision")]
    assert _apply_only(db, 30)["applied"] == []
    after = [dict(row) for row in db.query("SELECT * FROM investigation_working_sets ORDER BY revision")]
    assert after == before

    # 旧 claim_key='' 可重复且只读；新 Claim 序列按 owner+session+key+revision 唯一。
    _insert_finding(db, finding_id="fnd_legacy_two", claim_key="")
    _insert_finding(db, finding_id="fnd_new_one", claim_key="claim-shared")
    with pytest.raises(sqlite3.IntegrityError):
        _insert_finding(db, finding_id="fnd_new_duplicate", claim_key="claim-shared")
    _insert_finding(db, finding_id="fnd_other_tenant", claim_key="claim-shared", tenant="tenant_other")


def test_v30_postgresql_ddl_is_statically_synonymous() -> None:
    assert {"sqlite", "postgresql"} <= set(migrations.V30_TABLES)
    for statement in migrations.V30_TABLES["postgresql"]:
        assert "AUTOINCREMENT" not in statement.upper()
        assert "PRAGMA" not in statement.upper()
        assert "agent_trace_heads" not in statement
        assert "agent_run_events" not in statement
    sqlite_ddl = "\n".join(migrations.V30_TABLES["sqlite"])
    pg_ddl = "\n".join(migrations.V30_TABLES["postgresql"])
    assert sqlite_ddl == pg_ddl
    assert any("WHERE claim_key <> ''" in statement for statement in migrations.V30_INDEXES)
    assert any("WHERE status = 'current'" in statement for statement in migrations.V30_INDEXES)


def test_v30_postgresql_live_is_unmeasured() -> None:
    pytest.skip("PostgreSQL 静态 DDL 已检查；真实 PG 迁移/约束本轮明确 unmeasured")
