"""054 T004 (US1): TDD tests for zero budget spin-loop, lossless VWM folding,
[NEG] non-pollution, and WorkingSet.compression sync + event deduping (FR-001..FR-004).
"""
from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.runtime import HarnessRuntime
from panoptes.agent.harness.visual_working_memory import (
    VisualWorkingMemoryProcessor,
    _fold_tool_message_text,
)
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.invocation import ExecutionOutcome, PlanRequest, ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import (
    Compression,
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    Hypothesis,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.agent.session.stop import StopPolicy
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

pytestmark = pytest.mark.unit


class _StubbornSpinHttpServer:
    """Mock LLM endpoint that keeps trying to invoke inspect_video_window until stopped."""

    def __init__(self, *, stubborn: bool = True) -> None:
        self.bodies: list[dict[str, Any]] = []
        self._step = 0
        self._stubborn = stubborn
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.bodies.append(body)
                outer._step += 1
                offered = {
                    (t.get("function") or {}).get("name")
                    for t in (body.get("tools") or [])
                    if isinstance(t, dict)
                }
                if outer._stubborn or "inspect_video_window" in offered:
                    msg = {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": f"call_spin_{outer._step}_{k}",
                                "type": "function",
                                "function": {
                                    "name": "inspect_video_window",
                                    "arguments": json.dumps({
                                        "arguments": {
                                            "tool": "scan",
                                            "start_s": float((outer._step - 1) * 5 + k),
                                            "end_s": float((outer._step - 1) * 5 + k + 2),
                                        },
                                        "question_id": "q_turn_1",
                                        "why": {"zh": "核查片段", "en": "Inspect segment"},
                                        "expected_evidence_gain": {"zh": "获取观察", "en": "Obtain obs"},
                                        "gap_kind": "time",
                                        "estimated_usage": {
                                            "model_calls": 1,
                                            "input_tokens": 10,
                                            "output_tokens": 10,
                                            "cpu_s": 0.1,
                                            "wall_s": 0.1,
                                            "decoded_frames": 4,
                                            "storage_bytes": 100,
                                            "unknown_dimensions": [],
                                        },
                                        "coverage_intent": {
                                            "question_id": "q_turn_1",
                                            "partition": "sampled",
                                            "window": {"t_start": 0.0, "t_end": 2.0, "timebase_id": "tb", "timebase_version": "v1"},
                                            "roi": {
                                                "kind": "full_frame",
                                                "coordinate_space": "not_applicable",
                                                "bbox": None,
                                                "polygon": None,
                                                "frame_width": 640,
                                                "frame_height": 360,
                                                "srid": None,
                                                "target_entity_ids": [],
                                                "target_tracklet_ids": [],
                                            },
                                            "modality": "visual",
                                            "max_gap_target_s": 1.0,
                                            "semantic_required": True,
                                            "measurement_required": False,
                                        },
                                    }),
                                },
                            }
                            for k in range(3)
                        ],
                    }
                    finish = "tool_calls"
                else:
                    msg = {
                        "role": "assistant",
                        "content": "在 t=0.0-2.0s 观察到测试事件，因工具预算触顶已基于已有证据完成收尾。",
                    }
                    finish = "stop"
                raw = json.dumps({
                    "id": f"chatcmpl-spin-{outer._step}",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fake-vision",
                    "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 15, "total_tokens": 45},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}/v1"

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def _usage_map(*, model_calls: int = 0) -> dict[str, Any]:
    return {
        "model_calls": model_calls,
        "input_tokens": 0,
        "output_tokens": 0,
        "cpu_s": 0.0,
        "wall_s": 0.0,
        "decoded_frames": 0,
        "storage_bytes": 0,
        "unknown_dimensions": [],
    }


def _setup_minimal_session(tmp_path: Any, db_name: str):
    now = datetime.now(UTC)
    db = Database(tmp_path / db_name)
    inv_id = "inv_spin_054"
    ledger = BudgetLedger(
        inv_id,
        budget_ledger_id="bl_spin_054",
        limits={
            "model_calls": 40,
            "input_tokens": None,
            "output_tokens": None,
            "cpu_s": 120.0,
            "wall_s": 120.0,
            "decoded_frames": 1000,
            "storage_bytes": 1_000_000,
        },
    )
    obs_counter = {"n": 0}
    roi_full = {
        "kind": "full_frame",
        "coordinate_space": "not_applicable",
        "bbox": None,
        "polygon": None,
        "frame_width": 640,
        "frame_height": 360,
        "srid": None,
        "target_entity_ids": [],
        "target_tracklet_ids": [],
    }
    cov_intent = {
        "question_id": "q_turn_1",
        "partition": "sampled",
        "window": {"t_start": 0.0, "t_end": 2.0, "timebase_id": "tb", "timebase_version": "v1"},
        "roi": roi_full,
        "modality": "visual",
        "max_gap_target_s": 1.0,
        "semantic_required": True,
        "measurement_required": False,
    }
    desc = ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={
            "type": "object",
            "required": ["tool", "start_s", "end_s"],
            "properties": {
                "tool": {"type": "string"},
                "start_s": {"type": "number"},
                "end_s": {"type": "number"},
            },
            "additionalProperties": False,
        },
    )

    def _handler(args: dict[str, Any]) -> ExecutionOutcome:
        obs_counter["n"] += 1
        idx = obs_counter["n"]
        t0, t1 = float(args.get("start_s", 0.0)), float(args.get("end_s", 2.0))
        return ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": f"obs_spin_{idx}"},
                "observation_type": "visual",
                "source_id": "v_spin",
                "content_hash": "sha256:" + f"{idx % 10}" * 64,
                "validity": "valid",
                "semantic_status": "succeeded",
                "typed_payload": {
                    "summary": f"window {t0}-{t1}s observed",
                    "observation": f"At {t0:.1f}-{t1:.1f}s target appeared.",
                    "window": {"t_start": t0, "t_end": t1},
                },
                "artifact_refs": [{"kind": "artifact", "id": f"art_spin_{idx}"}],
            },),
            coverage=({
                "coverage_id": f"cov_spin_{idx}",
                "question_id": "q_turn_1",
                "partition": "sampled",
                "window": {"t_start": t0, "t_end": t1, "timebase_id": "tb", "timebase_version": "v1"},
                "timestamps": [{"t": t0 + 0.5, "frame_no": idx, "observation_id": f"obs_spin_{idx}"}],
                "max_gap_s": 1.0,
                "roi": roi_full,
                "modality": "visual",
                "method": {"kind": "tool", "name": "scan", "version": "1.0.0"},
                "semantic_status": "succeeded",
                "measurement_validity": "not_applicable",
                "evidence_refs": [{"kind": "observation", "id": f"obs_spin_{idx}"}],
                "record_status": "committed",
                "supersedes": [],
                "derivation": "tool_result",
            },),
            cost={
                "entry_id": f"cost_spin_{idx}",
                "kind": "tool",
                "capability_id": "inspect_video_window",
                "model_profile_id": None,
                "prompt_version": None,
                "usage": {**_usage_map(model_calls=1), "input_tokens": 5, "output_tokens": 5},
            },
            raw_result={"window": [t0, t1], "observation": f"At {t0:.1f}-{t1:.1f}s target appeared."},
        )

    boot_desc = ToolDescriptor(
        capability_id="get_conversation_context",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_spin_054",
        run_id="run_spin_054",
        turn_id="turn_spin_054",
        investigation_id=inv_id,
        tools=[
            boot_desc,
            ToolDescriptor(
                capability_id=desc.capability_id,
                capability_version=desc.capability_version,
                provider_id=desc.provider_id,
                provider_version=desc.provider_version,
                input_schema=desc.input_schema,
                handler=_handler,
            ),
        ],
        config_hash="cfg_spin",
        ledger=ledger,
    )
    boot = wrapper.plan(PlanRequest(
        working_set_revision=1,
        question_id="q_turn_1",
        capability_id="get_conversation_context",
        arguments={},
        why={"zh": "初始化", "en": "init"},
        expected_evidence_gain={"zh": "游标", "en": "cursor"},
        gap_kind="time",
        estimated_usage=_usage_map(),
        estimated_budget_left=_usage_map(model_calls=40),
        coverage_intent=cov_intent,
        idempotency_key="spin.boot.1",
    ))

    q_node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text=LocalizedText(zh="检查视频", en="Check video"),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="crit_ans",
                kind="answer",
                description=LocalizedText(zh="回答判据", en="Answer"),
                evidence_policy_ref="043.claim-policy@1",
                expression_ref=None,
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=["other"],
            observation_kinds=["visual"],
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(
                code="measurement_not_needed",
                text=LocalizedText(zh="无需测量", en="No measurement"),
                evidence_ids=(),
            ),
            control_policy_ref=None,
            min_independent_sources=1,
        ),
        delivery_ids=("del_1",),
        allowed_terminal_states=("satisfied", "falsified"),
        status="investigating",
        status_reason=None,
        reopened_from_question_id=None,
        evidence_ids=(),
    )
    ws = WorkingSet(
        working_set_id="wrk_spin_054_r1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_spin_054",
            run_id="run_spin_054",
            last_event_id=boot["trace_ref"]["last_event_id"],
            last_seq=boot["trace_ref"]["last_seq"],
        ),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_spin_054", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_spin",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            supersedes_graph_id=None,
            root_question_ids=("q_turn_1",),
            questions=(q_node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_spin",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="building",
            entities=(),
            tracklets=(),
            regions=(),
            timelines=(),
            instances=(),
            relation_ids=(),
            count_semantics=CountSemantics(
                detection_count=None,
                unique_tracklet_count=None,
                candidate_entity_count=None,
                dedupe_policy="not_applied",
                fragmentation_policy="not_applied",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_spin",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="open",
            hypotheses=(Hypothesis(hypothesis_id="hyp_spin_1", question_id="q_turn_1", statement=LocalizedText(zh="目标存在", en="Target present"), status="active", created_at=now, updated_at=now),),
            supersedes_set_id=None,
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evidence_spin", revision=1, head_claim_ids=()),
        coverage_cube={
            "coverage_cube_id": "cc_spin",
            "investigation_id": inv_id,
            "revision": 1,
            "as_of": now.isoformat(),
            "observation_ids": [],
            "partitions": {"inspected": [], "measured": [], "sampled": [], "indexed": [], "failed": [], "unknown": []},
            "failed_history": [],
            "negative_assessments": [],
        },
        budget_ledger=ledger.snapshot(),
        delivery_state=DeliveryState(
            delivery_state_id="ds_spin",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            contract_revision=1,
            items=(
                DeliveryItem(
                    delivery_id="del_1",
                    kind="report",
                    requirement="optional",
                    title=LocalizedText(zh="回答", en="Answer"),
                    status="pending",
                    requested_claim_ids=(),
                    artifact_refs=(),
                    validation=DeliveryValidation(
                        exists=False, schema_valid=False, content_valid=False,
                        references_valid=False, bilingual_valid=False,
                        checked_at=None, error_codes=("not_checked",),
                    ),
                    missing_reason=None,
                    alternatives=(),
                    created_at=now,
                    updated_at=now,
                ),
            ),
            status="pending",
        ),
        source_joint_state={
            "sources": ({
                "source_id": "v_spin",
                "child_investigation_id": None,
                "status": "pending",
                "clock_offset_s": None,
                "clock_uncertainty_s": None,
                "topology_ref": None,
                "evidence_ids": [],
                "failed_ranges": [],
            },),
            "selection_reason": None,
            "conflict_ids": [],
        },
        evidence_unit_refs=(),
        fingerprints=(
            Fingerprint(
                source_id="v_spin",
                content_hash="aaaaaaaa",
                timebase_version="v1",
                index_version="none",
                criteria_version="1",
                model_profile_id="p_spin",
                tool_versions={"inspect_video_window": "1.0.0"},
                prompt_version="1",
            ),
        ),
        status="current",
    )
    return db, wrapper, ws


def test_budget_exhausted_terminates_without_spin_loop(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-001 (D1): After HarnessBudget exhausts, zero extra budget_exceeded spin turns occur."""
    pytest.importorskip("openjiuwen")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(k, raising=False)
    for stubborn in (False, True):
        http = _StubbornSpinHttpServer(stubborn=stubborn)
        harness = HarnessRuntime(SimpleNamespace(agent_runtime="openjiuwen", agent_concurrency=1, agent_verify_ssl=False))
        try:
            _db, wrapper, ws = _setup_minimal_session(tmp_path, f"spin_{stubborn}.db")
            adapter = SessionRuntimeAdapter(harness, invocations=wrapper, working_set=ws, stop_policy=StopPolicy())
            budget = HarnessBudget(max_iterations=12, max_tool_calls=2, timeout_s=30.0)
            res = adapter.run(
                query="检查画面里有什么目标",
                system_prompt="Investigate concisely.",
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
                budget=budget,
            )
            assert len(http.bodies) <= 2, f"spun for {len(http.bodies)} calls (stubborn={stubborn})"
            if len(http.bodies) >= 2:
                offered_turn2 = {
                    (t.get("function") or {}).get("name")
                    for t in (http.bodies[1].get("tools") or [])
                    if isinstance(t, dict)
                }
                assert "inspect_video_window" not in offered_turn2
            denied_steps = [s for s in res.harness.tool_trace if "budget_exceeded" in str(s.get("summary") or "")]
            assert len(denied_steps) <= 1, f"extra budget_exceeded spin steps: {denied_steps}"
        finally:
            harness.shutdown()
            http.close()


def test_fold_tool_message_preserves_window_and_salient_facts() -> None:
    """FR-002 (D2): Real window [t0, t1] is parsed and salient keyword past char 90 is retained."""
    prose = (
        "① 视角与时钟：十字路口东北角固定高位监控摄像头，画面左上角时间戳显示为下午14:22:08，"
        "整体天气晴朗光线充足，路口南向北车流正常。\n"
        "② 关键异常发现：第42.5秒时，一名身穿明黄色上衣的骑手驾驶电动车沿斑马线斜着穿过马路，"
        "车尾固定有黄色外卖保温箱（黄衣外卖骑手未按直行通道通行，于45.8秒驶离画面）。\n"
        "③ 背景补充：旁边机动车道有三辆白色轿车正在排队等候红灯。"
    )
    assert prose.index("外卖") > 110
    raw = json.dumps({
        "invocation_id": "call_obs_cc56",
        "result": {
            "observation_id": "obs_cc56f66615134e0c9056",
            "window": [42.0, 45.8],
            "observation": prose,
        },
        "observations": [
            {
                "observation_id": "obs_cc56f66615134e0c9056",
                "window": {"t_start": 42.0, "t_end": 45.8},
            }
        ],
    }, ensure_ascii=False)

    folded = _fold_tool_message_text(raw, lang="zh")
    assert "obs_cc56f66615134e0c9056" in folded
    assert "win=42.0-45.8s" in folded
    assert "win=na" not in folded
    assert "外卖" in folded
    assert "视角与时钟" not in folded

    short_raw = json.dumps({
        "result": {"summary": "window 0.0-5.0s checked", "window": [0.0, 5.0]},
        "observations": [{"evidence": {"id": "obs_dyn_1"}}],
    }, ensure_ascii=False)
    folded_short = _fold_tool_message_text(short_raw, lang="zh")
    assert "win=0.0-5.0s" in folded_short
    assert "obs=obs_dyn_1" in folded_short
    assert len(folded_short) < 180


def test_inspected_observations_do_not_pollute_negative_memory() -> None:
    """FR-003 (D3): Normal partition=='inspected' must NEVER emit [NEG]; only explicit negative assessments do."""
    proc = VisualWorkingMemoryProcessor(investigation_id="inv_neg_clean_054")
    ws_no_neg = SimpleNamespace(
        revision=3,
        invalidations=(),
        hypothesis_set=SimpleNamespace(hypotheses=()),
        entity_graph=SimpleNamespace(entities=()),
        coverage_cube={
            "negative_assessments": [],
            "records": [
                {
                    "coverage_id": f"cov_insp_{i}",
                    "question_id": "q_turn_1",
                    "partition": "inspected",
                    "source_id": "v_demo",
                    "window": {"t_start": float(i * 4), "t_end": float(i * 4 + 4)},
                    "roi": {"kind": "full_frame"},
                    "max_gap_s": 0.5,
                    "semantic_status": "succeeded",
                    "record_status": "committed",
                }
                for i in range(10)
            ],
        },
    )
    out = proc.on_get_context_window(working_set=ws_no_neg, lang="zh", emit_trace=False)
    assert out["folding_declaration"]["pinned_negative_count"] == 0
    assert "[NEG " not in out["rendered_context"]

    ws_with_neg = SimpleNamespace(
        revision=4,
        invalidations=(),
        hypothesis_set=SimpleNamespace(hypotheses=()),
        entity_graph=SimpleNamespace(entities=()),
        coverage_cube={
            "negative_assessments": [
                {
                    "assessment_id": "cov_neg_real_1",
                    "question_id": "q_turn_1",
                    "source_id": "v_demo",
                    "window": {"t_start": 60.0, "t_end": 75.0},
                    "roi": {"kind": "full_frame"},
                    "max_gap_s": 0.5,
                    "negative_ready": True,
                }
            ],
            "records": ws_no_neg.coverage_cube["records"],
        },
    )
    out_neg = proc.on_get_context_window(working_set=ws_with_neg, lang="zh", emit_trace=False)
    assert out_neg["folding_declaration"]["pinned_negative_count"] == 1
    assert "[NEG cov_neg_real_1 60.0-75.0s ready=True]" in out_neg["rendered_context"]


def test_folding_syncs_workingset_compression_and_dedupes_events() -> None:
    """FR-004 (D3): Folding syncs valid WorkingSet.compression and dedupes events per (revision, folded_ids)."""
    emitter = RailTraceEmitter()
    captured_compressions: list[Compression] = []

    def _on_compression(decl: Any) -> None:
        refs = tuple(decl.folded_observation_ids) or ("tool:recall_observation",)
        captured_compressions.append(
            Compression(
                applied=True,
                dropped_counts={"folded_tool_messages": max(1, len(decl.folded_observation_ids))},
                declaration=Reason(
                    code="context_budget_folded",
                    text=LocalizedText(
                        zh="已折叠早期工具输出并保留恢复指针。",
                        en="Folded earlier tool outputs with recovery pointers kept.",
                    ),
                    evidence_ids=refs,
                ),
                recovery_refs=refs,
            )
        )

    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_comp_054",
        token_budget_target=256,
        max_unfolded_observations=4,
        keep_recent_tool_messages=1,
        trace_emitter=emitter,
        on_compression=_on_compression,
    )
    ws = SimpleNamespace(
        revision=5,
        invalidations=(),
        hypothesis_set=SimpleNamespace(hypotheses=()),
        entity_graph=SimpleNamespace(entities=()),
        coverage_cube={"negative_assessments": [], "records": []},
    )
    ctx_msgs = [
        SimpleNamespace(
            role="tool",
            tool_call_id=f"call_{i}",
            content=json.dumps({
                "result": {"window": [float(i * 5), float(i * 5 + 4)], "observation": "长观察文本 " * 40},
                "observations": [{"evidence": {"id": f"obs_c_{i}"}}],
            }, ensure_ascii=False),
        )
        for i in range(4)
    ]
    ctx_win = SimpleNamespace(system_messages=[SimpleNamespace(role="system", content="SYS")], context_messages=list(ctx_msgs))

    out1 = proc.apply_to_context_window(ctx_win, working_set=ws, lang="zh")
    assert out1["folding_declaration"]["applied"] is True
    assert len(captured_compressions) == 1
    assert captured_compressions[0].applied is True
    assert sum(captured_compressions[0].dropped_counts.values()) >= 3
    assert captured_compressions[0].recovery_refs

    proc.apply_to_context_window(ctx_win, working_set=ws, lang="zh")
    fold_events = [e for e in emitter.snapshot() if e["action_taken"] == "fold_observations_preserve_pointers"]
    assert len(fold_events) == 1

    ws.revision = 6
    ctx_win.context_messages.append(
        SimpleNamespace(
            role="tool",
            tool_call_id="call_4",
            content=json.dumps({"result": {"window": [20.0, 24.0], "observation": "新观察文本 " * 40}, "observations": [{"evidence": {"id": "obs_c_4"}}]}, ensure_ascii=False),
        )
    )
    proc.apply_to_context_window(ctx_win, working_set=ws, lang="zh")
    fold_events_after = [e for e in emitter.snapshot() if e["action_taken"] == "fold_observations_preserve_pointers"]
    assert len(fold_events_after) == 2
