"""054 T025 (US5): TDD tests for 30-60+ minute video scaling: long_30m bucket & unified
wall budget, stratified late-burst L0 discovery, sequential contact-sheet decode,
short-clip prompt gating + strict coarse_filtered_ok, and single-loop scan_video_segments
(FR-018..FR-022).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, core, effort, eyes
from panoptes.agent.harness.specs import ROLE_TOOLS, TOOL_SPECS
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.invocation import PlanRequest, ToolDescriptor, ToolInvocationWrapper
from panoptes.agent.session.runtime import _long_clip_completion_gap
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def _make_scope(
    *,
    db: Database,
    var_dir: Path,
    video_row: dict[str, Any],
    user_text: str = "请分析这段长视频里的异常事件",
    effort_level: str = "high",
) -> agent_runtime._Scope:
    settings = SimpleNamespace(
        var_dir=str(var_dir),
        agent_evidence_frames=12,
        agent_evidence_frames_max=48,
        agent_max_turn_timeout_s=1800.0,
        agent_tool_allow_web=False,
    )
    prof = effort.project_effort_profile(effort_level, float(video_row.get("duration_s") or 0.0))
    return agent_runtime._Scope(
        db=db,
        settings=settings,
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={
            "video_id": video_row["id"],
            "video_ids": [video_row["id"]],
            "video_duration_s": float(video_row.get("duration_s") or 0.0),
        },
        conversation_id="conv_us5",
        box=None,
        user_text=user_text,
        effort=effort_level,
        effort_profile=prof,
    )


def _synth_mp4(path: Path, *, duration_s: float = 12.0, fps: float = 10.0, w: int = 320, h: int = 180) -> None:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    assert writer.isOpened()
    total = int(round(duration_s * fps))
    try:
        for i in range(total):
            img = np.full((h, w, 3), 24, dtype=np.uint8)
            x = int((i / max(1, total - 1)) * (w - 48))
            cv2.rectangle(img, (x, 40), (x + 44, 120), (40, 200, 240), -1)
            cv2.putText(img, f"{i:03d}", (16, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
            writer.write(img)
    finally:
        writer.release()


def test_effort_long_30m_bucket_and_unified_wall_budget() -> None:
    """FR-018 (D8a): >=1800s enters long_30m with max_parallel_windows=6 and single wall budget formula."""
    assert effort.duration_bucket_for(1799.0) == "long"
    assert effort.duration_bucket_for(1800.0) == "long_30m"
    assert effort.duration_bucket_for(3600.0) == "long_30m"

    prof_1800 = effort.project_effort_profile("high", 1800.0)
    assert prof_1800.duration_bucket == "long_30m"
    assert prof_1800.max_parallel_windows == 6
    assert prof_1800.max_wall_s >= 900.0

    schema = json.loads(Path("specs/049-adaptive-investigation-effort/contracts/effort-profile.schema.json").read_text("utf-8"))
    assert "long_30m" in schema["definitions"]["EffortProfile"]["properties"]["duration_bucket"]["enum"]

    assert hasattr(effort, "compute_video_wall_budget_s")
    settings = SimpleNamespace(agent_max_turn_timeout_s=3600.0)
    contract = core._session_contract(
        investigation_id="inv_30m",
        tenant_id="t1",
        user_id="u1",
        text="分析这段30分钟视频",
        lang="zh",
        profile_id="prof_1",
        context={"effort": "high"},
        videos=[{"id": "v1", "duration_s": 1800.0}],
        settings=settings,
    )
    expected_wall = effort.compute_video_wall_budget_s(
        prof_1800, video_duration_s=1800.0, settings=settings,
    )
    contract_wall = float(contract.budget_limits.wall_s)
    assert abs(contract_wall - expected_wall) < 1e-6


def test_stratified_l0_detects_late_sparse_burst_in_30m_signal() -> None:
    """FR-019 (D8b): Stratified local threshold & per-stratum quota catches late t=1450s burst despite noisy 0-300s."""
    samples: list[dict[str, Any]] = []
    # 1800 samples at 1 Hz: 10 distinct high spikes (0.35-0.45) in 0..400s separated by quiet 25s gaps,
    # pushing global Top-8 full; plus moderate sparse burst (0.14) in late quiet stratum at 1450..1465s.
    spike_centers = [20, 60, 100, 140, 180, 220, 260, 300, 340, 380]
    for sec in range(0, 1800):
        in_early_spike = any(abs(sec - c) <= 2 for c in spike_centers)
        in_late_burst = 1450 <= sec <= 1465
        if in_early_spike:
            score = 0.42
        elif in_late_burst:
            score = 0.14
        else:
            score = 0.002
        samples.append({
            "t": float(sec),
            "score": score,
            "raw_motion": score,
            "accel": 0.12 if (in_early_spike or in_late_burst) else 0.0,
            "cut_jump": 0.0,
            "chroma_surge": 0.0,
            "cam_shift_px": 0.0,
            "cell_scores": {(1, 2): score},
        })

    candidates, _static = eyes._cluster_l0_candidates(  # noqa: SLF001
        samples, t0=0.0, t1=1800.0, top_k=8,
    )
    assert any(
        1445.0 <= float(cw["peak_t"]) <= 1470.0 and (float(cw["t_end"]) - float(cw["t_start"])) <= 60.0
        for cw in candidates
    ), f"Expected localized late 1450-1465s burst in stratified L0 candidates, got {[(c['t_start'], c['t_end'], c['peak_t'], c['peak_score']) for c in candidates]}"


def test_contact_sheet_sequential_decode_matches_timestamps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FR-020 (D8c): _build_contact_sheets uses sequential grab/retrieve on contiguous passes & preserves timestamps/size."""
    vid = tmp_path / "seq_12s.mp4"
    _synth_mp4(vid, duration_s=12.0, fps=10.0, w=320, h=180)

    set_calls: list[tuple[int, float]] = []
    real_vc = cv2.VideoCapture

    class _CountingCapture:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._inner = real_vc(*args, **kwargs)

        def set(self, prop_id: int, value: float) -> bool:
            set_calls.append((int(prop_id), float(value)))
            return self._inner.set(prop_id, value)

        def __getattr__(self, name: str) -> Any:
            return getattr(self._inner, name)

    monkeypatch.setattr(eyes.cv2, "VideoCapture", _CountingCapture)
    sheets_b64, stamps, pbytes = eyes._build_contact_sheets(  # noqa: SLF001
        vid, t0=0.0, t1=12.0, src_w=320, src_h=180, src_fps=10.0, n_sheets=3,
    )
    assert len(sheets_b64) == 3
    assert len(stamps) == 12
    assert stamps == sorted(stamps)
    assert stamps[0] <= 0.1 and stamps[-1] >= 11.5
    assert 0 < pbytes <= eyes._MAX_SAFE_PAYLOAD_BYTES  # noqa: SLF001
    # Decode first contact sheet and confirm 2x2 dimensions
    raw = base64.b64decode(sheets_b64[0])
    arr = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert arr is not None and arr.shape[1] == 640 and arr.shape[0] >= 360
    # Dense contiguous 12-frame pass over 120 frames (avg step ~10 <= 30) must use <=1 initial seek, NOT 12 per-frame random seeks
    pos_seeks = [c for c in set_calls if c[0] == int(cv2.CAP_PROP_POS_FRAMES)]
    assert len(pos_seeks) <= 1, f"Expected <=1 sequential POS_FRAMES seek, got {len(pos_seeks)}: {pos_seeks}"


