"""043 T022: compound-skill nested execution, cost and evidence writeback."""
from __future__ import annotations

import json
from pathlib import Path

from panoptes.agent import run_events
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.compound import (
    CompoundSkillExecutor,
    generic_compound_descriptors,
)
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    PlanRequest,
    ToolDescriptor,
    ToolExecutionError,
    ToolInvocationWrapper,
)
from panoptes.platform.db import Database


def _usage(**changes: float | None) -> dict:
    value: dict[str, float | None] = {dimension: 0 for dimension in DIMENSIONS}
    value.update(changes)
    unknown = [dimension for dimension in DIMENSIONS if value[dimension] is None]
    return {**value, "unknown_dimensions": unknown}


def _entry(
    entry_id: str,
    kind: str,
    capability_id: str,
    *,
    model_calls: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> dict:
    model = kind in {"direct_model", "indirect_model"}
    return {
        "entry_id": entry_id,
        "kind": kind,
        "capability_id": capability_id,
        "model_profile_id": "visual-demo" if model else None,
        "prompt_version": "visual@1" if model else None,
        "usage": _usage(
            model_calls=model_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        ),
    }


def _tool(
    capability_id: str,
    handler=None,
    *,
    permission: str = "read",
    empty_args: bool = False,
) -> ToolDescriptor:
    schema = (
        {"type": "object", "additionalProperties": False}
        if empty_args
        else {
            "type": "object",
            "required": ["video_id"],
            "properties": {"video_id": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        }
    )
    return ToolDescriptor(
        capability_id=capability_id,
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        permission=permission,
        input_schema=schema,
        handler=handler,
    )


def _coverage_intent(question_id: str = "q_demo") -> dict:
    return {
        "question_id": question_id,
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": 2.0,
            "timebase_id": "tb_demo",
            "timebase_version": "decoded-v1",
        },
        "roi": {
            "kind": "full_frame",
            "coordinate_space": "not_applicable",
            "bbox": None,
            "polygon": None,
            "frame_width": 1280,
            "frame_height": 720,
            "srid": None,
            "target_entity_ids": [],
            "target_tracklet_ids": [],
        },
        "modality": "visual",
        "max_gap_target_s": 1.0,
        "semantic_required": True,
        "measurement_required": False,
    }


def _request(
    tool: ToolDescriptor,
    key: str,
    *,
    empty_args: bool = False,
    parent_invocation_id: str | None = None,
) -> PlanRequest:
    return PlanRequest(
        working_set_revision=1,
        question_id="q_demo",
        hypothesis_id="hyp_demo",
        capability_id=tool.capability_id,
        arguments={} if empty_args else {"video_id": "v_demo"},
        why={"zh": f"需要执行 {key}。", "en": f"Execute {key} for the current gap."},
        expected_evidence_gain={
            "zh": "补充当前子问题的实际证据。",
            "en": "Add actual evidence for the current sub-question.",
        },
        gap_kind="time",
        estimated_usage=_usage(),
        estimated_budget_left=_usage(model_calls=10, input_tokens=1000),
        coverage_intent=_coverage_intent(),
        idempotency_key=key,
        parent_invocation_id=parent_invocation_id,
    )


def _outcome(
    *,
    observation_id: str | None = None,
    coverage_id: str | None = None,
    cost_entries: list[dict] | None = None,
) -> ExecutionOutcome:
    observations = []
    coverage = []
    if observation_id is not None:
        observations.append({
            "evidence": {
                "kind": "observation",
                "id": observation_id,
                "content_hash": "sha256:" + "3" * 64,
            },
            "observation_type": "visual",
            "source_id": "v_demo",
            "content_hash": "sha256:" + "3" * 64,
            "validity": "valid",
            "semantic_status": "succeeded",
            "typed_payload": {"summary": {"zh": "已取得证据。", "en": "Evidence acquired."}},
            "artifact_refs": [],
        })
    if coverage_id is not None:
        assert observation_id is not None
        coverage.append({
            "coverage_id": coverage_id,
            "question_id": "q_demo",
            "partition": "sampled",
            "window": _coverage_intent()["window"],
            "timestamps": [
                {"t": 0.5, "frame_no": 1, "observation_id": observation_id},
                {"t": 1.5, "frame_no": 2, "observation_id": observation_id},
            ],
            "max_gap_s": 1.0,
            "roi": _coverage_intent()["roi"],
            "modality": "visual",
            "method": {
                "capability_id": "steps.direct",
                "capability_version": "1.0.0",
                "provider_id": "builtin.test",
                "provider_version": "1.0.0",
                "parameters_hash": "sha256:" + "4" * 64,
            },
            "semantic_status": "succeeded",
            "measurement_validity": "not_applicable",
            "evidence_refs": [{"kind": "observation", "id": observation_id}],
            "record_status": "committed",
            "supersedes": [],
            "derivation": "tool_result",
        })
    return ExecutionOutcome(
        observations=tuple(observations),
        coverage_delta=tuple(coverage),
        cost_entries=tuple(cost_entries or []),
        result={"summary": {"zh": "步骤完成。", "en": "Step complete."}},
    )


def _runtime(tmp_path: Path, tools: list[ToolDescriptor], *, revision_provider=None):
    db = Database(tmp_path / "compound.db")
    ledger = BudgetLedger(
        "inv_demo",
        limits={dimension: 100_000 for dimension in DIMENSIONS},
        as_of="2026-11-16T03:00:00Z",
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="tenant_demo",
        user_id="user_demo",
        trace_id="trc_compound_demo",
        run_id="run_compound_demo",
        turn_id="turn_compound_demo",
        investigation_id="inv_demo",
        tools=tools,
        ledger=ledger,
        config_hash="cfg_compound_demo",
        revision_provider=revision_provider,
    )
    return wrapper, db, ledger, CompoundSkillExecutor(wrapper)


def _run_parent(wrapper: ToolInvocationWrapper, parent_tool: ToolDescriptor):
    planned = wrapper.plan(_request(parent_tool, "compound.parent.planned", empty_args=True))
    return wrapper.execute(planned["invocation_id"]), planned


def _finished_result(db: Database, invocation_id: str) -> dict:
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo")
    return next(
        event["payload"]["result"]
        for event in events
        if event["event_type"] == "finished"
        and event["invocation_id"] == invocation_id
        and event["payload"]["scope"] == "invocation"
    )


def test_nested_steps_share_trace_run_and_write_back_without_duplicate_cost(tmp_path: Path) -> None:
    holder = {}

    def parent_handler(_args):
        return holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"],
            steps=[
                _request(direct, "compound.child.direct"),
                _request(indirect, "compound.child.indirect"),
            ],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    direct = _tool(
        "steps.direct",
        lambda _args: _outcome(
            observation_id="obs_nested_direct",
            coverage_id="cov_nested_direct",
            cost_entries=[_entry("cost_nested_direct", "direct_model", "steps.direct", model_calls=1, input_tokens=100, output_tokens=20)],
        ),
    )
    indirect = _tool(
        "steps.indirect",
        lambda _args: _outcome(
            cost_entries=[_entry("cost_nested_indirect", "indirect_model", "steps.indirect", model_calls=1, input_tokens=50, output_tokens=10)],
        ),
    )
    wrapper, db, ledger, executor = _runtime(tmp_path, [parent, direct, indirect])
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))

    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    assert terminal["child_invocation_ids"] == [
        report["invocation_id"]
        for report in _finished_result(db, holder["parent"]["invocation_id"])["steps"]
    ]
    report = _finished_result(db, holder["parent"]["invocation_id"])
    assert report["status"] == "succeeded"
    assert [step["execution_status"] for step in report["steps"]] == ["succeeded", "succeeded"]
    assert all(step["arguments"] == {"video_id": "v_demo"} for step in report["steps"])
    assert all(step["why"]["en"] for step in report["steps"])
    assert all(step["expected_evidence_gain"]["gap_kind"] == "time" for step in report["steps"])
    assert all(step["estimated_cost"] is not None for step in report["steps"])
    assert all(step["coverage_intent"]["question_id"] == "q_demo" for step in report["steps"])
    assert report["evidence_refs"] == [{"kind": "observation", "id": "obs_nested_direct"}]
    assert report["coverage_refs"] == [{"kind": "coverage", "id": "cov_nested_direct"}]
    assert report["cost_entry_ids"] == ["cost_nested_direct", "cost_nested_indirect"]

    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo")
    child_events = [event for event in events if event["parent_invocation_id"] == holder["parent"]["invocation_id"]]
    assert child_events
    assert {event["trace_id"] for event in child_events} == {"trc_compound_demo"}
    assert {event["run_id"] for event in child_events} == {"run_compound_demo"}
    parent_cost = terminal["execution"]["cost_entry_ids"]
    assert "cost_nested_direct" not in parent_cost
    assert "cost_nested_indirect" not in parent_cost

    ledger.consume_trace_events(events)
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] == 2
    assert snapshot["limits"]["input_tokens"]["used"] == 150
    assert snapshot["limits"]["output_tokens"]["used"] == 30
    assert [entry["kind"] for entry in snapshot["entries"]] == [
        "direct_model", "indirect_model", "tool",
    ]
    projection = run_events.project_trace(events)
    assert len(projection["observations"]) == 1
    assert len(projection["coverage_delta"]) == 1


