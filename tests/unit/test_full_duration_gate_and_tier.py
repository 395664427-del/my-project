"""049 T018: Full-duration completion gate, bounded parallel read-only execution & density tier precedence."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from panoptes.agent.effort import project_effort_profile
from panoptes.agent.harness import HarnessRuntime
from panoptes.agent.harness.rails.completion_rail import TaskCompletionRail
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.graph_builder import _filter_superseded_coarse_observations
from panoptes.agent.session.invocation import ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import (
    SessionRuntimeAdapter,
    _long_clip_completion_gap,
    _short_clip_uninspected_gaps,
)
from panoptes.agent.session.state import (
    CountSemantics,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.evidence.graph import (
    LocalizedText,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ROI,
    Window,
)
from panoptes.platform.db import Database


def _make_working_set(
    *,
    duration_s: float,
    inspected: tuple[tuple[float, float], ...] = (),
    sampled: tuple[tuple[float, float], ...] = (),
) -> WorkingSet:
    now = datetime.now(UTC)
    inv_id = "inv_test"
    node = QuestionNode(
        question_id="q_root",
        parent_id=None,
        text={"zh": "分析整段视频关键事件", "en": "Analyze key events in the full video"},
        requirement="required",
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description={"zh": "需证据", "en": "Need evidence"},
                evidence_policy_ref="043.claim-policy@1",
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",),
            observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="test", text={"zh": "t", "en": "t"}),
            min_independent_sources=1,
        ),
        status="investigating",
    )
    records = []
    for i, (a, b) in enumerate(inspected):
        records.append({
            "coverage_id": f"cov_ins_{i}",
            "record_status": "committed",
            "semantic_status": "succeeded",
            "partition": "inspected",
            "source_id": "v_001",
            "window": {"t_start": a, "t_end": b},
            "timestamps": [a, (a + b) / 2.0, b],
        })
    for i, (a, b) in enumerate(sampled):
        records.append({
            "coverage_id": f"cov_smp_{i}",
            "record_status": "committed",
            "semantic_status": "succeeded",
            "partition": "sampled",
            "source_id": "v_001",
            "window": {"t_start": a, "t_end": b},
            "timestamps": [a, b],
        })
    return WorkingSet(
        working_set_id="wrk_test_1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_test",
            run_id="run_test",
            last_event_id="evt_0",
            last_seq=1,
        ),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_test", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_test",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            root_question_ids=("q_root",),
            questions=(node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_test",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="active",
            count_semantics=CountSemantics(
                detection_count=None,
                unique_tracklet_count=None,
                candidate_entity_count=None,
                dedupe_policy="tracklets_not_entities.v1",
                fragmentation_policy="breaks_not_merged.v1",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_test",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="open",
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_test", revision=1),
        coverage_cube={
            "coverage_cube_id": "cc_test",
            "investigation_id": inv_id,
            "revision": 1,
            "duration_s": duration_s,
            "records": records,
            "partitions": {
                "inspected": [
                    {"source_id": "v_001", "t_start": a, "t_end": b, "modality": "visual"}
                    for a, b in inspected
                ],
                "sampled": [
                    {"source_id": "v_001", "t_start": a, "t_end": b, "modality": "visual"}
                    for a, b in sampled
                ],
                "unknown": [],
                "failed": [],
            },
        },
        budget_ledger={"revision": 1, "status": "ok", "stopped_by_budget": False},
        delivery_state={
            "delivery_state_id": "ds_test",
            "investigation_id": inv_id,
            "revision": 1,
            "as_of": now,
            "contract_revision": 1,
            "items": [],
            "status": "pending",
        },
        source_joint_state={},
        fingerprints=(
            Fingerprint(
                source_id="v_001",
                content_hash="a" * 64,
                timebase_version="v1",
                index_version="idx",
                criteria_version="crit",
                model_profile_id="prof",
                tool_versions={"scan": "1"},
                prompt_version="p1",
            ),
        ),
        status="current",
    )


def test_short_clip_uninspected_gaps_scales_by_effort() -> None:
    ws_partial = _make_working_set(duration_s=20.0, inspected=((0.0, 12.0),))
    gaps_high = _short_clip_uninspected_gaps(ws_partial, 20.0, min_coverage_ratio=0.85)
    assert len(gaps_high) == 1
    assert gaps_high[0] == (12.0, 20.0)

    ws_full = _make_working_set(duration_s=20.0, inspected=((0.0, 10.0), (8.0, 20.0)))
    assert _short_clip_uninspected_gaps(ws_full, 20.0, min_coverage_ratio=0.85) == []


def test_long_clip_completion_gate_checks_discovery_peaks_and_zoom() -> None:
    prof_high = project_effort_profile("high", 900.0)

    # 1. Zero L0 discovery and zero L1 scan on 900s video -> blocked
    ws_empty = _make_working_set(duration_s=900.0)
    gap = _long_clip_completion_gap(
        ws_empty,
        900.0,
        effort_profile=prof_high,
        l0_candidates=[],
        ambiguity_hints=[],
        zoom_calls=0,
    )
    assert gap is not None
    assert gap["code"] == "long_video_discovery_incomplete"

    # 2. L0 found 6 peaks, only 1 inspected -> blocked with concrete uninspected windows + hotspot_roi
    l0 = [
        {"t_start": 60.0, "t_end": 84.0, "peak_t": 72.0, "hotspot_roi": {"bbox": [0.2, 0.3, 0.6, 0.7]}},
        {"t_start": 180.0, "t_end": 204.0, "peak_t": 192.0, "hotspot_roi": {"bbox": [0.1, 0.2, 0.5, 0.6]}},
        {"t_start": 320.0, "t_end": 344.0, "peak_t": 332.0},
        {"t_start": 480.0, "t_end": 504.0, "peak_t": 492.0},
        {"t_start": 640.0, "t_end": 664.0, "peak_t": 652.0},
        {"t_start": 820.0, "t_end": 844.0, "peak_t": 832.0},
    ]
    ws_one_peak = _make_working_set(duration_s=900.0, inspected=((60.0, 84.0),))
    gap2 = _long_clip_completion_gap(
        ws_one_peak,
        900.0,
        effort_profile=prof_high,
        l0_candidates=l0,
        ambiguity_hints=[],
        zoom_calls=0,
    )
    assert gap2 is not None
    assert gap2["code"] == "l0_candidates_uninspected"
    assert "180–204s" in gap2["text_zh"]
    assert "热点ROI" in gap2["text_zh"]

    # Steering message from TaskCompletionRail includes concrete gap text
    rail = TaskCompletionRail(
        working_set_provider=lambda: ws_one_peak,
        lang="zh",
        max_steering_interceptions=3,
    )
    msg = rail.format_steering_message({"blocking_reasons": [gap2]})
    assert "180–204s" in msg

    # 3. Enough peaks inspected (5/6 >= 70%), but ambiguity hints exist and zoom_calls == 0 -> blocked
    ws_five_peaks = _make_working_set(
        duration_s=900.0,
        inspected=((60.0, 84.0), (180.0, 204.0), (320.0, 344.0), (480.0, 504.0), (640.0, 664.0)),
    )
    gap3 = _long_clip_completion_gap(
        ws_five_peaks,
        900.0,
        effort_profile=prof_high,
        l0_candidates=l0,
        ambiguity_hints=["180–204s: 远处手部动作过小看不清"],
        zoom_calls=0,
    )
    assert gap3 is not None
    assert gap3["code"] == "ambiguity_needs_zoom"

    # 4. Once zoom is called, gate passes cleanly
    gap4 = _long_clip_completion_gap(
        ws_five_peaks,
        900.0,
        effort_profile=prof_high,
        l0_candidates=l0,
        ambiguity_hints=["180–204s: 远处手部动作过小看不清"],
        zoom_calls=1,
    )
    assert gap4 is None


def test_evidence_density_precedence_filters_superseded_coarse_scans() -> None:
    def _obs(
        obs_id: str,
        tool: str,
        t0: float,
        t1: float,
        text: str,
        *,
        n_frames: int = 2,
    ) -> Observation:
        win = Window(t_start=t0, t_end=t1, timebase_id="tb_v1", timebase_version="v1")
        step = max(0.01, (t1 - t0) / max(1, n_frames))
        ts = tuple(
            {"t": round(t0 + i * step, 3), "observation_id": obs_id, "source_frame": None}
            for i in range(max(1, n_frames))
        )
        return Observation(
            observation_id=obs_id,
            investigation_id="inv_test",
            tenant_id="t1",
            user_id="u1",
            observation_type="visual",
            tool_invocation_id=f"call_{obs_id}",
            source_id="v_001",
            content_hash="a" * 64,
            timebase_id=win.timebase_id,
            window=win,
            timestamps=ts,
            roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
            modality="visual",
            method=MethodRef(
                capability_id="inspect_video_window",
                capability_version="1.0.0",
                provider_id="eyes",
                provider_version="1.0.0",
                parameters_hash="b" * 64,
            ),
            payload=ObservationPayload(
                summary={"code": "visual", "text": {"zh": text, "en": text}},
                fields={"tool": tool, "observation": text},
            ),
            validity=ObservationValidity(state="valid"),
            semantic_status="succeeded",
            created_at=datetime.now(UTC),
        )

    coarse_overlapped = _obs("obs_coarse_1", "scan", 0.0, 30.0, "粗扫未见明显异常", n_frames=6)
    dense_overlap = _obs("obs_dense_1", "dense_frames", 10.0, 22.0, "14.5s 人员进入并触碰设备", n_frames=16)
    coarse_disjoint = _obs("obs_coarse_2", "scan", 60.0, 90.0, "60-90s 画面静止", n_frames=6)

    effective = _filter_superseded_coarse_observations([
        coarse_overlapped,
        dense_overlap,
        coarse_disjoint,
    ])
    ids = [o.observation_id for o in effective]
    assert "obs_dense_1" in ids
    assert "obs_coarse_2" in ids
    assert "obs_coarse_1" not in ids


def test_bounded_parallel_readonly_tools_run_concurrently_and_commit_serially(tmp_path: Path) -> None:
    """Four 0.09s read-only tool calls run in parallel under _state_lock without losing state."""
    db = Database(tmp_path / "parallel_test.db")
    ws = _make_working_set(duration_s=120.0)
    active = 0
    peak_active = 0
    active_lock = threading.Lock()

    def _slow_handler(params: dict[str, Any]) -> dict[str, Any]:
        nonlocal active, peak_active
        with active_lock:
            active += 1
            peak_active = max(peak_active, active)
        time.sleep(0.22)
        with active_lock:
            active -= 1
        s = float(params.get("start_s", 0.0))
        e = float(params.get("end_s", 10.0))
        return {
            "result": {
                "tool": "dense_frames",
                "window": [s, e],
                "observation": f"Window {s}-{e}s inspected",
                "frame_count": 8,
            },
        }

    desc = ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="test_eyes",
        provider_version="1.0.0",
        permission="read",
        input_schema={
            "type": "object",
            "properties": {
                "start_s": {"type": "number"},
                "end_s": {"type": "number"},
            },
        },
        handler=_slow_handler,
    )
    ledger = BudgetLedger(
        "inv_test",
        budget_ledger_id="bl_par_1",
        limits={
            "model_calls": 20,
            "input_tokens": 200000,
            "output_tokens": 50000,
            "cpu_s": 300,
            "wall_s": 300,
            "decoded_frames": 500,
            "storage_bytes": 10_000_000,
        },
    )
    invocations = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_test",
        run_id="run_test",
        turn_id="turn_1",
        investigation_id="inv_test",
        tools=(desc,),
        ledger=ledger,
        config_hash="cfg_par",
    )
    harness = HarnessRuntime(
        SimpleNamespace(agent_runtime="openjiuwen", agent_concurrency=4, agent_verify_ssl=False)
    )
    adapter = SessionRuntimeAdapter(
        harness,
        invocations=invocations,
        working_set=ws,
        video_duration_s=120.0,
        effort="high",
    )
    harness_tool = adapter._make_harness_tool(desc)

    async def _run_batch() -> list[dict[str, Any]]:
        tasks = [
            harness_tool.invoke({
                "question_id": "q_root",
                "arguments": {"start_s": float(i * 20), "end_s": float(i * 20 + 15)},
            })
            for i in range(4)
        ]
        raw_list = await asyncio.gather(*tasks)
        return [json.loads(item) if isinstance(item, str) else item for item in raw_list]

    t0 = time.monotonic()
    results = asyncio.run(_run_batch())
    elapsed = time.monotonic() - t0

    assert len(results) == 4
    assert all(r.get("execution_status") in {"succeeded", "completed"} for r in results), results
    assert peak_active >= 2, f"Expected concurrent execution, got peak_active={peak_active}"
    # 4 * 0.22s = 0.88s sequential; parallel should finish well under 0.65s
    assert elapsed < 0.65, f"Expected parallel speedup, elapsed={elapsed:.3f}s"
    assert adapter._tool_counter == 4
    assert len(adapter._progress_assessments) == 4


def test_partial_wrapup_never_drops_collected_observations_on_timeout(tmp_path: Path) -> None:
    """When ReAct times out with empty text after collecting observations, wrap-up preserves them honestly."""
    db = Database(tmp_path / "wrapup_test.db")
    ws = _make_working_set(duration_s=900.0, inspected=((60.0, 84.0), (860.0, 884.0)))
    ledger = BudgetLedger(
        "inv_test",
        budget_ledger_id="bl_wrap_1",
        limits={
            "model_calls": 20, "input_tokens": 200000, "output_tokens": 50000,
            "cpu_s": 300, "wall_s": 600, "decoded_frames": 500, "storage_bytes": 10_000_000,
        },
    )
    invocations = ToolInvocationWrapper(
        db, tenant_id="t1", user_id="u1", trace_id="trc_w", run_id="run_w",
        turn_id="turn_w", investigation_id="inv_test", tools=(), ledger=ledger, config_hash="cfg_w",
    )
    harness = HarnessRuntime(
        SimpleNamespace(agent_runtime="openjiuwen", agent_concurrency=1, agent_verify_ssl=False)
    )
    adapter = SessionRuntimeAdapter(
        harness, invocations=invocations, working_set=ws, video_duration_s=900.0, effort="high",
    )

    # 0 observations -> returns empty (honest: never fabricates)
    assert adapter._synthesize_partial_wrapup(
        query="分析车流", reason="timeout", model="", resolved=None, lang="zh",
    ) == ""

    # Populate C0 observations -> deterministic fallback preserves sorted timestamped findings
    adapter._c0_observations["obs_late"] = {
        "observation_id": "obs_late",
        "tool": "dense_frames",
        "window": {"t_start": 860.0, "t_end": 884.0},
        "observation": "南进口直行三车道积压 9 辆静止车辆，绿灯末期未清空。",
    }
    adapter._c0_observations["obs_early"] = {
        "observation_id": "obs_early",
        "tool": "dense_frames",
        "window": {"t_start": 60.0, "t_end": 84.0},
        "observation": "78s 前后红灯启亮，南进口开始排队等待。",
    }
    text = adapter._synthesize_partial_wrapup(
        query="分析车流", reason="timeout", model="", resolved=None, lang="zh",
    )
    assert "timeout" in text
    assert "60.0–84.0s" in text
    assert "860.0–884.0s" in text
    assert "南进口直行三车道积压 9 辆" in text
    assert text.index("60.0–84.0s") < text.index("860.0–884.0s")


def test_parallel_tool_failure_never_executes_handler_twice(tmp_path: Path) -> None:
    """Regression: if Phase A raises ToolExecutionError, Phase B commits ONCE without re-invoking."""
    from panoptes.agent.session.invocation import ExecutionOutcome, ToolExecutionError

    db = Database(tmp_path / "par_fail_once.db")
    ws = _make_working_set(duration_s=120.0)
    call_count = 0

    def _failing_handler(params: dict[str, Any]) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        raise ToolExecutionError(
            "tool_execution_failed",
            outcome=ExecutionOutcome(result={"error": "tool_execution_failed", "reason": "ValueError"}),
        )

    desc = ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="test_eyes",
        provider_version="1.0.0",
        permission="read",
        input_schema={"type": "object", "properties": {"start_s": {"type": "number"}, "end_s": {"type": "number"}}},
        handler=_failing_handler,
    )
    ledger = BudgetLedger(
        "inv_test",
        budget_ledger_id="bl_par_fail",
        limits={"model_calls": 10, "input_tokens": 50000, "output_tokens": 10000, "cpu_s": 60, "wall_s": 60, "decoded_frames": 200, "storage_bytes": 1_000_000},
    )
    invocations = ToolInvocationWrapper(
        db, tenant_id="t1", user_id="u1", trace_id="trc_test", run_id="run_test", turn_id="turn_1",
        investigation_id="inv_test", tools=(desc,), ledger=ledger, config_hash="cfg_pf",
    )
    harness = HarnessRuntime(SimpleNamespace(agent_runtime="openjiuwen", agent_concurrency=4, agent_verify_ssl=False))
    adapter = SessionRuntimeAdapter(harness, invocations=invocations, working_set=ws, video_duration_s=120.0, effort="high")
    harness_tool = adapter._make_harness_tool(desc)

    raw = asyncio.run(harness_tool.invoke({"question_id": "q_root", "arguments": {"start_s": 0.0, "end_s": 10.0}}))
    parsed = json.loads(raw)
    assert parsed["execution_status"] == "failed"
    assert call_count == 1


