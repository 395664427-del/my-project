"""L4 测量②：相位相关相对位移（FR-025②，零 token、纯本地）。

给出**亚像素**平移量（模板匹配只到整像素，两者互补：一个给绝对轨迹、一个给
相对位移）。全部输出是物理量（像素位移序列），**不做事件定性**、不输出领域事件名
（宪法 Principle II 的通道纪律）。

预处理链（research.md 决策 4）：灰度 → float32 → 减均值（去 DC：不去均值时互功率谱
被 0 频分量挤压）→ 乘 Hann 窗外积（抑制边界不连续造成的频谱泄漏伪峰）→
`cv2.phaseCorrelate` → 亚像素 `(dx, dy)`。

**符号约定（已实测锁定）**：`phase_shift(a, b)` 返回 b 相对 a 的内容平移，
即"内容从 a 到 b 移动了多少像素"；b 由 a 平移 (+7, +3) 得到时返回 (+7, +3)。

**退化处理**：全零/常数窗口下 OpenCV 不返回 nan，而是返回 `(w/2, h/2)` 的伪值
（响应为 0），因此除 nan 检查外还必须按"窗内方差 ≈ 0"与"响应 ≤ 0"判退化并返回
`(0.0, 0.0)`——返回伪值比返回 0 危险得多，伪值会被下游读成一次真实位移。

**去抖动**（设计文档 §4 P4 原文要求）：`bg_roi` 取"背景区块"（路面标线、护栏等
静止参照物）的位移作为相机运动估计，从前景位移中减去。不做这一步时，车载/手持
镜头下"两车同时前移"会被误读成间隙变化。
"""

from __future__ import annotations

import math

import cv2
import numpy as np

_EPS = 1e-6

# Hann 窗缓存：窗口尺寸在一条视频里高度重复，缓存避免逐帧重建（纯确定性对象）
_HANN_CACHE: dict[tuple[int, int], np.ndarray] = {}


def _hann(shape: tuple[int, int]) -> np.ndarray:
    """Hann 窗外积 `(h,w)`；外积而非一维窗，是因为边界效应在两个方向上都存在。"""
    win = _HANN_CACHE.get(shape)
    if win is None:
        h, w = shape
        win = np.outer(np.hanning(h), np.hanning(w)).astype(np.float32)
        _HANN_CACHE[shape] = win
    return win


def _prep_window(img) -> np.ndarray | None:
    """灰度 → float32 → 去均值 → Hann 窗；退化输入（常数/全零）返回 None。"""
    arr = np.asarray(img)
    if arr.ndim == 3:
        if arr.shape[2] == 3:
            arr = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        elif arr.shape[2] == 1:
            arr = arr[:, :, 0]
        else:
            raise ValueError(f"只支持单通道或 BGR 三通道，得到通道数={arr.shape[2]}")
    if arr.ndim != 2:
        raise ValueError(f"期望二维灰度或三维图像，得到 shape={arr.shape}")
    if arr.shape[0] < 2 or arr.shape[1] < 2:
        raise ValueError(f"窗口至少 2x2 才有可估的平移量，得到 shape={arr.shape}")

    f = arr.astype(np.float32, copy=True)
    f -= float(f.mean())
    if float(f.std()) < _EPS:
        return None  # 常数窗口没有可估计的平移
    return f * _hann(f.shape)


def phase_shift(a, b) -> tuple[float, float]:
    """求 b 相对 a 的亚像素平移 `(dx, dy)`。

    尺寸不一致抛 `ValueError`；退化输入（常数窗口、相位相关返回非有限值或
    响应 ≤ 0）返回 `(0.0, 0.0)`——宁可不报位移，也不报伪位移。
    """
    ga = np.asarray(a)
    gb = np.asarray(b)
    if ga.shape[:2] != gb.shape[:2]:
        raise ValueError(
            f"phase_shift 要求两个窗口尺寸一致，得到 {tuple(ga.shape)} vs {tuple(gb.shape)}"
        )
    pa = _prep_window(ga)
    pb = _prep_window(gb)
    if pa is None or pb is None:
        return (0.0, 0.0)

    (dx, dy), response = cv2.phaseCorrelate(pa, pb)
    if not (np.isfinite(dx) and np.isfinite(dy) and np.isfinite(response)):
        return (0.0, 0.0)
    if response <= 0.0:
        return (0.0, 0.0)
    return (float(dx), float(dy))


def _check_roi(roi, shape: tuple[int, int], name: str) -> tuple[int, int, int, int]:
    """校验 ROI 严格落在画面内并返回取整后的 (x,y,w,h)。

    越界不裁剪：静默裁剪会把 ROI 缩到与其它帧不同的尺寸，而相位相关要求
    各帧窗口同尺寸——那会变成一条随时可能抛错的隐式路径。
    """
    try:
        x, y, w, h = (float(v) for v in roi)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是 (x,y,w,h)，得到 {roi!r}") from exc
    xi, yi, wi, hi = int(round(x)), int(round(y)), int(round(w)), int(round(h))
    if wi < 2 or hi < 2:
        raise ValueError(f"{name} 的宽高必须 >= 2，得到 w={wi}, h={hi}")
    height, width = shape
    if xi < 0 or yi < 0 or xi + wi > width or yi + hi > height:
        raise ValueError(
            f"{name}={roi} 超出画面 {width}x{height}（越界不静默裁剪）"
        )
    return xi, yi, wi, hi


