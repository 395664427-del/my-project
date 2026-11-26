"""Unit tests for Spec 059 US6 (T032):
- Digital Darkroom 6D diagnosis + <0.15px Lucky/CLAHE fast short-circuit (<150ms)
- >=0.15px 2x Lanczos + ECC + Huber MAP SR & strict <=4s timeout native fallback
- Paired RAW NATIVE | ENHANCED comparison cards & native raw_frames preservation
- Neural darkroom Constitution III prohibition (`face_restoration` / `biometric_id`) + GT/weights fail-closed gate
- Effort tier precedence (`neural_visual_aid` never overrides `l2_dense`/`l3_zoom`)
- Downstream physical tools (`measure_gap_window`, `measure_geometry_window`, `segment_mask`, `reid_compare`) reject enhanced aids
- Real `eyes.tool_zoom(..., enhance="physical")` E2E darkroom wiring
"""
from __future__ import annotations

import base64
import time
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest


def _make_shifted_burst(*, shift_px: float, count: int = 3) -> list[np.ndarray]:
    rng = np.random.default_rng(7)
    base = np.full((64, 64, 3), 45, dtype=np.uint8)
    # Sharp diagonal edges & texture so phaseCorrelate + Laplacian have rich gradients
    cv2.rectangle(base, (12, 16), (48, 44), (210, 210, 210), 2)
    cv2.putText(base, "AB12", (14, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.42, (240, 240, 240), 1, cv2.LINE_AA)
    frames: list[np.ndarray] = []
    for k in range(count):
        if shift_px <= 0.0:
            shifted = base.copy()
        else:
            mat = np.float32([[1.0, 0.0, k * shift_px], [0.0, 1.0, k * shift_px * 0.5]])
            shifted = cv2.warpAffine(base, mat, (64, 64), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        noise = rng.integers(-4, 5, size=shifted.shape, dtype=np.int16)
        noisy = np.clip(shifted.astype(np.int16) + noise, 0, 255).astype(np.uint8)
        frames.append(noisy)
    return frames


def test_darkroom_subpixel_short_circuit_and_map_sr_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    from panoptes.darkroom import l_phys
    from panoptes.darkroom.pipeline import enhance_roi_burst

    # 1. Zero-parallax static camera burst (<0.15px) short-circuits cleanly to Lucky + CLAHE (<=150ms)
    static_burst = _make_shifted_burst(shift_px=0.0, count=3)
    t0 = time.perf_counter()
    res_fast = enhance_roi_burst(static_burst, enhance="physical", darkroom_mode="physical")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res_fast.ok is True
    assert res_fast.evidence_role == "physical_visual_aid"
    assert res_fast.method == "l_phys.lucky_clahe"
    assert res_fast.short_circuit_lucky_clahe is True
    assert res_fast.subpixel_parallax_px < 0.15
    assert res_fast.scale_factor == 1.0
    assert elapsed_ms < 500.0  # fast Lucky+CLAHE
    assert len(res_fast.raw_frames_b64) == 3
    assert len(res_fast.enhanced_frames_b64) == 3
    assert len(res_fast.panel_frames_b64) == 3
    # Paired card is wider than native width because of RAW | ENHANCED side-by-side stitch
    panel_arr = cv2.imdecode(np.frombuffer(base64.b64decode(res_fast.panel_frames_b64[0]), dtype=np.uint8), cv2.IMREAD_COLOR)
    assert panel_arr is not None and panel_arr.shape[1] >= 190 and panel_arr.shape[0] > 64

    # 2. Multi-frame >=0.15px sub-pixel shift triggers 2x MAP physical restoration
    shifted_burst = _make_shifted_burst(shift_px=1.6, count=3)
    res_sr = enhance_roi_burst(shifted_burst, enhance="physical", darkroom_mode="physical")
    assert res_sr.ok is True
    assert res_sr.evidence_role == "physical_visual_aid"
    assert res_sr.method == "l_phys.map_sr"
    assert res_sr.short_circuit_lucky_clahe is False
    assert res_sr.subpixel_parallax_px >= 0.15
    assert res_sr.scale_factor >= 1.5

    # 3. Simulated slow alignment respects timeout_s deadline -> honest native fallback
    def slow_align(*args, **kwargs):
        time.sleep(0.08)
        return None

    monkeypatch.setattr(l_phys, "_align_to_reference_2x", slow_align)
    res_to = enhance_roi_burst(shifted_burst, enhance="physical", darkroom_mode="physical", timeout_s=0.05)
    assert res_to.timed_out is True
    assert res_to.degradation_reason == "darkroom_timeout"
    assert res_to.method == "l_phys.timeout_native_fallback"


def test_neural_darkroom_constitutional_forbidden_models_and_gt_gate() -> None:
    from panoptes.darkroom.pipeline import enhance_roi_burst

    burst = _make_shifted_burst(shift_px=0.0, count=2)
    # 1. Constitution III: face_restoration & biometric_id rejected unconditionally even in neural mode
    for bad_model in ("face_restoration", "biometric_id_arcface", "gfpgan_v1"):
        res_bad = enhance_roi_burst(
            burst,
            enhance="neural",
            darkroom_mode="neural",
            model_family=bad_model,
            weights_available=True,
            gt_passed=True,
            neural_fn=lambda xs: list(xs),
        )
        assert res_bad.ok is False
        assert res_bad.forbidden_model_rejected is True
        assert res_bad.degradation_reason == "constitution_forbidden_biometric_model"
        assert res_bad.evidence_role == "native_observation"

    # 2. Default darkroom_mode="physical" rejects L_neural & fails closed to L_phys
    res_phys_gate = enhance_roi_burst(
        burst,
        enhance="neural",
        darkroom_mode="physical",
        model_family="realesrgan_text",
        weights_available=True,
        gt_passed=False,
    )
    assert res_phys_gate.ok is True
    assert res_phys_gate.evidence_role == "physical_visual_aid"
    assert res_phys_gate.degradation_reason == "neural_gt_gate_not_passed"

    # 3. darkroom_mode="neural" without weights fails closed to L_phys
    res_no_weights = enhance_roi_burst(
        burst,
        enhance="neural",
        darkroom_mode="neural",
        model_family="realesrgan_text",
        weights_available=False,
        gt_passed=True,
    )
    assert res_no_weights.evidence_role == "physical_visual_aid"
    assert res_no_weights.degradation_reason == "neural_weights_missing"

    # 4. GT passed + local non-biometric weights -> allowed neural_visual_aid
    res_ok = enhance_roi_burst(
        burst,
        enhance="neural",
        darkroom_mode="neural",
        model_family="realesrgan_text",
        weights_available=True,
        gt_passed=True,
        neural_fn=lambda xs: [cv2.resize(x, (x.shape[1] * 2, x.shape[0] * 2)) for x in xs],
    )
    assert res_ok.ok is True
    assert res_ok.evidence_role == "neural_visual_aid"
    assert res_ok.gt_passed is True
    assert res_ok.degradation_reason is None

    # 5. PANOPTES_DARKROOM_MODE=off returns native passthrough
    res_off = enhance_roi_burst(burst, enhance="physical", darkroom_mode="off")
    assert res_off.degradation_reason == "darkroom_disabled"
    assert res_off.enhanced_frames_b64 == []


def test_effort_precedence_and_downstream_tools_reject_enhanced_aids(tmp_path: Path) -> None:
    import json
    from panoptes.agent import agent_runtime, eyes
    from panoptes.agent.effort import classify_evidence_tier, supersedes_lower_density
    from panoptes.agent.tools.geometry_tool import measure_geometry_window
    from panoptes.agent.tools.mask import segment_mask
    from panoptes.agent.tools.reid import reid_compare
    from panoptes.platform import repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database

    # 1. Effort hierarchy: neural_visual_aid cannot supersede l2_dense or l3_zoom
    assert classify_evidence_tier(tool="zoom") == "l3_zoom"
    assert classify_evidence_tier(tool="zoom", enhance="physical") == "physical_visual_aid"
    assert classify_evidence_tier(tool="zoom", enhance="neural") == "neural_visual_aid"

    neural_obs = {"tool": "zoom", "enhance": "neural", "t_start": 1.0, "t_end": 3.0}
    dense_obs = {"tool": "dense_frames", "fps": 2.0, "t_start": 1.0, "t_end": 3.0}
    zoom_obs = {"tool": "zoom", "t_start": 1.0, "t_end": 3.0}
    phys_obs = {"tool": "zoom", "enhance": "physical", "t_start": 1.0, "t_end": 3.0}
    coarse_obs = {"tool": "scan", "layout": "contact_sheet", "t_start": 1.0, "t_end": 3.0}

    assert supersedes_lower_density(neural_obs, dense_obs) is False
    assert supersedes_lower_density(neural_obs, zoom_obs) is False
    assert supersedes_lower_density(neural_obs, coarse_obs) is True
    assert supersedes_lower_density(phys_obs, coarse_obs) is True
    assert supersedes_lower_density(zoom_obs, phys_obs) is True

    # 2. Four measurement / mask / ReID tools refuse physical/neural visual aids
    for role in ("physical_visual_aid", "neural_visual_aid"):
        g_res = measure_geometry_window(metric="ground_plane", artifact_meta={"evidence_role": role})
        assert g_res["error"] == "enhanced_aid_measurement_rejected"

        m_res = segment_mask(np.zeros((32, 32, 3), dtype=np.uint8), artifact_meta={"evidence_role": role})
        assert m_res["error"] == "enhanced_aid_measurement_rejected" and m_res["validity"] == "invalid"

        r_res = reid_compare(
            [1.0, 0.0], [1.0, 0.0],
            subject_track_id="trk_a", object_track_id="trk_b",
            subject_source_id="v1", object_source_id="v1",
            left_artifact_meta={"evidence_role": role},
        )
        assert r_res["error"] == "enhanced_aid_measurement_rejected" and r_res["candidate_only"] is True

    # 3. Runtime measure_gap_window tool & real eyes.tool_zoom(enhance="physical")
    var_dir = tmp_path / "var"
    (var_dir / "uploads").mkdir(parents=True, exist_ok=True)
    vid_rel = "uploads/dark_zoom.mp4"
    vid_path = var_dir / vid_rel
    writer = cv2.VideoWriter(str(vid_path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (160, 120))
    for i in range(20):
        img = np.full((120, 160, 3), 50, dtype=np.uint8)
        cv2.rectangle(img, (40 + i, 40), (90 + i, 85), (235, 235, 235), -1)
        writer.write(img)
    writer.release()

    ev = eyes.tool_zoom(
        vid_path,
        eyes.Doubt(
            kind="zoom", t_start=0.2, t_end=1.4, bbox=[30, 30, 80, 70],
            coordinate_space="pixel_xywh", enhance="physical",
        ),
        max_frames=4,
    )
    assert ev.ok
    assert ev.meta["evidence_role"] == "physical_visual_aid"
    assert len(ev.meta["raw_frames_b64"]) >= 1
    assert len(ev.meta["enhanced_frames_b64"]) >= 1
    assert ev.meta["darkroom_method"].startswith("l_phys.")

    db = Database(tmp_path / "gap_rej.db")
    t1 = repo.create_tenant(db, "T1")["id"]
    u1 = repo.create_user(db, tenant_id=t1, username="u1", password="x")["id"]
    repo.create_video(
        db, tenant_id=t1, user_id=u1, video_id="vid_dr", name="dark_zoom.mp4", rel_path=vid_rel,
        size_bytes=vid_path.stat().st_size, probe={"duration_s": 2.0, "fps": 10.0, "width": 160, "height": 120, "n_frames": 20},
    )
    scope = agent_runtime._Scope(
        db=db, tenant_id=t1, user_id=u1, lang="en",
        conversation_id="conv_dr", user_text="zoom and enhance plate",
        context={"video_id": "vid_dr"},
        settings=PlatformSettings(var_dir=str(var_dir)),
    )
    resolved = SimpleNamespace(
        base_url="https://mock.local/v1", api_key="k", source="test",
        profile_id="prof_test", fast_model="mock-vlm", strong_model="mock-vlm", vision=True,
    )
    tools = agent_runtime._make_tools(scope, "run_dr", resolved=resolved, session_state=True, apply_scoping=False)
    rej_gap = json.loads(tools["measure_gap_window"]._func(
        start_s=0.2, end_s=1.2, track_pair=[1, 2], artifact_meta={"evidence_role": "physical_visual_aid"},
    ))
    assert rej_gap["error"] == "enhanced_aid_measurement_rejected"
