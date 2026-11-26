"""041 T003：V31 必须只做加法，并保住旧 run-event 行。"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from panoptes.platform import migrations
from panoptes.platform.db import Database


EXPECTED_COLUMNS = {
    "schema_version",
    "trace_id",
    "turn_id",
    "invocation_id",
    "parent_invocation_id",
    "working_set_revision",
    "idempotency_key",
    "request_hash",
    "occurred_at",
    "caused_by_event_id",
    "producer_json",
    "origin_json",
}


def _insert_legacy(db: Database, *, event_id: str = "evt_legacy", run_id: str = "run_legacy") -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (event_id, run_id, "tenant_old", "user_old", 1, "run_accepted", None,
             '{"status":"queued"}', "2026-10-20T03:00:00Z"),
        )


def _insert_trace_row(
    db: Database,
    *,
    event_id: str,
    run_id: str,
    seq: int,
    idempotency_key: str,
    trace_id: str = "trc_v31",
    tenant_id: str = "tenant_new",
    user_id: str = "user_new",
) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
            " round_index, payload_json, created_at, schema_version, trace_id, turn_id,"
            " invocation_id, parent_invocation_id, working_set_revision, idempotency_key,"
            " request_hash, occurred_at, caused_by_event_id, producer_json, origin_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                event_id, run_id, tenant_id, user_id, seq, "planned", None, "{}", "2026-11-16T02:00:00Z",
                "panoptes.trace_event@1", trace_id, "turn_v31", "call_v31", None, 1,
                idempotency_key, "sha256:" + "0" * 64, "2026-11-16T02:00:00Z", None,
                '{"component":"test","version":"1"}',
                '{"kind":"runtime","source":"runtime","source_id":null,"source_run_id":null,'
                '"source_seq":null,"migration_id":null,"losses":[]}',
            ),
        )


def test_v31_additive_upgrade_preserves_legacy_rows_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_needs = migrations._needs  # noqa: SLF001 - 构造真实的 V31 前旧库
    with monkeypatch.context() as blocked:
        blocked.setattr(
            migrations,
            "_needs",
            lambda db, version: False if version == 31 else original_needs(db, version),
        )
        db = Database(tmp_path / "legacy.db")
    _insert_legacy(db)

    upgraded = migrations.apply(db)
    assert 31 in upgraded["applied"]
    assert migrations.apply(db)["applied"] == []

    columns = {str(dict(row)["name"]) for row in db.query("PRAGMA table_info(agent_run_events)")}
    assert EXPECTED_COLUMNS <= columns
    assert db.one("SELECT name FROM sqlite_master WHERE type='table' AND name='agent_trace_heads'")
    legacy = dict(db.one("SELECT * FROM agent_run_events WHERE event_id='evt_legacy'"))
    assert legacy["type"] == "run_accepted"
    assert legacy["payload_json"] == '{"status":"queued"}'
    assert legacy["trace_id"] is None
    assert legacy["schema_version"] is None

    indexes = {
        str(dict(row)["name"])
        for row in db.query("SELECT name FROM sqlite_master WHERE type='index'")
    }
    assert {
        "idx_trace_events_trace_seq",
        "idx_trace_events_idempotency",
        "idx_trace_events_run",
        "idx_trace_heads_owner",
    } <= indexes


def test_v31_unique_indexes_cover_new_rows_but_accept_legacy_nulls(tmp_path: Path) -> None:
    db = Database(tmp_path / "unique.db")
    _insert_legacy(db)
    _insert_legacy(db, event_id="evt_legacy_2", run_id="run_legacy_2")
    _insert_trace_row(db, event_id="evt_new_1", run_id="run_new_a", seq=1, idempotency_key="trace.same.key")

    with pytest.raises(sqlite3.IntegrityError, match="idx_trace_events_trace_seq|UNIQUE"):
        _insert_trace_row(db, event_id="evt_new_2", run_id="run_new_b", seq=1, idempotency_key="trace.other.key")
    with pytest.raises(sqlite3.IntegrityError, match="idx_trace_events_idempotency|UNIQUE"):
        _insert_trace_row(db, event_id="evt_new_3", run_id="run_new_a", seq=2, idempotency_key="trace.same.key")

    with db.tx() as cur:
        cur.execute(
            "INSERT INTO agent_trace_heads (trace_id, tenant_id, user_id, last_seq, created_at, updated_at)"
            " VALUES ('trc_v31', 'tenant_new', 'user_new', 1, 'now', 'now')"
        )
    with pytest.raises(sqlite3.IntegrityError):
        with db.tx() as cur:
            cur.execute(
                "INSERT INTO agent_trace_heads (trace_id, tenant_id, user_id, last_seq, created_at, updated_at)"
                " VALUES ('trc_v31', 'tenant_other', 'user_other', 0, 'now', 'now')"
            )


def test_v31_declares_both_dialects_and_registry_allocation() -> None:
    assert {column for _, column, _ in migrations.V31_COLUMNS} == EXPECTED_COLUMNS
    assert {"sqlite", "postgresql"} <= set(migrations.V31_TABLES)
    for statement in migrations.V31_TABLES["postgresql"]:
        assert "AUTOINCREMENT" not in statement.upper()
        assert "PRAGMA" not in statement.upper()

    registry = (Path(__file__).resolve().parents[2] / "specs/_registry/README.md").read_text(encoding="utf-8")
    assert "| **31** |" in registry
    assert "agent_trace_heads" in registry
    assert "下一个可用号：**V40**" in registry  # 062 占用 V38/V39 后顺延
