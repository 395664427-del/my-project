"""运动责任判据：谁在动，决定"接近"是否可能是碰撞。

固定机位里最常见的二维假阳性是**行人从静止车辆前走过**：两者在同一路面深度，
框/掩码间隙会收敛到零，但车辆根本没动。碰撞的物理前提是至少一方（通常是
车辆/骑行者）在接触前有实际位移；两个纯行人并肩/相向走近不属于交通碰撞。

本模块只做角色与位移的确定性判断，不涉及外观或语义。
"""

from __future__ import annotations

import math
import statistics

from .types import RoadUserTrack

#: 具备车辆/骑行者角色的类别（能主动撞上别人）
VEHICLE_LIKE = {
    "car", "van", "truck", "bus", "motorcycle", "tricycle", "bicycle", "e_bike", "rider",
}
#: 纯行人角色：两个纯行人之间的接近不按交通碰撞处理
PERSON_ONLY = {"person", "fallen_person"}

#: 轨迹在窗内的最小位移（工作帧像素）。低于它视为静止：检测抖动通常 <8px。
MIN_RESPONSIBLE_MOTION_PX = 12.0
#: 位移还必须达到自身框宽的这个比例：远处小车的抖动不能当成"在动"。
MIN_MOTION_WIDTH_RATIO = 0.15
#: 判定"碰撞性接近"的最小相对接近速度（工作帧像素/秒）。
#: 低于它的是队列蠕行/掩码外溢：jilin 固定机位里正常驶过的出租车仅 6px/s，
#: 真实轿车—MPV 碰撞为 21–28px/s，摩托车碰撞为 83px/s。
MIN_APPROACH_SPEED_PX_S = 10.0
#: 角色判定所需的最短观察时长：太短的轨迹无法区分"停放"与"刚起步/刚停下"。
MIN_ROLE_SPAN_S = 0.6
#: 角色判定（行驶 vs 静止/停放）的位移门槛。比运动责任门槛更保守：
#: 被撞停放车的检测框会因遮挡/合并收缩，产生几十像素的伪位移；
#: 真正行驶的车辆在 2s 观察窗内通常移动数倍车宽。
ROLE_MIN_MOTION_PX = 24.0
ROLE_MIN_MOTION_WIDTH_RATIO = 0.30


def track_displacement(track: RoadUserTrack) -> float:
    return _frames_displacement(track.frames)


def _frames_displacement(frames) -> float:
    if len(frames) < 2:
        return 0.0
    f0, f1 = frames[0], frames[-1]
    c0 = (f0.bbox[0] + f0.bbox[2] / 2.0, f0.bbox[1] + f0.bbox[3] / 2.0)
    c1 = (f1.bbox[0] + f1.bbox[2] / 2.0, f1.bbox[1] + f1.bbox[3] / 2.0)
    dx, dy = c1[0] - c0[0], c1[1] - c0[1]
    return math.hypot(dx, dy)


def track_motion_role(
    track: RoadUserTrack,
    *,
    until_t: float | None = None,
    lookback_s: float = 2.0,
) -> str:
    """目标在**接触前**是"行驶"还是"静止/停放"。

    只看接触前 `lookback_s` 秒：碰撞后双方都会停下，用整段轨迹判断会把
    行驶车辆也写成静止。返回 `moving | stationary | unknown`；`unknown`
    表示轨迹太短，不得据此编造运动状态。

    这个角色用于结论里的运动关系（行驶车辆 × 静止车辆），不参与责任认定。
    """
    frames = [
        f for f in track.frames if until_t is None or f.t_s <= float(until_t) + 1e-6
    ]
    if until_t is not None:
        lo = float(until_t) - max(0.1, lookback_s)
        frames = [f for f in frames if f.t_s >= lo]
    if len(frames) < 2 or frames[-1].t_s - frames[0].t_s < MIN_ROLE_SPAN_S:
        return "unknown"
    if _frames_displacement(frames) < _role_threshold(track, frames):
        return "stationary"
    return "moving"


def motion_responsibility_ok(
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
    displacement_a: float | None = None,
    displacement_b: float | None = None,
) -> bool:
    """至少一个"能主动造成碰撞"的角色在窗内确实移动。

    - 车—车：任一方移动即可；
    - 车—行人/骑行者：**车辆/骑行者**必须移动（静止车旁走过的行人不算）；
    - 纯行人—纯行人：只有出现 `fallen_person`（倒地）才可能是事故；
    - 行人—骑行者：骑行者移动即可。
    """
    da = track_displacement(track_a) if displacement_a is None else displacement_a
    db = track_displacement(track_b) if displacement_b is None else displacement_b
    a_moving = da >= _motion_threshold(track_a)
    b_moving = db >= _motion_threshold(track_b)
    a_cls, b_cls = track_a.class_name, track_b.class_name

    if a_cls in PERSON_ONLY and b_cls in PERSON_ONLY:
        # 两名纯行人之间的接近不是交通碰撞；除非其中一人已倒地（可能的人车事故后果）。
        return "fallen_person" in (a_cls, b_cls)

    a_vehicle = a_cls in VEHICLE_LIKE
    b_vehicle = b_cls in VEHICLE_LIKE
    if a_vehicle and b_vehicle:
        return a_moving or b_moving
    # 混合角色：必须由车辆/骑行者一侧发起运动。
    return (a_vehicle and a_moving) or (b_vehicle and b_moving)


def _motion_threshold(track: RoadUserTrack, *, frames=None) -> float:
    sample = track.frames if frames is None else frames
    widths = [f.bbox[2] for f in sample if f.bbox[2] > 0]
    width = statistics.median(widths) if widths else 0.0
    return max(MIN_RESPONSIBLE_MOTION_PX, width * MIN_MOTION_WIDTH_RATIO)


def _role_threshold(track: RoadUserTrack, frames) -> float:
    widths = [f.bbox[2] for f in frames if f.bbox[2] > 0]
    width = statistics.median(widths) if widths else 0.0
    return max(ROLE_MIN_MOTION_PX, width * ROLE_MIN_MOTION_WIDTH_RATIO)
