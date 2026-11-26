"""043 T074: real cross-window tracklets, breaks and per-track actions."""
from __future__ import annotations

import numpy as np
import pytest

from panoptes.agent.tools import track as track_tool


def _frames(count: int) -> list[np.ndarray]:
    return [np.zeros((32, 48), dtype=np.uint8) for _ in range(count)]


def _det(x: float = 4.0, *, label: str = "sports ball") -> dict:
    return {"label": label, "confidence": 0.9, "bbox": (x, 4.0, 4.0, 4.0)}


def _track(track_id: int, xs: list[float], *, breaks=None, identity_valid=True) -> dict:
    return {
        "track_id": track_id,
        "class_name": "sports ball",
        "candidate_entity_id": f"ent_candidate_{track_id}",
        "identity_valid": identity_valid,
        "boxes": [{
            "t": index / 10,
            "frame_index": index,
            "x1": x,
            "y1": 4.0,
            "x2": x + 4.0,
            "y2": 8.0,
            "score": 0.9,
        } for index, x in enumerate(xs)],
        "track_breaks": list(breaks or []),
        "breaks": list(breaks or []),
    }


def test_cross_window_calls_reuse_real_track_id_and_global_frame_indices() -> None:
    tracker = track_tool.create_tracker(gmc=False)
    first = track_tool.track_window(
        _frames(2), detections=[[_det()], [_det()]], span=(0.0, 0.1),
        fps=10, tracker=tracker, finish=False,
    )
    second = track_tool.track_window(
        _frames(2), detections=[[_det()], [_det()]], span=(1.0, 1.1),
        fps=10, tracker=tracker, finish=False,
    )

    assert first["tracks"][0]["track_id"] == second["tracks"][0]["track_id"]
    assert first["unique_track_count"] == second["unique_track_count"] == 1
    points = second["tracks"][0]["boxes"]
    assert [point["t"] for point in points] == [0.0, 0.1, 1.0, 1.1]
    assert len({point["frame_index"] for point in points}) == 4
    assert second["tracks"][0]["window_boxes"] == points[-2:]
    assert any(item["reason_code"] == "inferred_recovery"
               for item in second["tracks"][0]["track_breaks"])


def test_occlusion_gap_has_explicit_nonvisible_break_and_no_fabricated_points() -> None:
    result = track_tool.track_window(
        _frames(5), detections=[[_det()], [_det()], [], [], [_det()]],
        fps=10, gmc=False,
    )
    track = result["tracks"][0]
    assert [point["t"] for point in track["boxes"]] == [0.0, 0.1, 0.4]
    gap = next(item for item in track["track_breaks"]
               if item["reason"] == "occlusion_gap")
    assert gap["reason_code"] == "occluded"
    assert gap["visibility"] == "occluded"
    assert gap["continuous_visible"] is False
    assert result["track_breaks"]


def test_offscreen_and_inferred_recovery_are_distinct_break_states() -> None:
    result = track_tool.track_window(
        _frames(3), detections=[[_det()], [], [_det()]], fps=10, gmc=False,
        visibility_hints={1: {"reason_code": "offscreen", "from_s": 0.0, "to_s": 0.2}},
    )
    track = result["tracks"][0]
    offscreen = next(item for item in track["track_breaks"]
                     if item["reason_code"] == "offscreen")
    assert offscreen["source"] == "observed"
    assert offscreen["continuous_visible"] is False
    recovery = next(item for item in track["track_breaks"]
                    if item["reason_code"] == "inferred_recovery")
    assert recovery["source"] == "inferred"
    assert recovery["continuous_visible"] is False


def test_id_switch_is_rejected_and_cannot_create_action_instances() -> None:
    result = track_tool.track_window(
        _frames(3), detections=[[_det(0.0)], [_det(8.0)], [_det(0.0)]],
        fps=10, gmc=False,
        id_switches=[{"track_id": 1, "from_s": 0.0, "to_s": 0.2}],
    )
    track = result["tracks"][0]
    assert track["identity_valid"] is False
    assert track["id_switch_rejected"] is True
    assert any(item["reason_code"] == "id_switch_rejected"
               for item in result["merge_rejected"])
    actions = track_tool.direction_reversal_instances([track])
    assert actions["count"] == 0
    assert actions["instances"] == []
    assert actions["rejected"][0]["reason_code"] == "id_switch_rejected"


def test_reversals_are_computed_per_track_without_cross_track_instances() -> None:
    left = _track(11, [0.0, 12.0, 0.0])
    right = _track(22, [100.0, 80.0, 100.0])
    stationary = _track(33, [50.0, 50.0])

    result = track_tool.direction_reversal_instances([left, right, stationary])

    assert result["count"] == 2
    assert {item["track_id"] for item in result["instances"]} == {11, 22}
    assert all(item["instance_id"].startswith(("inst_rev_11_", "inst_rev_22_"))
               for item in result["instances"])
    assert result["cross_track_instance_count"] == 0


def test_repeated_action_cannot_cross_an_occlusion_break() -> None:
    broken = _track(7, [0.0, 12.0, 0.0], breaks=[{
        "from_s": 0.1,
        "to_s": 0.2,
        "reason_code": "occluded",
        "continuous_visible": False,
    }])
    result = track_tool.direction_reversal_instances([broken])
    assert result["count"] == 0
    assert result["rejected"] == []


def test_track_pair_boxes_never_substitute_another_track() -> None:
    left = _track(1, [0.0, 1.0])
    right = _track(2, [20.0, 21.0])
    resolved = track_tool.resolve_track_pair(
        [left, right], entity_pair=["ent_candidate_1", "ent_candidate_2"],
    )
    assert resolved["valid"] is True
    aligned = track_tool.aligned_track_pair_boxes(resolved["tracks"])
    assert aligned[0][0]["track_id"] == aligned[1][0]["track_id"] == 1
    assert aligned[0][1]["track_id"] == aligned[1][1]["track_id"] == 2
    assert resolved["targets"][0]["role"] == "subject"


def test_geometry_id_switch_suspect_is_fail_closed_without_claiming_identity() -> None:
    changing_size = [
        [{"label": "person", "confidence": 0.9, "bbox": (0.0, 0.0, 4.0, 4.0)}],
        [{"label": "person", "confidence": 0.9, "bbox": (0.0, 0.0, 20.0, 20.0)}],
        [{"label": "person", "confidence": 0.9, "bbox": (0.0, 0.0, 4.0, 4.0)}],
    ]
    result = track_tool.track_window(
        _frames(3), detections=changing_size, fps=10, gmc=False,
    )
    track = result["tracks"][0]
    assert track["geometry_id_switch_suspects"] >= 1
    assert track["identity_valid"] is False
    assert track["id_switch_rejected"] is True
    assert track_tool.direction_reversal_instances([track])["count"] == 0


def test_invalid_id_switch_times_are_rejected_without_fabricating_recovery() -> None:
    with pytest.raises(ValueError, match="id switch"):
        track_tool.track_window(
            _frames(2), detections=[[_det()], [_det()]], fps=10, gmc=False,
            id_switches=[{"track_id": 1, "from_s": 0.2, "to_s": 0.1}],
        )