def test_child_failure_fails_parent_and_preserves_sibling_facts(tmp_path: Path) -> None:
    holder = {}
    calls = []

    def parent_handler(_args):
        return holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"],
            steps=[
                _request(first, "compound.child.first"),
                _request(second, "compound.child.second"),
                _request(third, "compound.child.third"),
            ],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    first = _tool(
        "steps.first",
        lambda _args: calls.append("first") or _outcome(
            observation_id="obs_before_child_failure",
            cost_entries=[_entry("cost_before_child_failure", "local_compute", "steps.first")],
        ),
    )

    def fail_second(_args):
        calls.append("second")
        raise ToolExecutionError(
            "provider_failed",
            outcome=ExecutionOutcome(
                cost_entries=(_entry("cost_child_failure", "indirect_model", "steps.second", model_calls=1),),
            ),
        )

    second = _tool("steps.second", fail_second)
    third = _tool("steps.third", lambda _args: calls.append("third") or _outcome())
    wrapper, db, _ledger, executor = _runtime(tmp_path, [parent, first, second, third])
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))

    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "failed"
    assert terminal["execution"]["error"]["code"] == "compound_child_failed"
    report = _finished_result(db, holder["parent"]["invocation_id"])
    assert report["status"] == "failed"
    assert [step["execution_status"] for step in report["steps"]] == ["succeeded", "failed"]
    assert report["failures"][0]["code"] == "provider_failed"
    assert calls == ["first", "second"]
    assert not any(event["payload"].get("requested_args", {}) == {"video_id": "v_demo"} and event["payload"].get("capability", {}).get("capability_id") == "steps.third" for event in run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo"))

    projection = run_events.project_trace(run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo"))
    assert [item["evidence"]["id"] for item in projection["observations"]] == ["obs_before_child_failure"]
    assert {entry["entry_id"] for entry in projection["cost_entries"]} >= {
        "cost_before_child_failure", "cost_child_failure",
    }


def test_late_child_result_is_audit_only_and_parent_cannot_complete(tmp_path: Path) -> None:
    holder = {}
    revision = {"value": 1}

    def parent_handler(_args):
        return holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"],
            steps=[_request(child, "compound.child.late")],
        )

    def child_handler(_args):
        revision["value"] = 2
        return _outcome(
            observation_id="obs_late_child",
            coverage_id="cov_late_child",
            cost_entries=[_entry("cost_late_child", "direct_model", "steps.late", model_calls=1)],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    child = _tool("steps.late", child_handler)
    wrapper, db, _ledger, executor = _runtime(
        tmp_path, [parent, child], revision_provider=lambda: revision["value"],
    )
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))

    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "late_rejected"
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo")
    child_id = next(
        event["invocation_id"] for event in events
        if event["event_type"] == "planned" and event["parent_invocation_id"] == holder["parent"]["invocation_id"]
    )
    child = wrapper.get(child_id)
    assert child["execution_status"] == "late_rejected"
    projection = run_events.project_trace(events)
    assert projection["observations"] == []
    assert projection["coverage_delta"] == []
    assert [item["coverage_id"] for item in projection["unmerged_coverage"]] == ["cov_late_child"]
    assert [item["id"] for item in projection["quarantined_evidence_refs"]] == ["obs_late_child"]
    assert {entry["entry_id"] for entry in projection["audit_only_cost_entries"]} >= {"cost_late_child"}
    assert not any(
        event["event_type"] == "finished"
        and event["invocation_id"] == holder["parent"]["invocation_id"]
        and event["payload"]["status"] == "succeeded"
        for event in events
    )


