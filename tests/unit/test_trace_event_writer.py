"""041 T004：唯一 TraceEvent writer 的确定性单元门。"""
from __future__ import annotations

import copy
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.platform.db import Database

EXAMPLES = (
    Path(__file__).resolve().parents[2]
    / "specs/041-run-trace-single-source/contracts/examples"
)


def _digest(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _example(group: str, filename: str) -> dict:
    return json.loads((EXAMPLES / group / filename).read_text(encoding="utf-8"))


def _command(group: str, filename: str) -> dict:
    event = _example(group, filename)
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    return event


def _append(db: Database, event: dict, *, tenant_id: str = "tenant_demo", user_id: str = "user_demo") -> dict:
    return run_events.append_trace_event(db, tenant_id=tenant_id, user_id=user_id, event=event)


def _planned_execution(db: Database) -> tuple[dict, dict]:
    planned = _append(db, _command("valid", "001-planned.json"))
    executed_command = _command("valid", "002-executed.json")
    executed_command["caused_by_event_id"] = planned["event_id"]
    executed = _append(db, executed_command)
    return planned, executed


def test_writer_allocates_identity_seq_and_atomically_advances_head(tmp_path: Path) -> None:
    db = Database(tmp_path / "writer.db")
    command = _command("valid", "001-planned.json")
    command["request_hash"] = run_events.trace_request_hash(command)

    event = _append(db, command)
    assert event["event_id"].startswith("evt_")
    assert event["event_id"] != "evt_demo_planned_001"
    assert event["seq"] == 1
    assert event["recorded_at"]
    assert event["request_hash"] == run_events.trace_request_hash(command)
    head = dict(db.one("SELECT * FROM agent_trace_heads WHERE trace_id='trc_demo_001'"))
    assert head["last_seq"] == 1
    assert (head["tenant_id"], head["user_id"]) == ("tenant_demo", "user_demo")

    with pytest.raises(run_events.TraceEventError) as denied:
        bad = _command("valid", "001-planned.json")
        bad["idempotency_key"] = "caller.seq.not.allowed"
        bad["seq"] = 99
        _append(db, bad)
    assert denied.value.code == "server_owned_field"
    assert int(dict(db.one("SELECT last_seq FROM agent_trace_heads WHERE trace_id='trc_demo_001'"))["last_seq"]) == 1


def test_same_key_same_canonical_request_replays_and_conflict_consumes_no_seq(tmp_path: Path) -> None:
    db = Database(tmp_path / "idempotent.db")
    command = _command("valid", "001-planned.json")
    first = _append(db, command)
    replay = _append(db, copy.deepcopy(command))
    assert (replay["event_id"], replay["seq"], replay["recorded_at"]) == (
        first["event_id"], first["seq"], first["recorded_at"],
    )

    conflict = copy.deepcopy(command)
    conflict["payload"]["requested_args"]["frame_count"] = 8
    conflict["payload"]["requested_args_hash"] = _digest(conflict["payload"]["requested_args"])
    with pytest.raises(run_events.TraceEventError) as rejected:
        _append(db, conflict)
    assert rejected.value.code == "idempotency_conflict"
    assert int(dict(db.one("SELECT COUNT(*) AS n FROM agent_run_events WHERE trace_id='trc_demo_001'"))["n"]) == 1
    assert int(dict(db.one("SELECT last_seq FROM agent_trace_heads WHERE trace_id='trc_demo_001'"))["last_seq"]) == 1

    executed = _command("valid", "002-executed.json")
    executed["caused_by_event_id"] = first["event_id"]
    assert _append(db, executed)["seq"] == 2


def test_concurrent_retries_and_appends_share_one_atomic_head(tmp_path: Path) -> None:
    db = Database(tmp_path / "concurrent.db")
    command = _command("valid", "001-planned.json")
    with ThreadPoolExecutor(max_workers=8) as pool:
        replayed = list(pool.map(lambda _: _append(db, copy.deepcopy(command)), range(8)))
    assert {item["event_id"] for item in replayed} == {replayed[0]["event_id"]}
    assert {item["seq"] for item in replayed} == {1}

    commands = []
    for index in range(12):
        item = _command("valid", "001-planned.json")
        item["invocation_id"] = f"call_parallel_{index}"
        item["idempotency_key"] = f"demo.parallel.planned.{index}"
        commands.append(item)
    with ThreadPoolExecutor(max_workers=6) as pool:
        appended = list(pool.map(lambda item: _append(db, item), commands))
    assert sorted(item["seq"] for item in appended) == list(range(2, 14))
    head = dict(db.one("SELECT last_seq FROM agent_trace_heads WHERE trace_id='trc_demo_001'"))
    assert int(head["last_seq"]) == 13
    stored_seq = [
        int(dict(row)["seq"])
        for row in db.query("SELECT seq FROM agent_run_events WHERE trace_id='trc_demo_001' ORDER BY seq")
    ]
    assert stored_seq == list(range(1, 14))


def test_lifecycle_validates_causation_and_attempt_state(tmp_path: Path) -> None:
    db = Database(tmp_path / "lifecycle.db")
    planned, executed = _planned_execution(db)

    observed_command = _command("valid", "003-observed.json")
    observed_command["caused_by_event_id"] = executed["event_id"]
    observed_command["payload"]["executed_event_id"] = executed["event_id"]
    observed = _append(db, observed_command)

    finished_command = _command("valid", "004-finished-invocation.json")
    finished_command["caused_by_event_id"] = observed["event_id"]
    finished = _append(db, finished_command)
    assert [event["seq"] for event in (planned, executed, observed, finished)] == [1, 2, 3, 4]

    duplicate_finish = copy.deepcopy(finished_command)
    duplicate_finish["idempotency_key"] = "demo.zoom.finished.duplicate"
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, duplicate_finish)
    assert denied.value.code == "invalid_trace_transition"

    revised_command = _command("valid", "005-revised.json")
    revised_command["caused_by_event_id"] = observed["event_id"]
    revised_command["payload"]["supersedes_event_ids"] = [planned["event_id"]]
    assert _append(db, revised_command)["seq"] == 5


