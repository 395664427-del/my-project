"""US5：报告必须解释场景/标定/有效性；invalid 不得写成“未接触/无事故”。"""

from __future__ import annotations

from panoptes.models.budget import BudgetLedger
from panoptes.models.event import (
    ConfirmationState,
    Event,
    EventLabel,
    EventType,
    PerceptionSummary,
    Severity,
)
from panoptes.models.evidence import (
    Evidence,
    InvalidReason,
    Measurement,
    MeasurementValidity,
    MeasurementVerdict,
    PostImpactCue,
)
from panoptes.models.profile import AnalysisPlan, VideoProfile
from panoptes.models.report import Report
from panoptes.models.scene import (
    CalibrationStatus,
    CameraMode,
    SceneProfile,
    SceneType,
)
from panoptes.pipeline import p6_report


def _profile() -> VideoProfile:
    return VideoProfile(
        video_id="v1", path="v1.mp4", n_frames=300, fps=30,
        width=1280, height=720,
    )


def _plan(scene: SceneProfile) -> AnalysisPlan:
    return AnalysisPlan(window_s=5, stride_s=2, fps=10, width=640, scene_profile=scene)


def _scene() -> SceneProfile:
    return SceneProfile(
        route_id="fixed_intersection", camera_mode=CameraMode.FIXED,
        scene_type=SceneType.INTERSECTION, width=1280, height=720,
        calibration_status=CalibrationStatus.VALID, confidence=0.8,
        notes=["unit"],
    )


def _event(*, invalid: bool) -> Event:
    if invalid:
        m = Measurement(
            method="pixel_scan", verdict=MeasurementVerdict.INVALID,
            validity=MeasurementValidity.INVALID,
            invalid_reason=InvalidReason.IDENTITY_NOT_DISTINCT,
            confidence=0.0, notes="两张掩码重合",
        )
        state = ConfirmationState.SUSPECTED
    else:
        m = Measurement(
            method="ground_homography", verdict=MeasurementVerdict.COLLISION,
            gap_series=[20.0, 0.0], gap_px_min=0.0, gap_px_end=0.0,
            impact_detected=True, confidence=0.8,
            validity=MeasurementValidity.VALID,
            track_ids=[1, 2], metric_valid=True, metric_gap_min_m=0.0,
            track_coverage=0.9, identity_distinct=True,
            post_impact_cue=[PostImpactCue.DECELERATION, PostImpactCue.STOP],
        )
        state = ConfirmationState.CONFIRMED
    p = PerceptionSummary(
        scene_route_id="fixed_intersection", camera_mode=CameraMode.FIXED,
        scene_type=SceneType.INTERSECTION,
        calibration_status=CalibrationStatus.VALID,
        measurement_validity=m.validity, invalid_reason=m.invalid_reason,
        track_ids=[1, 2], gap_min_px=m.gap_px_min,
        gap_min_m=m.metric_gap_min_m, post_impact_cue=list(m.post_impact_cue),
        perception_ref="perception.json",
    )
    return Event(
        event_id="evt_001", video_id="v1", type=EventType.COLLISION,
        severity=Severity.HIGH, label=EventLabel.EVENT,
        t_start=1.0, t_end=4.0, t_contact_est=2.5, entities=[],
        evidence=Evidence(
            frames=["frames/f_001s.jpg"], measurement=m,
            model_quotes=["两车发生接触（v-gap@1.1）"],
        ),
        perception=p, confidence=0.8, rationale="unit", human_review=True,
        state=state, name_zh="碰撞", name_en="Collision",
        guidance_zh="建议人工复核", guidance_en="Recommend human review",
    )


def _report(event: Event, scene: SceneProfile) -> Report:
    return Report(
        lang="zh", profile=_profile(), plan=_plan(scene),
        events=[event],
        ledger=BudgetLedger(
            video_duration_s=10.0, max_calls_per_minute=40,
            max_input_tokens_per_minute=400000,
        ),
        scenario_pack="traffic@1.0",
    )


def test_confirmed_report_shows_scene_calibration_and_cues():
    scene = _scene()
    md = p6_report.render_markdown(_report(_event(invalid=False), scene), lang="zh")
    assert "场景与标定" in md
    assert "测量有效性" in md
    assert "测量有效" in md
    assert "碰撞后证据" in md
    assert "急减速" in md or "停止" in md


def test_invalid_measurement_is_not_reported_as_no_contact():
    scene = _scene()
    md = p6_report.render_markdown(_report(_event(invalid=True), scene), lang="zh")
    assert "测量无效，无法判定是否接触" in md
    assert "身份不可分" in md
    assert "这不是「未接触/无事故」" in md
    assert "结论：未接触" not in md
    assert "结论：无事故" not in md