def test_unknown_child_cost_is_an_entry_and_never_numeric_zero(tmp_path: Path) -> None:
    holder = {}

    def parent_handler(_args):
        return holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"],
            steps=[_request(child, "compound.child.unknown_cost")],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    child = _tool("steps.unknown_cost", lambda _args: _outcome())
    wrapper, db, ledger, executor = _runtime(tmp_path, [parent, child])
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))

    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    report = _finished_result(db, holder["parent"]["invocation_id"])
    unknown_id = report["cost_entry_ids"][0]
    assert unknown_id.endswith("_1_unknown")
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo")
    ledger.consume_trace_events(events)
    entries = {entry["entry_id"]: entry for entry in ledger.entries}
    assert set(entries[unknown_id]["unknown_dimensions"]) == set(DIMENSIONS)
    assert all(entries[unknown_id]["usage"][dimension] is None for dimension in DIMENSIONS)
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] is None
    assert snapshot["limits"]["model_calls"]["remaining"] is None
    assert snapshot["balance_state"] == "unknown"


def test_compound_replay_is_idempotent_for_side_effects_evidence_and_cost(tmp_path: Path) -> None:
    holder = {}
    calls = []

    def parent_handler(_args):
        requests = [_request(child, "compound.child.idempotent")]
        first = holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"], steps=requests,
        )
        second = holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"], steps=requests,
        )
        holder["reports"] = (first.result, second.result)
        return second

    def child_handler(_args):
        calls.append("provider")
        return _outcome(
            observation_id="obs_idempotent",
            coverage_id="cov_idempotent",
            cost_entries=[_entry("cost_idempotent", "direct_model", "steps.idempotent", model_calls=1)],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    child = _tool("steps.idempotent", child_handler)
    wrapper, db, ledger, executor = _runtime(tmp_path, [parent, child])
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))

    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    assert holder["reports"][0] == holder["reports"][1]
    assert calls == ["provider"]
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo")
    assert sum(event["event_type"] == "planned" for event in events) == 2
    assert sum(event["event_type"] == "executed" for event in events) == 2
    assert sum(event["event_type"] == "observed" for event in events) == 1
    ledger.consume_trace_events(events)
    assert ledger.snapshot()["limits"]["model_calls"]["used"] == 1
    assert len(run_events.project_trace(events)["observations"]) == 1


