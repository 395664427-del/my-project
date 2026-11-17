"""043 T018: one ReAct loop, observation-driven tools and 041 projections.

The HTTP server is a local fake model, not a Planner.  Its second action is selected
from the *typed observation returned by the first tool*.  Two runs must produce two
different sequences through the same adapter and the same tool catalogue.
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.agent_runtime import PanoptesAgentRuntime
from panoptes.agent.harness import HarnessBudget, HarnessRuntime
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import TraceRef, WorkingSet
from panoptes.agent.session.stop import StopPolicy
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.unit.session.test_working_set import _assert_schema, _working_set  # noqa: E402

TENANT = "tenant_test"
USER = "user_test"
INV = "inv_test"
QUESTION = "q_root"
CATALOG = ("inspect_video_window", "detect_window", "measure_gap_window")


def _usage(*, model_calls: int = 0, input_tokens: int = 0, output_tokens: int = 0) -> dict:
    return {
        **{dimension: 0 for dimension in DIMENSIONS},
        "model_calls": model_calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "unknown_dimensions": [],
    }


def _coverage_intent() -> dict:
    return {
        "question_id": QUESTION,
        "partition": "sampled",
        "window": {
            "t_start": 0.0,
            "t_end": 2.0,
            "timebase_id": "tb_test",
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


def _localized(zh: str, en: str) -> dict:
    return {"zh": zh, "en": en}


def _provider_schema(tool_name: str) -> dict:
    if tool_name == "inspect_video_window":
        return {
            "type": "object",
            "required": ["tool", "start_s", "end_s"],
            "properties": {
                "tool": {"type": "string", "minLength": 1},
                "start_s": {"type": "number", "minimum": 0},
                "end_s": {"type": "number", "exclusiveMinimum": 0},
            },
            "additionalProperties": False,
        }
    return {
        "type": "object",
        "required": ["start_s", "end_s"],
        "properties": {
            "start_s": {"type": "number", "minimum": 0},
            "end_s": {"type": "number", "exclusiveMinimum": 0},
        },
        "additionalProperties": False,
    }


def _cost_entry(tool_name: str, tag: str, kind: str) -> dict:
    is_model = kind in {"direct_model", "indirect_model"}
    return {
        "entry_id": f"cost_{tag}_{tool_name}_{kind}",
        "kind": kind,
        "capability_id": tool_name,
        "model_profile_id": "fake-vision" if is_model else None,
        "prompt_version": "window-vlm@1" if is_model else None,
        "usage": _usage(
            model_calls=1 if is_model else 0,
            input_tokens=120 if kind == "direct_model" else 80 if is_model else 0,
            output_tokens=30 if kind == "direct_model" else 20 if is_model else 0,
        ),
    }


def _outcome(
    descriptor: ToolDescriptor,
    *,
    tag: str,
    suggested_next_tool: str | None,
    cost_kind: str,
) -> ExecutionOutcome:
    name = descriptor.capability_id
    observation_id = f"obs_{tag}_{name}"
    coverage_id = f"cov_{tag}_{name}"
    evidence = {"kind": "observation", "id": observation_id}
    typed_result = {
        "summary": f"observed:{name}",
        "suggested_next_tool": suggested_next_tool,
        "model_quote": f"quote:{name}",
    }
    observation = {
        "evidence": evidence,
        "observation_type": "visual" if name == "inspect_video_window" else "detection",
        "source_id": "src_test",
        "content_hash": "sha256:" + "a" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": typed_result,
        "artifact_refs": [],
    }
    coverage = {
        "coverage_id": coverage_id,
        "question_id": QUESTION,
        "partition": "sampled",
        "window": _coverage_intent()["window"],
        "timestamps": [
            {"t": 0.5, "frame_no": 1, "observation_id": observation_id},
            {"t": 1.5, "frame_no": 2, "observation_id": observation_id},
        ],
        "max_gap_s": 1.0,
        "roi": _coverage_intent()["roi"],
        "modality": "visual",
        "method": descriptor.method_ref,
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [evidence],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    return ExecutionOutcome(
        observations=(observation,),
        coverage_delta=(coverage,),
        cost_entries=(_cost_entry(name, tag, cost_kind),),
        budget_left=_usage(),
        result=typed_result,
    )


def _bootstrap_request() -> PlanRequest:
    return PlanRequest(
        working_set_revision=1,
        question_id=QUESTION,
        capability_id="get_conversation_context",
        arguments={},
        why=_localized("初始化会话游标。", "Initialize the session cursor."),
        expected_evidence_gain=_localized("仅建立计划游标。", "Establish a plan cursor only."),
        gap_kind="time",
        estimated_usage=_usage(),
        estimated_budget_left=_usage(),
        coverage_intent=_coverage_intent(),
        idempotency_key="session.bootstrap.planned",
    )


def _adapter(
    tmp_path: Path,
    runtime: Any,
    *,
    tag: str,
    handlers: dict[str, Any] | None = None,
    stop_policy: StopPolicy | None = None,
) -> tuple[SessionRuntimeAdapter, ToolInvocationWrapper, BudgetLedger]:
    db = Database(tmp_path / f"{tag}.db")
    ledger = BudgetLedger(
        INV,
        budget_ledger_id="bl_test",
        limits={
            "model_calls": 20,
            "input_tokens": 10_000,
            "output_tokens": 2_000,
            "cpu_s": 100,
            "wall_s": 100,
            "decoded_frames": 1_000,
            "storage_bytes": 1_000_000,
        },
    )
    descriptors = [
        ToolDescriptor(
            capability_id="get_conversation_context",
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        )
    ]
    for name in CATALOG:
        handler = None if handlers is None else handlers.get(name)
        descriptors.append(ToolDescriptor(
            capability_id=name,
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema=_provider_schema(name),
            handler=handler,
        ))
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT,
        user_id=USER,
        trace_id=f"trc_{tag}",
        run_id=f"run_{tag}",
        turn_id=f"turn_{tag}",
        investigation_id=INV,
        tools=descriptors,
        config_hash=f"cfg_{tag}",
        ledger=ledger,
    )
    # A planned fixture creates the first valid WorkingSet cursor.  It is never
    # executed and must remain not_executed after the real ReAct tools finish.
    bootstrap = wrapper.plan(_bootstrap_request())
    snapshot = _working_set().model_dump(mode="python")
    snapshot["trace_cursor"] = TraceRef.after_planned(
        trace_id=f"trc_{tag}",
        run_id=f"run_{tag}",
        last_event_id=bootstrap["trace_ref"]["last_event_id"],
        last_seq=bootstrap["trace_ref"]["last_seq"],
    )
    snapshot["budget_ledger"] = ledger.snapshot()
    working_set = WorkingSet.model_validate(snapshot)
    adapter = SessionRuntimeAdapter(
        runtime,
        invocations=wrapper,
        working_set=working_set,
        stop_policy=stop_policy,
    )
    return adapter, wrapper, ledger


def _model_call(tool_name: str, *, parent_invocation_id: str | None = None) -> dict:
    arguments: dict[str, Any] = {"start_s": 0.0, "end_s": 2.0}
    if tool_name == "inspect_video_window":
        arguments["tool"] = "scan"
    envelope = {
        "arguments": arguments,
        "question_id": QUESTION,
        "why": _localized(f"需要 {tool_name} 的证据。", f"Evidence from {tool_name} is needed."),
        "expected_evidence_gain": _localized("获得实际窗口观察。", "Gain actual window evidence."),
        "gap_kind": "time",
        "estimated_usage": _usage(),
        "coverage_intent": _coverage_intent(),
    }
    if parent_invocation_id is not None:
        envelope["parent_invocation_id"] = parent_invocation_id
    return {
        "id": f"fake_{tool_name}_{parent_invocation_id or 'root'}",
        "type": "function",
        "function": {"name": tool_name, "arguments": json.dumps(envelope)},
    }


class _FakeModel:
    """Choose call two only after reading call one's typed tool observation."""

    def __init__(self, scenario: str):
        self.scenario = scenario
        self.bodies: list[dict] = []
        self.chosen: list[str] = []
        self.observation_driven: list[dict] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # noqa: A003
                pass

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                fake.bodies.append(body)
                tool_messages = [m for m in body.get("messages", []) if m.get("role") == "tool"]
                if not tool_messages:
                    name = "inspect_video_window" if fake.scenario == "alpha" else "detect_window"
                    message = {"role": "assistant", "content": "", "tool_calls": [_model_call(name)]}
                    finish = "tool_calls"
                    fake.chosen.append(name)
                else:
                    latest = json.loads(tool_messages[-1]["content"])
                    if latest.get("error"):
                        message = {"role": "assistant", "content": f"tool_error:{latest['error']}"}
                        finish = "stop"
                        response = {
                            "id": "chatcmpl-fake",
                            "object": "chat.completion",
                            "created": 0,
                            "model": "fake-vision",
                            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                        }
                        raw = json.dumps(response).encode()
                        self.send_response(200)
                        self.send_header("content-type", "application/json")
                        self.send_header("content-length", str(len(raw)))
                        self.end_headers()
                        self.wfile.write(raw)
                        return
                    suggested = latest.get("result", {}).get("suggested_next_tool")
                    if suggested:
                        fake.observation_driven.append({
                            "observed_invocation": latest["invocation_id"],
                            "observed_result": latest["result"]["summary"],
                            "selected_tool": suggested,
                        })
                        fake.chosen.append(suggested)
                        parent = latest["invocation_id"] if suggested == "measure_gap_window" else None
                        message = {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [_model_call(suggested, parent_invocation_id=parent)],
                        }
                        finish = "tool_calls"
                    else:
                        message = {"role": "assistant", "content": f"finished:{latest['result']['summary']}"}
                        finish = "stop"
                response = {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fake-vision",
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
                raw = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        return Handler

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def _harness() -> HarnessRuntime:
    return HarnessRuntime(SimpleNamespace(
        agent_runtime="openjiuwen",
        agent_concurrency=1,
        agent_verify_ssl=False,
    ))


def test_fake_model_observes_before_two_different_tool_sequences(tmp_path: Path) -> None:
    pytest.importorskip("openjiuwen")
    scenarios = {
        "alpha": (["inspect_video_window", "detect_window"], "direct_model"),
        "beta": (["detect_window", "measure_gap_window"], "indirect_model"),
    }
    evidence: dict[str, dict] = {}
    for scenario, (expected_sequence, second_cost_kind) in scenarios.items():
        fake = _FakeModel(scenario)
        runtime: Any = _harness()
        if scenario == "beta":
            # Reuse PanoptesAgentRuntime.harness directly; never call its legacy
            # run() pre-planner.  The same three HTTP turns prove that boundary.
            runtime = PanoptesAgentRuntime(SimpleNamespace(
                agent_runtime="openjiuwen",
                agent_concurrency=1,
                agent_verify_ssl=False,
            ))
        harness = getattr(runtime, "harness", runtime)
        try:
            handlers = {}
            for name in CATALOG:
                suggested = expected_sequence[1] if name == expected_sequence[0] else None
                kind = second_cost_kind if name == expected_sequence[1] else "tool"
                descriptor = ToolDescriptor(
                    capability_id=name,
                    capability_version="1.0.0",
                    provider_id="builtin.test",
                    provider_version="1.0.0",
                    input_schema=_provider_schema(name),
                )
                handlers[name] = (
                    lambda _args, d=descriptor, n=suggested, k=kind, s=scenario: _outcome(
                        d, tag=s, suggested_next_tool=n, cost_kind=k,
                    )
                )
            adapter, wrapper, _ledger = _adapter(tmp_path, runtime, tag=scenario, handlers=handlers)
            result = adapter.run(
                query=f"{scenario} investigation",
                system_prompt="Read each tool observation before choosing the next action.",
                model="fake-vision",
                resolved=Resolved(
                    source="test",
                    base_url=fake.base_url,
                    api_key="test-key",
                    fast_model="fake-vision",
                    strong_model="fake-vision",
                    models=["fake-vision"],
                    vision=True,
                ),
                budget=HarnessBudget(max_iterations=4, max_tool_calls=4, timeout_s=20),
            )
            assert result.harness.ok, result.harness.error
            assert fake.chosen == expected_sequence
            assert len(fake.bodies) == 3, "only ReAct model turns; no pre-ReAct Planner call"
            assert len(fake.observation_driven) == 1
            assert fake.observation_driven[0]["selected_tool"] == expected_sequence[1]
            assert any(
                any(m.get("role") == "tool" for m in body.get("messages", []))
                for body in fake.bodies[1:]
            ), "the next model turn must contain the actual first-tool observation"

            catalogues = [
                {tool["function"]["name"] for tool in body.get("tools", [])}
                for body in fake.bodies
            ]
            assert catalogues[0] == set(CATALOG) | {"get_conversation_context"}
            assert all(catalogue == catalogues[0] for catalogue in catalogues)

            projection = run_events.trace_projection(
                wrapper.db, TENANT, USER, f"trc_{scenario}",
            )
            bootstrap = projection["invocations"][_bootstrap_id(wrapper)]
            assert bootstrap["execution_status"] == "not_executed"
            assert bootstrap["planned"] is not None and bootstrap["executed"] is None
            event_types = [event["event_type"] for event in projection["events"]]
            assert event_types.count("planned") == 3  # bootstrap + two model-selected tools
            assert event_types.count("executed") == 2
            assert event_types.count("observed") == 2
            assert event_types.count("finished") == 2
            assert dict(wrapper.db.one("SELECT COUNT(*) AS n FROM agent_runs"))["n"] == 0
            _assert_schema("WorkingSet", result.working_set.model_dump(mode="json"))
            actual_names = [
                item["planned"]["payload"]["capability"]["capability_id"]
                for item in result.accepted_invocations
            ]
            assert actual_names == expected_sequence
            assert [item["execution_status"] for item in result.accepted_invocations] == [
                "succeeded", "succeeded",
            ]

            entries = result.working_set.budget_ledger["entries"]
            second_entry = next(entry for entry in entries if entry["kind"] == second_cost_kind)
            assert second_entry["usage"]["model_calls"] == 1
            assert second_entry["model_profile_id"] == "fake-vision"
            assert second_entry["prompt_version"] == "window-vlm@1"
            if second_cost_kind == "indirect_model":
                finished = next(
                    event for event in projection["events"]
                    if event["event_type"] == "finished"
                    and any(
                        entry["entry_id"] == second_entry["entry_id"]
                        for entry in event["payload"]["actual_cost"]["entries"]
                    )
                )
                assert finished["parent_invocation_id"] == fake.observation_driven[0]["observed_invocation"]
            expected_coverage = {f"cov_{scenario}_{name}" for name in expected_sequence}
            assert expected_coverage <= set(result.working_set.coverage_cube["observation_ids"])
            sampled = result.working_set.coverage_cube["partitions"]["sampled"]
            assert expected_coverage <= {
                coverage_id for segment in sampled for coverage_id in segment["coverage_ids"]
            }
            assert result.working_set.evidence_graph_ref.revision > 1
            assert not result.unmerged_coverage
            assert not result.quarantined_evidence_refs
            evidence[scenario] = {
                "sequence": fake.chosen,
                "http_calls": len(fake.bodies),
                "catalogue": catalogues[0],
            }
        finally:
            harness.shutdown()
            fake.close()
    assert evidence["alpha"]["sequence"] != evidence["beta"]["sequence"]
    assert evidence["alpha"]["http_calls"] == evidence["beta"]["http_calls"] == 3
    assert evidence["alpha"]["catalogue"] == evidence["beta"]["catalogue"]


def _events(wrapper: ToolInvocationWrapper) -> list[dict]:
    return run_events.read_trace(
        wrapper.db,
        TENANT,
        USER,
        wrapper.trace_id,
        after_seq=0,
        limit=1000,
    )


def _bootstrap_id(wrapper: ToolInvocationWrapper) -> str:
    for invocation_id, view in run_events.project_trace(_events(wrapper))["invocations"].items():
        if view["planned"]["idempotency_key"] == "session.bootstrap.planned":
            return invocation_id
    raise AssertionError("bootstrap planned invocation missing")


def test_executing_has_no_forced_cost_and_late_or_cancelled_only_quarantines(tmp_path: Path) -> None:
    for mode in ("late", "cancelled"):
        harness = _harness()
        state = {"revision": 1}
        executing_views = []
        holder = {}

        def handler(_args, *, _mode=mode, _state=state, _views=executing_views, _holder=holder):
            invocation_id = _holder["invocation_id"]
            _views.append(_holder["wrapper"].get(invocation_id))
            if _mode == "late":
                _state["revision"] = 2
            else:
                _holder["wrapper"].cancel(invocation_id, current_working_set_revision=1)
            return _outcome(
                _holder["descriptor"],
                tag=_mode,
                suggested_next_tool=None,
                cost_kind="direct_model",
            )

        descriptor = ToolDescriptor(
            capability_id="inspect_video_window",
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema=_provider_schema("inspect_video_window"),
        )
        handlers = {"inspect_video_window": handler}
        adapter, wrapper, _ledger = _adapter(tmp_path, harness, tag=mode, handlers=handlers)
        wrapper.revision_provider = lambda _state=state: _state["revision"]
        holder.update(wrapper=wrapper, descriptor=descriptor)
        request = PlanRequest(
            working_set_revision=1,
            question_id=QUESTION,
            capability_id="inspect_video_window",
            arguments={"tool": "scan", "start_s": 0.0, "end_s": 2.0},
            why=_localized("注入迟到或取消。", "Inject a late or cancelled result."),
            expected_evidence_gain=_localized("验证隔离语义。", "Verify quarantine semantics."),
            gap_kind="time",
            estimated_usage=_usage(),
            coverage_intent=_coverage_intent(),
            idempotency_key=f"{mode}.invocation.planned",
        )
        planned = wrapper.plan(request)
        holder["invocation_id"] = planned["invocation_id"]
        before = adapter.working_set
        terminal = wrapper.execute(planned["invocation_id"], current_working_set_revision=state["revision"])
        assert executing_views[0]["execution_status"] == "executing"
        assert executing_views[0]["execution"]["cost_entry_ids"] == []
        assert terminal["execution_status"] == "late_rejected"

        observed = adapter.observations.observe(planned["invocation_id"])
        assert observed.merged is False
        assert adapter.working_set.revision == before.revision
        assert adapter.working_set.budget_ledger["entries"] == []
        assert adapter.working_set.coverage_cube == before.coverage_cube
        projection = run_events.project_trace(_events(wrapper))
        assert projection["observations"] == []
        assert projection["coverage_delta"] == []
        assert len(projection["unmerged_coverage"]) == 1
        assert len(projection["quarantined_evidence_refs"]) == 1
        assert projection["audit_only_cost_entries"]
        assert adapter.unmerged_coverage
        assert adapter.quarantined_evidence_refs
        harness.shutdown()


def test_stop_policy_hook_is_explicit_and_does_not_change_runtime_state(tmp_path: Path) -> None:
    adapter, _wrapper, _ledger = _adapter(
        tmp_path, _harness(), tag="stop_hook", stop_policy=StopPolicy(),
    )
    before = adapter.working_set
    decision = adapter.propose_stop(evidence_graph=None)
    assert decision is not None
    assert decision.status == "unknown"
    assert adapter.working_set is before
    adapter.harness.shutdown()
