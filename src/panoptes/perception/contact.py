"""接触验证：掩码/像素边界扫描 + 身份可分 + 碰撞后证据（spec 008 FR-011~016）。

**为什么不用框间距**：框是粗框，误差常达几十像素，恰好是"接触与否"的尺度；
两车在透视上重叠时框间距也会归零（白车超车硬负样本就是这么被误报的）。
本模块分别对每个 track 跑 GrabCut，再在两张掩码之间测距——两个目标不会被一次
分割合并，掩码接触也不再等价于框重叠。

**无效测量优先于碰撞结论**：身份不可分、跟踪覆盖不足、掩码大面积退化时，
返回 `validity=invalid + invalid_reason`，下游不得据此 confirmed。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..models.evidence import InvalidReason, MeasurementValidity, PostImpactCue
from ..signals import gap_scan
from .geometry import ground_plane_consistency
from .motion import MIN_APPROACH_SPEED_PX_S, motion_responsibility_ok, track_displacement
from .types import RoadUserTrack

#: 掩码重叠 / 较小掩码面积 > 该值：两 track 落在同一物体上
IDENTITY_OVERLAP = 0.55
#: 检测支持率下限（契约硬门槛）
MIN_TRACK_COVERAGE = 0.70
#: 退化帧占比超过该值：间隙曲线不可信
MAX_DEGENERATE_RATIO = 0.50
#: 接触时刻框间隙上限（工作帧像素）。掩码会因为阴影/分割外溢贴在一起，
#: 但两个目标框仍明显分开时，这不是物理接触。
#: 12px（约 2% 画面宽）不是"框必须严格相交"：摩托车/骑手的框在撞击瞬间常与
#: 车身留几像素空隙（姿势变化、部分遮挡），6px 曾把真实摩托碰撞判成未接近。
#: 真正的"深度不同/阴影外溢"假接触框间隙在 20–60px，仍会被拒绝。
BOX_CONTACT_TOL = 12.0


@dataclass
class ContactResult:
    gap_series_px: list[float] = field(default_factory=list)
    gap_min_px: float | None = None
    gap_end_px: float | None = None
    identity_distinct: bool = True
    track_coverage: float = 0.0
    degenerate_ratio: float = 0.0
    impact_detected: bool = False
    post_impact_cue: list[PostImpactCue] = field(default_factory=list)
    validity: MeasurementValidity = MeasurementValidity.UNKNOWN
    invalid_reason: InvalidReason | None = None
    contact_index: int | None = None
    impact_time_s: float | None = None
    """冲击/接触时刻估计。

    优先取**框间隙首次归零**的时刻：这是两目标真正贴上的直接几何证据，
    也是证据帧/HUD 应该展示的时刻。仅当框间隙没有可靠归零时才回退到
    "接近段内最大减速度"——减速度峰可能因跟踪框尺度变化提前 1s 以上
    （jilin 案例：最大减速度在 3.9s，实际接触在 ~4.9s）。
    """
    sample_times: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    masks_sampled: int = 0
    approach_observed: bool = True
    """窗内是否观察到**从分离到贴近**的接近过程。

    `analyze_pair` 会显式覆盖；默认 True 仅用于手工构造/旧路径，保持既有语义。
    这个标志是区分"真实接近"与"二维画面重叠"的关键：停放车辆并排、行人从静止
    车辆前走过，都会让掩码间隙长期为零，但没有接近过程，不能按接触/碰撞处理。
    """
    approach_gap_px: float | None = None
    approach_speed_px_s: float | None = None
    ground_plane_consistent: bool = True
    """接触时刻两个目标的接地点是否在同一地平面（深度一致性）。

    不同车道/纵深的目标在透视下框和掩码都会重叠，但接地点高度差明显；
    这一项是"二维重叠 ≠ 接触"的物理门禁。默认 True 仅用于手工构造。
    """
    ground_plane_ratio: float | None = None
    box_gap_at_contact_px: float | None = None
    """掩码最近时刻的**框**间隙：掩码贴零但框仍分开 → 阴影/分割外溢，不是接触。"""
    impact_kind: str = ""
    """确定性形态：rear_end | vehicle_vehicle（单方 barrier/rollover 由单轨迹分析给出）。"""


def segment_track(frame: np.ndarray, bbox, *, margin: float = 0.08) -> np.ndarray:
    """对单个 track 跑 GrabCut，返回整帧二值掩码。

    退化时回退为 bbox 掩码，并在掩码外留空——调用方通过 `degenerate` 计数识别。
    """
    import cv2

    h, w = frame.shape[:2]
    x, y, bw, bh = (float(v) for v in bbox)
    mx, my = bw * margin, bh * margin
    x1, y1 = max(0, int(round(x - mx))), max(0, int(round(y - my)))
    x2, y2 = min(w, int(round(x + bw + mx))), min(h, int(round(y + bh + my)))
    if x2 - x1 < 3 or y2 - y1 < 3:
        return np.zeros((h, w), dtype=np.uint8)
    rect = (x1, y1, x2 - x1, y2 - y1)
    gc_mask = np.zeros((h, w), dtype=np.uint8)
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    try:
        cv2.grabCut(frame, gc_mask, rect, bgd, fgd, 3, cv2.GC_INIT_WITH_RECT)
        fg = ((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)).astype(np.uint8)
        fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        area = int(fg.sum())
        rect_area = max(1, (x2 - x1) * (y2 - y1))
        if area < max(16, int(rect_area * 0.04)):
            raise RuntimeError("grabcut_empty")
        return fg
    except Exception:
        fallback = np.zeros((h, w), dtype=np.uint8)
        fallback[y1:y2, x1:x2] = 1
        return fallback


def analyze_pair(
    frames: np.ndarray,
    frame_indices: list[int],
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
    *,
    scale_x: float = 1.0,
    scale_y: float = 1.0,
    sample_fps: float = 10.0,
    max_samples: int = 60,
) -> ContactResult:
    """对一对轨迹做接触测量。frames 为工作帧 BGR，框按 scale 映射到工作帧。"""
    frames_a = {f.frame_index: f for f in track_a.frames}
    frames_b = {f.frame_index: f for f in track_b.frames}
    common = [idx for idx in frame_indices if idx in frames_a and idx in frames_b]
    result = ContactResult()
    if not common:
        result.validity = MeasurementValidity.INVALID
        result.invalid_reason = InvalidReason.INSUFFICIENT_TRACK_COVERAGE
        result.notes.append("两条轨迹没有共同帧：无法测间隙")
        return result

    # 只对共同区间等间隔采样，避免每帧 GrabCut 把 CPU 吃满
    step = max(1, len(common) // max(1, max_samples))
    sampled = common[::step]
    if sampled[-1] != common[-1]:
        sampled.append(common[-1])
    index_to_pos = {idx: i for i, idx in enumerate(frame_indices)}

    gaps: list[float] = []
    box_gaps: list[float] = []
    sample_times: list[float] = []
    degenerate = 0
    identity_overlaps = 0
    for idx in sampled:
        pos = index_to_pos.get(idx)
        if pos is None or pos >= len(frames):
            continue
        frame = frames[pos]
        fa, fb = frames_a[idx], frames_b[idx]
        box_a = _scaled(fa.bbox, scale_x, scale_y)
        box_b = _scaled(fb.bbox, scale_x, scale_y)
        box_gap = float(gap_scan.gap_between_boxes(box_a, box_b))
        box_gaps.append(box_gap)
        mask_a = segment_track(frame, box_a)
        mask_b = segment_track(frame, box_b)
        gap = gap_scan.mask_gap(mask_a, mask_b)
        if gap is None:
            degenerate += 1
            # 退化帧用框间隙兜底，但计入 degenerate，不能当"接触"
            gaps.append(box_gap)
            sample_times.append(float(fa.t_s))
            continue
        overlap = _mask_overlap(mask_a, mask_b)
        if overlap > IDENTITY_OVERLAP:
            identity_overlaps += 1
        gaps.append(float(gap))
        sample_times.append(float(fa.t_s))

    result.masks_sampled = len(gaps)
    if not gaps:
        result.validity = MeasurementValidity.INVALID
        result.invalid_reason = InvalidReason.GAP_SCAN_DEGENERATE
        result.notes.append("掩码扫描没有取得任何有效帧")
        return result

    gaps = _median_smooth(gaps, kernel=3)
    result.gap_series_px = [round(g, 3) for g in gaps]
    result.gap_min_px = round(min(gaps), 3)
    result.gap_end_px = round(gaps[-1], 3)
    result.degenerate_ratio = round(degenerate / max(1, len(gaps)), 3)
    result.track_coverage = round(
        min(track_a.quality.detection_support, track_b.quality.detection_support), 4
    )
    result.identity_distinct = identity_overlaps <= max(1, int(len(gaps) * 0.2))
    if not result.identity_distinct:
        result.validity = MeasurementValidity.INVALID
        result.invalid_reason = InvalidReason.IDENTITY_NOT_DISTINCT
        result.notes.append(
            f"{identity_overlaps}/{len(gaps)} 帧两张掩码重叠超过 {IDENTITY_OVERLAP:.0%}："
            f"两个 track 可能落在同一物体上，间隙归零不作为接触证据"
        )
        return result

    if result.degenerate_ratio > MAX_DEGENERATE_RATIO:
        result.validity = MeasurementValidity.INVALID
        result.invalid_reason = InvalidReason.GAP_SCAN_DEGENERATE
        result.notes.append(
            f"{result.degenerate_ratio:.0%} 帧掩码退化（夜间/低对比度/目标过小）："
            f"间隙曲线不可信"
        )
        return result

    if result.track_coverage < MIN_TRACK_COVERAGE:
        result.validity = MeasurementValidity.INVALID
        result.invalid_reason = InvalidReason.INSUFFICIENT_TRACK_COVERAGE
        result.notes.append(
            f"跟踪覆盖 {result.track_coverage:.2f} < {MIN_TRACK_COVERAGE:.2f}："
            f"测量不足以定型"
        )
        return result

    scale_jump = max(
        track_a.quality.scale_jump_count, track_b.quality.scale_jump_count
    )
    if scale_jump >= 2:
        result.validity = MeasurementValidity.INVALID
        result.invalid_reason = InvalidReason.SCALE_JUMP
        result.notes.append(f"轨迹面积单帧跳变 {scale_jump} 次：疑似身份切换")
        return result

    ground = ground_plane_consistency(
        track_a, track_b, sampled, scale_y=scale_y
    )
    result.ground_plane_consistent = bool(ground["consistent"])
    result.ground_plane_ratio = ground["ratio"]
    if not result.ground_plane_consistent:
        result.notes.append(
            f"接地点高度差比 {ground['ratio']:.2f} > 0.30：两个目标不在同一纵深/车道，"
            f"二维框/掩码重叠不作为接触证据"
        )

    approach = _approach_observed(box_gaps, sample_times, track_a, track_b)
    mask_contact_index = int(np.argmin(gaps))
    box_gap_at_contact = (
        float(box_gaps[mask_contact_index])
        if mask_contact_index < len(box_gaps) else None
    )
    result.box_gap_at_contact_px = box_gap_at_contact
    box_ok = box_gap_at_contact is not None and box_gap_at_contact <= BOX_CONTACT_TOL
    result.approach_observed = bool(
        approach["observed"] and result.ground_plane_consistent and box_ok
    )
    result.approach_gap_px = approach["first_gap"]
    result.approach_speed_px_s = approach["speed"]
    if result.approach_observed:
        result.notes.append(
            f"窗内接近过程：首帧框间隙 {approach['first_gap']:.1f}px → "
            f"{approach['min_gap']:.1f}px，相对接近速度 {approach['speed']:.1f}px/s"
        )
    elif approach["observed"] and not box_ok:
        result.notes.append(
            f"掩码最近时刻框间隙仍为 {box_gap_at_contact:.1f}px（> {BOX_CONTACT_TOL:.0f}px）："
            f"掩码贴零来自阴影/分割外溢，不按接触处理"
        )
    elif not approach["motion_responsibility"]:
        result.notes.append(
            "间隙虽有收敛，但缺少能主动造成碰撞的移动方"
            "（纯行人互相走近/行人从静止车辆前走过）：不按接触处理"
        )
    elif result.ground_plane_consistent and not approach["observed"]:
        result.notes.append(
            f"窗内未观察到接近过程（首帧框间隙 {approach['first_gap']:.1f}px，"
            f"双方最大位移 {approach['displacement_px']:.1f}px）："
            f"二维重叠/掩码贴零不作为接触证据"
        )

    # 冲击必须建立在**真实接近**与**同一地平面**之上。否则静态并排的停放车辆、
    # 行人从静止车辆前走过、正常车辆从另一车道驶过，都会因 GrabCut 掩码贴合
    # 而被误判为碰撞（jilin 案例中曾把两辆停放车辆/正常驶过的 SUV 测成 impact=True）。
    result.impact_detected = bool(
        result.approach_observed
        and (
            _detect_impact(track_a, track_b, fps=sample_fps)
            or _gap_collapse_impact(gaps, sample_fps=sample_fps, box_gap_ok=box_ok)
        )
    )
    result.post_impact_cue = _post_impact_cues(track_a, track_b, fps=sample_fps)
    if result.impact_detected:
        sustained_at = _sustained_contact(
            gaps, box_gaps, sample_times, track_a, track_b, fps=sample_fps
        )
        if sustained_at is not None:
            result.post_impact_cue = list(dict.fromkeys(
                result.post_impact_cue + [PostImpactCue.SUSTAINED_CONTACT]
            ))
            result.impact_kind = (
                "rear_end" if _rear_end_geometry(track_a, track_b, sustained_at)
                else "vehicle_vehicle"
            )
            result.notes.append(
                "两车间隙持续贴零且双方仍在运动：按持续接触（追尾/推挤）处理"
                + ("，几何关系为同车道前后车" if result.impact_kind == "rear_end" else "")
            )
    result.contact_index = mask_contact_index
    result.sample_times = sample_times
    box_contact_time = (
        _box_contact_time(box_gaps, sample_times)
        if result.approach_observed
        else None
    )
    result.impact_time_s = (
        box_contact_time
        if box_contact_time is not None
        else _impact_time(
            track_a, track_b,
            gap_time=(
                sample_times[mask_contact_index]
                if mask_contact_index < len(sample_times) else None
            ),
            fps=sample_fps,
        )
    )
    result.validity = MeasurementValidity.VALID
    if not result.post_impact_cue:
        result.notes.append("未检出碰撞后运动学/姿态证据：最多只能登记为疑似碰撞")
    return result


def _approach_observed(
    box_gaps: list[float],
    sample_times: list[float],
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
) -> dict:
    """窗内是否出现"从明显分离收敛到贴近"的接近过程。

    只用框间隙与轨迹位移，避免把 GrabCut 掩码的贴合当成物理接触。
    """
    if not box_gaps or not sample_times:
        return {"observed": False, "first_gap": 0.0, "min_gap": 0.0,
                "speed": 0.0, "displacement_px": 0.0, "motion_responsibility": False}
    first = float(box_gaps[0])
    min_gap = float(min(box_gaps))
    seen_separation = False
    collapse: int | None = None
    for idx, gap in enumerate(box_gaps):
        if gap >= 5.0:
            seen_separation = True
        if seen_separation and gap <= 2.0:
            collapse = idx
            break

    disp_a = track_displacement(track_a)
    disp_b = track_displacement(track_b)
    disp = max(disp_a, disp_b)
    moving = disp >= 8.0
    motion_ok = motion_responsibility_ok(track_a, track_b, disp_a, disp_b)
    speed = 0.0
    if collapse is not None:
        dt = max(1e-6, sample_times[collapse] - sample_times[0])
        speed = (first - min_gap) / dt
    # 接触必须发生在窗内靠后的位置；首帧附近从分离跌到零多半是框抖动。
    min_index = max(2, int(round(len(box_gaps) * 0.1)))
    observed = bool(
        seen_separation
        and first >= 5.0
        and min_gap <= 2.0
        and collapse is not None
        and collapse >= min_index
        and moving
        # 纯行人互相走近、行人从静止车辆前走过：没有"能撞人的一方"在动。
        and motion_ok
        # 队列蠕行/检测抖动也会让框间隙缓慢收敛；低于 10px/s 不算碰撞性接近。
        and speed >= MIN_APPROACH_SPEED_PX_S
    )
    return {
        "observed": observed,
        "first_gap": first,
        "min_gap": min_gap,
        "speed": speed if observed else 0.0,
        "displacement_px": disp,
        "motion_responsibility": motion_ok,
    }


def _box_contact_time(
    box_gaps: list[float], sample_times: list[float], *, tol: float = 2.0
) -> float | None:
    """框间隙"先分离、后归零"的第一次归零时刻（秒）。

    与掩码间隙不同，框间隙不会被阴影/分割外溢提前抹平；在已验证存在接近
    过程的前提下，它是接触时刻最直接的几何证据。
    """
    seen_separation = False
    for gap, t_s in zip(box_gaps, sample_times, strict=False):
        if gap >= 5.0:
            seen_separation = True
        elif seen_separation and gap <= tol:
            return round(float(t_s), 3)
    return None


# ---------------------------------------------------------------------------
def _scaled(bbox, sx: float, sy: float):
    x, y, w, h = (float(v) for v in bbox)
    return (x * sx, y * sy, w * sx, h * sy)


def _mask_overlap(a: np.ndarray, b: np.ndarray) -> float:
    aa, bb = a > 0, b > 0
    inter = float(np.logical_and(aa, bb).sum())
    small = max(1.0, float(min(aa.sum(), bb.sum())))
    return inter / small


def _median_smooth(values: list[float], kernel: int = 3) -> list[float]:
    if len(values) < kernel:
        return values
    out = []
    half = kernel // 2
    for i in range(len(values)):
        lo, hi = max(0, i - half), min(len(values), i + half + 1)
        out.append(float(np.median(values[lo:hi])))
    return out


def _detect_impact(track_a: RoadUserTrack, track_b: RoadUserTrack, *, fps: float) -> bool:
    """冲击型转折：间隙收缩速度或单目标加速度出现稳健突变。"""
    for trk in (track_a, track_b):
        speeds = _speed_series(trk)
        if len(speeds) < 4:
            continue
        arr = np.array([s for _, s in speeds], dtype=np.float64)
        med = float(np.median(arr))
        mad = float(np.median(np.abs(arr - med))) + 1e-6
        # 急停：后段速度相对前段中位数跌 >55%，且绝对跌幅超过噪声 3 倍
        cut = max(2, len(arr) // 3)
        early = float(np.median(arr[:cut]))
        late = float(np.median(arr[-cut:]))
        if early > 5.0 and late < early * 0.45 and (early - late) > 3.0 * mad:
            return True
        # 加速度尖峰
        acc = np.diff(arr) * fps
        if acc.size and float(np.min(acc)) < -max(50.0, 4.0 * float(np.std(acc) + 1e-6)):
            return True
    return False


def _gap_collapse_impact(
    gaps: list[float], *, sample_fps: float, box_gap_ok: bool = False
) -> bool:
    """间隙在 ≤0.5s 内从明显分离跌到归零：这是碰撞的强物理签名。

    它独立于单目标速度曲线：骑手倒地时框会变形，速度序列未必出现干净的
    负加速度，但"两目标之间的距离突然消失"仍然是可测的。

    默认要求归零后至少再保持一帧贴近（防单帧掩码噪声）。但摩托车/骑手的
    接触可能只持续一帧就分开/倒地；此时若**框间隙**在接触时刻也足够小
    （`box_gap_ok`），单帧归零同样按冲击处理——框证据独立于掩码。
    """
    if len(gaps) < 3 or sample_fps <= 0:
        return False
    window = max(1, int(round(0.5 * sample_fps)))
    for i in range(len(gaps)):
        if gaps[i] <= 2.0:
            continue
        j = min(len(gaps) - 1, i + window)
        if min(gaps[i : j + 1]) <= 2.0 and gaps[i] >= max(5.0, 3.0 * 2.0):
            tail = gaps[i : j + 2]
            if sum(1 for g in tail if g <= 2.0) >= 2:
                return True
            if box_gap_ok and any(g <= 2.0 for g in tail):
                return True
    return False


def _impact_time(
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
    *,
    gap_time: float | None,
    fps: float,
) -> float | None:
    """冲击时刻：接触前后 1.5s 内、移动轨迹的**最大减速度**起点。"""
    if gap_time is None or fps <= 0:
        return None
    best: tuple[float, float] | None = None
    for trk in (track_a, track_b):
        speeds = _speed_series(trk)
        if len(speeds) < 3:
            continue
        values = np.array([s for _, s in speeds], dtype=np.float64)
        acc = np.diff(values) * fps
        for idx, value in enumerate(acc):
            t_s = speeds[idx + 1][0]
            if abs(t_s - gap_time) > 1.5:
                continue
            if speeds[idx][1] < 5.0:
                continue
            if value >= 0:
                continue
            if best is None or value < best[0]:
                best = (float(value), float(t_s))
    return round(best[1], 3) if best is not None else None


def _post_impact_cues(
    track_a: RoadUserTrack, track_b: RoadUserTrack, *, fps: float
) -> list[PostImpactCue]:
    cues: list[PostImpactCue] = []
    for trk in (track_a, track_b):
        speeds = _speed_series(trk)
        if len(speeds) >= 4:
            vals = np.array([s for _, s in speeds], dtype=np.float64)
            cut = max(2, len(vals) // 3)
            early = float(np.median(vals[:cut]))
            late = float(np.median(vals[-cut:]))
            if early > 5.0 and late < early * 0.5:
                cues.append(PostImpactCue.DECELERATION)
            if early > 5.0 and late < max(2.0, early * 0.15):
                cues.append(PostImpactCue.STOP)
        if _yaw_change(trk) > 20.0:
            cues.append(PostImpactCue.YAW_CHANGE)
        if _fall_aspect(trk) or _vehicle_rollover_aspect(trk):
            cues.append(PostImpactCue.FALL_ASPECT)
    # 去重且保持稳定顺序
    return list(dict.fromkeys(cues))


_MOTOR_CLASSES = {
    "car", "truck", "bus", "van", "motorcycle", "motorbike", "tricycle",
}


def _sustained_contact(
    gaps: list[float],
    box_gaps: list[float],
    sample_times: list[float],
    track_a: RoadUserTrack,
    track_b: RoadUserTrack,
    *,
    fps: float,
) -> float | None:
    """两车贴零后**持续**保持（默认 ≥0.35s）且双方仍在运动。

    单帧 gap=0 可能来自阴影/分割外溢；持续贴零 + 双方轨迹都在动，才是追尾/推挤
    这种真实物理接触。停放车辆并排、行人从静止车辆前走过不满足“双方都在动”。
    返回持续接触的起始时刻；不满足时返回 None。
    """
    if track_a.class_name not in _MOTOR_CLASSES or track_b.class_name not in _MOTOR_CLASSES:
        return None
    if len(gaps) < 3 or len(box_gaps) < 3:
        return None
    need = max(3, int(round(0.35 * max(1.0, fps))))
    start = None
    for i, gap in enumerate(gaps):
        if gap <= 2.0 and box_gaps[i] <= BOX_CONTACT_TOL:
            start = i
            break
    if start is None:
        return None
    run = 0
    for i in range(start, len(gaps)):
        if gaps[i] <= 2.0:
            run += 1
        else:
            break
    if run < need:
        return None
    if track_displacement(track_a) <= 10.0 or track_displacement(track_b) <= 10.0:
        return None
    return float(sample_times[start]) if start < len(sample_times) else None


def _bbox_at(track: RoadUserTrack, at: float):
    if not track.frames:
        return None
    return min(track.frames, key=lambda f: abs(f.t_s - at)).bbox


def _rear_end_geometry(track_a: RoadUserTrack, track_b: RoadUserTrack, at: float) -> bool:
    """同车道前后车几何：横向重叠高、纵向中心明显错开。"""
    if track_a.class_name not in _MOTOR_CLASSES or track_b.class_name not in _MOTOR_CLASSES:
        return False
    a = _bbox_at(track_a, at)
    b = _bbox_at(track_b, at)
    if a is None or b is None:
        return False
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    overlap_x = max(0.0, min(ax1 + aw, bx1 + bw) - max(ax1, bx1))
    overlap_ratio = overlap_x / max(1.0, min(aw, bw))
    center_a = ay1 + ah / 2.0
    center_b = by1 + bh / 2.0
    vertical_sep = abs(center_a - center_b)
    return overlap_ratio >= 0.40 and vertical_sep >= 0.30 * max(ah, bh)


def _vehicle_rollover_aspect(track: RoadUserTrack) -> bool:
    """机动车翻车线索：框纵横比大幅改变 + 速度明显下降。

    不把普通透视缩放当成翻车：必须同时满足“姿态比变化 ≥45%”和“后段速度 < 前段
    一半（或轨迹终止）”。真正的单方翻车通常两者同时出现。
    """
    if track.class_name not in _MOTOR_CLASSES or len(track.frames) < 6:
        return False
    aspects = [f.bbox[2] / max(1.0, f.bbox[3]) for f in track.frames]
    heights = [f.bbox[3] for f in track.frames]
    cut = max(1, len(aspects) // 3)
    early_aspect = float(np.median(aspects[:cut]))
    late_aspect = float(np.median(aspects[-cut:]))
    if early_aspect <= 0:
        return False
    rel_change = abs(late_aspect - early_aspect) / early_aspect
    aspect_flip = late_aspect > early_aspect * 1.5 or late_aspect < early_aspect * 0.6
    height_drop = float(np.median(heights[-cut:])) < float(np.median(heights[:cut])) * 0.7
    speeds = _speed_series(track)
    if len(speeds) < 4:
        return False
    vals = np.array([s for _, s in speeds], dtype=np.float64)
    speed_cut = max(2, len(vals) // 3)
    early_speed = float(np.median(vals[:speed_cut]))
    late_speed = float(np.median(vals[-speed_cut:]))
    speed_drop = early_speed > 5.0 and late_speed < early_speed * 0.5
    return rel_change >= 0.45 and aspect_flip and (height_drop or speed_drop)


def _speed_series(track: RoadUserTrack) -> list[tuple[float, float]]:
    out = []
    for f0, f1 in zip(track.frames, track.frames[1:], strict=False):
        dt = f1.t_s - f0.t_s
        if dt <= 1e-6:
            continue
        c0 = (f0.bbox[0] + f0.bbox[2] / 2, f0.bbox[1] + f0.bbox[3])
        c1 = (f1.bbox[0] + f1.bbox[2] / 2, f1.bbox[1] + f1.bbox[3])
        out.append((f1.t_s, float(np.hypot(c1[0] - c0[0], c1[1] - c0[1]) / dt)))
    return out


def _yaw_change(track: RoadUserTrack) -> float:
    """航向角最大变化（度）。"""
    vectors = []
    for f0, f1 in zip(track.frames, track.frames[1:], strict=False):
        c0 = (f0.bbox[0] + f0.bbox[2] / 2, f0.bbox[1] + f0.bbox[3] / 2)
        c1 = (f1.bbox[0] + f1.bbox[2] / 2, f1.bbox[1] + f1.bbox[3] / 2)
        if np.hypot(c1[0] - c0[0], c1[1] - c0[1]) > 0.5:
            vectors.append(float(np.degrees(np.arctan2(c1[1] - c0[1], c1[0] - c0[0]))))
    if len(vectors) < 2:
        return 0.0
    diff = [abs((b - a + 180.0) % 360.0 - 180.0) for a, b in zip(vectors, vectors[1:], strict=False)]
    return max(diff) if diff else 0.0


def _fall_aspect(track: RoadUserTrack) -> bool:
    """倒地线索：VRU 框长宽比塌缩（w/h 明显增大）且高度下降。"""
    vru = {"person", "rider", "bicycle", "e_bike", "motorcycle", "tricycle"}
    if track.class_name not in vru or len(track.frames) < 4:
        return False
    aspects = [f.bbox[2] / max(1.0, f.bbox[3]) for f in track.frames]
    heights = [f.bbox[3] for f in track.frames]
    early = float(np.median(aspects[: max(1, len(aspects) // 3)]))
    late = float(np.median(aspects[-max(1, len(aspects) // 3) :]))
    return late > max(1.2, early * 1.5) and float(np.median(heights[-3:])) < float(
        np.median(heights[: max(1, len(heights) // 3)])
    ) * 0.8
