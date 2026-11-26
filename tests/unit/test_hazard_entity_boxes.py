"""Hazard 实体框必须换算回源视频像素，不能把 640px 工作帧坐标直接交给 AR HUD。"""

from __future__ import annotations

from panoptes.models.profile import VideoProfile
from panoptes.pipeline.hazard_pipeline import _entity_from_event
from panoptes.smallmodel.types import SmallModelEvent, Track, TrackPoint


def test_entity_boxes_are_scaled_from_working_frame_to_source():
    profile = VideoProfile(
        video_id="v", path="x.mp4", n_frames=100, fps=10.0, width=1280, height=720,
    )
    event = SmallModelEvent(
        type_id="wrong_way",
        t_start=0.0,
        t_end=1.0,
        confidence=0.8,
        metric="bright_approach",
        tracks=[
            Track(
                track_id=1, label="car", source="yolox",
                points=[TrackPoint(
                    t_s=0.5, frame_index=5, bbox=(100.0, 50.0, 40.0, 20.0),
                    confidence=0.8,
                )],
            )
        ],
        metrics={
            "frame_w": 640, "frame_h": 360,
            "color_zh": "灰色", "color_en": "gray",
            "pos_zh": "画面中央", "pos_en": "center",
            "type_zh": "车辆", "type_en": "vehicle",
        },
    )

    entity = _entity_from_event(event, profile)

    assert entity is not None
    t_s, x, y, w, h = entity.bbox_track[0]
    assert t_s == 0.5
    assert (x, y, w, h) == (200.0, 100.0, 80.0, 40.0)
