"""041 T011：迟到结果的 revision fencing、真实成本与隔离投影。"""
from __future__ import annotations

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

VALID = Path(__file__).resolve().parents[2] / "specs/041-run-trace-single-source/contracts/examples/valid"


def _command(filename: str) -> dict:
    event = json.loads((VALID / filename).read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(db, tenant_id="tenant_demo", user_id="user_demo", event=event)


def _late_setup(db: Database, *, advance_revision: bool = True) -> dict:
    planned_command = _command("001-planned.json")
    planned_command.update({
        "invocation_id": "call_late_001", "idempotency_key": "demo.late.planned.1",
    })
    actual_args = {"video_id": "v_demo", "start_s": 20.0, "end_s": 22.0, "frame_count": 12}
    planned_command["payload"]["requested_args"] = actual_args
    planned_command["payload"]["requested_args_hash"] = run_events.canonical_hash(actual_args)
    planned = _append(db, planned_command)

    executed_command = _command("002-executed.json")
    executed_command.update({
        "invocation_id": "call_late_001", "idempotency_key": "demo.late.executed.1",
        "caused_by_event_id": planned["event_id"], "occurred_at": "2026-11-16T02:00:05Z",
    })
    executed_command["payload"]["started_at"] = "2026-11-16T02:00:05Z"
    executed_command["payload"]["actual_args"] = actual_args
    executed_command["payload"]["actual_args_hash"] = run_events.canonical_hash(actual_args)
    executed = _append(db, executed_command)

    if advance_revision:
        revised = _command("005-revised.json")
        revised["caused_by_event_id"] = executed["event_id"]
        revised["payload"]["supersedes_event_ids"] = [planned["event_id"]]
        _append(db, revised)
    return {"planned": planned, "executed": executed}


def _late_command(executed: dict) -> dict:
    late = _command("007-late-rejected.json")
    late["caused_by_event_id"] = executed["event_id"]
    return late


def test_revision_7_result_at_8_is_audit_only_and_preserves_real_cost(tmp_path: Path) -> None:
    db = Database(tmp_path / "late.db")
    setup = _late_setup(db)
    late = _append(db, _late_command(setup["executed"]))
    assert late["working_set_revision"] == 7
    assert late["payload"]["late_result"]["current_working_set_revision"] == 8
    assert late["payload"]["state_effect"] == "audit_only"
    assert late["payload"]["late_result"]["merge_policy"] == "audit_only_no_working_set_merge"
    assert late["payload"]["late_result"]["actual_cost"]["totals"]["input_tokens"] == 50

    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert projection["cost_entries"] == []
    assert [item["entry_id"] for item in projection["audit_only_cost_entries"]] == ["cost_late_001"]
    assert projection["observations"] == projection["coverage_delta"] == []
    assert [item["coverage_id"] for item in projection["unmerged_coverage"]] == ["cov_late_001"]
    assert projection["quarantined_evidence_refs"] == [{"kind": "observation", "id": "obs_late_001"}]
    assert projection["invocations"]["call_late_001"]["execution_status"] == "late_rejected"
    assert projection["invocations"]["call_late_001"]["working_set_revision"] == 7


def test_cancelled_invocation_accepts_late_audit_but_not_normal_observation(tmp_path: Path) -> None:
    db = Database(tmp_path / "cancel-late.db")
    setup = _late_setup(db, advance_revision=False)
    cancelled = _command("004-finished-invocation.json")
    cancelled.update({
        "invocation_id": "call_late_001", "idempotency_key": "demo.late.cancelled.1",
        "caused_by_event_id": setup["executed"]["event_id"],
    })
    cancelled["payload"]["status"] = "cancelled"
    cancelled["payload"]["started_at"] = "2026-11-16T02:00:05Z"
    cancelled["payload"]["ended_at"] = "2026-11-16T02:00:06Z"
    cancelled["payload"]["terminal_reason"] = {
        "code": "cancelled_by_user",
        "text": {"zh": "用户取消调用。", "en": "The invocation was cancelled by the user."},
        "evidence_refs": [],
    }
    _append(db, cancelled)

    late_command = _late_command(setup["executed"])
    late_command["payload"]["late_result"]["late_reason"] = "rejected_cancelled"
    late_command["payload"]["late_result"]["current_working_set_revision"] = 7
    late = _append(db, late_command)
    assert late["seq"] == 4

    observed = _command("003-observed.json")
    observed["invocation_id"] = "call_late_001"
    observed["caused_by_event_id"] = setup["executed"]["event_id"]
    observed["payload"]["executed_event_id"] = setup["executed"]["event_id"]
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, observed)
    assert denied.value.code == "invalid_trace_transition"
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 4


def test_100_identical_late_retries_never_duplicate_audit_cost(tmp_path: Path) -> None:
    db = Database(tmp_path / "late100.db")
    setup = _late_setup(db)
    command = _late_command(setup["executed"])
    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(lambda _: _append(db, copy.deepcopy(command)), range(100)))
    assert {item["event_id"] for item in results} == {results[0]["event_id"]}
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 4
    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert len(projection["audit_only_cost_entries"]) == 1
    assert len(projection["unmerged_coverage"]) == 1


def test_late_actual_args_and_duplicate_delivery_cannot_rewrite_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "late-integrity.db")
    setup = _late_setup(db)
    mismatched = _late_command(setup["executed"])
    mismatched["payload"]["late_result"]["actual_args"]["frame_count"] = 6
    mismatched["payload"]["late_result"]["actual_args_hash"] = run_events.canonical_hash(
        mismatched["payload"]["late_result"]["actual_args"],
    )
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, mismatched)
    assert denied.value.code == "invalid_trace_transition"

    late = _append(db, _late_command(setup["executed"]))
    duplicate = _late_command(setup["executed"])
    duplicate["idempotency_key"] = "demo.late.rejected.different.delivery"
    with pytest.raises(run_events.TraceEventError) as duplicate_denied:
        _append(db, duplicate)
    assert duplicate_denied.value.code == "invalid_trace_transition"
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert events[-1] == late
    assert events[1]["payload"]["actual_args"]["frame_count"] == 12
