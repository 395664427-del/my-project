"""041 T005：tenant+user reader、重放游标与只读执行投影。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

VALID = (
    Path(__file__).resolve().parents[2]
    / "specs/041-run-trace-single-source/contracts/examples/valid"
)


def _command(filename: str) -> dict:
    event = json.loads((VALID / filename).read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(
        db, tenant_id="tenant_demo", user_id="user_demo", event=event,
    )


def _lifecycle(db: Database) -> list[dict]:
    planned = _append(db, _command("001-planned.json"))
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)
    observed_command = _command("003-observed.json")
    observed_command["caused_by_event_id"] = executed["event_id"]
    observed_command["payload"]["executed_event_id"] = executed["event_id"]
    observed = _append(db, observed_command)
    finished_command = _command("004-finished-invocation.json")
    finished_command["caused_by_event_id"] = observed["event_id"]
    finished = _append(db, finished_command)
    return [planned, executed, observed, finished]


def test_reader_scopes_owner_replays_after_seq_and_limits_deterministically(tmp_path: Path) -> None:
    db = Database(tmp_path / "reader.db")
    events = _lifecycle(db)

    assert run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001") == events
    page = run_events.read_trace(
        db, "tenant_demo", "user_demo", "trc_demo_001", after_seq=1, limit=2,
    )
    assert [item["event_id"] for item in page] == [events[1]["event_id"], events[2]["event_id"]]
    remaining = run_events.read_trace(
        db, "tenant_demo", "user_demo", "trc_demo_001", after_seq=page[-1]["seq"], limit=1000,
    )
    assert remaining == [events[3]]


def test_trace_ref_points_at_head_and_reader_does_not_mutate_anything(tmp_path: Path) -> None:
    db = Database(tmp_path / "ref.db")
    events = _lifecycle(db)
    before_events = [dict(row) for row in db.query("SELECT * FROM agent_run_events ORDER BY seq")]
    before_head = dict(db.one("SELECT * FROM agent_trace_heads WHERE trace_id='trc_demo_001'"))

    ref = run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert ref == {
        "trace_id": "trc_demo_001",
        "run_id": "run_demo_001",
        "contract_version": "panoptes.trace_event@1",
        "last_event_id": events[-1]["event_id"],
        "last_seq": 4,
    }
    assert run_events.trace_ref(
        db, "tenant_demo", "user_demo", "trc_demo_001", run_id="run_demo_001",
    ) == ref
    assert [dict(row) for row in db.query("SELECT * FROM agent_run_events ORDER BY seq")] == before_events
    assert dict(db.one("SELECT * FROM agent_trace_heads WHERE trace_id='trc_demo_001'")) == before_head


def test_cross_tenant_cross_user_and_missing_have_identical_not_found_shape(tmp_path: Path) -> None:
    db = Database(tmp_path / "isolation.db")
    _lifecycle(db)
    cases = (
        ("tenant_other", "user_demo", "trc_demo_001"),
        ("tenant_demo", "user_other", "trc_demo_001"),
        ("tenant_demo", "user_demo", "trc_does_not_exist"),
    )
    shapes = []
    for tenant_id, user_id, trace_id in cases:
        with pytest.raises(run_events.TraceNotFound) as denied:
            run_events.read_trace(db, tenant_id, user_id, trace_id)
        shapes.append((denied.value.code, str(denied.value)))
        assert denied.value.status_code == denied.value.http_status == 404
        with pytest.raises(run_events.TraceNotFound) as ref_denied:
            run_events.trace_ref(db, tenant_id, user_id, trace_id)
        assert (ref_denied.value.code, str(ref_denied.value)) == shapes[-1]
    assert len(set(shapes)) == 1
    assert shapes[0][0] == "trace_not_found"


def test_projection_never_promotes_plan_to_execution_and_exposes_actual_facts(tmp_path: Path) -> None:
    planned_only_db = Database(tmp_path / "planned.db")
    planned = _append(planned_only_db, _command("001-planned.json"))
    planned_projection = run_events.project_trace([planned])
    invocation = planned_projection["invocations"]["call_zoom_001"]
    assert invocation["plan_status"] == "approved"
    assert invocation["execution_status"] == "not_executed"
    assert invocation["planned_event_id"] == planned["event_id"]
    assert invocation["started_event_id"] is None
    assert invocation["finished_event_id"] is None
    assert invocation["executed"] is None
    assert invocation["observations"] == []
    assert invocation["coverage_delta"] == []
    assert invocation["actual_cost"] is None

    db = Database(tmp_path / "projection.db")
    _lifecycle(db)
    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    invocation = projection["invocations"]["call_zoom_001"]
    assert invocation["execution_status"] == "succeeded"
    assert invocation["started_event_id"] == projection["events"][1]["event_id"]
    assert invocation["finished_event_id"] == projection["events"][3]["event_id"]
    assert len(invocation["observations"]) == 1
    assert invocation["coverage_delta"][0]["coverage_id"] == "cov_demo_001"
    assert invocation["actual_cost"]["entries"][0]["entry_id"] == "cost_demo_001"
    assert projection["trace_ref"]["last_seq"] == 4


def test_projection_distinguishes_started_from_finished(tmp_path: Path) -> None:
    db = Database(tmp_path / "started.db")
    planned = _append(db, _command("001-planned.json"))
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)

    invocation = run_events.project_trace([planned, executed])["invocations"]["call_zoom_001"]
    assert invocation["execution_status"] == "executing"
    assert invocation["started_event_id"] == executed["event_id"]
    assert invocation["finished_event_id"] is None
    assert invocation["actual_cost"] is None
    assert invocation["executed"]["payload"]["actual_args"]["frame_count"] == 12


def test_late_result_is_audit_only_and_never_merges_coverage_or_cost(tmp_path: Path) -> None:
    db = Database(tmp_path / "late-projection.db")
    main = _lifecycle(db)

    late_planned_command = _command("001-planned.json")
    late_planned_command["invocation_id"] = "call_late_001"
    late_planned_command["idempotency_key"] = "demo.late.planned.1"
    actual_args = {"video_id": "v_demo", "start_s": 20.0, "end_s": 22.0, "frame_count": 12}
    late_planned_command["payload"]["requested_args"] = actual_args
    late_planned_command["payload"]["requested_args_hash"] = run_events.canonical_hash(actual_args)
    late_planned = _append(db, late_planned_command)

    late_executed_command = _command("002-executed.json")
    late_executed_command.update({
        "invocation_id": "call_late_001", "idempotency_key": "demo.late.executed.1",
        "caused_by_event_id": late_planned["event_id"], "occurred_at": "2026-11-16T02:00:05Z",
    })
    late_executed_command["payload"]["started_at"] = "2026-11-16T02:00:05Z"
    late_executed_command["payload"]["actual_args"] = actual_args
    late_executed_command["payload"]["actual_args_hash"] = run_events.canonical_hash(actual_args)
    late_executed = _append(db, late_executed_command)

    revised_command = _command("005-revised.json")
    revised_command["caused_by_event_id"] = main[2]["event_id"]
    revised_command["payload"]["supersedes_event_ids"] = [main[0]["event_id"]]
    _append(db, revised_command)

    late_command = _command("007-late-rejected.json")
    late_command["caused_by_event_id"] = late_executed["event_id"]
    late = _append(db, late_command)
    assert late["seq"] == 8

    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert projection["invocations"]["call_late_001"]["execution_status"] == "late_rejected"
    # 已完成的旧调用是历史事实，后续计划修订不得倒改其 approved 状态。
    assert projection["invocations"]["call_zoom_001"]["plan_status"] == "approved"
    assert [entry["entry_id"] for entry in projection["cost_entries"]] == ["cost_demo_001"]
    assert [entry["entry_id"] for entry in projection["audit_only_cost_entries"]] == ["cost_late_001"]
    assert [item["coverage_id"] for item in projection["coverage_delta"]] == ["cov_demo_001"]
    assert [item["coverage_id"] for item in projection["unmerged_coverage"]] == ["cov_late_001"]
    assert projection["quarantined_evidence_refs"] == [{"kind": "observation", "id": "obs_late_001"}]
