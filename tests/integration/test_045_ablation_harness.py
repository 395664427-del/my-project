"""045 T040: Live 3-arm harness mechanism comparison (`baseline_no_rails` vs `wing_b_rails_only` vs `wing_ab_full`).

NOTE: This integration test uses a deterministic local OpenAI HTTP server stub to compare live
`ReActAgent` loop wiring, prompt/context mutations, steering behavior, and Wing A tool exposure
across all 3 ablation arms. It proves mechanism parity; it is NOT a real-model accuracy eval.
"""
from __future__ import annotations

import json
import sys
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent.harness import HarnessBudget, HarnessRuntime
from panoptes.agent.harness.runtime import WING_A_TOOLS
from panoptes.agent.harness.specs import ROLE_TOOLS
from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.invocation import ExecutionOutcome, PlanRequest, ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import TraceRef
from panoptes.agent.session.stop import StopPolicy
from panoptes.agent.tools.interaction import interact_attribute
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.unit.session.test_working_set import _working_set  # noqa: E402

pytestmark = pytest.mark.integration

TENANT = "tenant_test"
USER = "user_test"
INV = "inv_test"


def _usage() -> dict[str, Any]:
    return {**{d: 0 for d in DIMENSIONS}, "unknown_dimensions": []}


def _coverage_intent() -> dict[str, Any]:
    return {
        "question_id": "q_turn_1",
        "partition": "sampled",
        "window": {"t_start": 0.0, "t_end": 6.0, "timebase_id": "tb_abl", "timebase_version": "decoded-v1"},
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


class _AblationHttpServer:
    """Tries an immediate stop first; reacts if [STEERING] arrives or Wing A tools are offered."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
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
                idx = len(outer.bodies)
                outer.bodies.append(body)
                msgs = body.get("messages") or []
                tool_names = {
                    (t.get("function") or {}).get("name")
                    for t in (body.get("tools") or [])
                }
                tool_results = [m for m in msgs if m.get("role") == "tool"]
                has_steering = any("[STEERING]" in str(m.get("content") or "") for m in msgs)

                if idx == 0:
                    # Premature guess without looking; baseline allows this stop, Wing B steers!
                    msg = {"role": "assistant", "content": "Uninspected initial guess."}
                    finish = "stop"
                elif has_steering and not tool_results:
                    if "interact_attribute" in tool_names:
                        chosen_name = "interact_attribute"
                        inner_args = {"subject_track_id": "trk_a", "object_track_id": "trk_b", "predicate": "contact"}
                    else:
                        chosen_name = "inspect_video_window"
                        inner_args = {"tool": "scan", "start_s": 0.0, "end_s": 6.0}
                    envelope = {
                        "arguments": inner_args,
                        "question_id": "q_turn_1",
                        "why": {"zh": "核查目标动作", "en": "Verify target action"},
                        "expected_evidence_gain": {"zh": "获取观测/交互证据", "en": "Collect observation/interaction evidence"},
                        "gap_kind": "time",
                        "estimated_usage": _usage(),
                        "coverage_intent": _coverage_intent(),
                    }
                    msg = {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "call_abl_1",
                            "type": "function",
                            "function": {"name": chosen_name, "arguments": json.dumps(envelope)},
                        }],
                    }
                    finish = "tool_calls"
                else:
                    msg = {"role": "assistant", "content": "已完成工具观测与边界核查。"}
                    finish = "stop"

                resp = {
                    "id": f"chatcmpl-abl-{idx}",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fake-vision",
                    "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 15, "completion_tokens": 8, "total_tokens": 23},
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


def _run_live_ablation_arm(tmp_path: Path, arm: str) -> dict[str, Any]:
    db = Database(tmp_path / f"{arm}.db")
    ledger = BudgetLedger(
        INV,
        budget_ledger_id=f"bl_{arm}",
        limits={
            "model_calls": 20, "input_tokens": 50_000, "output_tokens": 10_000,
            "cpu_s": 100, "wall_s": 100, "decoded_frames": 1000, "storage_bytes": 1_000_000,
        },
    )

    def _scan_handler(_args: dict[str, Any]) -> ExecutionOutcome:
        obs_id = f"obs_{arm}_scan"
        return ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": obs_id},
                "observation_type": "visual",
                "source_id": "v_1",
                "content_hash": "sha256:" + "a" * 64,
                "validity": "valid",
                "semantic_status": "succeeded",
                "typed_payload": {"summary": "scanned 0-6s", "model_quote": "quote_scan"},
                "artifact_refs": [{"kind": "artifact", "id": "art_abl_1"}],
            },),
            coverage_delta=({
                "coverage_id": f"cov_{arm}_scan",
                "question_id": "q_turn_1",
                "partition": "sampled",
                "window": _coverage_intent()["window"],
                "timestamps": [
                    {"t": float(t) + 0.5, "frame_no": t * 2 + 1, "observation_id": obs_id}
                    for t in range(6)
                ],
                "max_gap_s": 1.0,
                "roi": _coverage_intent()["roi"],
                "modality": "visual",
                "method": {"capability_id": "inspect_video_window", "capability_version": "1.0.0", "provider_id": "builtin.test", "provider_version": "1.0.0", "parameters_hash": "sha256:" + "0" * 64},
                "semantic_status": "succeeded",
                "measurement_validity": "not_applicable",
                "evidence_refs": [{"kind": "observation", "id": obs_id}],
                "record_status": "committed",
                "supersedes": [],
                "derivation": "tool_result",
            },),
            cost_entries=({"entry_id": f"cost_{arm}_scan", "kind": "tool", "capability_id": "inspect_video_window", "model_profile_id": None, "prompt_version": None, "usage": _usage()},),
            budget_left=_usage(),
            result={"summary": "scanned 0-6s"},
        )

    def _interact_handler(args: dict[str, Any]) -> ExecutionOutcome:
        tracks = [
            {"track_id": "trk_a", "boxes": [{"t": 5.0, "bbox_xywh": [50.0, 50.0, 40.0, 80.0]}]},
            {"track_id": "trk_b", "boxes": [{"t": 5.0, "bbox_xywh": [70.0, 60.0, 40.0, 80.0]}]},
        ]
        res = interact_attribute(
            tracks,
            subject_track_id=str(args.get("subject_track_id") or "trk_a"),
            object_track_id=str(args.get("object_track_id") or "trk_b"),
            predicate=str(args.get("predicate") or "contact"),
        )
        obs_id = f"obs_{arm}_interact"
        return ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": obs_id},
                "observation_type": "tool_output",
                "source_id": "v_1",
                "content_hash": "sha256:" + "b" * 64,
                "validity": "valid",
                "semantic_status": "succeeded",
                "typed_payload": res,
                "artifact_refs": [{"kind": "artifact", "id": "art_abl_int"}],
            },),
            coverage_delta=({
                "coverage_id": f"cov_{arm}_interact",
                "question_id": "q_turn_1",
                "partition": "measured",
                "window": _coverage_intent()["window"],
                "timestamps": [
                    {"t": round(0.5 + t * 0.5, 2), "frame_no": t + 1, "observation_id": obs_id}
                    for t in range(11)
                ],
                "max_gap_s": 0.5,
                "roi": _coverage_intent()["roi"],
                "modality": "visual",
                "method": {"capability_id": "interact_attribute", "capability_version": "1.0.0", "provider_id": "builtin.test", "provider_version": "1.0.0", "parameters_hash": "sha256:" + "0" * 64},
                "semantic_status": "succeeded",
                "measurement_validity": "valid",
                "evidence_refs": [{"kind": "observation", "id": obs_id}],
                "record_status": "committed",
                "supersedes": [],
                "derivation": "tool_result",
            },),
            cost_entries=({"entry_id": f"cost_{arm}_int", "kind": "tool", "capability_id": "interact_attribute", "model_profile_id": None, "prompt_version": None, "usage": _usage()},),
            budget_left=_usage(),
            result=res,
        )

    descriptors = [
        ToolDescriptor(
            capability_id="get_conversation_context",
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        ),
        ToolDescriptor(
            capability_id="inspect_video_window",
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema={
                "type": "object",
                "required": ["tool", "start_s", "end_s"],
                "properties": {"tool": {"type": "string"}, "start_s": {"type": "number"}, "end_s": {"type": "number"}},
                "additionalProperties": False,
            },
            handler=_scan_handler,
        ),
    ]
    for wing_tool in sorted(WING_A_TOOLS):
        if wing_tool not in ROLE_TOOLS["assistant"]:
            continue
        descriptors.append(
            ToolDescriptor(
                capability_id=wing_tool,
                capability_version="1.0.0",
                provider_id="builtin.test",
                provider_version="1.0.0",
                input_schema={"type": "object", "properties": {
                    "subject_track_id": {"type": "string"},
                    "object_track_id": {"type": "string"},
                    "predicate": {"type": "string"},
                }},
                handler=_interact_handler if wing_tool == "interact_attribute" else None,
            )
        )

    wrapper = ToolInvocationWrapper(
        db,
        tenant_id=TENANT,
        user_id=USER,
        trace_id=f"trc_{arm}",
        run_id=f"run_{arm}",
        turn_id=f"turn_{arm}",
        investigation_id=INV,
        tools=descriptors,
        config_hash=f"cfg_{arm}",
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
            idempotency_key=f"abl.{arm}.bootstrap",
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
    ws = base_ws.model_copy(
        update={
            "revision": 2,
            "question_graph": qg,
            "budget_ledger": ledger.snapshot(),
            "trace_cursor": TraceRef.after_planned(
                trace_id=f"trc_{arm}",
                run_id=f"run_{arm}",
                last_event_id=bootstrap["trace_ref"]["last_event_id"],
                last_seq=bootstrap["trace_ref"]["last_seq"],
            ),
        }
    )

    http = _AblationHttpServer()
    harness = HarnessRuntime(SimpleNamespace(
        agent_runtime="openjiuwen",
        agent_concurrency=1,
        agent_verify_ssl=False,
    ))
    try:
        adapter = SessionRuntimeAdapter(
            harness,
            invocations=wrapper,
            working_set=ws,
            stop_policy=StopPolicy(),
        )
        res = adapter.run(
            query="穿黄色反光背心的人是否拿走了背包？",
            system_prompt="Verify visual observations before concluding.",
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
            budget=HarnessBudget(max_iterations=6, max_tool_calls=4, timeout_s=20),
            ablation_arm=arm,
        )
        assert res.harness.ok, res.harness.error
        offered_tools = {
            (t.get("function") or {}).get("name")
            for b in http.bodies
            for t in (b.get("tools") or [])
        }
        saw_steering = any(
            "[STEERING]" in str(m.get("content") or "")
            for b in http.bodies
            for m in (b.get("messages") or [])
        )
        saw_planning_hints = any(
            "[DynamicPlanningHints]" in str(m.get("content") or "") or "q_turn_1" in str(m.get("content") or "")
            for b in http.bodies
            for m in (b.get("messages") or [])
            if m.get("role") != "system"
        )
        saw_working_mem = any(
            "[VisualWorkingMemory" in str(m.get("content") or "")
            for b in http.bodies
            for m in (b.get("messages") or [])
            if m.get("role") != "system"
        )
        executed_tools = [t["tool"] for t in res.harness.tool_trace]
        return {
            "arm": res.harness.ablation_arm,
            "http_turns": len(http.bodies),
            "offered_wing_a": sorted(WING_A_TOOLS & offered_tools),
            "saw_steering": saw_steering,
            "saw_planning_hints": saw_planning_hints,
            "saw_working_mem": saw_working_mem,
            "executed_tools": executed_tools,
            "rail_events": list(res.harness.rail_events),
        }
    finally:
        harness.shutdown()
        http.close()


def test_045_three_arm_live_harness_ablation_mechanism(tmp_path: Path) -> None:
    """FR-015: Real HarnessRuntime + ReActAgent differences across all 3 arms."""
    pytest.importorskip("openjiuwen")
    baseline = _run_live_ablation_arm(tmp_path, "baseline_no_rails")
    wing_b = _run_live_ablation_arm(tmp_path, "wing_b_rails_only")
    wing_ab = _run_live_ablation_arm(tmp_path, "wing_ab_full")

    # Arm 1: No rails, no Wing A, premature stop not steered -> 1 turn, 0 tools, 0 rail events
    assert baseline["offered_wing_a"] == []
    assert baseline["http_turns"] == 1
    assert baseline["saw_steering"] is False
    assert baseline["saw_planning_hints"] is False
    assert baseline["saw_working_mem"] is False
    assert baseline["executed_tools"] == []
    assert baseline["rail_events"] == []

    # Arm 2: Wing B live Rails active (Planning + Steering + VisualWorkingMemory), Wing A stripped
    assert wing_b["offered_wing_a"] == []
    assert wing_b["http_turns"] >= 2
    assert wing_b["saw_steering"] is True
    assert wing_b["saw_planning_hints"] is True
    assert wing_b["saw_working_mem"] is True
    assert wing_b["executed_tools"] == ["inspect_video_window"]
    assert len(wing_b["rail_events"]) >= 3

    # Arm 3: Both Wing B live Rails and Wing A tools active
    assert set(wing_ab["offered_wing_a"]) == set(WING_A_TOOLS)
    assert wing_ab["http_turns"] >= 2
    assert wing_ab["saw_steering"] is True
    assert wing_ab["saw_planning_hints"] is True
    assert wing_ab["saw_working_mem"] is True
    assert wing_ab["executed_tools"] == ["interact_attribute"]
    assert len(wing_ab["rail_events"]) >= 3
