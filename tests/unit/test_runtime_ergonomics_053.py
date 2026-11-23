"""053 T015 (US3): Full step observability, KV-stable rails, VWM tail protection & cost safety."""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import time
from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime
from panoptes.agent.assistant import Reply
from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.harness.policy import PolicyContext
from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
from panoptes.agent.harness.rails.skill_rail import SkillUseRail
from panoptes.agent.harness.runtime import HarnessRequest, HarnessRuntime, _usage_from_sink
from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor
from panoptes.agent.session.budget import BudgetLedger

pytestmark = pytest.mark.unit


def test_reply_meta_preserves_full_step_counts_beyond_12() -> None:
    trace_119 = [{"tool": "inspect_video_window", "ok": True, "seq": i} for i in range(119)]
    reply = Reply(ok=True, text={"zh": "ok", "en": "ok"}, tool_trace=trace_119, engine="openjiuwen.ReActAgent")
    meta = reply.meta()
    assert meta["tool_trace_total"] == 119
    assert len(meta["tool_trace"]) == 119

    trace_250 = [{"tool": "inspect_video_window", "ok": True, "seq": i} for i in range(250)]
    meta_250 = Reply(ok=True, text={"zh": "ok", "en": "ok"}, tool_trace=trace_250).meta()
    assert meta_250["tool_trace_total"] == 250
    assert len(meta_250["tool_trace"]) == 200


def test_planning_and_skill_rails_preserve_prefix_kv_order_and_debounce() -> None:
    calls: list[tuple[str, str, int]] = []

    class RecordingAgent:
        def __init__(self) -> None:
            self.sections: dict[str, str] = {}
            self.prompt_builder = self

        def add_prompt_builder_section(self, name: str, content: str, *, priority: int = 50) -> None:
            calls.append((name, content, priority))
            self.sections[name] = content

        def build(self) -> str:
            return "\n".join(self.sections.values())

    agent = RecordingAgent()
    ws_state = {"revision": 1, "open_id": "q_turn_1", "gaps": []}
    ws = SimpleNamespace(
        revision=1,
        question_graph=SimpleNamespace(
            questions=[
                SimpleNamespace(
                    question_id="q_turn_1",
                    requirement="required",
                    status="open",
                    allowed_terminal_states=("satisfied",),
                    text=SimpleNamespace(zh="确认冲突时刻", en="Confirm contact second"),
                    dependencies=(),
                )
            ]
        ),
        hypothesis_set=SimpleNamespace(hypotheses=[]),
        entity_registry=SimpleNamespace(tracklets=[], entities=[], handles=[]),
        coverage_cube={"records": []},
        open_questions=(),
        coverage_gaps=(),
    )

    skill_rail = SkillUseRail(
        registered_tools=("inspect_video_window",),
        skill_cards=[
            {
                "skill_name": "traffic_verify",
                "skill_version": "1.0.0",
                "pack_id": "generic",
                "tools": ["inspect_video_window"],
            }
        ],
        working_set_provider=lambda: ws,
        trace_emitter=RailTraceEmitter(),
        lang="zh",
    )
    plan_rail = TaskPlanningRail(
        working_set_provider=lambda: ws,
        trace_emitter=RailTraceEmitter(),
        lang="zh",
    )
    plan_emitter = plan_rail.trace_emitter
    ctx = SimpleNamespace(agent=agent, extra={})

    # First call: SkillUseRail injects static skill card once; TaskPlanningRail writes tail hints without mutating prompt_builder
    asyncio.run(skill_rail.before_model_call(ctx))
    asyncio.run(plan_rail.before_model_call(ctx))
    assert len(calls) == 1
    assert calls[0][0] == "advisory_skill_cards"
    assert "【动态工作集状态】" in plan_rail.latest_rendered_hints
    assert " r1】" not in plan_rail.latest_rendered_hints
    assert ctx.extra["dynamic_planning_hints"] == plan_rail.latest_rendered_hints
    snap1 = [e for e in plan_emitter.snapshot() if e["action_taken"] == "inject_working_set_snapshot"]
    assert len(snap1) == 1

    # Revision bump with identical semantic fields MUST debounce (tail & trace unchanged)
    ws.revision = 2
    asyncio.run(skill_rail.before_model_call(ctx))
    asyncio.run(plan_rail.before_model_call(ctx))
    assert len(calls) == 1
    snap2 = [e for e in plan_emitter.snapshot() if e["action_taken"] == "inject_working_set_snapshot"]
    assert len(snap2) == 1

    # Semantic state change triggers fresh tail planning update & trace
    ws.question_graph.questions[0].status = "satisfied"
    ws.revision = 3
    asyncio.run(plan_rail.before_model_call(ctx))
    assert len(calls) == 1
    snap3 = [e for e in plan_emitter.snapshot() if e["action_taken"] == "inject_working_set_snapshot"]
    assert len(snap3) == 2
    assert ws_state["revision"] == 1  # sanity unused variable unused wait


def test_vwm_tail_protection_keeps_neg_and_recent_notes_when_pinned_blocks_exceed_cap() -> None:
    huge_pins = [f"[PIN obs_{i:03d} frame={i} art=a{i}] {'X' * 180}" for i in range(45)]
    neg_line = "[NEG cov_neg_tail 120.0-160.0s ready=True]"
    folded_line = "[FOLDED obs_f1 art=af1 pts=200] brief folded summary"
    latest_line = "[obs_latest] Two individuals collided at 142.5s near the escalator."
    rendered_mem = "\n".join([*huge_pins, neg_line, folded_line, latest_line])
    assert len(rendered_mem) > 6000

    packed = VisualWorkingMemoryProcessor._pack_priority_memory(rendered_mem, max_chars=2000)  # noqa: SLF001
    assert len(packed) <= 2000
    assert neg_line in packed
    assert latest_line in packed
    assert folded_line in packed

    # End-to-end check inside apply_to_context_window when rendered_context > cap
    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_vwm_tail_053",
        token_budget_target=1200,
        max_unfolded_observations=4,
        keep_recent_tool_messages=2,
    )
    proc.on_get_context_window = lambda *_args, **_kwargs: {  # type: ignore[method-assign]
        "applied": False,
        "folded_observation_ids": [],
        "rendered_context": rendered_mem,
        "tokens_before": 2500,
        "tokens_after": 1200,
    }
    ctx_win = SimpleNamespace(
        system_messages=[SimpleNamespace(role="system", content="STATIC PREFIX")],
        context_messages=[],
    )
    proc.apply_to_context_window(ctx_win)
    assert len(ctx_win.system_messages) == 1
    assert ctx_win.system_messages[0].content == "STATIC PREFIX"
    mem_tail = ctx_win.context_messages[-1].content
    assert neg_line in mem_tail
    assert latest_line in mem_tail
    assert folded_line in mem_tail


