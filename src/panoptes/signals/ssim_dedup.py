"""SSIM 关键帧去冗（L0 免费信号）。

设计文档 §8.2 提速技巧 1（borrowed from ai_video_stream）：抽帧后按相邻帧 SSIM 只保留
变化足够的帧（50 → 8-15 帧），直接砍 prefill token；应作为 T2 抽帧的**默认行为**。

两个工程决策：

1. **自实现 SSIM 而不引入 scikit-image**：本平台的 SSIM 只服务于"这帧要不要送模型"
   这一判断，高斯窗标准公式足够；少一个重依赖，且结果确定可测（宪法「质量门」）。
2. **在缩略图上计算**：判断"变化是否足够"不需要原始分辨率——把参与 SSIM 的图先缩到
   `work_width`（默认 256px），实测把 50 帧的耗时从 ~1.3s 降到 ~0.3s，
   而保留结果与全分辨率基本一致。**注意边界**：SSIM 只做去冗（省 token），
   绝不参与接触判定——那是 L4 测量的事（宪法 Principle II 的通道纪律）。
"""

from __future__ import annotations

import numpy as np

_C1 = (0.01 * 255.0) ** 2
_C2 = (0.03 * 255.0) ** 2


def ssim(a: np.ndarray, b: np.ndarray, sigma: float = 1.5, ksize: int = 11) -> float:
    """两张同尺寸灰度图的平均 SSIM（0-1，1 表示完全相同）。"""
    import cv2

    x = np.asarray(a, dtype=np.float64)
    y = np.asarray(b, dtype=np.float64)
    if x.shape != y.shape:
        raise ValueError(f"尺寸不一致：{x.shape} vs {y.shape}")

    mu_x = cv2.GaussianBlur(x, (ksize, ksize), sigma)
    mu_y = cv2.GaussianBlur(y, (ksize, ksize), sigma)
    mu_x2, mu_y2, mu_xy = mu_x * mu_x, mu_y * mu_y, mu_x * mu_y

    sig_x2 = cv2.GaussianBlur(x * x, (ksize, ksize), sigma) - mu_x2
    sig_y2 = cv2.GaussianBlur(y * y, (ksize, ksize), sigma) - mu_y2
    sig_xy = cv2.GaussianBlur(x * y, (ksize, ksize), sigma) - mu_xy

    num = (2 * mu_xy + _C1) * (2 * sig_xy + _C2)
    den = (mu_x2 + mu_y2 + _C1) * (sig_x2 + sig_y2 + _C2)
    return float(np.mean(num / den))


def ssim_series(gray_frames: np.ndarray, *, work_width: int = 256) -> np.ndarray:
    """相邻帧 SSIM 序列（长度 = N-1）。"""
    frames = _prepare(gray_frames, work_width)
    n = frames.shape[0]
    if n < 2:
        return np.zeros(0, dtype=np.float64)
    return np.array(
        [ssim(frames[i - 1], frames[i]) for i in range(1, n)], dtype=np.float64
    )


def dedup_indices(
    gray_frames: np.ndarray,
    *,
    target_range: tuple[int, int] = (8, 15),
    threshold_start: float = 0.92,
    threshold_bounds: tuple[float, float] = (0.30, 0.999),
    max_probes: int = 14,
    work_width: int = 256,
) -> tuple[list[int], float]:
    """贪心去冗：与"上一个保留帧"比较，SSIM 低于阈值才保留。

    阈值**自适应**：在 `threshold_bounds` 内二分搜索，使保留帧数落入 `target_range`。

    阈值语义（易错点，曾写反）：**阈值越高 → 越容易判定"变了" → 保留越多**。
    因此保留过多要**降**阈值（搜索下界），保留过少要**升**阈值（搜索上界）。

    Returns:
        (保留帧下标升序列表, 实际使用的阈值)
    """
    frames = _prepare(gray_frames, work_width)
    n = frames.shape[0]
    if n == 0:
        return [], threshold_start
    if n <= target_range[1]:
        # 帧数本身已在目标区间内：全部保留（去冗无收益，且避免丢信息）
        return list(range(n)), 1.0

    lo, hi = threshold_bounds
    best_kept: list[int] = _ensure_endpoints([0], n)
    best_thr = threshold_start
    best_score = float("inf")

    for _ in range(max_probes):
        mid = (lo + hi) / 2.0
        final = _ensure_endpoints(_greedy_keep(frames, mid), n)
        cnt = len(final)

        if target_range[0] <= cnt <= target_range[1]:
            return final, mid

        score = min(abs(cnt - target_range[0]), abs(cnt - target_range[1]))
        if score < best_score:
            best_score, best_kept, best_thr = score, final, mid

        if cnt > target_range[1]:
            hi = mid  # 保留过多 → 降低阈值
        else:
            lo = mid  # 保留过少 → 提高阈值

    return best_kept, best_thr


def _prepare(gray_frames: np.ndarray, work_width: int) -> np.ndarray:
    """统一成 (N,H,W) float32；必要时缩到 work_width 以提速。"""
    import cv2

    frames = np.asarray(gray_frames)
    if frames.ndim == 4:
        frames = frames.mean(axis=3)
    if frames.ndim != 3:
        raise ValueError(f"期望 (N,H,W)，得到 shape={frames.shape}")
    frames = frames.astype(np.float32, copy=False)
    if work_width > 0 and frames.shape[2] > work_width:
        scale = work_width / float(frames.shape[2])
        new_h = max(8, int(round(frames.shape[1] * scale)))
        frames = np.stack(
            [cv2.resize(f, (work_width, new_h), interpolation=cv2.INTER_AREA) for f in frames]
        )
    return frames


def _greedy_keep(frames: np.ndarray, threshold: float) -> list[int]:
    kept = [0]
    ref = frames[0]
    for i in range(1, frames.shape[0]):
        if ssim(ref, frames[i]) < threshold:
            kept.append(i)
            ref = frames[i]
    return kept


def _ensure_endpoints(kept: list[int], n: int) -> list[int]:
    """保证首/中/末帧在结果中（T041）——末帧缺失会让"贴尾"信息丢失。"""
    out = set(kept)
    out.add(0)
    out.add(n - 1)
    out.add(n // 2)
    return sorted(i for i in out if 0 <= i < n)
