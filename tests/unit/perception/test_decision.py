"""决策：invalid 优先、confirmed 需全套证据、near-miss 不越权。"""

from __future__ import annotations

from panoptes.models.evidence import (
    InvalidReason,
    MeasurementValidity,
    PostImpactCue,
)
from panoptes.perception.contact import ContactResult
from panoptes.perception.decision import DecisionThresholds, decide
from panoptes.perception.features import PairFeatures
from panoptes.perception.geometry import PairGeometry, default_calibration


def _features(**overrides) -> PairFeatures:
    defaults = dict(
        track_a=1,
        track_b=2,
        class_a="car",
        class_b="motorcycle",
        t_start=1.0,
        t_end=3.0,
        common_frames=20,
        average_gap_px=30.0,
        min_gap_px=0.5,
        gap_closing_ratio=0.95,
        relative_speed_px_s=40.0,
        ttc_s=0.4,
        pet_s=0.3,
        heading_change_deg=10.0,
        track_quality=0.9,
        geometry=PairGeometry(
            gap_px_series=[30.0, 0.5],
            gap_m_series=[],
            gap_min_px=0.5,
            gap_end_px=0.5,
            gap_min_m=None,
            gap_end_m=None,
            ttc_min_s=0.4,
            pet_s=0.3,
            metric_valid=False,
            method="scale_ttc",
            notes=[],
        ),
    )
    defaults.update(overrides)
    return PairFeatures(**defaults)


def _contact(**overrides) -> ContactResult:
    defaults = dict(
        gap_series_px=[30.0, 10.0, 0.0],
        gap_min_px=0.0,
        gap_end_px=0.0,
        identity_distinct=True,
        track_coverage=0.9,
        degenerate_ratio=0.0,
        impact_detected=True,
        post_impact_cue=[PostImpactCue.DECELERATION, PostImpactCue.STOP],
        validity=MeasurementValidity.VALID,
        contact_index=2,
        sample_times=[1.0, 1.1, 1.2],
    )
    defaults.update(overrides)
    return ContactResult(**defaults)


def test_invalid_beats_any_gap_zero():
    dec = decide(
        _features(), _contact(validity=MeasurementValidity.INVALID,
                             invalid_reason=InvalidReason.IDENTITY_NOT_DISTINCT),
        default_calibration("dashcam"),
    )
    assert dec.measurement.validity is MeasurementValidity.INVALID
    assert dec.state.value == "measurement_invalid"
    assert dec.measurement.gap_min_px == 0.0


def test_gap_zero_without_strong_cue_is_near_miss():
    """没有强碰撞后证据（急减速/停止/倒地/抛洒物）：只能按险情登记。"""
    dec = decide(
        _features(), _contact(post_impact_cue=[]),
        default_calibration("dashcam"),
    )
    assert dec.state.value == "near_miss"


def test_full_evidence_confirms_collision():
    dec = decide(_features(), _contact(), default_calibration("dashcam"))
    assert dec.state.value == "confirmed_collision"
    assert dec.t_contact_est is not None
    assert dec.confidence >= 0.5


def test_low_coverage_cannot_confirm():
    dec = decide(
        _features(),
        _contact(
            track_coverage=0.6,
            validity=MeasurementValidity.INVALID,
            invalid_reason=InvalidReason.INSUFFICIENT_TRACK_COVERAGE,
        ),
        default_calibration("dashcam"),
    )
    assert dec.state.value == "measurement_invalid"


def test_far_gap_without_ttc_is_normal():
    dec = decide(
        _features(min_gap_px=90.0, gap_closing_ratio=0.05, ttc_s=None),
        _contact(gap_min_px=90.0, gap_series_px=[100.0, 90.0], impact_detected=False,
                 post_impact_cue=[]),
        default_calibration("dashcam"),
    )
    assert dec.state.value == "no_event"


def test_thresholds_come_from_caller():
    strict = DecisionThresholds(min_track_coverage=0.95, min_confidence=0.99)
    dec = decide(
        _features(), _contact(track_coverage=0.9), default_calibration("dashcam"),
        thresholds=strict,
    )
    assert dec.state.value != "confirmed_collision"


def test_no_approach_is_normal_not_near_miss():
    """二维重叠但窗内没有接近过程：不能登记为险情/碰撞。"""
    dec = decide(
        _features(),
        _contact(approach_observed=False, impact_detected=False, post_impact_cue=[]),
        default_calibration("dashcam"),
    )
    assert dec.state.value == "no_event"
    assert "no_approach_in_window" in dec.reason_codes


def test_yaw_only_does_not_confirm_collision():
    """仅偏航不足以定型：正常转弯也会偏航；按险情登记。"""
    dec = decide(
        _features(),
        _contact(post_impact_cue=[PostImpactCue.YAW_CHANGE]),
        default_calibration("dashcam"),
    )
    assert dec.state.value == "near_miss"


def test_ground_plane_mismatch_is_normal():
    """接地点高度差过大（不同纵深/车道）：二维重叠不能登记为险情。"""
    dec = decide(
        _features(),
        _contact(ground_plane_consistent=False, ground_plane_ratio=0.61),
        default_calibration("dashcam"),
    )
    assert dec.state.value == "no_event"
    assert "ground_plane_mismatch" in dec.reason_codes
