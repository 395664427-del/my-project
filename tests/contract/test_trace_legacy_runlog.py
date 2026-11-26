"""041 T016: deterministic, loss-aware Harness JSONL/DB migration."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.agent.harness import runlog


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/trace/legacy_records.json"
SCHEMA = ROOT / "specs/041-run-trace-single-source/contracts/trace-event.schema.json"

pytestmark = pytest.mark.contract


def _payload() -> dict:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))["runlog"]
    start, step, decision, end = data["spool_events"]
    run = copy.deepcopy(start["run"])
    run.update({
        "status": end["status"],
        "failure_reason": end["failure_reason"],
        "usage": end["usage"],
        "ended_at": end["ts"],
    })
    return {"run": run, "steps": [step], "decisions": [decision]}


def _validate(events: list[dict]) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    for event in events:
        errors = list(validator.iter_errors(event))
        assert not errors, "; ".join(error.message for error in errors)
        assert event["request_hash"] == run_events.trace_request_hash(event)


def test_legacy_jsonl_all_spool_types_are_deterministic_and_loss_aware() -> None:
    first = runlog.project_legacy_runlog(_payload(), tenant_id="tenant_fixture", user_id="user_fixture")
    second = runlog.project_legacy_runlog(_payload(), tenant_id="tenant_fixture", user_id="user_fixture")

    assert first == second
    _validate(first)
    assert [event["seq"] for event in first] == list(range(1, len(first) + 1))
    assert len({event["event_id"] for event in first}) == len(first)
    assert [event["event_type"] for event in first].count("planned") == 2
    assert [event["event_type"] for event in first].count("executed") == 1
    assert [event["event_type"] for event in first].count("finished") == 2
    assert [event["event_type"] for event in first].count("revised") == 1

    run_start = first[0]
    step_finish = next(
        event for event in first
        if event["event_type"] == "finished" and event["payload"]["scope"] == "invocation"
    )
    run_finish = first[-1]
    assert run_start["origin"]["source"] == "harness_jsonl"
    assert step_finish["payload"]["started_at"] is None
    assert step_finish["payload"]["ended_at"] == "2026-01-01T00:10:01+00:00"
    assert step_finish["payload"]["actual_cost"]["totals"]["wall_s"] == 0.0125
    assert run_finish["payload"]["started_at"] == "2026-01-01T00:09:59+00:00"
    assert run_finish["payload"]["status"] == "partial"

    usage = run_finish["payload"]["actual_cost"]["totals"]
    assert usage["input_tokens"] is None
    assert usage["output_tokens"] is None
    assert {"input_tokens", "output_tokens"} <= set(usage["unknown_dimensions"])
    for event in first:
        assert event["tenant_id"] == "tenant_fixture"
        assert event["user_id"] == "user_fixture"
        assert event["origin"]["kind"] == "legacy_migration"
        assert event["turn_id"] is None
        assert event["working_set_revision"] is None
        assert "tenant_user_from_import_context" in {
            loss["code"] for loss in event["origin"]["losses"]
        }


def test_legacy_db_projection_marks_reimport_loss_not_spool_owner_loss() -> None:
    events = runlog.project_legacy_runlog(
        _payload(), tenant_id="tenant_fixture", user_id="user_fixture", source="harness_db",
    )
    _validate(events)
    for event in events:
        codes = {loss["code"] for loss in event["origin"]["losses"]}
        assert event["origin"]["source"] == "harness_db"
        assert "sequence_scope_changed" in codes
        assert "tenant_user_from_import_context" not in codes


def test_legacy_runlog_rejects_unknown_spool_shape_instead_of_guessing() -> None:
    payload = _payload()
    payload["steps"][0]["type"] = "invented_spool_record"
    with pytest.raises(ValueError, match="unsupported RunLog spool type"):
        runlog.project_legacy_runlog(payload, tenant_id="tenant_fixture", user_id="user_fixture")
