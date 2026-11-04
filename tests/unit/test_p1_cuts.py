"""P1 转场/拼接保护：切镜不能被当成事故证据。

2026-11-02 实测 455s 拼接片：L0 的 top 突变全是切镜（z=30–43），正常运动只有
z=2–11。旧逻辑 `_ensure_spike_coverage` 强制给每个强突变补候选，于是 15 条事件
里 11 条压在拼接缝上。这里把三件事固定下来：
1. 用"远超本片 p99 的孤立巨变"判疑似转场；
2. 跨转场的窗口切开，一次模型调用只看一个场景；
3. 转场突变不参与候选生成，也不参与强突变覆盖补窗。
"""

from __future__ import annotations

from panoptes.models.signal import FreeSignalResult, SeriesEnvelope, SignalSeries, SpikeMoment
from panoptes.pipeline import p1_sweep


def _l0(spikes: list[tuple[float, float]], *, envelope_max: list[float] | None = None,
        values: list[float] | None = None) -> FreeSignalResult:
    series_list = []
    if values or envelope_max:
        envelope = None
        if envelope_max:
            envelope = SeriesEnvelope(bucket_s=0.4,
                                      min=[0.0] * len(envelope_max),
                                      max=list(envelope_max))
        series_list = [SignalSeries(
            name="frame_diff", unit="abs_diff_0_255", t_step_s=0.04,
            values=values or [],
            envelope=envelope,
            n_points=len(values) if values else len(envelope_max or []) or 1,
            downsampled=not values,
        )]
    return FreeSignalResult(
        spikes=[SpikeMoment(t_s=t, frame_index=int(t * 25), strength=s) for t, s in spikes],
        series=series_list, motion_energy=2.0, coverage_s=100.0)


def test_cut_points_use_absolute_floor_and_local_p99() -> None:
    l0 = _l0([(4.0, 9.0), (20.0, 6.0), (40.0, 41.0)], envelope_max=[2.0] * 100 + [18.0])
    assert p1_sweep.detect_cut_points(l0) == [40.0]


def test_cut_points_skip_normal_motion_but_keep_isolated_jump() -> None:
    # 全片 p99 很高时，阈值随之上移：只有明显高于 p99 的才判转场
    l0 = _l0([(10.0, 12.0), (50.0, 40.0)],
             envelope_max=[1.0] * 98 + [30.0, 31.0])
    cuts = p1_sweep.detect_cut_points(l0)
    assert cuts == [50.0]


def test_window_is_split_at_cut() -> None:
    parts = p1_sweep._split_at_cuts(0.0, 10.0, [4.0], margin=0.3)
    assert parts == [(0.0, 3.7), (4.3, 5.7)]


def test_window_untouched_when_cut_is_at_edge() -> None:
    assert p1_sweep._split_at_cuts(0.0, 10.0, [0.2]) == [(0.0, 10.0)]
    assert p1_sweep._split_at_cuts(0.0, 10.0, []) == [(0.0, 10.0)]


def test_cut_spike_does_not_become_candidate() -> None:
    l0 = _l0([(20.0, 6.0), (40.0, 41.0)])
    candidates = p1_sweep._build_candidates(
        l0, windows=[], window_s=10.0, cut_ts=[40.0])
    starts = [round(c.t_start, 1) for c in candidates]
    assert starts and all(abs(start - 15.0) < 0.2 for start in starts), starts


def _window(start: float, end: float, verdict, text: str):
    # 延迟导入，避免与文件顶部的模型导入重复
    from panoptes.models.candidate import Window, WindowKind

    return Window(t_start=start, t_end=end, kind=WindowKind.MISS,
                  verdict=verdict, text=text)


def test_suspicious_but_undetermined_window_becomes_triage_candidate() -> None:
    """人看监控"拿不准就停一下"：判无异常但描述可疑，必须交给下一档复核。"""
    l0 = _l0([])
    windows = [
        _window(0.0, 5.0, False, "前车减速，后车快速贴近，间隙明显缩小\n判定：无异常"),
        _window(5.0, 10.0, False, "车辆正常通行，画面平稳\n判定：无异常"),
    ]
    stats: dict = {}
    cands = p1_sweep._build_candidates(
        l0, windows=windows, window_s=5.0, stats=stats)
    assert stats.get("triage") == 1
    assert len(cands) == 1
    assert cands[0].source.value == "triage"
    assert cands[0].t_start == 0.0


def test_model_hit_still_wins_over_triage() -> None:
    l0 = _l0([])
    windows = [_window(0.0, 5.0, True, "两车接触，车身明显位移\n判定：有异常")]
    stats: dict = {}
    cands = p1_sweep._build_candidates(l0, windows=windows, window_s=5.0, stats=stats)
    assert stats.get("triage") == 0
    assert cands[0].source.value == "model_sweep"