def test_long_clip_prompt_no_contradiction_and_completion_gate_strict(tmp_path: Path) -> None:
    """FR-021 (D8d): >120s prompt drops short 5-6x12-16s rule; 30m sparse coarse scan + local 60s fine check returns gap."""
    db = Database(tmp_path / "gate_054.db")
    scope_long = _make_scope(
        db=db,
        var_dir=tmp_path,
        video_row={"id": "v_long", "duration_s": 1800.0, "rel_path": "v_long.mp4"},
    )
    prompt_long_zh = agent_runtime._system_prompt(scope_long, "zh", [], eyes_available=True)  # noqa: SLF001
    prompt_long_en = agent_runtime._system_prompt(scope_long, "en", [], eyes_available=True)  # noqa: SLF001
    assert "5–6 个不重叠的连续" not in prompt_long_zh
    assert "12–16s" not in prompt_long_zh
    assert "5–6 non-overlapping contiguous" not in prompt_long_en

    scope_short = _make_scope(
        db=db,
        var_dir=tmp_path,
        video_row={"id": "v_short", "duration_s": 82.5, "rel_path": "v_short.mp4"},
    )
    prompt_short_zh = agent_runtime._system_prompt(scope_short, "zh", [], eyes_available=True)  # noqa: SLF001
    assert "5–6 个不重叠的连续" in prompt_short_zh

    # Build sparse coarse scan (max_gap_s=25.0s across 0..1800s) + ONE 60s local fine block [100..160s] touching 4 clustered peaks
    sparse_ts = [{"t": float(k * 25)} for k in range(72)]
    fine_ts = [{"t": 100.0 + k * 0.5} for k in range(120)]
    ws = SimpleNamespace(
        coverage_cube={
            "duration_s": 1800.0,
            "partitions": {
                "sampled": [{"t_start": 0.0, "t_end": 1800.0, "max_gap_s": 25.0}],
                "inspected": [{"t_start": 100.0, "t_end": 160.0, "max_gap_s": 0.5}],
            },
            "records": [
                {
                    "coverage_id": "cov_sparse_1",
                    "record_status": "committed",
                    "semantic_status": "succeeded",
                    "partition": "sampled",
                    "window": {"t_start": 0.0, "t_end": 1800.0},
                    "timestamps": sparse_ts,
                    "supersedes": [],
                },
                {
                    "coverage_id": "cov_fine_local",
                    "record_status": "committed",
                    "semantic_status": "succeeded",
                    "partition": "inspected",
                    "window": {"t_start": 100.0, "t_end": 160.0},
                    "timestamps": fine_ts,
                    "supersedes": [],
                },
            ],
        }
    )
    l0_candidates = [
        {"t_start": 105.0, "t_end": 115.0},
        {"t_start": 120.0, "t_end": 130.0},
        {"t_start": 135.0, "t_end": 145.0},
        {"t_start": 148.0, "t_end": 158.0},
        {"t_start": 500.0, "t_end": 515.0},
        {"t_start": 920.0, "t_end": 935.0},
        {"t_start": 1300.0, "t_end": 1315.0},
        {"t_start": 1650.0, "t_end": 1665.0},
    ]
    prof = effort.project_effort_profile("high", 1800.0)
    gap = _long_clip_completion_gap(
        ws, 1800.0, effort_profile=prof, l0_candidates=l0_candidates,
    )
    assert gap is not None, "Expected sparse 25s coarse + single 60s local block NOT to satisfy 30m completion gate"
    assert gap["code"] == "l0_candidates_uninspected"


