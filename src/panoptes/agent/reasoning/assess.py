"""充分性判据与终止条件（012 T044/FR-028–032；research.md D6）。

**“看够了”不是模型感觉**：每个题型有明确的槽位与门槛；不满足就继续取证或
如实说“无法确定”。这里只判“够不够”，不产生结论。

伪秒级保护：采样率低于 1 fps 时，回答不得声称秒级精度——这是从 VLX-VR 演示
（480p 抽样）里最值得抄的一条纪律。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import CoverageReport, EvidenceSlot, localized
from .question import QuestionPlan


@dataclass
class AssessResult:
    sufficient: bool
    reason: str
    filled: int = 0
    total: int = 0
    note: dict = field(default_factory=lambda: localized("", ""))
    blocking: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "sufficient": self.sufficient,
            "reason": self.reason,
            "filled": self.filled,
            "total": self.total,
            "note": self.note,
            "blocking": list(self.blocking),
        }


def _filled(slots: list[EvidenceSlot]) -> list[EvidenceSlot]:
    return [slot for slot in slots if slot.status == "filled" and slot.evidence_ids]


def assess(plan: QuestionPlan, slots: list[EvidenceSlot],
           coverage: CoverageReport | None, *,
           event_boundaries: int = 0, time_points: list[float] | None = None,
           occlusions: int = 0, identity_ambiguous: bool = False,
           chain_nodes: int = 0, mechanism_observed: bool = False,
            mechanism_evidence: dict[str, Any] | None = None,
           seconds_precision: bool = False,
           fully_watched: bool = False) -> AssessResult:
    """按题型判断证据是否足够；返回结构化理由，供控制器决定再看/终止。"""
    filled = _filled(slots)
    total = len(slots)

    missing = [slot.slot_id for slot in slots if slot.status == "open"]
    blocked = [slot for slot in slots
               if slot.status in ("insufficient", "contradicted")]
    if blocked:
        first = blocked[0]
        return AssessResult(
            sufficient=False, reason=f"slot_{first.status}",
            filled=len(filled), total=total,
            note=first.note or localized("槽位被标记为不足/矛盾。",
                                         "A slot was marked insufficient/contradicted."),
            blocking=[slot.slot_id for slot in blocked])
    if missing:
        return AssessResult(
            sufficient=False, reason="slots_open", filled=len(filled), total=total,
            note=localized(f"仍有 {len(missing)} 个槽位未取证。",
                           f"{len(missing)} slot(s) still open."),
            blocking=missing)

    sampling = (coverage.sampling if coverage else {}) or {}
    fps = float(sampling.get("fps") or 0.0)
    if seconds_precision and 0 < fps < 1.0:
        return AssessResult(
            sufficient=False, reason="sampling_too_coarse", filled=len(filled),
            total=total,
            note=localized(
                f"采样率 {fps:.2f} fps，不足以声称秒级时刻；只能给时间范围。",
                f"Sampling at {fps:.2f} fps cannot support second-level precision; "
                "only a time range is reported."),
            blocking=["sampling"])

    kind = plan.question_type
    points = list(time_points or [])
    if kind == "T2":
        if event_boundaries < 1 and len(points) < 2:
            return AssessResult(
                sufficient=False, reason="no_event_boundary", filled=len(filled),
                total=total,
                note=localized("没有找到事件边界，也少于两个可比对的时间点。",
                               "No event boundary was found and fewer than two "
                               "comparable time points are available."),
                blocking=["event", "time"])
    elif kind == "T3":
        if event_boundaries < 1:
            return AssessResult(
                sufficient=False, reason="state_change_unobserved", filled=len(filled),
                total=total,
                note=localized("没有观察到状态变化时刻。",
                               "The state-change moment was not observed."),
                blocking=["time"])
    elif kind == "T4":
        if occlusions > 0 or identity_ambiguous:
            return AssessResult(
                sufficient=False, reason="count_ambiguous", filled=len(filled),
                total=total,
                note=localized(
                    f"存在 {occlusions} 处遮挡/身份歧义，只能给数量范围，不能给唯一数。",
                    f"{occlusions} occlusion/identity ambiguity case(s) exist; only a "
                    "count range can be reported, not a unique number."),
                blocking=["attribute"])
    elif kind == "T5":
        bound = (
            isinstance(mechanism_evidence, dict)
            and all(mechanism_evidence.get(key) for key in (
                "subject_id", "object_id", "predicate", "evidence_ids",
            ))
            and mechanism_evidence.get("subject_before_object") is True
            and mechanism_evidence.get("alternative_search_evaluated") is True
        )
        if chain_nodes < 3 or not mechanism_observed or not bound:
            return AssessResult(
                sufficient=False, reason="chain_incomplete", filled=len(filled),
                total=total,
                note=localized(
                    "事件链不足三个节点，或缺少主体/客体/关系/时序/机制证据及替代解释评估。",
                    "The chain has fewer than three nodes or lacks subject/object/predicate/"
                    "time bindings, mechanism evidence and an alternative-explanation review."),
                blocking=["relation"])
    elif kind == "T6":
        # 否定/排除类结论必须建立在“整段都细看过”的基础上；仅索引不算。
        if not fully_watched:
            return AssessResult(
                sufficient=False, reason="coverage_insufficient", filled=len(filled),
                total=total,
                note=localized(
                    "覆盖不足，不能否定问题中的预设；只能说“无法确定”。",
                    "Coverage is insufficient to refute the premise; only "
                    "'cannot determine' may be reported."),
                blocking=["counter_evidence"])

    return AssessResult(
        sufficient=True, reason="sufficient", filled=len(filled), total=total,
        note=localized("所有槽位已取证且覆盖充分。",
                       "All slots are filled and coverage is sufficient."))


def low_gain(previous_filled: int, current_filled: int,
             previous_observations: int, current_observations: int) -> bool:
    """新增证据几乎没有增加已填槽位时，继续看下去是浪费预算。"""
    return current_filled <= previous_filled and current_observations <= previous_observations


def oscillating(previous_windows: list[dict], current_windows: list[dict],
                *, tolerance_s: float = 2.0) -> bool:
    """候选窗口在相邻两轮之间来回横跳（中心差很大但集合近似）视为摆动。"""
    def _centers(windows: list[dict]) -> list[float]:
        return sorted((float(w["start_s"]) + float(w["end_s"])) / 2.0 for w in windows)

    left, right = _centers(previous_windows), _centers(current_windows)
    if not left or not right or len(left) != len(right):
        return False
    jumps = [abs(a - b) for a, b in zip(left, right, strict=False)]
    # 候选整体跳到很远的位置、且数量不变：继续看只会重复同一批窗口。
    return max(jumps) > tolerance_s * 5
