"""T079：长视频窗口与采样——帧预算不随时长爆炸。"""

from __future__ import annotations

from panoptes.agent.reasoning import observe


def test_frame_budget_is_capped_across_many_windows() -> None:
    windows = [{"start_s": index * 60.0, "end_s": index * 60.0 + 60.0,
                "mode": "fine"} for index in range(45)]
    allocations = observe.distribute_frames(windows, max_frames=45)
    assert sum(count for _window, count in allocations) == 45
    assert all(count >= 1 for _window, count in allocations)


def test_long_video_windows_each_get_at_least_one_frame() -> None:
    windows = [{"start_s": 0.0, "end_s": 600.0, "mode": "fine"},
               {"start_s": 1800.0, "end_s": 1860.0, "mode": "fine"}]
    allocations = observe.distribute_frames(windows, max_frames=12)
    assert sum(count for _window, count in allocations) == 12
    assert allocations[0][1] > allocations[1][1]


def test_frame_times_stay_inside_window() -> None:
    times = observe.frame_times_for({"start_s": 100.0, "end_s": 130.0}, 5)
    assert len(times) == 5
    assert all(100.0 < t < 130.0 for t in times)
    assert times == sorted(times)


def test_static_long_window_does_not_ask_for_more_than_budget() -> None:
    allocations = observe.distribute_frames(
        [{"start_s": 0.0, "end_s": 2700.0, "mode": "fine"}], max_frames=9)
    assert sum(count for _window, count in allocations) == 9


def test_empty_window_list_is_safe() -> None:
    assert observe.distribute_frames([], max_frames=10) == []
