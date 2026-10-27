"""运动责任：静止车辆旁走过的行人、两名行人互相走近，都不是交通碰撞。"""

from __future__ import annotations

from panoptes.perception.motion import motion_responsibility_ok, track_motion_role
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality


def _track(tid, cls, x0, x1, *, n=10):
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
                bbox=[x0 + (x1 - x0) * i / span, 100, 60, 50],
                score=0.9,
            )
            for i in range(n)
        ],
        quality=TrackQuality(detection_support=0.9),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )


def test_pedestrian_walking_past_parked_car_is_not_responsible():
    parked = _track(1, "car", 100, 100)
    walker = _track(2, "person", 300, 140)
    assert motion_responsibility_ok(parked, walker) is False


def test_moving_car_toward_pedestrian_is_responsible():
    car = _track(1, "car", 300, 140)
    walker = _track(2, "person", 100, 100)
    assert motion_responsibility_ok(car, walker) is True


def test_two_pedestrians_are_not_a_traffic_collision():
    a = _track(1, "person", 100, 160)
    b = _track(2, "person", 300, 240)
    assert motion_responsibility_ok(a, b) is False


def test_fallen_person_allows_two_person_pair():
    a = _track(1, "fallen_person", 100, 120)
    b = _track(2, "person", 300, 240)
    assert motion_responsibility_ok(a, b) is True


def test_two_cars_one_moving_is_responsible():
    a = _track(1, "car", 100, 100)
    b = _track(2, "car", 300, 140)
    assert motion_responsibility_ok(a, b) is True


def test_track_motion_role_distinguishes_parked_and_moving_vehicle():
    parked = _track(1, "car", 100, 102)
    moving = _track(2, "car", 300, 140)
    assert track_motion_role(parked) == "stationary"
    assert track_motion_role(moving) == "moving"


def test_track_motion_role_uses_pre_contact_window():
    # 先静止、后移动：接触时刻在 0.6s 时应判为静止，不能被碰撞后的位移带偏。
    track = RoadUserTrack(
        track_id=1,
        **{"class": "car"},
        t_start=0.0,
        t_end=0.9,
        frames=[
            RoadUserFrame(t_s=i / 10.0, frame_index=i,
                          bbox=[100 if i <= 6 else 100 + (i - 6) * 40, 100, 60, 50],
                          score=0.9)
            for i in range(10)
        ],
        quality=TrackQuality(detection_support=0.9),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )
    assert track_motion_role(track, until_t=0.6) == "stationary"
    assert track_motion_role(track, until_t=0.9) == "moving"


def test_track_motion_role_unknown_for_single_frame():
    track = _track(1, "car", 100, 100, n=1)
    assert track_motion_role(track) == "unknown"
