"""确定性测量有效性与事件决策（spec 008 FR-015~018）。

决策顺序写死为：**invalid → collision → near-miss → normal**。
这不是"优先级口味"，而是诚实降级：测量无效时，任何物理读数（包括 gap=0）
都不能被解释为接触；否则白车超车段会再次被 confirmed（gap=0 来自框重叠）。
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models.evidence import (
    InvalidReason,
    MeasurementValidity,
    MeasurementVerdict,
    PostImpactCue,
)
from .contact import ContactResult
from .features import PairFeatures
from .types import (
    CalibrationProfile,
    EventDecision,
    EventDecisionState,
    MeasurementEvidence,
)


@dataclass
class DecisionThresholds:
    gap_zero_tol_px: float = 2.0
    min_track_coverage: float = 0.70
    shrink_ratio: float = 0.5
    min_ttc_s: float = 1.5
    min_confidence: float = 0.5


def decide(
    features: PairFeatures,
    contact: ContactResult,
    calibration: CalibrationProfile,
    *,
    thresholds: DecisionThresholds | None = None,
    scene_route_id: str = "",
    event_type_id: str = "collision",
    primitive: str = "contact",
) -> EventDecision:
    th = thresholds or DecisionThresholds()
    m = MeasurementEvidence(
        pair_track_ids=[features.track_a, features.track_b],
        method=contact_method(calibration, contact),
        gap_series_px=list(contact.gap_series_px),
        gap_series_m=list(features.geometry.gap_m_series),
        gap_min_px=contact.gap_min_px,
        gap_end_px=contact.gap_end_px,
        gap_min_m=features.geometry.gap_min_m,
        gap_end_m=features.geometry.gap_end_m,
        ttc_min_s=features.ttc_s,
        pet_s=features.pet_s,
        impact_detected=contact.impact_detected,
        post_impact_cue=list(contact.post_impact_cue),
        impact_kind=contact.impact_kind,
        identity_distinct=contact.identity_distinct,
        track_coverage=contact.track_coverage,
        metric_valid=calibration.metric_valid,
        validity=contact.validity,
        invalid_reason=contact.invalid_reason,
        confidence=_confidence(contact, th),
        notes=list(contact.notes) + list(features.notes),
    )
    reasons: list[str] = []
    limitations: list[str] = []
    if m.validity is MeasurementValidity.INVALID:
        reasons.append(f"invalid:{m.invalid_reason.value if m.invalid_reason else 'unknown'}")
        limitations.append(invalid_reason_text(m.invalid_reason))
        state = EventDecisionState.MEASUREMENT_INVALID
        verdict = MeasurementVerdict.INVALID
    else:
        gap_zero = m.gap_min_px is not None and m.gap_min_px <= th.gap_zero_tol_px
        closing = features.gap_closing_ratio >= th.shrink_ratio
        low_ttc = m.ttc_min_s is not None and m.ttc_min_s <= th.min_ttc_s
        strong_cue = any(
            c in (
                PostImpactCue.DECELERATION,
                PostImpactCue.STOP,
                PostImpactCue.FALL_ASPECT,
                PostImpactCue.DEBRIS,
                PostImpactCue.LOSS_OF_CONTROL,
            )
            for c in m.post_impact_cue
        ) or (
            PostImpactCue.SUSTAINED_CONTACT in m.post_impact_cue
            and m.impact_kind == "rear_end"
        )
        if not contact.ground_plane_consistent:
            # 接地点高度差过大：两个目标在不同纵深/车道，二维重叠不是接触。
            verdict = MeasurementVerdict.NORMAL
            state = EventDecisionState.NO_EVENT
            reasons.append("ground_plane_mismatch")
            limitations.append(
                "接触时刻两个目标的接地点高度差过大（不同纵深/车道）："
                "二维框/掩码重叠不作为接触证据"
            )
        elif not contact.approach_observed:
            # 首帧就贴合/长期并行、双方没有接近过程：这是二维画面重叠，不是接触。
            # 停放车辆并排、行人从静止车辆前走过都属于这种形态；不得登记为险情/碰撞。
            verdict = MeasurementVerdict.NORMAL
            state = EventDecisionState.NO_EVENT
            reasons.append("no_approach_in_window")
            limitations.append(
                "窗内未观察到接近过程（首帧即重叠或双方基本静止）："
                "二维重叠/掩码贴零不作为接触证据"
            )
        elif gap_zero and strong_cue:
            # 碰撞至少要有一种强碰撞后证据（急减速/停止/倒地/抛洒物）。
            # 仅有偏航/冲击转折会把"正常转弯/另一车道驶过"确认成碰撞。
            verdict = MeasurementVerdict.COLLISION
            reasons.extend(["gap_zero", "strong_post_cue"])
            if m.impact_detected:
                reasons.append("impact")
            reasons.extend(f"post_cue:{c.value}" for c in m.post_impact_cue)
            if _confirmed(m, th, strong_cue=strong_cue):
                state = EventDecisionState.CONFIRMED_COLLISION
            else:
                state = EventDecisionState.SUSPECTED_COLLISION
                limitations.append(_suspect_reason(m, th, strong_cue=strong_cue))
        elif gap_zero:
            # 掩码间隙归零但只有偏航/一般速度变化，没有强碰撞后证据：
            # 这更像近距离通过或正常转弯，不足以登记为碰撞。
            verdict = MeasurementVerdict.NEAR_MISS
            state = EventDecisionState.NEAR_MISS
            reasons.append("gap_zero_without_strong_post_cue")
            limitations.append(
                "掩码间隙归零但缺少强碰撞后证据（急减速/停止/倒地/抛洒物；"
                "仅偏航不足以定型）：按险情登记，不按碰撞定型"
            )
        elif closing or low_ttc:
            verdict = MeasurementVerdict.NEAR_MISS
            state = EventDecisionState.NEAR_MISS
            reasons.extend(["gap_closing" if closing else "low_ttc"])
        else:
            verdict = MeasurementVerdict.NORMAL
            state = EventDecisionState.NO_EVENT
            reasons.append("no_contact_no_approach")

    if not calibration.metric_valid:
        limitations.append(
            "无米制标定：距离/TTC 为像素或相对测量，报告不得给出米制结论"
        )
    if m.validity is MeasurementValidity.VALID and m.confidence < th.min_confidence:
        limitations.append(
            f"测量置信度 {m.confidence:.2f} < {th.min_confidence:.2f}：不得作为已确认碰撞"
        )

    # 把 verdict 写回证据：MeasurementEvidence 本身不携带 verdict，
    # 这样契约（测量证据）与决策状态（事件判定）保持分离。
    t_contact = None
    if state in (
        EventDecisionState.CONFIRMED_COLLISION,
        EventDecisionState.SUSPECTED_COLLISION,
    ) and contact.gap_series_px:
        if contact.impact_time_s is not None:
            # 优先用最大减速度时刻：掩码首次贴零会被阴影/外溢提前。
            t_contact = round(contact.impact_time_s, 3)
        elif contact.contact_index is not None:
            dt = max(1e-6, (features.t_end - features.t_start) / max(1, len(contact.gap_series_px)))
            t_contact = round(features.t_start + contact.contact_index * dt, 3)

    return EventDecision(
        state=state,
        event_type_id=event_type_id,
        primitive=primitive,
        party_track_ids=[features.track_a, features.track_b],
        t_start=features.t_start,
        t_end=features.t_end,
        t_contact_est=t_contact,
        confidence=m.confidence,
        measurement=m,
        limitations=limitations,
        reason_codes=reasons + ([f"verdict:{verdict.value}"] if state is not EventDecisionState.MEASUREMENT_INVALID else []),
        human_review=True,
    )


def unavailable_decision(
    *,
    track_ids: list[int] | None = None,
    reason: InvalidReason = InvalidReason.MODEL_UNAVAILABLE,
    notes: list[str] | None = None,
    t_start: float = 0.0,
    t_end: float = 0.0,
    event_type_id: str = "collision",
) -> EventDecision:
    """感知不可用：明确 measurement-invalid，绝不输出 normal/未接触。"""
    m = MeasurementEvidence(
        pair_track_ids=(track_ids or [0, 0])[:2] if len(track_ids or []) >= 2 else [0, 0],
        method="template_fallback",
        validity=MeasurementValidity.INVALID,
        invalid_reason=reason,
        notes=list(notes or []),
    )
    return EventDecision(
        state=EventDecisionState.MEASUREMENT_INVALID,
        event_type_id=event_type_id,
        party_track_ids=list(track_ids or []),
        t_start=t_start,
        t_end=max(t_end, t_start),
        confidence=0.0,
        measurement=m,
        limitations=[invalid_reason_text(reason)],
        reason_codes=[f"invalid:{reason.value}"],
    )


def _confirmed(
    m: MeasurementEvidence, th: DecisionThresholds, *, strong_cue: bool
) -> bool:
    return (
        m.validity is MeasurementValidity.VALID
        and m.impact_detected
        # 仅凭 yaw_change（车身偏航）不足以定型：车辆在路口正常转弯也会出现。
        # confirmed 必须是急减速/停止/倒地/抛洒物这类强碰撞后证据。
        and strong_cue
        and m.identity_distinct
        and m.track_coverage >= th.min_track_coverage
        and m.confidence >= th.min_confidence
    )


def _suspect_reason(
    m: MeasurementEvidence, th: DecisionThresholds, *, strong_cue: bool
) -> str:
    reasons = []
    if not m.impact_detected:
        reasons.append("未检出冲击型转折")
    if not m.post_impact_cue:
        reasons.append("缺少碰撞后证据（急减速/偏航/倒地/停止）")
    elif not strong_cue:
        reasons.append("碰撞后证据仅有偏航（急减速/停止/倒地/抛洒物缺失），不足以定型")
    if m.track_coverage < th.min_track_coverage:
        reasons.append(f"跟踪覆盖 {m.track_coverage:.2f} < {th.min_track_coverage:.2f}")
    if m.confidence < th.min_confidence:
        reasons.append(f"测量置信度 {m.confidence:.2f} < {th.min_confidence:.2f}")
    return "间隙归零但证据不足，按疑似碰撞登记：" + "；".join(reasons or ["综合置信度不足"])


def _confidence(contact: ContactResult, th: DecisionThresholds) -> float:
    if contact.validity is not MeasurementValidity.VALID:
        return 0.0
    base = min(contact.track_coverage, contact.identity_distinct and 1.0 or 0.0)
    evidence = min(1.0, 0.55 + 0.12 * len(contact.post_impact_cue) + (0.1 if contact.impact_detected else 0.0))
    return round(max(0.0, min(1.0, base * evidence)), 3)


def contact_method(calibration: CalibrationProfile, contact: ContactResult) -> str:
    if calibration.method == "ground_homography" and calibration.metric_valid:
        return "ground_homography"
    if calibration.method == "scale_ttc":
        return "scale_ttc"
    if contact.validity is MeasurementValidity.VALID:
        return "pixel_scan"
    return "template_fallback"


def invalid_reason_text(reason: InvalidReason | None) -> str:
    mapping = {
        InvalidReason.IDENTITY_NOT_DISTINCT: "身份不可分：两个轨迹落在同一物体上，间隙归零不作为接触证据",
        InvalidReason.SCALE_JUMP: "尺度单帧跳变：疑似跟踪身份切换，测量不可信",
        InvalidReason.INSUFFICIENT_TRACK_COVERAGE: "跟踪覆盖不足：目标在关键时段大量丢失，测量不足以定型",
        InvalidReason.GAP_SCAN_DEGENERATE: "间隙扫描退化：夜间/低对比度/目标过小，无法可靠定界",
        InvalidReason.CALIBRATION_MISSING: "标定缺失：无法输出米制距离",
        InvalidReason.CAMERA_MOTION_UNCOMPENSATED: "相机运动未补偿：相对位移不可信",
        InvalidReason.MODEL_UNAVAILABLE: "感知模型不可用：本次未执行接触测量",
        InvalidReason.BUDGET_SKIPPED: "预算不足：测量被跳过",
    }
    return mapping.get(reason, "测量无效：原因未知") if reason else "测量无效：原因未知"
