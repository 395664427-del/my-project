"""分层评测指标（spec 008 FR-033 / SC-001~008）。

口径：
- **事件召回**：GT 事件被 ±1s 内的同类型预测命中；
- **误报率**：未被 GT 命中的预测事件数 / 总时长（分钟）；
- **定位命中**：GT 事件中心与最近同类预测中心差 ≤1.0s；
- **测量有效率**：有效测量 / 全部预测事件；
- **invalid 预测**不参与 TP/FN/FP（单列），但 confirmed+invalid 是硬门禁；
- 硬负样本上任何 confirmed collision 都记 `hard_negative_confirmed`。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from .normalize import Prediction

COLLISION_TYPES = {"collision", "scratch"}
NEAR_TYPES = {"near_miss"}


@dataclass
class SceneMetric:
    scene_type: str = "all"
    camera_mode: str = "all"
    cases: int = 0
    gt_events: int = 0
    predictions: int = 0
    true_positives: int = 0
    false_positives: int = 0
    false_negatives: int = 0
    localization_hits: int = 0
    type_correct: int = 0
    valid_measurements: int = 0
    invalid_predictions: int = 0
    id_switch_count: int = 0
    confirmed_with_invalid_measurement: int = 0
    hard_negative_confirmed: int = 0
    duration_s: float = 0.0

    @property
    def event_recall(self) -> float | None:
        if self.gt_events == 0:
            return None
        return round(self.true_positives / self.gt_events, 4)

    @property
    def false_events_per_minute(self) -> float:
        minutes = max(self.duration_s / 60.0, 1e-9)
        return round(self.false_positives / minutes, 4)

    @property
    def localization_hit_rate(self) -> float:
        return round(self.localization_hits / max(1, self.gt_events), 4)

    @property
    def type_accuracy(self) -> float:
        return round(self.type_correct / max(1, self.true_positives), 4)

    @property
    def measurement_validity_rate(self) -> float:
        return round(self.valid_measurements / max(1, self.predictions), 4)

    def add(self, other: "SceneMetric") -> None:
        for name in (
            "cases", "gt_events", "predictions", "true_positives", "false_positives",
            "false_negatives", "localization_hits", "type_correct",
            "valid_measurements", "invalid_predictions", "id_switch_count",
            "confirmed_with_invalid_measurement", "hard_negative_confirmed",
        ):
            setattr(self, name, getattr(self, name) + getattr(other, name))
        self.duration_s += other.duration_s

    def to_dict(self) -> dict:
        return {
            "scene_type": self.scene_type,
            "camera_mode": self.camera_mode,
            "cases": self.cases,
            "gt_events": self.gt_events,
            "predictions": self.predictions,
            "true_positives": self.true_positives,
            "false_positives": self.false_positives,
            "false_negatives": self.false_negatives,
            "event_recall": self.event_recall,
            "false_events_per_minute": self.false_events_per_minute,
            "localization_hit_rate": self.localization_hit_rate,
            "type_accuracy": self.type_accuracy,
            "measurement_validity_rate": self.measurement_validity_rate,
            "id_switch_count": self.id_switch_count,
            "confirmed_with_invalid_measurement": self.confirmed_with_invalid_measurement,
            "hard_negative_confirmed": self.hard_negative_confirmed,
            "invalid_predictions": self.invalid_predictions,
            "duration_s": round(self.duration_s, 3),
        }


@dataclass
class CaseResult:
    case_id: str
    scene_type: str
    camera_mode: str
    hard_negative: bool
    duration_s: float
    predictions: list[Prediction] = field(default_factory=list)
    gt_events: list[dict] = field(default_factory=list)
    metric: SceneMetric | None = None
    errors: list[str] = field(default_factory=list)


def evaluate(cases: list[CaseResult]) -> dict:
    overall = SceneMetric()
    groups: dict[tuple[str, str], SceneMetric] = defaultdict(
        lambda: SceneMetric()
    )
    for case in cases:
        metric = _case_metric(case)
        case.metric = metric
        overall.add(metric)
        key = (case.scene_type, case.camera_mode)
        groups[key].scene_type, groups[key].camera_mode = key
        groups[key].add(metric)
    overall.scene_type = "all"
    overall.camera_mode = "all"
    return {
        "overall": overall.to_dict(),
        "groups": [m.to_dict() for m in sorted(
            groups.values(), key=lambda m: (m.scene_type, m.camera_mode)
        )],
        "cases": [
            {
                "case_id": c.case_id,
                "scene_type": c.scene_type,
                "camera_mode": c.camera_mode,
                "hard_negative": c.hard_negative,
                "predictions": [p.event_id for p in c.predictions],
                "gt_events": len(c.gt_events),
                "event_recall": c.metric.event_recall if c.metric else None,
                "hard_negative_confirmed": c.metric.hard_negative_confirmed if c.metric else 0,
                "errors": c.errors,
            }
            for c in cases
        ],
        "hard_negative_cases": [c.case_id for c in cases if c.hard_negative],
    }


def _case_metric(case: CaseResult) -> SceneMetric:
    m = SceneMetric(
        scene_type=case.scene_type,
        camera_mode=case.camera_mode,
        cases=1,
        duration_s=case.duration_s,
    )
    gt_events = case.gt_events or []
    m.gt_events = len(gt_events)
    valid = [p for p in case.predictions if not p.invalid]
    invalid = [p for p in case.predictions if p.invalid]
    m.predictions = len(case.predictions)
    m.invalid_predictions = len(invalid)
    m.valid_measurements = sum(1 for p in valid if p.validity == "valid")
    m.confirmed_with_invalid_measurement = sum(
        1 for p in case.predictions if p.confirmed and p.invalid
    )
    m.id_switch_count = max((p.id_switch_suspects for p in case.predictions), default=0)
    if case.hard_negative:
        m.hard_negative_confirmed = sum(
            1 for p in valid if p.confirmed and p.type in COLLISION_TYPES
        )
        # 硬负样本上的任何预测都是误报（invalid 单列，不参与 FP）
        m.false_positives = len(valid)
        m.false_negatives = 0
        return m

    used: set[int] = set()
    for gt in gt_events:
        center = (float(gt.get("t_start", 0.0)) + float(gt.get("t_end", 0.0))) / 2.0
        gt_type = str(gt.get("type") or gt.get("label") or "collision")
        # 定位：最近预测（不限类型；类型另算 type_accuracy）
        if valid:
            nearest = min(valid, key=lambda p: abs(p.t_center - center))
            if abs(nearest.t_center - center) <= 1.0:
                m.localization_hits += 1
        candidates = [
            (i, p) for i, p in enumerate(valid)
            if i not in used and abs(p.t_center - center) <= 1.0
        ]
        if candidates:
            idx, pred = min(candidates, key=lambda item: abs(item[1].t_center - center))
            used.add(idx)
            m.true_positives += 1
            if _type_group(pred.type) == _type_group(gt_type):
                m.type_correct += 1
        else:
            m.false_negatives += 1
    m.false_positives = sum(1 for i, _ in enumerate(valid) if i not in used)
    return m


def _type_group(value: str) -> str:
    if value in COLLISION_TYPES:
        return "collision"
    if value in NEAR_TYPES:
        return "near_miss"
    return value
