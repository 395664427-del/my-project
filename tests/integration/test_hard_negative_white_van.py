"""US2：白车超车/透视重叠硬负样本不得出现 confirmed collision（SC-002）。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.media.probe import probe
from panoptes.models.candidate import Candidate, CandidateSource
from panoptes.perception import engine, geometry, manifest, scene
from panoptes.scenario import loader

REPO = Path(__file__).resolve().parents[2]
VIDEO = REPO / "eval" / "videos" / "van_lane_change_rear_end.mp4"


@pytest.mark.integration
def test_white_van_overtake_is_not_confirmed():
    if not VIDEO.exists() or VIDEO.stat().st_size < 1_000_000:
        pytest.skip("种子视频未拉取（git-lfs）")
    video = str(VIDEO)
    pack = loader.load("traffic")
    profile = probe(video, count_frames=False)
    route = scene.route(video, profile, pack)
    calibration = geometry.load_calibration(None, mode=route.camera_mode)
    cand = Candidate(
        t_start=19.0, t_end=22.0, source=CandidateSource.MODEL_SWEEP,
        dynamics="白车超车（硬负样本）",
    )
    run = engine.analyze_candidates(
        video, profile, [cand], pack,
        scene=route, calibration=calibration, manifest=manifest.load_manifest(),
    )
    assert run.available, run.notes
    states = [o.decision.state.value for o in run.outcomes]
    assert "confirmed_collision" not in states, f"硬负样本被 confirmed：{states}"
    # 无效测量必须给出原因，且不得被报告成“未接触”
    for o in run.outcomes:
        m = o.decision.measurement
        if m.validity.value == "invalid":
            assert m.invalid_reason is not None
