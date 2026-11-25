"""几何测量：地平面单应、尺度-TTC、速度/加速度/TTC/PET（spec 008 FR-010）。

两条硬边界：

1. **不猜米制**：只有标定 `metric_valid=true` 才输出 `*_m`；车载/未知机位输出
   相对量（像素/尺度-TTC），并在报告里标"无米制"。
2. **单目深度不进 v1**：没有可靠标定时，深度网络给的是相对值，不能当真实距离。

`scale_ttc` 只用目标框高度变化估计 TTC：接近时 h 增大，TTC ≈ h / (dh/dt)。
它不是米制距离，因此 `CalibrationProfile.metric_valid=false`，但 TTC 仍可用于
时序判据（报告必须写明"相对测量"）。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..models.scene import CameraMode
from .types import CalibrationControlPoint, CalibrationProfile, RoadUserTrack


def default_calibration(mode: CameraMode | str, *, notes: list[str] | None = None) -> CalibrationProfile:
    mode_value = mode.value if isinstance(mode, CameraMode) else str(mode)
    if mode_value == "dashcam":
        return CalibrationProfile(
            method="scale_ttc",
            metric_valid=False,
            notes=["车载视角：使用尺度-TTC，输出相对 TTC/接近速度，不输出绝对距离"]
            + list(notes or []),
        )
    return CalibrationProfile(
        method="none",
        metric_valid=False,
        notes=["未提供标定：仅像素测量，无米制距离"] + list(notes or []),
    )


def load_calibration(path: str | Path | None, *, mode: CameraMode | str = "unknown") -> CalibrationProfile:
    """读取标定文件；缺失/损坏明确降级，不抛穿到整条分析。"""
    if not path:
        return default_calibration(mode)
    p = Path(path)
    if not p.exists():
        return default_calibration(mode, notes=[f"标定文件不存在：{p.name}（按无度量处理）"])
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return default_calibration(
            mode, notes=[f"标定文件解析失败：{type(exc).__name__}（按无度量处理）"]
        )
    try:
        return build_calibration(data)
    except Exception as exc:  # noqa: BLE001
        return CalibrationProfile(
            method="none",
            metric_valid=False,
            notes=[f"标定校验失败：{type(exc).__name__}: {exc}；按无度量处理"],
        )


def build_calibration(data: dict) -> CalibrationProfile:
    """从 {method, control_points} 计算单应与重投影误差。"""
    import cv2

    method = str(data.get("method") or "ground_homography")
    if method != "ground_homography":
        return CalibrationProfile(method=method, metric_valid=False, notes=["非地面单应标定"])
    raw_points = data.get("control_points") or []
    points = [
        CalibrationControlPoint(
            image_xy=[float(v) for v in item["image_xy"]],
            world_xy=[float(v) for v in item["world_xy"]],
        )
        for item in raw_points
    ]
    if len(points) < 4:
        return CalibrationProfile(
            method="ground_homography",
            control_points=points,
            metric_valid=False,
            notes=["控制点少于 4 个：无法建立单应"],
        )
    src = np.float32([p.image_xy for p in points]).reshape(-1, 1, 2)
    dst = np.float32([p.world_xy for p in points]).reshape(-1, 1, 2)
    homography, _ = cv2.findHomography(src, dst, 0)
    if homography is None:
        return CalibrationProfile(
            method="ground_homography",
            control_points=points,
            metric_valid=False,
            notes=["单应求解失败（控制点共线？）"],
        )
    projected = cv2.perspectiveTransform(src, homography).reshape(-1, 2)
    error = float(np.mean(np.linalg.norm(projected - dst.reshape(-1, 2), axis=1)))
    profile = CalibrationProfile(
        method="ground_homography",
        control_points=points,
        homography=[[float(v) for v in row] for row in homography],
        reprojection_error_px=round(error, 4),
        metric_valid=error <= 5.0,
        notes=(
            [f"重投影误差 {error:.2f}px"]
            if error <= 5.0
            else [f"重投影误差 {error:.2f}px > 5.0px：米制不可信"]
        ),
    )
    return profile


# ---------------------------------------------------------------------------
# 逐 track 指标
# ---------------------------------------------------------------------------
@dataclass
class PairGeometry:
    gap_px_series: list[float]
    gap_m_series: list[float]
    gap_min_px: float | None
    gap_end_px: float | None
    gap_min_m: float | None
    gap_end_m: float | None
    ttc_min_s: float | None
    pet_s: float | None
    metric_valid: bool
    method: str
    notes: list[str]


def annotate_track(
    track: RoadUserTrack,
    calibration: CalibrationProfile,
    *,
    fps: float,
) -> RoadUserTrack:
    """写入地面坐标与米制速度（只有标定有效时）；否则保持 None。"""
    if not calibration.metric_valid or not calibration.homography:
        return track
    matrix = np.array(calibration.homography, dtype=np.float64)
    prev_t = None
    prev_xy = None
    for frame in track.frames:
        x, y, w, h = frame.bbox
        bottom = np.array([[[x + w / 2.0, y + h]]], dtype=np.float64)
        try:
            world = _apply_homography(matrix, bottom).reshape(2)
        except Exception:
            continue
        frame.on_ground_xy = [round(float(world[0]), 3), round(float(world[1]), 3)]
        if prev_t is not None and prev_xy is not None and frame.t_s > prev_t:
            speed = math.dist(world, prev_xy) / (frame.t_s - prev_t)
            frame.speed_mps = round(min(80.0, speed), 3)
        prev_t, prev_xy = frame.t_s, world
    return track


def pair_geometry(
    a: RoadUserTrack,
    b: RoadUserTrack,
    calibration: CalibrationProfile,
    *,
    fps: float,
) -> PairGeometry:
    """计算一对轨迹的间隙/TTC/PET；像素序列始终有，米制仅在标定有效时。"""
    frames_a = {f.frame_index: f for f in a.frames}
    frames_b = {f.frame_index: f for f in b.frames}
    common = sorted(set(frames_a) & set(frames_b))
    notes: list[str] = []
    gap_px: list[float] = []
    gap_m: list[float] = []
    matrix = (
        np.array(calibration.homography, dtype=np.float64)
        if calibration.metric_valid and calibration.homography
        else None
    )
    for idx in common:
        fa, fb = frames_a[idx], frames_b[idx]
        gap = bbox_gap(fa.bbox, fb.bbox)
        gap_px.append(gap)
        ca = _bottom_center(fa.bbox)
        cb = _bottom_center(fb.bbox)
        if matrix is not None:
            try:
                wa = _apply_homography(matrix, np.array([[[ca[0], ca[1]]]])).reshape(2)
                wb = _apply_homography(matrix, np.array([[[cb[0], cb[1]]]])).reshape(2)
                gap_m.append(float(math.dist(wa, wb)))
            except Exception:
                matrix = None
                notes.append("单应映射失败：后续按像素测量")

    gap_min_px = round(min(gap_px), 3) if gap_px else None
    gap_end_px = round(gap_px[-1], 3) if gap_px else None
    gap_min_m = round(min(gap_m), 3) if gap_m else None
    gap_end_m = round(gap_m[-1], 3) if gap_m else None
    ttc = _ttc_from_series(
        gap_m if gap_m else gap_px, sample_dt=1.0 / max(fps, 1e-6)
    )
    pet = _pet_from_pair(a, b, fps=fps)
    scale_ttc_a = scale_ttc(a, fps=fps)
    scale_ttc_b = scale_ttc(b, fps=fps)
    if ttc is None:
        candidates = [v for v in (scale_ttc_a, scale_ttc_b) if v is not None]
        ttc = min(candidates) if candidates else None
    if not calibration.metric_valid:
        notes.append("无米制标定：间隙/TTC 为像素或相对测量")
    method = "ground_homography" if calibration.metric_valid else "scale_ttc"
    return PairGeometry(
        gap_px_series=[round(v, 3) for v in gap_px],
        gap_m_series=[round(v, 3) for v in gap_m],
        gap_min_px=gap_min_px,
        gap_end_px=gap_end_px,
        gap_min_m=gap_min_m,
        gap_end_m=gap_end_m,
        ttc_min_s=None if ttc is None else round(ttc, 3),
        pet_s=None if pet is None else round(pet, 3),
        metric_valid=calibration.metric_valid,
        method=method,
        notes=notes,
    )


def bbox_gap(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = max(0.0, max(ax, bx) - min(ax + aw, bx + bw))
    dy = max(0.0, max(ay, by) - min(ay + ah, by + bh))
    return math.hypot(dx, dy)


#: 接触双方的“接地点”高度差 / 平均框高 的上限。
#: 同一纵深/同一路面上的两车（或人车）在接触时底边高度接近；不同车道的目标
#: 在透视下底边高度差会明显偏大，二维框/掩码重叠不能当作接触（jilin 案例：
#: 正常驶过的白色 SUV 与停放 SUV 的底边高度差比 0.43，真实碰撞对为 0.20）。
GROUND_PLANE_TOL = 0.30


def ground_plane_consistency(
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
    frame_indices: list[int],
    *,
    scale_y: float = 1.0,
) -> dict:
    """两条轨迹在最近接触时刻是否处于同一地平面（接地点高度差）。

    返回 `{"consistent": bool, "ratio": float | None, "index": int | None}`。
    没有足够共同帧时返回 consistent=True（不额外拦截，交给其它门禁）。
    """
    fa = {f.frame_index: f for f in track_a.frames}
    fb = {f.frame_index: f for f in track_b.frames}
    common = [idx for idx in frame_indices if idx in fa and idx in fb]
    if len(common) < 3:
        return {"consistent": True, "ratio": None, "index": None}
    gaps = [bbox_gap(fa[i].bbox, fb[i].bbox) for i in common]
    idx = int(np.argmin(gaps))
    lo, hi = max(0, idx - 2), min(len(common), idx + 3)
    window = common[lo:hi]
    bottoms_a = [(fa[i].bbox[1] + fa[i].bbox[3]) * scale_y for i in window]
    bottoms_b = [(fb[i].bbox[1] + fb[i].bbox[3]) * scale_y for i in window]
    heights_a = [fa[i].bbox[3] * scale_y for i in window]
    heights_b = [fb[i].bbox[3] * scale_y for i in window]
    bottom_a = float(np.median(bottoms_a))
    bottom_b = float(np.median(bottoms_b))
    mean_h = max(
        1e-6,
        (float(np.median(heights_a)) + float(np.median(heights_b))) / 2.0,
    )
    ratio = abs(bottom_a - bottom_b) / mean_h
    return {
        "consistent": ratio <= GROUND_PLANE_TOL,
        "ratio": round(ratio, 4),
        "index": idx,
    }


def scale_ttc(track: RoadUserTrack, *, fps: float) -> float | None:
    """尺度-TTC：h / (dh/dt)，要求单调接近且增长足够明显。"""
    heights = [(f.t_s, f.bbox[3]) for f in track.frames if f.bbox[3] > 2]
    if len(heights) < 4:
        return None
    # 取轨迹后段（接近阶段），用首尾稳健差
    window = heights[-min(12, len(heights)) :]
    t0, h0 = window[0]
    t1, h1 = window[-1]
    dt = t1 - t0
    if dt <= 1e-6 or h0 <= 1.0:
        return None
    growth = (h1 - h0) / dt
    if growth <= 1e-3:
        return None
    ttc = h1 / growth
    if 0.0 < ttc < 30.0:
        return float(ttc)
    return None


def _ttc_from_series(series: list[float], *, sample_dt: float) -> float | None:
    if len(series) < 3:
        return None
    best = None
    for d0, d1 in zip(series, series[1:], strict=False):
        closing = (d0 - d1) / max(sample_dt, 1e-6)
        if closing <= 1e-6:
            continue
        ttc = d0 / closing
        if 0.0 < ttc < 30.0 and (best is None or ttc < best):
            best = ttc
    return best


def _pet_from_pair(a: RoadUserTrack, b: RoadUserTrack, *, fps: float) -> float | None:
    """PET 近似：两目标按当前速度到达对方当前位置所需时间的较小者。"""
    sa = _speed_px_s(a)
    sb = _speed_px_s(b)
    if sa is None and sb is None:
        return None
    gap = bbox_gap(a.frames[-1].bbox, b.frames[-1].bbox)
    candidates = []
    if sa and sa > 1e-3:
        candidates.append(gap / sa)
    if sb and sb > 1e-3:
        candidates.append(gap / sb)
    return min(candidates) if candidates else None


def _speed_px_s(track: RoadUserTrack) -> float | None:
    if len(track.frames) < 2:
        return None
    f0, f1 = track.frames[0], track.frames[-1]
    dt = f1.t_s - f0.t_s
    if dt <= 1e-6:
        return None
    c0 = _bottom_center(f0.bbox)
    c1 = _bottom_center(f1.bbox)
    return math.dist(c0, c1) / dt


def acceleration_px_s2(track: RoadUserTrack) -> list[float]:
    speeds = []
    frames = track.frames
    for f0, f1 in zip(frames, frames[1:], strict=False):
        dt = f1.t_s - f0.t_s
        if dt <= 1e-6:
            continue
        speeds.append((f1.t_s, math.dist(_bottom_center(f0.bbox), _bottom_center(f1.bbox)) / dt))
    out = []
    for (t0, s0), (t1, s1) in zip(speeds, speeds[1:], strict=False):
        dt = t1 - t0
        if dt > 1e-6:
            out.append((s1 - s0) / dt)
    return out


def _bottom_center(bbox) -> tuple[float, float]:
    x, y, w, h = bbox
    return x + w / 2.0, y + h


def _apply_homography(matrix: np.ndarray, points: np.ndarray) -> np.ndarray:
    import cv2

    return cv2.perspectiveTransform(points.astype(np.float64), matrix).reshape(-1, 2)


#: 059 T017：一阶 Jacobian 单应相对不确定度拒签阈值（2σ_d / d > 0.35 ⇒ 远景米制不可信）
MAX_RELATIVE_DISTANCE_UNCERTAINTY = 0.35


def project_point_with_uncertainty(
    homography: np.ndarray | list[list[float]],
    uv_xy: tuple[float, float],
    *,
    sigma_px: float = 1.5,
) -> tuple[np.ndarray, np.ndarray]:
    """059 T017：单应映射点 + 一阶解析 Jacobian 协方差传播 `Sigma_w = J (sigma_px^2 I) J^T`。"""
    h = np.asarray(homography, dtype=np.float64)
    if h.shape != (3, 3):
        raise ValueError("homography must be 3x3")
    u, v = float(uv_xy[0]), float(uv_xy[1])
    x_p = h[0, 0] * u + h[0, 1] * v + h[0, 2]
    y_p = h[1, 0] * u + h[1, 1] * v + h[1, 2]
    w_p = h[2, 0] * u + h[2, 1] * v + h[2, 2]
    if abs(w_p) < 1e-8:
        raise ValueError("homography_singular_at_horizon")
    world = np.array([x_p / w_p, y_p / w_p], dtype=np.float64)
    denom = w_p * w_p
    jac = np.array(
        [
            [(h[0, 0] * w_p - x_p * h[2, 0]) / denom, (h[0, 1] * w_p - x_p * h[2, 1]) / denom],
            [(h[1, 0] * w_p - y_p * h[2, 0]) / denom, (h[1, 1] * w_p - y_p * h[2, 1]) / denom],
        ],
        dtype=np.float64,
    )
    cov_u = (max(0.1, float(sigma_px)) ** 2) * np.eye(2, dtype=np.float64)
    cov_w = jac @ cov_u @ jac.T
    return world, cov_w


def measure_distance_with_uncertainty(
    homography: np.ndarray | list[list[float]],
    uv_a: tuple[float, float],
    uv_b: tuple[float, float],
    *,
    sigma_px: float = 1.5,
    max_rel_2sigma: float = MAX_RELATIVE_DISTANCE_UNCERTAINTY,
) -> dict[str, object]:
    """059 T017：计算两点地平面欧氏距离及 `2σ_d` 置信区间；超限拒绝虚假米制。"""
    try:
        pa, cov_a = project_point_with_uncertainty(homography, uv_a, sigma_px=sigma_px)
        pb, cov_b = project_point_with_uncertainty(homography, uv_b, sigma_px=sigma_px)
    except ValueError as exc:
        return {
            "metric_valid": False,
            "distance_m": None,
            "uncertainty_2sigma": None,
            "relative_error_2sigma": None,
            "reason_code": "high_perspective_uncertainty",
            "detail": str(exc),
        }
    diff = pa - pb
    dist = float(np.linalg.norm(diff))
    if not math.isfinite(dist):
        return {
            "metric_valid": False,
            "distance_m": None,
            "uncertainty_2sigma": None,
            "relative_error_2sigma": None,
            "reason_code": "high_perspective_uncertainty",
            "detail": "non_finite_distance",
        }
    unit_vec = diff / max(dist, 1e-6)
    var_d = float(unit_vec.T @ (cov_a + cov_b) @ unit_vec)
    two_sigma = 2.0 * math.sqrt(max(0.0, var_d))
    rel = two_sigma / max(dist, 1e-6)
    if dist < 1e-4 or rel > float(max_rel_2sigma):
        return {
            "metric_valid": False,
            "distance_m": None,
            "uncertainty_2sigma": round(two_sigma, 4),
            "relative_error_2sigma": round(rel, 4),
            "reason_code": "high_perspective_uncertainty",
            "raw_distance_estimate_m": round(dist, 4),
        }
    return {
        "metric_valid": True,
        "distance_m": round(dist, 3),
        "uncertainty_2sigma": round(two_sigma, 3),
        "relative_error_2sigma": round(rel, 4),
        "reason_code": "",
    }