def test_observed_requires_an_existing_matching_executed_and_failed_append_leaves_no_hole(tmp_path: Path) -> None:
    db = Database(tmp_path / "causation.db")
    _planned_execution(db)
    bad = _command("valid", "003-observed.json")
    bad["caused_by_event_id"] = "evt_does_not_exist"
    bad["payload"]["executed_event_id"] = "evt_does_not_exist"
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, bad)
    assert denied.value.code == "invalid_trace_causation"

    following = _command("valid", "004-finished-invocation.json")
    # 使用真实 executed 作为直接原因；缺 observed 不妨碍 invocation 失败/成功留账。
    executed = dict(db.one("SELECT event_id FROM agent_run_events WHERE type='executed'"))
    following["caused_by_event_id"] = executed["event_id"]
    assert _append(db, following)["seq"] == 3


def test_pre_execution_rejection_is_terminal_for_that_attempt(tmp_path: Path) -> None:
    db = Database(tmp_path / "rejected.db")
    planned_command = _command("valid", "001-planned.json")
    planned_command.update({
        "trace_id": "trc_reject_001", "run_id": "run_reject_001", "turn_id": "turn_reject_001",
        "invocation_id": "call_write_001", "working_set_revision": 3,
        "idempotency_key": "demo.write.planned.v1",
    })
    planned_command["payload"]["permission"] = "write"
    planned_command["payload"]["confirmation"] = {
        "required": True, "status": "approved", "confirmed_by": "user_demo",
        "confirmed_at": "2026-11-16T02:00:00Z", "reason_code": None,
    }
    planned = _append(db, planned_command)

    rejected_command = _command("valid", "006-rejected-pre-execution.json")
    rejected_command["caused_by_event_id"] = planned["event_id"]
    _append(db, rejected_command)

    executed_command = _command("valid", "002-executed.json")
    executed_command.update({
        "trace_id": "trc_reject_001", "run_id": "run_reject_001", "turn_id": "turn_reject_001",
        "invocation_id": "call_write_001", "working_set_revision": 3,
        "idempotency_key": "demo.write.executed.after.reject", "caused_by_event_id": planned["event_id"],
    })
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, executed_command)
    assert denied.value.code == "invalid_trace_transition"


