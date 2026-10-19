"""T4 帧间差分突变检测（L0 免费信号）。

**只回答"哪里变了"**：输出全片突变时刻榜，不含任何事件定性（宪法 Principle II）。
全片覆盖、零 token、纯本地计算。

算法（research.md 决策）：相邻帧灰度绝对差 → 逐帧差异序列 → 以
**中位数 + MAD** 换算稳健 z（用于可读的强度口径）→ **非极大抑制聚类 + top-N 排序**。

**为什么用 top-N 而不是阈值门（实测结论）**：在 jilin 种子视频上实测，设计文档 §2.3
点名的四个突变时刻在原始帧差榜上的排名是 **1 / 3 / 4 / 20**；若用 `z ≥ 3.5` 的阈值门，
只有 rank 1、2 能通过，其余三个（含 GT 事件①所在的 4.6s 邻域）全部被砍掉。
L0 的职责在设计文档 §2.3 里写得明确——「全量、便宜、**宁滥勿缺**」「决定花钱的档位看哪里」，
因此正确语义是**召回优先的 top-N 排序**，把"哪个值得花钱"的判断留给 L2 的 Gap 触发器，
而不是在免费信号层用阈值预先替它做决定。

稳健统计仍用于强度口径（`strength` 即稳健 z）：因为事故型突变本身就是离群点，
"均值 + kσ"会被它自己拉高阈值而漂移；中位数 + MAD 不受影响。
"""

from __future__ import annotations

import numpy as np

from ..models.signal import FreeSignalResult, SignalSeries, SpikeMoment

# 稳健 z 的换算常数：MAD → σ 的一致性系数
_MAD_TO_SIGMA = 1.4826
_EPS = 1e-6


def frame_diff_series(gray_frames: np.ndarray) -> np.ndarray:
    """逐帧平均绝对差序列。

    Args:
        gray_frames: `(N, H, W)` 灰度帧序列。

    Returns:
        长度 `N-1` 的数组，`out[i]` = 第 i 与第 i+1 帧的平均绝对差（0-255 量纲）。
    """
    frames = np.asarray(gray_frames, dtype=np.float32)
    if frames.ndim == 4:  # (N,H,W,C) → 灰度
        frames = frames.mean(axis=3)
    if frames.ndim != 3:
        raise ValueError(f"期望 (N,H,W) 灰度帧序列，得到 shape={frames.shape}")
    if frames.shape[0] < 2:
        return np.zeros(0, dtype=np.float32)
    return np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))


def robust_z(series: np.ndarray) -> np.ndarray:
    """稳健 z 值（中位数 + MAD 归一化）；常数序列返回全 0。"""
    arr = np.asarray(series, dtype=np.float64)
    if arr.size == 0:
        return arr
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    if mad < _EPS:
        # MAD 退化为 0（例如合成序列只有两个取值）：退回到标准差，仍为常数则返回 0
        std = float(arr.std())
        if std < _EPS:
            return np.zeros_like(arr)
        return (arr - med) / std
    return (arr - med) / (_MAD_TO_SIGMA * mad)


def diff_spikes(
    gray_frames: np.ndarray,
    *,
    fps: float,
    top_n: int = 12,
    nms_window_s: float = 0.5,
    min_strength_z: float = 0.0,
) -> list[SpikeMoment]:
    """从灰度帧序列检出突变时刻。

    流程：差异序列 → 稳健 z → **非极大抑制聚类**（`nms_window_s` 内只留峰值，
    避免同一次物理突变贡献十几帧把榜单占满）→ 按强度降序取前 `top_n`。

    Args:
        nms_window_s: 抑制窗口（秒）。0.5s ≈ 一次碰撞/急刹的物理持续时间尺度。
        min_strength_z: 最低强度门槛，**默认 0（不设门）**——L0 宁滥勿缺；
            仅在需要压制近乎静止视频的噪声时才提高。
    """
    series = frame_diff_series(gray_frames)
    if series.size == 0:
        return []
    z = robust_z(series)

    # 1) 候选 = 局部极大（含边界），且满足最低强度
    n = z.size
    candidates: list[int] = []
    for i in range(n):
        left = z[i - 1] if i > 0 else -np.inf
        right = z[i + 1] if i + 1 < n else -np.inf
        if z[i] >= left and z[i] >= right and z[i] >= min_strength_z:
            candidates.append(i)
    if not candidates:
        candidates = [int(np.argmax(z))]
    candidates.sort(key=lambda i: float(z[i]), reverse=True)

    # 2) 非极大抑制：按强度降序贪心保留，抑制窗口内的其余候选
    win = max(0, int(round(nms_window_s * max(fps, 1.0))))
    kept: list[int] = []
    for i in candidates:
        if any(abs(i - j) <= win for j in kept):
            continue
        kept.append(i)
        if len(kept) >= max(1, top_n):
            break

    frame_scale = fps if fps > 0 else 1.0
    spikes = [
        SpikeMoment(
            t_s=round((i + 1) / frame_scale, 3),  # 差分下标 i 对应第 i+1 帧时刻
            frame_index=int(i + 1),
            strength=round(float(z[i]), 4),
        )
        for i in kept
    ]
    spikes.sort(key=lambda s: s.frame_index)
    return spikes


def analyze(
    gray_frames: np.ndarray,
    *,
    fps: float,
    duration_s: float,
    top_n: int = 12,
    nms_window_s: float = 0.5,
) -> FreeSignalResult:
    """L0 帧差信号入口：产出突变榜 + 逐帧曲线 + 覆盖时长。

    **覆盖 100% 时长是硬要求**（FR-007 / SC-004）：本函数对全序列做差分，
    不做任何抽帧跳采，故 `coverage_s` 直接等于 `duration_s`。

    曲线（`series`）与突变榜（`spikes`）是同一序列的两种读法：榜回答"先去哪几个
    时刻看"，曲线回答"那个时刻前后发生了什么"。两者一起落盘，界面才可能既给榜单
    又给横截面——只有榜没有曲线，逐帧视图就只能靠重新解码现算。
    """
    series = frame_diff_series(gray_frames)
    spikes = diff_spikes(gray_frames, fps=fps, top_n=top_n, nms_window_s=nms_window_s)
    step = 1.0 / fps if fps > 0 else 1.0
    return FreeSignalResult(
        spikes=spikes,
        motion_energy=round(float(series.mean()) if series.size else 0.0, 4),
        coverage_s=round(float(duration_s), 3),
        series=[
            SignalSeries(
                name="frame_diff",
                unit="abs_diff_0_255",
                # 差分下标 i 对应第 i+1 帧，故第 0 个点的绝对时刻是 1 帧之后
                t_start_s=round(step, 6),
                t_step_s=step,
                values=[round(float(v), 4) for v in series],
                n_points=int(series.size),
            )
        ],
    )
