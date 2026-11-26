"""NFR-003：模型缺失/标定失败/预算跳过都必须如实降级，不得写成“未检出”。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from panoptes.media.probe import probe
from panoptes.models.candidate import Candidate, CandidateSource
from panoptes.models.evidence import InvalidReason, MeasurementValidity
from panoptes.perception import engine, geometry, manifest, scene
from panoptes.perception.decision import unavailable_decision
from panoptes.scenario import loader
from fixtures.stubs import synthetic_video  # noqa: F401  (pytest fixture)


@pytest.mark.integration
def test_missing_model_is_invalid_not_no_event(synthetic_video):
    pack = loader.load("traffic")
    # 模拟“D-FINE 与 YOLOX 都不可用”
    pack = pack.model_copy(update={"smallmodel": None})
    profile = probe(synthetic_video, count_frames=False)
    route = scene.route(synthetic_video, profile, pack)
    cand = Candidate(
        t_start=6.0, t_end=8.0, source=CandidateSource.MODEL_SWEEP, dynamics="test"
    )
    run = engine.analyze_candidates(
        synthetic_video, profile, [cand], pack,
        scene=route,
        calibration=geometry.default_calibration(route.camera_mode),
        manifest=manifest.ModelManifest(models=[]),
    )
    assert run.available is False
    outcome = run.outcomes[0]
    assert outcome.decision.state.value == "measurement_invalid"
    assert outcome.decision.measurement.validity.value == "invalid"
    assert outcome.decision.measurement.invalid_reason.value == "model_unavailable"
    assert "未检出" not in "；".join(outcome.notes)


def test_invalid_calibration_is_not_metric():
    cal = geometry.build_calibration(
        {
            "method": "ground_homography",
            "control_points": [
                {"image_xy": [0, 0], "world_xy": [0, 0]},
                {"image_xy": [10, 0], "world_xy": [100, 0]},
                {"image_xy": [0, 10], "world_xy": [0, 100]},
                {"image_xy": [10, 10], "world_xy": [100, 100]},
                # 第 5 点与单应不一致：5 点最小二乘会产生大重投影误差
                {"image_xy": [50, 50], "world_xy": [0, 0]},
            ],
        }
    )
    assert cal.metric_valid is False
    assert cal.notes


def test_budget_skipped_measurement_is_invalid():
    dec = unavailable_decision(reason=InvalidReason.BUDGET_SKIPPED)
    assert dec.state.value == "measurement_invalid"
    assert dec.measurement.validity is MeasurementValidity.INVALID
    assert dec.measurement.invalid_reason is InvalidReason.BUDGET_SKIPPED
    assert "预算" in dec.limitations[0]
