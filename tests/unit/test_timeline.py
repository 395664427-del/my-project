"""011 单元：统一时间线的对齐假设与覆盖缺口。"""

from __future__ import annotations

import pytest

from panoptes.agent import timeline

pytestmark = pytest.mark.unit


def test_timeline_declares_unknown_alignment_without_capture_time() -> None:
    videos = [{"id": "v1", "name": "a.mp4", "duration_s": 60.0},
              {"id": "v2", "name": "b.mp4", "duration_s": 60.0}]
    result = timeline.build_timeline(videos, {
        "v1": [{"event_id": "e1", "name_zh": "碰撞", "name_en": "Collision",
                "t_start": 10.0, "t_end": 12.0, "severity": "high"}],
        "v2": [],
    })
    assert result["alignment"] == "unknown"
    assert result["counts"]["unaligned_videos"] == 2
    assert result["entries"][0]["wall_clock"] == ""
    assert all(a["note"]["zh"] for a in result["assumptions"])


def test_timeline_uses_capture_time_when_present() -> None:
    videos = [{"id": "v1", "name": "a.mp4", "duration_s": 60.0,
               "capture_time": "2026-10-23T08:00:00+08:00", "timezone": "Asia/Shanghai"}]
    result = timeline.build_timeline(videos, {
        "v1": [{"event_id": "e1", "name_zh": "碰撞", "name_en": "Collision",
                "t_start": 10.0, "t_end": 12.0}],
    })
    assert result["alignment"] == "exact"
    assert result["entries"][0]["wall_clock"].startswith("2026-10-23T08:00:00+08:00")
    assert result["assumptions"][0]["timezone"] == "Asia/Shanghai"


def test_timeline_orders_by_attachment_ordinal_not_video_id() -> None:
    """无拍摄时间时按附件段号排序，而非 video_id 字母序（容器多视频顺序错乱缺陷）。"""
    videos = [
        {"id": "vZ", "duration_s": 14.0, "source_ordinal": 1},
        {"id": "vA", "duration_s": 14.0, "source_ordinal": 2},
    ]
    result = timeline.build_timeline(videos, {
        "vZ": [{"event_id": "e1", "t_start": 1.0, "t_end": 2.0}],
        "vA": [{"event_id": "e2", "t_start": 1.0, "t_end": 2.0}],
    })
    assert [e["video_id"] for e in result["entries"]] == ["vZ", "vA"]


def test_timeline_without_ordinal_keeps_legacy_video_id_order() -> None:
    videos = [{"id": "vZ", "duration_s": 14.0}, {"id": "vA", "duration_s": 14.0}]
    result = timeline.build_timeline(videos, {
        "vZ": [{"event_id": "e1", "t_start": 1.0, "t_end": 2.0}],
        "vA": [{"event_id": "e2", "t_start": 1.0, "t_end": 2.0}],
    })
    assert [e["video_id"] for e in result["entries"]] == ["vA", "vZ"]


def test_gaps_and_unexplained_periods_distinguish_no_analysis() -> None:
    videos = [{"id": "v1", "name": "a.mp4", "duration_s": 100.0},
              {"id": "v2", "name": "b.mp4", "duration_s": 100.0}]
    gaps, unexplained = timeline.coverage_gaps(videos, {
        "v1": [{"t_start": 40.0, "t_end": 50.0}],
    })
    v2_gap = next(g for g in gaps if g["video_id"] == "v2")
    assert v2_gap["reason"] == "no_analyzed_events"
    assert any(u["video_id"] == "v1" and u["start_s"] == 0.0 for u in unexplained)
    assert all("覆盖" in u["note"]["zh"] for u in unexplained)
