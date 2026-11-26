"""043 T017: typed tool plans and side-effect-safe invocation execution."""
from __future__ import annotations

import copy
import json
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    InvocationError,
    PlanRequest,
    ToolDescriptor,
    ToolExecutionError,
    ToolInvocationWrapper,
)
from panoptes.platform.db import Database

ROOT = Path(__file__).resolve().parents[3]
TOOL_SCHEMA = json.loads(
    (ROOT / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json")
    .read_text(encoding="utf-8"),
)
DIMENSIONS = (
    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
    "decoded_frames", "storage_bytes",
)


def _usage(*, unknown: tuple[str, ...] = (), **changes: float | None) -> dict:
    value: dict[str, float | None] = {dimension: 0 for dimension in DIMENSIONS}
    value.update(changes)
    for dimension in unknown:
        value[dimension] = None
    return {**value, "unknown_dimensions": list(unknown)}


def _entry(
    entry_id: str,
    kind: str = "direct_model",
    *,
    capability_id: str = "video.zoom",
    usage: dict | None = None,
) -> dict:
    model = kind in {"direct_model", "indirect_model"}
    return {
        "entry_id": entry_id,
        "kind": kind,
        "capability_id": capability_id,
        "model_profile_id": "visual-demo" if model else None,
        "prompt_version": "visual@1" if model else None,
        "usage": usage or _usage(model_calls=1 if model else 0, input_tokens=10 if model else 0),
    }


def _tool(
    handler=None,
    *,
    capability_id: str = "video.zoom",
    permission: str = "read",
    input_schema: dict | None = None,
) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id=capability_id,
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        permission=permission,
        input_schema=input_schema or {
            "type": "object",
            "required": ["video_id"],
            "properties": {"video_id": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        },
        handler=handler,
    )


def _request(tool: ToolDescriptor, **changes) -> PlanRequest:
    values = {
        "working_set_revision": 1,
        "question_id": "q_demo",
        "hypothesis_id": "hyp_demo",
        "capability_id": tool.capability_id,
        "arguments": {"video_id": "v_demo"},
        "why": {"zh": "需要核对这个窗口。", "en": "This window needs inspection."},
        "expected_evidence_gain": {
            "zh": "补充该问题的实际视觉证据。",
            "en": "Add actual visual evidence for this question.",
        },
        "gap_kind": "time",
        "estimated_usage": _usage(),
        "estimated_budget_left": _usage(model_calls=9, input_tokens=990, output_tokens=190),
        "coverage_intent": {
            "question_id": "q_demo",
            "partition": "sampled",
            "window": {
                "t_start": 0.0, "t_end": 2.0,
                "timebase_id": "tb_demo", "timebase_version": "decoded-v1",
            },
            "roi": {
                "kind": "full_frame", "coordinate_space": "not_applicable",
                "bbox": None, "polygon": None, "frame_width": 1280, "frame_height": 720,
                "srid": None, "target_entity_ids": [], "target_tracklet_ids": [],
            },
            "modality": "visual",
            "max_gap_target_s": 1.0,
            "semantic_required": True,
            "measurement_required": False,
        },
        "idempotency_key": "demo.invocation.planned.1",
    }
    values.update(changes)
    return PlanRequest(**values)


def _outcome(tool: ToolDescriptor, *, entries: list[dict] | None = None) -> ExecutionOutcome:
    observation = {
        "evidence": {
            "kind": "observation", "id": "obs_demo_001",
            "content_hash": "sha256:" + "3" * 64,
        },
        "observation_type": "visual",
        "source_id": "v_demo",
        "content_hash": "sha256:" + "3" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {"summary": {"zh": "看到目标窗口。", "en": "The target window was observed."}},
        "artifact_refs": [{"kind": "artifact", "id": "artifact_demo_001"}],
    }
    coverage = {
        "coverage_id": "cov_demo_001",
        "question_id": "q_demo",
        "partition": "sampled",
        "window": {
            "t_start": 0.0, "t_end": 2.0,
            "timebase_id": "tb_demo", "timebase_version": "decoded-v1",
        },
        "timestamps": [
            {"t": 0.5, "frame_no": 1, "observation_id": "obs_demo_001"},
            {"t": 1.5, "frame_no": 2, "observation_id": "obs_demo_001"},
        ],
        "max_gap_s": 1.0,
        "roi": {
            "kind": "full_frame", "coordinate_space": "not_applicable",
            "bbox": None, "polygon": None, "frame_width": 1280, "frame_height": 720,
            "srid": None, "target_entity_ids": [], "target_tracklet_ids": [],
        },
        "modality": "visual",
        "method": tool.method_ref,
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [{"kind": "observation", "id": "obs_demo_001"}],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    return ExecutionOutcome(
        observations=(observation,),
        coverage_delta=(coverage,),
        cost_entries=tuple(entries or [_entry("cost_demo_001")]),
        budget_left=_usage(model_calls=8, input_tokens=980, output_tokens=180),
        money={"amount": 0.5, "currency": "USD"},
        result={"summary": {"zh": "窗口已完成。", "en": "The window is complete."}},
    )


def _approval(**changes) -> dict:
    value = {
        "ref": "approval_demo_001",
        "kind": "user",
        "config_hash": "cfg_demo_a",
        "approved_by": "user_demo",
        "approved_at": "2026-11-16T04:00:00Z",
    }
    value.update(changes)
    return value


def _spend_policy(**changes) -> dict:
    value = {
        "policy_ref": "spend.demo@1",
        "threshold_amount": 1.0,
        "estimated_amount": 1.0,
        # Deliberately false at the equality boundary; the wrapper must derive true.
        "threshold_exceeded": False,
        "currency": "USD",
        "balance_state": "known",
        "approval_ref": None,
        "approval_kind": None,
    }
    value.update(changes)
    return value


def _wrapper(tmp_path: Path, tools: list[ToolDescriptor], **changes):
    db = Database(tmp_path / "invocation.db")
    ledger = BudgetLedger(
        "inv_demo",
        limits={
            "model_calls": 20,
            "input_tokens": 10_000,
            "output_tokens": 2_000,
            "cpu_s": 100,
            "wall_s": 300,
            "decoded_frames": 1_000,
            "storage_bytes": 1_000_000,
        },
        as_of="2026-11-16T03:00:00Z",
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="tenant_demo",
        user_id="user_demo",
        trace_id="trc_demo_invocation",
        run_id="run_demo_invocation",
        turn_id="turn_demo_invocation",
        investigation_id="inv_demo",
        tools=tools,
        ledger=ledger,
        config_hash="cfg_demo_a",
        **changes,
    )
    return wrapper, db, ledger


def _assert_schema(projection: dict) -> None:
    errors = list(Draft202012Validator(TOOL_SCHEMA, format_checker=FormatChecker()).iter_errors(projection))
    assert not errors, "; ".join(error.message for error in errors)


def test_empty_arguments_are_valid_only_when_provider_schema_has_no_required_inputs(tmp_path: Path) -> None:
    no_args = _tool(
        capability_id="video.timestamp",
        input_schema={
            "type": "object",
            "properties": {"format": {"const": "pts"}},
            "additionalProperties": False,
        },
    )
    required = _tool(capability_id="video.zoom")
    wrapper, db, _ = _wrapper(tmp_path, [no_args, required])
    planned = wrapper.plan(_request(no_args, arguments={}))
    _assert_schema(planned)
    assert planned["arguments"] == {}

    with pytest.raises(InvocationError, match="invalid_arguments"):
        wrapper.plan(_request(required, arguments={}))
    assert len(run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")) == 1


def test_plan_many_rejects_one_shared_reason_before_writing_any_plan(tmp_path: Path) -> None:
    first = _tool(capability_id="video.zoom")
    second = _tool(capability_id="video.scan")
    wrapper, db, _ = _wrapper(tmp_path, [first, second])
    one = _request(first)
    two = _request(second, idempotency_key="demo.invocation.planned.2")
    with pytest.raises(InvocationError, match="shared_reason_not_executable"):
        wrapper.plan_many([one, two])
    assert run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation") == []


def test_pending_confirmation_requires_new_approved_invocation_and_replays_approval(tmp_path: Path) -> None:
    calls = []
    tool = _tool(lambda args: calls.append(args) or _outcome(tool), capability_id="artifact.export", permission="write")
    wrapper, db, _ = _wrapper(tmp_path, [tool])
    pending = wrapper.plan(_request(tool))
    _assert_schema(pending)
    assert pending["plan_status"] == "proposed"
    assert pending["confirmation"]["status"] == "pending"
    assert pending["execution_status"] == "not_executed"

    with pytest.raises(InvocationError, match="confirmation_required"):
        wrapper.execute(pending["invocation_id"])
    assert calls == []
    with pytest.raises(InvocationError, match="revision_conflict"):
        wrapper.confirm(
            pending["invocation_id"], approval=_approval(), expected_working_set_revision=2,
        )

    approved = wrapper.confirm(
        pending["invocation_id"], approval=_approval(), expected_working_set_revision=1,
    )
    _assert_schema(approved)
    assert approved["invocation_id"] != pending["invocation_id"]
    assert approved["plan_status"] == "approved"
    assert approved["confirmation"]["status"] == "approved"
    assert approved["working_set_revision"] == 2
    assert wrapper.get(pending["invocation_id"])["plan_status"] == "superseded"
    replayed = wrapper.confirm(
        pending["invocation_id"], approval=_approval(), expected_working_set_revision=1,
    )
    assert replayed["invocation_id"] == approved["invocation_id"]

    succeeded = wrapper.execute(approved["invocation_id"])
    _assert_schema(succeeded)
    assert succeeded["execution_status"] == "succeeded"
    assert len(calls) == 1
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")
    new_plans = [event for event in events if event["event_type"] == "planned"]
    assert [event["payload"]["plan_revision"] for event in new_plans] == [1, 2]
    executed = next(event for event in events if event["event_type"] == "executed")
    assert executed["caused_by_event_id"] == new_plans[-1]["event_id"]


def test_revised_pending_plan_is_not_an_implicit_approval(tmp_path: Path) -> None:
    calls = []
    tool = _tool(lambda args: calls.append(args), capability_id="artifact.export", permission="write")
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    pending = wrapper.plan(_request(tool))
    wrapper.supersede(
        pending["invocation_id"],
        new_working_set_revision=2,
        reason={
            "code": "planner_revision",
            "text": {"zh": "仅修订计划，不代表用户批准。", "en": "Plan revision only; not user approval."},
            "evidence_refs": [{"kind": "human_review", "id": "human_revision_001"}],
        },
    )
    current = wrapper.get(pending["invocation_id"])
    assert current["plan_status"] == "superseded"
    assert current["confirmation"]["status"] == "pending"
    with pytest.raises(InvocationError, match="plan_not_executable"):
        wrapper.execute(pending["invocation_id"])
    assert calls == []


def test_spend_threshold_is_derived_at_equality_and_approval_binds_config_hash(tmp_path: Path) -> None:
    tool = _tool(lambda args: _outcome(tool), permission="spend")
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    pending = wrapper.plan(_request(
        tool,
        permission="spend",
        estimated_usage=_usage(model_calls=1, input_tokens=100, output_tokens=20),
        money={"amount": 1.0, "currency": "USD"},
        spend_policy=_spend_policy(),
    ))
    assert pending["spend_policy"]["threshold_exceeded"] is True
    assert pending["confirmation"]["required"] is True
    with pytest.raises(InvocationError, match="approval_config_mismatch"):
        wrapper.confirm(
            pending["invocation_id"],
            approval=_approval(config_hash="cfg_stale"),
            expected_working_set_revision=1,
        )
    approved = wrapper.confirm(
        pending["invocation_id"], approval=_approval(), expected_working_set_revision=1,
    )
    assert approved["spend_policy"]["approval_ref"] == "approval_demo_001"
    assert wrapper.execute(approved["invocation_id"])["execution_status"] == "succeeded"


def test_unknown_spend_is_blocked_without_matching_approval_but_projection_keeps_nulls(tmp_path: Path) -> None:
    tool = _tool(lambda args: _outcome(tool), permission="spend")
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    pending = wrapper.plan(_request(
        tool,
        permission="spend",
        estimated_usage=_usage(model_calls=1),
        money={"amount": None, "currency": None},
        spend_policy=_spend_policy(estimated_amount=None, currency=None, balance_state="unknown"),
    ))
    _assert_schema(pending)
    assert pending["spend_policy"]["estimated_amount"] is None
    assert pending["spend_policy"]["currency"] is None
    assert pending["spend_policy"]["balance_state"] == "unknown"
    assert pending["spend_policy"]["threshold_exceeded"] is False
    with pytest.raises(InvocationError, match="confirmation_required"):
        wrapper.execute(pending["invocation_id"])
    approved = wrapper.confirm(
        pending["invocation_id"], approval=_approval(), expected_working_set_revision=1,
    )
    _assert_schema(approved)
    succeeded = wrapper.execute(approved["invocation_id"])
    _assert_schema(succeeded)
    assert succeeded["execution_status"] == "succeeded"
    assert succeeded["spend_policy"]["estimated_amount"] is None
    assert succeeded["spend_policy"]["currency"] is None


def test_duplicate_plan_and_execute_replay_without_duplicate_side_effects(tmp_path: Path) -> None:
    calls = []
    tool = _tool(lambda args: calls.append(args) or _outcome(tool))
    wrapper, db, _ = _wrapper(tmp_path, [tool])
    request = _request(tool)
    first = wrapper.plan(request)
    replay = wrapper.plan(copy.deepcopy(request))
    assert replay["invocation_id"] == first["invocation_id"]
    with pytest.raises(run_events.TraceEventError, match="idempotency_conflict"):
        wrapper.plan(replace(request, arguments={"video_id": "v_other"}))

    terminal = wrapper.execute(first["invocation_id"])
    again = wrapper.execute(first["invocation_id"])
    assert again["execution"]["ended_at"] == terminal["execution"]["ended_at"]
    assert len(calls) == 1
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")
    assert [event["event_type"] for event in events].count("planned") == 1
    assert [event["event_type"] for event in events].count("executed") == 1
    assert [event["event_type"] for event in events].count("finished") == 1


def test_execution_lease_unavailable_prevents_provider_side_effect(tmp_path: Path) -> None:
    class DeniedLeaseStore:
        def acquire(self, *, key: str, owner: str):
            return None

    calls = []
    tool = _tool(lambda args: calls.append(args))
    wrapper, db, _ = _wrapper(tmp_path, [tool], lease_store=DeniedLeaseStore())
    planned = wrapper.plan(_request(tool))
    with pytest.raises(InvocationError, match="execution_lease_unavailable"):
        wrapper.execute(planned["invocation_id"])
    assert calls == []
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")
    assert [event["event_type"] for event in events] == ["planned"]


def test_executing_allows_zero_cost_entries_and_trace_refs_are_not_invocation_refs(tmp_path: Path) -> None:
    observed = {}

    def handler(args):
        observed["executing"] = wrapper.get(tool_invocation_id)
        return _outcome(tool)

    tool = _tool(handler)
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    planned = wrapper.plan(_request(tool))
    tool_invocation_id = planned["invocation_id"]
    terminal = wrapper.execute(tool_invocation_id)
    executing = observed["executing"]
    _assert_schema(executing)
    assert executing["execution_status"] == "executing"
    assert executing["execution"]["cost_entry_ids"] == []
    assert executing["execution"]["ended_at"] is None
    assert executing["trace_ref"]["last_event_id"] == executing["invocation_event_refs"]["started_event_id"]
    assert executing["trace_ref"]["last_event_id"] != executing["invocation_event_refs"]["planned_event_id"]
    assert executing["invocation_event_refs"]["finished_event_id"] is None
    assert terminal["execution"]["cost_entry_ids"]
    assert terminal["trace_ref"]["last_seq"] > executing["trace_ref"]["last_seq"]


def test_late_revision_is_audit_only_and_never_merges_coverage(tmp_path: Path) -> None:
    revision = {"value": 1}

    def handler(args):
        revision["value"] = 2
        return _outcome(tool)

    tool = _tool(handler)
    wrapper, db, _ = _wrapper(tmp_path, [tool], revision_provider=lambda: revision["value"])
    planned = wrapper.plan(_request(tool))
    late = wrapper.execute(planned["invocation_id"])
    _assert_schema(late)
    assert late["execution_status"] == "late_rejected"
    assert late["execution"]["late_result_status"] == "rejected_revision"
    assert late["execution"]["coverage_observation_ids"] == []
    projection = run_events.project_trace(run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation"))
    assert projection["observations"] == []
    assert projection["coverage_delta"] == []
    assert len(projection["unmerged_coverage"]) == 1
    assert len(projection["quarantined_evidence_refs"]) == 1
    quarantined = projection["quarantined_evidence_refs"][0]
    assert (quarantined["kind"], quarantined["id"]) == ("observation", "obs_demo_001")
    assert projection["audit_only_cost_entries"]


def test_late_after_supersede_keeps_superseded_plan_state(tmp_path: Path) -> None:
    def handler(args):
        wrapper.supersede(
            planned["invocation_id"],
            new_working_set_revision=2,
            reason={
                "code": "new_evidence",
                "text": {"zh": "新证据取代当前执行计划。", "en": "New evidence supersedes the current plan."},
                "evidence_refs": [{"kind": "observation", "id": "obs_prior_001"}],
            },
        )
        return _outcome(tool)

    tool = _tool(handler)
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    planned = wrapper.plan(_request(tool))
    late = wrapper.execute(planned["invocation_id"])
    _assert_schema(late)
    assert late["plan_status"] == "superseded"
    assert late["execution_status"] == "late_rejected"
    assert late["execution"]["late_result_status"] == "rejected_superseded"


def test_failure_preserves_actual_cost_and_does_not_retry_implicitly(tmp_path: Path) -> None:
    calls = []

    def handler(args):
        calls.append(args)
        raise ToolExecutionError(
            "provider_failed",
            outcome=ExecutionOutcome(cost_entries=(_entry("cost_failed_001"),)),
        )

    tool = _tool(handler)
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    planned = wrapper.plan(_request(tool))
    failed = wrapper.execute(planned["invocation_id"])
    _assert_schema(failed)
    assert failed["execution_status"] == "failed"
    assert failed["execution"]["error"]["code"] == "provider_failed"
    assert failed["execution"]["cost_entry_ids"] == ["cost_failed_001"]
    assert wrapper.execute(planned["invocation_id"])["execution_status"] == "failed"
    assert len(calls) == 1


def test_unreported_failure_cost_is_an_explicit_unknown_entry_not_zero(tmp_path: Path) -> None:
    tool = _tool(lambda args: (_ for _ in ()).throw(RuntimeError("sensitive provider detail")))
    wrapper, db, _ = _wrapper(tmp_path, [tool])
    planned = wrapper.plan(_request(tool))
    failed = wrapper.execute(planned["invocation_id"])
    assert failed["execution_status"] == "failed"
    assert "sensitive provider detail" not in json.dumps(failed, ensure_ascii=False)
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")
    cost = events[-1]["payload"]["actual_cost"]["entries"][0]
    assert set(cost["usage"]["unknown_dimensions"]) == set(DIMENSIONS)
    assert all(cost["usage"][dimension] is None for dimension in DIMENSIONS)


def test_cancel_during_execution_is_late_rejected_and_does_not_merge(tmp_path: Path) -> None:
    holder = {}

    def handler(args):
        holder["wrapper"].cancel(
            planned["invocation_id"],
            current_working_set_revision=1,
            cost_entries=[_entry("cost_cancel_checkpoint", "local_compute", usage=_usage(cpu_s=0.2))],
        )
        return _outcome(tool, entries=[_entry("cost_cancel_late")])

    tool = _tool(handler)
    wrapper, db, _ = _wrapper(tmp_path, [tool])
    holder["wrapper"] = wrapper
    planned = wrapper.plan(_request(tool))
    late = wrapper.execute(planned["invocation_id"])
    _assert_schema(late)
    assert late["execution_status"] == "late_rejected"
    assert late["execution"]["late_result_status"] == "rejected_cancelled"
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")
    assert any(event["event_type"] == "finished" and event["payload"]["status"] == "cancelled" for event in events)
    assert events[-1]["event_type"] == "rejected"
    projection = run_events.project_trace(events)
    assert projection["observations"] == []
    assert len(projection["unmerged_coverage"]) == 1


def test_cancel_before_start_is_pre_execution_rejection(tmp_path: Path) -> None:
    calls = []
    tool = _tool(lambda args: calls.append(args))
    wrapper, _, _ = _wrapper(tmp_path, [tool])
    planned = wrapper.plan(_request(tool))
    cancelled = wrapper.cancel(planned["invocation_id"], current_working_set_revision=1)
    _assert_schema(cancelled)
    assert cancelled["execution_status"] == "not_executed"
    assert cancelled["plan_status"] == "rejected"
    with pytest.raises(InvocationError, match="plan_not_executable"):
        wrapper.execute(planned["invocation_id"])
    assert calls == []


def test_direct_and_tool_internal_vlm_costs_enter_the_same_budget_ledger(tmp_path: Path) -> None:
    parent_tool = _tool(
        capability_id="compound.parent",
        input_schema={"type": "object", "additionalProperties": False},
    )
    entries = [
        _entry("cost_direct_vlm", "direct_model", usage=_usage(model_calls=1, input_tokens=100, output_tokens=20)),
        _entry(
            "cost_internal_vlm", "indirect_model", capability_id="vlm.internal_review",
            usage=_usage(model_calls=1, input_tokens=50, output_tokens=10),
        ),
    ]
    child_tool = _tool(lambda args: _outcome(child_tool, entries=entries))
    wrapper, db, ledger = _wrapper(tmp_path, [parent_tool, child_tool])
    parent = wrapper.plan(_request(parent_tool, arguments={}))
    child = wrapper.plan(_request(
        child_tool,
        parent_invocation_id=parent["invocation_id"],
        idempotency_key="demo.invocation.child.1",
    ))
    terminal = wrapper.execute(child["invocation_id"])
    assert terminal["execution"]["cost_entry_ids"] == ["cost_direct_vlm", "cost_internal_vlm"]
    events = run_events.read_trace(db, "tenant_demo", "user_demo", "trc_demo_invocation")
    ledger.consume_trace_events(events)
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] == 2
    assert snapshot["limits"]["input_tokens"]["used"] == 150
    assert snapshot["limits"]["output_tokens"]["used"] == 30
    assert [entry["kind"] for entry in snapshot["entries"]] == ["direct_model", "indirect_model"]
    assert all(entry["tool_invocation_id"] == child["invocation_id"] for entry in snapshot["entries"])
