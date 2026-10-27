"""单方事故轨迹检测与确定性形态（撞固定物/翻车/追尾）。"""

from __future__ import annotations

from panoptes.models.evidence import (
    Evidence,
    InvalidReason,
    Measurement,
    MeasurementValidity,
    MeasurementVerdict,
    PostImpactCue,
)
from panoptes.perception.single_party import (
    SinglePartyImpact,
    detect_single_party_impact,
)
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality


def _track(track_id: int, class_name: str, boxes: list[tuple[float, float, float, float]],
           *, fps: float = 10.0) -> RoadUserTrack:
    frames = [
        RoadUserFrame(t_s=i / fps, frame_index=i, bbox=[*box], score=0.9)
        for i, box in enumerate(boxes)
    ]
    return RoadUserTrack(
        track_id=track_id, **{"class": class_name},
        t_start=frames[0].t_s, t_end=frames[-1].t_s, frames=frames,
        quality=TrackQuality(detection_support=0.9),
        source_model="yolox_s", scene_route_id="fixed_intersection",
    )


def test_barrier_impact_detected_on_sharp_heading_change():
    boxes = []
    for i in range(12):
        boxes.append((100.0 + 8.0 * i, 100.0, 40.0, 30.0))
    for i in range(12):
        boxes.append((196.0 + 2.0 * i, 100.0 + 10.0 * i, 40.0, 30.0))
    impact = detect_single_party_impact(
        [_track(1, "car", boxes)], t_start=0.0, t_end=2.4, fps=10.0
    )
    assert impact is not None
    assert impact.kind == "barrier"
    assert PostImpactCue.LOSS_OF_CONTROL in impact.cues
    m = impact.to_measurement()
    assert m.impact_kind == "barrier"
    assert m.collision_gate_passed is True
    assert m.validity is MeasurementValidity.VALID
    assert m.track_ids == [1]


def test_low_coverage_single_party_measurement_degrades_instead_of_raising():
    """覆盖不足必须降级为 invalid；构造 Measurement 不能抛 ValidationError。

    回归：真实任务里单方轨迹只有稀疏检出（coverage<0.70），旧的
    `to_measurement()` 仍写 validity=valid，Pydantic 直接让引擎退出码 1。
    """
    boxes = []
    for i in range(12):
        boxes.append((100.0 + 8.0 * i, 100.0, 40.0, 30.0))
    for i in range(12):
        boxes.append((196.0 + 2.0 * i, 100.0 + 10.0 * i, 40.0, 30.0))
    impact = SinglePartyImpact(
        track=_track(1, "car", boxes),
        kind="barrier",
        impact_time_s=1.2,
        confidence=0.8,
        track_coverage=0.55,
    )
    m = impact.to_measurement()
    assert m.validity is MeasurementValidity.INVALID
    assert m.invalid_reason is InvalidReason.INSUFFICIENT_TRACK_COVERAGE
    assert m.verdict is MeasurementVerdict.INVALID
    assert m.collision_gate_passed is False
    assert "0.55" in m.notes


def test_straight_moving_track_is_not_an_impact():
    boxes = [(100.0 + 3.0 * i, 100.0, 40.0, 30.0) for i in range(30)]
    assert detect_single_party_impact(
        [_track(2, "car", boxes)], t_start=0.0, t_end=3.0, fps=10.0
    ) is None


def test_parked_track_with_jitter_is_not_an_impact():
    # 路边停放车辆：框只抖动 1-2px，不能因为单帧跳变被判成失控。
    boxes = []
    for i in range(30):
        jitter = 1.5 if i % 2 else -1.5
        boxes.append((100.0 + jitter, 100.0, 40.0, 30.0))
    assert detect_single_party_impact(
        [_track(3, "truck", boxes)], t_start=0.0, t_end=3.0, fps=10.0
    ) is None


def test_rollover_aspect_collapse_detected():
    boxes = []
    for i in range(10):
        boxes.append((100.0 + 4.0 * i, 100.0, 50.0, 30.0))
    # 翻车：框变宽变矮、速度下降
    for _ in range(10):
        boxes.append((140.0, 110.0, 90.0, 12.0))
    impact = detect_single_party_impact(
        [_track(4, "car", boxes)], t_start=0.0, t_end=2.0, fps=10.0
    )
    assert impact is not None
    assert impact.kind == "rollover"
    assert PostImpactCue.FALL_ASPECT in impact.cues


def test_sustained_contact_is_strong_only_for_rear_end_geometry():
    def measurement(kind: str) -> Measurement:
        return Measurement(
            method="pixel_scan",
            verdict=MeasurementVerdict.COLLISION,
            gap_series=[0.0, 0.0],
            impact_detected=True,
            confidence=0.8,
            validity=MeasurementValidity.VALID,
            track_ids=[1, 2],
            pair_labels=["truck", "car"],
            track_coverage=0.9,
            identity_distinct=True,
            post_impact_cue=[PostImpactCue.SUSTAINED_CONTACT],
            impact_kind=kind,
        )

    assert measurement("rear_end").collision_gate_passed is True
    # 并排挤压/正常超车也会持续贴零；没有同车道前后车几何时不得 confirmed。
    assert measurement("vehicle_vehicle").collision_gate_passed is False


def test_deterministic_single_party_evidence_does_not_require_model_quote():
    boxes = []
    for i in range(12):
        boxes.append((100.0 + 8.0 * i, 100.0, 40.0, 30.0))
    for i in range(12):
        boxes.append((196.0 + 2.0 * i, 100.0 + 10.0 * i, 40.0, 30.0))
    impact = detect_single_party_impact(
        [_track(1, "car", boxes)], t_start=0.0, t_end=2.4, fps=10.0
    )
    assert impact is not None
    evidence = Evidence(frames=["frames/f_007_00s.jpg"], measurement=impact.to_measurement())
    assert evidence.is_complete is True
    assert "model_quotes" not in evidence.missing_parts
    plain = Evidence(
        frames=["x"],
        measurement=Measurement(method="pixel_scan", verdict=MeasurementVerdict.NEAR_MISS),
    )
    assert plain.is_complete is False
