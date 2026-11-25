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

from typing import Any, Mapping, Sequence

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


def ssim_frame_distance(img_a: np.ndarray, img_b: np.ndarray) -> float:
    """059 T023: Fast structural dissimilarity ``1.0 - SSIM`` in ``[0.0, 1.0]``."""
    a = np.asarray(img_a, dtype=np.float32)
    b = np.asarray(img_b, dtype=np.float32)
    if a.ndim == 3:
        a = a.mean(axis=2)
    if b.ndim == 3:
        b = b.mean(axis=2)
    if a.shape != b.shape or a.size == 0:
        return 0.0
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu_a = float(a.mean())
    mu_b = float(b.mean())
    va = float(np.var(a))
    vb = float(np.var(b))
    cov = float(((a - mu_a) * (b - mu_b)).mean())
    num = (2.0 * mu_a * mu_b + c1) * (2.0 * cov + c2)
    den = (mu_a * mu_a + mu_b * mu_b + c1) * (va + vb + c2)
    if den <= 1e-9:
        return 0.0
    ssim = max(-1.0, min(1.0, num / den))
    return round(max(0.0, min(1.0, 1.0 - ssim)), 6)


def static_background_change_channel(
    gray_frames: np.ndarray,
    *,
    timestamps: list[float] | tuple[float, ...] | None = None,
    delta_t_steps: int = 5,
    ema_alpha: float = 0.05,
    top_n: int = 6,
) -> dict[str, Any]:
    """059 T023: Long-span SSIM difference against initial baseline ``B_0`` and ``t - ΔT``.

    Captures abandoned static luggage, stopped objects, or removed items when
    adjacent inter-frame motion diff is near zero. Zero token cost.
    """
    frames = np.asarray(gray_frames, dtype=np.float32)
    if frames.ndim == 4:
        frames = frames.mean(axis=3)
    if frames.ndim != 3 or frames.shape[0] < 2:
        return {
            "bg_diff_series": [],
            "delayed_diff_series": [],
            "static_change_scores": [],
            "static_candidate_windows": [],
        }
    n = int(frames.shape[0])
    times = list(timestamps) if timestamps is not None and len(timestamps) == n else [float(i) for i in range(n)]
    b0 = frames[0].copy()
    ema_bg = frames[0].copy()
    step_lag = max(1, int(delta_t_steps or 1))
    alpha = max(0.005, min(0.5, float(ema_alpha or 0.05)))
    bg_diffs: list[float] = []
    lag_diffs: list[float] = []
    combined: list[float] = []
    for i in range(n):
        cur = frames[i]
        d_b0 = ssim_frame_distance(cur, b0)
        d_ema = ssim_frame_distance(cur, ema_bg)
        bg_val = max(d_b0, d_ema)
        lag_idx = max(0, i - step_lag)
        d_lag = ssim_frame_distance(cur, frames[lag_idx])
        score = round(min(1.0, max(bg_val, 0.7 * d_lag + 0.3 * bg_val)), 4)
        bg_diffs.append(round(bg_val, 4))
        lag_diffs.append(round(d_lag, 4))
        combined.append(score)
        ema_bg = (1.0 - alpha) * ema_bg + alpha * cur

    z = robust_z(np.asarray(combined, dtype=np.float64))
    candidates: list[dict[str, Any]] = []
    min_thresh = 0.08
    ranked = sorted(range(n), key=lambda idx: (combined[idx], float(z[idx])), reverse=True)
    used: list[int] = []
    for idx in ranked:
        if combined[idx] < min_thresh and float(z[idx]) < 1.5:
            continue
        if any(abs(idx - u) <= max(1, step_lag // 2) for u in used):
            continue
        used.append(idx)
        lo_i = max(0, idx - 1)
        hi_i = min(n - 1, idx + 1)
        candidates.append({
            "t_start": round(float(times[lo_i]), 2),
            "t_end": round(float(times[hi_i]) + (0.5 if hi_i == lo_i else 0.0), 2),
            "peak_t": round(float(times[idx]), 2),
            "peak_score": combined[idx],
            "z_score": round(float(z[idx]), 3),
            "signal_kind": "static_object_change",
        })
        if len(candidates) >= max(1, int(top_n)):
            break
    candidates.sort(key=lambda item: float(item["t_start"]))
    return {
        "bg_diff_series": bg_diffs,
        "delayed_diff_series": lag_diffs,
        "static_change_scores": combined,
        "static_candidate_windows": candidates,
    }


def acoustic_energy_spikes(
    samples: np.ndarray,
    *,
    sample_rate: int = 16000,
    window_s: float = 0.5,
    top_n: int = 8,
    min_z: float = 1.8,
) -> list[dict[str, Any]]:
    """059 T023: Detect sudden acoustic RMS bursts (crashes, glass, shouts) zero-cost."""
    wav = np.asarray(samples, dtype=np.float32).ravel()
    if wav.size == 0 or sample_rate <= 0:
        return []
    win = max(128, int(round(float(sample_rate) * max(0.05, float(window_s)))))
    hop = max(64, win // 2)
    rms_vals: list[float] = []
    t_vals: list[float] = []
    for pos in range(0, max(1, wav.size - win + 1), hop):
        seg = wav[pos: pos + win]
        rms_vals.append(float(np.sqrt(np.mean(seg * seg))))
        t_vals.append(round((pos + win * 0.5) / float(sample_rate), 3))
    if not rms_vals:
        return []
    arr = np.asarray(rms_vals, dtype=np.float64)
    z = robust_z(arr)
    ranked = sorted(range(len(rms_vals)), key=lambda i: float(z[i]), reverse=True)
    out: list[dict[str, Any]] = []
    kept_t: list[float] = []
    for idx in ranked:
        if float(z[idx]) < float(min_z):
            break
        t = t_vals[idx]
        if any(abs(t - prev_t) < max(0.5, float(window_s)) for prev_t in kept_t):
            continue
        kept_t.append(t)
        out.append({
            "t_s": t,
            "rms": round(rms_vals[idx], 6),
            "strength": round(float(z[idx]), 4),
            "signal_kind": "acoustic_spike",
        })
        if len(out) >= max(1, int(top_n)):
            break
    out.sort(key=lambda item: float(item["t_s"]))
    return out


def cusum_and_bocpd_changepoints(
    scores: Sequence[float],
    timestamps: Sequence[float] | None = None,
    *,
    drift: float = 0.03,
    threshold: float = 0.16,
    hazard_rate: float = 0.08,
    min_cp_prob: float = 0.12,
    top_n: int = 8,
) -> dict[str, Any]:
    """059 T029: Two-sided CUSUM + Bayesian Online Changepoint Detection (BOCPD).

    Maintains a posterior run-length distribution over scalar activity series so
    abrupt shifts, step jumps, and sustained state changes emit calibrated
    changepoint probabilities without arbitrary heuristic thresholds alone.
    """
    arr = np.asarray(scores, dtype=np.float64).ravel()
    n = int(arr.size)
    if n == 0:
        return {
            "changepoint_indices": [],
            "changepoint_probabilities": [],
            "cusum_pos": [],
            "cusum_neg": [],
            "changepoints": [],
            "signal_kind": "cusum_bocpd",
        }
    times = (
        [float(t) for t in timestamps[:n]]
        if timestamps is not None and len(timestamps) >= n
        else [float(i) for i in range(n)]
    )
    med = float(np.median(arr))
    mad_sigma = max(0.025, 1.4826 * float(np.median(np.abs(arr - med))))
    h = min(0.5, max(0.005, float(hazard_rate)))

    # 1. Two-sided Page-Hinkley / CUSUM accumulators
    g_pos = np.zeros(n, dtype=np.float64)
    g_neg = np.zeros(n, dtype=np.float64)
    gp = 0.0
    gn = 0.0
    k = max(0.005, float(drift))
    cp_cusum: set[int] = set()
    mu_est = float(arr[0])
    for i in range(n):
        x = float(arr[i])
        gp = max(0.0, gp + (x - mu_est) - k)
        gn = max(0.0, gn + (mu_est - x) - k)
        g_pos[i] = gp
        g_neg[i] = gn
        if gp >= float(threshold) or gn >= float(threshold):
            cp_cusum.add(i)
            gp = 0.0
            gn = 0.0
            mu_est = x
        else:
            mu_est = 0.85 * mu_est + 0.15 * x

    # 2. Adams & MacKay (2007) exact bounded run-length recursion (Gaussian predictive)
    max_r = min(n + 1, 128)
    run_probs = np.zeros(max_r, dtype=np.float64)
    run_probs[0] = 1.0
    # Running sums per run-length r=0..max_r-1
    r_sums = np.zeros(max_r, dtype=np.float64)
    r_counts = np.ones(max_r, dtype=np.float64) * 1.0
    r_sums[0] = med

    cp_probs = np.zeros(n, dtype=np.float64)
    for t in range(n):
        x = float(arr[t])
        means = r_sums / np.maximum(1.0, r_counts)
        var_pred = np.maximum(mad_sigma * mad_sigma, 1e-4) * (1.0 + 1.0 / np.maximum(1.0, r_counts))
        diff = x - means
        log_pred = -0.5 * (np.log(2.0 * np.pi * var_pred) + (diff * diff) / var_pred)
        log_pred -= float(np.max(log_pred))
        pred = np.exp(log_pred)

        growth = run_probs[:-1] * pred[:-1] * (1.0 - h)
        cp_mass = float(np.sum(run_probs * pred * h))
        new_probs = np.zeros(max_r, dtype=np.float64)
        new_probs[0] = cp_mass
        new_probs[1:] = growth
        norm = float(np.sum(new_probs))
        if norm > 0.0:
            new_probs /= norm
        else:
            new_probs[0] = 1.0
        # Posterior probability of changepoint within {0, 1} frames (immediate + step onset)
        cp_p = float(new_probs[0] + (new_probs[1] if t > 0 else 0.0))
        # Blend normalized CUSUM normalized excursion cleanly with BOCPD posterior
        cusum_p = min(1.0, max(float(g_pos[t]), float(g_neg[t])) / max(1e-6, float(threshold)))
        cp_probs[t] = round(min(1.0, max(cp_p, 0.55 * cp_p + 0.45 * cusum_p)), 4)

        run_probs = new_probs
        new_sums = np.zeros(max_r, dtype=np.float64)
        new_counts = np.ones(max_r, dtype=np.float64)
        new_sums[0] = x
        new_counts[0] = 1.0
        new_sums[1:] = r_sums[:-1] + x
        new_counts[1:] = r_counts[:-1] + 1.0
        r_sums = new_sums
        r_counts = new_counts

    ranked_indices = sorted(
        {i for i in range(1, n) if (i in cp_cusum or float(cp_probs[i]) >= float(min_cp_prob))},
        key=lambda idx: (float(cp_probs[idx]), abs(float(arr[idx]) - med)),
        reverse=True,
    )
    selected: list[int] = []
    for idx in ranked_indices:
        if any(abs(idx - prev_i) <= 2 for prev_i in selected):
            continue
        selected.append(idx)
        if len(selected) >= max(1, int(top_n)):
            break
    selected.sort()
    changepoints = [
        {
            "index": int(idx),
            "t_s": round(float(times[idx]), 2),
            "changepoint_probability": float(cp_probs[idx]),
            "cusum_pos": round(float(g_pos[idx]), 4),
            "cusum_neg": round(float(g_neg[idx]), 4),
            "score": round(float(arr[idx]), 4),
            "signal_kind": "cusum_bocpd",
        }
        for idx in selected
    ]
    return {
        "changepoint_indices": selected,
        "changepoint_probabilities": [float(v) for v in cp_probs.tolist()],
        "cusum_pos": [round(float(v), 4) for v in g_pos.tolist()],
        "cusum_neg": [round(float(v), 4) for v in g_neg.tolist()],
        "changepoints": changepoints,
        "signal_kind": "cusum_bocpd",
    }


def partitioned_matroid_select(
    candidates: Sequence[Mapping[str, Any]],
    *,
    t_start: float = 0.0,
    t_end: float = 0.0,
    total_budget: int = 6,
    min_per_bucket: int = 1,
) -> list[dict[str, Any]]:
    """059 T029: Partitioned matroid quota floor across front/middle/back temporal thirds."""
    items = [dict(c) for c in candidates if isinstance(c, Mapping)]
    budget = max(1, int(total_budget))
    if len(items) <= budget:
        items.sort(key=lambda c: float(c.get("t_start", 0.0)))
        return items
    lo = float(t_start)
    hi = float(t_end)
    if hi <= lo:
        lo = min(float(c.get("t_start", 0.0)) for c in items)
        hi = max(float(c.get("t_end", 0.0)) for c in items)
    span = max(1e-3, hi - lo)
    t_third = span / 3.0

    def _bucket(item: Mapping[str, Any]) -> str:
        center = 0.5 * (float(item.get("t_start", 0.0)) + float(item.get("t_end", 0.0)))
        rel = center - lo
        if rel < t_third:
            return "front"
        if rel < 2.0 * t_third:
            return "middle"
        return "back"

    buckets: dict[str, list[dict[str, Any]]] = {"front": [], "middle": [], "back": []}
    for it in items:
        bname = _bucket(it)
        it["temporal_partition"] = bname
        buckets[bname].append(it)
    for blist in buckets.values():
        blist.sort(key=lambda c: float(c.get("peak_score", 0.0)), reverse=True)

    selected: list[dict[str, Any]] = []
    seen_ids: set[int] = set()
    floor_n = max(1, int(min_per_bucket))
    # First guarantee floor quota from each non-empty temporal partition
    for bname in ("front", "middle", "back"):
        for it in buckets[bname][:floor_n]:
            if len(selected) >= budget:
                break
            selected.append(it)
            seen_ids.add(id(it))
    # Fill remaining capacity greedily by descending score
    rem = sorted(
        [it for it in items if id(it) not in seen_ids],
        key=lambda c: float(c.get("peak_score", 0.0)),
        reverse=True,
    )
    for it in rem:
        if len(selected) >= budget:
            break
        selected.append(it)
    selected.sort(key=lambda c: float(c.get("t_start", 0.0)))
    return selected


def inject_control_windows(
    selected_windows: Sequence[Mapping[str, Any]],
    *,
    t_start: float,
    t_end: float,
    samples: Sequence[Mapping[str, Any]] = (),
    window_s: float = 3.0,
    n_miss: int = 2,
    n_hit: int = 1,
) -> list[dict[str, Any]]:
    """059 T029 / Constitution VI: Deterministic 2-miss + 1-hit control windows for P1 audit."""
    lo = float(t_start)
    hi = max(lo + 0.5, float(t_end))
    span = hi - lo
    win = min(float(window_s), max(0.8, span * 0.2))
    sel = [dict(w) for w in selected_windows if isinstance(w, Mapping)]

    def _overlaps(a0: float, a1: float) -> bool:
        return any(
            min(a1, float(w.get("t_end", 0.0))) - max(a0, float(w.get("t_start", 0.0))) > 0.25
            for w in sel
        )

    controls: list[dict[str, Any]] = []
    # 1 positive control anchored at highest candidate (or midspan fallback)
    if n_hit > 0:
        if sel:
            best = max(sel, key=lambda c: float(c.get("peak_score", 0.0)))
            controls.append({
                "t_start": round(float(best.get("t_start", lo)), 2),
                "t_end": round(float(best.get("t_end", min(hi, lo + win))), 2),
                "peak_t": round(float(best.get("peak_t", lo)), 2),
                "peak_score": round(float(best.get("peak_score", 0.0)), 4),
                "control_window": True,
                "control_kind": "positive_control",
                "signal_kind": "p1_control_hit",
            })
        else:
            mid = round(0.5 * (lo + hi), 2)
            controls.append({
                "t_start": round(max(lo, mid - 0.5 * win), 2),
                "t_end": round(min(hi, mid + 0.5 * win), 2),
                "peak_t": mid,
                "peak_score": 0.0,
                "control_window": True,
                "control_kind": "positive_control",
                "signal_kind": "p1_control_hit",
            })

    # Deterministic low-motion miss controls from disjoint intervals
    quiet_points = sorted(
        (
            (float(s.get("score", 0.0)), float(s.get("t", lo)))
            for s in samples
            if isinstance(s, Mapping)
        ),
        key=lambda item: (item[0], item[1]),
    )
    probe_centers = [pt[1] for pt in quiet_points] + [
        lo + span * 0.17,
        lo + span * 0.51,
        lo + span * 0.83,
    ]
    used_misses: list[tuple[float, float]] = []
    for center in probe_centers:
        if len(used_misses) >= max(0, int(n_miss)):
            break
        m0 = round(max(lo, min(hi - win, center - 0.5 * win)), 2)
        m1 = round(min(hi, m0 + win), 2)
        if m1 <= m0:
            continue
        if _overlaps(m0, m1):
            continue
        if any(min(m1, u1) - max(m0, u0) > 0.25 for u0, u1 in used_misses):
            continue
        used_misses.append((m0, m1))
        controls.append({
            "t_start": m0,
            "t_end": m1,
            "peak_t": round(0.5 * (m0 + m1), 2),
            "peak_score": 0.0,
            "control_window": True,
            "control_kind": "negative_control",
            "signal_kind": "p1_control_miss",
        })
    return controls
