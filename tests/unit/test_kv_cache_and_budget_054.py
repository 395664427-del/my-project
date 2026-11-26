"""054 T014 (US3): TDD tests for immutable prefix KV Cache, tool scoping,
dossier deduplication, compact reentry index, and multi-turn budget inheritance
(FR-008..FR-013).
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import jsonschema
import pytest

from panoptes.agent import agent_runtime, core
from panoptes.agent.harness.budget import HarnessBudget
from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
from panoptes.agent.harness.runtime import HarnessResult
from panoptes.agent.harness.specs import TOOL_SPECS as FULL_TOOL_CATALOG
from panoptes.agent.harness.visual_working_memory import (
    VisualWorkingMemoryProcessor,
    build_context_processor_entry,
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
from panoptes.agent.session.invocation import ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter, build_dossier_view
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
    HypothesisAction,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.agent.session.stop import StopPolicy
from panoptes.evidence.graph import Claim, ClaimPolicy, EvidenceGraph
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
DOSSIER_SCHEMA = json.loads(
    (REPO / "specs/046-dossier-reducer-closure/contracts/dossier-view.schema.json").read_text(encoding="utf-8")
)


def _make_working_set(
    *,
    revision: int = 1,
    q_text_zh: str = "分析骑手何时斜穿马路",
    q_text_en: str = "Analyze when the rider cuts diagonally",
    hyp_zh: str = "0-20s 出现黄衣骑手斜穿",
    hyp_en: str = "Yellow rider cuts across in 0-20s",
    partitions: dict[str, list[dict[str, Any]]] | None = None,
) -> WorkingSet:
    now = datetime.now(UTC)
    inv_id = "inv_kv_054"
    q_node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text=LocalizedText(zh=q_text_zh, en=q_text_en),
        requirement="required",
        dependencies=(),
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="crit_1",
                kind="answer",
                description=LocalizedText(zh="明确回答", en="Clear answer"),
                evidence_policy_ref="043.claim-policy@1",
                expression_ref=None,
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=["temporal_localization"],
            observation_kinds=["visual"],
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(
                code="measurement_not_needed",
                text=LocalizedText(zh="免测", en="n/a"),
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
    hyp = Hypothesis(
        hypothesis_id="hyp_1",
        question_id="q_turn_1",
        statement=LocalizedText(zh=hyp_zh, en=hyp_en),
        status="active",
        next_actions=(
            HypothesisAction(
                action_id="act_1",
                capability_id="inspect_video_window",
                arguments={"tool": "dense_frames", "start_s": 10.0, "end_s": 20.0},
                expected_evidence_gain=LocalizedText(zh="细看目标", en="Inspect target"),
                why=LocalizedText(zh="定位关键窗口", en="Locate key window"),
            ),
        ),
        created_at=now,
        updated_at=now,
    )
    return WorkingSet(
        working_set_id=f"wrk_kv_{revision}",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=revision,
        parent_revision=max(0, revision - 1),
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_kv_054", run_id="run_kv_054", last_event_id="evt_boot", last_seq=1
        ),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_kv", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_kv",
            investigation_id=inv_id,
            revision=revision,
            as_of=now,
            supersedes_graph_id=None,
            root_question_ids=("q_turn_1",),
            questions=(q_node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_kv",
            investigation_id=inv_id,
            revision=revision,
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
            hypothesis_set_id="hs_kv",
            investigation_id=inv_id,
            revision=revision,
            as_of=now,
            status="open",
            hypotheses=(hyp,),
            supersedes_set_id=None,
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_kv", revision=revision, head_claim_ids=()),
        coverage_cube={
            "coverage_cube_id": "cc_kv",
            "investigation_id": inv_id,
            "revision": revision,
            "as_of": now.isoformat(),
            "observation_ids": [],
            "partitions": partitions
            or {
                "inspected": [],
                "measured": [],
                "sampled": [],
                "indexed": [],
                "failed": [],
                "unknown": [{"source_id": "v1", "t_start": 0.0, "t_end": 60.0}],
            },
            "failed_history": [],
            "negative_assessments": [],
        },
        budget_ledger={
            "revision": revision,
            "status": "active",
            "balance_state": "within_limit",
            "stopped_by_budget": False,
        },
        delivery_state=DeliveryState(
            delivery_state_id="ds_kv",
            investigation_id=inv_id,
            revision=revision,
            as_of=now,
            contract_revision=1,
            items=(
                DeliveryItem(
                    delivery_id="del_1",
                    kind="report",
                    requirement="optional",
                    title=LocalizedText(zh="报告", en="Report"),
                    status="pending",
                    requested_claim_ids=(),
                    artifact_refs=(),
                    validation=DeliveryValidation(
                        exists=False,
                        schema_valid=False,
                        content_valid=False,
                        references_valid=False,
                        bilingual_valid=False,
                        checked_at=None,
                        error_codes=("not_checked",),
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
            "sources": (
                {
                    "source_id": "v1",
                    "child_investigation_id": None,
                    "status": "pending",
                    "clock_offset_s": None,
                    "clock_uncertainty_s": None,
                    "topology_ref": None,
                    "evidence_ids": [],
                    "failed_ranges": [],
                },
            ),
            "selection_reason": None,
            "conflict_ids": [],
        },
        evidence_unit_refs=(),
        fingerprints=(
            Fingerprint(
                source_id="v1",
                content_hash="a" * 64,
                timebase_version="v1",
                index_version="none",
                criteria_version="1",
                model_profile_id="p_kv",
                tool_versions={"dense_frames": "1"},
                prompt_version="1",
            ),
        ),
        compression=Compression(),
        status="current",
    )


def test_system_prefix_hash_immutable_across_react_iterations() -> None:
    """FR-009 (D6a): messages[0] SHA-256 stays 100% immutable; VWM & hints appear in trailing tail block."""
    from openjiuwen.core.context_engine import ContextWindow
    from openjiuwen.core.foundation.llm import AssistantMessage, SystemMessage, ToolMessage, UserMessage

    static_system = "STATIC_PANOPTES_SYSTEM_PREFIX_KV_CACHE_V1"
    state_holder: dict[str, Any] = {"ws": _make_working_set(revision=1)}
    prompt_mutations: list[tuple[str, str]] = []

    class _RecordingAgent:
        def add_prompt_builder_section(self, name: str, content: str, *, priority: int = 50) -> None:
            prompt_mutations.append((name, content))

    mem_proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_kv_054",
        token_budget_target=4000,
        keep_recent_tool_messages=2,
        working_set_provider=lambda: state_holder["ws"],
    )
    planning_rail = TaskPlanningRail(
        working_set_provider=lambda: state_holder["ws"],
        lang="zh",
        hints_sink=mem_proc.set_dynamic_planning_hints,
    )

    history_msgs: list[Any] = [UserMessage(content="分析视频里第几秒出现外卖骑手？")]
    prefix_hashes: list[str] = []

    for step in range(5):
        t0, t1 = float(step * 10), float((step + 1) * 10)
        state_holder["ws"] = _make_working_set(
            revision=step + 1,
            hyp_zh=f"迭代 {step + 1} 聚焦 {t0}-{t1}s",
            partitions={
                "inspected": [{"source_id": "v1", "t_start": 0.0, "t_end": t1}],
                "measured": [],
                "sampled": [],
                "indexed": [],
                "failed": [],
                "unknown": ([{"source_id": "v1", "t_start": t1, "t_end": 60.0}] if t1 < 60.0 else []),
            },
        )
        mem_proc.record_observation(
            observation_id=f"obs_kv_{step}",
            source_id="v1",
            window={"t_start": t0, "t_end": t1},
            artifact_ref={"artifact_id": f"art_{step}"},
            source_frame={"sha256": f"{step:064x}"},
            summary_zh=f"在 {t0}-{t1}s 看到道路车辆与黄衣骑手出现",
            summary_en=f"Saw rider between {t0}-{t1}s",
            detail_text=f"Detail for step {step} at {t0}-{t1}s",
            working_set_revision=step + 1,
        )
        ctx = SimpleNamespace(extra={"agent": _RecordingAgent()}, inputs=SimpleNamespace())
        asyncio.run(planning_rail.before_model_call(ctx))

        if step > 0:
            history_msgs.append(AssistantMessage(content="", tool_calls=[]))
            history_msgs.append(
                ToolMessage(
                    tool_call_id=f"tc_{step}",
                    content=json.dumps({"window": [t0 - 10.0, t0], "observation": f"step {step - 1} raw"}),
                )
            )

        ctx_win = ContextWindow(
            system_messages=[SystemMessage(content=static_system)],
            context_messages=list(history_msgs),
        )
        mem_proc.apply_to_context_window(ctx_win)
        msgs = ctx_win.get_messages()

        assert len(ctx_win.system_messages) == 1, "Dynamic VWM must not inject system_messages[1]"
        assert msgs[0].role == "system"
        prefix_hashes.append(hashlib.sha256(str(msgs[0].content).encode("utf-8")).hexdigest())
        tail_txt = str(msgs[-1].content)
        assert msgs[-1].role != "system"
        assert "[VisualWorkingMemory" in tail_txt
        assert ("dynamic_planning_hints" in tail_txt or "q_turn_1" in tail_txt)

    assert not prompt_mutations, f"messages[0] prompt_builder mutated: {prompt_mutations}"
    assert len(set(prefix_hashes)) == 1


def test_single_video_tool_scoping_trims_irrelevant_tools(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-010 (D6b): Single-video turn prunes <=16 tools & >=55% wire chars; unlocks on demand."""
    video = tmp_path / "demo.mp4"
    video.write_bytes(b"\x00\x00\x00\x20ftypmp42")
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *_a, **_k: {"id": "v1", "rel_path": video.name, "duration_s": 60.0})
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *_a, **_k: {"domain": "road_traffic"})

    def _scope(query: str, *, context: dict[str, Any] | None = None) -> Any:
        return agent_runtime._Scope(  # noqa: SLF001
            db=SimpleNamespace(),
            settings=SimpleNamespace(var_dir=str(tmp_path), agent_evidence_frames=12, agent_evidence_frames_max=48),
            tenant_id="t1",
            user_id="u1",
            lang="zh",
            context=context if context is not None else {"video_id": "v1", "video_ids": ["v1"], "video_duration_s": 60.0},
            conversation_id="conv_scope_054",
            user_text=query,
        )

    resolved = SimpleNamespace(
        configured=True,
        profile_id="p_scope",
        source="test",
        base_url="https://gw.invalid/v1",
        api_key="k",
        fast_model="vision-m",
        strong_model="vision-m",
        vision=True,
    )

    tools_basic = agent_runtime._make_tools(  # noqa: SLF001
        _scope("视频里第几秒出现外卖骑手？"), "run_scope_1", resolved=resolved, model="vision-m", session_state=True
    )
    assert hasattr(agent_runtime, "_select_active_tool_names")
    assert len(tools_basic) <= 16, f"Expected <=16 tools, got {len(tools_basic)}: {sorted(tools_basic)}"
    wire_chars = sum(len(fn.card.description) for fn in tools_basic.values())
    assert wire_chars <= 19656 * 0.45, f"Expected >=55% wire reduction from 19656, got {wire_chars}"
    for core_name in ("inspect_video_window", "detect_window", "count_instances", "measure_gap_window", "read_frame_text"):
        assert core_name in tools_basic

    tools_search = agent_runtime._make_tools(  # noqa: SLF001
        _scope("帮我搜库里类似的视频并查语音"), "run_scope_2", resolved=resolved, model="vision-m", session_state=True
    )
    assert "search_videos_by_text" in tools_search
    assert "search_speech" in tools_search

    tools_web = agent_runtime._make_tools(  # noqa: SLF001
        _scope("请联网查询交规关于斜穿马路的规定"), "run_scope_3", resolved=resolved, model="vision-m", session_state=True
    )
    assert "web_search" in tools_web

    tools_task = agent_runtime._make_tools(  # noqa: SLF001
        _scope("查看这个任务的状态和事件", context={"video_id": "v1", "video_ids": ["v1"], "task_id": "tsk_1"}),
        "run_scope_4",
        resolved=resolved,
        model="vision-m",
        session_state=True,
    )
    assert "get_task_status" in tools_task and "get_task_events" in tools_task


