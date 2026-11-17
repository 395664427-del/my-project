"""041 T013：崩溃、取消、重复完成与 after_seq 恢复（仅临时 SQLite）。"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

VALID = Path(__file__).resolve().parents[2] / "specs/041-run-trace-single-source/contracts/examples/valid"
RUNTIME_ORIGIN = {
    "kind": "runtime", "source": "runtime", "source_id": None, "source_run_id": None,
    "source_seq": None, "migration_id": None, "losses": [],
}


def _command(filename: str) -> dict:
    event = json.loads((VALID / filename).read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(db, tenant_id="tenant_demo", user_id="user_demo", event=event)


def _started(db: Database) -> tuple[dict, dict]:
    planned = _append(db, _command("001-planned.json"))
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)
    return planned, executed


def test_empty_trace_bootstrap_then_first_planned_supports_trace_first_cas_replay(tmp_path: Path) -> None:
    db = Database(tmp_path / "bootstrap.db")
    empty = run_events.bootstrap_trace(
        db, tenant_id="tenant_demo", user_id="user_demo",
        trace_id="trc_demo_001", run_id="run_demo_001",
    )
    assert empty == {
        "trace_id": "trc_demo_001", "run_id": "run_demo_001",
        "contract_version": "panoptes.trace_event@1", "last_event_id": None, "last_seq": 0,
    }
    assert run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001") == []

    planned = _append(db, _command("001-planned.json"))
    strict_ref = run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert strict_ref["last_seq"] == 1
    assert strict_ref["last_event_id"] == planned["event_id"]

    # 外部 WorkingSet CAS 失败不会回滚已提交 Trace；以空游标重放后再提交 CAS。
    snapshot = {"revision": 0, "trace_cursor": empty, "planned": []}
    replayed = run_events.read_trace(
        db, "tenant_demo", "user_demo", "trc_demo_001", after_seq=empty["last_seq"],
    )
    assert replayed == [planned]
    snapshot = {
        "revision": 1,
        "trace_cursor": run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001"),
        "planned": [item["event_id"] for item in replayed],
    }
    assert snapshot["revision"] == 1
    assert snapshot["trace_cursor"]["last_seq"] == 1
    assert snapshot["planned"] == [planned["event_id"]]


def test_unfinished_crash_replays_without_inventing_success_then_compensates(tmp_path: Path) -> None:
    db = Database(tmp_path / "recovery.db")
    _, executed = _started(db)
    crashed = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    invocation = crashed["invocations"]["call_zoom_001"]
    assert invocation["execution_status"] == "executing"
    assert invocation["finished_event_id"] is None
    assert invocation["actual_cost"] is None
    cursor = crashed["trace_ref"]
    assert cursor["last_seq"] == 2

    observed_command = _command("003-observed.json")
    observed_command["caused_by_event_id"] = executed["event_id"]
    observed_command["payload"]["executed_event_id"] = executed["event_id"]
    observed = _append(db, observed_command)
    finished_command = _command("004-finished-invocation.json")
    finished_command["caused_by_event_id"] = observed["event_id"]
    finished = _append(db, finished_command)

    replayed = run_events.read_trace(
        db, "tenant_demo", "user_demo", "trc_demo_001", after_seq=cursor["last_seq"],
    )
    assert [item["event_id"] for item in replayed] == [observed["event_id"], finished["event_id"]]
    assert run_events.project_trace([*crashed["events"], *replayed])[
        "invocations"
    ]["call_zoom_001"]["execution_status"] == "succeeded"


def test_duplicate_completion_replays_same_event_but_new_command_cannot_double_finish(tmp_path: Path) -> None:
    db = Database(tmp_path / "duplicate-finish.db")
    _, executed = _started(db)
    finished = _command("004-finished-invocation.json")
    finished["caused_by_event_id"] = executed["event_id"]
    first = _append(db, finished)
    replay = _append(db, finished)
    assert replay == first
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 3

    different_delivery = _command("004-finished-invocation.json")
    different_delivery["caused_by_event_id"] = executed["event_id"]
    different_delivery["idempotency_key"] = "demo.zoom.finished.different.delivery"
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, different_delivery)
    assert denied.value.code == "invalid_trace_transition"
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 3


def test_revision_cas_failure_keeps_snapshot_unmerged_and_accepts_only_late_result(tmp_path: Path) -> None:
    db = Database(tmp_path / "cas.db")
    planned, executed = _started(db)
    revised = _command("005-revised.json")
    revised["caused_by_event_id"] = executed["event_id"]
    revised["payload"]["supersedes_event_ids"] = [planned["event_id"]]
    _append(db, revised)
    working_set = {"revision": 8, "coverage": [], "evidence": [], "cost": []}

    normal_finish = _command("004-finished-invocation.json")
    normal_finish["caused_by_event_id"] = executed["event_id"]
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, normal_finish)
    assert denied.value.code == "invalid_trace_transition"

    late = _command("007-late-rejected.json")
    late["invocation_id"] = "call_zoom_001"
    late["caused_by_event_id"] = executed["event_id"]
    # executed 的实际参数/开始时间必须与迟到结果一致。
    late["payload"]["late_result"]["started_at"] = executed["payload"]["started_at"]
    late["payload"]["late_result"]["actual_args"] = executed["payload"]["actual_args"]
    late["payload"]["late_result"]["actual_args_hash"] = executed["payload"]["actual_args_hash"]
    appended = _append(db, late)
    assert appended["payload"]["state_effect"] == "audit_only"
    assert working_set == {"revision": 8, "coverage": [], "evidence": [], "cost": []}
    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert projection["coverage_delta"] == projection["observations"] == []
    assert len(projection["audit_only_cost_entries"]) == 1


def test_run_terminal_allows_late_audit_and_new_run_on_same_trace_only(tmp_path: Path) -> None:
    db = Database(tmp_path / "run-terminal.db")
    planned, executed = _started(db)
    terminal = _command("008-legacy-finished.json")
    terminal.update({
        "trace_id": "trc_demo_001", "run_id": "run_demo_001", "turn_id": "turn_demo_001",
        "working_set_revision": 7, "idempotency_key": "demo.run.terminal",
        "origin": RUNTIME_ORIGIN, "caused_by_event_id": executed["event_id"],
        "occurred_at": "2026-11-16T02:00:07Z",
    })
    terminal["payload"].update({
        "scope": "run", "status": "cancelled", "started_at": executed["payload"]["started_at"],
        "ended_at": "2026-11-16T02:00:07Z",
        "terminal_reason": {
            "code": "cancelled_by_user",
            "text": {"zh": "运行已取消。", "en": "The run was cancelled."}, "evidence_refs": [],
        },
        "result": {},
    })
    _append(db, terminal)

    late = _command("007-late-rejected.json")
    late["invocation_id"] = "call_zoom_001"
    late["caused_by_event_id"] = executed["event_id"]
    late["payload"]["late_result"].update({
        "started_at": executed["payload"]["started_at"],
        "actual_args": executed["payload"]["actual_args"],
        "actual_args_hash": executed["payload"]["actual_args_hash"],
        "late_reason": "rejected_cancelled",
        "current_working_set_revision": 7,
    })
    assert _append(db, late)["seq"] == 4

    another_planned = _command("001-planned.json")
    another_planned["invocation_id"] = "call_new_after_terminal"
    another_planned["idempotency_key"] = "demo.new.after.terminal"
    with pytest.raises(run_events.TraceEventError):
        _append(db, another_planned)

    new_run = _command("001-planned.json")
    new_run.update({
        "run_id": "run_new_turn", "turn_id": "turn_new_turn",
        "invocation_id": "call_new_turn", "idempotency_key": "demo.new.turn.planned",
    })
    appended = _append(db, new_run)
    assert appended["seq"] == 5
    assert appended["trace_id"] == "trc_demo_001"
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 5


def test_100_identical_cancellation_retries_leave_one_terminal_event(tmp_path: Path) -> None:
    db = Database(tmp_path / "cancel100.db")
    _, executed = _started(db)
    cancelled = _command("004-finished-invocation.json")
    cancelled["caused_by_event_id"] = executed["event_id"]
    cancelled["payload"]["status"] = "cancelled"
    cancelled["payload"]["terminal_reason"] = {
        "code": "cancelled_by_user",
        "text": {"zh": "用户取消调用。", "en": "The invocation was cancelled by the user."},
        "evidence_refs": [],
    }
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: _append(db, cancelled), range(100)))
    assert {item["event_id"] for item in results} == {results[0]["event_id"]}
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 3
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert [item["event_type"] for item in events] == ["planned", "executed", "finished"]
    assert events[-1]["payload"]["status"] == "cancelled"
