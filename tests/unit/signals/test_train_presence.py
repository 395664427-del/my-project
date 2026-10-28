"""train_presence 免费信号纯函数单测（spec 014，宪法 Principle II）。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

from panoptes.signals.train_presence import TrainSignalParams, propose_intervals

P = TrainSignalParams(fg_frac=0.08, blob_w_frac=0.35, min_s=2.0, merge_gap_s=1.0, warmup_s=2.0)


def _curve(rows):
    return [(t, fg, bw) for t, fg, bw in rows]


def test_real_train_segment_proposed():
    # 2fps 采样：2–9s 为真列车段（前景占比与块宽都超阈值），前后环境安静
    rows = [(0.0, 0.20, 0.10)]  # 预热期内：忽略
    rows += [(t, 0.03, 0.10) for t in (2.0, 2.5)]
    rows += [(t, 0.12 + 0.01 * i, 0.60) for i, t in enumerate((3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 7.5, 8.0))]
    rows += [(9.0, 0.03, 0.10)]
    ivs = propose_intervals(_curve(rows), P)
    assert len(ivs) == 1
    assert ivs[0].start_s == 3.0 and ivs[0].end_s == 8.0
    assert ivs[0].peak_fg == max(r[1] for r in rows if r[0] >= 3.0)


def test_handheld_shake_also_proposed_but_bounded():
    # 手持晃动段（2.5–5.5s，fg 0.5）：同样被提议——裁决层负责否决，信号层不吞
    rows = [(t, 0.53, 0.90) for t in (2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5)]
    ivs = propose_intervals(_curve(rows), P)
    assert len(ivs) == 1 and ivs[0].start_s == 2.5 and ivs[0].end_s == 5.5


def test_quiet_video_no_proposal():
    rows = [(t * 0.5, 0.03, 0.10) for t in range(20)]
    assert propose_intervals(_curve(rows), P) == []


def test_warmup_ignored():
    # 只有预热期内有信号 → 无候选（背景模型未稳，原型实测启动期 0.25）
    rows = [(0.0, 0.30, 0.90), (0.5, 0.25, 0.80), (1.0, 0.20, 0.70), (1.5, 0.15, 0.60)]
    assert propose_intervals(_curve(rows), P) == []


def test_short_burst_below_min_s_dropped():
    rows = [(3.0, 0.12, 0.60), (3.5, 0.12, 0.60)]  # 只有 0.5s，< min_s=2.0
    assert propose_intervals(_curve(rows), P) == []


def test_gap_merge_and_split():
    # 两段间隔 0.5s（≤ merge_gap_s=1.0）→ 合并；间隔 2.0s（>1.0）→ 分开
    def seg(t0, n):
        return [(t0 + 0.5 * i, 0.12, 0.60) for i in range(n)]

    rows = seg(3.0, 5) + [(5.5, 0.02, 0.10)] + seg(6.0, 5)
    assert len(propose_intervals(_curve(rows), P)) == 1
    rows2 = seg(3.0, 5) + [(5.5, 0.02, 0.10), (6.0, 0.02, 0.10), (6.5, 0.02, 0.10)] + seg(7.0, 5)
    ivs = propose_intervals(_curve(rows2), P)
    assert len(ivs) == 2
    assert ivs[0].end_s == 5.0 and ivs[1].start_s == 7.0