def test_nested_secret_and_non_finite_numbers_fail_closed_without_head(tmp_path: Path) -> None:
    db = Database(tmp_path / "security.db")
    unsafe = _command("valid", "001-planned.json")
    unsafe["payload"]["requested_args"]["nested"] = {"credentials": {"api_key": "synthetic-not-a-secret"}}
    unsafe["payload"]["requested_args_hash"] = _digest(unsafe["payload"]["requested_args"])
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, unsafe)
    assert denied.value.code == "unsafe_trace_payload"
    assert "synthetic-not-a-secret" not in str(denied.value)
    assert db.one("SELECT * FROM agent_trace_heads WHERE trace_id='trc_demo_001'") is None
    assert db.query("SELECT * FROM agent_run_events WHERE trace_id='trc_demo_001'") == []

    non_finite = _command("valid", "001-planned.json")
    non_finite["payload"]["requested_args"]["start_s"] = float("nan")
    with pytest.raises(run_events.TraceEventError) as invalid:
        _append(db, non_finite)
    assert invalid.value.code in {"unsafe_trace_payload", "invalid_canonical_json"}


def test_unknown_cost_cannot_be_written_as_zero(tmp_path: Path) -> None:
    db = Database(tmp_path / "cost.db")
    _, executed = _planned_execution(db)
    finished = _command("valid", "004-finished-invocation.json")
    finished["caused_by_event_id"] = executed["event_id"]
    usage = finished["payload"]["actual_cost"]["entries"][0]["usage"]
    usage["input_tokens"] = 0
    usage["unknown_dimensions"] = ["input_tokens"]
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, finished)
    assert denied.value.code == "invalid_trace_semantics"
    assert any(item.startswith("usage_unknown_not_zero:") for item in denied.value.details)


def test_late_revision_regression_is_rejected_before_any_write(tmp_path: Path) -> None:
    db = Database(tmp_path / "late.db")
    late = _command("valid", "007-late-rejected.json")
    late["payload"]["late_result"]["current_working_set_revision"] = 6
    with pytest.raises(run_events.TraceEventError) as denied:
        _append(db, late)
    assert denied.value.code == "invalid_trace_semantics"
    assert "revision_regression" in denied.value.details
    assert db.query("SELECT * FROM agent_run_events") == []


def _graph_planned(invocation_id: str, parent_id: str | None, seq: int) -> dict:
    event = _command("valid", "001-planned.json")
    event.update({
        "event_id": f"evt_graph_{seq}", "seq": seq, "invocation_id": invocation_id,
        "parent_invocation_id": parent_id, "idempotency_key": f"demo.graph.planned.{seq}",
    })
    return event


@pytest.mark.parametrize("parents", [
    {"call_a": "call_b", "call_b": "call_a"},
    {"call_a": "call_b", "call_b": "call_c", "call_c": "call_a"},
], ids=["A<->B", "A->B->C->A"])
def test_parent_invocation_cycle_is_rejected(parents: dict[str, str]) -> None:
    existing = [
        _graph_planned(invocation_id, parent_id, index)
        for index, (invocation_id, parent_id) in enumerate(parents.items(), start=1)
    ]
    candidate = _graph_planned("call_new", "call_a", len(existing) + 1)
    with pytest.raises(run_events.TraceEventError) as denied:
        run_events._validate_trace_transition(candidate, existing)
    assert denied.value.code == "invalid_trace_causation"


def test_parent_invocation_chain_rejects_missing_ancestor() -> None:
    existing = [_graph_planned("call_a", "call_missing", 1)]
    candidate = _graph_planned("call_new", "call_a", 2)
    with pytest.raises(run_events.TraceEventError) as denied:
        run_events._validate_trace_transition(candidate, existing)
    assert denied.value.code == "invalid_trace_causation"


def test_parent_invocation_chain_accepts_acyclic_ancestors() -> None:
    existing = [
        _graph_planned("call_c", None, 1),
        _graph_planned("call_b", "call_c", 2),
        _graph_planned("call_a", "call_b", 3),
    ]
    candidate = _graph_planned("call_new", "call_a", 4)
    assert run_events._validate_trace_transition(candidate, existing) is None
