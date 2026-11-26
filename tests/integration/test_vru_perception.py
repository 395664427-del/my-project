"""US3：VRU 快目标关联、倒地重分类与夜间降级。

说明：仓库没有 30 段独立 VRU 语料，因此这里验证**机制**（轨迹不因快速运动/
类别抖动被拆散、倒地框被识别、夜间置信度下调），不冒充 SC-006 的 30 段召回结论。
"""

from __future__ import annotations

import numpy as np

from panoptes.models.scene import CameraMode, DayNight, SceneProfile, SceneType
from panoptes.perception.decision import EventDecisionState
from panoptes.perception.engine import _apply_visibility_penalty
from panoptes.perception.mot import MultiObjectTracker, tracks_to_models
from panoptes.smallmodel.types import Detection
from panoptes.perception.types import EventDecision, MeasurementEvidence, MeasurementValidity


def _det(label, bbox, i, score=0.9):
    return Detection(
        t_s=i / 12.0, frame_index=i, label=label, confidence=score,
        bbox=tuple(float(v) for v in bbox), source="unit",
    )


def _frame():
    return np.zeros((180, 320, 3), dtype=np.uint8)


def test_fast_rider_keeps_one_track_across_class_flips():
    tracker = MultiObjectTracker(gmc=False)
    boxes = [
        (20, 80, 30, 60), (40, 82, 30, 58), (62, 84, 28, 56),
        (86, 86, 26, 54), (110, 88, 24, 52), (132, 90, 22, 50),
    ]
    labels = ["person", "motorcycle", "person", "motorcycle", "person", "motorcycle"]
    for i, (box, label) in enumerate(zip(boxes, labels, strict=False)):
        tracker.step(_frame(), [_det(label, box, i)], t_s=i / 12.0, frame_index=i)
    models = tracks_to_models(
        tracker.store.tracks, fps=12.0, source_model="unit",
        scene_route_id="fixed_intersection",
    )
    assert len(models) == 1, [(m.track_id, m.class_name) for m in models]
    assert models[0].class_name in ("person", "motorcycle")


def test_fallen_rider_is_reclassified():
    tracker = MultiObjectTracker(gmc=False)
    boxes = [
        (20, 60, 24, 80), (22, 62, 24, 78), (24, 64, 24, 76),
        (26, 100, 80, 24), (28, 102, 82, 22), (30, 104, 84, 20),
    ]
    for i, box in enumerate(boxes):
        tracker.step(_frame(), [_det("person", box, i)], t_s=i / 12.0, frame_index=i)
    models = tracks_to_models(
        tracker.store.tracks, fps=12.0, source_model="unit",
        scene_route_id="fixed_intersection",
    )
    assert models and models[0].class_name == "fallen_person"


def test_night_penalty_lowers_confidence_and_adds_reason():
    scene = SceneProfile(
        route_id="fixed_intersection", camera_mode=CameraMode.FIXED,
        scene_type=SceneType.INTERSECTION, day_night=DayNight.NIGHT,
        width=1280, height=720, notes=["night"],
    )
    m = MeasurementEvidence(
        pair_track_ids=[1, 2], method="pixel_scan",
        gap_series_px=[0.0], identity_distinct=True, track_coverage=0.9,
        validity=MeasurementValidity.VALID, confidence=0.9,
        post_impact_cue=["deceleration"],
    )
    dec = EventDecision(
        state=EventDecisionState.SUSPECTED_COLLISION,
        party_track_ids=[1, 2], t_start=0, t_end=1,
        confidence=0.9, measurement=m,
    )

    class _Pack:
        perception = type("P", (), {"night_confidence_penalty": 0.2})()

    class _Profile:
        is_below_720p = False

    _apply_visibility_penalty(dec, scene, _Profile(), _Pack())
    assert dec.confidence < 0.9
    assert any("夜间" in note for note in dec.limitations)