def test_get_evidence_classified_as_non_media_zero_token_tool_cost() -> None:
    assert "get_evidence" in agent_runtime._NON_MEDIA_ZERO_TOKEN_TOOLS  # noqa: SLF001
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=None,
        settings=None,
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={},
        conversation_id="c1",
    )
    outcome, _clean = agent_runtime._session_outcome(  # noqa: SLF001
        scope,
        "get_evidence",
        json.dumps({"evidence": [{"id": "e1"}], "total": 1}),
        cpu_started=time.process_time(),
        wall_started=time.monotonic(),
    )
    assert outcome.cost_entries
    entry = outcome.cost_entries[0]
    usage = entry["usage"]
    assert usage["decoded_frames"] == 0
    assert usage["storage_bytes"] == 0
    assert usage["model_calls"] == 0

    ledger = BudgetLedger("inv_get_ev_053", limits={"model_calls": 20, "decoded_frames": 500})
    ledger.consume_trace_event({
        "schema_version": "panoptes.trace_event@1",
        "event_id": "evt_get_ev_1",
        "invocation_id": "call_get_ev_1",
        "event_type": "finished",
        "occurred_at": "2026-11-21T00:00:00Z",
        "recorded_at": "2026-11-21T00:00:00Z",
        "payload": {"scope": "invocation", "actual_cost": {"entries": list(outcome.cost_entries)}},
    })
    assert ledger.balance_state == "within_limit"


