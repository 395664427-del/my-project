"""041 T006：六类事件的全生命周期与跨事件不变量。"""
from __future__ import annotations

import json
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


def _planned_execution(db: Database, *, suffix: str = "") -> tuple[dict, dict]:
    planned_command = _command("001-planned.json")
    if suffix:
        planned_command["invocation_id"] = f"call_{suffix}"
        planned_command["idempotency_key"] = f"demo.{suffix}.planned"
    planned = _append(db, planned_command)
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    if suffix:
        executed_command["invocation_id"] = planned_command["invocation_id"]
        executed_command["idempotency_key"] = f"demo.{suffix}.executed"
    executed = _append(db, executed_command)
    return planned, executed


def _finished(db: Database, executed: dict, *, status: str = "succeeded") -> dict:
    command = _command("004-finished-invocation.json")
    command["caused_by_event_id"] = executed["event_id"]
    command["invocation_id"] = executed["invocation_id"]
    command["parent_invocation_id"] = executed["parent_invocation_id"]
    command["idempotency_key"] = f"demo.{executed['invocation_id']}.finished.{status}"
    command["payload"]["status"] = status
    if status != "succeeded":
        command["payload"]["terminal_reason"] = {
            "code": f"legacy_{status}",
            "text": {"zh": "调用未成功。", "en": "The invocation did not succeed."},
            "evidence_refs": [],
        }
    return _append(db, command)


def test_full_lifecycle_preserves_history_and_derives_only_actual_projection(tmp_path: Path) -> None:
    db = Database(tmp_path / "lifecycle.db")
    planned = _append(db, _command("001-planned.json"))
    planned_view = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert planned_view["invocations"]["call_zoom_001"]["execution_status"] == "not_executed"
    assert planned_view["cost_entries"] == planned_view["coverage_delta"] == []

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
    revised_command = _command("005-revised.json")
    revised_command["caused_by_event_id"] = observed["event_id"]
    revised_command["payload"]["supersedes_event_ids"] = [planned["event_id"]]
    revised = _append(db, revised_command)

    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert [item["event_type"] for item in events] == [
        "planned", "executed", "observed", "finished", "revised",
    ]
    assert revised["seq"] == 5 and finished["seq"] == 4
    view = run_events.project_trace(events)["invocations"]["call_zoom_001"]
    assert view["execution_status"] == "succeeded"
    assert view["plan_status"] == "approved"  # 已完成历史不被后续计划修订倒改
    assert view["actual_cost"]["totals"]["input_tokens"] == 100
    assert view["coverage_delta"][0]["max_gap_s"] == 1.0


def test_superseded_plan_cannot_start_same_attempt_even_without_revision_change(tmp_path: Path) -> None:
    db = Database(tmp_path / "superseded.db")
    planned = _append(db, _command("001-planned.json"))
    revised_command = _command("005-revised.json")
    revised_command["working_set_revision"] = 7
    revised_command["caused_by_event_id"] = planned["event_id"]
    revised_command["payload"]["supersedes_event_ids"] = [planned["event_id"]]
    _append(db, revised_command)

    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, executed_command)
    assert denied.value.code == "invalid_trace_transition"
    assert run_events.last_seq(db, "tenant_demo", "user_demo", "run_demo_001") == 0  # 旧 API 不读新 trace
    assert run_events.list_events(db, "tenant_demo", "user_demo", "run_demo_001") == []
    assert run_events.trace_ref(db, "tenant_demo", "user_demo", "trc_demo_001")["last_seq"] == 2


