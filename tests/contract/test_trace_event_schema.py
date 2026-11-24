"""041 offline TraceEvent contract and legacy-fixture coverage gates.

The schema gate reuses the standalone synthetic contract. Fixture coverage imports
only legacy enum/status constants; it never invokes a writer, model, media, server,
or credential path.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
import runpy
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events, run_record
from panoptes.agent.harness import runlog


ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = ROOT / "specs/041-run-trace-single-source/contracts"
VALIDATOR_PATH = CONTRACTS / "validate_examples.py"
SCHEMA_PATH = CONTRACTS / "trace-event.schema.json"
VALID_DIR = CONTRACTS / "examples/valid"
INVALID_DIR = CONTRACTS / "examples/invalid"
LEGACY_FIXTURE_PATH = ROOT / "tests/fixtures/trace/legacy_records.json"
RUN_RECORD_SCHEMA_PATH = ROOT / "specs/011-agentic-video-platform/contracts/run-record.schema.json"

EXPECTED_VALID = (
    "001-planned.json",
    "002-executed.json",
    "003-observed.json",
    "004-finished-invocation.json",
    "005-revised.json",
    "006-rejected-pre-execution.json",
    "007-late-rejected.json",
    "008-legacy-finished.json",
)
EXPECTED_INVALID = {
    "planned-masquerading-as-executed.json": "jsonschema",
    "executed-missing-actual-args.json": "jsonschema",
    "unsafe-nested-secret.json": "jsonschema",
    "late-rejected-merge-policy.json": "jsonschema",
    "late-rejected-revision-regression.json": "revision_regression",
    "unknown-cost-zero.json": "usage_unknown_not_zero",
    "missing-tenant.json": "jsonschema",
}
EXPECTED_STEP_STATES = {"pending", "running", "succeeded", "failed", "skipped", "degraded"}
EXPECTED_SPOOL_TYPES = {"run_start", "step", "decision", "run_end"}

pytestmark = pytest.mark.contract


@pytest.fixture(scope="module")
def offline_gate() -> dict[str, Any]:
    """Execute the standalone gate without importing product writer code or writing bytecode."""
    return runpy.run_path(str(VALIDATOR_PATH))


@pytest.fixture(scope="module")
def schema(offline_gate: dict[str, Any]) -> dict[str, Any]:
    return offline_gate["load_json"](SCHEMA_PATH)


@pytest.fixture(scope="module")
def validator(schema: dict[str, Any]) -> Draft202012Validator:
    return Draft202012Validator(schema, format_checker=_format_checker())


def _format_checker() -> FormatChecker:
    """Install the optional RFC3339 gate even in a minimal jsonschema installation."""
    checker = FormatChecker()

    @checker.checks("date-time")
    def is_rfc3339(value: object) -> bool:
        if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})",
            value,
        ):
            return False
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00").replace("z", "+00:00"))
        except ValueError:
            return False
        return parsed.tzinfo is not None and parsed.utcoffset() is not None

    return checker


@pytest.fixture(scope="module")
def legacy_fixture() -> dict[str, Any]:
    return json.loads(LEGACY_FIXTURE_PATH.read_text(encoding="utf-8"))


def _error_summary(errors: list[Any]) -> str:
    return "; ".join(f"{list(error.absolute_path)}: {error.message}" for error in errors)


def test_schema_meta_validation_and_example_manifest(
    schema: dict[str, Any], offline_gate: dict[str, Any]
) -> None:
    Draft202012Validator.check_schema(schema)
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert tuple(path.name for path in sorted(VALID_DIR.glob("*.json"))) == EXPECTED_VALID
    assert {path.name for path in INVALID_DIR.glob("*.json")} == set(EXPECTED_INVALID)
    # Keep the standalone script and pytest gate on the same stated rejection reasons.
    assert offline_gate["INVALID_EXPECT"] == EXPECTED_INVALID


@pytest.mark.parametrize(
    "path",
    [VALID_DIR / name for name in EXPECTED_VALID],
    ids=EXPECTED_VALID,
)
def test_valid_example(
    path: Path, validator: Draft202012Validator, offline_gate: dict[str, Any]
) -> None:
    event = offline_gate["load_json"](path)
    schema_errors = list(validator.iter_errors(event))
    semantic_errors = offline_gate["semantic_errors"](event)

    assert not schema_errors, _error_summary(schema_errors)
    assert semantic_errors == []
    assert event["request_hash"] == offline_gate["request_digest"](event)


def test_valid_examples_cover_every_event_type_and_legacy_origin(offline_gate: dict[str, Any]) -> None:
    events = [offline_gate["load_json"](VALID_DIR / name) for name in EXPECTED_VALID]
    assert {event["event_type"] for event in events} == {
        "planned", "rejected", "executed", "observed", "revised", "finished",
    }
    assert any(event["origin"]["kind"] == "legacy_migration" for event in events)


@pytest.mark.parametrize(
    "path",
    [INVALID_DIR / name for name in sorted(EXPECTED_INVALID)],
    ids=sorted(EXPECTED_INVALID),
)
def test_invalid_example_is_rejected_for_its_stated_reason(
    path: Path, validator: Draft202012Validator, offline_gate: dict[str, Any]
) -> None:
    event = offline_gate["load_json"](path)
    # Match the standalone gate: a stale placeholder hash must not be the accidental
    # reason a negative fixture passes.
    event["request_hash"] = offline_gate["request_digest"](event)
    schema_errors = list(validator.iter_errors(event))
    semantic_errors = offline_gate["semantic_errors"](event)
    expected = EXPECTED_INVALID[path.name]

    if expected == "jsonschema":
        assert schema_errors, f"{path.name} unexpectedly passed JSON Schema"
    else:
        assert not schema_errors, (
            f"{path.name} should reach semantic validation, got {_error_summary(schema_errors)}"
        )
        assert any(
            item == expected or item.startswith(expected + ":") for item in semantic_errors
        ), f"expected {expected}, got {semantic_errors}"


def test_format_checker_rejects_invalid_and_naive_datetimes(
    validator: Draft202012Validator, offline_gate: dict[str, Any]
) -> None:
    for bad_value in ("not-a-date-time", "2026-11-16T02:00:00"):
        event = offline_gate["load_json"](VALID_DIR / "001-planned.json")
        event["occurred_at"] = bad_value
        event["request_hash"] = offline_gate["request_digest"](event)
        errors = list(validator.iter_errors(event))
        assert any(
            error.validator == "format" and list(error.absolute_path) == ["occurred_at"]
            for error in errors
        ), bad_value


def test_canonical_json_profile_has_stable_utf8_bytes_and_digest(offline_gate: dict[str, Any]) -> None:
    value = {"z": "视频", "a": [1, {"b": True}]}
    expected_bytes = b'{"a":[1,{"b":true}],"z":"\xe8\xa7\x86\xe9\xa2\x91"}'

    assert offline_gate["canonical_bytes"](value) == expected_bytes
    assert offline_gate["canonical_bytes"]({"a": [1, {"b": True}], "z": "视频"}) == expected_bytes
    assert offline_gate["digest"](value) == "sha256:" + hashlib.sha256(expected_bytes).hexdigest()
    with pytest.raises(ValueError):
        offline_gate["digest"]({"not_finite": float("nan")})


def test_request_hash_excludes_only_server_fields_and_detects_mutation(
    offline_gate: dict[str, Any]
) -> None:
    event = offline_gate["load_json"](VALID_DIR / "001-planned.json")
    original = offline_gate["request_digest"](event)
    changed_server_fields = copy.deepcopy(event)
    changed_server_fields.update({
        "event_id": "evt_server_assigned_other",
        "seq": 999,
        "recorded_at": "2026-11-16T03:00:00Z",
        "request_hash": "sha256:" + "0" * 64,
    })
    assert offline_gate["request_digest"](changed_server_fields) == original

    changed_fact = copy.deepcopy(event)
    changed_fact["payload"]["requested_args"]["start_s"] = 11.0
    assert offline_gate["request_digest"](changed_fact) != original


def test_legacy_run_event_fixture_covers_the_current_registry_exactly(
    legacy_fixture: dict[str, Any]
) -> None:
    records = legacy_fixture["run_events"]["records"]
    event_types = [record["type"] for record in records]

    assert len(records) == 56
    assert len(event_types) == len(set(event_types))
    assert set(event_types) == run_events.EVENT_TYPES
    assert [record["seq"] for record in records] == list(range(1, 57))
    assert len({record["event_id"] for record in records}) == len(records)

    public_fields = {
        "schema_version", "event_id", "run_id", "seq", "type", "round_index", "payload", "created_at",
    }
    for record in records:
        assert set(record) == public_fields
        assert record["schema_version"] == "reasoning.run_event@1"
        assert set(record["payload"]) <= run_events.SAFE_PAYLOAD_KEYS
        assert all(
            len(json.dumps(value, ensure_ascii=False, default=str)) <= 12000
            for value in record["payload"].values()
        )
        if record["type"] in run_events.NULL_ROUND_TYPES:
            assert record["round_index"] is None
        if record["type"] in run_events.REQUIRED_ROUND_TYPES:
            assert record["round_index"] >= 1


def test_legacy_run_record_fixture_matches_011_schema_and_all_step_states(
    legacy_fixture: dict[str, Any]
) -> None:
    schema = json.loads(RUN_RECORD_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    record = legacy_fixture["run_record"]["record"]
    errors = list(validator.iter_errors(record))
    assert not errors, _error_summary(errors)

    schema_states = set(schema["$defs"]["stepRun"]["properties"]["status"]["enum"])
    actual_states = {step["status"] for step in record["steps"]}
    assert schema_states == EXPECTED_STEP_STATES
    assert actual_states == EXPECTED_STEP_STATES
    assert {step["status"] for step in record["plan"]["steps"]} == EXPECTED_STEP_STATES
    assert run_record._STEP_TERMINAL == {"succeeded", "failed", "skipped", "degraded"}
    assert "prompt" not in record["plan"].get("reasoning", {})


def test_legacy_runlog_fixture_covers_spool_and_db_shapes(
    legacy_fixture: dict[str, Any]
) -> None:
    spool = legacy_fixture["runlog"]["spool_events"]
    assert [event["type"] for event in spool] == ["run_start", "step", "decision", "run_end"]
    assert {event["type"] for event in spool} == EXPECTED_SPOOL_TYPES
    assert all("ts" in event for event in spool)

    run_start = spool[0]["run"]
    assert set(spool[0]) == {"type", "run", "ts"}
    assert set(run_start) == {
        "id", "role", "engine_path", "tenant_id", "user_id", "task_id", "conversation_id",
        "sdk_version", "model", "model_tier", "prompt_version", "pack", "status",
        "failure_reason", "usage", "started_at", "ended_at",
    }
    assert run_start["status"] in runlog.VALID_STATUS
    assert set(spool[1]) == {
        "type", "run_id", "kind", "name", "stage", "status", "latency_ms", "cost_tokens",
        "cost_kind", "summary", "error", "payload", "ts",
    }
    assert spool[1]["kind"] in runlog.VALID_STEP_KIND
    assert set(spool[2]) == {
        "type", "run_id", "stage", "subject", "decision", "reason", "triggers", "from_tier",
        "to_tier", "evidence", "ts",
    }
    assert set(spool[3]) == {"type", "run_id", "status", "failure_reason", "usage", "ts"}
    assert spool[3]["status"] in runlog.VALID_STATUS
    assert spool[3]["usage"] == {"usage_available": False}

    db_rows = legacy_fixture["runlog"]["db_rows"]
    assert set(db_rows) == {"agent_runs", "agent_steps", "agent_decisions"}
    assert set(db_rows["agent_runs"]) == {
        "id", "tenant_id", "user_id", "task_id", "conversation_id", "role", "engine_path",
        "sdk_version", "model", "model_tier", "prompt_version", "pack", "status",
        "failure_reason", "usage_json", "started_at", "ended_at",
    }
    assert set(db_rows["agent_steps"]) == {
        "id", "run_id", "seq", "kind", "name", "stage", "status", "latency_ms", "cost_tokens",
        "cost_kind", "summary", "error", "payload_json", "created_at",
    }
    assert set(db_rows["agent_decisions"]) == {
        "id", "run_id", "seq", "stage", "subject", "decision", "reason", "triggers_json",
        "from_tier", "to_tier", "evidence_json", "created_at",
    }
    assert db_rows["agent_runs"]["tenant_id"] == legacy_fixture["runlog"]["import_context"]["tenant_id"]
    assert db_rows["agent_runs"]["user_id"] == legacy_fixture["runlog"]["import_context"]["user_id"]
    assert db_rows["agent_runs"]["tenant_id"] != run_start["tenant_id"]
    assert db_rows["agent_runs"]["user_id"] != run_start["user_id"]


def test_legacy_fixture_provenance_and_loss_codes_are_complete(
    legacy_fixture: dict[str, Any], schema: dict[str, Any]
) -> None:
    assert legacy_fixture["fixture"]["synthetic"] is True
    assert legacy_fixture["fixture"]["contains_real_execution_facts"] is False
    assert len(legacy_fixture["field_sources"]) >= 8
    assert all(item["source"] and item["fields"] for item in legacy_fixture["field_sources"])

    allowed_losses = set(schema["$defs"]["Loss"]["properties"]["code"]["enum"])
    for item in legacy_fixture["loss_inventory"]:
        assert item["reason"]
        assert set(item["codes"]) <= allowed_losses

    plan_executed = next(
        record for record in legacy_fixture["run_events"]["records"]
        if record["type"] == "plan_executed"
    )
    assert set(plan_executed["payload"]) == {"planned", "actual", "tool"}
    assert "plan_execution_ambiguous" in legacy_fixture["run_events"]["ambiguous_execution"]
