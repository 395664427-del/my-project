"""043 T061 production compound-tool registration and Session writeback.

These are offline integration tests: real 041 rows, the real invocation wrapper,
real budget projection and real temporary artifacts; no model/media quality claim.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.loop import platform_tools
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.compound import (
    CompoundSkillDescriptor,
    CompoundSkillExecutor,
    generic_compound_descriptors,
)
from panoptes.agent.session.invocation import (
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.platform.db import Database

TENANT = "tenant_demo"
USER = "user_demo"
TRACE = "trc_compound_production"
RUN = "run_compound_production"


def _usage(**changes: Any) -> dict[str, Any]:
    value: dict[str, Any] = {dimension: 0 for dimension in DIMENSIONS}
    value.update(changes)
    value["unknown_dimensions"] = [
        dimension for dimension in DIMENSIONS if value[dimension] is None
    ]
    return value


def _coverage_intent() -> dict[str, Any]:
    return {
        "question_id": "q_demo",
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
    capability_id: str,
    key: str,
    *,
    revision: int = 1,
    arguments: dict[str, Any] | None = None,
) -> PlanRequest:
    return PlanRequest(
        working_set_revision=revision,
        question_id="q_demo",
        hypothesis_id="hyp_demo",
        capability_id=capability_id,
        arguments=arguments if arguments is not None else {
            "video_id": "v_demo",
            "step": capability_id,
        },
        why={"zh": f"需要执行 {key}。", "en": f"Execute {key} for this evidence gap."},
        expected_evidence_gain={
            "zh": f"由 {capability_id} 增加实际产物与覆盖。",
            "en": f"Add actual artifacts and coverage through {capability_id}.",
        },
        gap_kind="delivery",
        estimated_usage=_usage(),
        coverage_intent=_coverage_intent(),
        idempotency_key=key,
    )


def _cost_entry(capability_id: str, *, model: bool = False) -> dict[str, Any]:
    safe = capability_id.replace(".", "_").replace("-", "_")
    return {
        "entry_id": f"cost_{safe}",
        "kind": "indirect_model" if model else "local_compute",
        "capability_id": capability_id,
        "model_profile_id": "visual-demo" if model else None,
        "prompt_version": "compound@1" if model else None,
        "usage": _usage(
            model_calls=1 if model else 0,
            input_tokens=None if model else 0,
            output_tokens=None if model else 0,
            cpu_s=0.01,
            wall_s=0.02,
            decoded_frames=2,
            storage_bytes=16,
        ),
    }


def _observation(capability_id: str) -> dict[str, Any]:
    safe = capability_id.replace(".", "_")
    return {
        "evidence": {
            "kind": "observation",
            "id": f"obs_{safe}",
            "content_hash": "sha256:" + "3" * 64,
        },
        "observation_type": "tool_output",
        "source_id": "v_demo",
        "content_hash": "sha256:" + "3" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {"summary": {"zh": "步骤观察。", "en": "Step observation."}},
        "artifact_refs": [],
    }


def _coverage(capability_id: str) -> dict[str, Any]:
    safe = capability_id.replace(".", "_")
    observation_id = f"obs_{safe}"
    intent = _coverage_intent()
    return {
        "coverage_id": f"cov_{safe}",
        "question_id": "q_demo",
        "partition": "sampled",
        "window": intent["window"],
        "timestamps": [
            {"t": 0.5, "frame_no": 1, "observation_id": observation_id},
            {"t": 1.5, "frame_no": 2, "observation_id": observation_id},
        ],
        "max_gap_s": 1.0,
        "roi": intent["roi"],
        "modality": "visual",
        "method": {
            "capability_id": capability_id,
            "capability_version": "1.0.0",
            "provider_id": "panoptes.compound",
            "provider_version": "1.0.0",
            "parameters_hash": "sha256:" + "4" * 64,
        },
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [{"kind": "observation", "id": observation_id}],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }


def _artifact(root: Path, capability_id: str, *, bad_hash: bool = False) -> dict[str, Any]:
    safe = capability_id.replace(".", "_")
    object_key = f"artifacts/{TENANT}/{USER}/{safe}.json"
    path = root / object_key
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps({"capability_id": capability_id, "complete": True}).encode()
    path.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    return {
        "artifact_id": f"art_{safe}",
        "kind": "report",
        "object_key": object_key,
        "sha256": "0" * 64 if bad_hash else digest,
        "content_type": "application/json",
        "size_bytes": len(content),
        "download_ref": f"/api/artifacts/art_{safe}",
    }


def _complete(root: Path, capability_id: str, **changes: Any) -> dict[str, Any]:
    return {
        "ok": True,
        "status": "succeeded",
        "source_id": "v_demo",
        "artifacts": [_artifact(root, capability_id, bad_hash=changes.get("bad_hash", False))],
        "observations": [_observation(capability_id)],
        "coverage_delta": [_coverage(capability_id)],
        "cost_entries": [] if changes.get("unknown_cost") else [_cost_entry(capability_id)],
    }


def _providers(root: Path) -> dict[str, Any]:
    result = {}
    for descriptor in generic_compound_descriptors():
        for capability_id in descriptor.step_capability_ids:
            result[capability_id] = (
                lambda _args, _capability=capability_id: _complete(root, _capability)
            )
    return result


def _runtime(
    tmp_path: Path,
    *,
    revision_provider: Any = None,
) -> tuple[ToolInvocationWrapper, CompoundSkillExecutor, Database, BudgetLedger]:
    db = Database(tmp_path / "compound-production.db")
    ledger = BudgetLedger(
        "inv_demo",
        limits={dimension: 100_000 for dimension in DIMENSIONS},
        as_of="2026-11-16T03:00:00Z",
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT,
        user_id=USER,
        trace_id=TRACE,
        run_id=RUN,
        turn_id="turn_compound_production",
        investigation_id="inv_demo",
        tools=[],
        ledger=ledger,
        config_hash="cfg_compound_production",
        revision_provider=revision_provider,
    )
    executor = CompoundSkillExecutor(wrapper)
    registered = platform_tools.register_compound_tools(
        wrapper,
        executor,
        step_handlers=_providers(tmp_path),
        artifact_root=tmp_path,
    )
    assert set(registered) == set(wrapper.tools)
    return wrapper, executor, db, ledger


def _events(db: Database) -> list[dict[str, Any]]:
    return run_events.read_trace(db, TENANT, USER, TRACE)


def _finished_result(db: Database, invocation_id: str) -> dict[str, Any]:
    return next(
        event["payload"]["result"]
        for event in _events(db)
        if event["event_type"] == "finished"
        and event["invocation_id"] == invocation_id
        and event["payload"]["scope"] == "invocation"
    )


def _argument_step(request: PlanRequest) -> dict[str, Any]:
    return {
        "capability_id": request.capability_id,
        "arguments": request.arguments,
        "why": request.why,
        "expected_evidence_gain": request.expected_evidence_gain,
        "gap_kind": request.gap_kind,
        "estimated_usage": request.estimated_usage,
        "coverage_intent": request.coverage_intent,
        "idempotency_key": request.idempotency_key,
    }


def _execute_family(
    wrapper: ToolInvocationWrapper,
    executor: CompoundSkillExecutor,
    descriptor: CompoundSkillDescriptor,
) -> dict[str, Any]:
    parent = wrapper.plan(_request(
        descriptor.capability_id,
        f"production.{descriptor.capability_id}.parent",
        arguments={"video_id": "v_demo"},
    ))
    requests = [
        _request(capability_id, f"production.{descriptor.capability_id}.{capability_id}")
        for capability_id in descriptor.step_capability_ids
    ]
    return executor.execute(parent["invocation_id"], steps=requests)


def test_registry_exposes_all_five_decomposable_production_descriptors(tmp_path: Path) -> None:
    wrapper, executor, _db, _ledger = _runtime(tmp_path)
    descriptors = generic_compound_descriptors()
    assert {item.capability_id for item in descriptors} == {
        "compound.pipeline.p0_p6",
        "compound.statistics",
        "compound.monitoring",
        "compound.superpod",
        "compound.film_index",
    }
    assert executor.invocations is wrapper
    for descriptor in descriptors:
        parent = wrapper.tools[descriptor.capability_id]
        assert parent.handler is not None
        assert parent.engine == "openjiuwen.ReActAgent"
        assert descriptor.step_capability_ids
        for capability_id in descriptor.step_capability_ids:
            child = wrapper.tools[capability_id]
            assert child.handler is not None
            assert child is not parent


def test_all_families_write_actual_steps_artifacts_coverage_and_cost_to_session(tmp_path: Path) -> None:
    wrapper, executor, db, ledger = _runtime(tmp_path)
    expected_children = 0
    for descriptor in generic_compound_descriptors():
        terminal = _execute_family(wrapper, executor, descriptor)
        expected_children += len(descriptor.step_capability_ids)
        assert terminal["execution_status"] == "succeeded"
        assert len(terminal["child_invocation_ids"]) == len(descriptor.step_capability_ids)
        report = _finished_result(db, terminal["invocation_id"])
        assert report["status"] == "succeeded"
        assert report["actual_child_invocation_ids"] == report["planned_child_invocation_ids"]
        assert len(report["artifacts"]) == len(descriptor.step_capability_ids)
        assert len(report["deliveries"]) == len(descriptor.step_capability_ids)
        assert all(item["status"] == "delivered" for item in report["deliveries"])
        assert report["audit_only_cost_entry_ids"] == []
        for step in report["steps"]:
            assert step["arguments"]["step"] == step["capability_id"]
            assert step["why"]["zh"] and step["why"]["en"]
            assert step["expected_evidence_gain"]["gap_kind"] == "delivery"
            assert step["estimated_cost"] is not None
            assert step["coverage_intent"]["question_id"] == "q_demo"
            assert step["cost_entry_ids"]
            assert step["evidence_refs"]
            assert step["coverage_refs"]
            assert step["artifacts"]
            child = wrapper.get(step["invocation_id"])
            assert child["parent_invocation_id"] == terminal["invocation_id"]
            assert child["execution_status"] == "succeeded"

    events = _events(db)
    projection = run_events.project_trace(events)
    assert len(projection["coverage_delta"]) == expected_children
    # One provider observation plus one validated-artifact observation per child.
    assert len(projection["observations"]) == 2 * expected_children
    assert projection["audit_only_cost_entries"] == []
    ledger.consume_trace_events(events)
    snapshot = ledger.snapshot()
    assert snapshot["limits"]["model_calls"]["used"] == 0
    assert snapshot["limits"]["decoded_frames"]["used"] == 2 * expected_children
    assert len(snapshot["entries"]) == expected_children + len(generic_compound_descriptors())


def test_stock_wrapper_execute_consumes_nested_step_intents_without_runtime_changes(tmp_path: Path) -> None:
    wrapper, _executor, db, _ledger = _runtime(tmp_path)
    descriptor = generic_compound_descriptors()[0]
    requests = [
        _request(capability_id, f"production.stock.{capability_id}")
        for capability_id in descriptor.step_capability_ids
    ]
    parent = wrapper.plan(_request(
        descriptor.capability_id,
        "production.stock.parent",
        arguments={
            "video_id": "v_demo",
            "steps": [_argument_step(request) for request in requests],
        },
    ))
    # This is the exact call used by SessionRuntimeAdapter; no executor-specific
    # execution entry or runtime edit is needed for a registered compound parent.
    terminal = wrapper.execute(parent["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    assert len(terminal["child_invocation_ids"]) == len(descriptor.step_capability_ids)
    report = _finished_result(db, terminal["invocation_id"])
    assert [step["capability_id"] for step in report["steps"]] == list(
        descriptor.step_capability_ids,
    )
    assert all(step["why"] and step["expected_evidence_gain"] for step in report["steps"])


def test_accepted_family_merges_once_into_real_working_set(tmp_path: Path) -> None:
    from tests.unit.session.test_working_set import _working_set

    from panoptes.agent.session.runtime import ToolObservationHook
    from panoptes.agent.session.state import TraceRef

    db = Database(tmp_path / "working-set.db")
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT,
        user_id=USER,
        trace_id=TRACE,
        run_id=RUN,
        turn_id="turn_working_set",
        investigation_id="inv_test",
        tools=[],
        ledger=BudgetLedger("inv_test", as_of="2026-11-16T03:00:00Z"),
        config_hash="cfg_working_set",
    )
    executor = CompoundSkillExecutor(wrapper)
    platform_tools.register_compound_tools(
        wrapper,
        executor,
        step_handlers=_providers(tmp_path),
        artifact_root=tmp_path,
    )
    descriptor = generic_compound_descriptors()[0]
    requests = [
        _request(capability_id, f"production.snapshot.{capability_id}")
        for capability_id in descriptor.step_capability_ids
    ]
    parent = wrapper.plan(_request(
        descriptor.capability_id,
        "production.snapshot.parent",
        arguments={
            "video_id": "v_demo",
            "steps": [_argument_step(request) for request in requests],
        },
    ))
    planned_event = next(
        event for event in run_events.read_trace(db, TENANT, USER, TRACE)
        if event["invocation_id"] == parent["invocation_id"]
        and event["event_type"] == "planned"
    )
    initial = _working_set().model_copy(update={
        "tenant_id": TENANT,
        "user_id": USER,
        "trace_cursor": TraceRef.after_planned(
            trace_id=TRACE,
            run_id=RUN,
            last_event_id=planned_event["event_id"],
            last_seq=planned_event["seq"],
        ),
    })
    hook = ToolObservationHook(invocations=wrapper, working_set=initial)
    terminal = wrapper.execute(parent["invocation_id"])
    assert terminal["execution_status"] == "succeeded"

    merge = hook.observe(parent["invocation_id"])
    assert merge.merged is True
    snapshot = hook.working_set
    assert snapshot.revision == 2
    assert snapshot.evidence_graph_ref.revision == 2
    assert snapshot.coverage_cube["revision"] == 2
    assert len(snapshot.coverage_cube["observation_ids"]) == len(
        descriptor.step_capability_ids,
    )
    assert len(snapshot.budget_ledger["entries"]) == len(descriptor.step_capability_ids) + 1
    assert snapshot.budget_ledger["limits"]["decoded_frames"]["used"] == 14

    assert hook.observe(parent["invocation_id"]).merged is False
    assert hook.working_set.revision == 2


def test_failed_child_stops_before_later_planning_and_keeps_actual_cost(tmp_path: Path) -> None:
    calls: list[str] = []

    def fail(_args):
        calls.append("pipeline.p1")
        return {
            "ok": False,
            "reason": "provider_failed",
            "cost_entries": [_cost_entry("pipeline.p1", model=True)],
        }

    wrapper = ToolInvocationWrapper(
        Database(tmp_path / "failure.db"),
        tenant_id=TENANT,
        user_id=USER,
        trace_id=TRACE,
        run_id=RUN,
        turn_id="turn_failure",
        investigation_id="inv_demo",
        tools=[],
        ledger=BudgetLedger("inv_demo", as_of="2026-11-16T03:00:00Z"),
        config_hash="cfg_failure",
    )
    executor = CompoundSkillExecutor(wrapper)
    handlers = _providers(tmp_path)
    original = handlers["pipeline.p0"]
    handlers["pipeline.p0"] = lambda args: calls.append("pipeline.p0") or original(args)
    handlers["pipeline.p1"] = fail
    handlers["pipeline.p2"] = lambda _args: calls.append("pipeline.p2") or _complete(
        tmp_path, "pipeline.p2",
    )
    platform_tools.register_compound_tools(
        wrapper, executor, step_handlers=handlers, artifact_root=tmp_path,
    )
    descriptor = generic_compound_descriptors()[0]
    terminal = _execute_family(wrapper, executor, descriptor)
    assert terminal["execution_status"] == "failed"
    assert terminal["execution"]["error"]["code"] == "compound_child_failed"
    assert calls == ["pipeline.p0", "pipeline.p1"]
    report = _finished_result(db=wrapper.db, invocation_id=terminal["invocation_id"])
    assert [step["capability_id"] for step in report["steps"]] == ["pipeline.p0", "pipeline.p1"]
    assert report["actual_child_invocation_ids"] == report["planned_child_invocation_ids"]
    assert not any(
        event["payload"].get("capability", {}).get("capability_id") == "pipeline.p2"
        for event in _events(wrapper.db)
    )
    failure_event = next(
        event for event in _events(wrapper.db)
        if event["event_type"] == "finished"
        and event["payload"].get("terminal_reason", {}) is not None
        and event["payload"]["terminal_reason"].get("code") == "provider_failed"
    )
    entry = failure_event["payload"]["actual_cost"]["entries"][0]
    assert entry["kind"] == "indirect_model"
    assert entry["usage"]["model_calls"] == 1
    assert entry["usage"]["input_tokens"] is None


def test_late_child_artifacts_coverage_and_cost_are_audit_only(tmp_path: Path) -> None:
    revision = {"value": 1}
    wrapper, executor, db, _ledger = _runtime(
        tmp_path, revision_provider=lambda: revision["value"],
    )
    # Replace only the provider while retaining the production descriptor metadata.
    def late(_args):
        revision["value"] = 2
        return _complete(tmp_path, "pipeline.p0")

    wrapper.tools["pipeline.p0"] = platform_tools.compound_step_descriptor(
        "pipeline.p0",
        late,
        require_completion=True,
        artifact_root=tmp_path,
        tenant_id=TENANT,
        user_id=USER,
    )
    descriptor = generic_compound_descriptors()[0]
    terminal = _execute_family(wrapper, executor, descriptor)
    assert terminal["execution_status"] == "late_rejected"
    child_id = terminal["child_invocation_ids"][0]
    assert wrapper.get(child_id)["execution_status"] == "late_rejected"
    parent_late = next(
        event for event in _events(db)
        if event["event_type"] == "rejected"
        and event["invocation_id"] == terminal["invocation_id"]
        and event["payload"]["rejection_kind"] == "late_result"
    )
    parent_report = parent_late["payload"]["late_result"]["result"]
    assert parent_report["evidence_refs"] == []
    assert parent_report["coverage_refs"] == []
    assert parent_report["cost_entry_ids"] == []
    assert parent_report["artifacts"] == []
    assert parent_report["audit_only_cost_entry_ids"]
    assert parent_report["audit_only_artifacts"]
    late_event = next(
        event for event in _events(db)
        if event["event_type"] == "rejected"
        and event["invocation_id"] == child_id
        and event["payload"]["rejection_kind"] == "late_result"
    )
    assert late_event["payload"]["state_effect"] == "audit_only"
    assert late_event["payload"]["late_result"]["result"]["artifacts"]
    projection = run_events.project_trace(_events(db))
    assert projection["observations"] == []
    assert projection["coverage_delta"] == []
    assert projection["unmerged_coverage"]
    assert projection["quarantined_evidence_refs"]
    assert projection["audit_only_cost_entries"]


def test_unknown_actual_cost_is_not_rewritten_as_zero(tmp_path: Path) -> None:
    wrapper, executor, db, ledger = _runtime(tmp_path)
    wrapper.tools["pipeline.p0"] = platform_tools.compound_step_descriptor(
        "pipeline.p0",
        lambda _args: _complete(tmp_path, "pipeline.p0", unknown_cost=True),
        require_completion=True,
        artifact_root=tmp_path,
        tenant_id=TENANT,
        user_id=USER,
    )
    descriptor = generic_compound_descriptors()[0]
    terminal = _execute_family(wrapper, executor, descriptor)
    assert terminal["execution_status"] == "succeeded"
    child_id = terminal["child_invocation_ids"][0]
    child = wrapper.get(child_id)
    unknown_id = child["execution"]["cost_entry_ids"][0]
    assert unknown_id.endswith("_1_unknown")
    ledger.consume_trace_events(_events(db))
    entry = next(item for item in ledger.entries if item["entry_id"] == unknown_id)
    assert set(entry["unknown_dimensions"]) == set(DIMENSIONS)
    assert all(entry["usage"][dimension] is None for dimension in DIMENSIONS)
    assert ledger.snapshot()["limits"]["model_calls"]["used"] is None


def test_async_submission_is_not_completion_or_zero_cost(tmp_path: Path) -> None:
    wrapper, executor, db, ledger = _runtime(tmp_path)
    wrapper.tools["pipeline.p0"] = platform_tools.compound_step_descriptor(
        "pipeline.p0",
        lambda _args: {"ok": True, "status": "queued", "task_id": "tsk_future"},
        require_completion=True,
        artifact_root=tmp_path,
        tenant_id=TENANT,
        user_id=USER,
    )
    descriptor = generic_compound_descriptors()[0]
    terminal = _execute_family(wrapper, executor, descriptor)
    assert terminal["execution_status"] == "failed"
    child_id = terminal["child_invocation_ids"][0]
    child = wrapper.get(child_id)
    assert child["execution_status"] == "failed"
    assert child["execution"]["error"]["code"] == "compound_step_incomplete"
    assert child["execution"]["cost_entry_ids"]
    ledger.consume_trace_events(_events(db))
    entry = next(
        item for item in ledger.entries
        if item["entry_id"] == child["execution"]["cost_entry_ids"][0]
    )
    assert set(entry["unknown_dimensions"]) == set(DIMENSIONS)
    assert all(entry["usage"][dimension] is None for dimension in DIMENSIONS)
    parent_report = next(
        event["payload"]["result"] for event in _events(db)
        if event["event_type"] == "finished"
        and event["invocation_id"] == terminal["invocation_id"]
    )
    assert parent_report["status"] == "failed"
    assert parent_report["artifacts"] == []


@pytest.mark.parametrize("bad_hash", [False, True])
def test_missing_or_mismatched_artifact_cannot_complete_step(
    tmp_path: Path,
    bad_hash: bool,
) -> None:
    wrapper, executor, db, _ledger = _runtime(tmp_path)

    def invalid(_args):
        payload = _complete(tmp_path, "pipeline.p0", bad_hash=bad_hash)
        if not bad_hash:
            (tmp_path / payload["artifacts"][0]["object_key"]).unlink()
        return payload

    wrapper.tools["pipeline.p0"] = platform_tools.compound_step_descriptor(
        "pipeline.p0",
        invalid,
        require_completion=True,
        artifact_root=tmp_path,
        tenant_id=TENANT,
        user_id=USER,
    )
    terminal = _execute_family(wrapper, executor, generic_compound_descriptors()[0])
    assert terminal["execution_status"] == "failed"
    child = wrapper.get(terminal["child_invocation_ids"][0])
    assert child["execution_status"] == "failed"
    assert child["execution"]["error"]["code"] == "compound_artifact_invalid"
    projection = run_events.project_trace(_events(db))
    assert projection["observations"] == []
    assert projection["coverage_delta"] == []


def test_planned_child_is_not_executed_or_counted_as_completed(tmp_path: Path) -> None:
    db = Database(tmp_path / "planned.db")
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT,
        user_id=USER,
        trace_id=TRACE,
        run_id=RUN,
        turn_id="turn_planned",
        investigation_id="inv_demo",
        tools=[],
        ledger=BudgetLedger("inv_demo", as_of="2026-11-16T03:00:00Z"),
        config_hash="cfg_planned",
    )
    executor = CompoundSkillExecutor(wrapper)
    parent_descriptor = CompoundSkillDescriptor(
        capability_id="compound.demo_write",
        step_capability_ids=("demo.write",),
    )
    child = ToolDescriptor(
        capability_id="demo.write",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={"type": "object", "additionalProperties": True},
        handler=lambda _args: pytest.fail("pending write must not execute"),
        permission="write",
    )
    wrapper.tools[child.capability_id] = child
    wrapper.tools[parent_descriptor.capability_id] = executor.as_tool_descriptor(parent_descriptor)
    parent = wrapper.plan(_request(
        parent_descriptor.capability_id,
        "production.planned.parent",
        arguments={},
    ))
    terminal = executor.execute(
        parent["invocation_id"],
        steps=[_request("demo.write", "production.planned.child")],
    )
    assert terminal["execution_status"] == "failed"
    assert terminal["execution"]["error"]["code"] == "compound_child_not_executed"
    child_id = terminal["child_invocation_ids"][0]
    assert wrapper.get(child_id)["execution_status"] == "not_executed"
    assert not any(
        event["event_type"] == "executed" and event["invocation_id"] == child_id
        for event in _events(db)
    )
