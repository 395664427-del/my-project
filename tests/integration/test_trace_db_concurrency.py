"""041 T019：SQLite 真并发/回滚与 PostgreSQL 明确未实测边界。"""
from __future__ import annotations

import inspect
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform import migrations
from panoptes.platform.db import Database

VALID = Path(__file__).resolve().parents[2] / "specs/041-run-trace-single-source/contracts/examples/valid"


def _planned(index: int = 0) -> dict:
    event = json.loads((VALID / "001-planned.json").read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    event["invocation_id"] = f"call_db_{index}"
    event["idempotency_key"] = f"demo.db.planned.{index}"
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(db, tenant_id="tenant_demo", user_id="user_demo", event=event)


def test_first_head_insert_failure_rolls_back_event_and_allows_clean_retry(tmp_path: Path) -> None:
    db = Database(tmp_path / "insert-rollback.db")
    with db.tx() as cur:
        cur.execute(
            "CREATE TRIGGER fail_trace_head_insert BEFORE INSERT ON agent_trace_heads"
            " BEGIN SELECT RAISE(ABORT, 'injected_head_insert'); END",
        )
    with pytest.raises(sqlite3.IntegrityError, match="injected_head_insert"):
        _append(db, _planned())
    assert db.query("SELECT * FROM agent_run_events") == []
    assert db.query("SELECT * FROM agent_trace_heads") == []
    with db.tx() as cur:
        cur.execute("DROP TRIGGER fail_trace_head_insert")
    assert _append(db, _planned())["seq"] == 1
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 1


def test_sqlite_concurrent_writers_keep_head_event_and_unique_indexes_consistent(tmp_path: Path) -> None:
    db = Database(tmp_path / "sqlite-concurrency.db")
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(lambda index: _append(db, _planned(index)), range(64)))
    assert len({item["event_id"] for item in results}) == 64
    rows = [dict(row) for row in db.query(
        "SELECT event_id, seq, trace_id, tenant_id, user_id FROM agent_run_events ORDER BY seq",
    )]
    assert [int(row["seq"]) for row in rows] == list(range(1, 65))
    head = dict(db.one("SELECT * FROM agent_trace_heads WHERE trace_id='trc_demo_001'"))
    assert int(head["last_seq"]) == 64
    indexes = {
        str(dict(row)["name"])
        for row in db.query("SELECT name FROM sqlite_master WHERE type='index'")
    }
    assert {"idx_trace_events_trace_seq", "idx_trace_events_idempotency"} <= indexes
    # reader 的权威顺序来自 ORDER BY seq，而不是线程完成顺序。
    assert [item["seq"] for item in run_events.read_trace(
        db, "tenant_demo", "user_demo", "trc_demo_001",
    )] == list(range(1, 65))


def test_postgresql_lock_and_ddl_are_statically_scoped_without_claiming_live_validation() -> None:
    for statement in migrations.V31_TABLES["postgresql"]:
        assert "AUTOINCREMENT" not in statement.upper()
        assert "PRAGMA" not in statement.upper()
    source = inspect.getsource(run_events.append_trace_event)
    assert "pg_advisory_xact_lock" in source
    assert "FOR UPDATE" in source
    assert "MAX(seq)" not in source


def test_postgresql_live_is_explicitly_unmeasured() -> None:
    pytest.skip("未读取 PG URL/凭证且禁止真实 PG：本轮 live PostgreSQL 并发与迁移未实测")