def test_harness_runtime_timeout_preserves_accumulated_usage_sink(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _usage_from_sink({"available": True, "input_tokens": 100, "output_tokens": 20, "model_calls": 3}) == {
        "input_tokens": 100,
        "output_tokens": 20,
        "model_calls": 3,
        "usage_available": True,
    }
    assert _usage_from_sink({"available": False, "input_tokens": 0, "output_tokens": 0, "model_calls": 2}) == {
        "input_tokens": 0,
        "output_tokens": 0,
        "model_calls": 2,
        "usage_available": False,
    }

    rt = HarnessRuntime(SimpleNamespace(agent_runtime="auto", agent_concurrency=2))
    monkeypatch.setattr(rt, "ensure_sdk", lambda: True)
    monkeypatch.setattr(rt, "ensure_runner", lambda: None)
    monkeypatch.setattr(rt, "_build_agent", lambda req, run_id, trace: (SimpleNamespace(), {}, []))

    def fake_attach(_agent, usage_sink: dict):
        usage_sink["available"] = True
        usage_sink["input_tokens"] = 4321
        usage_sink["output_tokens"] = 876
        usage_sink["model_calls"] = 11
        return None, None

    monkeypatch.setattr(rt, "_attach_usage_callback", fake_attach)
    monkeypatch.setattr(rt, "_run_coro", lambda *_args: None)
    monkeypatch.setattr(rt._loop, "submit", lambda *_args, **_kwargs: (_ for _ in ()).throw(concurrent.futures.TimeoutError()))  # noqa: SLF001

    req = HarnessRequest(
        role="assistant",
        query="analyze timeout usage preservation",
        system_prompt="sys",
        tools={},
        policy_context=PolicyContext(tenant_id="t1", user_id="u1"),
        model="m",
        resolved=SimpleNamespace(),
        budget=HarnessBudget(timeout_s=5.0),
        run_id="run_timeout_usage_053",
    )
    res = rt.run(req)
    assert res.ok is False
    assert res.reason == "timeout"
    assert res.usage == {
        "input_tokens": 4321,
        "output_tokens": 876,
        "model_calls": 11,
        "usage_available": True,
    }


def test_merge_captured_turn_reply_accumulates_trace_latency_and_tokens() -> None:
    from panoptes.agent import core

    prev = Reply(
        ok=True,
        text="entry0 text",
        tool_trace=[{"tool": "scan"}] * 38,
        latency_ms=1_000_000,
        input_tokens=1000,
        output_tokens=200,
        engine="openjiuwen.ReActAgent",
    )
    nxt = Reply(
        ok=True,
        text="reentry final conclusion",
        tool_trace=[{"tool": "zoom"}] * 23,
        latency_ms=365_673,
        input_tokens=500,
        output_tokens=100,
        engine="openjiuwen.ReActAgent",
    )
    merged, chosen_raw = core._merge_captured_turn_reply(prev, "raw0", nxt, "raw1")  # noqa: SLF001
    assert chosen_raw == "raw1"
    assert merged.text == "reentry final conclusion"
    assert merged.meta()["tool_trace_total"] == 61
    assert len(merged.tool_trace) == 61
    assert merged.latency_ms == 1_365_673
    assert merged.input_tokens == 1500
    assert merged.output_tokens == 300


def test_posture_decoded_frames_never_returns_none_and_keeps_ledger_known() -> None:
    from panoptes.agent import eyes

    ev = eyes.Evidence(
        tool="posture",
        frames_b64=["b64"],
        meta={"method": "bbox_geometry_heuristic", "decoded_frames": 12},
    )
    assert agent_runtime._decoded_frames_for_evidence(ev) == 12  # noqa: SLF001
    ev_zero = eyes.Evidence(tool="posture", frames_b64=[], meta={"decoded_frames": 0})
    assert agent_runtime._decoded_frames_for_evidence(ev_zero) == 0  # noqa: SLF001


def test_main_loop_cost_subtracts_entry_tool_wall_s_to_prevent_double_counting() -> None:
    from panoptes.agent.session.runtime import SessionRuntimeAdapter

    ledger = BudgetLedger("inv_wall_dedupe_053", limits={"wall_s": 1800.0, "model_calls": 200})
    ledger.consume_trace_event({
        "schema_version": "panoptes.trace_event@1",
        "event_id": "evt_tool_1",
        "invocation_id": "call_tool_1",
        "event_type": "finished",
        "occurred_at": "2026-11-21T00:00:00Z",
        "recorded_at": "2026-11-21T00:00:00Z",
        "payload": {
            "scope": "invocation",
            "actual_cost": {
                "entries": [{
                    "entry_id": "cost_tool_1",
                    "kind": "media_decode",
                    "capability_id": "inspect_video_window",
                    "model_profile_id": None,
                    "prompt_version": None,
                    "usage": {
                        "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
                        "cpu_s": 1.0, "wall_s": 800.0, "decoded_frames": 10, "storage_bytes": 0,
                    },
                }],
            },
        },
    })

    class _MockInvocations:
        db = None
        tenant_id = "t1"
        user_id = "u1"
        trace_id = "trc_1"
        run_id = "run_1"
        turn_id = "turn_1"
        investigation_id = "inv_wall_dedupe_053"
        config_hash = "cfg_1"
        leases = None
        clock = None

    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter.observations = SimpleNamespace(
        ledger=ledger,
        working_set=SimpleNamespace(
            revision=3,
            question_graph=SimpleNamespace(required_open_question_ids=["q_turn_1"], questions=[]),
        ),
    )
    adapter.invocations = _MockInvocations()
    adapter._runtime_updates = {}  # noqa: SLF001
    adapter._entry_tool_wall_s_baseline = 0.0  # noqa: SLF001

    # Mock emit_main_loop_cost_event by calling _account_main_loop_cost via monkeypatch-free inspection
    # Actually verify the exact exclusive latency math via emit_main_loop_cost_event capture
    from panoptes.agent.session import main_loop_accounting

    captured_lat: list[int] = []
    orig_emit = main_loop_accounting.emit_main_loop_cost_event
    try:
        def _fake_emit(**kwargs):
            captured_lat.append(int(kwargs["latency_ms"]))
            return None

        main_loop_accounting.emit_main_loop_cost_event = _fake_emit  # type: ignore[assignment]
        adapter._account_main_loop_cost(  # noqa: SLF001
            SimpleNamespace(
                latency_ms=1_300_000,
                usage={"usage_available": True, "input_tokens": 100, "output_tokens": 50, "model_calls": 10},
                run_id="r1",
            ),
            reentry=0,
        )
    finally:
        main_loop_accounting.emit_main_loop_cost_event = orig_emit  # type: ignore[assignment]
    assert captured_lat == [500_000]


def test_chat_progress_matches_tool_completed_when_started_lacked_invocation_id() -> None:
    from panoptes.platform.chat_progress import ChatProgressRecorder

    rec = ChatProgressRecorder(
        None,
        tenant_id="t1",
        user_id="u1",
        conversation_id="c1",
        assistant_message_id="",
        run_id="r1",
        requested_mode="auto",
        lang="en",
    )
    rec.on_event({
        "event": "tool_started",
        "capability_id": "inspect_video_window",
        "arguments": {"tool": "posture", "start_s": 43.0, "end_s": 50.0},
    })
    rec.on_event({
        "event": "tool_completed",
        "invocation_id": "call_8bee_posture",
        "capability_id": "inspect_video_window",
        "arguments": {"tool": "posture", "start_s": 43.0, "end_s": 50.0},
        "execution_status": "succeeded",
        "summary": "posture ok",
    })
    steps = [s for s in rec.snapshot_steps() if s.get("tool") == "inspect_video_window"]
    assert len(steps) == 1
    assert steps[0]["id"] == "call_8bee_posture"
    assert steps[0]["status"] == "done"


def test_reentry_retires_executed_hyp_reopen_even_if_another_proposition_remains_unverified() -> None:
    from datetime import UTC, datetime
    from panoptes.agent.session.contracts import (
        AcceptanceCriterion,
        LocalizedText as SessionText,
        QuestionGraph,
        QuestionNode,
        RequiredEvidence,
    )
    from panoptes.agent.session.runtime import SessionRuntimeAdapter
    from panoptes.agent.session.state import Hypothesis, HypothesisSet

    now = datetime.now(UTC)
    qg = QuestionGraph(
        question_graph_id="qg_1",
        investigation_id="inv_hyp_053",
        revision=1,
        as_of=now,
        status="open",
        root_question_ids=("q_turn_1",),
        questions=(
            QuestionNode(
                question_id="q_turn_1",
                parent_id=None,
                text=SessionText(zh="发生了什么？", en="What happened?"),
                status="investigating",
                requirement="required",
                acceptance_criteria=(
                    AcceptanceCriterion(
                        criterion_id="crit_1",
                        kind="evidence",
                        description=SessionText(zh="引用实测证据", en="Cite evidence"),
                        evidence_policy_ref="043.claim-policy@1",
                    ),
                ),
                required_evidence=RequiredEvidence(
                    claim_types=("scene_attribute",),
                    measurement_requirement="optional",
                    min_independent_sources=1,
                ),
                allowed_terminal_states=("satisfied", "falsified"),
            ),
        ),
    )
    hyp = Hypothesis(
        hypothesis_id="hyp_reopen_q_turn_1",
        question_id="q_turn_1",
        statement=SessionText(zh="需要补证", en="Needs re-evidence"),
        status="active",
        created_at=now,
        updated_at=now,
    )
    hs = HypothesisSet(
        hypothesis_set_id="hs_1",
        investigation_id="inv_hyp_053",
        revision=1,
        as_of=now,
        status="open",
        hypotheses=(hyp,),
    )
    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter._runtime_updates = {}  # noqa: SLF001
    adapter._current_reentry = 1  # noqa: SLF001
    adapter._obs_count_at_reopen = 1  # noqa: SLF001
    ws_stub = SimpleNamespace(
        question_graph=qg,
        hypothesis_set=hs,
        model_copy=lambda update: SimpleNamespace(**{
            "question_graph": update.get("question_graph", qg),
            "hypothesis_set": update.get("hypothesis_set", hs),
        }),
    )
    adapter.observations = SimpleNamespace(
        accepted_invocations=[
            {"observations": [{"evidence": {"id": "obs_old"}}]},
            {"observations": [{"evidence": {"id": "obs_new_reentry"}}]},
        ],
        writer=None,
        working_set=ws_stub,
    )
    # 1 proposition still not body_eligible -> qg stays investigating
    adjudications = [
        SimpleNamespace(
            revised_claim=SimpleNamespace(question_ids=("q_turn_1",)),
            body_eligible=False,
            reopens=(),
        )
    ]
    adapter._satisfy_questions_from_review(adjudications)  # noqa: SLF001
    updated_hs = adapter._runtime_updates["hypothesis_set"]  # noqa: SLF001
    assert updated_hs.hypotheses[0].status == "supported"
    assert "obs_new_reentry" in updated_hs.hypotheses[0].support_evidence_ids


def test_motion_map_decoded_frames_never_returns_none_and_effort_model_calls_headroom() -> None:
    from panoptes.agent import eyes
    from panoptes.agent.effort import project_effort_profile

    ev_explicit = eyes.Evidence(
        tool="motion_map",
        meta={"decoded_frames": 240, "samples_evaluated": 239, "curve": [[0.1, 0.2]]},
    )
    assert agent_runtime._decoded_frames_for_evidence(ev_explicit) == 240  # noqa: SLF001

    ev_empty = eyes.Evidence(tool="motion_map", meta={"curve": []})
    assert agent_runtime._decoded_frames_for_evidence(ev_empty) == 0  # noqa: SLF001

    prof_max_med = project_effort_profile("max", 162.0)
    assert prof_max_med.max_model_calls >= prof_max_med.max_iterations * 2
    prof_high_long = project_effort_profile("high", 1800.0)
    assert prof_high_long.max_model_calls >= prof_high_long.max_iterations * 2


def test_mask_prompt_sanitized_and_merge_suggestions_allowed_in_trace() -> None:
    import numpy as np

    from panoptes.agent import run_events
    from panoptes.agent.session.invocation import observation_envelope
    from panoptes.agent.tools import mask as mask_tool
    from panoptes.providers.open_mask import OpenMaskProvider

    provider = OpenMaskProvider(
        backend="fake_mask.v1",
        segment_fn=lambda frame, meta: {
            "polygon_norm": [[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]]],
            "frame_wh": [100.0, 100.0],
            "area_ratio": 0.16,
            "degenerate": False,
            "is_bbox_proxy": False,
        },
    )
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    res = mask_tool.segment_mask(
        frame,
        timestamp_s=2.0,
        prompts=[{"track_id": "trk_1", "kind": "bbox_xywh", "value": [10, 10, 40, 40]}],
        provider=provider,
    )
    assert all("prompt" not in f and "mask_prompt" in f for f in res["frames"])
    obs, _mea = mask_tool.project_mask_evidence(
        res,
        investigation_id="inv_mask_safe",
        tenant_id="t1",
        user_id="u1",
        source_id="v1",
        question_id="q_turn_1",
    )
    env = observation_envelope(obs)
    # 041 SensitivePropertyName check + _MEASUREMENT_ARRAY_KEYS must pass cleanly
    assert "merge_suggestions" in run_events._MEASUREMENT_ARRAY_KEYS  # noqa: SLF001
    run_events._assert_safe_trace_value(env)  # noqa: SLF001