def test_scan_video_segments_tool_registered_and_audited_in_single_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """FR-022 (D8e): scan_video_segments declared read-only, runs inside single loop with 041/BudgetLedger & intact dispatch."""
    assert "scan_video_segments" in TOOL_SPECS
    spec = TOOL_SPECS["scan_video_segments"]
    assert spec.write is False
    assert "scan_video_segments" in ROLE_TOOLS["assistant"]

    vid = tmp_path / "segments_18s.mp4"
    _synth_mp4(vid, duration_s=18.0, fps=8.0, w=320, h=180)

    db = Database(tmp_path / "seg_tool_054.db")
    monkeypatch.setattr(
        agent_runtime.repo,
        "get_video",
        lambda _db, _tid, vid_id, _uid=None: {
            "id": vid_id,
            "tenant_id": "t1",
            "user_id": "u1",
            "rel_path": "segments_18s.mp4",
            "duration_s": 18.0,
        },
    )

    vision_calls: list[dict[str, Any]] = []

    def _fake_vision(b64_list: list[str], prompt: str, **_kw: Any) -> SimpleNamespace:
        vision_calls.append({"n": len(b64_list), "prompt": prompt[:60]})
        return SimpleNamespace(
            ok=True,
            text="Segment shows moving bright target across frame.",
            model="fast-v",
            input_tokens=120,
            output_tokens=40,
            latency_s=0.05,
        )

    monkeypatch.setattr(eyes, "vision_caller", lambda *_a, **_kw: _fake_vision, raising=False)

    ledger = BudgetLedger(
        "inv_seg_054",
        budget_ledger_id="bl_seg_054",
        limits={"model_calls": 40, "wall_s": 300.0, "input_tokens": None, "output_tokens": None},
    )
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_seg_054",
        run_id="run_seg_054",
        turn_id="turn_seg_054",
        investigation_id="inv_seg_054",
        tools=(
            ToolDescriptor(
                capability_id="scan_video_segments",
                capability_version="1.0.0",
                provider_id="builtin",
                provider_version="1.0.0",
                input_schema={"type": "object"},
                permission="read",
                engine="openjiuwen",
            ),
        ),
        config_hash="cfg_seg",
        ledger=ledger,
    )
    scope = _make_scope(
        db=db,
        var_dir=tmp_path,
        video_row={"id": "v_seg", "duration_s": 18.0, "rel_path": "segments_18s.mp4"},
        user_text="分段扫描整段视频并列出各时段摘要",
    )
    resolved = SimpleNamespace(configured=True, vision=True, api_key="k", fast_model="fast-v", base_url="http://127.0.0.1:9", source="test")
    tools = agent_runtime._make_tools(scope, "run_seg_054", resolved=resolved, model="fast-v")  # noqa: SLF001
    assert "scan_video_segments" in tools

    planned = wrapper.plan(
        PlanRequest(
            working_set_revision=1,
            question_id="q_turn_1",
            capability_id="scan_video_segments",
            arguments={"query": "找出移动目标", "segment_s": 6.0},
            why={"zh": "分段扫描视频地图", "en": "Scan video into segment summaries"},
            expected_evidence_gain={"zh": "全片分段摘要地图", "en": "Segment map"},
            gap_kind="time",
            estimated_usage={
                "model_calls": 3, "input_tokens": None, "output_tokens": None,
                "cpu_s": 0.2, "wall_s": 5.0, "decoded_frames": 9, "storage_bytes": 0,
                "unknown_dimensions": ["input_tokens", "output_tokens"],
            },
            estimated_budget_left={
                "model_calls": 37, "input_tokens": None, "output_tokens": None,
                "cpu_s": None, "wall_s": 295.0, "decoded_frames": None, "storage_bytes": None,
                "unknown_dimensions": ["input_tokens", "output_tokens", "cpu_s", "decoded_frames", "storage_bytes"],
            },
            coverage_intent={
                "question_id": "q_turn_1",
                "partition": "sampled",
                "window": {"t_start": 0.0, "t_end": 18.0, "timebase_id": "tb_v1", "timebase_version": "1"},
                "roi": {
                    "kind": "full_frame", "coordinate_space": "not_applicable",
                    "bbox": None, "polygon": None, "frame_width": None, "frame_height": None,
                    "srid": None, "target_entity_ids": [], "target_tracklet_ids": [],
                },
                "modality": "visual",
                "max_gap_target_s": 6.0,
                "semantic_required": True,
                "measurement_required": False,
            },
            idempotency_key="seg_054_k1",
        )
    )
    raw_out = asyncio.run(
        tools["scan_video_segments"].invoke({"query": "找出移动目标", "segment_s": 6.0, "max_segments": 4})
    )
    parsed = json.loads(raw_out)
    assert len(parsed.get("segments") or []) >= 3
    assert parsed["segments"] == sorted(parsed["segments"], key=lambda s: float(s["t_start"]))

    # Record finished invocation into 041 Trace + BudgetLedger
    wrapper.execute(
        planned["invocation_id"],
        current_working_set_revision=1,
        precomputed_handler_result={
            "result": parsed,
            "cost_entries": [
                {
                    "entry_id": "cost_seg_054_1",
                    "kind": "tool",
                    "capability_id": "scan_video_segments",
                    "model_profile_id": None,
                    "prompt_version": None,
                    "usage": {
                        "model_calls": len(vision_calls),
                        "input_tokens": None,
                        "output_tokens": None,
                        "cpu_s": 0.1,
                        "wall_s": 0.2,
                        "decoded_frames": 9,
                        "storage_bytes": 0,
                        "unknown_dimensions": ["input_tokens", "output_tokens"],
                    },
                }
            ],
        },
    )
    events = wrapper._events()
    fin = next((e for e in events if e.get("event_type") == "finished" and e.get("invocation_id") == planned["invocation_id"]), None)
    assert fin is not None
    ledger.consume_trace_event(fin)
    snap = ledger.snapshot()
    assert any(e["capability_id"] == "scan_video_segments" for e in snap["entries"])
    assert int(scope.eyes_budget_governor.used("calls")) >= 1
    assert any(c.get("tool") == "scan_video_segments" and c.get("ok") for c in scope.trace)
    assert len(vision_calls) >= 3
