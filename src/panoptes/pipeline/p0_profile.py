"""P0 素材体检与分析策略生成。

设计文档 §4 P0 决策点：Agent 依据时长与分辨率生成分析策略——
≤60s：5s 窗 / 2s 步长 / 10fps；60-300s：10s 窗 / 4s 步长 / 8fps 两遍；分辨率 <720p 时
后续聚焦阶段自动提高放大倍数。

本模块只做**参数的确定**（可预算、可复现），不含任何分支决策——那属于 P2 的 Gap 触发器。
"""

from __future__ import annotations

from ..config import RunConfig
from ..media.probe import probe
from ..models.profile import AnalysisPlan, VideoProfile
from ..scenario.schema import ScenarioPack


def build(
    video_path: str,
    cfg: RunConfig,
    pack: ScenarioPack,
    *,
    count_frames: bool = True,
) -> tuple[VideoProfile, AnalysisPlan]:
    """体检 + 出策略。"""
    profile = probe(video_path, count_frames=count_frames)
    plan = make_plan(profile, cfg, pack)

    # 分辨率不足时提高放大倍数（设计文档 §4 P0）
    if profile.is_below_720p:
        plan.upscale_factor = min(3.0, 1280.0 / max(1, profile.width))
        plan.rationale += (
            f"；源分辨率 {profile.width}x{profile.height} 低于 720p，"
            f"聚焦阶段放大倍数提高到 {plan.upscale_factor:.1f}x"
        )
    return profile, plan


def make_plan(profile: VideoProfile, cfg: RunConfig, pack: ScenarioPack) -> AnalysisPlan:
    """按时长分档生成策略（参数取自场景包 thresholds，不在本模块内联）。"""
    th = pack.thresholds
    dur = profile.duration_s
    long_threshold = th.get("long_video_threshold_s", 60.0)

    if dur <= long_threshold:
        window = th.get("window_s_short", 5.0)
        stride = th.get("stride_s_short", 2.0)
        fps = int(th.get("fps_short", 10.0))
        two_pass = False
        rationale = f"时长 {dur:.1f}s ≤ {long_threshold:.0f}s：短档（{window:g}s 窗 / {stride:g}s 步长 / {fps}fps）"
    else:
        window = th.get("window_s_long", 10.0)
        stride = th.get("stride_s_long", 4.0)
        fps = int(th.get("fps_long", 8.0))
        two_pass = True
        rationale = (
            f"时长 {dur:.1f}s > {long_threshold:.0f}s：长档（{window:g}s 窗 / {stride:g}s 步长 / "
            f"{fps}fps，两遍：先粗扫再对命中区间密扫）"
        )

    # 预算估计：窗数 × 每窗 1 次调用（初筛）+ 0.5 倍用于聚焦/连续校验的经验系数
    n_windows = _window_count(dur, window, stride)
    est = int(round(n_windows * 1.5))
    rationale += f"；预计窗口 {n_windows} 个，预算估计 ≈{est} 次调用"

    if dur > 300.0:
        rationale += (
            "；⚠️ 时长超过 300s：分段分析与时间线合并**尚未实现**（M1 范围外），"
            "本次将按整段处理，耗时与成本会显著上升"
        )

    return AnalysisPlan(
        window_s=window,
        stride_s=stride,
        fps=fps,
        width=cfg.frame_width,
        two_pass=two_pass,
        upscale_factor=1.0,
        budget_calls_est=est,
        stages=["P0", "P1", "P2", "P3", "P4", "P5", "P6"],
        rationale=rationale,
    )


def _window_count(duration_s: float, window_s: float, stride_s: float) -> int:
    if duration_s <= window_s:
        return 1
    import math

    n = int(math.floor((duration_s - window_s) / stride_s)) + 1
    # 贴尾窗（若末窗未覆盖到结尾则补一个）
    if n > 0 and (n - 1) * stride_s + window_s < duration_s - 0.5:
        n += 1
    return max(1, n)


def window_starts(duration_s: float, window_s: float, stride_s: float) -> list[float]:
    """窗口起点列表，含**贴尾窗**（对齐视频结尾，消除扫描盲区）。"""
    if duration_s <= window_s:
        return [0.0]
    starts = [
        round(k * stride_s, 3)
        for k in range(int((duration_s - window_s) // stride_s) + 1)
    ]
    if starts and starts[-1] + window_s < duration_s - 0.5:
        starts.append(round(duration_s - window_s, 3))
    return starts