def test_mechanism_contract_fallback_and_non_independent_negative_stays_clean() -> None:
    from datetime import UTC, datetime

    from panoptes.agent import core
    from panoptes.evidence.graph import EvidenceGraph, LocalizedText, ROI, Window
    from panoptes.evidence.policies import policy_for

    contract = core._session_contract(  # noqa: SLF001
        investigation_id="inv_mech_053",
        tenant_id="t1",
        user_id="u1",
        text="Explain how the rear-end mechanism caused the crash.",
        lang="en",
        profile_id="prof_1",
        context={},
        videos=[{"id": "v1", "duration_s": 17.0}],
        independent_review_available=False,
    )
    by_type = {
        str(p.claim_type): bool(p.independent_verification_required)
        for p in contract.evidence_policy.claim_policies
    }
    assert by_type["scene_attribute"] is False
    assert by_type["temporal_localization"] is False

    now = datetime.now(UTC)
    pos_policy = policy_for("scene_attribute")
    neg_policy = policy_for("negative")
    win = Window(t_start=0.0, t_end=5.0, timebase_id="tb_legacy_video", timebase_version="legacy")
    roi = ROI(kind="full_frame", coordinate_space="not_applicable")
    # Reconcile with verified descriptive claims + 1 negative claim rejected ONLY by non-independence
    graph = EvidenceGraph(
        evidence_graph_id="evg_neg_self",
        investigation_id="inv_mech_053",
        tenant_id="t1",
        user_id="u1",
        revision=1,
        as_of=now,
        status="active",
        policy_version="043.claim-policy@1",
        claims=[
            {
                "claim_id": "clm_pos",
                "claim_key": "clk_pos",
                "revision": 1,
                "as_of": now,
                "recorded_at": now,
                "statement": LocalizedText(zh="0-5s 画面清晰", en="0-5s clear view"),
                "claim_type": "scene_attribute",
                "status": "suspected",
                "lifecycle_state": "active",
                "scope": {"source_ids": ["v1"], "windows": [win], "rois": [roi]},
                "question_ids": ["q_0"],
                "verification_ids": ["ver_pos"],
                "evidence_ids": ["obs_pos"],
                "citation_ids": ["cit_pos"],
                "evidence_policy": pos_policy,
                "body_eligible": True,
                "correction": None,
            },
            {
                "claim_id": "clm_neg",
                "claim_key": "clk_neg",
                "revision": 1,
                "as_of": now,
                "recorded_at": now,
                "statement": LocalizedText(zh="未见次生起火", en="No fire observed"),
                "claim_type": "negative",
                "status": "unreviewed",
                "lifecycle_state": "active",
                "scope": {"source_ids": ["v1"], "windows": [win], "rois": [roi]},
                "question_ids": ["q_0"],
                "verification_ids": ["ver_neg"],
                "evidence_ids": ["obs_pos"],
                "citation_ids": ["cit_pos"],
                "evidence_policy": neg_policy,
                "body_eligible": False,
                "correction": None,
            },
        ],
        head_claim_ids=["clm_pos", "clm_neg"],
        verifications=[
            {
                "verification_id": "ver_pos",
                "claim_id": "clm_pos",
                "layers": {
                    "formal": {"execution_status": "performed", "verdict": "supported"},
                    "content": {"execution_status": "performed", "verdict": "supported"},
                    "reasoning": {"execution_status": "performed", "verdict": "supported"},
                    "independent": {"execution_status": "skipped", "verdict": "not_independent"},
                },
            },
            {
                "verification_id": "ver_neg",
                "claim_id": "clm_neg",
                "layers": {
                    "formal": {"execution_status": "performed", "verdict": "supported"},
                    "content": {"execution_status": "performed", "verdict": "supported"},
                    "reasoning": {"execution_status": "performed", "verdict": "supported"},
                    "independent": {"execution_status": "performed", "verdict": "unsupported"},
                },
            },
        ],
    )
    ans = {
        "text": {"zh": "0-5s 画面清晰，未见次生起火。", "en": "Clear view in 0-5s; no fire observed."},
        "limitations": [],
        "evidence_coverage": {"watched_frames": 12, "sufficient": True},
    }
    core.reconcile_verified_answer_body(ans, graph, lang="en")
    assert ans["substantive_rejected_claim_ids"] == []
    assert "Unverified / Reopened Items" not in ans["text"]["en"]
    core._annotate_answer_stop_status(  # noqa: SLF001
        ans,
        stop_status="partial",
        session_result=SimpleNamespace(stop_decision=SimpleNamespace(reasons=(SimpleNamespace(code="independent_review_unavailable"),))),
    )
    assert ans["self_reviewed_only"] is True
    assert ans["execution_degraded"] is False


