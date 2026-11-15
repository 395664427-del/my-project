"""T130 / FR-084/086：参照基线阈值在场景包内登记（数值 + owner），且不足时不判偏离。"""

from __future__ import annotations

from panoptes.agent.loop import baseline
from panoptes.scenario.packs import flow_stats, zone_intrusion


def test_packs_declare_min_samples_with_owner() -> None:
    for module in (flow_stats, zone_intrusion):
        assert module.MIN_BASELINE_SAMPLES >= 1
        assert module.BASELINE_OWNER == module.PACK.id
        assert module.BASELINE_NOTE_ZH


def test_build_baseline_uses_the_declared_threshold() -> None:
    scope = {"camera_id": "cam1", "scene": "road", "time_band": "day",
             "density_band": "normal"}
    got = baseline.build_baseline([{"value": 1}], scope=scope,
                                  min_samples=flow_stats.MIN_BASELINE_SAMPLES)
    assert got["status"] == "insufficient"
    assert str(flow_stats.MIN_BASELINE_SAMPLES) in got["note_zh"]


def test_reaching_the_threshold_makes_it_ready() -> None:
    scope = {"camera_id": "cam1", "scene": "road", "time_band": "day",
             "density_band": "normal"}
    rows = [{"value": i} for i in range(flow_stats.MIN_BASELINE_SAMPLES)]
    got = baseline.build_baseline(rows, scope=scope,
                                  min_samples=flow_stats.MIN_BASELINE_SAMPLES)
    assert got["status"] == "ready"
