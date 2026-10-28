from panoptes.agent.reasoning.measurements import dwell_intervals, intrusion_intervals, unique_track_count


def tracks():
    return [{"track_id": "tr_1", "class": "vehicle", "points": [
        {"t_s": 0.0, "x": 10.0, "y": 10.0},
        {"t_s": 2.0, "x": 10.2, "y": 10.1},
        {"t_s": 4.0, "x": 10.1, "y": 10.2},
    ]}, {"track_id": "tr_2", "class": "vehicle", "points": [
        {"t_s": 0.0, "x": 50.0, "y": 50.0}, {"t_s": 1.0, "x": 80.0, "y": 80.0}]}]


def test_count_uses_unique_tracks_not_frame_sum() -> None:
    assert unique_track_count(tracks(), class_name="vehicle") == 2


def test_dwell_uses_strict_user_threshold() -> None:
    assert dwell_intervals(tracks(), threshold_s=3.0, operator="gt", max_displacement=1.0)[0]["duration_s"] == 4.0
    assert dwell_intervals(tracks(), threshold_s=4.0, operator="gt", max_displacement=1.0) == []
    assert dwell_intervals(tracks(), threshold_s=4.0, operator="gte", max_displacement=1.0)


def test_roi_entry_is_geometric_and_timed() -> None:
    result = intrusion_intervals(tracks(), polygon=[[0, 0], [20, 0], [20, 20], [0, 20]])
    assert result[0]["track_id"] == "tr_1"
    assert result[0]["start_s"] == 0.0
    assert result[0]["end_s"] == 4.0
    assert len(result) == 1