def test_visual_working_memory_respects_keep_recent_and_longer_digest() -> None:
    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_kr_053",
        token_budget_target=256,
        max_unfolded_observations=3,
        keep_recent_tool_messages=4,
    )
    long_summary = "Detailed traffic observation " + ("vehicle braking near crosswalk " * 6)
    for idx in range(6):
        proc.record_observation(
            observation_id=f"obs_{idx}",
            source_id="v1",
            window={"t_start": float(idx), "t_end": float(idx + 1)},
            artifact_ref={"artifact_id": f"art_{idx}", "kind": "frame", "sha256": "0" * 64},
            source_frame={"source_id": "v1", "presentation_index": idx},
            summary_zh=long_summary,
            summary_en=long_summary,
            detail_text=f"detail_{idx}",
            working_set_revision=idx + 1,
            pin=False,
        )
    out = proc.on_get_context_window(lang="en", emit_trace=False)
    decl = out["folding_declaration"]
    assert decl["applied"] is True
    # Only the oldest 2 observations fold (6 - keep_recent=4); folded digest preserves >80 chars.
    assert len(decl["folded_observation_ids"]) == 2
    assert len(out["rendered_context"].splitlines()[0]) > 140


def test_graph_builder_abbrev_and_aggregate_duration_binding() -> None:
    from datetime import UTC, datetime

    from panoptes.agent.loop import runtime as loop_runtime
    from panoptes.agent.session.graph_builder import _decompose_propositions, _split_sentences
    from panoptes.evidence.graph import (
        ArtifactRef,
        LocalizedText,
        Observation,
        ObservationPayload,
        ObservationValidity,
        ROI,
        Reason,
        Window,
    )

    sents = _split_sentences("L'Anse Creuse N. 48 played in white jerseys. Team White won cleanly.")
    assert len(sents) == 2
    assert "N. 48" in sents[0]

    def _mk_obs(oid: str, t0: float, t1: float) -> Observation:
        sf = loop_runtime.synthesized_source_frames(
            source_id="v1",
            observation_id=oid,
            timebase_id="tb_legacy_video",
            timebase_version="legacy",
            timestamps=[t0],
            frame_artifact_refs=[ArtifactRef(artifact_id=f"art_{oid}", kind="model_input_jpeg", sha256="0" * 64)],
            as_dicts=True,
        )[0]
        return Observation(
            observation_id=oid,
            investigation_id="inv_gb_053",
            tenant_id="t1",
            user_id="u1",
            observation_type="visual",
            tool_invocation_id=f"call_{oid}",
            source_id="v1",
            content_hash="0" * 64,
            timebase_id="tb_legacy_video",
            window=Window(t_start=t0, t_end=t1, timebase_id="tb_legacy_video", timebase_version="legacy"),
            timestamps=[{"t": t0, "frame_no": 0, "observation_id": oid, "source_frame": sf}],
            roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
            modality="visual",
            method={"capability_id": "inspect_video_window", "capability_version": "1.0.0", "provider_id": "p", "provider_version": "1", "parameters_hash": "sha256:" + "0" * 64},
            payload=ObservationPayload(
                summary=Reason(code="ok", text=LocalizedText(zh="观察", en="obs")),
                fields={"observation": f"shot window {t0}-{t1}s"},
            ),
            validity=ObservationValidity(state="valid"),
            semantic_status="succeeded",
            created_at=datetime.now(UTC),
        )

    obs1 = _mk_obs("obs_first", 0.0, 40.0)
    obs2 = _mk_obs("obs_second", 40.0, 82.48)
    decomposed = _decompose_propositions("Across the full 82 s video, Team White made 12 shots.", [obs1, obs2])
    assert len(decomposed) == 1
    assert len(decomposed[0][1]) == 2


def test_synthesis_trigger_preamble_id_leak_and_envelope_normalizer() -> None:
    from panoptes.agent.session.runtime import SessionRuntimeAdapter, _normalize_tool_envelope_inputs

    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter._collect_observations_for_wrapup = lambda: [{"observation_id": "o1", "t_start": 0.0, "t_end": 5.0, "tool": "dense_frames", "text": "Observed collision."}]  # noqa: SLF001
    adapter._active_harness_budget = None  # noqa: SLF001

    preamble = SimpleNamespace(
        ok=True,
        text='Two full high-density reads overturn "impact at 4.9 s". Let me confirm the aftermath at native resolution.',
        reason="",
        error="",
    )
    assert adapter._synthesis_trigger_reason(preamble) == "unfinished_tool_preamble"  # noqa: SLF001

    id_leak = SimpleNamespace(
        ok=True,
        text="At 2.0-4.0s (obs_b49a713248784ddaa11b), two people pushed each other.",
        reason="",
        error="",
    )
    assert adapter._synthesis_trigger_reason(id_leak) == "internal_id_leak"  # noqa: SLF001

    desc = SimpleNamespace(input_schema={"properties": {"tool": {"type": "string"}, "start_s": {"type": "number"}}})
    norm = _normalize_tool_envelope_inputs({"tool": "dense_frames", "start_s": 0, "question_id": "q_turn_1"}, desc)
    assert norm == {"question_id": "q_turn_1", "arguments": {"tool": "dense_frames", "start_s": 0}}
    canon = {"arguments": {"tool": "scan"}}
    assert _normalize_tool_envelope_inputs(canon, desc) is canon

    rt = HarnessRuntime(SimpleNamespace(agent_runtime="auto", agent_concurrency=1))
    assert rt._should_disable_main_loop_thinking("deepseek-v4.1-flash", {"inspect_video_window": object()}) is True  # noqa: SLF001
    assert rt._should_disable_main_loop_thinking("glm-5.3-flash", {"inspect_video_window": object()}) is False  # noqa: SLF001
    rt._thinking_unsupported.add("deepseek-v4.1-flash")  # noqa: SLF001
    assert rt._should_disable_main_loop_thinking("deepseek-v4.1-flash", {"inspect_video_window": object()}) is False  # noqa: SLF001


