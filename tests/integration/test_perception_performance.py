"""NFR-001 / SC-009：感知时延基线（默认跳过，避免 CI 被大视频拖慢）。

运行方式：`PANOPTES_PERF=1 pytest tests/integration/test_perception_performance.py -q`
阈值：合成 12s 视频的感知阶段 ≤120s（CPU）。60s 视频的完整时延目标见 quickstart。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from panoptes.media.probe import probe
from panoptes.models.candidate import Candidate, CandidateSource
from panoptes.perception import engine, geometry, manifest, scene
from panoptes.scenario import loader
from fixtures.stubs import synthetic_video  # noqa: F401


@pytest.mark.integration
def test_perception_latency_proxy(synthetic_video):
    if os.environ.get("PANOPTES_PERF") != "1":
        pytest.skip("设置 PANOPTES_PERF=1 才跑时延基线（默认 CI 不跑）")
    pack = loader.load("traffic")
    profile = probe(synthetic_video, count_frames=False)
    route = scene.route(synthetic_video, profile, pack)
    cand = Candidate(
        t_start=0.0, t_end=min(12.0, profile.duration_s),
        source=CandidateSource.MODEL_SWEEP, dynamics="perf",
    )
    started = time.perf_counter()
    run = engine.analyze_candidates(
        synthetic_video, profile, [cand], pack,
        scene=route,
        calibration=geometry.default_calibration(route.camera_mode),
        manifest=manifest.load_manifest(),
    )
    elapsed = time.perf_counter() - started
    assert run is not None
    assert elapsed < 120.0, f"感知阶段 {elapsed:.1f}s > 120s"
