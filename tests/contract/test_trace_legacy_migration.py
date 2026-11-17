"""041 T017: two-pass legacy reconciliation and field-loss coverage."""
from __future__ import annotations

import copy
import json
from collections import Counter
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events, run_record
from panoptes.agent.harness import runlog

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/trace/legacy_records.json"
SCHEMA = ROOT / "specs/041-run-trace-single-source/contracts/trace-event.schema.json"
pytestmark = pytest.mark.contract


def _runlog_payload(data: dict) -> dict:
    start, step, decision, end = data["runlog"]["spool_events"]
    run = copy.deepcopy(start["run"])
    run.update({
        "status": end["status"],
        "failure_reason": end["failure_reason"],
        "usage": end["usage"],
        "ended_at": end["ts"],
    })
    return {"run": run, "steps": [step], "decisions": [decision]}


def _migrate(data: dict) -> dict[str, list[dict]]:
    return {
        "run_events": run_events.project_legacy_run_events(
            copy.deepcopy(data["run_events"]["records"]),
            tenant_id="tenant_fixture",
            user_id="user_fixture",
        ),
        "run_record": run_record.project_legacy_record(
            copy.deepcopy(data["run_record"]["record"]),
        ),
        "runlog_jsonl": runlog.project_legacy_runlog(
            _runlog_payload(data), tenant_id="tenant_fixture", user_id="user_fixture",
        ),
        "runlog_db": runlog.project_legacy_runlog(
            _runlog_payload(data),
            tenant_id="tenant_fixture",
            user_id="user_fixture",
            source="harness_db",
        ),
    }


def _loss_report(events: list[dict]) -> dict:
    fields = Counter()
    codes = Counter()
    for event in events:
        for loss in event["origin"]["losses"]:
            codes[loss["code"]] += 1
            fields[loss["source_path"]] += 1
    return {
        "events": len(events),
        "losses_by_code": dict(sorted(codes.items())),
        "losses_by_source_path": dict(sorted(fields.items())),
    }


def test_all_legacy_sources_are_deterministic_and_schema_valid_on_two_passes() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    first = _migrate(data)
    second = _migrate(copy.deepcopy(data))
    assert first == second
    validator = Draft202012Validator(
        json.loads(SCHEMA.read_text(encoding="utf-8")),
        format_checker=FormatChecker(),
    )
    for source, events in first.items():
        assert events, source
        for event in events:
            assert not list(validator.iter_errors(event)), (source, event["event_id"])
            assert event["request_hash"] == run_events.trace_request_hash(event)
            assert event["origin"]["kind"] == "legacy_migration"
            assert event["turn_id"] is None
            assert event["working_set_revision"] is None
        by_trace: dict[str, list[int]] = {}
        for event in events:
            by_trace.setdefault(event["trace_id"], []).append(event["seq"])
        for seqs in by_trace.values():
            assert seqs == list(range(1, len(seqs) + 1))


def test_fixture_coverage_and_conservative_execution_mapping() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    migrated = _migrate(data)
    source_types = {record["type"] for record in data["run_events"]["records"]}
    assert len(source_types) == data["coverage"]["run_event_type_count"] == 52
    assert len(migrated["run_events"]) == 52
    assert {step["status"] for step in data["run_record"]["record"]["steps"]} == set(
        data["coverage"]["run_record_step_states"],
    )
    assert {event["type"] for event in data["runlog"]["spool_events"]} == set(
        data["coverage"]["runlog_spool_types"],
    )
    plan_executed = next(
        event for event in migrated["run_events"]
        if event["origin"]["source_id"] == "evt_legacy031"
    )
    assert plan_executed["event_type"] != "executed"
    assert "plan_execution_ambiguous" in {
        loss["code"] for loss in plan_executed["origin"]["losses"]
    }
    for event in migrated["run_record"]:
        if event["origin"]["source_id"].startswith("run_legacy041/plan_only") or \
                event["origin"]["source_id"].startswith("run_legacy041/active"):
            assert event["event_type"] == "planned"


def test_field_loss_report_covers_every_source_and_never_turns_unknown_into_zero() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    migrated = _migrate(data)
    reports = {source: _loss_report(events) for source, events in migrated.items()}
    required_codes = {
        "turn_id_unavailable",
        "working_set_revision_unavailable",
        "idempotency_key_synthesized",
        "occurred_at_approximated",
        "prompt_or_raw_payload_already_dropped",
    }
    for source, report in reports.items():
        assert report["events"] > 0
        assert required_codes <= set(report["losses_by_code"]), source
        assert report["losses_by_source_path"]
    assert "plan_execution_ambiguous" in reports["run_events"]["losses_by_code"]
    assert "tenant_user_from_import_context" in reports["runlog_jsonl"]["losses_by_code"]
    assert "tenant_user_from_import_context" not in reports["runlog_db"]["losses_by_code"]
    assert "sequence_scope_changed" in reports["runlog_db"]["losses_by_code"]

    def walk(value) -> None:
        if isinstance(value, dict):
            unknown = set(value.get("unknown_dimensions") or [])
            for dimension in unknown:
                assert value.get(dimension) is None
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(migrated)