def test_detect_window_tracking_and_interact_decoded_frames_and_measure_gap_obs_unity() -> None:
    import numpy as np

    from panoptes.agent.loop import runtime as loop_runtime
    from panoptes.agent.session.graph_builder import (
        _TurnScopedEvidenceResolver,
        observation_from_envelope,
    )
    from panoptes.agent.session.invocation import observation_envelope
    from panoptes.eval.investigation.citations import resolve_citation
    from panoptes.evidence.graph import CitationFrameRef, CitationLocator

    scope = agent_runtime._Scope(  # noqa: SLF001
        db=None,
        settings=None,
        tenant_id="t1",
        user_id="u1",
        lang="en",
        context={},
        conversation_id="c1",
        coverage_investigation_id="inv_unity_053",
        coverage_question_id="q_turn_1",
        user_text="did cars touch?",
    )
    video = {"id": "v1", "duration_s": 10.0, "timebase_id": "tb_legacy_video", "timebase_version": "legacy"}
    dummy = np.zeros((32, 32, 3), dtype=np.uint8)
    frames = [(1.0, dummy), (2.0, dummy)]

    # 1. detect_window emits CoverageRecords for BOTH detection and tracking
    det_res = {
        "window": {"t_start": 1.0, "t_end": 2.0},
        "detections": [{"frame_index": 0, "t": 1.0, "class_name": "car", "bbox": [1, 1, 10, 10], "confidence": 0.9}],
        "tracks": [{"track_id": "trk_1", "class_name": "car", "boxes": [{"t": 1.0, "frame_index": 0, "x1": 1, "y1": 1, "x2": 11, "y2": 11}]}],
    }
    obs_list = agent_runtime._perception_session_observations(  # noqa: SLF001
        scope, video, tool="detect_window", result=det_res, frames=frames,
    )
    assert len(obs_list) == 2
    covered_obs_ids = {
        ref["id"]
        for d in scope.pending_coverage_deltas
        for ref in d.get("evidence_refs", [])
    }
    assert obs_list[0].observation_id in covered_obs_ids
    assert obs_list[1].observation_id in covered_obs_ids
    scope.pending_coverage_deltas.clear()
    scope.pending_decoded_frames = None

    # 2. measure_gap_window single evidence.observation shares exact obs_id with CoverageCube & passes resolve_citation
    meas_payload = {
        "video_id": "v1",
        "window": [1.0, 2.0],
        "frames": 2,
        "method": "gap_scan.v1",
        "unit": "px",
        "metric": "gap",
        "validity": "valid",
        "value": 0.0,
        "gap_px": 0.0,
        "measurement_id": "mea_unity_1",
    }
    ev = agent_runtime._measurement_session_evidence(  # noqa: SLF001
        scope,
        video,
        result=meas_payload,
        targets=[{"entity_id": "ent_1", "tracklet_id": "trk_1", "role": "subject"}, {"entity_id": "ent_2", "tracklet_id": "trk_2", "role": "object"}],
        frames=frames,
    )
    cov_res = agent_runtime._note_tool_coverage(  # noqa: SLF001
        scope, video, tool="measure_gap_window",
        start_s=float(ev.observation.window.t_start),
        end_s=float(ev.observation.window.t_end),
        frames=len(frames),
        error="",
        observation=ev.observation,
        partition="measured",
        question_text=scope.user_text,
        measurement_validity="valid",
        measurement_ids=[ev.measurement.measurement_id],
    )
    cube_obs_ids = {
        ref["id"]
        for d in cov_res["session_coverage_delta"]
        for ref in d.get("evidence_refs", [])
    }
    assert ev.observation.observation_id in cube_obs_ids
    rebuilt_obs = observation_from_envelope(observation_envelope(ev), investigation_id="inv_unity_053", tenant_id="t1", user_id="u1")
    assert rebuilt_obs is not None
    # Verify CitationResolver passes cleanly against the committed CoverageCube
    from datetime import UTC, datetime
    from panoptes.evidence.graph import EvidenceGraph

    g = EvidenceGraph(
        evidence_graph_id="evg_unity_053",
        investigation_id="inv_unity_053",
        tenant_id="t1",
        user_id="u1",
        revision=1,
        as_of=datetime.now(UTC),
        status="active",
        policy_version="043.claim-policy@1",
        observations=[rebuilt_obs],
    )
    resolver = _TurnScopedEvidenceResolver(
        tenant_id="t1",
        user_id="u1",
        graph=g,
        coverage_cube=scope.coverage_cube,
    )
    loc = CitationLocator(
        source_id=rebuilt_obs.source_id,
        window=rebuilt_obs.window,
        frame_refs=[CitationFrameRef(t=pt.t, frame_no=pt.frame_no, source_frame=pt.source_frame) for pt in rebuilt_obs.timestamps[:2]],
        roi=rebuilt_obs.roi,
        artifact_ref=rebuilt_obs.raw_artifact_refs[0],
        access_state="not_checked",
    ).model_dump(mode="json")
    cit_res = resolve_citation(
        {"citation_id": "cit_unity", "claim_id": "clm_unity", "locators": [loc]},
        tenant_id="t1",
        user_id="u1",
        resolver=resolver,
        expected_media_hashes={rebuilt_obs.source_id: ev.observation.content_hash},
    )
    assert cit_res.accessible is True, f"violation_codes={cit_res.violation_codes}"
    scope.pending_coverage_deltas.clear()
    scope.pending_decoded_frames = None

    # 3. _session_outcome with pending_decoded_frames = 0 records decoded_frames=0, never None
    scope.pending_decoded_frames = 0
    outcome, _ = agent_runtime._session_outcome(  # noqa: SLF001
        scope,
        "interact_attribute",
        json.dumps({"available": True, "frames": 0}),
        cpu_started=time.process_time(),
        wall_started=time.monotonic(),
    )
    assert outcome.cost_entries[0]["usage"]["decoded_frames"] == 0
    assert outcome.cost_entries[0]["usage"]["storage_bytes"] == 0


