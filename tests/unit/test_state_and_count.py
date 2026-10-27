"""T070：状态变化与计数——颜色、变化点、去重、遮挡、短时丢失。"""

from __future__ import annotations

from panoptes.agent.reasoning import count
from panoptes.perception import state


def test_color_classification() -> None:
    assert state.classify_color((230, 30, 30)) == "red"
    assert state.classify_color((30, 220, 40)) == "green"
    assert state.classify_color((10, 10, 10)) == "black"


def test_state_change_detected_with_before_and_after() -> None:
    series = [(0.0, (220, 40, 40)), (1.0, (222, 40, 40)),
              (2.0, (40, 210, 60)), (3.0, (40, 210, 60))]
    result = state.detect_changes(series, threshold=45.0)
    assert len(result.changes) == 1
    change = result.changes[0]
    assert change.t_s == 2.0
    assert change.before == "red"
    assert change.after == "green"


def test_static_series_has_no_change() -> None:
    result = state.detect_changes([(0.0, (10, 10, 10)), (1.0, (12, 12, 12))])
    assert result.changes == []
    assert "no_significant_change" in result.notes


def test_count_tracks_deduplicates_ids() -> None:
    tracks = [
        {"track_id": 1, "t_start": 0.0, "t_end": 5.0},
        {"track_id": 1, "t_start": 10.0, "t_end": 12.0},
        {"track_id": 2, "t_start": 0.0, "t_end": 4.0},
    ]
    result = count.count_tracks(tracks)
    assert result.confirmed == 2
    assert result.exact is True


def test_identity_ambiguity_returns_range_not_number() -> None:
    tracks = [
        {"track_id": 1, "t_start": 0.0, "t_end": 10.0, "label": "car",
         "identity_ambiguous": True},
        {"track_id": 2, "t_start": 1.0, "t_end": 9.0, "label": "car"},
    ]
    result = count.count_tracks(tracks)
    assert result.confirmed is None
    assert result.range is not None
    assert result.identity_ambiguous is True


def test_occlusion_returns_range() -> None:
    result = count.count_tracks([{"track_id": 1, "t_start": 0, "t_end": 5}],
                                occlusions=1)
    assert result.confirmed is None
    assert result.range == [0, 2]


def test_frame_counts_give_range_when_inconsistent() -> None:
    result = count.count_from_texts(["画面里有 3 辆车", "画面里有 5 辆车"])
    assert result.confirmed is None
    assert result.range == [3, 5]


def test_frame_counts_agree_gives_median() -> None:
    result = count.count_from_texts(["4 辆车", "4 辆车"])
    assert result.confirmed == 4
