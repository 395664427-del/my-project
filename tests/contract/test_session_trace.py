"""041 T012 core：与 043 ToolInvocation 的只读 conformance 边界。

不创建 WorkingSet、执行租约、事件表或 seq；043 必填事实缺失时明确拒绝投影。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.platform.db import Database

ROOT = Path(__file__).resolve().parents[2]
VALID = ROOT / "specs/041-run-trace-single-source/contracts/examples/valid"


def _command(filename: str) -> dict:
    event = json.loads((VALID / filename).read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict) -> dict:
    return run_events.append_trace_event(db, tenant_id="tenant_demo", user_id="user_demo", event=event)


def _finished_events(db: Database) -> list[dict]:
    planned_command = _command("001-planned.json")
    planned_command["payload"]["planned_cost"]["estimated_budget_left"] = copy.deepcopy(
        planned_command["payload"]["planned_cost"]["estimated_usage"],
    )
    planned_command["payload"]["planned_cost"]["money"] = {"amount": 0.01, "currency": "USD"}
    planned_command["payload"]["confirmation"] = {
        "required": True, "status": "approved", "confirmed_by": "user_demo",
        "confirmed_at": "2026-11-16T01:59:59Z", "reason_code": None,
    }
    planned = _append(db, planned_command)
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)
    observed_command = _command("003-observed.json")
    observed_command["caused_by_event_id"] = executed["event_id"]
    observed_command["payload"]["executed_event_id"] = executed["event_id"]
    observed = _append(db, observed_command)
    finished_command = _command("004-finished-invocation.json")
    finished_command["caused_by_event_id"] = observed["event_id"]
    _append(db, finished_command)
    return run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")


def test_tool_invocation_projection_matches_043_schema_and_started_finished_ids(tmp_path: Path) -> None:
    db = Database(tmp_path / "conformance.db")
    events = _finished_events(db)
    before = copy.deepcopy(events)
    projected = run_events.tool_invocation_projection(
        events,
        invocation_id="call_zoom_001",
        investigation_id="inv_demo",
        question_id="q_demo",
        gap_kind="time",
        spend_policy={
            "policy_ref": "spend.demo@1", "threshold_amount": 1.0,
            "estimated_amount": 0.01, "threshold_exceeded": True,
            "currency": "USD", "balance_state": "known",
            "approval_ref": "approval_demo_001", "approval_kind": "user",
        },
    )
    schema = json.loads(
        (ROOT / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json")
        .read_text(encoding="utf-8"),
    )
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(projected))
    assert not errors, "; ".join(error.message for error in errors)
    assert projected["execution_status"] == "succeeded"
    assert projected["trace_ref"] == {
        "trace_id": "trc_demo_001",
        "run_id": "run_demo_001",
        "contract_version": "panoptes.trace_event@1",
        "last_event_id": events[3]["event_id"],
        "last_seq": 4,
    }
    assert projected["invocation_event_refs"] == {
        "planned_event_id": events[0]["event_id"],
        "started_event_id": events[1]["event_id"],
        "finished_event_id": events[3]["event_id"],
    }
    assert projected["spend_policy"] == {
        "policy_ref": "spend.demo@1", "threshold_amount": 1.0,
        "estimated_amount": 0.01, "threshold_exceeded": False,
        "currency": "USD", "balance_state": "known",
        "approval_ref": "approval_demo_001", "approval_kind": "user",
    }
    assert projected["execution"]["started_at"] == events[1]["payload"]["started_at"]
    assert projected["execution"]["ended_at"] == events[3]["payload"]["ended_at"]
    assert projected["execution"]["observation_ids"] == ["obs_demo_001"]
    assert projected["execution"]["coverage_observation_ids"] == ["cov_demo_001"]
    assert projected["execution"]["cost_entry_ids"] == ["cost_demo_001"]
    assert projected["execution"]["late_result_status"] == "accepted_before_cutoff"
    assert "seq" not in projected
    assert projected["trace_ref"]["last_seq"] == events[-1]["seq"]
    assert events == before  # 纯投影，不修改事实或调用方快照


def test_executing_projection_allows_empty_cost_entries_and_read_has_no_spend_policy(tmp_path: Path) -> None:
    db = Database(tmp_path / "executing.db")
    planned_command = _command("001-planned.json")
    planned_command["payload"]["permission"] = "read"
    planned_command["payload"]["planned_cost"]["estimated_budget_left"] = copy.deepcopy(
        planned_command["payload"]["planned_cost"]["estimated_usage"],
    )
    planned = _append(db, planned_command)
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    _append(db, executed_command)
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    projected = run_events.tool_invocation_projection(
        events, invocation_id="call_zoom_001", investigation_id="inv_demo",
        question_id="q_demo", gap_kind="time",
    )
    schema = json.loads(
        (ROOT / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json")
        .read_text(encoding="utf-8"),
    )
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(projected))
    assert not errors, "; ".join(error.message for error in errors)
    assert projected["execution_status"] == "executing"
    assert projected["execution"]["cost_entry_ids"] == []
    assert projected["execution"]["ended_at"] is None
    assert projected["spend_policy"] is None


def test_tool_invocation_projection_is_blocked_when_043_required_facts_are_unknown() -> None:
    # 原 planned 示例的 estimated_budget_left=null；043 必填 Usage，不得伪造。
    event = _command("001-planned.json")
    event.update({
        "event_id": "evt_synthetic_planned", "seq": 1,
        "recorded_at": event["occurred_at"], "request_hash": run_events.trace_request_hash(event),
    })
    with pytest.raises(run_events.TraceEventError) as blocked:
        run_events.tool_invocation_projection(
            [event], invocation_id="call_zoom_001", investigation_id="inv_demo",
            question_id="q_demo", gap_kind="time",
        )
    assert blocked.value.code == "trace_projection_insufficient"


def test_spend_projection_requires_matching_explicit_policy(tmp_path: Path) -> None:
    db = Database(tmp_path / "spend-required.db")
    events = _finished_events(db)
    with pytest.raises(run_events.TraceEventError) as missing:
        run_events.tool_invocation_projection(
            events, invocation_id="call_zoom_001", investigation_id="inv_demo",
            question_id="q_demo", gap_kind="time",
        )
    assert missing.value.code == "trace_projection_insufficient"
    with pytest.raises(run_events.TraceEventError) as mismatch:
        run_events.tool_invocation_projection(
            events, invocation_id="call_zoom_001", investigation_id="inv_demo",
            question_id="q_demo", gap_kind="time",
            spend_policy={
                "policy_ref": "spend.demo@1", "threshold_amount": 1.0,
                "estimated_amount": 0.02, "currency": "USD", "balance_state": "known",
                "approval_ref": "approval_demo_001", "approval_kind": "user",
            },
        )
    assert mismatch.value.code == "trace_projection_insufficient"


def test_late_projection_preserves_superseded_plan_from_real_event_sequence(tmp_path: Path) -> None:
    db = Database(tmp_path / "late-superseded.db")
    planned_command = _command("001-planned.json")
    planned_command["payload"]["permission"] = "read"
    planned_command["payload"]["planned_cost"]["estimated_budget_left"] = copy.deepcopy(
        planned_command["payload"]["planned_cost"]["estimated_usage"],
    )
    planned = _append(db, planned_command)
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)
    revised_command = _command("005-revised.json")
    revised_command["caused_by_event_id"] = executed["event_id"]
    revised_command["payload"]["supersedes_event_ids"] = [planned["event_id"]]
    _append(db, revised_command)
    late_command = _command("007-late-rejected.json")
    late_command["invocation_id"] = "call_zoom_001"
    late_command["caused_by_event_id"] = executed["event_id"]
    late_command["payload"]["late_result"].update({
        "started_at": executed["payload"]["started_at"],
        "actual_args": executed["payload"]["actual_args"],
        "actual_args_hash": executed["payload"]["actual_args_hash"],
    })
    _append(db, late_command)
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    assert run_events.project_trace(events)["invocations"]["call_zoom_001"]["plan_status"] == "superseded"

    projected = run_events.tool_invocation_projection(
        events, invocation_id="call_zoom_001", investigation_id="inv_demo",
        question_id="q_demo", gap_kind="time",
    )
    assert projected["plan_status"] == "superseded"
    assert projected["execution_status"] == "late_rejected"
    schema = json.loads(
        (ROOT / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json")
        .read_text(encoding="utf-8"),
    )
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(projected))
    assert not errors, "; ".join(error.message for error in errors)


def test_executing_projection_preserves_superseded_plan_without_inventing_terminal_cost(tmp_path: Path) -> None:
    db = Database(tmp_path / "executing-superseded.db")
    planned_command = _command("001-planned.json")
    planned_command["payload"]["permission"] = "read"
    planned_command["payload"]["planned_cost"]["estimated_budget_left"] = copy.deepcopy(
        planned_command["payload"]["planned_cost"]["estimated_usage"],
    )
    planned = _append(db, planned_command)
    executed_command = _command("002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)
    revised_command = _command("005-revised.json")
    revised_command["caused_by_event_id"] = executed["event_id"]
    revised_command["payload"]["supersedes_event_ids"] = [planned["event_id"]]
    _append(db, revised_command)
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_001")
    projected = run_events.tool_invocation_projection(
        events, invocation_id="call_zoom_001", investigation_id="inv_demo",
        question_id="q_demo", gap_kind="time",
    )
    assert projected["execution_status"] == "executing"
    assert projected["plan_status"] == "superseded"
    assert projected["execution"]["cost_entry_ids"] == []
    schema = json.loads(
        (ROOT / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json")
        .read_text(encoding="utf-8"),
    )
    assert not list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(projected))
