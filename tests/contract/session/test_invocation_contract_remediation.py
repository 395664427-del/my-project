"""043 contract remediation: execution cost, late plans and spend approval."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.platform.db import Database

ROOT = Path(__file__).resolve().parents[3]
VALID = ROOT / "specs/041-run-trace-single-source/contracts/examples/valid"
SCHEMA_PATH = ROOT / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json"


def _command(filename: str) -> dict:
    event = json.loads((VALID / filename).read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _projection(tmp_path: Path) -> dict:
    db = Database(tmp_path / "contract-remediation.db")
    commands = [_command(name) for name in (
        "001-planned.json", "002-executed.json", "003-observed.json",
        "004-finished-invocation.json",
    )]
    commands[0]["payload"]["permission"] = "read"
    commands[0]["payload"]["planned_cost"]["estimated_budget_left"] = copy.deepcopy(
        commands[0]["payload"]["planned_cost"]["estimated_usage"],
    )
    appended = []
    for index, command in enumerate(commands):
        if index:
            command["caused_by_event_id"] = appended[-1]["event_id"]
        if index == 2:
            command["payload"]["executed_event_id"] = appended[-1]["event_id"]
        appended.append(run_events.append_trace_event(
            db, tenant_id="tenant_demo", user_id="user_demo", event=command,
        ))
    return run_events.tool_invocation_projection(
        appended,
        invocation_id="call_zoom_001",
        investigation_id="inv_demo",
        question_id="q_demo",
        gap_kind="time",
    )


@pytest.fixture(scope="module")
def validator() -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _errors(validator: Draft202012Validator, value: dict) -> list:
    return list(validator.iter_errors(value))


def test_executing_may_have_no_cost_entries_yet(
    tmp_path: Path, validator: Draft202012Validator,
) -> None:
    value = _projection(tmp_path)
    value["execution_status"] = "executing"
    value["execution"].update({
        "ended_at": None,
        "cost_entry_ids": [],
        "late_result_status": "not_late",
        "error": None,
    })
    value["invocation_event_refs"]["finished_event_id"] = None
    assert not _errors(validator, value)


def test_terminal_requires_cost_but_late_plan_may_be_superseded(
    tmp_path: Path, validator: Draft202012Validator,
) -> None:
    value = _projection(tmp_path)
    value["execution"]["cost_entry_ids"] = []
    assert _errors(validator, value)

    value = _projection(tmp_path)
    value["plan_status"] = "superseded"
    value["execution_status"] = "late_rejected"
    value["execution"]["late_result_status"] = "rejected_superseded"
    value["execution"]["error"] = {
        "code": "superseded_after_start",
        "text": {"zh": "结果返回前计划已被取代。", "en": "The plan was superseded before the result arrived."},
        "evidence_ids": [],
    }
    assert not _errors(validator, value)


def test_unknown_spend_requires_matching_approval(
    tmp_path: Path, validator: Draft202012Validator,
) -> None:
    value = _projection(tmp_path)
    value["permission"] = "spend"
    value["spend_policy"] = {
        "policy_ref": "spend-policy@1",
        "threshold_amount": None,
        "estimated_amount": None,
        "threshold_exceeded": True,
        "currency": None,
        "balance_state": "unknown",
        "approval_ref": None,
        "approval_kind": None,
    }
    assert _errors(validator, value)

    value["confirmation"] = {
        "required": True,
        "status": "approved",
        "confirmed_by": "user_demo",
        "confirmed_at": "2026-11-16T02:00:00Z",
        "reason_code": "cost_approved",
    }
    value["spend_policy"].update({
        "threshold_amount": 1.0,
        "estimated_amount": 0.5,
        "threshold_exceeded": False,
        "currency": "USD",
        "balance_state": "known",
        "approval_ref": "approval_demo_config_hash",
        "approval_kind": "user",
    })
    assert not _errors(validator, value)

    over_threshold = copy.deepcopy(value)
    over_threshold["spend_policy"]["threshold_exceeded"] = True
    over_threshold["confirmation"] = {
        "required": False,
        "status": "not_required",
        "confirmed_by": None,
        "confirmed_at": None,
        "reason_code": None,
    }
    assert _errors(validator, over_threshold)