def test_tool_response_omits_repeated_dossier_view(tmp_path: Path) -> None:
    """FR-011 (D6c): Succeeded _tool_response omits dossier_view; build_dossier_view deduplicates identical zh/en text."""
    long_zh = "请核查视频中推着大件白色行李箱快速走向检票口的人员具体出现秒数与停留位置。" * 2
    ws = _make_working_set(
        revision=2,
        q_text_zh=long_zh,
        q_text_en=long_zh,
        hyp_zh=long_zh,
        hyp_en=long_zh,
    )
    view = build_dossier_view(ws)
    jsonschema.validate(view, copy.deepcopy(DOSSIER_SCHEMA))
    q_entry = view["open_required_questions"][0]
    h_entry = view["active_hypotheses"][0]
    assert q_entry["text_en"] != q_entry["text_zh"], "build_dossier_view duplicated identical long text_zh/text_en"
    assert h_entry["statement_en"] != h_entry["statement_zh"], "build_dossier_view duplicated identical statement_zh/en"

    adapter = SessionRuntimeAdapter.__new__(SessionRuntimeAdapter)
    adapter.observations = SimpleNamespace(
        working_set=ws,
        projection=lambda: {
            "invocations": {
                "inv_ok_054": {
                    "plan_status": "committed",
                    "execution_status": "succeeded",
                    "planned": {"payload": {"confirmation": {"confirmed": True}}},
                    "finished": {"payload": {"actual_cost": {}, "result": {"ok": True, "observation": "saw person"}}},
                    "observations": [],
                    "coverage_delta": [],
                },
            },
        },
    )
    adapter._reopen_feedback = ()
    adapter._evidence_graph = None
    adapter._proposed_claims = ()
    resp = adapter._tool_response("inv_ok_054", merged=True)
    assert resp["execution_status"] == "succeeded"
    assert "dossier_view" not in resp


