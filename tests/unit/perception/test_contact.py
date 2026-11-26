"""接触验证：掩码间隙、身份可分、覆盖不足、倒地线索。"""

from __future__ import annotations

import numpy as np

from panoptes.models.evidence import InvalidReason, MeasurementValidity
from panoptes.perception.contact import (
    IDENTITY_OVERLAP,
    _fall_aspect,
    _mask_overlap,
    _median_smooth,
    analyze_pair,
)
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality
from panoptes.signals.gap_scan import mask_gap


def _track(tid, boxes, *, cls="car", support=0.9, fps=10.0):
    return RoadUserTrack(
        track_id=tid,
        **{"class": cls},
        t_start=0.0,
        t_end=(len(boxes) - 1) / fps,
        frames=[
            RoadUserFrame(t_s=i / fps, frame_index=i, bbox=list(b), score=0.9)
            for i, b in enumerate(boxes)
        ],
        quality=TrackQuality(
            detection_support=support,
            lost_frames=0,
            identity_stability=1.0,
            scale_jump_count=0,
            id_switch_suspects=0,
        ),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )


def test_mask_gap_zero_when_masks_touch():
    a = np.zeros((50, 80), dtype=np.uint8)
    b = np.zeros((50, 80), dtype=np.uint8)
    a[10:40, 5:30] = 1
    b[10:40, 30:55] = 1
    assert mask_gap(a, b) == 0.0


def test_mask_gap_returns_none_for_empty_mask():
    a = np.zeros((50, 80), dtype=np.uint8)
    b = np.zeros((50, 80), dtype=np.uint8)
    b[10:40, 30:55] = 1
    assert mask_gap(a, b) is None


def test_mask_overlap_detects_same_object():
    a = np.zeros((50, 80), dtype=np.uint8)
    b = np.zeros((50, 80), dtype=np.uint8)
    a[10:40, 10:40] = 1
    b[12:42, 12:42] = 1
    assert _mask_overlap(a, b) > IDENTITY_OVERLAP


def test_identical_boxes_yield_identity_invalid():
    frames = np.full((8, 90, 160, 3), 220, dtype=np.uint8)
    for i in range(8):
        frames[i, 30:70, 30:70] = 30
    boxes = [(30, 30, 40, 40)] * 8
    a = _track(1, boxes)
    b = _track(2, boxes)
    result = analyze_pair(
        frames, list(range(8)), a, b, sample_fps=10.0
    )
    assert result.validity is MeasurementValidity.INVALID
    assert result.invalid_reason is InvalidReason.IDENTITY_NOT_DISTINCT


def test_low_coverage_invalid_before_any_collision_claim():
    frames = np.full((8, 90, 160, 3), 220, dtype=np.uint8)
    boxes_a = [(10, 20, 40, 40)] * 8
    boxes_b = [(70, 20, 40, 40)] * 8
    a = _track(1, boxes_a, support=0.4)
    b = _track(2, boxes_b, support=0.4)
    result = analyze_pair(frames, list(range(8)), a, b, sample_fps=10.0)
    assert result.validity is MeasurementValidity.INVALID
    assert result.invalid_reason in (
        InvalidReason.INSUFFICIENT_TRACK_COVERAGE,
        InvalidReason.GAP_SCAN_DEGENERATE,
    )


def test_fall_aspect_detects_collapsed_rider():
    upright = [(10, 10, 20, 60)] * 4
    fallen = [(10, 40, 70, 20)] * 4
    trk = _track(1, upright + fallen, cls="rider")
    assert _fall_aspect(trk) is True


def test_median_smooth_is_deterministic():
    assert _median_smooth([0, 100, 0, 100, 0], 3) == [50.0, 0.0, 100.0, 0.0, 50.0]


def _gaps_track(tid, boxes, *, cls="car", fps=10.0):
    return _track(tid, boxes, cls=cls, fps=fps)


def test_approach_observed_from_separation_to_contact():
    """真正的事故形态：首帧明显分离，窗内收敛到零，且至少一方移动。"""
    from panoptes.perception.contact import _approach_observed

    a = _track(1, [[100, 100, 40, 40]] * 6)
    b = _track(2, [[300, 100, 40, 40], [260, 100, 40, 40], [220, 100, 40, 40],
                   [180, 100, 40, 40], [140, 100, 40, 40], [140, 100, 40, 40]])
    stats = _approach_observed([200.0, 160.0, 120.0, 80.0, 0.0, 0.0],
                               [0.0, 0.1, 0.2, 0.3, 0.4, 0.5], a, b)
    assert stats["observed"] is True
    assert stats["speed"] > 0


def test_start_touching_or_static_is_not_approach():
    """停放车辆并排、首帧就贴合：没有接近过程，不能当作接触。"""
    from panoptes.perception.contact import _approach_observed

    a = _track(1, [[100, 100, 40, 40]] * 6)
    b = _track(2, [[140, 100, 40, 40]] * 6)
    stats = _approach_observed([0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                               [0.0, 0.1, 0.2, 0.3, 0.4, 0.5], a, b)
    assert stats["observed"] is False


def test_approach_that_collapses_at_window_start_is_rejected():
    """首帧附近从分离跌到零多半是框抖动/掩码伪影，不作为接触。"""
    from panoptes.perception.contact import _approach_observed

    a = _track(1, [[100, 100, 40, 40]] * 6)
    b = _track(2, [[300, 100, 40, 40], [140, 100, 40, 40], [140, 100, 40, 40],
                   [140, 100, 40, 40], [140, 100, 40, 40], [140, 100, 40, 40]])
    stats = _approach_observed([30.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                               [0.0, 0.1, 0.2, 0.3, 0.4, 0.5], a, b)
    assert stats["observed"] is False


def test_impact_time_uses_max_deceleration_not_first_mask_zero():
    """掩码首次贴零会被阴影提前；冲击时刻取接触附近的最大减速度。"""
    from panoptes.perception.contact import _impact_time

    parked = _track(1, [[0, 0, 20, 20]] * 8)
    moving = _track(2, [
        [200, 0, 20, 20], [180, 0, 20, 20], [160, 0, 20, 20], [140, 0, 20, 20],
        [130, 0, 20, 20], [125, 0, 20, 20], [123, 0, 20, 20], [122, 0, 20, 20],
    ])
    impact = _impact_time(parked, moving, gap_time=0.3, fps=10.0)
    assert impact is not None
    assert 0.3 <= impact <= 0.6


def test_box_contact_time_is_first_zero_after_separation():
    """框间隙归零是接触时刻的直接几何证据，不能被掩码提前贴合带偏。"""
    from panoptes.perception.contact import _box_contact_time

    times = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6]
    assert _box_contact_time([30.0, 20.0, 10.0, 5.0, 1.0, 0.0, 0.0], times) == 0.4
    # 首帧就贴着（停放车辆并排）：没有"先分离"，不产生接触时刻
    assert _box_contact_time([0.0, 0.0, 0.0, 0.0], times[:4]) is None


def test_single_frame_mask_zero_needs_box_gap_confirmation():
    """摩托车擦碰常只贴合一帧；框间隙同刻也小才算冲击，否则按噪声拒绝。"""
    from panoptes.perception.contact import _gap_collapse_impact

    gaps = [56.0, 42.0, 14.0, 13.0, 20.0, 0.0, 14.0, 14.0]
    assert _gap_collapse_impact(gaps, sample_fps=12.0) is False
    assert _gap_collapse_impact(gaps, sample_fps=12.0, box_gap_ok=True) is True
