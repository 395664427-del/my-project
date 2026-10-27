"""确定性场景路由（spec 008 FR-001~004）。

只看**几何与运动统计**，不调用任何大模型：

- 中位光流幅值：固定机位接近 0；车载/手持显著大于 0；
- ORB 单应内点率：平面场景（道路）全局运动可被单应解释；
- 全局平移抖动：车载通常平滑，手持抖动大；PTZ 会出现方向反转/尺度变化。

判不出时返回 `camera_mode=unknown + degraded=true`，绝不"按默认参数硬跑"。
场景类型（路口/高速/隧道/停车场）无法由运动统计可靠区分，因此优先取场景包
路由默认值，并在 notes 里写明"未独立核验"。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..models.profile import VideoProfile
from ..models.scene import (
    CalibrationStatus,
    CameraMode,
    DayNight,
    LensType,
    SceneProfile,
    SceneSource,
    SceneType,
)
from ..scenario.schema import ScenarioPack
from .types import CalibrationProfile

ROUTER_WIDTH = 320
ROUTER_FPS = 2.0
_MAX_SAMPLES = 48


@dataclass
class SceneStats:
    n_samples: int = 0
    flow_median_px: float = 0.0
    flow_p90_px: float = 0.0
    inlier_ratio: float = 0.0
    translation_std_px: float = 0.0
    zoom_ratio: float = 1.0
    mean_brightness: float = 0.0


def route(
    video_path: str,
    profile: VideoProfile,
    pack: ScenarioPack,
    *,
    camera_mode_override: str | None = None,
    calibration: CalibrationProfile | None = None,
) -> SceneProfile:
    """执行场景路由。`camera_mode_override` 来自 CLI `--scene-route`。"""
    spec = getattr(pack, "perception", None)
    stats = analyze_motion(video_path, profile)
    notes: list[str] = []
    source = SceneSource.AUTO
    confidence = 0.0

    mode = _classify(stats, notes)
    if camera_mode_override:
        try:
            mode = CameraMode(camera_mode_override)
            source = SceneSource.CLI
            confidence = 1.0
            notes.append(f"相机模式由 CLI 指定为 {mode.value}")
        except ValueError:
            notes.append(f"CLI 指定的相机模式非法：{camera_mode_override!r}；回退自动路由")

    route_spec = _pick_route(pack, mode)
    if route_spec is None:
        # 场景包没有对应路由：保留可解释的自动路由 id，场景类型标 unknown。
        route_id = f"auto_{mode.value}"
        scene_type = SceneType.UNKNOWN
        notes.append(f"场景包未声明 {mode.value} 路由：使用通用阈值，场景类型未识别")
        degraded = True
    else:
        route_id = route_spec.id
        try:
            scene_type = SceneType(route_spec.scene_type)
        except ValueError:
            scene_type = SceneType.UNKNOWN
            notes.append(f"路由 {route_id} 的 scene_type={route_spec.scene_type!r} 非法")
        degraded = False
        if not getattr(route_spec, "scene_type_verified", False):
            notes.append("场景类型取场景包路由默认值，未由像素独立核验")
        confidence = max(confidence, 0.55 if mode is not CameraMode.UNKNOWN else 0.0)

    if mode is CameraMode.UNKNOWN:
        degraded = True
        confidence = min(confidence, 0.3)

    day_night = _day_night(stats.mean_brightness)
    if day_night is DayNight.UNKNOWN:
        notes.append("光照无法判定（样本不足）")

    lens = LensType.UNKNOWN
    if spec is not None and getattr(spec, "lens", ""):
        try:
            lens = LensType(spec.lens)
        except ValueError:
            lens = LensType.UNKNOWN
    if lens is LensType.FISHEYE:
        notes.append("鱼眼镜头：几何按强畸变降级处理")

    cal_status = CalibrationStatus.UNCALIBRATED
    if calibration is not None:
        cal_status = (
            CalibrationStatus.VALID if calibration.metric_valid else CalibrationStatus.INVALID
        )
        if calibration.notes:
            notes.extend(calibration.notes)

    return SceneProfile(
        route_id=route_id,
        camera_mode=mode,
        scene_type=scene_type,
        day_night=day_night,
        lens=lens,
        width=profile.width,
        height=profile.height,
        calibration_status=cal_status,
        confidence=round(confidence, 3),
        degraded=degraded,
        source=source,
        notes=notes,
    )


def analyze_motion(video_path: str, profile: VideoProfile) -> SceneStats:
    """在低分辨率样本上估计全局运动；解码失败返回空统计。"""
    try:
        from ..media.frames import decode_frames

        duration = profile.duration_s
        step = max(1.0, 1.0 / ROUTER_FPS)
        # 长视频均匀抽到上限，避免路由本身成为耗时瓶颈
        span = max(step, duration / _MAX_SAMPLES)
        frames = decode_frames(
            video_path, 0.0, duration, fps=1.0 / span, width=ROUTER_WIDTH, gray=True
        )
    except Exception:
        return SceneStats()
    frames = list(frames)[: _MAX_SAMPLES + 1]
    if len(frames) < 3:
        return SceneStats(n_samples=len(frames))

    import cv2

    flows: list[float] = []
    translations: list[tuple[float, float]] = []
    inlier_ratios: list[float] = []
    zoom_ratios: list[float] = []
    brightness = [float(np.mean(f)) for f in frames]

    orb = cv2.ORB_create(nfeatures=400)
    for a, b in zip(frames, frames[1:], strict=False):
        flow = cv2.calcOpticalFlowFarneback(
            a, b, None, 0.5, 3, 15, 3, 5, 1.2, 0
        )
        mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
        flows.append(float(np.median(mag)))
        translations.append((float(np.median(flow[..., 0])), float(np.median(flow[..., 1]))))

        kp_a, des_a = orb.detectAndCompute(a, None)
        kp_b, des_b = orb.detectAndCompute(b, None)
        ratio = 0.0
        zoom = 1.0
        if des_a is not None and des_b is not None and len(kp_a) >= 8 and len(kp_b) >= 8:
            matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True)
            matches = matcher.match(des_a, des_b)
            matches = sorted(matches, key=lambda m: m.distance)[:80]
            if len(matches) >= 8:
                src = np.float32([kp_a[m.queryIdx].pt for m in matches]).reshape(-1, 1, 2)
                dst = np.float32([kp_b[m.trainIdx].pt for m in matches]).reshape(-1, 1, 2)
                homography, mask = cv2.findHomography(src, dst, cv2.RANSAC, 3.0)
                if homography is not None and mask is not None:
                    ratio = float(mask.mean())
                    det = float(np.linalg.det(homography[:2, :2]))
                    if det > 1e-6:
                        zoom = math.sqrt(det)
        inlier_ratios.append(ratio)
        zoom_ratios.append(zoom)

    tx = np.array([t[0] for t in translations], dtype=np.float32)
    ty = np.array([t[1] for t in translations], dtype=np.float32)
    return SceneStats(
        n_samples=len(frames),
        flow_median_px=round(float(np.median(flows)) if flows else 0.0, 3),
        flow_p90_px=round(float(np.percentile(flows, 90)) if flows else 0.0, 3),
        inlier_ratio=round(float(np.median(inlier_ratios)) if inlier_ratios else 0.0, 3),
        translation_std_px=round(
            float(np.std(tx) + np.std(ty)) if len(tx) else 0.0, 3
        ),
        zoom_ratio=round(float(np.median(zoom_ratios)) if zoom_ratios else 1.0, 4),
        mean_brightness=round(float(np.mean(brightness)) if brightness else 0.0, 2),
    )


def _classify(stats: SceneStats, notes: list[str]) -> CameraMode:
    if stats.n_samples < 3:
        notes.append("可用样本不足 3 帧：无法判定相机模式")
        return CameraMode.UNKNOWN

    flow = stats.flow_median_px
    if flow < 1.0 and stats.inlier_ratio >= 0.35:
        notes.append(
            f"中位光流 {flow:.2f}px、单应内点率 {stats.inlier_ratio:.2f}：判为固定机位"
        )
        return CameraMode.FIXED
    if flow < 0.6:
        # 几乎无运动但没有足够特征：可能是固定机位的静止/夜间场景
        notes.append(
            f"中位光流 {flow:.2f}px 但单应内点率仅 {stats.inlier_ratio:.2f}：按固定机位降级"
        )
        return CameraMode.FIXED

    zoom_dev = abs(stats.zoom_ratio - 1.0)
    if zoom_dev > 0.05 and stats.inlier_ratio >= 0.3:
        notes.append(
            f"连续帧尺度变化 {stats.zoom_ratio:.3f}：可能是 PTZ/变焦，按相对运动处理"
        )
        return CameraMode.PTZ
    if flow >= 1.0 and stats.inlier_ratio >= 0.30:
        if stats.translation_std_px <= 2.5:
            notes.append(
                f"全局运动平滑（抖动 {stats.translation_std_px:.2f}px）：判为车载"
            )
            return CameraMode.DASHCAM
        notes.append(
            f"全局运动但抖动大（{stats.translation_std_px:.2f}px）：判为手持"
        )
        return CameraMode.HANDHELD
    notes.append(
        f"运动统计不足以区分相机模式（flow={flow:.2f}px, inliers={stats.inlier_ratio:.2f}）"
    )
    return CameraMode.UNKNOWN


def _day_night(brightness: float) -> DayNight:
    if brightness <= 0.0:
        return DayNight.UNKNOWN
    if brightness < 55.0:
        return DayNight.NIGHT
    if brightness < 100.0:
        return DayNight.DUSK
    return DayNight.DAY


def _pick_route(pack: ScenarioPack, mode: CameraMode):
    routes = getattr(pack, "scene_routes", None) or []
    for r in routes:
        try:
            if CameraMode(r.camera_mode) is mode:
                return r
        except ValueError:
            continue
    return None
