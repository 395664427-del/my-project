"""覆盖计算：不相交、并集等于 scope、增量范围。"""

from __future__ import annotations

import pytest

from panoptes.agent.reasoning import coverage


def test_build_coverage_declares_scanned_and_unscanned() -> None:
    report = coverage.build_coverage(
        level="A2", video_ids=["v1"], duration_s=60.0,
        fine_ranges=[{"start_s": 0.0, "end_s": 20.0, "mode": "fine"}],
        index_ranges=[{"start_s": 20.0, "end_s": 60.0}],
        watched_frames=10,
        sampling={"method": "segment_keyframes_v1", "fps": 1.0, "max_frames": 45},
        index_version="free_segment_v1", sufficient=False)
    data = report.as_dict()
    assert data["scanned_ranges"] == [
        {"start_s": 0.0, "end_s": 20.0, "mode": "fine"},
        {"start_s": 20.0, "end_s": 60.0, "mode": "index_only"},
    ]
    assert data["unscanned_ranges"] == []
    assert data["sufficient"] is False


def test_missing_index_leaves_unscanned_ranges() -> None:
    report = coverage.build_coverage(
        level="A2", video_ids=["v1"], duration_s=60.0,
        fine_ranges=[{"start_s": 10.0, "end_s": 20.0, "mode": "fine"}],
        index_ranges=[], watched_frames=4,
        sampling={"method": "none", "fps": 1.0, "max_frames": 45},
        index_version="none", sufficient=False)
    assert report.as_dict()["unscanned_ranges"] == [
        {"start_s": 0.0, "end_s": 10.0, "mode": "fine"},
        {"start_s": 20.0, "end_s": 60.0, "mode": "fine"},
    ]


def test_validate_rejects_overlap_between_scanned_and_unscanned() -> None:
    with pytest.raises(coverage.CoverageError):
        coverage.validate({
            "scope": {"time": {"start_s": 0.0, "end_s": 10.0}},
            "scanned_ranges": [{"start_s": 0.0, "end_s": 8.0, "mode": "fine"}],
            "unscanned_ranges": [{"start_s": 5.0, "end_s": 10.0, "mode": "fine"}],
        })


def test_validate_rejects_coverage_gap() -> None:
    with pytest.raises(coverage.CoverageError):
        coverage.validate({
            "scope": {"time": {"start_s": 0.0, "end_s": 10.0}},
            "scanned_ranges": [{"start_s": 0.0, "end_s": 4.0, "mode": "fine"}],
            "unscanned_ranges": [{"start_s": 6.0, "end_s": 10.0, "mode": "fine"}],
        })


def test_fine_mode_wins_only_where_it_overlaps() -> None:
    normalized = coverage.normalize_ranges([
        {"start_s": 0.0, "end_s": 10.0, "mode": "index_only"},
        {"start_s": 3.0, "end_s": 7.0, "mode": "fine"},
    ])
    # 细看只覆盖 3–7；两端仍只是索引，不能把整段算成细看。
    assert normalized == [
        {"start_s": 0.0, "end_s": 3.0, "mode": "index_only"},
        {"start_s": 3.0, "end_s": 7.0, "mode": "fine"},
        {"start_s": 7.0, "end_s": 10.0, "mode": "index_only"},
    ]


def test_increment_ranges_returns_only_unseen() -> None:
    previous = [{"start_s": 0.0, "end_s": 20.0, "mode": "fine"}]
    unseen = coverage.increment_ranges(previous, start_s=0.0, end_s=30.0)
    assert unseen == [{"start_s": 20.0, "end_s": 30.0, "mode": "fine"}]


def test_sub_millisecond_duration_tail_does_not_break_coverage() -> None:
    """12.733333s 的视频按 3 位小数发布区间，不能把最后 0.3ms 误判成未覆盖。"""
    report = coverage.build_coverage(
        level="A2", video_ids=["v1"], duration_s=12.733333333333333,
        fine_ranges=[{"start_s": 0.0, "end_s": 12.733, "mode": "fine"}],
        sampling={"method": "none", "fps": 1.0, "max_frames": 4},
        index_version="none", sufficient=False)
    data = report.as_dict()
    assert data["scope"]["time"]["end_s"] == 12.733
    assert data["unscanned_ranges"] == []


def test_real_tail_gap_is_preserved() -> None:
    report = coverage.build_coverage(
        level="A2", video_ids=["v1"], duration_s=12.733,
        fine_ranges=[{"start_s": 0.0, "end_s": 12.7, "mode": "fine"}],
        sampling={"method": "none", "fps": 1.0, "max_frames": 4},
        index_version="none", sufficient=False)
    assert report.as_dict()["unscanned_ranges"] == [
        {"start_s": 12.7, "end_s": 12.733, "mode": "fine"},
    ]


def test_counts_and_statement_are_consistent() -> None:
    report = coverage.build_coverage(
        level="A2", video_ids=["v1"], duration_s=30.0,
        fine_ranges=[{"start_s": 0.0, "end_s": 10.0}],
        index_ranges=[{"start_s": 10.0, "end_s": 20.0}],
        sampling={"method": "m", "fps": 1.0, "max_frames": 45},
        index_version="v1", sufficient=True).as_dict()
    data = coverage.counts(report)
    assert data["fine"]["seconds"] == 10.0
    assert data["index_only"]["seconds"] == 10.0
    assert data["unscanned"]["seconds"] == 10.0
    assert "未查看 1 段" in coverage.statement(report, "zh")
    assert "unviewed" in coverage.statement(report, "en")
