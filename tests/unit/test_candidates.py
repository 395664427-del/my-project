"""P1 候选合并：免费信号不得把相隔较远的模型命中桥接成整段，长候选要被强突变收窄。"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC = str(_REPO_ROOT / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import pytest

from panoptes.models.candidate import Candidate, CandidateSource, Window, WindowKind
from panoptes.pipeline.p1_sweep import _build_candidates, _ensure_spike_coverage

pytestmark = pytest.mark.unit


def _window(a: float, b: float, hit: bool) -> Window:
    return Window(
        t_start=a, t_end=b, kind=WindowKind.MISS, verdict=hit,
        parse_failed=False, text="异常\n判定：有异常" if hit else "正常\n判定：无异常",
        prompt_version="v-sweep@1.0",
    )


def _spike(t: float, strength: float):
    return SimpleNamespace(t_s=t, strength=strength)


def test_free_signal_does_not_bridge_distant_model_hits():
    """30s 事故视频的回归：L0 零散突变曾把 8-13s 与 16-29s 连成 0-30s。"""
    windows = [
        _window(0, 5, False), _window(2, 7, False), _window(4, 9, False),
        _window(6, 11, False), _window(8, 13, True),
        _window(16, 21, True), _window(18, 23, True),
        _window(20, 25, True), _window(22, 27, True), _window(24, 29, True),
    ]
    l0 = SimpleNamespace(spikes=[
        _spike(1.345, 1.8), _spike(2.069, 1.6), _spike(2.586, 1.5),
        _spike(7.483, 5.6), _spike(8.103, 19.9), _spike(8.621, 1.9),
        _spike(10.897, 1.4), _spike(13.724, 1.8), _spike(18.552, 1.6),
        _spike(20.690, 3.3), _spike(21.207, 41.9), _spike(21.724, 19.8),
    ])

    cands = _build_candidates(l0, windows, 5.0)

    assert len(cands) == 2, [(c.t_start, c.t_end) for c in cands]
    # 允许向前补最多半个窗的接近上下文，但不得把两段模型命中桥接起来
    assert 5.0 <= cands[0].t_start <= 8.0
    assert cands[0].t_end == 13.0
    # 长候选 16-29s 被最强突变 21.207 收窄到一个窗口
    assert cands[1].t_start == pytest.approx(18.707)
    assert cands[1].t_end == pytest.approx(23.707)
    assert cands[0].t_end < cands[1].t_start, "两段候选必须保持分离"
    assert cands[0].motion_strength == pytest.approx(19.9), (
        "远处 21s 的强突变不得污染 8–13s 候选的运动强度"
    )
    assert all(c.t_start > 0 for c in cands), "事件不得再被拉回视频开头"


def test_model_hit_window_keeps_l0_pre_impact_context():
    """jilin 回归：模型窗 5-12s、撞击在 4.9s，候选必须前补到接近过程。"""
    windows = [_window(5, 10, True), _window(7, 12, True)]
    l0 = SimpleNamespace(spikes=[_spike(5.0, 2.56), _spike(25.0, 9.0)])

    cands = _build_candidates(l0, windows, 5.0)

    assert len(cands) == 2, [(c.t_start, c.t_end) for c in cands]
    assert (cands[0].t_start, cands[0].t_end) == (2.5, 12.0)
    assert (cands[1].t_start, cands[1].t_end) == (22.5, 27.5)


def test_model_window_extends_forward_to_cover_l0_context():
    """模型窗结束后的 L0 突变也必须被覆盖，不能被"重叠即丢弃"吞掉。"""
    windows = [_window(5, 10, True)]
    l0 = SimpleNamespace(spikes=[_spike(10.5, 2.5)])

    cands = _build_candidates(l0, windows, 5.0)

    assert len(cands) == 1
    assert (cands[0].t_start, cands[0].t_end) == (5.0, 12.5)


def test_strong_spike_outside_candidates_is_repaired_and_audited():
    spikes = [_spike(10.5, 2.5), _spike(20.0, 1.0)]
    cands = [
        Candidate(t_start=5.0, t_end=10.0, source=CandidateSource.MODEL_SWEEP)
    ]

    out, audit = _ensure_spike_coverage(
        spikes, cands, window_s=5.0, min_strength=2.0
    )

    assert any((c.t_start, c.t_end) == (8.0, 13.0) for c in out)
    assert audit["strong_spikes"] == 1
    assert audit["uncovered_before_repair"] == 1
    assert audit["repaired"] == 1
    assert audit["coverage_before_repair"] == 0.0
    assert audit["coverage_after_repair"] == 1.0


def test_covered_strong_spike_is_not_duplicated():
    spikes = [_spike(7.0, 2.5)]
    cands = [
        Candidate(t_start=5.0, t_end=10.0, source=CandidateSource.MODEL_SWEEP)
    ]

    out, audit = _ensure_spike_coverage(
        spikes, cands, window_s=5.0, min_strength=2.0
    )

    assert len(out) == 1
    assert audit["repaired"] == 0
    assert audit["coverage_before_repair"] == 1.0


def test_weak_spikes_do_not_narrow_a_long_candidate():
    windows = [_window(0, 5, True), _window(2, 7, True), _window(4, 9, True),
               _window(6, 11, True)]
    l0 = SimpleNamespace(spikes=[_spike(1.0, 2.0), _spike(6.0, 3.5)])
    cands = _build_candidates(l0, windows, 5.0)
    assert len(cands) == 1
    assert (cands[0].t_start, cands[0].t_end) == (0.0, 11.0)


def test_model_candidate_inherits_overlapping_l0_motion():
    """模型命中覆盖 L0 突变时，突变强度必须转移给保留的模型候选（P2 防否决）。"""
    windows = [_window(4, 9, True)]
    l0 = SimpleNamespace(spikes=[_spike(5.0, 2.56)])
    cands = _build_candidates(l0, windows, 5.0)
    assert len(cands) == 1
    assert cands[0].source.value == "model_sweep"
    assert cands[0].motion_strength == pytest.approx(2.56)