def test_planned_child_is_not_an_actual_step_and_cannot_complete_parent(tmp_path: Path) -> None:
    holder = {}
    calls = []

    def parent_handler(_args):
        return holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"],
            steps=[_request(child, "compound.child.needs_confirmation")],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    child = _tool("steps.write", lambda _args: calls.append("write"), permission="write")
    wrapper, db, _ledger, executor = _runtime(tmp_path, [parent, child])
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))

    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "failed"
    assert terminal["execution"]["error"]["code"] == "compound_child_not_executed"
    report = _finished_result(db, holder["parent"]["invocation_id"])
    assert report["steps"] == []
    assert report["actual_child_invocation_ids"] == []
    assert len(report["planned_child_invocation_ids"]) == 1
    assert report["failures"][0]["invocation_id"] == report["planned_child_invocation_ids"][0]
    assert report["failures"][0]["execution_status"] == "not_executed"
    assert calls == []
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_compound_demo")
    child_id = report["planned_child_invocation_ids"][0]
    assert not any(event["event_type"] == "executed" and event["invocation_id"] == child_id for event in events)


def test_empty_compound_has_no_actual_step_and_fails_honestly(tmp_path: Path) -> None:
    holder = {}

    def parent_handler(_args):
        return holder["executor"].run(
            parent_invocation_id=holder["parent"]["invocation_id"], steps=[],
        )

    parent = _tool("compound.parent", parent_handler, empty_args=True)
    wrapper, _db, _ledger, executor = _runtime(tmp_path, [parent])
    holder.update(executor=executor, parent=wrapper.plan(_request(parent, "compound.parent.planned", empty_args=True)))
    terminal = wrapper.execute(holder["parent"]["invocation_id"])
    assert terminal["execution_status"] == "failed"
    assert terminal["execution"]["error"]["code"] == "compound_no_executed_steps"


def test_generic_descriptors_cover_existing_capabilities_without_executing_them() -> None:
    descriptors = {item.capability_id: item for item in generic_compound_descriptors()}
    assert set(descriptors) == {
        "compound.pipeline.p0_p6",
        "compound.statistics",
        "compound.monitoring",
        "compound.superpod",
        "compound.film_index",
    }
    assert descriptors["compound.pipeline.p0_p6"].step_capability_ids == tuple(
        f"pipeline.p{index}" for index in range(7)
    )
    for descriptor in descriptors.values():
        tool = descriptor.as_tool_descriptor()
        assert tool.handler is None
        assert tool.engine == "openjiuwen.ReActAgent"
        assert descriptor.step_capability_ids
        json.dumps(descriptor.input_schema)
