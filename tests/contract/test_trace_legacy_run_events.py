"""041 T014：reasoning.run_event@1 的单向、确定、保守只读投影。"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.platform.db import Database

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = json.loads((ROOT / "tests/fixtures/trace/legacy_records.json").read_text(encoding="utf-8"))
SCHEMA = json.loads(
    (ROOT / "specs/041-run-trace-single-source/contracts/trace-event.schema.json")
    .read_text(encoding="utf-8"),
)
OWNER = {"tenant_id": "tenant_fixture", "user_id": "user_fixture"}


def _project(records: list[dict] | None = None) -> list[dict]:
    return run_events.project_legacy_run_events(
        copy.deepcopy(records if records is not None else FIXTURE["run_events"]["records"]),
        **OWNER,
    )


def test_all_52_legacy_types_are_deterministic_schema_valid_and_loss_explicit() -> None:
    records = FIXTURE["run_events"]["records"]
    assert {item["type"] for item in records} == run_events.EVENT_TYPES
    assert len(records) == FIXTURE["coverage"]["run_event_type_count"] == 56
    first = _project()
    assert first == _project(), "同一旧快照重复投影必须逐字段一致"
    assert [item["seq"] for item in first] == list(range(1, 57))
    assert len({item["event_id"] for item in first}) == 56
    validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
    for source, projected in zip(records, first, strict=True):
        errors = list(validator.iter_errors(projected))
        assert not errors, f"{source['type']}: " + "; ".join(error.message for error in errors)
        assert projected["turn_id"] is None
        assert projected["working_set_revision"] is None
        assert projected["origin"]["kind"] == "legacy_migration"
        assert projected["origin"]["source"] == "agent_run_events"
        assert projected["origin"]["source_id"] == source["event_id"]
        assert projected["origin"]["source_run_id"] == source["run_id"]
        assert projected["origin"]["source_seq"] == source["seq"]
        losses = {loss["code"] for loss in projected["origin"]["losses"]}
        assert {
            "turn_id_unavailable", "working_set_revision_unavailable",
            "idempotency_key_synthesized", "occurred_at_approximated",
            "prompt_or_raw_payload_already_dropped",
        } <= losses
        assert projected["request_hash"] == run_events.trace_request_hash(projected)


def test_plan_executed_name_and_window_summaries_never_become_execution() -> None:
    source = FIXTURE["run_events"]["records"][30]
    assert source["type"] == "plan_executed"
    projected = _project([source])[0]
    assert projected["event_type"] in {"planned", "revised"}
    assert projected["event_type"] != "executed"
    assert projected["invocation_id"] is None or projected["invocation_id"].startswith("call_legacy_")
    losses = {loss["code"] for loss in projected["origin"]["losses"]}
    assert "plan_execution_ambiguous" in losses
    assert "actual_arguments_unavailable" in losses
    assert projected["working_set_revision"] is None


def test_cost_coverage_and_terminal_status_stay_unknown_or_lossy_not_zero() -> None:
    projected = {item["origin"]["source_id"]: item for item in _project()}
    completed = projected["evt_legacy026"]
    assert completed["event_type"] == "finished"
    assert completed["payload"]["scope"] == "run"
    assert completed["payload"]["status"] == "succeeded"
    assert completed["payload"]["actual_cost"] is None
    degraded = projected["evt_legacy027"]
    assert degraded["payload"]["status"] == "partial"
    assert degraded["payload"]["terminal_reason"] is not None

    model = projected["evt_legacy021"]
    assert model["payload"]["scope"] == "invocation"
    assert model["payload"]["started_at"] is None
    assert model["payload"]["actual_cost"] is None
    assert "actual_cost_unavailable" in {loss["code"] for loss in model["origin"]["losses"]}

    observation = projected["evt_legacy018"]
    assert observation["event_type"] == "observed"
    assert observation["payload"]["executed_event_id"] is None
    assert observation["payload"]["observations"][0]["evidence"]["id"] == "obs_fixture001"
    assert observation["payload"]["coverage_delta"] == []
    assert "coverage_unavailable" in {loss["code"] for loss in observation["origin"]["losses"]}

    cost = projected["evt_legacy022"]
    assert cost["event_type"] == "revised"
    assert "cost_attribution_unavailable" in {loss["code"] for loss in cost["origin"]["losses"]}
    plan_update = projected["evt_legacy006"]
    assert plan_update["payload"]["from_revision"] is None
    assert plan_update["payload"]["to_revision"] is None


def test_unknown_legacy_type_is_reported_not_dropped_or_guessed() -> None:
    unknown = copy.deepcopy(FIXTURE["run_events"]["records"][0])
    unknown["type"] = "future.unknown.execution"
    with pytest.raises(run_events.TraceEventError) as denied:
        _project([unknown])
    assert denied.value.code == "legacy_mapping_unsupported"


def test_legacy_payload_never_reintroduces_filtered_secret_or_signed_url() -> None:
    source = copy.deepcopy(FIXTURE["run_events"]["records"][0])
    source["payload"] = {
        "status": "queued",
        "prompt": "synthetic-raw-prompt",
        "nested": {"api_key": "synthetic-not-a-secret"},
        "message": "https://user:pass@example.invalid/x?X-Amz-Signature=synthetic",
    }
    projected = _project([source])[0]
    serialized = json.dumps(projected, ensure_ascii=False)
    assert "synthetic-raw-prompt" not in serialized
    assert "synthetic-not-a-secret" not in serialized
    assert "X-Amz-Signature" not in serialized
    assert "user:pass" not in serialized
    assert "prompt_or_raw_payload_already_dropped" in {
        loss["code"] for loss in projected["origin"]["losses"]
    }


def test_db_legacy_reader_scopes_owner_pages_after_seq_and_never_rewrites_rows(tmp_path: Path) -> None:
    db = Database(tmp_path / "legacy.db")
    records = FIXTURE["run_events"]["records"]
    with db.tx() as cur:
        for item in records:
            cur.execute(
                "INSERT INTO agent_run_events (event_id, run_id, tenant_id, user_id, seq, type,"
                " round_index, payload_json, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    item["event_id"], item["run_id"], OWNER["tenant_id"], OWNER["user_id"],
                    item["seq"], item["type"], item["round_index"],
                    json.dumps(item["payload"], ensure_ascii=False), item["created_at"],
                ),
            )
    before = [dict(row) for row in db.query("SELECT * FROM agent_run_events ORDER BY seq")]
    events = run_events.read_legacy_trace(db, **OWNER, run_id="run_legacy041")
    assert len(events) == 56
    paged = run_events.read_legacy_trace(db, **OWNER, run_id="run_legacy041", after_seq=30)
    assert [item["seq"] for item in paged] == list(range(31, 57))
    assert [dict(row) for row in db.query("SELECT * FROM agent_run_events ORDER BY seq")] == before
    for tenant_id, user_id in (("tenant_other", "user_fixture"), ("tenant_fixture", "user_other")):
        with pytest.raises(run_events.TraceNotFound):
            run_events.read_legacy_trace(
                db, tenant_id=tenant_id, user_id=user_id, run_id="run_legacy041",
            )
    with pytest.raises(run_events.TraceNotFound):
        run_events.read_legacy_trace(db, **OWNER, run_id="run_does_not_exist")