def test_planning_rail_preserves_long_question_and_agent_runtime_copy_imported() -> None:
    from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail

    long_q = (
        "This is a 15-minute intersection clip: quantify the signal cycles, near-side queue discharge, "
        "and detect whether any left-turn yield conflict or sudden emergency braking occurred across the entire timeline."
    )
    assert len(long_q) > 150
    ws = SimpleNamespace(
        revision=2,
        question_graph=SimpleNamespace(
            questions=[
                SimpleNamespace(
                    question_id="q_turn_1",
                    parent_id=None,
                    requirement="required",
                    status="investigating",
                    allowed_terminal_states=("satisfied", "falsified"),
                    text=SimpleNamespace(zh=long_q, en=long_q),
                )
            ]
        ),
        hypothesis_set=SimpleNamespace(hypotheses=[]),
        coverage_cube={"partitions": {"sampled": [], "inspected": [], "failed": []}},
    )
    rail = TaskPlanningRail(working_set_provider=lambda: ws, lang="en")
    section = rail.render_prompt_section(rail.build_hint_packet())
    assert "emergency braking occurred across the entire timeline" in section
    assert hasattr(agent_runtime, "copy")


def test_split_sentences_drops_circled_headings_confidence_only_and_repairs_orphan_bold() -> None:
    from panoptes.agent.session import graph_builder

    sample = (
        "① 核心结论\n"
        "整体置信度：**中**。\n"
        "② 按时间顺序的事实叙述\n"
        "**t=0.0–2.0s：无器械操作，血迹静止。\n"
        "** 内镜位于管腔内，黏膜粉红，未见活动性出血（t=0.0–2.0s）。\n"
    )
    clauses = graph_builder._split_sentences(sample)  # noqa: SLF001
    assert not any("核心结论" in c or "事实叙述" in c or "整体置信度" in c for c in clauses), clauses
    assert not any(c.startswith("** ") for c in clauses), clauses
    assert any("内镜位于管腔内" in c for c in clauses), clauses


def test_reopen_directive_forbids_meta_commentary_and_high_budget_reserves_headroom() -> None:
    from panoptes.agent.effort import project_effort_profile
    from panoptes.agent.session.runtime import SessionRuntimeAdapter

    prof_short = project_effort_profile("high", 15.0)
    prof_med = project_effort_profile("high", 162.0)
    assert prof_short.max_wall_s <= 360.0
    assert prof_med.max_wall_s <= 480.0
    assert prof_short.max_model_calls - prof_short.max_iterations - 4 >= 36

    reopen_zh = SessionRuntimeAdapter._format_reopen_directive(  # noqa: SLF001
        [{"claim_id": "c1", "question_ids": ["q1"], "reason_zh": "缺窗口"}],
        lang="zh",
    )
    assert "严禁出现元叙事措辞" in reopen_zh
    reopen_en = SessionRuntimeAdapter._format_reopen_directive(  # noqa: SLF001
        [{"claim_id": "c1", "question_ids": ["q1"], "reason_en": "missing window"}],
        lang="en",
    )
    assert "NEVER write meta-commentary" in reopen_en


