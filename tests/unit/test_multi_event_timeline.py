"""T084：多事件时间线不合并、保留间隔。"""

from __future__ import annotations

from panoptes.agent.reasoning import link


def test_two_events_with_long_gap_stay_separate() -> None:
    timeline = [
        {"t_start": 10.0, "t_end": 12.0, "event_ids": ["ev1"]},
        {"t_start": 1500.0, "t_end": 1503.0, "event_ids": ["ev2"]},
        {"t_start": 2600.0, "t_end": 2602.0, "event_ids": ["ev3"]},
    ]
    merged = link.merge_events(timeline)
    assert [item["event_ids"][0] for item in merged] == ["ev1", "ev2", "ev3"]
    assert merged[1]["t_start"] - merged[0]["t_end"] > 1000


def test_same_event_candidates_merge_but_keep_ids() -> None:
    merged = link.merge_events([
        {"t_start": 10.0, "t_end": 12.0, "event_ids": ["ev1"]},
        {"t_start": 11.0, "t_end": 13.0, "event_ids": ["ev1b"]},
    ])
    assert len(merged) == 1
    assert merged[0]["event_ids"] == ["ev1", "ev1b"]
    assert merged[0]["t_end"] == 13.0
