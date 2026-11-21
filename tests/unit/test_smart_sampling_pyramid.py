"""049 T008: Unit tests for the 4-tier smart sampling pyramid (L0/L1/L2/detect)."""
from __future__ import annotations

import base64
import io

import cv2
import numpy as np
from PIL import Image

from panoptes.agent import eyes, eyes_tools
from panoptes.agent.tools import detect as detect_tool


def _make_burst_video(tmp_path, *, duration_s: int = 12, fps: int = 10, w: int = 704, h: int = 576):
    """Static scene with two localized bursts in upper-right quadrant (t=3..4.5s and t=8..9.5s)."""
    path = tmp_path / "burst_sd.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), float(fps), (w, h))
    total = duration_s * fps
    for i in range(total):
        t = i / float(fps)
        img = np.full((h, w, 3), 45, dtype=np.uint8)
        if 3.0 <= t <= 4.5:
            x = int(w * 0.60 + ((i % 15) * 14))
            img[40:180, min(w - 60, x): min(w - 10, x + 50)] = 235
        elif 8.0 <= t <= 9.5:
            x = int(w * 0.55 + ((i % 15) * 16))
            img[60:200, min(w - 60, x): min(w - 10, x + 50)] = 240
        writer.write(img)
    writer.release()
    return path


def test_l0_motion_map_spatial_grid_finds_localized_candidates_and_respects_max_frames(tmp_path):
    video = _make_burst_video(tmp_path, duration_s=12, fps=10)
    ev = eyes.run(
        video,
        eyes.Doubt(kind="motion", t_start=0.0, t_end=12.0, max_frames=60, effort="high"),
    )
    assert ev.tool == "motion_map"
    assert ev.frames_b64 == []
    assert ev.meta["samples_evaluated"] >= 45
    assert ev.meta["grid_shape"] == [3, 4]
    cands = ev.meta["candidate_windows"]
    assert len(cands) >= 2
    # Localized upper-right bursts should produce hotspot_roi in right half (x2 > 0.5)
    assert any(
        cw["t_start"] <= 4.5 and cw["t_end"] >= 3.0 and (cw.get("hotspot_roi") or {}).get("bbox", [0, 0, 0, 0])[2] >= 0.5
        for cw in cands
    )
    assert any(cw["t_start"] <= 9.5 and cw["t_end"] >= 8.0 for cw in cands)


def test_l1_contact_sheet_scan_tiles_2x2_under_payload_cap_and_single_scan_never_upscales_sd(tmp_path):
    video = _make_burst_video(tmp_path, duration_s=12, fps=10, w=704, h=576)
    # 1. Single-frame scan on 704x576 SD MUST NOT upscale to 800px
    ev_single = eyes.run(
        video,
        eyes.Doubt(kind="scan", t_start=0.0, t_end=12.0, max_frames=8, layout="single"),
    )
    assert ev_single.ok
    assert ev_single.meta["width"] <= 704
    raw = base64.b64decode(ev_single.frames_b64[0])
    img = Image.open(io.BytesIO(raw))
    assert img.width <= 704

    # 2. Contact-sheet 2x2 scan produces 4x timepoints per image and stays safely under 5.5 MB
    ev_sheet = eyes.run(
        video,
        eyes.Doubt(kind="scan", t_start=0.0, t_end=12.0, max_frames=8, layout="contact_sheet"),
    )
    assert ev_sheet.ok
    assert ev_sheet.meta["layout"] == "contact_sheet"
    assert ev_sheet.meta["sheet_count"] == 8
    assert ev_sheet.meta["timepoint_count"] == 32
    assert len(ev_sheet.frames_b64) == 8
    assert ev_sheet.meta["payload_bytes"] <= int(5.5 * 1024 * 1024)


def test_l2_clamp_window_effort_scaling_and_explicit_truncation_tail(tmp_path):
    video = _make_burst_video(tmp_path, duration_s=12, fps=10)
    policy = eyes_tools.scene_policy("road_traffic")

    # Effort widens dense_frames cap: medium=24s, high=32s, max=45s
    assert eyes_tools.clamp_window(120.0, 0.0, 60.0, policy, tool="dense_frames", max_frames=32, effort="medium")[:2] == (0.0, 24.0)
    assert eyes_tools.clamp_window(120.0, 0.0, 60.0, policy, tool="dense_frames", max_frames=32, effort="high")[:2] == (0.0, 32.0)
    assert eyes_tools.clamp_window(120.0, 0.0, 60.0, policy, tool="dense_frames", max_frames=40, effort="max")[:2] == (0.0, 45.0)

    # When clamped, inspect_window MUST explicitly disclose truncated=True and uncovered_tail
    payload, ev = eyes_tools.inspect_window(
        video,
        tool="dense_frames",
        start_s=0.0,
        end_s=12.0,
        duration_s=12.0,
        policy=policy,
        max_frames=8,  # triggers policy.max_window_s=8.0 clamp
        lang="zh",
    )
    assert ev.ok
    assert payload["truncated"] is True
    assert payload["actual_window"] == [0.0, 8.0]
    assert payload["uncovered_tail"] == [8.0, 12.0]
    assert "truncation_hint" in payload and "8.0" in payload["truncation_hint"]
    assert payload["density_tier"] == "l2_dense"


