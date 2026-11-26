"""041 T010：至少 100 次的幂等、并发与提交点回滚故障注入。"""
from __future__ import annotations

import copy
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

VALID = Path(__file__).resolve().parents[2] / "specs/041-run-trace-single-source/contracts/examples/valid"


def _planned() -> dict:
    event = json.loads((VALID / "001-planned.json").read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(db, tenant_id="tenant_demo", user_id="user_demo", event=event)


def _seqs(db: Database) -> list[int]:
    return [
        int(dict(row)["seq"])
        for row in db.query("SELECT seq FROM agent_run_events WHERE trace_id='trc_demo_001' ORDER BY seq")
    ]


def test_100_concurrent_same_key_retries_return_one_event(tmp_path: Path) -> None:
    db = Database(tmp_path / "retry100.db")
    command = _planned()
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: _append(db, copy.deepcopy(command)), range(100)))
    assert {item["event_id"] for item in results} == {results[0]["event_id"]}
    assert {item["seq"] for item in results} == {1}
    assert _seqs(db) == [1]
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 1


def test_100_same_key_different_bodies_conflict_without_seq_consumption(tmp_path: Path) -> None:
    db = Database(tmp_path / "conflict100.db")
    _append(db, _planned())

    def conflict(index: int) -> str:
        command = _planned()
        command["payload"]["requested_args"]["frame_count"] = index + 13
        command["payload"]["requested_args_hash"] = run_events.canonical_hash(
            command["payload"]["requested_args"],
        )
        try:
            _append(db, command)
        except run_events.TraceEventError as exc:
            return exc.code
        return "accepted"

    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes = list(pool.map(conflict, range(100)))
    assert outcomes == ["idempotency_conflict"] * 100
    assert _seqs(db) == [1]


def test_100_concurrent_appends_and_100_invalid_causes_leave_contiguous_seq(tmp_path: Path) -> None:
    db = Database(tmp_path / "append100.db")
    commands = []
    for index in range(100):
        command = _planned()
        command["invocation_id"] = f"call_bulk_{index}"
        command["idempotency_key"] = f"demo.bulk.planned.{index}"
        commands.append(command)
    with ThreadPoolExecutor(max_workers=20) as pool:
        appended = list(pool.map(lambda command: _append(db, command), commands))
    assert sorted(item["seq"] for item in appended) == list(range(1, 101))

    invalid = json.loads((VALID / "003-observed.json").read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        invalid.pop(key, None)
    invalid["caused_by_event_id"] = "evt_nonexistent"
    invalid["payload"]["executed_event_id"] = "evt_nonexistent"

    def reject(_: int) -> str:
        try:
            _append(db, copy.deepcopy(invalid))
        except run_events.TraceEventError as exc:
            return exc.code
        return "accepted"

    with ThreadPoolExecutor(max_workers=20) as pool:
        outcomes = list(pool.map(reject, range(100)))
    assert outcomes == ["invalid_trace_causation"] * 100
    assert _seqs(db) == list(range(1, 101))
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 100


def test_head_update_failure_rolls_back_insert_and_does_not_consume_seq(tmp_path: Path) -> None:
    db = Database(tmp_path / "rollback.db")
    _append(db, _planned())
    with db.tx() as cur:
        cur.execute(
            "CREATE TRIGGER fail_trace_head_update BEFORE UPDATE ON agent_trace_heads"
            " BEGIN SELECT RAISE(ABORT, 'injected_head_failure'); END",
        )
    second = _planned()
    second["invocation_id"] = "call_second"
    second["idempotency_key"] = "demo.second.planned"
    with pytest.raises(sqlite3.IntegrityError, match="injected_head_failure"):
        _append(db, second)
    assert _seqs(db) == [1]
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 1

    with db.tx() as cur:
        cur.execute("DROP TRIGGER fail_trace_head_update")
    third = _planned()
    third["invocation_id"] = "call_third"
    third["idempotency_key"] = "demo.third.planned"
    assert _append(db, third)["seq"] == 2
    assert _seqs(db) == [1, 2]