def test_reentry_injects_compact_index_not_full_prose(tmp_path: Path) -> None:
    """FR-012 (D6d): Reentry=1 injects compact coverage index + recall pointers without dumping raw historical prose."""
    from openjiuwen.core.context_engine import ContextWindow
    from openjiuwen.core.foundation.llm import SystemMessage, UserMessage

    db = Database(tmp_path / "reentry_054.db")
    ws = _make_working_set(revision=2)
    ledger = BudgetLedger("inv_kv_054", budget_ledger_id="bl_kv_054", limits={"model_calls": 40, "wall_s": 300.0})
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_reentry_054",
        run_id="run_reentry_054",
        turn_id="turn_reentry_054",
        investigation_id="inv_kv_054",
        tools=(),
        config_hash="cfg_reentry",
        ledger=ledger,
    )

    verbose_blobs: list[str] = []
    fake_views: dict[str, Any] = {}
    for i in range(12):
        t0, t1 = float(i * 20), float((i + 1) * 20)
        prose = (f"第 {i} 段详细冗余叙事内容：" + ("镜头内左侧机动车道有三辆银色轿车排队等待通行，" * 12)).strip()
        verbose_blobs.append(prose)
        fake_views[f"inv_hist_{i}"] = {
            "execution_status": "succeeded",
            "observations": [
                {
                    "evidence": {"kind": "observation", "id": f"obs_hist_{i:02d}"},
                    "observation_id": f"obs_hist_{i:02d}",
                    "source_id": "v1",
                    "typed_payload": {
                        "tool": "dense_frames",
                        "window": {"t_start": t0, "t_end": t1},
                        "observation": prose,
                    },
                }
            ],
        }

    captured_requests: list[Any] = []
    captured_tail: list[str] = []

    from panoptes.agent.harness.runtime import HarnessRuntime
    from panoptes.agent.harness.visual_working_memory import get_memory_processor

    class _FakeHarness(HarnessRuntime):
        def __init__(self) -> None:
            super().__init__(SimpleNamespace(agent_runtime="off"))

        def run(self, req: Any) -> HarnessResult:
            captured_requests.append(req)
            ctx_win = ContextWindow(
                system_messages=[SystemMessage(content=req.system_prompt)],
                context_messages=[UserMessage(content=req.query)],
            )
            for _name, cfg in req.context_processors or ():
                proc = get_memory_processor(cfg.processor_ref_id)
                if proc is not None:
                    proc.apply_to_context_window(ctx_win)
            msgs = ctx_win.get_messages()
            captured_tail.append(str(msgs[-1].content))
            return HarnessResult(
                ok=True,
                text="t=10.0-20.0s 已核验确认结果。",
                engine_path="fake",
                usage={"model_calls": 1, "input_tokens": 100, "output_tokens": 20},
            )

    adapter = SessionRuntimeAdapter(_FakeHarness(), invocations=wrapper, working_set=ws, stop_policy=StopPolicy())
    adapter.observations.projection = lambda: {"invocations": fake_views}  # type: ignore[method-assign]

    reopen_fb = [
        {
            "claim_id": "clm_old_1",
            "question_ids": ["q_turn_1"],
            "reopen_code": "insufficient_coverage",
            "statement": {"zh": "未看清第50-70秒细节", "en": "Unclear at 50-70s"},
            "reason_zh": "需要补查 50-70s",
            "missing_evidence_ids": ["obs_hist_02"],
        }
    ]
    adapter.run(
        query="分析骑手斜穿时间",
        system_prompt="SYS",
        model="vision-m",
        resolved=None,
        reopen_feedback=reopen_fb,
        reentry=1,
    )

    assert captured_requests and captured_tail
    step0_overhead = len(captured_requests[0].query) + len(captured_tail[0])
    assert step0_overhead < 4800, f"Reentry step-0 context bloated to {step0_overhead} chars"
    combined = captured_requests[0].query + "\n" + captured_tail[0]
    assert "obs_hist_00" in combined or "recall_observation" in combined
    assert "220.0-240.0s" in combined or "220.0–240.0s" in combined
    assert verbose_blobs[0][:80] not in combined, "Raw verbose historical prose leaked into reentry prompt/VWM"


