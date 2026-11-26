"""列车在场免费信号（spec 014，宪法 Principle II：免费信号先行）。

从背景差分信号曲线提议"候选列车在场区间"——**只提议，不定性**：候选区间必须
经大模型逐区间裁决（confirmed/rejected/unreviewed）后才进入报告的风险分级；
本模块绝不输出"有列车"的结论。

设计边界：
- 输入是每个采样点的 `(t_s, fg_frac, blob_w_frac)` 曲线（由管线用 MOG2 计算），
  本模块不做图像 IO，纯函数可测；
- 阈值全部由调用方注入（场景包 ZoneIntrusionSpec），模块不携带魔法数字；
- MOG2 预热期（默认前 2s）内忽略信号——原型实测启动期前景占比高达 0.25，
  是误报的主要来源之一；
- 手持/晃动镜头会大面积误触发（v2/v3 实测），这不是缺陷而是免费信号的边界：
  由上层裁决否决，报告如实声明。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TrainSignalParams:
    """候选区间判据（默认值与 ZoneIntrusionSpec 对齐）。"""

    fg_frac: float = 0.08
    blob_w_frac: float = 0.35
    min_s: float = 2.0
    merge_gap_s: float = 1.0
    warmup_s: float = 2.0


@dataclass(frozen=True)
class CandidateInterval:
    """候选列车区间（未裁决）。"""

    start_s: float
    end_s: float
    peak_fg: float
    peak_t: float
    peak_index: int


def propose_intervals(
    curve: list[tuple[float, float, float]],
    params: TrainSignalParams | None = None,
) -> list[CandidateInterval]:
    """从信号曲线提议候选列车区间。

    `curve`：按时间升序的 `(t_s, fg_frac, blob_w_frac)` 序列。
    返回按时间排序的候选区间；不做平滑、不做外推。
    """
    p = params or TrainSignalParams()
    flags = [
        bool(t >= p.warmup_s and fg >= p.fg_frac and bw >= p.blob_w_frac)
        for t, fg, bw in curve
    ]
    runs = _merge_true_runs(flags, max_gap_s=p.merge_gap_s, times=[c[0] for c in curve])
    out: list[CandidateInterval] = []
    for a, b in runs:
        if curve[b][0] - curve[a][0] < p.min_s:
            continue
        seg = curve[a : b + 1]
        peak_i = a + max(range(len(seg)), key=lambda k: seg[k][1])
        out.append(
            CandidateInterval(
                start_s=curve[a][0],
                end_s=curve[b][0],
                peak_fg=curve[peak_i][1],
                peak_t=curve[peak_i][0],
                peak_index=peak_i,
            )
        )
    return out


def _merge_true_runs(
    flags: list[bool], *, max_gap_s: float, times: list[float]
) -> list[tuple[int, int]]:
    """True 段合并：相邻 True 的时间间隔 ≤ max_gap_s 时接上（间隔从上次 True 起算）。"""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    last_true: int | None = None
    for i, f in enumerate(flags):
        if not f:
            continue
        if start is None:
            start = i
        elif last_true is not None and times[i] - times[last_true] > max_gap_s:
            runs.append((start, last_true))
            start = i
        last_true = i
    if start is not None:
        runs.append((start, last_true if last_true is not None else start))
    return runs
