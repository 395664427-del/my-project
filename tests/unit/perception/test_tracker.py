"""跟踪：两阶段关联、丢失缓冲、重识别、场景切换不跨切。"""

from __future__ import annotations

import numpy as np

from panoptes.perception.mot import MultiObjectTracker, tracks_to_models
from panoptes.smallmodel.types import Detection


def _det(label: str, bbox, score: float = 0.9, frame_index: int = 0) -> Detection:
    return Detection(
        t_s=frame_index / 10.0,
        frame_index=frame_index,
        label=label,
        confidence=score,
        bbox=tuple(float(v) for v in bbox),
        source="unit",
    )


def _frame(value: int = 0):
    return np.full((90, 160, 3), value, dtype=np.uint8)


def test_association_and_lost_recovery_keep_id():
    tracker = MultiObjectTracker(gmc=False)
    box = (20, 30, 40, 30)
    tracker.step(_frame(0), [_det("car", box, frame_index=0)], t_s=0.0, frame_index=0)
    tracker.step(_frame(0), [_det("car", (22, 30, 40, 30), frame_index=1)], t_s=0.1, frame_index=1)
    tid = tracker.active[0].track_id
    # 丢失 1.5s（超过 lost_buffer，但未超过 max_lost）
    for i in range(2, 17):
        tracker.step(_frame(0), [], t_s=i / 10.0, frame_index=i)
    assert tracker.store.tracks[0].track_id == tid
    # 重新出现但位置偏移：两阶段关联都接不上，走重识别；ID 必须保持
    tracker.step(_frame(0), [_det("car", (55, 30, 40, 30), frame_index=17)], t_s=1.7, frame_index=17)
    trk = tracker.store.tracks[0]
    assert trk.track_id == tid
    assert trk.reid_count >= 1
    assert trk.state.value in ("confirmed", "lost")


def test_low_conf_detection_sustains_track_during_occlusion():
    tracker = MultiObjectTracker(gmc=False, high_conf=0.5, low_conf=0.1)
    tracker.step(_frame(0), [_det("car", (20, 30, 40, 30), 0.9, 0)], t_s=0.0, frame_index=0)
    tracker.step(_frame(0), [_det("car", (21, 30, 40, 30), 0.9, 1)], t_s=0.1, frame_index=1)
    tracker.step(_frame(0), [_det("car", (22, 30, 40, 30), 0.2, 2)], t_s=0.2, frame_index=2)
    trk = tracker.store.tracks[0]
    assert trk.points[-1].score == 0.2
    assert trk.points[-1].detected is True


def test_scene_cut_resets_and_does_not_revive_old_track():
    tracker = MultiObjectTracker(gmc=False, scene_cut_threshold=0.4)
    tracker.step(_frame(0), [_det("car", (20, 30, 40, 30), 0.9, 0)], t_s=0.0, frame_index=0)
    old_id = tracker.store.tracks[0].track_id
    # 全白帧：直方图与上一帧完全错开 → 场景切换
    tracker.step(_frame(255), [_det("car", (20, 30, 40, 30), 0.9, 1)], t_s=0.1, frame_index=1)
    assert tracker.scene_cuts == 1
    ids = [t.track_id for t in tracker.store.tracks]
    assert old_id in ids
    assert any(i != old_id for i in ids), "场景切换后必须新建轨迹，不得复活旧轨迹"


def test_tracks_to_models_quality_and_previous_track_id():
    tracker = MultiObjectTracker(gmc=False)
    for i in range(5):
        tracker.step(_frame(0), [_det("person", (20 + i, 30, 20, 40), 0.9, i)], t_s=i / 10.0, frame_index=i)
    models = tracks_to_models(
        tracker.store.tracks, fps=10.0, source_model="unit", scene_route_id="fixed_intersection"
    )
    assert models
    m = models[0]
    assert m.class_name == "person"
    assert m.quality.detection_support == 1.0
    assert m.previous_track_id is None


def test_tracks_to_models_scales_workspace_boxes_to_source_pixels():
    """契约：RoadUserTrack.bbox 必须是源视频像素，不是 640px 工作帧坐标。"""
    tracker = MultiObjectTracker(gmc=False)
    tracker.step(_frame(0), [_det("car", (20, 30, 40, 30), 0.9, 0)], t_s=0.0, frame_index=0)
    tracker.step(_frame(0), [_det("car", (21, 30, 40, 30), 0.9, 1)], t_s=0.1, frame_index=1)

    models = tracks_to_models(
        tracker.store.tracks,
        fps=10.0,
        source_model="unit",
        scene_route_id="fixed_intersection",
        scale_x=2.0,
        scale_y=2.0,
    )

    assert models[0].frames[0].bbox == [40.0, 60.0, 80.0, 60.0]