def test_l2_dense_frames_adaptive_dedup_prioritizes_motion_window(tmp_path):
    video = _make_burst_video(tmp_path, duration_s=12, fps=10)
    ev = eyes.run(
        video,
        eyes.Doubt(kind="fast", t_start=0.0, t_end=10.0, max_frames=14, adaptive_dedup=True),
    )
    assert ev.ok
    assert ev.meta["adaptive_dedup"] is True
    assert len(ev.frames_b64) <= 14
    assert ev.timestamps[0] <= 0.2 and ev.timestamps[-1] >= 9.0
    # At least several frames should concentrate inside the two burst intervals (3..4.5s, 8..9.5s)
    in_burst = [t for t in ev.timestamps if (2.8 <= t <= 4.7) or (7.8 <= t <= 9.7)]
    assert len(in_burst) >= 4


def test_detect_window_suppresses_collision_pairs_when_disabled():
    frames = [np.zeros((180, 320, 3), dtype=np.uint8) for _ in range(6)]
    dets_by_frame = [
        [
            {"label": "car", "confidence": 0.9, "bbox": (50.0, 60.0, 60.0, 40.0), "t_s": float(i), "frame_index": i},
            {"label": "car", "confidence": 0.9, "bbox": (75.0, 65.0, 60.0, 40.0), "t_s": float(i), "frame_index": i},
        ]
        for i in range(6)
    ]
    res = detect_tool.detect_window(
        frames,
        detections=dets_by_frame,
        span={"start_s": 0.0, "end_s": 5.0},
        fps=1.0,
        include_collision_pairs=False,
    )
    assert res["available"] is True
    assert res["pair_events"] == []
    assert res["pair_summary_zh"] == ""
    assert res["pair_summary_en"] == ""


def test_frame_coverage_aligns_contact_sheet_refs_without_value_error():
    """Regression: 18 2x2 contact sheets covering 72 timestamps must never raise ValueError."""
    from types import SimpleNamespace
    import pytest

    from panoptes.agent import agent_runtime

    scope = agent_runtime._Scope(  # noqa: SLF001
        db=SimpleNamespace(),
        settings=SimpleNamespace(var_dir="/tmp"),
        tenant_id="t1",
        user_id="u1",
        conversation_id="c_test",
        lang="zh",
        context={},
        user_text="分析全片事件",
        effort="high",
    )
    video = {"id": "v_long_1", "duration_s": 1800.0, "sha256": "a" * 64}
    sheets = [f"sheet_b64_{i}" for i in range(18)]
    stamps = [round(i * (450.0 / 71.0), 3) for i in range(72)]
    sheet_refs = agent_runtime._b64_frame_artifacts(sheets)  # noqa: SLF001

    cov = agent_runtime._frame_coverage(  # noqa: SLF001
        scope,
        video,
        tool="scan",
        start_s=0.0,
        end_s=450.0,
        timestamps=stamps,
        frame_artifact_refs=sheet_refs,
        model_input_frame_count=72,
        semantic_success_frame_count=72,
        method_parameters={"fps": 0.16, "frames": 72},
        raw_frames_b64=sheets,
        observation_text="0-230s 无变化；258-281s 状态切换",
    )
    obs_list = cov.get("session_observations") or []
    assert len(obs_list) == 1
    obs = obs_list[0]
    assert obs["typed_payload"]["layout"] == "contact_sheet"
    assert len(obs["typed_payload"]["timestamps"]) == 72

    # Non-scan dense_frames must still enforce strict 1:1 frame-ref alignment
    with pytest.raises(ValueError, match="frame artifacts must align"):
        agent_runtime._frame_coverage(  # noqa: SLF001
            scope,
            video,
            tool="dense_frames",
            start_s=0.0,
            end_s=20.0,
            timestamps=stamps[:12],
            frame_artifact_refs=sheet_refs[:3],
            model_input_frame_count=12,
            semantic_success_frame_count=12,
        )


def test_contact_sheet_describe_is_domain_neutral_state_transition_locator():
    ev = eyes.Evidence(
        tool="scan",
        frames_b64=["a", "b"],
        timestamps=[0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0],
        meta={"layout": "contact_sheet", "sheet_count": 2, "timepoint_count": 8},
    )
    zh_prompt = eyes.describe(ev, lang="zh", domain_hint="generic")
    en_prompt = eyes.describe(ev, lang="en", domain_hint="generic")
    assert "全时段状态切换定位器" in zh_prompt
    assert "首次出现" in zh_prompt
    assert "地铁" not in zh_prompt and "屏蔽门" not in zh_prompt
    assert "STATE-TRANSITION LOCATOR" in en_prompt
    assert "subway" not in en_prompt.lower() and "metro" not in en_prompt.lower()


def test_long_video_prompt_injects_domain_neutral_event_gated_strategy():
    from panoptes.agent import agent_runtime
    from panoptes.agent.effort import project_effort_profile

    # Verify the dynamic chunking formula used by _prepare for 30m high-effort video
    prof = project_effort_profile("high", 1800.0)
    assert prof.l1_max_sheets_per_call == 18
    # Inspect generated prompt text via a minimal _prepare stub check
    import inspect

    src = inspect.getsource(agent_runtime.PanoptesAgentRuntime._prepare)
    assert "长视频条件门控调查策略" in src
    assert "Long-Video Event-Gated Investigation Strategy" in src
    assert "屏蔽门" not in src and "地铁" not in src
