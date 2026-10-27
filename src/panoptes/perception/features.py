"""逐 track-pair 时序特征（spec 008 FR-017）。

特征是**确定性数字**，不写结论；结论在 `decision.py`。这样回归时能分清
"特征没算对"与"规则判错"，而不是只看到一个事件多了/少了。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .geometry import PairGeometry, ground_plane_consistency, pair_geometry
from .motion import MIN_APPROACH_SPEED_PX_S, motion_responsibility_ok
from .types import CalibrationProfile, RoadUserTrack

#: 同一对轨迹至少共现这么多采样帧才值得测
MIN_COMMON_FRAMES = 3
#: 追尾/侧撞通常发生在不同类别或不同速度的目标之间；同类远车不优先
_VRU = {"person", "rider", "bicycle", "e_bike", "tricycle", "motorcycle", "fallen_person"}


@dataclass
class PairFeatures:
    track_a: int
    track_b: int
    class_a: str
    class_b: str
    t_start: float
    t_end: float
    common_frames: int
    average_gap_px: float
    min_gap_px: float
    gap_closing_ratio: float
    relative_speed_px_s: float
    ttc_s: float | None
    pet_s: float | None
    heading_change_deg: float
    track_quality: float
    geometry: PairGeometry
    notes: list[str] = field(default_factory=list)


def extract_pair_features(
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
    calibration: CalibrationProfile,
    *,
    fps: float,
) -> PairFeatures | None:
    common = sorted(
        set(f.frame_index for f in track_a.frames)
        & set(f.frame_index for f in track_b.frames)
    )
    if len(common) < MIN_COMMON_FRAMES:
        return None
    geo = pair_geometry(track_a, track_b, calibration, fps=fps)
    gaps = geo.gap_px_series
    if not gaps:
        return None
    avg = float(np.mean(gaps))
    min_gap = float(np.min(gaps))
    max_gap = float(np.max(gaps))
    closing = (max_gap - min_gap) / max(max_gap, 1e-6)
    speed = _relative_speed(track_a, track_b, common)
    quality = min(track_a.quality.detection_support, track_b.quality.detection_support)
    t_start = max(track_a.t_start, track_b.t_start)
    t_end = min(track_a.t_end, track_b.t_end)
    return PairFeatures(
        track_a=track_a.track_id,
        track_b=track_b.track_id,
        class_a=track_a.class_name,
        class_b=track_b.class_name,
        t_start=round(t_start, 3),
        t_end=round(t_end, 3),
        common_frames=len(common),
        average_gap_px=round(avg, 3),
        min_gap_px=round(min_gap, 3),
        gap_closing_ratio=round(closing, 4),
        relative_speed_px_s=round(speed, 3),
        ttc_s=geo.ttc_min_s,
        pet_s=geo.pet_s,
        heading_change_deg=round(_heading_change(track_a, track_b), 2),
        track_quality=round(quality, 4),
        geometry=geo,
    )


def rank_pairs(tracks: list[RoadUserTrack]) -> list[tuple[RoadUserTrack, RoadUserTrack, float]]:
    """按"值得测量"排序：优先**在窗内真正发生接近**的目标对。

    旧口径只看最小框间隙，等于把"画面里挨得近"当成"值得测"。实测后果：
    行人从停放车辆前走过（二维框重叠、深度不同）会拿到类别+VRU 加成，排到第一；
    真正的碰撞对（同向行驶的轿车与 MPV）因为都是 car、没有加成，反而被 top-K 截掉。
    现口径要求：首帧有明显分离、窗内间隙收敛到零、且至少一方真的在移动。
    静态并排/首帧就重叠的目标对只作为兜底，不再压过动态接触。
    """
    out: list[tuple[RoadUserTrack, RoadUserTrack, float]] = []
    usable = [
        t for t in tracks
        if t.quality.detection_support >= 0.2 and len(t.frames) >= 2
    ]
    for i, a in enumerate(usable):
        for b in usable[i + 1 :]:
            common = sorted(
                set(f.frame_index for f in a.frames)
                & set(f.frame_index for f in b.frames)
            )
            if len(common) < MIN_COMMON_FRAMES:
                continue
            # 同一帧几乎完全重合的框：优先怀疑是同一目标被重复跟踪
            same = _same_object_ratio(a, b)
            if same >= 0.9:
                continue
            stats = _approach_stats(a, b, common)
            diag = _mean_diag(a, b)
            proximity = 1.0 - min(1.0, stats["min_gap"] / max(diag, 1e-6))
            quality = min(a.quality.detection_support, b.quality.detection_support)
            dynamic = 1.0 if stats["approach"] else 0.0
            context = 0.05 if (
                a.class_name != b.class_name
                or a.class_name in _VRU
                or b.class_name in _VRU
            ) else 0.0
            score = 0.55 * dynamic + 0.20 * proximity + 0.20 * quality + context
            if stats["both_static"]:
                # 两辆停放车辆/静止目标在二维画面上贴在一起，不是接触事件。
                score *= 0.25
            elif stats["starts_touching"] and not stats["approach"]:
                # 首帧就重叠：常见于行人从停放车辆前经过，深度不同但框相交。
                score *= 0.7
            elif stats["approach"] and stats["post_contact_s"] < 1.0:
                # 接触发生在共同可见窗的末尾，随后目标就消失/被遮挡：没有碰撞后
                # 证据，无法与"驶过时框擦过"区分。jilin 中白 MPV 先擦过白色轿车
                # （3.67s，轿车 4.25s 丢失）再撞上灰色轿车（4.33s 后仍共同可见），
                # 旧口径把前者排到第一，导致报告把被擦过的车当成被撞车。
                score *= 0.8
            out.append((a, b, round(score, 4)))
    out.sort(key=lambda item: item[2], reverse=True)
    return out


def _approach_stats(
    a: RoadUserTrack, b: RoadUserTrack, common: list[int]
) -> dict:
    """框级接近统计：首帧间隙、是否在窗内收敛到零、双方位移。

    只用框，不跑 GrabCut；它是排序用的廉价先验，真正的接触仍由掩码测量判定。
    """
    fa = {f.frame_index: f for f in a.frames}
    fb = {f.frame_index: f for f in b.frames}
    gaps = [_box_gap(fa[i].bbox, fb[i].bbox) for i in common]
    times = [fa[i].t_s for i in common]
    first = float(gaps[0])
    min_gap = float(min(gaps))

    seen_separation = False
    collapse: int | None = None
    for idx, gap in enumerate(gaps):
        if gap >= 5.0:
            seen_separation = True
        if seen_separation and gap <= 2.0:
            collapse = idx
            break

    diag = _mean_diag(a, b)
    disp_a = _centroid_displacement(a, common)
    disp_b = _centroid_displacement(b, common)
    moving = max(disp_a, disp_b) >= max(8.0, 0.05 * diag)
    motion_ok = motion_responsibility_ok(a, b, disp_a, disp_b)
    speed = 0.0
    if collapse is not None:
        dt = max(1e-6, times[collapse] - times[0])
        speed = (first - min_gap) / dt
    # 收窄必须发生在窗内靠后的位置：首帧附近从分离跌到零，多半是框抖动/掩码伪影。
    min_index = max(2, int(round(len(gaps) * 0.1)))
    ground = ground_plane_consistency(a, b, common)
    approach = bool(
        seen_separation
        and first >= 5.0
        and min_gap <= 2.0
        and collapse is not None
        and collapse >= min_index
        and moving
        # 纯行人互相走近、行人从静止车辆前走过：没有"能撞人的一方"在动。
        and motion_ok
        # 接近速度过低（<10px/s）是队列蠕行/检测抖动，不是碰撞性接近；
        # jilin 案例里正常驶过的出租车仅 6px/s，真实碰撞为 21–28px/s。
        and speed >= MIN_APPROACH_SPEED_PX_S
        # 接地点高度差过大 = 不同纵深/车道，二维框重叠不是接触。
        and ground["consistent"]
    )
    return {
        "first_gap": first,
        "min_gap": min_gap,
        "collapse_index": collapse,
        "post_contact_s": (
            max(0.0, times[-1] - times[collapse]) if collapse is not None else 0.0
        ),
        "moving": moving,
        "motion_responsibility": motion_ok,
        "ground_plane_consistent": ground["consistent"],
        "ground_plane_ratio": ground["ratio"],
        "both_static": not moving,
        "starts_touching": first <= 2.0,
        "approach": approach,
        "displacement_a": disp_a,
        "displacement_b": disp_b,
        "relative_speed_px_s": speed if approach else 0.0,
    }


def _centroid_displacement(track: RoadUserTrack, common: list[int]) -> float:
    frames = {f.frame_index: f for f in track.frames}
    f0, f1 = frames[common[0]], frames[common[-1]]
    c0 = (f0.bbox[0] + f0.bbox[2] / 2.0, f0.bbox[1] + f0.bbox[3] / 2.0)
    c1 = (f1.bbox[0] + f1.bbox[2] / 2.0, f1.bbox[1] + f1.bbox[3] / 2.0)
    return float(np.hypot(c1[0] - c0[0], c1[1] - c0[1]))


def _same_object_ratio(a: RoadUserTrack, b: RoadUserTrack) -> float:
    frames_b = {f.frame_index: f for f in b.frames}
    overlaps = 0
    total = 0
    for fa in a.frames:
        fb = frames_b.get(fa.frame_index)
        if fb is None:
            continue
        total += 1
        if _iou(fa.bbox, fb.bbox) > 0.85:
            overlaps += 1
    return overlaps / max(1, total)


def _mean_diag(a: RoadUserTrack, b: RoadUserTrack) -> float:
    def diag(trk):
        return float(np.mean([np.hypot(f.bbox[2], f.bbox[3]) for f in trk.frames]))

    return (diag(a) + diag(b)) / 2.0


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    x1, y1 = max(ax, bx), max(ay, by)
    x2, y2 = min(ax + aw, bx + bw), min(ay + ah, by + bh)
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _box_gap(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    dx = max(0.0, ax - (bx + bw), bx - (ax + aw))
    dy = max(0.0, ay - (by + bh), by - (ay + ah))
    return float(np.hypot(dx, dy))


def _relative_speed(a: RoadUserTrack, b: RoadUserTrack, common: list[int]) -> float:
    fa = {f.frame_index: f for f in a.frames}
    fb = {f.frame_index: f for f in b.frames}
    first, last = common[0], common[-1]
    dt = fb[last].t_s - fb[first].t_s
    if dt <= 1e-6:
        return 0.0
    pa0 = (fa[first].bbox[0] + fa[first].bbox[2] / 2, fa[first].bbox[1] + fa[first].bbox[3] / 2)
    pb0 = (fb[first].bbox[0] + fb[first].bbox[2] / 2, fb[first].bbox[1] + fb[first].bbox[3] / 2)
    pa1 = (fa[last].bbox[0] + fa[last].bbox[2] / 2, fa[last].bbox[1] + fa[last].bbox[3] / 2)
    pb1 = (fb[last].bbox[0] + fb[last].bbox[2] / 2, fb[last].bbox[1] + fb[last].bbox[3] / 2)
    d0 = float(np.hypot(pa0[0] - pb0[0], pa0[1] - pb0[1]))
    d1 = float(np.hypot(pa1[0] - pb1[0], pa1[1] - pb1[1]))
    return abs(d0 - d1) / dt


def _heading_change(a: RoadUserTrack, b: RoadUserTrack) -> float:
    def heading(trk):
        if len(trk.frames) < 2:
            return None
        f0, f1 = trk.frames[0], trk.frames[-1]
        dx = (f1.bbox[0] + f1.bbox[2] / 2) - (f0.bbox[0] + f0.bbox[2] / 2)
        dy = (f1.bbox[1] + f1.bbox[3] / 2) - (f0.bbox[1] + f0.bbox[3] / 2)
        if abs(dx) + abs(dy) < 1.0:
            return None
        return float(np.degrees(np.arctan2(dy, dx)))

    ha, hb = heading(a), heading(b)
    if ha is None or hb is None:
        return 0.0
    return abs((ha - hb + 180.0) % 360.0 - 180.0)
