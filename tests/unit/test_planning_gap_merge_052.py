"""052 D4（T008）：planning_rail 覆盖缺口差集判定。

拼接细看（0–6/4–10/8–14/12–16.6）合并后覆盖整段 0–16.6 时不再产生 coarse_only
假缺口（现状红：单条区间完整包含判定 → 永真缺口 → 模型反复重看）；真实残余以
精准子区间上报；<1.5s 残余不构成缺口。
"""
from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail


def _ws(sampled, inspected):
    return SimpleNamespace(
        revision=3,
        question_graph=SimpleNamespace(questions=()),
        hypothesis_set=SimpleNamespace(hypotheses=()),
        coverage_cube={"partitions": {
            "sampled": [{"t_start": a, "t_end": b, "source_id": "primary"} for a, b in sampled],
            "inspected": [{"t_start": a, "t_end": b, "source_id": "primary"} for a, b in inspected],
            "failed": [],
        }},
    )


def _rail() -> TaskPlanningRail:
    return TaskPlanningRail(working_set_provider=lambda: None)


def test_merged_dense_windows_cover_whole_scan_segment():
    rail = _rail()
    packet = rail.build_hint_packet(
        _ws([(0.0, 16.6)], [(0, 6), (4, 10), (8, 14), (12, 16.6)]))
    assert packet["coverage_gaps"] == []       # 现状红：永真 coarse_only 缺口


def test_partial_coverage_reports_precise_residual():
    rail = _rail()
    packet = rail.build_hint_packet(_ws([(0.0, 16.6)], [(0, 10)]))
    gaps = packet["coverage_gaps"]
    assert len(gaps) == 1
    assert gaps[0]["gap_window"] == [10.0, 16.6]   # 精准残余，而非整段 [0, 16.6]
    assert gaps[0]["gap_kind"] == "coarse_only"


def test_no_inspection_reports_full_gap():
    rail = _rail()
    packet = rail.build_hint_packet(_ws([(0.0, 16.6)], []))
    gaps = packet["coverage_gaps"]
    assert len(gaps) == 1 and gaps[0]["gap_window"] == [0.0, 16.6]


def test_tiny_residual_below_threshold_not_reported():
    rail = _rail()
    packet = rail.build_hint_packet(_ws([(0.0, 16.6)], [(0, 15.7)]))  # 残余 0.9s < 1.5s
    assert packet["coverage_gaps"] == []


def test_disjoint_inspected_spans_report_both_residuals():
    rail = _rail()
    packet = rail.build_hint_packet(_ws([(0.0, 30.0)], [(2, 8), (20, 28)]))
    windows = sorted(g["gap_window"] for g in packet["coverage_gaps"])
    assert windows == [[0.0, 2.0], [8.0, 20.0], [28.0, 30.0]]
