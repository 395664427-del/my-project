"""041 T015: deterministic, loss-aware RunRecord snapshot migration."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events, run_record


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/trace/legacy_records.json"
SCHEMA = ROOT / "specs/041-run-trace-single-source/contracts/trace-event.schema.json"

pytestmark = pytest.mark.contract


def _record() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["run_record"]["record"]


def _validate(events: list[dict]) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for event in events:
        errors = list(validator.iter_errors(event))
        assert not errors, "; ".join(error.message for error in errors)
        assert event["request_hash"] == run_events.trace_request_hash(event)


def test_legacy_run_record_covers_step_states_without_inventing_execution() -> None:
    record = _record()
    first = run_record.project_legacy_record(record)
    second = run_record.project_legacy_record(copy.deepcopy(record))

    assert first == second
    _validate(first)
    assert [event["seq"] for event in first] == list(range(1, len(first) + 1))
    assert len({event["event_id"] for event in first}) == len(first)
    assert not any(event["event_type"] == "executed" for event in first)

    by_step: dict[str, list[dict]] = {}
    for event in first:
        if event["origin"]["source_id"].startswith("run_legacy041/"):
            by_step.setdefault(event["origin"]["source_id"].split("/", 1)[1].split(":", 1)[0], []).append(event)
    assert set(by_step) == {"plan_only", "active", "finished_ok", "finished_error", "not_needed", "fallback"}
    assert [event["event_type"] for event in by_step["plan_only"]] == ["planned"]
    assert [event["event_type"] for event in by_step["active"]] == ["planned"]
    assert [event["event_type"] for event in by_step["not_needed"]] == ["planned", "rejected"]
    assert by_step["not_needed"][-1]["payload"]["state_effect"] == "not_executed"
    for step_id in ("finished_ok", "finished_error", "fallback"):
        assert [event["event_type"] for event in by_step[step_id]] == ["planned", "finished"]
        finished = by_step[step_id][-1]
        assert finished["payload"]["scope"] == "invocation"
        assert finished["payload"]["started_at"] is None
        assert finished["payload"]["actual_cost"] is None

    assert by_step["finished_ok"][-1]["payload"]["status"] == "succeeded"
    assert by_step["finished_error"][-1]["payload"]["status"] == "failed"
    # Invocation has no `partial`; degraded remains visible as a failed/degraded result.
    assert by_step["fallback"][-1]["payload"]["status"] == "failed"
    assert by_step["fallback"][-1]["payload"]["result"]["source_status"] == "degraded"
    assert by_step["fallback"][-1]["payload"]["degradations"]


def test_legacy_run_record_terminal_snapshot_keeps_cost_at_run_scope_and_losses() -> None:
    record = _record()
    record["plan"]["status"] = "degraded"
    events = run_record.project_legacy_record(record)
    _validate(events)

    run_finish = events[-1]
    assert run_finish["event_type"] == "finished"
    assert run_finish["payload"]["scope"] == "run"
    assert run_finish["payload"]["status"] == "partial"
    assert run_finish["payload"]["started_at"] is None
    assert run_finish["payload"]["actual_cost"] is not None
    assert len(run_finish["payload"]["actual_cost"]["entries"]) == 1
    assert run_finish["payload"]["actual_cost"]["totals"]["model_calls"] == 1

    for event in events:
        origin = event["origin"]
        assert origin["kind"] == "legacy_migration"
        assert origin["source"] == "agent_run_record"
        assert origin["source_run_id"] == "run_legacy041"
        assert origin["migration_id"] == "legacy_run_record@1"
        codes = {loss["code"] for loss in origin["losses"]}
        assert "turn_id_unavailable" in codes
        assert "working_set_revision_unavailable" in codes
        assert "idempotency_key_synthesized" in codes
        assert "occurred_at_approximated" in codes
        assert event["turn_id"] is None
        assert event["working_set_revision"] is None
    assert "cost_attribution_unavailable" in {
        loss["code"] for loss in run_finish["origin"]["losses"]
    }
    # The run aggregate is never copied onto each step.
    assert all(
        event["payload"].get("actual_cost") is None
        for event in events
        if event["event_type"] == "finished" and event["payload"]["scope"] == "invocation"
    )


def test_legacy_run_record_unknown_status_is_an_explicit_migration_error() -> None:
    record = _record()
    record["steps"][0]["status"] = "invented_terminal"
    with pytest.raises(ValueError, match="unsupported RunRecord step status"):
        run_record.project_legacy_record(record)