def test_l0_motion_map_suppresses_steady_traffic_and_surfaces_kinetic_burst(tmp_path) -> None:
    import cv2
    import numpy as np
    from panoptes.agent import eyes

    # 12s @ 10fps: steady busy multi-column crowd motion across whole clip, sharp kinetic burst at 7..8.5s
    path = tmp_path / "crowded_burst.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 192))
    for i in range(120):
        t = i / 10.0
        img = np.full((192, 320, 3), 50, dtype=np.uint8)
        # Chronic steady crowd across left/bottom zones (>20% steady pixel motion)
        for col_x in (10, 64, 118):
            y_walk = 20 if ((i // 2 + col_x) % 2 == 0) else 100
            img[y_walk:y_walk + 64, col_x:col_x + 44] = 210
        # Sudden transient kinetic burst in right upper-mid at 7.0..8.5s
        if 7.0 <= t <= 8.5:
            x_b = 185 + ((i % 4) * 26)
            img[16:140, x_b:x_b + 60] = 245 if (i % 2 == 0) else 85
        writer.write(img)
    writer.release()

    ev = eyes.tool_motion_map(path, eyes.Doubt(kind="motion", effort="high", t_start=0.0, t_end=12.0))
    assert not ev.unavailable and ev.frames_b64 == []
    assert ev.meta["steady_busy_baseline"] is True
    cands = ev.meta["candidate_windows"]
    assert cands
    top = max(cands, key=lambda item: item["peak_score"])
    assert top["t_start"] <= 8.5 and top["t_end"] >= 7.0, cands
    assert "signal_kind" in top


def test_get_evidence_exposes_active_session_obs_hint_when_db_empty(tmp_path) -> None:
    from panoptes.agent.harness.policy import PolicyContext
    from panoptes.agent.loop import runtime as loop_runtime
    from panoptes.platform.db import Database

    db = Database(tmp_path / "ev_hint.db")
    scope = agent_runtime._Scope(  # noqa: SLF001
        db=db,
        settings=None,
        tenant_id="t1",
        user_id="u1",
        lang="en",
        conversation_id="c1",
        context={"video_id": "v1", "video_duration_s": 15.0, "effort": "high"},
    )
    scope.evidence_budget = {"calls": 16}
    scope.coverage = {"v1": loop_runtime.empty_coverage(15.0)}
    scope.session_context = lambda: {"observation_ids": ["obs_a1", "obs_b2"]}

    tools = agent_runtime._make_tools(  # noqa: SLF001
        scope, "run_hint", resolved=SimpleNamespace(fast_model="m1", strong_model="m1", source="test"), model="m1", session_state=True,
    )
    res_raw = asyncio.run(tools["get_evidence"].invoke({"video_id": "v1"}))
    payload = json.loads(res_raw)
    assert payload["count"] == 0
    assert payload["session_observations_available"] == 2
    assert payload["session_observation_ids"] == ["obs_a1", "obs_b2"]
    assert "recall_observation" in payload["hint"]
    assert isinstance(PolicyContext(tenant_id="t1", user_id="u1").tenant_id, str)


def test_zoom_rejects_omitted_normalized_corner_crop_and_oversized_or_tiny_rois(tmp_path) -> None:
    import cv2
    import numpy as np
    from panoptes.agent import eyes, eyes_tools

    path = tmp_path / "endo_dummy.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for _ in range(20):
        img = np.full((180, 320, 3), 120, dtype=np.uint8)
        writer.write(img)
    writer.release()

    policy = eyes_tools.scene_policy("unknown")
    # Explicit pixel_xywh with 0..1 normalized boxes -> must reject mismatch instead of 1x1 black crop
    p_mis, ev_mis = eyes_tools.inspect_window(
        path, tool="zoom", start_s=0.0, end_s=1.5, duration_s=2.0, policy=policy, lang="zh",
        roi={"x": 0, "y": 0.45, "w": 0.6, "h": 0.55},
        coordinate_space="pixel_xywh",
    )
    assert not ev_mis.ok and p_mis["reason_code"] == "roi_coordinate_space_mismatch"
    assert "normalized" in p_mis["reason_zh"] and "normalized" in p_mis["reason_en"]

    # Explicit normalized [0, 0, 1, 1] fake zoom (>=92% area) must be rejected cleanly
    p_big, ev_big = eyes_tools.inspect_window(
        path, tool="zoom", start_s=0.0, end_s=1.5, duration_s=2.0, policy=policy, lang="en",
        roi={"x": 0, "y": 0, "w": 1, "h": 1}, coordinate_space="normalized",
    )
    assert not ev_big.ok and p_big["reason_code"] == "roi_too_large"

    # Tiny <8px box in pixel space must be rejected cleanly
    p_small, ev_small = eyes_tools.inspect_window(
        path, tool="zoom", start_s=0.0, end_s=1.5, duration_s=2.0, policy=policy, lang="zh",
        roi={"bbox": [10, 20, 13, 23]}, coordinate_space="pixel",
    )
    assert not ev_small.ok and p_small["reason_code"] == "roi_too_small"

    # Valid localized normalized box succeeds
    p_ok, ev_ok = eyes_tools.inspect_window(
        path, tool="zoom", start_s=0.0, end_s=1.5, duration_s=2.0, policy=policy, lang="zh",
        roi={"bbox": [0.25, 0.1, 0.9, 0.9]}, coordinate_space="normalized",
    )
    assert ev_ok.ok and p_ok["region"] == [80, 18, 208, 144]
    assert isinstance(eyes.ROI_SPACES, tuple)


def test_coverage_intent_preserves_top_level_coordinate_space_and_xywh_roi() -> None:
    from panoptes.agent.session.runtime import SessionRuntimeAdapter

    desc = SimpleNamespace(capability_id="inspect_video_window")
    intent = SessionRuntimeAdapter._coverage_intent(  # noqa: SLF001
        SimpleNamespace(),
        desc,
        {
            "arguments": {
                "tool": "zoom",
                "start_s": 5.0,
                "end_s": 9.0,
                "roi": {"x": 0.2, "y": 0.1, "w": 0.6, "h": 0.7},
                "coordinate_space": "normalized",
            }
        },
        question_id="q_turn_1",
    )
    assert intent["roi"]["kind"] == "bounding_box"
    assert intent["roi"]["coordinate_space"] == "normalized_xyxy"
    assert [round(x, 2) for x in intent["roi"]["bbox"]] == [0.2, 0.1, 0.8, 0.8]


def test_medical_endoscopy_skill_card_and_non_violence_isolation() -> None:
    from panoptes.agent import effort, eyes, skills

    loaded, errors = skills.load_skills(known_tools=skills.known_tool_names())
    assert errors == []
    names = {s.name for s in loaded}
    assert "medical_endoscopy" in names
    endo = next(s for s in loaded if s.name == "medical_endoscopy")
    assert endo.matches("标注 ESD 手术操作时段，优先排查活动性出血")
    assert not endo.matches("这个路口有没有事故？")
    for lang in ("zh", "en"):
        blk = skills.render_block(endo, lang=lang)
        assert not blk["truncated"], (lang, len(blk["text"]))

    assert effort.visual_domain_hint(query="标注 ESD 手术操作时段，优先排查活动性出血") == "medical_endoscopy"
    # Corridor violence with bleeding mentions must NOT trigger endoscopy card
    assert effort.visual_domain_hint(query="监控画面中有人殴打导致流血吗") == "generic"

    ev = eyes.Evidence(tool="dense_frames", frames_b64=["x"], timestamps=[5.0, 6.0])
    zh_card = eyes.describe(ev, "zh", domain_hint="medical_endoscopy")
    en_card = eyes.describe(ev, "en", domain_hint="medical_endoscopy")
    assert "黏膜皱襞" in zh_card and "消化内镜手术专项核验卡" in zh_card
    assert "mucosal fold" in en_card and "Medical Endoscopy Verification Card" in en_card


def test_is_absence_assertion_handles_contrastive_positive_and_l0_chroma_surge(tmp_path) -> None:
    import cv2
    import numpy as np
    from panoptes.agent import eyes
    from panoptes.agent.session import graph_builder

    positive_with_caveat = (
        "**00:09.0–00:10.6 的出血性质判定**：可见鲜红色血液在切口内及周边积聚、覆盖黏膜，"
        "符合“动态渗出/积聚”特征，故判为活动性出血；但画面未见喷射状或快速流淌，把握度中。"
    )
    assert not graph_builder._is_absence_assertion(positive_with_caveat)  # noqa: SLF001
    assert graph_builder._refine_proposition_claim_type("negative", positive_with_caveat) == "temporal_localization"  # noqa: SLF001
    assert graph_builder._refine_proposition_claim_type("negative", "观测时段内未见任何止血操作。") == "negative"  # noqa: SLF001

    # 15s clip with focused crimson emergence at 5.75..7.25s over pale mucosa
    path = tmp_path / "chroma_surge.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 192))
    for i in range(150):
        t = i / 10.0
        # Pale mucosal texture
        img = np.full((192, 320, 3), (155, 165, 200), dtype=np.uint8)
        for y in range(20, 180, 24):
            cv2.line(img, (20, y), (300, y + 8), (110, 120, 170), 2)
        if 5.75 <= t <= 7.5:
            # Focused spreading bright-red (BGR = (18, 22, 220)) fluid region
            w_grow = int(min(180, 40 + (t - 5.75) * 90))
            cv2.rectangle(img, (90, 50), (90 + w_grow, 160), (18, 22, 220), -1)
        writer.write(img)
    writer.release()

    ev = eyes.tool_motion_map(path, eyes.Doubt(kind="motion", effort="high", t_start=0.0, t_end=15.0))
    assert not ev.unavailable and ev.frames_b64 == []
    cands = ev.meta["candidate_windows"]
    assert any(
        cw["t_start"] <= 7.5 and cw["t_end"] >= 5.75 and cw["signal_kind"] == "chroma_surge"
        for cw in cands
    ), cands