def test_parent_and_child_share_trace_and_parent_success_does_not_mask_child_failure(tmp_path: Path) -> None:
    db = Database(tmp_path / "children.db")
    parent, parent_executed = _planned_execution(db, suffix="parent")
    child_planned_command = _command("001-planned.json")
    child_planned_command.update({
        "invocation_id": "call_child", "parent_invocation_id": "call_parent",
        "idempotency_key": "demo.child.planned",
    })
    child_planned = _append(db, child_planned_command)
    child_executed_command = _command("002-executed.json")
    child_executed_command.update({
        "invocation_id": "call_child", "parent_invocation_id": "call_parent",
        "idempotency_key": "demo.child.executed", "caused_by_event_id": child_planned["event_id"],
    })
    child_executed = _append(db, child_executed_command)
    _finished(db, child_executed, status="failed")
    _finished(db, parent_executed, status="succeeded")

    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    parent_view = projection["invocations"]["call_parent"]
    child_view = projection["invocations"]["call_child"]
    assert parent_view["execution_status"] == "succeeded"
    assert child_view["execution_status"] == "failed"
    assert child_view["parent_invocation_id"] == "call_parent"
    assert parent_view["child_invocation_ids"] == ["call_child"]
    assert child_view["trace_id"] == parent_view["trace_id"] == "trc_demo_001"
    assert child_view["finished"]["event_id"] != parent_view["finished"]["event_id"]


def test_terminal_scope_cannot_be_caused_by_another_run_or_turn(tmp_path: Path) -> None:
    db = Database(tmp_path / "scope.db")
    planned_a = _append(db, _command("001-planned.json"))
    planned_b_command = _command("001-planned.json")
    planned_b_command.update({
        "run_id": "run_other", "turn_id": "turn_other", "invocation_id": "call_other",
        "idempotency_key": "demo.other.planned",
    })
    planned_b = _append(db, planned_b_command)

    terminal = _command("008-legacy-finished.json")
    terminal.update({
        "trace_id": "trc_demo_001", "run_id": "run_demo_001", "turn_id": "turn_demo_001",
        "working_set_revision": 7, "idempotency_key": "demo.run.finish.cross.scope",
        "origin": RUNTIME_ORIGIN, "caused_by_event_id": planned_b["event_id"],
        "occurred_at": "2026-11-16T03:00:00Z",
    })
    terminal["payload"].update({
        "scope": "run", "status": "succeeded", "terminal_reason": None,
        "started_at": "2026-11-16T02:00:00Z",
        "ended_at": "2026-11-16T03:00:00Z", "result": {},
    })
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, terminal)
    assert denied.value.code == "invalid_trace_causation"

    terminal["caused_by_event_id"] = planned_a["event_id"]
    terminal["idempotency_key"] = "demo.run.finish.valid.scope"
    assert _append(db, terminal)["seq"] == 3


def test_failed_compensation_supersedes_effective_coverage_without_deleting_history(tmp_path: Path) -> None:
    db = Database(tmp_path / "compensation.db")
    _, executed = _planned_execution(db)
    observed_command = _command("003-observed.json")
    observed_command["caused_by_event_id"] = executed["event_id"]
    observed_command["payload"]["executed_event_id"] = executed["event_id"]
    observed = _append(db, observed_command)

    compensation = _command("003-observed.json")
    compensation["idempotency_key"] = "demo.zoom.observed.compensation"
    compensation["caused_by_event_id"] = executed["event_id"]
    compensation["payload"]["executed_event_id"] = executed["event_id"]
    compensation["payload"]["observations"][0].update({
        "validity": "invalid", "semantic_status": "failed",
        "typed_payload": {"summary": {"zh": "视觉解析失败。", "en": "Visual parsing failed."}},
    })
    coverage = compensation["payload"]["coverage_delta"][0]
    coverage.update({
        "coverage_id": "cov_compensation_001", "partition": "failed", "timestamps": [],
        "max_gap_s": 0.0, "semantic_status": "failed", "measurement_validity": "invalid",
        "supersedes": ["cov_demo_001"], "derivation": "compensation",
    })
    compensated = _append(db, compensation)
    assert compensated["seq"] == observed["seq"] + 1

    projection = run_events.trace_projection(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert [item["coverage_id"] for item in projection["coverage_delta"]] == ["cov_compensation_001"]
    invocation = projection["invocations"]["call_zoom_001"]
    assert [item["coverage_id"] for item in invocation["coverage_delta"]] == ["cov_compensation_001"]
    history = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert history[2]["payload"]["coverage_delta"][0]["coverage_id"] == "cov_demo_001"
    assert history[3]["payload"]["coverage_delta"][0]["supersedes"] == ["cov_demo_001"]
