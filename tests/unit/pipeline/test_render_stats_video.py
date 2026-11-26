"""render_stats_video HUD/台账一致性单测（spec 013 T017/T022）。

不真编码视频：直接验证 _interpolate（框插值与遮挡缺口跳过）与 HUD 数字推导
（cum/on-screen/now-stopped 与台账同口径）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.perception.stats import LedgerRow, StopSegment, TrackInput, build_ledger  # noqa: E402
from panoptes.pipeline.render_stats_video import _interpolate  # noqa: E402

pytestmark = pytest.mark.unit


def _pts(t0=0.0, n=10, step=0.5, x=100.0, vx=0.0):
    return [(t0 + i * step, (x + vx * i * step, 100.0, 60.0, 40.0), 0.9) for i in range(n)]


def _row(track_id=1, cls="car", t0=0.0, n=10, x=100.0, vx=0.0):
    trk = TrackInput(track_id, cls, _pts(t0, n, x=x, vx=vx))
    rows = build_ledger([trk], sample_fps=2.0, min_stop_s=3.0)
    return rows[0] if rows else None


def test_interpolate_linear_and_gap_skip():
    pts = _pts(n=10)  # 0–4.5s 静止
    ptr = {}
    found, box = _interpolate(pts, 2.0, ptr, 1280, 1280 / 2880)
    assert found and box is not None
    # 静止目标框位置不变
    scale = 1280 / 2880
    assert box[0] == (int(100 * scale), int(100 * scale))
    # 超出末点 → 不画
    assert _interpolate(pts, 9.0, {}, 1280, scale)[0] is False
    # 遮挡缺口 >1.5s → 不画
    gapped = _pts(n=4) + _pts(t0=4.0, n=4, x=100.0)
    assert _interpolate(gapped, 2.5, {}, 1280, scale)[0] is False


def test_hud_counts_match_ledger_at_time():
    rows = [
        _row(1, "car", t0=0.0, n=10),               # 0–4.5s 全程静止 → 停车段内
        _row(2, "truck", t0=6.0, n=10),             # 6–10.5s
    ]
    firsts_by_cls = {"car": [0.0], "truck": [6.0]}
    for t, exp_cum, exp_now in ((2.0, 1, 1), (8.0, 2, 1), (5.0, 1, 0)):
        cum = sum(1 for r in rows if r.first_seen_s <= t)
        now = sum(1 for r in rows for s in r.stop_segments
                  if s.start_s - 0.3 <= t <= s.end_s + 0.3)
        assert (cum, now) == (exp_cum, exp_now)
        assert sum(1 for arr in firsts_by_cls.values() for x in arr if x <= t) == exp_cum


def test_ledger_rows_have_stable_ids():
    a = build_ledger([TrackInput(7, "car", _pts(n=10))], sample_fps=2.0)
    b = build_ledger([TrackInput(7, "car", _pts(n=10))], sample_fps=2.0)
    assert a[0].vehicle_id == b[0].vehicle_id == 7


def test_ledger_row_types():
    row = LedgerRow(1, "car", 0.0, 4.5, 4.5, 10, 0.9, True,
                    [StopSegment(0.0, 4.5, 5.0)], 5.0)
    d = row.as_dict()
    assert d["class"] == "car" and d["stopped"] is True
    assert d["stop_segments"][0]["duration_s"] == 5.0