def test_multiturn_budget_inherits_used_and_unknown_unbounded_does_not_block_reentry(tmp_path: Path) -> None:
    """FR-008 + FR-013 (D6e): Multi-turn contract reads 'used' not 'consumed'; unbounded None dimensions never trigger unknown_balance."""
    ledger = BudgetLedger(
        "inv_mt_054",
        budget_ledger_id="bl_mt_054",
        limits={"model_calls": 36, "wall_s": 240.0, "input_tokens": None, "output_tokens": None},
    )
    evt = {
        "schema_version": "panoptes.trace_event@1",
        "event_id": "evt_fin_1",
        "trace_id": "trc_mt_054",
        "run_id": "run_mt_054",
        "turn_id": "turn_1",
        "invocation_id": "call_mt_1",
        "event_type": "finished",
        "occurred_at": "2026-11-22T00:00:10Z",
        "recorded_at": "2026-11-22T00:00:10Z",
        "payload": {
            "scope": "invocation",
            "actual_cost": {
                "entries": [
                    {
                        "entry_id": "cost_mt_1",
                        "kind": "direct_model",
                        "capability_id": "inspect_video_window",
                        "model_profile_id": "p_mt",
                        "prompt_version": "1",
                        "usage": {
                            "model_calls": 12,
                            "input_tokens": None,
                            "output_tokens": None,
                            "cpu_s": 0.0,
                            "wall_s": 85.0,
                            "decoded_frames": 0,
                            "storage_bytes": 0,
                            "unknown_dimensions": ["input_tokens", "output_tokens"],
                        },
                    }
                ]
            },
        },
    }
    ledger.consume_trace_event(evt)
    snap = ledger.snapshot()
    assert snap["limits"]["model_calls"]["used"] == 12
    assert snap["limits"]["wall_s"]["used"] == pytest.approx(85.0)
    assert snap["limits"]["input_tokens"]["used"] is None

    # Contract inheritance on turn 2 must add prior `used` (12 calls, 85s) cleanly
    videos = [{"id": "v1", "duration_s": 60.0}]
    fresh = core._session_contract(  # noqa: SLF001
        investigation_id="inv_mt_054",
        tenant_id="t1",
        user_id="u1",
        text="下一轮追问",
        lang="zh",
        profile_id="p_mt",
        context={"effort": "medium"},
        videos=videos,
        current=None,
    )
    turn2 = core._session_contract(  # noqa: SLF001
        investigation_id="inv_mt_054",
        tenant_id="t1",
        user_id="u1",
        text="下一轮追问",
        lang="zh",
        profile_id="p_mt",
        context={"effort": "medium"},
        videos=videos,
        current=SimpleNamespace(
            session={
                "task_contract": fresh.model_dump(mode="python"),
                "working_set": {"budget_ledger": snap},
            }
        ),
    )
    assert turn2.budget_limits.model_calls == pytest.approx(fresh.budget_limits.model_calls + 12.0)
    assert turn2.budget_limits.wall_s == pytest.approx(fresh.budget_limits.wall_s + 85.0)
    assert turn2.budget_limits.input_tokens is None
    assert turn2.budget_limits.output_tokens is None

    # StopPolicy must NOT mark balance unknown when only limit=None dimensions are unknown
    from panoptes.evidence.graph import Citation, Observation

    ws = _make_working_set(revision=2)
    now = datetime.now(UTC)
    ver_layer = {
        "execution_status": "performed",
        "verdict": "supported",
        "method": "offline.pixel_review@1",
        "version": "1",
        "evidence_ids": ["obs_1"],
        "reads": [{
            "evidence_ref": {"kind": "observation", "id": "obs_1"},
            "artifact_ref": {"artifact_id": "art_f", "kind": "frame", "sha256": "b" * 64},
            "read_status": "read",
        }],
        "limitations": [],
        "reviewer": {"kind": "human", "reviewer_id": "rev_1", "version": "1", "context_hash": "rc"},
        "checked_at": now.isoformat(),
        "independence": {"status": "not_applicable", "basis": "not_applicable", "context_hash": None},
    }
    win = {"t_start": 0.0, "t_end": 10.0, "timebase_id": "tb_v1", "timebase_version": "1"}
    roi = {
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
    evg = EvidenceGraph(
        evidence_graph_id="evg_mt",
        investigation_id="inv_mt_054",
        tenant_id="t1",
        user_id="u1",
        revision=1,
        as_of=now,
        status="active",
        policy_version="043.claim-policy@1",
        observations=[],
        measurements=[],
        relations=[],
        claims=[],
        citations=[],
        verifications=[],
        head_claim_ids=[],
        supersedes_graph_id=None,
    )
    evg.add_observation(
        Observation(
            observation_id="obs_1",
            investigation_id="inv_mt_054",
            tenant_id="t1",
            user_id="u1",
            observation_type="visual",
            tool_invocation_id="call_1",
            source_id="v1",
            content_hash="content_hash_01",
            timebase_id="tb_v1",
            window=win,
            timestamps=({"t": 0.0, "frame_no": 0, "observation_id": "obs_1", "source_frame": None},),
            roi=roi,
            modality="visual",
            method={"capability_id": "inspect_video_window", "capability_version": "1", "provider_id": "t", "provider_version": "1", "parameters_hash": "params_hash_01"},
            raw_artifact_refs=[{"artifact_id": "art_f", "kind": "frame", "sha256": "b" * 64}],
            payload={"summary": None, "quotes": [{"text": "saw rider", "lang": "en", "model_profile_id": "p", "prompt_version": "1"}], "fields": {}},
            validity={"state": "valid", "reason_code": None},
            semantic_status="succeeded",
            created_at=now,
            supersedes=[],
        )
    )
    evg.add_citation(
        Citation(
            citation_id="cit_1",
            claim_id="clm_1",
            evidence_refs=[{"kind": "observation", "id": "obs_1"}],
            locators=[{"source_id": "v1", "window": win, "frame_refs": [], "roi": roi, "artifact_ref": {"artifact_id": "art_f", "kind": "frame", "sha256": "b" * 64}, "access_state": "accessible"}],
            content_support="supported",
            verification_ids=["ver_1"],
        )
    )
    evg.verifications.append({
        "verification_id": "ver_1",
        "claim_id": "clm_1",
        "revision": 1,
        "as_of": now.isoformat(),
        "formal": ver_layer,
        "content": ver_layer,
        "reasoning": ver_layer,
        "independent": {**ver_layer, "execution_status": "not_performed", "verdict": None, "reads": [], "checked_at": None},
        "aspects": [],
    })
    evg.add_claim(
        Claim(
            claim_id="clm_1",
            claim_key="clk_mt_1",
            revision=1,
            supersedes=[],
            as_of=now,
            recorded_at=now,
            statement={"zh": "发现外卖骑手", "en": "Rider spotted"},
            claim_type="temporal_localization",
            status="suspected",
            lifecycle_state="active",
            scope={"source_ids": ["v1"], "windows": [win], "rois": [roi]},
            question_ids=["q_turn_1"],
            evidence_ids=["obs_1"],
            citation_ids=["cit_1"],
            evidence_policy=ClaimPolicy(
                claim_type="temporal_localization",
                policy_ref="policy/temporal@1",
                measurement_requirement="not_applicable",
                measurement_not_applicable_reason=Reason(
                    code="measurement_not_needed",
                    text=LocalizedText(zh="免测", en="n/a"),
                    evidence_ids=(),
                ).model_dump(mode="python"),
                negative_assessment_ref=None,
                triplet_required=False,
            ),
            verification_ids=["ver_1"],
            alternative_hypothesis_ids=(),
            conflicts=[],
            body_eligible=True,
            correction=None,
        )
    )
    decision = StopPolicy().evaluate(
        question_graph=ws.question_graph,
        evidence_graph=evg,
        hypothesis_set=ws.hypothesis_set,
        delivery_state=ws.delivery_state,
        budget_ledger=snap,
    )
    reason_codes = {r.code for r in decision.reasons}
    assert "budget_balance_unknown" not in reason_codes
    assert decision.status != "unknown"
    assert decision.continue_investigation is True
