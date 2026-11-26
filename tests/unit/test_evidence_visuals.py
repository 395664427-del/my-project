"""Unit tests for keyframe screenshot caching, zero-token small-model BBOX hydration, and session HUD video rendering."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import evidence_visuals
from panoptes.agent.loop import deliverables as deliverables_mod
from panoptes.agent.loop import media_tools
from panoptes.smallmodel import detector as detector_mod
from panoptes.smallmodel.types import Detection
from support import make_video


class _FakeDetector:
    available = True

    def detect(self, frame, t_s: float = 0.0, frame_index: int = 0):
        h, w = frame.shape[:2]
        return [
            Detection(
                label="car",
                confidence=0.88,
                bbox=(int(w * 0.1), int(h * 0.2), int(w * 0.3), int(h * 0.4)),
                frame_index=frame_index,
                t_s=t_s,
            ),
            Detection(
                label="person",
                confidence=0.79,
                bbox=(int(w * 0.55), int(h * 0.3), int(w * 0.15), int(h * 0.5)),
                frame_index=frame_index,
                t_s=t_s,
            ),
        ]


def test_enrich_turn_visuals_caches_frames_and_hydrates_boxes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    var_dir = tmp_path / "var"
    rel_path = Path("uploads/clip.mp4")
    video_path = var_dir / rel_path
    make_video(video_path, seconds=2.0)

    monkeypatch.setattr(evidence_visuals, "_get_detector", lambda: (_FakeDetector(), ""))
    settings = SimpleNamespace(var_dir=var_dir)
    video = {
        "id": "vid_unit_1",
        "rel_path": str(rel_path),
        "width": 320,
        "height": 240,
        "duration_s": 2.0,
    }
    answer = {
        "text": {"zh": "看到车辆与行人", "en": "Vehicle and pedestrian observed"},
        "limitations": [
            deliverables_mod._MISSING["screenshots"]["zh"],
            deliverables_mod._MISSING["bbox_overlay"]["zh"],
        ],
        "suggested_next": [
            {"zh": deliverables_mod._MISSING["screenshots"]["alt_zh"], "en": "x", "action": "run_pipeline"},
            {"zh": deliverables_mod._MISSING["bbox_overlay"]["alt_zh"], "en": "y", "action": "run_pipeline"},
        ],
        "deliverables": {
            "requested": ["answer", "screenshots", "bbox_overlay"],
            "delivered": ["answer"],
            "missing": [
                {"code": "screenshots", "zh": deliverables_mod._MISSING["screenshots"]["zh"], "en": "no shots"},
                {"code": "bbox_overlay", "zh": deliverables_mod._MISSING["bbox_overlay"]["zh"], "en": "no boxes"},
            ],
        },
        "observations": [
            {
                "observation_id": "obs_u1",
                "source_id": "vid_unit_1",
                "window": {"t_start": 0.2, "t_end": 1.6},
                "summary": "画面中有汽车和行人",
            }
        ],
        "citations": [
            {
                "citation_id": "cit_u1",
                "observation_id": "obs_u1",
                "accessible": False,
                "locator": {
                    "source_id": "vid_unit_1",
                    "time": 0.9,
                    "window": {"t_start": 0.2, "t_end": 1.6},
                },
            }
        ],
        "evidence_coverage": {
            "observed_windows": [{"t_start": 0.2, "t_end": 1.6}],
            "watched_frames": 6,
        },
    }

    res = evidence_visuals.enrich_turn_visuals(
        settings,
        tenant_id="t_demo",
        user_id="u_demo",
        videos=[video],
        answer=answer,
        question="给我截图并标注 BBOX 框",
    )

    assert res["enriched"] is True
    assert res["detector_available"] is True
    assert res["keyframes"] >= 1
    assert res["annotated_keyframes"] >= 1

    frames = answer["evidence_frames"]
    assert frames
    assert all(f["accessible"] is True for f in frames)
    assert all(f["frame_url"].startswith("/api/videos/vid_unit_1/frames/") for f in frames)
    assert all(f["overlay_count"] == 2 for f in frames)
    for f in frames:
        for ov in f["overlays"]:
            x, y, w, h = ov["bbox"]
            assert 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0
            assert 0.0 < w <= 1.0 and 0.0 < h <= 1.0

    # Cached raw JPEGs and annotated JPEGs physically exist in owner frame cache
    frames_dir = var_dir / "library" / "t_demo" / "u_demo" / "vid_unit_1" / "frames"
    assert any(p.name.endswith("s.jpg") and not p.name.startswith("bbox_") for p in frames_dir.iterdir())
    assert any(p.name.startswith("bbox_") and p.name.endswith("s.jpg") for p in frames_dir.iterdir())

    # Citations updated and stale missing warnings honestly cleared
    cit = answer["citations"][0]
    assert cit["accessible"] is True
    assert cit["frame_url"].startswith("/api/videos/vid_unit_1/frames/")
    assert len(cit["overlays"]) == 2
    assert answer["deliverables"]["missing"] == []
    assert "screenshots" in answer["deliverables"]["delivered"]
    assert "bbox_overlay" in answer["deliverables"]["delivered"]
    assert answer["limitations"] == []
    assert answer["suggested_next"] == []

    # HUD tracks persisted & cached
    hud = answer["hud_tracks"]
    assert hud["detector_available"] is True
    assert hud["method"] == "yolox_s_coco_640"
    assert len(hud["frames"]) >= 2
    assert (var_dir / "library" / "t_demo" / "u_demo" / "vid_unit_1" / "hud_boxes.json").is_file()


def test_enrich_turn_visuals_is_honest_when_detector_weights_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    var_dir = tmp_path / "var"
    rel_path = Path("uploads/no_weights.mp4")
    make_video(var_dir / rel_path, seconds=2.0)

    monkeypatch.setattr(detector_mod, "resolve_model_path", lambda _p: tmp_path / "missing_yolox.onnx")
    monkeypatch.setattr(evidence_visuals, "_CACHED_DETECTOR", None)
    monkeypatch.setattr(evidence_visuals, "_CACHED_DETECTOR_KEY", None)

    settings = SimpleNamespace(var_dir=var_dir)
    video = {"id": "vid_noweights", "rel_path": str(rel_path), "width": 320, "height": 240, "duration_s": 2.0}
    answer = {
        "observations": [],
        "citations": [{"citation_id": "c1", "observation_id": "o1", "locator": {"time": 1.0}}],
        "evidence_coverage": {"observed_windows": [{"t_start": 0.0, "t_end": 2.0}], "watched_frames": 4},
    }

    res = evidence_visuals.enrich_turn_visuals(
        settings,
        tenant_id="t_demo",
        user_id="u_demo",
        videos=[video],
        answer=answer,
        question="给我截图并标注框",
    )

    assert res["detector_available"] is False
    assert answer["hud_tracks"]["detector_available"] is False
    assert answer["hud_tracks"]["reason_code"] == "detector_unavailable"
    # Screenshots still captured honestly, but no fake boxes and bbox_overlay stays missing!
    assert answer["evidence_frames"][0]["accessible"] is True
    assert answer["evidence_frames"][0]["overlays"] == []
    assert "bbox_overlay" in [m["code"] for m in answer["deliverables"]["missing"]]


def test_render_session_hud_produces_valid_mp4_and_rejects_empty(tmp_path: Path) -> None:
    clip = make_video(tmp_path / "hud_src.mp4", seconds=2.0)
    empty = media_tools.render_session_hud(clip, out_dir=tmp_path / "out_empty", hud_frames=[], spans=[])
    assert empty["ok"] is False and empty["reason"] == "no_hud_data"

    out = media_tools.render_session_hud(
        clip,
        out_dir=tmp_path / "out_ok",
        name="run_hud_test",
        t0=0.0,
        t1=1.8,
        hud_frames=[
            {"t_s": 0.5, "boxes": [{"label": "car", "confidence": 0.91, "track_id": "1", "bbox": [0.1, 0.2, 0.3, 0.3]}]},
            {"t_s": 1.2, "boxes": [{"label": "car", "confidence": 0.89, "track_id": "1", "bbox": [0.2, 0.2, 0.3, 0.3]}]},
        ],
        spans=[{"t_start": 0.0, "t_end": 1.8}],
        width=640,
        render_fps=4,
    )
    assert out["ok"] is True, out
    mp4 = Path(out["path"])
    assert mp4.is_file() and mp4.stat().st_size > 1000
