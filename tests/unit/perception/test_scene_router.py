"""场景路由：运动统计 → 相机模式；判不出必须降级。"""

from __future__ import annotations

from panoptes.models.scene import CameraMode, DayNight
from panoptes.perception.scene import SceneStats, _classify, _day_night


def test_fixed_camera_by_low_flow_high_inliers():
    notes: list[str] = []
    stats = SceneStats(n_samples=20, flow_median_px=0.3, inlier_ratio=0.7)
    assert _classify(stats, notes) is CameraMode.FIXED
    assert notes


def test_dashcam_by_smooth_global_motion():
    notes: list[str] = []
    stats = SceneStats(
        n_samples=20, flow_median_px=4.0, inlier_ratio=0.6, translation_std_px=0.8
    )
    assert _classify(stats, notes) is CameraMode.DASHCAM


def test_handheld_by_jitter():
    notes: list[str] = []
    stats = SceneStats(
        n_samples=20, flow_median_px=4.0, inlier_ratio=0.6, translation_std_px=9.0
    )
    assert _classify(stats, notes) is CameraMode.HANDHELD


def test_ptz_by_zoom_change():
    notes: list[str] = []
    stats = SceneStats(
        n_samples=20, flow_median_px=3.0, inlier_ratio=0.6, zoom_ratio=1.12
    )
    assert _classify(stats, notes) is CameraMode.PTZ


def test_insufficient_samples_is_unknown_not_guessed():
    notes: list[str] = []
    assert _classify(SceneStats(n_samples=1), notes) is CameraMode.UNKNOWN
    assert notes


def test_day_night_thresholds():
    assert _day_night(20.0) is DayNight.NIGHT
    assert _day_night(70.0) is DayNight.DUSK
    assert _day_night(150.0) is DayNight.DAY
    assert _day_night(0.0) is DayNight.UNKNOWN
