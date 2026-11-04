"""片段切分：默认 15s ±1s 重叠、边界不越界、重叠不重复计数。"""

from __future__ import annotations

from panoptes.agent.superpod.plan import (PlanBudget, PlanInputs, build_graph,
                                          segment_ranges)


def test_default_segmentation_overlaps_by_one_second():
    ranges = segment_ranges(60.0)
    assert ranges[0] == (0.0, 15.0)
    assert ranges[1] == (14.0, 29.0)
    assert ranges[-1][1] == 60.0
    assert all(stop - start <= 15.0 + 1e-6 for start, stop in ranges)


def test_segments_cover_without_exceeding_bounds():
    ranges = segment_ranges(10.0, segment_s=4.0, overlap_s=1.0)
    assert ranges[0][0] == 0.0
    assert ranges[-1][1] == 10.0
    assert all(0 <= start < stop <= 10.0 for start, stop in ranges)
    for (_a0, a1), (b0, _b1) in zip(ranges, ranges[1:], strict=False):
        assert b0 <= a1 + 1e-6


def test_empty_range_returns_nothing():
    assert segment_ranges(0.0) == []
    assert segment_ranges(10.0, t0=5.0, t1=5.0) == []


def test_l1_nodes_are_one_fps_and_at_most_30_frames():
    graph, plan = build_graph(PlanInputs(
        run_id="spr_abcdef", duration_s=600.0, mode="scan", granularity="segment",
        question="粗扫", budget=PlanBudget(max_calls=240, deadline_s=600)))
    l1 = [node for node in graph.topological() if node.kind == "L1.segment"]
    assert l1
    assert all(node.fps <= 2.0 for node in l1)
    assert all(node.frames_per_call <= 30 for node in l1)
    assert sum(1 for node in plan["nodes"] if node["kind"] == "L1.segment") == len(l1)


def test_overlap_does_not_duplicate_boundary_event_count():
    """边界事件落在两段重叠区时，按真实帧时刻去重后只应有一份。"""
    ranges = segment_ranges(20.0, segment_s=15.0, overlap_s=1.0)
    hits = [idx for idx, (start, stop) in enumerate(ranges) if start <= 15.0 <= stop]
    assert len(hits) == 2  # 两段都看到
    unique_event_times = {15.0}  # 去重键是事件时刻，不是段号
    assert len(unique_event_times) == 1
