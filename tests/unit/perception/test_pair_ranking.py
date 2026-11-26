"""配对排序：优先"窗内真正接近"的目标对，而不是二维画面里挨得近的目标对。

jilin 固定机位回归：行人从停放车辆前走过（类别+VRU 加成）曾把真正的
轿车—MPV 碰撞对挤出 top-3；排序必须看接近过程，而不是只看最小框间隙。
"""

from __future__ import annotations

from panoptes.perception.features import rank_pairs
from panoptes.perception.types import RoadUserFrame, RoadUserTrack, TrackQuality


def _track(tid, boxes, *, cls="car", fps=10.0):
    return RoadUserTrack(
        track_id=tid,
        **{"class": cls},
        t_start=0.0,
        t_end=(len(boxes) - 1) / fps,
        frames=[
            RoadUserFrame(t_s=i / fps, frame_index=i, bbox=list(b), score=0.9)
            for i, b in enumerate(boxes)
        ],
        quality=TrackQuality(detection_support=0.95),
        source_model="unit",
        scene_route_id="fixed_intersection",
    )


def test_dynamic_contact_outranks_overlapping_parked_vru_pair():
    # 真实的接近对：后车从 x=360 驶向停放车辆 x=100，间隙在窗内归零。
    moving = _track(1, [
        [360, 100, 60, 40], [300, 100, 60, 40], [240, 100, 60, 40],
        [180, 100, 60, 40], [140, 100, 60, 40], [140, 100, 60, 40],
    ])
    parked = _track(2, [[100, 100, 60, 40]] * 6)
    # 干扰对：行人从同一辆停放车辆前走过，第一帧框就重叠；旧口径会给它
    # 类别 + VRU 加成，从而排在真正的碰撞对前面。
    person = _track(3, [
        [110, 120, 20, 40], [120, 120, 20, 40], [130, 120, 20, 40],
        [140, 120, 20, 40], [150, 120, 20, 40], [160, 120, 20, 40],
    ], cls="person")

    ranked = rank_pairs([moving, parked, person])
    top_ids = [tuple(sorted((a.track_id, b.track_id))) for a, b, _ in ranked]
    # 行人—停放车辆的重叠对不得压过真正的动态接触对（旧口径它会排第一）。
    assert top_ids[0] != (2, 3), f"重叠干扰对排到了第一：{top_ids}"
    assert top_ids.index((1, 2)) < top_ids.index((2, 3))


def test_two_parked_adjacent_cars_are_demoted():
    a = _track(1, [[100, 100, 60, 40]] * 6)
    b = _track(2, [[160, 100, 60, 40]] * 6)
    c = _track(3, [[360, 100, 60, 40], [300, 100, 60, 40], [240, 100, 60, 40],
                   [180, 100, 60, 40], [160, 100, 60, 40], [160, 100, 60, 40]])
    ranked = rank_pairs([a, b, c])
    top_ids = [tuple(sorted((x.track_id, y.track_id))) for x, y, _ in ranked]
    assert top_ids[0] == (1, 3)
    assert top_ids.index((1, 2)) > 0


def test_pair_still_visible_after_contact_outranks_tail_contact():
    """jilin 回归：驶过时框擦到、随后目标消失的配对，不得压过真正相撞的配对。"""
    moving = _track(1, [
        [300, 100, 60, 40], [240, 100, 60, 40], [180, 100, 60, 40],
        [140, 100, 60, 40], [100, 100, 60, 40],
    ] + [[100, 100, 60, 40]] * 15)
    # 仅共同可见到接触时刻的停放车（"擦身而过"后被遮挡/丢失）
    tail = _track(2, [[100, 100, 60, 40]] * 5)
    # 碰撞后仍持续可见的停放车（真正被撞的一方）
    visible = _track(3, [[100, 100, 60, 40]] * 20)

    ranked = rank_pairs([moving, tail, visible])
    top_ids = [tuple(sorted((a.track_id, b.track_id))) for a, b, _ in ranked]
    assert top_ids[0] == (1, 3), top_ids
    assert top_ids.index((1, 3)) < top_ids.index((1, 2))
