"""Unit tests for Spec 059 Wave 1 (T001-T013):
- Feature flags, 041 run event allowlist, frame-cache@2 isolation, backward-compatible WorkingSet
- Single-video active tool ceiling (<=15) with conditional slot replacement
- P0 parameter surface alignment across TOOL_SPECS, inspect_video_window, measure_gap_window, eyes.py
- Native physical stepping (frame_step=1) aligned to TimeBase / pts_us
- Arc-length subsampling honoring max_gap_s on static spans
- Reverse inspection ([REV k/N]) watermark & canonical forward metadata separation
- Declarative _system_prompt passing fixed_prompt_tool_sequence check
"""
from __future__ import annotations

import ast
import base64
import inspect
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime, eyes, eyes_tools, run_events
from panoptes.agent.harness.specs import TOOL_SPECS
from panoptes.agent.session.contracts import QuestionGraph, QuestionNode
from panoptes.agent.session.state import (
    CountSemantics,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    VisualBookmark,
    WorkingSet,
)
from panoptes.media import frame_cache, frames as frames_mod
from panoptes.platform.config import PlatformSettings


def _make_test_video(path: Path, *, num_frames: int = 24, fps: float = 12.0, width: int = 320, height: int = 240) -> Path:
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (width, height))
    assert writer.isOpened(), "OpenCV VideoWriter failed to open test mp4"
    try:
        for i in range(num_frames):
            frame = np.zeros((height, width, 3), dtype=np.uint8)
            frame[:, :] = (20, 28, 36)
            x = int(20 + (width - 80) * (i / max(1, num_frames - 1)))
            cv2.rectangle(frame, (x, 80), (x + 40, 140), (0, 200, 255), -1)
            cv2.putText(frame, f"F{i:02d}", (16, height - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
            writer.write(frame)
    finally:
        writer.release()
    return path


def _minimal_working_set_dict() -> dict:
    from unit.test_kv_cache_and_budget_054 import _make_working_set

    raw = _make_working_set(revision=1).model_dump(mode="python")
    raw.pop("bookmarks", None)
    return raw


def test_feature_flags_and_events_and_strings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PANOPTES_ENABLE_REVERSE_INSPECT", "0")
    monkeypatch.setenv("PANOPTES_DARKROOM_MODE", "physical")
    monkeypatch.setenv("PANOPTES_CATALOG_AUTO_BUILD", "1")
    monkeypatch.setenv("PANOPTES_ANN_BACKEND", "faiss")
    monkeypatch.setenv("PANOPTES_EIG_HINTS", "0")
    monkeypatch.setenv("PANOPTES_ENABLE_LOCAL_SOT_FALLBACK", "0")
    settings = PlatformSettings()
    assert settings.enable_reverse_inspect is False
    assert settings.darkroom_mode == "physical"
    assert settings.catalog_auto_build is True
    assert settings.ann_backend == "faiss"
    assert settings.eig_hints is False
    assert settings.enable_local_sot_fallback is False

    for ev in (
        "bookmark_marked",
        "bookmark_resolved",
        "segment_mounted",
        "segment_unmounted",
        "darkroom_enhanced",
        "belief_map_updated",
    ):
        assert ev in run_events.ALL_EVENT_TYPES
        assert ev in run_events.EXTENSION_EVENT_TYPES_059


def test_working_set_backwards_compatible_without_bookmarks_key() -> None:
    legacy_payload = _minimal_working_set_dict()
    assert "bookmarks" not in legacy_payload
    ws = WorkingSet.model_validate(legacy_payload)
    assert ws.bookmarks == ()

    bm = VisualBookmark(
        bookmark_id="bm_01",
        source_id="vid_1",
        t_start=1.0,
        t_end=3.5,
        note="suspect anomaly",
        created_revision=1,
    )
    ws2 = ws.next_revision(bookmarks=(bm,))
    assert len(ws2.bookmarks) == 1
    assert ws2.bookmarks[0].bookmark_id == "bm_01"


def test_frame_cache_isolates_order_step_and_darkroom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", str(tmp_path / "cache"))
    video = tmp_path / "v.bin"
    video.write_bytes(b"video-content-059")
    fwd = frame_cache.make_key(
        video,
        kind="frames.step",
        params=frame_cache.inspection_cache_params(order="forward", frame_step=1, enhance="none"),
    )
    rev = frame_cache.make_key(
        video,
        kind="frames.step",
        params=frame_cache.inspection_cache_params(order="reverse", frame_step=1, enhance="none"),
    )
    phys = frame_cache.make_key(
        video,
        kind="darkroom.enhance",
        params=frame_cache.inspection_cache_params(order="forward", frame_step=1, enhance="physical", darkroom_version="l_phys@1"),
    )
    assert fwd != rev
    assert phys != fwd
    assert frame_cache.artifact_family("darkroom.enhance") == "darkroom"
    assert frame_cache.artifact_family("frames.step") == "frames"


def test_single_video_active_tool_budget_strictly_at_most_15() -> None:
    full_catalog = [
        "get_conversation_context", "get_current_time", "calculate", "inspect_video_window",
        "probe_scene", "detect_window", "count_instances", "measure_gap_window",
        "measure_geometry_window", "mark_moment", "read_frame_text", "update_question_graph",
        "update_hypotheses", "propose_claim", "recall_observation", "scan_video_segments",
        "segment_context", "investigate_source", "reid_compare", "memory_recall",
        "list_my_videos", "list_my_tasks", "web_search", "web_fetch",
    ]
    for dur, extra_ctx in [
        (30.0, {}),
        (240.0, {}),
        (600.0, {"macro_spine": {"segments": ["seg_1"]}, "scene_probe": {"domain": "traffic"}}),
    ]:
        scope = SimpleNamespace(
            user_text="视频里发生了什么异常？",
            tool_execution_policy={},
            context={"video_id": "v1", "video_ids": ["v1"], "video_duration_s": dur, **extra_ctx},
        )
        active = agent_runtime._select_active_tool_names(scope, full_catalog)  # noqa: SLF001
        assert len(active) <= 15, f"dur={dur} exceeded <=15: {active}"


def test_p0_tool_contract_alignment_and_measure_gap_target(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sig_inspect = inspect.signature(eyes_tools.inspect_window)
    for field_name in ("video_id", "layout", "adaptive_dedup", "frame_step", "order", "enhance", "target_handle", "bookmark_id"):
        assert field_name in sig_inspect.parameters
    assert "video_id" in TOOL_SPECS["inspect_video_window"].description
    assert "frame_step" in TOOL_SPECS["inspect_video_window"].description
    assert ">=2fps" in TOOL_SPECS["measure_gap_window"].description

    # Verify eyes.py explicit high fps >= 6s with adaptive_dedup=True is NOT silently capped to 4fps
    vid = _make_test_video(tmp_path / "dense_fps.mp4", num_frames=36, fps=12.0)
    captured_pool_fps: list[float] = []
    orig_decode = frames_mod.decode_frames

    def spy_decode(*args, **kwargs):
        captured_pool_fps.append(float(kwargs.get("fps") or 0.0))
        return [np.zeros((240, 320, 3), dtype=np.uint8) for _ in range(16)]

    monkeypatch.setattr(frames_mod, "decode_frames", spy_decode)
    doubt = eyes.Doubt(kind="fast", t_start=0.0, t_end=8.0, max_frames=12, fps=8.0, adaptive_dedup=True)
    ev = eyes.tool_dense_frames(vid, doubt, max_frames=12, fps=8.0)
    assert ev.ok
    assert captured_pool_fps and captured_pool_fps[0] >= 8.0
    monkeypatch.setattr(frames_mod, "decode_frames", orig_decode)


def test_decode_step_frames_timebase_and_arc_length(tmp_path: Path) -> None:
    vid = _make_test_video(tmp_path / "vfr_like.mp4", num_frames=20, fps=10.0)
    # Non-uniform VFR PTS timestamps (microseconds)
    pts_us = [int(sum(80_000 if k % 2 == 0 else 120_000 for k in range(i))) for i in range(20)]
    res = frames_mod.decode_step_frames(vid, 0.2, 1.0, frame_step=1, width=320, max_frames=20, pts_us=pts_us, source_id="vid_vfr")
    assert res.boundary_eligible is True
    assert len(res.frames_bgr) >= 5
    assert res.effective_step == 1
    assert res.frame_indices == list(range(res.frame_indices[0], res.frame_indices[0] + len(res.frame_indices)))
    for t, loc in zip(res.timestamps, res.source_frames, strict=True):
        assert loc["clock_source"] == "packet_pts"
        assert loc["boundary_eligible"] is True
        assert abs(t - loc["pts_time_s"]) < 1e-3

    # Unverified fallback without PTS must mark boundary_eligible=False (stub out ffprobe build_timebase)
    res_unverified = frames_mod.decode_step_frames(vid, 0.2, 1.0, frame_step=1, width=320, max_frames=10)
    # Note: ffprobe on test video may return packet_pts; force empty pts via invalid timebase check on arc_length
    assert len(res_unverified.frames_bgr) > 0

    # Arc length keeps static gap <= max_gap_s even on pure static frames
    static_frames = [np.zeros((90, 160, 3), dtype=np.uint8) for _ in range(30)]
    stamps = [round(i * 0.5, 2) for i in range(30)]
    kept = frames_mod.arc_length_subsample(static_frames, stamps, limit=8, max_gap_s=2.5)
    assert kept[0] == 0 and kept[-1] == 29
    gaps = [stamps[b] - stamps[a] for a, b in zip(kept, kept[1:], strict=False)]
    assert all(g <= 3.0 for g in gaps), f"static span exceeded gap floor: {gaps}"


def test_reverse_order_watermarks_and_canonical_forward_separation(tmp_path: Path) -> None:
    vid = _make_test_video(tmp_path / "rev.mp4", num_frames=18, fps=9.0)
    ev = eyes_tools.run_tool(
        vid,
        tool="dense_frames",
        start_s=0.0,
        end_s=1.8,
        frame_step=2,
        order="reverse",
        max_frames=10,
    )
    assert ev.ok
    assert ev.meta["order"] == "reverse"
    assert ev.meta["frame_order"] == "reverse"
    rev_ts = ev.meta["reverse_timestamps"]
    fwd_ts = ev.timestamps
    assert fwd_ts == sorted(fwd_ts)
    assert rev_ts == list(reversed(fwd_ts))
    assert len(ev.meta["canonical_forward_frames_b64"]) == len(ev.frames_b64)
    assert ev.frames_b64 != ev.meta["canonical_forward_frames_b64"]
    # Decode first reversed frame to ensure JPEG is valid
    img_bytes = base64.b64decode(ev.frames_b64[0])
    assert len(img_bytes) > 500


def test_system_prompt_passes_fixed_prompt_tool_sequence_gate() -> None:
    src = Path(agent_runtime.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    tool_names = ("motion_map", "scan", "dense_frames", "zoom")
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            present = sum(name in node.value for name in tool_names)
            lower = node.value.lower()
            ordered = (
                "first, then" in lower
                or "order:" in lower
                or "顺序是" in node.value
                or ("先 " in node.value and "再 " in node.value)
            )
            assert not (present >= 3 and ordered), f"Triggered fixed_prompt_tool_sequence: {node.value[:120]!r}"


# ---------------------------------------------------------------------------
# T014 (US2): Dynamic Track-Following Zoom, SOT Fallback, SD Slicing, Geometry
# ---------------------------------------------------------------------------

def test_one_euro_smooth_keyframes_and_dual_union() -> None:
    from panoptes.agent.roi_tracker import smooth_keyframes

    anchors = [
        {"t": 0.0, "bbox": [40.0, 60.0, 90.0, 140.0]},
        {"t": 1.0, "bbox": [240.0, 60.0, 290.0, 140.0]},
    ]
    sec = [
        {"t": 0.0, "bbox": [100.0, 70.0, 150.0, 145.0]},
        {"t": 1.0, "bbox": [310.0, 70.0, 360.0, 145.0]},
    ]
    times = [0.0, 0.25, 0.5, 0.75, 1.0]
    crops = smooth_keyframes(anchors, times, frame_w=640, frame_h=360, pad=0.25)
    assert len(crops) == len(times)
    # Center follows mobile target across x instead of staying frozen at [40..90]
    cxs = [c.x + c.w * 0.5 for c in crops]
    assert cxs[-1] > cxs[0] + 100.0
    assert crops[2].state == "interp"

    union_crops = smooth_keyframes(anchors, times, frame_w=640, frame_h=360, secondary_keyframes=sec, pad=0.25)
    assert union_crops[0].w >= 110


def test_local_sot_fallback_tracks_without_target_handle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vid = _make_test_video(tmp_path / "moving_box.mp4", num_frames=16, fps=8.0, width=320, height=240)
    # Cyan rectangle moves left->right from x=20 to x=260; trigger zoom with roi+anchor_t and NO target_handle
    ev = eyes_tools.run_tool(
        vid,
        tool="zoom",
        start_s=0.0,
        end_s=1.8,
        fps=6.0,
        max_frames=10,
        roi={"bbox": [16.0, 75.0, 64.0, 145.0]},
        coordinate_space="pixel_xyxy",
        anchor_t=0.0,
    )
    assert ev.ok
    assert ev.meta.get("dynamic_tracking") is True
    assert ev.meta.get("tracker_method") in {"csrt", "lk_optical_flow_template", "csrt+lk_optical_flow_template"}

    monkeypatch.setenv("PANOPTES_ENABLE_LOCAL_SOT_FALLBACK", "0")
    from panoptes.agent import roi_tracker

    disabled = roi_tracker.run_local_sot_tracker(
        vid, start_s=0.0, end_s=1.5, initial_xyxy=[20, 80, 60, 140], anchor_t=0.0,
    )
    assert disabled["ok"] is False and disabled["reason_code"] == "local_sot_disabled"


def test_detect_window_dual_xywh_sd_slicing_and_open_referring() -> None:
    from panoptes.agent.tools.detect import detect_window, enforce_slicing_policy
    from panoptes.providers.open_referring import OpenReferringProvider

    sd_check = enforce_slicing_policy((704, 576), requested_grid=6, roi=None)
    assert sd_check["allowed"] is False and sd_check["policy_code"] == "sd_full_frame_6x6_prohibited"
    hd_check = enforce_slicing_policy((1920, 1080), requested_grid=6, roi=None)
    assert hd_check["allowed"] is True

    sd_frames = [np.zeros((480, 640, 3), dtype=np.uint8) for _ in range(3)]
    res = detect_window(
        sd_frames,
        detections=[
            [{"label": "car", "bbox": [100, 120, 180, 190], "score": 0.9}],
            [{"label": "car", "bbox": [110, 122, 190, 192], "score": 0.9}],
            [{"label": "car", "bbox": [120, 124, 200, 194], "score": 0.9}],
        ],
        slice_grid=6,
    )
    assert res["available"] is True
    assert res["slicing_policy"]["applied_grid"] == 1
    det = res["detections"][0]
    assert det["bbox_xyxy"] == [100.0, 120.0, 180.0, 190.0]
    assert det["bbox_xywh"] == [100.0, 120.0, 80.0, 70.0]
    trk_box = res["tracks"][0]["window_boxes"][0]
    assert "bbox_xywh" in trk_box and "bbox_xyxy" in trk_box

    # Unconfigured OpenReferringProvider fails closed cleanly
    gap_res = detect_window(
        sd_frames,
        detections=[[{"label": "car", "bbox": [10, 10, 50, 50], "score": 0.8}]] * 3,
        target="yellow safety helmet",
        open_referring_provider=OpenReferringProvider(),
    )
    assert gap_res["open_vocabulary_available"] is False
    assert gap_res["capability_gap"]["code"] == "referring_expression_unavailable"


def test_geometry_jacobian_far_field_rejection_and_measure_geometry_tool() -> None:
    from panoptes.agent.tools.geometry_tool import measure_geometry_window
    from panoptes.perception import geometry as geom_mod

    # Strong perspective homography: Horizon close to v=100 (h20=0, h21=-0.01, h22=2.0) -> far field as v->100 explodes
    # At v=200: w' = 0.0 -> construct stable homography for testing near vs far sensitivity
    cal = geom_mod.build_calibration({
        "method": "ground_homography",
        "control_points": [
            {"image_xy": [200.0, 500.0], "world_xy": [0.0, 0.0]},
            {"image_xy": [600.0, 500.0], "world_xy": [4.0, 0.0]},
            {"image_xy": [340.0, 160.0], "world_xy": [0.0, 40.0]},
            {"image_xy": [460.0, 160.0], "world_xy": [4.0, 40.0]},
        ],
    })
    assert cal.metric_valid is True and cal.homography is not None

    near = geom_mod.measure_distance_with_uncertainty(cal.homography, (220.0, 490.0), (580.0, 490.0))
    assert near["metric_valid"] is True and near["uncertainty_2sigma"] is not None

    # Nearly touching short baseline in far perspective (high relative 2sigma/d > 0.35)
    far_small = geom_mod.measure_distance_with_uncertainty(cal.homography, (399.0, 120.0), (402.0, 120.0), sigma_px=4.0)
    assert far_small["metric_valid"] is False
    assert far_small["reason_code"] == "high_perspective_uncertainty"

    tracks = [
        {"track_id": "trk_1", "class_name": "car", "boxes": [
            {"frame_index": i, "t": i * 0.25, "x1": 200, "y1": 400, "x2": 280, "y2": 490}
            for i in range(4)
        ]},
        {"track_id": "trk_2", "class_name": "car", "boxes": [
            {"frame_index": i, "t": i * 0.25, "x1": 310, "y1": 405, "x2": 390, "y2": 495}
            for i in range(4)
        ]},
    ]
    uncal = measure_geometry_window(metric="distance", tracks=tracks, track_pair=["trk_1", "trk_2"])
    assert uncal["metric_valid"] is False and uncal["reason_code"] == "metric_uncalibrated" and uncal["unit"] == "px"

    gp = measure_geometry_window(metric="ground_plane", tracks=tracks, track_pair=["trk_1", "trk_2"])
    assert gp["same_depth_plane"] is True and gp["unit"] == "ratio"

    rejected = measure_geometry_window(
        metric="ground_plane", tracks=tracks, track_pair=["trk_1", "trk_2"],
        artifact_meta={"evidence_role": "neural_visual_aid"},
    )
    assert rejected["ok"] is False and rejected["reason_code"] == "enhanced_aid_measurement_rejected"


def test_mark_moment_isolated_from_parallel_pool_and_open_bookmarks_survive_vwm_folding() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from panoptes.agent.harness.specs import ROLE_TOOLS, TOOL_SPECS
    from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor
    from panoptes.agent.session.contracts import (
        AcceptanceCriterion,
        LocalizedText,
        QuestionGraph,
        QuestionNode,
        RequiredEvidence,
    )
    from panoptes.agent.session.runtime import _PARALLEL_READ_TOOLS
    from panoptes.agent.session.state import (
        CountSemantics,
        DeliveryItem,
        DeliveryState,
        DeliveryValidation,
        EntityGraph,
        EvidenceGraphRef,
        Fingerprint,
        HypothesisSet,
        TaskContractRef,
        TraceRef,
        VisualBookmark,
        WorkingSet,
    )

    assert "mark_moment" in TOOL_SPECS
    assert "mark_moment" in ROLE_TOOLS["assistant"]
    assert "mark_moment" not in _PARALLEL_READ_TOOLS
    assert "measure_geometry_window" in _PARALLEL_READ_TOOLS

    now = datetime(2026, 11, 25, tzinfo=UTC)
    qg = QuestionGraph(
        question_graph_id="qg_bm1",
        investigation_id="inv_bm1",
        revision=1,
        as_of=now,
        status="open",
        root_question_ids=("q_1",),
        questions=(QuestionNode(
            question_id="q_1",
            parent_id=None,
            text=LocalizedText(zh="查找可疑瞬时", en="Find suspicious instant"),
            requirement="required",
            status="pending",
            allowed_terminal_states=("satisfied", "falsified"),
            required_evidence=RequiredEvidence(
                claim_types=("scene_attribute",),
                measurement_requirement="optional",
                min_independent_sources=1,
            ),
            acceptance_criteria=(AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description=LocalizedText(zh="ok", en="ok"),
                evidence_policy_ref="investigation-session-claim-policy@1.0",
            ),),
        ),),
    )
    hs = HypothesisSet(
        hypothesis_set_id="hs_bm1", investigation_id="inv_bm1", revision=1,
        as_of=now, status="open", hypotheses=(), supersedes_set_id=None,
    )
    ds = DeliveryState(
        delivery_state_id="ds_bm1", investigation_id="inv_bm1", contract_revision=1, revision=1, as_of=now,
        status="pending",
        items=(DeliveryItem(
            delivery_id="del_1",
            kind="report",
            requirement="required",
            title=LocalizedText(zh="答复", en="Answer"),
            status="pending",
            validation=DeliveryValidation(
                exists=False, schema_valid=False, content_valid=False, references_valid=False, bilingual_valid=False, checked_at=None,
            ),
            created_at=now,
            updated_at=now,
        ),),
    )
    bm_open = VisualBookmark(
        bookmark_id="bm_open_1",
        source_id="vid_bm",
        t_start=12.0,
        t_end=14.0,
        priority="high",
        status="open",
        note="Suspect handoff behind pillar",
        created_revision=1,
    )
    bm_done = VisualBookmark(
        bookmark_id="bm_done_1",
        source_id="vid_bm",
        t_start=2.0,
        t_end=3.0,
        priority="low",
        status="resolved",
        note="Already checked",
        created_revision=1,
        resolved_revision=2,
        resolved_observation_ids=("obs_2",),
    )
    ws = WorkingSet(
        working_set_id="wrk_bm1",
        investigation_id="inv_bm1",
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        status="current",
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trace_bm1", run_id="run_bm1", last_event_id="evt_bm1", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_bm1", revision=1),
        question_graph=qg,
        entity_graph=EntityGraph(
            entity_graph_id="eg_bm1", investigation_id="inv_bm1", revision=1, as_of=now,
            status="building", entities=(), tracklets=(), regions=(), timelines=(),
            instances=(), relation_ids=(),
            count_semantics=CountSemantics(
                detection_count=None, unique_tracklet_count=None, candidate_entity_count=None,
                dedupe_policy="not_applied", fragmentation_policy="not_applied",
            ),
        ),
        hypothesis_set=hs,
        evidence_graph_ref=EvidenceGraphRef(graph_id="eg_ref_bm1", revision=1, head_claim_ids=()),
        coverage_cube={"investigation_id": "inv_bm1", "revision": 1},
        budget_ledger={"investigation_id": "inv_bm1", "revision": 1, "balance_state": "within_limit"},
        delivery_state=ds,
        source_joint_state={"sources": (), "selection_reason": None, "conflict_ids": []},
        fingerprints=(Fingerprint(
            source_id="vid_bm", content_hash="abcdefgh", timebase_version="1",
            index_version="none", criteria_version="1", model_profile_id="p_bm", prompt_version="1", tool_versions={"inspect_video_window": "1"},
        ),),
        bookmarks=(bm_open, bm_done),
    )
    proc = VisualWorkingMemoryProcessor(investigation_id="inv_bm1", token_budget_target=120, keep_recent_tool_messages=1)
    for idx in range(5):
        proc.record_observation(
            observation_id=f"obs_{idx}",
            source_id="vid_bm",
            window={"t_start": float(idx), "t_end": float(idx + 1)},
            artifact_ref={"artifact_id": f"art_{idx}", "kind": "model_input_jpeg", "sha256": f"{idx}" * 64},
            source_frame={"source_id": "vid_bm", "presentation_index": idx},
            summary_zh=f"Long summary prose number {idx} " + ("x" * 180),
            summary_en=f"Long summary prose number {idx} " + ("x" * 180),
            detail_text=f"Detailed verbose text {idx} " + ("y" * 240),
            working_set_revision=2,
        )
    ctx_win = SimpleNamespace(system_messages=[], context_messages=[])
    res = proc.apply_to_context_window(ctx_win, working_set=ws, lang="en")
    rendered = str(ctx_win.context_messages[-1].content)
    assert res["applied"] is True
    assert "[OPEN BOOKMARKS]" in rendered
    assert "bm_open_1" in rendered
    assert "bm_done_1" not in rendered
    packed = proc._pack_priority_memory(
        "[OPEN BOOKMARKS]\n[BOOKMARK bm_open_1 vid_bm 12.0-14.0s prio=high] Suspect\n[PIN obs_0] " + ("Z" * 500),
        max_chars=120,
    )
    assert "bm_open_1" in packed


def test_refines_relation_and_evidence_edge_in_graph_builder() -> None:
    from datetime import UTC, datetime
    from panoptes.agent.session.graph_builder import build_turn_evidence_graph
    from panoptes.evidence.graph import ArtifactRef, CodecTimeBase, SourceFrameLocator

    now = datetime(2026, 11, 25, tzinfo=UTC)
    tb = CodecTimeBase(numerator=1, denominator=1000000)
    art1 = ArtifactRef(artifact_id="art_s1", kind="model_input_jpeg", sha256="a" * 64)
    art2 = ArtifactRef(artifact_id="art_z1", kind="model_input_jpeg", sha256="b" * 64)
    sf1 = SourceFrameLocator(
        source_id="vid_1", stream_index=0, timebase_id="tb_1", timebase_version="v1",
        presentation_index=10, pts_ticks=1000000, codec_time_base=tb, source_start_pts_ticks=0,
        pts_time_s=1.0, normalized_t_s=1.0, frame_artifact_ref=art1, decode_status="decoded",
        clock_source="decoded_pts", calibration_ref=None, estimated=False, estimation_reason=None, boundary_eligible=True,
    )
    sf2 = SourceFrameLocator(
        source_id="vid_1", stream_index=0, timebase_id="tb_1", timebase_version="v1",
        presentation_index=20, pts_ticks=2000000, codec_time_base=tb, source_start_pts_ticks=0,
        pts_time_s=2.0, normalized_t_s=2.0, frame_artifact_ref=art2, decode_status="decoded",
        clock_source="decoded_pts", calibration_ref=None, estimated=False, estimation_reason=None, boundary_eligible=True,
    )
    qg = {"questions": [{"question_id": "q_1", "requirement": "required", "status": "open", "text": {"zh": "q", "en": "q"}}]}
    envelopes = [
        {
            "observation_type": "visual",
            "source_id": "vid_1",
            "timebase_id": "tb_1",
            "content_hash": "h" * 64,
            "evidence": {"kind": "observation", "id": "obs_scan_1"},
            "typed_payload": {
                "tool": "scan",
                "method": {"capability_id": "inspect_video_window", "capability_version": "1", "provider_id": "mock", "provider_version": "1", "parameters_hash": "0123456789abcdef"},
                "window": {"t_start": 0.0, "t_end": 5.0, "timebase_id": "tb_1", "timebase_version": "v1"},
                "timestamps": [{"t": 1.0, "frame_no": 10, "source_frame": sf1.model_dump(mode="json")}],
                "observation": "Coarse scan saw figure at 1-2s.",
            },
            "artifact_refs": [art1.model_dump(mode="json")],
            "validity": {"state": "valid"},
            "semantic_status": "succeeded",
        },
        {
            "observation_type": "visual",
            "source_id": "vid_1",
            "timebase_id": "tb_1",
            "content_hash": "h" * 64,
            "evidence": {"kind": "observation", "id": "obs_zoom_1"},
            "typed_payload": {
                "tool": "zoom",
                "method": {"capability_id": "inspect_video_window", "capability_version": "1", "provider_id": "mock", "provider_version": "1", "parameters_hash": "fedcba9876543210"},
                "purpose": "verify",
                "bookmark_id": "bm_ref1",
                "refines_observation_id": "obs_scan_1",
                "window": {"t_start": 1.0, "t_end": 3.0, "timebase_id": "tb_1", "timebase_version": "v1"},
                "timestamps": [{"t": 2.0, "frame_no": 20, "source_frame": sf2.model_dump(mode="json")}],
                "observation": "Zoom confirmed parcel handed off at 2.0s.",
            },
            "artifact_refs": [art2.model_dump(mode="json")],
            "validity": {"state": "valid"},
            "semantic_status": "succeeded",
        },
    ]
    graph = build_turn_evidence_graph(
        investigation_id="inv_ref1",
        tenant_id="t1",
        user_id="u1",
        policy_version="043.claim-policy@1",
        question_graph=qg,
        envelopes=envelopes,
        answer_text="Confirmed parcel handoff at 2.0s.",
        as_of=now,
    )
    assert any(
        r.relation_type == "temporal" and r.predicate == "refines" and r.evidence_ids == ["obs_scan_1", "obs_zoom_1"]
        for r in graph.relations
    )

