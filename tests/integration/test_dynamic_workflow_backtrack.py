"""045 T038: Live ReActAgent integration tests for Wing B Rails & VisualWorkingMemory (SC-004/005)."""
from __future__ import annotations

import asyncio
import json
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.harness import HarnessBudget, HarnessRuntime
from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.rails.completion_rail import TaskCompletionRail
from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
from panoptes.agent.harness.rails.skill_rail import SkillUseRail
from panoptes.agent.harness.rails.subagent_rail import SubagentRail, SubagentScopeError
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.contracts import LocalizedText
from panoptes.agent.session.invocation import ExecutionOutcome, PlanRequest, ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import Hypothesis, HypothesisSet, TraceRef, WorkingSet
from panoptes.agent.session.stop import StopPolicy
from panoptes.evidence.graph import EvidenceGraph
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.unit.session.test_working_set import _working_set  # noqa: E402

pytestmark = pytest.mark.integration

TENANT = "tenant_test"
USER = "user_test"
INV = "inv_test"


def _usage(*, model_calls: int = 0, input_tokens: int = 0, output_tokens: int = 0) -> dict:
    return {
        **{d: 0 for d in DIMENSIONS},
        "model_calls": model_calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "unknown_dimensions": [],
    }


def _coverage_intent(qid: str = "q_turn_1") -> dict:
    return {
        "question_id": qid,
        "partition": "sampled",
        "window": {"t_start": 0.0, "t_end": 5.0, "timebase_id": "tb_dyn", "timebase_version": "decoded-v1"},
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


def _verbose_outcome(descriptor: ToolDescriptor, *, idx: int, window: tuple[float, float]) -> ExecutionOutcome:
    obs_id = f"obs_dyn_{idx}"
    cov_id = f"cov_dyn_{idx}"
    long_note = f"Detailed multi-frame visual inspection window {window[0]}-{window[1]}s " + ("frame_detail " * 55)
    typed_payload = {
        "summary": f"window {window[0]}-{window[1]}s checked",
        "detail": long_note,
        "model_quote": f"quote_{idx}: corridor clear in {window[0]}-{window[1]}s",
    }
    observation = {
        "evidence": {"kind": "observation", "id": obs_id},
        "observation_type": "visual",
        "source_id": "v_cam1",
        "content_hash": "sha256:" + f"{idx}" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": typed_payload,
        "artifact_refs": [{"kind": "artifact", "id": f"art_dyn_{idx}"}],
    }
    coverage = {
        "coverage_id": cov_id,
        "question_id": "q_turn_1",
        "partition": "sampled",
        "window": {
            "t_start": window[0],
            "t_end": window[1],
            "timebase_id": "tb_dyn",
            "timebase_version": "decoded-v1",
        },
        "timestamps": [
            {"t": round(window[0] + 0.5 + step * 1.0, 3), "frame_no": idx * 10 + step, "observation_id": obs_id}
            for step in range(max(1, int(window[1] - window[0])))
            if window[0] + 0.5 + step * 1.0 < window[1]
        ],
        "max_gap_s": 1.0,
        "roi": _coverage_intent()["roi"],
        "modality": "visual",
        "method": descriptor.method_ref,
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [{"kind": "observation", "id": obs_id}],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    cost = {
        "entry_id": f"cost_dyn_{idx}",
        "kind": "tool",
        "capability_id": descriptor.capability_id,
        "model_profile_id": None,
        "prompt_version": None,
        "usage": _usage(),
    }
    return ExecutionOutcome(
        observations=(observation,),
        coverage_delta=(coverage,),
        cost_entries=(cost,),
        budget_left=_usage(),
        result=typed_payload,
    )


class _BacktrackHttpServer:
    """Real OpenAI chat-completions server that tests live ReAct Rails + ContextWindow."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self._tool_step = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                call_idx = len(outer.bodies)
                outer.bodies.append(body)
                msgs = body.get("messages") or []
                has_steering = any("[STEERING]" in str(m.get("content") or "") for m in msgs)

                if call_idx == 0:
                    # Attempt premature answer without calling any tool -> CompletionRail MUST push steering
                    message = {
                        "role": "assistant",
                        "content": "Premature answer without calling any visual tool.",
                    }
                    finish = "stop"
                elif has_steering and outer._tool_step < 3:
                    outer._tool_step += 1
                    idx = outer._tool_step
                    if idx == 1:
                        tool_name = "inspect_video_window"
                        inner_args = {"tool": "scan", "start_s": 0.0, "end_s": 5.0}
                    else:
                        tool_name = "detect_window"
                        inner_args = {"start_s": float(idx * 5), "end_s": float((idx + 1) * 5)}
                    envelope = {
                        "arguments": inner_args,
                        "question_id": "q_turn_1",
                        "why": {"zh": "需要视觉窗口证据", "en": "Need visual window evidence"},
                        "expected_evidence_gain": {"zh": "获取关键帧观察", "en": "Obtain frame observation"},
                        "gap_kind": "time",
                        "estimated_usage": _usage(),
                        "coverage_intent": _coverage_intent(),
                    }
                    message = {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": f"call_dyn_{idx}",
                            "type": "function",
                            "function": {
                                "name": tool_name,
                                "arguments": json.dumps(envelope),
                            },
                        }],
                    }
                    finish = "tool_calls"
                else:
                    message = {
                        "role": "assistant",
                        "content": "在 10.0–20.0s 走廊区域观察到背包交接候选项。",
                    }
                    finish = "stop"

                resp = {
                    "id": f"chatcmpl-dyn-{call_idx}",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fake-vision",
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                }
                raw = json.dumps(resp).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        return Handler

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def test_live_react_loop_rail_steering_memory_folding_and_prompt_injection(tmp_path: Path) -> None:
    """SC-004 / SC-005: Live ReActAgent executes PlanningRail prompt mutation, SkillUseRail
    filtering/injection, CompletionRail push_steering interception, and VisualWorkingMemory
    ContextWindow folding over real HTTP LLM requests.
    """
    pytest.importorskip("openjiuwen")
    now = datetime.now(UTC)
    db = Database(tmp_path / "live-rails.db")
    ledger = BudgetLedger(
        INV,
        budget_ledger_id="bl_live_rails",
        limits={
            "model_calls": 20,
            "input_tokens": 50_000,
            "output_tokens": 10_000,
            "cpu_s": 100,
            "wall_s": 100,
            "decoded_frames": 1000,
            "storage_bytes": 1_000_000,
        },
    )

    call_counter = {"n": 0}
    descriptors = [
        ToolDescriptor(
            capability_id="get_conversation_context",
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        )
    ]
    for cap in ("inspect_video_window", "detect_window"):
        props = (
            {"tool": {"type": "string"}, "start_s": {"type": "number"}, "end_s": {"type": "number"}}
            if cap == "inspect_video_window"
            else {"start_s": {"type": "number"}, "end_s": {"type": "number"}}
        )
        req_fields = ["tool", "start_s", "end_s"] if cap == "inspect_video_window" else ["start_s", "end_s"]
        d = ToolDescriptor(
            capability_id=cap,
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema={
                "type": "object",
                "required": req_fields,
                "properties": props,
                "additionalProperties": False,
            },
        )

        def _handler(args: dict[str, Any], _d: ToolDescriptor = d) -> ExecutionOutcome:
            call_counter["n"] += 1
            return _verbose_outcome(
                _d,
                idx=call_counter["n"],
                window=(float(args.get("start_s", 0.0)), float(args.get("end_s", 5.0))),
            )

        descriptors.append(
            ToolDescriptor(
                capability_id=d.capability_id,
                capability_version=d.capability_version,
                provider_id=d.provider_id,
                provider_version=d.provider_version,
                input_schema=d.input_schema,
                handler=_handler,
            )
        )

    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT,
        user_id=USER,
        trace_id="trc_dyn_live",
        run_id="run_dyn_live",
        turn_id="turn_dyn_live",
        investigation_id=INV,
        tools=descriptors,
        config_hash="cfg_dyn_live",
        ledger=ledger,
    )
    bootstrap = wrapper.plan(
        PlanRequest(
            working_set_revision=1,
            question_id="q_turn_1",
            capability_id="get_conversation_context",
            arguments={},
            why={"zh": "初始化游标", "en": "Bootstrap"},
            expected_evidence_gain={"zh": "游标", "en": "Cursor"},
            gap_kind="time",
            estimated_usage=_usage(),
            estimated_budget_left=_usage(),
            coverage_intent=_coverage_intent(),
            idempotency_key="dyn.bootstrap.0001",
        )
    )
    base_ws = _working_set()
    qg = base_ws.question_graph.model_copy(
        update={
            "root_question_ids": ("q_turn_1",),
            "questions": (
                base_ws.question_graph.questions[0].model_copy(
                    update={"question_id": "q_turn_1", "status": "investigating"},
                ),
            ),
        }
    )
    hs = HypothesisSet(
        hypothesis_set_id="hs_dyn_live",
        investigation_id=INV,
        revision=2,
        as_of=now,
        status="open",
        hypotheses=(
            Hypothesis(
                hypothesis_id="hyp_w1_east",
                question_id="q_turn_1",
                statement=LocalizedText(zh="0-5s 东门交接", en="East door 0-5s"),
                status="falsified",
                counter_evidence_ids=("obs_prior_east",),
                created_at=now,
                updated_at=now,
            ),
            Hypothesis(
                hypothesis_id="hyp_w2_corridor",
                question_id="q_turn_1",
                statement=LocalizedText(zh="10-20s 走廊交接", en="Corridor 10-20s"),
                status="active",
                created_at=now,
                updated_at=now,
            ),
        ),
    )
    cube = dict(base_ws.coverage_cube)
    cube["negative_assessments"] = [
        {
            "assessment_id": "cov_neg_50_60",
            "question_id": "q_turn_1",
            "source_id": "v_cam1",
            "window": {"t_start": 50.0, "t_end": 60.0},
            "roi": {"kind": "full_frame"},
            "max_gap_s": 0.5,
            "negative_ready": True,
        }
    ]
    ws = base_ws.model_copy(
        update={
            "revision": 2,
            "question_graph": qg,
            "hypothesis_set": hs,
            "coverage_cube": cube,
            "budget_ledger": ledger.snapshot(),
            "trace_cursor": TraceRef.after_planned(
                trace_id="trc_dyn_live",
                run_id="run_dyn_live",
                last_event_id=bootstrap["trace_ref"]["last_event_id"],
                last_seq=bootstrap["trace_ref"]["last_seq"],
            ),
        }
    )

    http = _BacktrackHttpServer()
    harness = HarnessRuntime(SimpleNamespace(
        agent_runtime="openjiuwen",
        agent_concurrency=1,
        agent_verify_ssl=False,
        investigation_projection_max_tokens=320,
    ))
    try:
        adapter = SessionRuntimeAdapter(
            harness,
            invocations=wrapper,
            working_set=ws,
            stop_policy=StopPolicy(),
        )
        result = adapter.run(
            query="查清背包交接过程",
            system_prompt="Investigate dynamically and verify before answering.",
            model="fake-vision",
            resolved=Resolved(
                source="test",
                base_url=http.base_url,
                api_key="test-key",
                fast_model="fake-vision",
                strong_model="fake-vision",
                models=["fake-vision"],
                vision=True,
            ),
            budget=HarnessBudget(max_iterations=8, max_tool_calls=6, timeout_s=20),
            skill_cards=(
                {
                    "skill_name": "handover_audit",
                    "skill_version": "1.0.0",
                    "tools": ["inspect_video_window", "unregistered_evil_write"],
                },
            ),
            token_budget_target=320,
        )
        assert result.harness.ok, result.harness.error
        # Call 0 tried premature stop -> steered -> Call 1 tool1 -> Call 2 tool2 -> Call 3 tool3 -> Call 4 answer
        assert len(http.bodies) == 5

        first_sys = "\n".join(
            str(m.get("content") or "") for m in http.bodies[0]["messages"] if m.get("role") == "system"
        )
        first_tail = str(http.bodies[0]["messages"][-1].get("content") or "")
        assert "q_turn_1" in first_tail
        assert "handover_audit@1.0.0" in first_sys
        assert "unregistered_evil_write" not in first_sys

        # Call 1 MUST receive real [STEERING] message injected by ReActAgent._inner_invoke from CompletionRail
        assert any(
            "[STEERING]" in str(m.get("content") or "")
            for m in http.bodies[1]["messages"]
        )

        # Final model call MUST preserve identical system[0] prefix & carry [VisualWorkingMemory] in tail block
        final_msgs = http.bodies[-1]["messages"]
        final_sys = "\n".join(str(m.get("content") or "") for m in final_msgs if m.get("role") == "system")
        assert final_sys == first_sys
        final_tail = str(final_msgs[-1].get("content") or "")
        assert "[VisualWorkingMemory" in final_tail
        assert "cov_neg_50_60" in final_tail
        tool_msgs = [str(m.get("content") or "") for m in final_msgs if m.get("role") == "tool"]
        assert len(tool_msgs) == 3
        assert tool_msgs[0].startswith("[FOLDED_TOOL ")
        assert len(tool_msgs[0]) < 180
        assert "obs_dyn_1" in tool_msgs[0]
        assert not tool_msgs[-1].startswith("[FOLDED_TOOL ")

        rail_actions = [(e["rail_id"], e["hook_event"], e["action_taken"]) for e in result.harness.rail_events]
        assert ("task_planning_rail", "BEFORE_MODEL_CALL", "inject_working_set_snapshot") in rail_actions
        assert ("skill_use_rail", "BEFORE_MODEL_CALL", "inject_declarative_skill_card") in rail_actions
        assert ("task_completion_rail", "AFTER_MODEL_CALL", "push_steering_reopen") in rail_actions
        assert ("visual_working_memory", "ON_GET_CONTEXT_WINDOW", "fold_observations_preserve_pointers") in rail_actions
        assert ("task_completion_rail", "AFTER_MODEL_CALL", "allow_stop") in rail_actions

        trace_rows = run_events.read_trace(db, TENANT, USER, "trc_dyn_live", after_seq=0, limit=500)
        persisted_rail_actions = [
            ev["payload"]["changes"]["rail_trace"]["action_taken"]
            for ev in trace_rows
            if ev.get("event_type") == "revised"
            and isinstance((ev.get("payload") or {}).get("changes"), dict)
            and "rail_trace" in ev["payload"]["changes"]
        ]
        assert "push_steering_reopen" in persisted_rail_actions
        assert "fold_observations_preserve_pointers" in persisted_rail_actions
    finally:
        harness.shutdown()
        http.close()


def test_no_fake_rail_events_when_hooks_do_not_execute_and_subagent_isolation() -> None:
    """Offline helper calls or missing push_steering channel must never emit fake execution telemetry;
    SubagentRail keeps child claims suspected / body_eligible=False under tenant isolation.
    """
    emitter = RailTraceEmitter()
    ws = SimpleNamespace(
        revision=2,
        question_graph=SimpleNamespace(required_open_question_ids=("q_turn_1",), questions=[]),
        hypothesis_set=SimpleNamespace(hypotheses=[]),
        coverage_cube={"partitions": {"sampled": [], "inspected": [], "failed": []}},
    )
    planning = TaskPlanningRail(working_set_provider=lambda: ws, trace_emitter=emitter, lang="zh")
    planning.build_hint_packet()
    skill = SkillUseRail(registered_tools=("inspect_video_window",), trace_emitter=emitter, lang="zh")
    skill.mount_skill_card({"skill_name": "audit_only", "tools": ["inspect_video_window"]})
    completion = TaskCompletionRail(
        working_set_provider=lambda: ws,
        stop_evaluator=lambda: SimpleNamespace(
            status="unknown",
            reasons=[{"code": "required_questions_open", "text_zh": "open", "text_en": "open"}],
        ),
        trace_emitter=emitter,
    )
    # ctx without push_steering must NEVER emit fake push_steering_reopen
    asyncio.run(completion.after_model_call(SimpleNamespace(ai_message=SimpleNamespace(tool_calls=[]))))
    assert emitter.events == []

    subagent_rail = SubagentRail(
        parent_investigation_id="inv_sub_1",
        parent_run_id="run_sub_1",
        tenant_id="tenant_a",
        user_id="user_a",
        authorized_source_ids=("v_cam1", "v_cam2"),
        trace_emitter=emitter,
    )
    with pytest.raises(SubagentScopeError) as exc_info:
        subagent_rail.create_lease(
            requested_source_ids=["v_unauthorized"],
            parent_remaining_budget={"max_model_calls": 4, "max_wall_s": 30.0},
            objective_zh="越权检查",
            objective_en="Unauthorized check",
        )
    assert exc_info.value.status == 404

    parent_graph = EvidenceGraph(
        evidence_graph_id="evg_parent_1",
        investigation_id="inv_sub_1",
        tenant_id="tenant_a",
        user_id="user_a",
        revision=1,
        as_of=datetime.now(UTC),
        status="active",
        policy_version="session.policy@1",
    )
    lease = subagent_rail.create_lease(
        requested_source_ids=["v_cam2"],
        parent_remaining_budget={"max_model_calls": 4, "max_wall_s": 30.0},
        objective_zh="核查走廊视角",
        objective_en="Inspect corridor camera",
    )
    merge_res = subagent_rail.execute_and_merge(
        lease,
        parent_graph=parent_graph,
        subagent_runner=lambda _l: {"evidence_graph": None, "failed_ranges": [], "cost_entries": []},
        working_set_revision=3,
    )
    assert merge_res["failed_ranges"] == []
