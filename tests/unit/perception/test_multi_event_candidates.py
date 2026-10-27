"""US4：长候选内多个不相交突变必须保留为多个候选（不互相吞并）。"""

from __future__ import annotations

from panoptes.models.signal import FreeSignalResult, SpikeMoment
from panoptes.pipeline.p1_sweep import _build_candidates


def test_two_far_apart_spikes_become_two_candidates():
    l0 = FreeSignalResult(
        spikes=[
            SpikeMoment(t_s=1.7, frame_index=51, strength=9.8),
            SpikeMoment(t_s=23.4, frame_index=702, strength=15.8),
        ],
        coverage_s=37.7,
    )
    # 模拟"所有窗口都命中"：旧逻辑会把整段合并后只保留最强尖峰 23.4s，
    # 1.7s 的真实碰撞直接消失。
    cands = _build_candidates(l0, windows=[], window_s=5.0, max_localized=4)
    # 免费信号候选本身相隔很远，不应合并成一段
    assert len(cands) == 2
    assert cands[0].t_start <= 1.7 <= cands[0].t_end
    assert cands[1].t_start <= 23.4 <= cands[1].t_end
    assert cands[0].t_end < cands[1].t_start


def test_close_spikes_do_not_create_duplicate_candidates():
    l0 = FreeSignalResult(
        spikes=[
            SpikeMoment(t_s=10.0, frame_index=300, strength=12.0),
            SpikeMoment(t_s=10.5, frame_index=315, strength=11.0),
        ]
    )
    cands = _build_candidates(l0, windows=[], window_s=5.0, max_localized=4)
    assert len(cands) == 1
