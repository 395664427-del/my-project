"""单方事故的轨迹运动学检测（撞固定物 / 翻车）。

为什么需要单独一条路径：P4 的碰撞收口建立在**两个路用户**的间隙曲线上；车辆撞
隔离墩/护栏、自己翻车时，画面里没有第二个可跟踪的路用户，pair 测量要么拿两辆
无关车凑对（jilin 故障窗），要么直接 invalid。模型如果没把“撞护栏/翻车”写进
文本，事件就漏了。

本模块只看**单条车辆轨迹**的物理量：
- 航向突变（>60°）+ 横向位移（>1.5 倍车宽）+ 高速：失控/撞固定物；
- 框纵横比大幅翻转 + 速度骤降/轨迹终止：翻车。

它不是“看到车就报事故”：要求高速进入、明显姿态/航向异常、并且有终止/减速/
大幅横移之一。结果以 `impact_kind=barrier|rollover` 写入 Measurement，taxonomy
据此写“机动车—固定物 / 翻车”，不再依赖 VLM 文本。仍保留人工复核限制：像素
轨迹只能证明“车辆发生了剧烈失控”，不能精确指认撞的是哪一段护栏。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..models.evidence import (
    InvalidReason,
    Measurement,
    MeasurementValidity,
    MeasurementVerdict,
    PostImpactCue,
)
from .motion import track_motion_role
from .types import RoadUserTrack

_MOTOR = {"car", "truck", "bus", "van", "motorcycle", "motorbike", "tricycle"}


@dataclass
class SinglePartyImpact:
    track: RoadUserTrack
    kind: str
    impact_time_s: float
    confidence: float
    track_coverage: float
    cues: list[PostImpactCue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    def to_measurement(self) -> Measurement:
        motion = track_motion_role(self.track, until_t=self.impact_time_s)
        coverage = min(1.0, max(0.0, self.track_coverage))
        # `validity=valid` 的契约要求 track_coverage≥0.70。覆盖不足时不能抛
        # ValidationError 让整条任务退出码 1；降级为 invalid + 原因，事件仍可
        # 作为“疑似单方事故”的线索，但 collision_gate 不得据此 confirmed。
        valid = coverage >= 0.70
        notes = list(self.notes)
        if not valid:
            notes.append(
                f"跟踪覆盖 {coverage:.2f} < 0.70：单方轨迹只能作为线索，"
                "不得据此确认事故"
            )
        return Measurement(
            method="single_track",
            verdict=(MeasurementVerdict.COLLISION if valid
                     else MeasurementVerdict.INVALID),
            impact_detected=True,
            confidence=min(0.95, max(0.5, self.confidence)),
            notes="；".join(notes),
            engine="perception",
            validity=(MeasurementValidity.VALID if valid
                      else MeasurementValidity.INVALID),
            invalid_reason=(None if valid
                            else InvalidReason.INSUFFICIENT_TRACK_COVERAGE),
            track_ids=[self.track.track_id],
            pair_labels=[str(self.track.class_name or "")],
            track_motion=[motion],
            track_coverage=coverage,
            identity_distinct=True,
            post_impact_cue=list(self.cues),
            impact_kind=self.kind,
            metric_valid=False,
        )


def _center(frame) -> tuple[float, float]:
    b = frame.bbox
    return (b[0] + b[2] / 2.0, b[1] + b[3] / 2.0)


def _filtered_centers(frames) -> list[tuple[float, float]]:
    """5 点中值滤波：抑制单帧框跳变（遮挡/ID 抖动），保留持续横移/转向。"""
    raw = [_center(f) for f in frames]
    out: list[tuple[float, float]] = []
    for i in range(len(raw)):
        window = raw[max(0, i - 2): min(len(raw), i + 3)]
        out.append((
            float(np.median([p[0] for p in window])),
            float(np.median([p[1] for p in window])),
        ))
    return out


def _headings(frames) -> list[tuple[float, float]]:
    """返回 `(t, 航向角)`；用至少 0.25s 的基线 + 中值滤波，避免逐帧抖动。"""
    centers = _filtered_centers(frames)
    by_time = [(f.t_s, c) for f, c in zip(frames, centers, strict=False)]
    out: list[tuple[float, float]] = []
    for i, (t0, c0) in enumerate(by_time):
        for t1, c1 in by_time[i + 1:]:
            dt = t1 - t0
            if dt < 0.25:
                continue
            if math.hypot(c1[0] - c0[0], c1[1] - c0[1]) < 2.0:
                continue
            out.append((t1, math.degrees(math.atan2(c1[1] - c0[1], c1[0] - c0[0]))))
            break
    return out


def _max_heading_change(headings: list[tuple[float, float]], window_s: float = 0.8) -> tuple[float, float | None]:
    """返回 `(最大航向变化, 首次显著变化时刻)`。

    冲击时刻取**首次** >=60° 的变化，而不是全轨迹最大值：轨迹末尾的框抖动/
    出画也可能制造更大的角度，会把撞击时刻推到片尾。
    """
    best = 0.0
    at: float | None = None
    first_strong: float | None = None
    for i, (t0, a0) in enumerate(headings):
        for t1, a1 in headings[i + 1:]:
            if t1 - t0 > window_s:
                break
            diff = abs((a1 - a0 + 180.0) % 360.0 - 180.0)
            if diff > best:
                best, at = diff, t1
            if diff >= 60.0 and first_strong is None:
                first_strong = t1
    return best, first_strong or at


def _speed_before_after(frames, at: float, window_s: float = 1.0) -> tuple[float, float]:
    centers = _filtered_centers(frames)
    by_time = list(zip(frames, centers, strict=False))
    pairs = list(zip(by_time, by_time[1:], strict=False))
    speeds = [
        (b.t_s, math.hypot(c1[0] - c0[0], c1[1] - c0[1]) / max(1e-3, b.t_s - a.t_s))
        for (a, c0), (b, c1) in pairs
    ]
    before = [s for t, s in speeds if at - window_s <= t <= at]
    after = [s for t, s in speeds if at <= t <= at + window_s]
    return (
        float(np.median(before)) if before else 0.0,
        float(np.median(after)) if after else 0.0,
    )


def _aspect_and_height(frames) -> tuple[float, float, float, float]:
    aspects = [max(1.0, f.bbox[2]) / max(1.0, f.bbox[3]) for f in frames]
    heights = [f.bbox[3] for f in frames]
    cut = max(1, len(frames) // 3)
    return (
        float(np.median(aspects[:cut])),
        float(np.median(aspects[-cut:])),
        float(np.median(heights[:cut])),
        float(np.median(heights[-cut:])),
    )


def detect_single_party_impact(
    tracks: list[RoadUserTrack],
    *,
    t_start: float,
    t_end: float,
    fps: float,
) -> SinglePartyImpact | None:
    best: SinglePartyImpact | None = None
    for track in tracks:
        frames = track.frames or []
        if track.class_name not in _MOTOR or len(frames) < 8:
            continue
        span = max(1e-3, frames[-1].t_s - frames[0].t_s)
        if span < 1.0:
            continue
        widths = [max(1.0, f.bbox[2]) for f in frames]
        centers = _filtered_centers(frames)
        xs = [c[0] for c in centers]
        lateral_span = max(xs) - min(xs)
        median_width = float(np.median(widths))
        pairs = list(zip(frames, centers, strict=False))
        step_speeds = [
            math.hypot(c1[0] - c0[0], c1[1] - c0[1]) / max(1e-3, b.t_s - a.t_s)
            for (a, c0), (b, c1) in zip(pairs, pairs[1:], strict=False)
        ]
        median_speed = float(np.median(step_speeds)) if step_speeds else 0.0
        max_speed = max(step_speeds) if step_speeds else 0.0
        headings = _headings(frames)
        max_yaw, yaw_at = _max_heading_change(headings)
        aspect0, aspect1, height0, height1 = _aspect_and_height(frames)
        aspect_rel = abs(aspect1 - aspect0) / max(1e-3, aspect0)
        speed_before, speed_after = _speed_before_after(
            frames, yaw_at if yaw_at is not None else frames[-1].t_s
        )
        # 单方事件的覆盖按**该轨迹自身的可见跨度**算：车辆可能只在候选窗后段
        # 出现；用整个候选窗做分母会把“事件段跟得很好”误判成覆盖不足。
        coverage = min(1.0, len(frames) / max(1.0, span * max(1.0, fps)))

        # 撞固定物/失控：**中位速度**足够（排除停放车框抖动）+ 航向突变 +
        # 横向位移 ≥2.5 倍车宽（或 ≥1.5 倍且伴随 ≥40% 降速）。
        # 中位速度是关键：停放车辆的单帧 ID 抖动会产生 1000+px/s 的“最大速度”，
        # 用最大值会把路边静止卡车误判成失控。
        speed_drop = speed_before > 5.0 and speed_after < speed_before * 0.6
        barrier = (
            median_speed >= 15.0
            and max_yaw >= 60.0
            and median_width > 0
            and (
                lateral_span >= 2.5 * median_width
                or (lateral_span >= 1.5 * median_width and speed_drop)
            )
        )
        # 翻车：框纵横比大幅翻转 + **框高度塌缩** + 速度骤降/停止。
        # 只靠“轨迹结束”会把车辆驶出画面误判成翻车，因此不作为充分条件。
        rollover = (
            median_speed >= 10.0
            and aspect_rel >= 0.45
            and (aspect1 > aspect0 * 1.5 or aspect1 < aspect0 * 0.6)
            and height0 > 0
            and height1 < height0 * 0.8
            and (speed_drop or (speed_before > 5.0 and speed_after < speed_before * 0.4))
        )
        if not (barrier or rollover):
            continue

        kind = "rollover" if rollover and not barrier else "barrier"
        if rollover and barrier:
            kind = "rollover" if aspect_rel >= 0.6 else "barrier"
        cues: list[PostImpactCue] = [PostImpactCue.YAW_CHANGE]
        if max_yaw >= 60.0 and lateral_span >= 2.0 * median_width:
            cues.append(PostImpactCue.LOSS_OF_CONTROL)
        if speed_before > 5.0 and speed_after < speed_before * 0.5:
            cues.append(PostImpactCue.DECELERATION)
        if speed_before > 5.0 and speed_after < max(2.0, speed_before * 0.15):
            cues.append(PostImpactCue.STOP)
        if rollover:
            cues.append(PostImpactCue.FALL_ASPECT)
        confidence = 0.62
        if lateral_span >= 2.5 * median_width:
            confidence += 0.06
        if max_yaw >= 90.0:
            confidence += 0.05
        if PostImpactCue.STOP in cues or PostImpactCue.DECELERATION in cues:
            confidence += 0.05
        if rollover:
            confidence += 0.05
        impact_time = (
            round(float(yaw_at), 3)
            if yaw_at is not None
            else round(float(frames[len(frames) // 2].t_s), 3)
        )
        notes = [
            f"单方轨迹运动学：{track.class_name} 航向最大变化 {max_yaw:.0f}°、"
            f"横向位移 {lateral_span / max(1.0, median_width):.1f} 倍车宽、"
            f"峰值速度 {max_speed:.0f}px/s；判为"
            + ("翻车" if kind == "rollover" else "撞固定物/失控")
            + "（像素证据，接触部位需人工复核）"
        ]
        candidate = SinglePartyImpact(
            track=track, kind=kind, impact_time_s=impact_time,
            confidence=min(0.92, confidence), track_coverage=coverage,
            cues=list(dict.fromkeys(cues)), notes=notes,
            metrics={
                "max_yaw_deg": round(max_yaw, 1),
                "lateral_span_px": round(lateral_span, 1),
                "median_width_px": round(median_width, 1),
                "max_speed_px_s": round(max_speed, 1),
                "aspect_ratio_change": round(aspect_rel, 3),
            },
        )
        if best is None or candidate.confidence > best.confidence:
            best = candidate
    return best
