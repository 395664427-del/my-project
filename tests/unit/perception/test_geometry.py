"""几何：单应、米制、TTC/PET、scale-TTC 的诚实边界。"""

from __future__ import annotations

import numpy as np

from panoptes.perception.geometry import (
    build_calibration,
    default_calibration,
    pair_geometry,
    scale_ttc,
)
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality


def _track(tid, bboxes, *, cls="car", fps=10.0):
    return RoadUserTrack(
        track_id=tid,
        **{"class": cls},
        t_start=0.0,
        t_end=(len(bboxes) - 1) / fps,
        frames=[
            RoadUserFrame(t_s=i / fps, frame_index=i, bbox=list(b), score=0.9)
            for i, b in enumerate(bboxes)
        ],
        quality=TrackQuality(
            detection_support=0.9, lost_frames=0, identity_stability=1.0,
            scale_jump_count=0, id_switch_suspects=0,
        ),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )


def test_ground_homography_metric_valid():
    # 100px = 10m 的简单缩放（单应可用 4 点拟合）
    cal = build_calibration(
        {
            "method": "ground_homography",
            "control_points": [
                {"image_xy": [0, 0], "world_xy": [0, 0]},
                {"image_xy": [100, 0], "world_xy": [10, 0]},
                {"image_xy": [0, 100], "world_xy": [0, 10]},
                {"image_xy": [100, 100], "world_xy": [10, 10]},
            ],
        }
    )
    assert cal.metric_valid is True
    assert cal.reprojection_error_px is not None and cal.reprojection_error_px < 1e-6


def test_scale_ttc_is_never_metric():
    cal = default_calibration("dashcam")
    assert cal.method == "scale_ttc"
    assert cal.metric_valid is False
    assert cal.notes


def test_pair_geometry_reports_metric_gap_only_when_valid():
    cal = build_calibration(
        {
            "method": "ground_homography",
            "control_points": [
                {"image_xy": [0, 0], "world_xy": [0, 0]},
                {"image_xy": [100, 0], "world_xy": [10, 0]},
                {"image_xy": [0, 100], "world_xy": [0, 10]},
                {"image_xy": [100, 100], "world_xy": [10, 10]},
            ],
        }
    )
    a = _track(1, [(0, 50, 200, 40), (0, 50, 200, 40)])
    b = _track(2, [(110, 50, 200, 40), (110, 50, 200, 40)])
    geo = pair_geometry(a, b, cal, fps=10.0)
    assert geo.metric_valid is True
    assert geo.gap_min_m is not None

    dash = default_calibration("dashcam")
    geo2 = pair_geometry(a, b, dash, fps=10.0)
    assert geo2.metric_valid is False
    assert geo2.gap_min_m is None
    assert geo2.gap_min_px is not None


def test_scale_ttc_requires_growth():
    growing = _track(3, [(0, 0, 20, 20 + i * 3) for i in range(8)])
    shrinking = _track(4, [(0, 0, 20, 50 - i * 3) for i in range(8)])
    assert scale_ttc(growing, fps=10.0) is not None
    assert scale_ttc(shrinking, fps=10.0) is None


def test_ground_plane_consistency_rejects_different_depth():
    """不同车道的目标接地点高度差大，二维框重叠不能当作接触。"""
    from panoptes.perception.geometry import ground_plane_consistency

    near = _track(1, [(100, 100, 60, 50)] * 5)
    same_lane = _track(2, [(200, 105, 60, 50)] * 5)
    other_lane = _track(3, [(200, 250, 60, 50)] * 5)
    idx = list(range(5))
    assert ground_plane_consistency(near, same_lane, idx)["consistent"] is True
    far = ground_plane_consistency(near, other_lane, idx)
    assert far["consistent"] is False
    assert far["ratio"] is not None and far["ratio"] > 0.30
