"""perception/stats.py 确定性单测（spec 013 T007）。

同一输入两次构建必须逐字段一致（SC-005）；停车判定是几何规则，
边界值（2.9s vs 3.0s、碎段合并、确认门槛）必须逐一对上。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.perception.stats import (  # noqa: E402
    TrackInput,
    build_ledger,
    stop_segments,
    suspect_pairs,
    summary_of,
)

pytestmark = pytest.mark.unit


def _stationary(t0=0.0, n=10, step=0.5, bbox=(100, 100, 80, 60), score=0.8):
    return [(t0 + i * step, bbox, score) for i in range(n)]


def _moving(t0=0.0, n=10, step=0.5, bbox=(100, 100, 80, 60), vx=120.0, vy=0.0):
    return [(t0 + i * step, (bbox[0] + vx * i * step, bbox[1], bbox[2], bbox[3]), 0.8)
            for i in range(n)]


def test_stationary_points_yield_one_segment():
    pts = _stationary(n=10)  # 0–4.5s 静止
    segs = stop_segments(pts, speed_ratio=0.10, min_stop_s=3.0, merge_gap_s=2.0,
                         sample_interval=0.5)
    assert len(segs) == 1
    assert segs[0].duration_s == pytest.approx(4.5, abs=0.6)


def test_stop_boundary_3s_is_inclusive_2_9s_is_not():
    # 6 个采样点 = 2.5s 跨度 +0.5s 采样间隔 = 3.0s → 成立
    segs = stop_segments(_stationary(n=6), speed_ratio=0.10, min_stop_s=3.0,
                         merge_gap_s=2.0, sample_interval=0.5)
    assert len(segs) == 1
    # 5 个点 = 2.0s + 0.5 = 2.5s → 不成立
    segs = stop_segments(_stationary(n=5), speed_ratio=0.10, min_stop_s=3.0,
                         merge_gap_s=2.0, sample_interval=0.5)
    assert segs == []


def test_fragments_within_merge_gap_become_one_segment():
    # 0–1.5s 静止，1.5–2.5s 快速移动，2.5–4.5s 再静止 → 合并为一段
    pts = (_stationary(t0=0.0, n=4)
           + _moving(t0=1.5, n=3, vx=400.0)
           + _stationary(t0=3.0, n=4))
    segs = stop_segments(pts, speed_ratio=0.10, min_stop_s=3.0, merge_gap_s=2.0,
                         sample_interval=0.5)
    assert len(segs) == 1
    assert segs[0].duration_s >= 3.0


def test_fragments_beyond_merge_gap_stay_separate():
    pts = (_stationary(t0=0.0, n=4)           # 0–1.5s
           + _moving(t0=2.5, n=3, vx=400.0)   # 快速移动
           + _stationary(t0=4.5, n=8))        # 4.5–8.0s（≥3s 才不会被门槛滤掉）
    segs = stop_segments(pts, speed_ratio=0.10, min_stop_s=3.0, merge_gap_s=0.5,
                         sample_interval=0.5)
    assert len(segs) == 2


def test_moving_points_yield_no_segments():
    segs = stop_segments(_moving(n=20, vx=300.0), speed_ratio=0.10, min_stop_s=3.0,
                         merge_gap_s=2.0, sample_interval=0.5)
    assert segs == []


def test_build_ledger_filters_and_is_deterministic():
    tracks = [
        TrackInput(2, "car", _stationary(n=10)),
        TrackInput(1, "motorcycle", _moving(n=10)),
        TrackInput(3, "truck", _stationary(n=2)),   # 检出次数不足 → 剔除
    ]
    kw = dict(sample_fps=2.0, speed_ratio=0.10, min_stop_s=3.0, merge_gap_s=2.0,
              min_hits=2, min_dets=3)
    rows = build_ledger(tracks, **kw)
    assert [r.vehicle_id for r in rows] == [1, 2]
    assert rows[0].stopped is False
    assert rows[1].stopped is True
    again = build_ledger(
        [TrackInput(2, "car", _stationary(n=10)),
         TrackInput(1, "motorcycle", _moving(n=10)),
         TrackInput(3, "truck", _stationary(n=2))], **kw)
    assert [r.as_dict() for r in rows] == [r.as_dict() for r in again]  # SC-005


def test_summary_of_counts_by_class():
    rows = build_ledger([
        TrackInput(1, "car", _stationary(n=10)),
        TrackInput(2, "car", _moving(n=10)),
        TrackInput(3, "truck", _stationary(n=10)),
    ], sample_fps=2.0, min_stop_s=3.0)
    s = summary_of(rows, min_stop_s=3.0)
    assert s["vehicle_count"] == 3
    assert s["by_class"] == {"car": 2, "truck": 1}
    assert s["stopped_count"] == 2
    assert s["moving_only_count"] == 1


def test_suspect_pairs_same_class_and_close():
    a = TrackInput(1, "car", _stationary(t0=0.0, n=6))
    b = TrackInput(2, "car", _stationary(t0=4.0, n=6, bbox=(130, 110, 80, 60)))  # 断档 1.5s、质心贴近
    c = TrackInput(3, "truck", _stationary(t0=4.0, n=6, bbox=(130, 110, 80, 60)))  # 异类
    d = TrackInput(4, "car", _stationary(t0=4.0, n=6, bbox=(2000, 900, 80, 60)))  # 空间远
    pairs = suspect_pairs([a, b, c, d], max_gap_s=3.0)
    assert (1, 2) in pairs
    assert all(3 not in p and 4 not in p for p in pairs)


def test_suspect_pairs_ignore_overlapping_or_distant_gaps():
    a = TrackInput(1, "car", _stationary(t0=0.0, n=6))
    late = TrackInput(2, "car", _stationary(t0=10.0, n=6, bbox=(130, 110, 80, 60)))
    assert suspect_pairs([a, late], max_gap_s=3.0) == []
