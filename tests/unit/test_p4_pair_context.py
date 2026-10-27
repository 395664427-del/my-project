"""L4 轨迹对上下文：pair_labels / track_motion 必须由测量对象写入事件证据。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.models.evidence import Measurement, MeasurementVerdict
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality
from panoptes.pipeline.p4_measure import _attach_pair_context


def _track(tid: int, cls: str, x0: float, x1: float, *, n: int = 10) -> RoadUserTrack:
    span = (n - 1) or 1
    return RoadUserTrack(
        track_id=tid,
        **{"class": cls},
        t_start=0.0,
        t_end=(n - 1) / 10.0,
        frames=[
            RoadUserFrame(
                t_s=i / 10.0,
                frame_index=i,
                bbox=[x0 + (x1 - x0) * i / span, 100.0, 60.0, 50.0],
                score=0.9,
            )
            for i in range(n)
        ],
        quality=TrackQuality(detection_support=0.9),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )


def test_attach_pair_context_uses_selected_tracks_not_model_text():
    measurement = Measurement(
        method="pixel_scan", verdict=MeasurementVerdict.COLLISION
    )
    parked = _track(1, "car", 100.0, 102.0)
    moving = _track(2, "car", 300.0, 140.0)
    outcome = SimpleNamespace(
        tracks=[parked, moving],
        decision=SimpleNamespace(t_contact_est=1.0),
        contact=None,
    )

    _attach_pair_context(measurement, outcome)

    assert measurement.pair_labels == ["car", "car"]
    assert measurement.track_motion == ["stationary", "moving"]