def _crop(frames: np.ndarray, roi: tuple[int, int, int, int], i: int) -> np.ndarray:
    x, y, w, h = roi
    return frames[i, y : y + h, x : x + w]


def _cumulative_series(crops: list[np.ndarray], reference: str) -> list[tuple[float, float]]:
    """按 reference 语义把相邻帧平移累积成"相对首帧"的位移序列。"""
    if not crops:
        return []
    out: list[tuple[float, float]] = [(0.0, 0.0)]
    if reference == "first":
        base = crops[0]
        for i in range(1, len(crops)):
            out.append(phase_shift(base, crops[i]))
        return out
    for i in range(1, len(crops)):
        dx, dy = phase_shift(crops[i - 1], crops[i])
        px, py = out[-1]
        out.append((px + dx, py + dy))
    return out


def displacement_series(
    frames,
    roi,
    *,
    reference: str = "first",
    bg_roi: tuple | None = None,
) -> list[tuple[float, float]]:
    """ROI 内容相对参考帧的累计位移序列（长度 = 帧数 N）。

    Args:
        frames: `(N,H,W)` 灰度或 `(N,H,W,3)` BGR。
        roi: `(x,y,w,h)` 前景窗口（含目标；需严格在画面内）。
        reference: `"first"` 以首帧 ROI 为参考（误差不累积，单帧失效不污染后续）；
            `"prev"` 累积相邻帧位移（能跟住"先大幅位移再回落"的轨迹，但误差会累积）。
        bg_roi: 背景区块 `(x,y,w,h)`；给定时做**去抖动**：同时测背景位移并从前景
            位移中减去（背景作基准，消除相机/整体抖动），这是设计文档 §4 P4 的原文要求。

    Returns:
        `[(dx, dy), ...]`，长度 N，首元素恒为 `(0.0, 0.0)`。
    """
    if reference not in ("first", "prev"):
        raise ValueError(f"reference 只能是 'first' 或 'prev'，得到 {reference!r}")
    arr = np.asarray(frames)
    if arr.ndim not in (3, 4):
        raise ValueError(f"期望 (N,H,W) 或 (N,H,W,3) 帧序列，得到 shape={arr.shape}")
    n = arr.shape[0]
    height, width = arr.shape[1], arr.shape[2]
    fg_roi = _check_roi(roi, (height, width), "roi")
    bg = None if bg_roi is None else _check_roi(bg_roi, (height, width), "bg_roi")

    fg_crops = [_crop(arr, fg_roi, i) for i in range(n)]
    fg_disp = _cumulative_series(fg_crops, reference)
    if bg is None:
        return fg_disp

    bg_disp = _cumulative_series([_crop(arr, bg, i) for i in range(n)], reference)
    return [(f[0] - b[0], f[1] - b[1]) for f, b in zip(fg_disp, bg_disp, strict=True)]


def relative_displacement_series(
    frames,
    roi_a,
    roi_b,
    *,
    bg_roi=None,
) -> list[float]:
    """两个目标 ROI 的**相对位移标量**序列（长度 N）。

    各自位移向量相减后取模——"两车之间是否还在相对靠近"的直接读数。
    两个 ROI 都以首帧为参考（累积量，误差不随帧数叠加）并各自去抖动；
    背景分量在相减时自然抵消，`bg_roi` 仍保留传递是为了让调用方的物理口径一致。
    """
    da = displacement_series(frames, roi_a, reference="first", bg_roi=bg_roi)
    db = displacement_series(frames, roi_b, reference="first", bg_roi=bg_roi)
    return [float(math.hypot(a[0] - b[0], a[1] - b[1])) for a, b in zip(da, db, strict=True)]


def shrink_series(series) -> tuple[float, float]:
    """返回 `(总变化量, 末端变化率)`，供 P4 判据使用。

    - 总变化量 = `|末值 - 首值|`（取绝对值：本函数不判增减方向，方向由判据方比较首末值）；
    - 末端变化率 = 最后 10%（至少 2 点）的平均逐帧增量，负值表示末端仍在收窄。

    样本不足 2 个或含非有限值时返回 `(0.0, 0.0)`：宁可不给趋势，也不给伪趋势。
    """
    arr = np.asarray(series, dtype=np.float64).ravel()
    if arr.size < 2 or not np.all(np.isfinite(arr)):
        return (0.0, 0.0)
    total = abs(float(arr[-1] - arr[0]))
    k = min(arr.size, max(2, int(math.ceil(0.1 * arr.size))))
    tail = arr[-k:]
    rate = float((tail[-1] - tail[0]) / (k - 1))
    return (total, rate)
