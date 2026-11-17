"""持有关系 / 交接事件 / 实例台账（033 · T045 · FR-035..047 · 不变量 I8/I10）。

**为什么要有账本**：计数和时长不能从自然语言推出来。"抽了几支 / 摔倒几次 / 等了多久"
必须有一个可核对的容器，且每条都带**测量判据**与证据帧。本模块只做容器与判定规则，
不接检测/跟踪/模型——观测由调用方（track / measure / vision）产出后写进来。

对象：

| 对象 | 回答什么 | 关键约束 |
|---|---|---|
| `Holding` | "这段时间谁持有它" | 持有者必须是 `holder_entity_id` **或** `region_id`（二选一），自由文本不算 |
| `Handover` | "什么时候从 → 到换手" | 引用 id + holding_id；看不清持有者 → `unknown_holder=True` + 候选，**不编造身份** |
| `Instance` | "第几次发生、凭什么" | `measurement{value,unit,method,validity}`；无 valid 判据 → 只算候选，不计数 |
| `InstanceLedger` | 计数 / 序号 / 时长 | `add/merge/split/ordinal_map/list/count`；合并拆分留痕并保留 `ordinal_map` |

四条纪律：

1. **计数必有判据（I10）**：`count()` 只在**全部**实例都有 `validity="valid"` 的 measurement
   时给数字；否则 `count=None`，只给"候选实例 N 个（不计数）"+ 缺判据清单。
2. **计数必须给清单（FR-044）**：`count()` 同时返回逐实例的 id / 起止 / 方法 / 判据 / 证据，
   不允许只回一个数字。
3. **合并/拆分留痕（FR-046）**：`instance_id` 跨合并保持不变（保留最早者的 id），
   被合并者进 `merged_from`；合并/拆分记录写进 `audit()`，含**前后计数与前后 ordinal_map**，
   供"第 3 次"这类历史引用追溯。
4. **时长给上下界（FR-047/048）**：`duration()` 给 `at_least_s / at_most_s / uncertainty_s=±3s`；
   实例之间不连续时 `contiguous=False` + `gaps_s`，并在 `note_zh/en` 明说"时长不连续"。

**边界**：本模块不产生观测、不做身份认定（`unknown_holder` 就是"看不清"的落点）、
不把"没有记录"当成"没有发生"（空台账的措辞会提示覆盖范围未声明）。测量口径由调用方提供，
本模块只校验 `validity` 与字段完整性。
"""

from __future__ import annotations

import copy
import math
import uuid
from dataclasses import dataclass, field, replace
from typing import Any, Mapping, Sequence

from panoptes.agent.session.actions import (
    ActionInstance,
    InstanceBoundary,
    LedgerPhase,
    LedgerPhaseEvidence,
    PhaseEvidence,
    ProcessEvidenceTrack,
    Reason,
)

#: measurement.validity 允许值（与 `agent/tools/measure.py` 同一口径）。
MEASUREMENT_VALIDITIES: tuple[str, ...] = ("valid", "invalid")

#: 持有者引用类别（交接候选里必须写明）。
HOLDER_KINDS: tuple[str, ...] = ("entity", "region")

#: FR-047：时长边界不确定性 ±3 秒。
DURATION_UNCERTAINTY_S = 3.0

#: 设计 §6.3：交接事件置信 = min(持有者识别置信, 物体识别置信) × 0.8。
HANDOVER_CONFIDENCE_FACTOR = 0.8


class LedgerError(ValueError):
    """账本错误基类。"""


class InvalidMeasurement(LedgerError):
    """测量判据字段不成形。"""


class InvalidHolding(LedgerError):
    """持有关系不合法（缺持有者 / 同时给两类持有者 / 缺证据）。"""


class InvalidHandover(LedgerError):
    """交接事件不合法（持有者不清却没候选 / 编造身份）。"""


class InvalidInstance(LedgerError):
    """实例字段不合法（时间倒序 / 缺证据等）。"""


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _num(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise LedgerError(f"{label} 必须是数值，收到 {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise LedgerError(f"{label} 必须是数值，收到 {value!r}") from exc
    if not math.isfinite(number):
        raise LedgerError(f"{label} 必须是有限数值，收到 {value!r}")
    return number


def _time(value: Any, label: str) -> float:
    number = _num(value, label)
    if number < 0:
        raise LedgerError(f"{label} 不能为负，收到 {number!r}")
    return round(number, 6)


def _confidence(value: Any, label: str = "confidence") -> float:
    number = _num(value, label)
    if not 0.0 <= number <= 1.0:
        raise LedgerError(f"{label} 必须在 0–1，收到 {number!r}")
    return round(number, 4)


def _text(value: Any, label: str, *, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise LedgerError(f"{label} 不能为空")
    return text


def _evidence(values: Sequence[str] | None, label: str = "evidence",
              *, required: bool = True) -> tuple[str, ...]:
    items = tuple(str(item).strip() for item in (values or ()))
    items = tuple(item for item in items if item)
    if required and not items:
        raise LedgerError(f"{label} 不能为空：没有证据帧的断言不可审计")
    return items


def _evidence_union(*groups: Sequence[str]) -> tuple[str, ...]:
    merged: list[str] = []
    for group in groups:
        for item in group:
            text = str(item or "").strip()
            if text and text not in merged:
                merged.append(text)
    return tuple(merged)


def _uncertainty(boundary: Mapping[str, Any] | None, key: str) -> float:
    if not isinstance(boundary, Mapping):
        return DURATION_UNCERTAINTY_S
    value = boundary.get(key, DURATION_UNCERTAINTY_S)
    number = _num(value, key)
    if number < 0:
        raise LedgerError(f"{key} 不能为负，收到 {number!r}")
    return round(number, 3)


@dataclass(frozen=True)
class Measurement:
    """一次可复算的测量判据。**没有 valid 判据就没有计数**（FR-043 / I10）。"""

    value: float
    unit: str
    method: str
    validity: str = "valid"
    reason: str = ""

    def __post_init__(self) -> None:
        try:
            value = _num(self.value, "measurement.value")
            unit = _text(self.unit, "measurement.unit")
            method = _text(self.method, "measurement.method")
            validity = _text(self.validity, "measurement.validity")
        except LedgerError as exc:
            raise InvalidMeasurement(str(exc)) from exc
        if validity not in MEASUREMENT_VALIDITIES:
            raise InvalidMeasurement(
                f"measurement.validity 必须是 {'/'.join(MEASUREMENT_VALIDITIES)}，收到 {validity!r}")
        object.__setattr__(self, "value", round(value, 6))
        object.__setattr__(self, "unit", unit)
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "validity", validity)
        object.__setattr__(self, "reason", str(self.reason or ""))

    @property
    def valid(self) -> bool:
        return self.validity == "valid"

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "unit": self.unit,
            "method": self.method,
            "validity": self.validity,
            "reason": self.reason,
        }

    @classmethod
    def coerce(cls, value: "Measurement | Mapping[str, Any] | None") -> "Measurement | None":
        """接受 Measurement / dict / None；字段缺失按 invalid 报错，不猜。"""
        if value is None or isinstance(value, Measurement):
            return value
        if isinstance(value, Mapping):
            missing = [key for key in ("value", "unit", "method") if key not in value]
            if missing:
                raise InvalidMeasurement(f"measurement 缺字段：{', '.join(missing)}")
            return cls(value=value["value"], unit=value["unit"], method=value["method"],
                       validity=str(value.get("validity") or "valid"),
                       reason=str(value.get("reason") or ""))
        raise InvalidMeasurement(f"measurement 必须是 Measurement/dict/None，收到 {type(value).__name__}")


@dataclass(frozen=True)
class Instance:
    """一次具体发生（FR-044）。`measurement=None` 或 invalid → 只能算候选实例。"""

    instance_id: str
    kind: str
    t_start: float
    t_end: float
    method: str
    measurement: Measurement | None = None
    evidence: tuple[str, ...] = ()
    merged_from: tuple[str, ...] = ()
    split_reason: str = ""
    boundary: Mapping[str, float] = field(default_factory=lambda: {
        "t0_uncertainty_s": DURATION_UNCERTAINTY_S,
        "t1_uncertainty_s": DURATION_UNCERTAINTY_S,
    })
    #: Optional T077 typed value.  Legacy constructors and serialization stay unchanged.
    action_instance: ActionInstance | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        instance_id = _text(self.instance_id, "instance_id", required=False) or _id("inst")
        kind = _text(self.kind, "kind")
        method = _text(self.method, "method")
        start = _time(self.t_start, "t_start")
        end = _time(self.t_end, "t_end")
        if end < start:
            raise InvalidInstance(f"t_end({end}) 不能早于 t_start({start})")
        measurement = Measurement.coerce(self.measurement)
        evidence = _evidence(self.evidence)
        boundary = dict(self.boundary or {})
        _uncertainty(boundary, "t0_uncertainty_s")
        _uncertainty(boundary, "t1_uncertainty_s")
        object.__setattr__(self, "instance_id", instance_id)
        object.__setattr__(self, "kind", kind)
        object.__setattr__(self, "method", method)
        object.__setattr__(self, "t_start", start)
        object.__setattr__(self, "t_end", end)
        object.__setattr__(self, "measurement", measurement)
        object.__setattr__(self, "evidence", evidence)
        object.__setattr__(self, "boundary", boundary)

    @property
    def span_s(self) -> float:
        return round(self.t_end - self.t_start, 6)

    @property
    def is_countable(self) -> bool:
        """有 valid measurement 才可计数（I10）；动作驳回修订没有当前头。"""
        if self.action_instance is not None:
            return self.action_instance.is_countable
        return self.measurement is not None and self.measurement.valid

    def duration_bounds(self) -> dict[str, Any]:
        """FR-047：至少 A 秒（连续可见）/ 最多 B 秒（含推断段），±3s。"""
        uncertainty = max(_uncertainty(self.boundary, "t0_uncertainty_s"),
                          _uncertainty(self.boundary, "t1_uncertainty_s"),
                          DURATION_UNCERTAINTY_S)
        span = self.span_s
        at_least = round(max(0.0, span - uncertainty), 3)
        at_most = round(span + uncertainty, 3)
        return {
            "instance_id": self.instance_id,
            "t_start": self.t_start,
            "t_end": self.t_end,
            "at_least_s": at_least,
            "at_most_s": at_most,
            "uncertainty_s": round(uncertainty, 3),
            "contiguous": True,
            "segments": [{"t_start": self.t_start, "t_end": self.t_end}],
            "gaps_s": [],
            "note_zh": (f"至少 {at_least:.1f} 秒（连续可见）；"
                        f"最多 {at_most:.1f} 秒（含推断段），±{uncertainty:.0f}s"),
            "note_en": (f"at least {at_least:.1f}s (continuously visible); at most "
                        f"{at_most:.1f}s (including inferred gaps), ±{uncertainty:.0f}s"),
        }

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "instance_id": self.instance_id,
            "kind": self.kind,
            "t_start": self.t_start,
            "t_end": self.t_end,
            "method": self.method,
            "measurement": None if self.measurement is None else self.measurement.to_dict(),
            "evidence": list(self.evidence),
            "merged_from": list(self.merged_from),
            "split_reason": self.split_reason,
            "boundary": dict(self.boundary),
            "is_countable": self.is_countable,
            "span_s": self.span_s,
        }
        if self.action_instance is not None:
            payload["action"] = self.action_instance.model_dump(mode="json")
        return payload


def _action_boundary(boundary: InstanceBoundary) -> dict[str, float]:
    def width(value: Any) -> float:
        if value is None or value.lower_s is None or value.upper_s is None:
            return DURATION_UNCERTAINTY_S
        return round(max(0.0, (value.upper_s - value.lower_s) / 2.0), 6)

    return {
        "t0_uncertainty_s": width(boundary.start),
        "t1_uncertainty_s": width(boundary.end),
    }


def _measurement_target_signature(action: ActionInstance) -> tuple[tuple[str, str, str], ...] | None:
    if action.measurement is None:
        return None
    return tuple(sorted(
        (item.entity_id, item.tracklet_id, item.role)
        for item in action.measurement.targets
    ))


def _legacy_measurement(action: ActionInstance) -> Measurement | None:
    """Project valid typed measurement values without inventing values for invalid ones."""

    measurement = action.measurement
    if measurement is None or measurement.validity != "valid":
        return None
    value = measurement.values[0]
    assert value.value is not None  # enforced by the typed Measurement contract
    return Measurement(
        value=value.value,
        unit=measurement.unit,
        method=f"{measurement.method.capability_id}@{measurement.method.capability_version}",
        validity="valid",
    )


def _instance_from_action(action: ActionInstance) -> Instance:
    entry = action.entry
    return Instance(
        instance_id=entry.instance_id,
        kind=entry.kind,
        t_start=entry.t_start,
        t_end=entry.t_end,
        method=entry.action_criteria_ref,
        measurement=_legacy_measurement(action),
        evidence=entry.evidence_ids,
        merged_from=entry.merged_from,
        split_reason=entry.split_reason or "",
        boundary=_action_boundary(entry.boundary),
        action_instance=action,
    )


def _phase_projection(
    direct_evidence: Sequence[PhaseEvidence],
    template: LedgerPhaseEvidence,
) -> LedgerPhaseEvidence:
    groups: dict[str, LedgerPhase] = {}
    for mode in ("before_state", "process", "after_state", "counter_evidence"):
        items = tuple(item for item in direct_evidence if item.evidence_mode == mode)
        if items:
            groups[mode] = LedgerPhase(
                evidence_ids=tuple(item.evidence_id for item in items),
                source_frames=tuple(frame for item in items for frame in item.source_frames),
                observation_status="observed",
                unknown_reason=None,
            )
        else:
            groups[mode] = getattr(template, mode)
    return LedgerPhaseEvidence(**groups)


@dataclass(frozen=True)
class Holding:
    """持有关系（FR-037）：`{持有者 entity_id 或 region_id, 物体 id, t_start, t_end, 证据, 置信}`。"""

    object_entity_id: str
    t_start: float
    t_end: float
    evidence: tuple[str, ...]
    confidence: float
    holder_entity_id: str = ""
    region_id: str = ""
    holding_id: str = ""
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        object_entity_id = _text(self.object_entity_id, "object_entity_id")
        holder_entity_id = _text(self.holder_entity_id, "holder_entity_id", required=False)
        region_id = _text(self.region_id, "region_id", required=False)
        if bool(holder_entity_id) == bool(region_id):
            raise InvalidHolding(
                "持有者必须是 holder_entity_id 或 region_id 之一（不能都给/都不给）；"
                "自由文本不能代替 id")
        start = _time(self.t_start, "t_start")
        end = _time(self.t_end, "t_end")
        if end < start:
            raise InvalidHolding(f"t_end({end}) 不能早于 t_start({start})")
        object.__setattr__(self, "object_entity_id", object_entity_id)
        object.__setattr__(self, "holder_entity_id", holder_entity_id)
        object.__setattr__(self, "region_id", region_id)
        object.__setattr__(self, "t_start", start)
        object.__setattr__(self, "t_end", end)
        object.__setattr__(self, "evidence", _evidence(self.evidence))
        object.__setattr__(self, "confidence", _confidence(self.confidence))
        if not str(self.holding_id or "").strip():
            object.__setattr__(self, "holding_id", _id("hold"))

    @property
    def holder_id(self) -> str:
        return self.holder_entity_id or self.region_id

    @property
    def holder_kind(self) -> str:
        return "entity" if self.holder_entity_id else "region"

    def to_dict(self) -> dict[str, Any]:
        return {
            "holding_id": self.holding_id,
            "object_entity_id": self.object_entity_id,
            "holder_entity_id": self.holder_entity_id,
            "region_id": self.region_id,
            "holder_id": self.holder_id,
            "holder_kind": self.holder_kind,
            "t_start": self.t_start,
            "t_end": self.t_end,
            "evidence": list(self.evidence),
            "confidence": self.confidence,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


def handover_confidence(holder_confidence: Any, object_confidence: Any) -> float:
    """交接置信的固定规则（设计 §6.3）：`min(持有者, 物体) × 0.8`，不靠模型自述。"""
    return round(min(_confidence(holder_confidence, "holder_confidence"),
                     _confidence(object_confidence, "object_confidence"))
                 * HANDOVER_CONFIDENCE_FACTOR, 4)


def _candidates(values: Sequence[Mapping[str, Any]] | None) -> tuple[dict[str, Any], ...]:
    """交接候选：必须带 holder_id / kind / confidence，并给双语理由。"""
    out: list[dict[str, Any]] = []
    for raw in values or ():
        if not isinstance(raw, Mapping):
            raise InvalidHandover("交接候选必须是对象")
        holder_id = _text(raw.get("holder_id"), "candidate.holder_id")
        kind = _text(raw.get("kind") or "entity", "candidate.kind")
        if kind not in HOLDER_KINDS:
            raise InvalidHandover(f"candidate.kind 必须是 {'/'.join(HOLDER_KINDS)}，收到 {kind!r}")
        out.append({
            "holder_id": holder_id,
            "kind": kind,
            "confidence": _confidence(raw.get("confidence"), "candidate.confidence"),
            "reason_zh": str(raw.get("reason_zh") or "外观/轨迹相似候选"),
            "reason_en": str(raw.get("reason_en") or "appearance/track similarity candidate"),
        })
    return tuple(out)


@dataclass(frozen=True)
class Handover:
    """交接事件（FR-038）：从 → 到、何时、何证据、置信；看不清持有者时带候选，不编造身份。"""

    object_entity_id: str
    t: float
    evidence: tuple[str, ...]
    confidence: float
    from_holder_id: str = ""
    to_holder_id: str = ""
    holding_id: str = ""
    unknown_holder: bool = False
    candidates: tuple[Mapping[str, Any], ...] = ()
    handover_id: str = ""
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        object_entity_id = _text(self.object_entity_id, "object_entity_id")
        t = _time(self.t, "t")
        from_holder_id = _text(self.from_holder_id, "from_holder_id", required=False)
        to_holder_id = _text(self.to_holder_id, "to_holder_id", required=False)
        candidates = _candidates(self.candidates)
        if self.unknown_holder:
            if not candidates:
                raise InvalidHandover(
                    "unknown_holder=True 必须给候选（MUST NOT 编造身份，也不能只说“看不清”没有候选）")
            if from_holder_id and to_holder_id:
                raise InvalidHandover(
                    "unknown_holder=True 时至少要有一侧持有者是未知的（from/to 不能都写死）")
            note_zh = str(self.note_zh or "").strip() or (
                "看不清持有者：" + "、".join(
                    f"{item['holder_id']}({item['confidence']:.2f})" for item in candidates)
                + "；候选不等于认定")
            note_en = str(self.note_en or "").strip() or (
                "holder unclear: " + ", ".join(
                    f"{item['holder_id']} ({item['confidence']:.2f})" for item in candidates)
                + "; candidates are not an identification")
        else:
            if not from_holder_id or not to_holder_id:
                raise InvalidHandover(
                    "交接必须有 from_holder_id 与 to_holder_id（看不清就走 unknown_holder）")
            if from_holder_id == to_holder_id:
                raise InvalidHandover("交接的 from 与 to 不能相同（那是一次持续持有，不是交接）")
            note_zh = str(self.note_zh or "")
            note_en = str(self.note_en or "")
        object.__setattr__(self, "object_entity_id", object_entity_id)
        object.__setattr__(self, "t", t)
        object.__setattr__(self, "from_holder_id", from_holder_id)
        object.__setattr__(self, "to_holder_id", to_holder_id)
        object.__setattr__(self, "holding_id", str(self.holding_id or ""))
        object.__setattr__(self, "candidates", candidates)
        object.__setattr__(self, "evidence", _evidence(self.evidence))
        object.__setattr__(self, "confidence", _confidence(self.confidence))
        object.__setattr__(self, "note_zh", note_zh)
        object.__setattr__(self, "note_en", note_en)
        if not str(self.handover_id or "").strip():
            object.__setattr__(self, "handover_id", _id("hnd"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "handover_id": self.handover_id,
            "object_entity_id": self.object_entity_id,
            "t": self.t,
            "from_holder_id": self.from_holder_id,
            "to_holder_id": self.to_holder_id,
            "holding_id": self.holding_id,
            "unknown_holder": self.unknown_holder,
            "candidates": [dict(item) for item in self.candidates],
            "evidence": list(self.evidence),
            "confidence": self.confidence,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


class InstanceLedger:
    """某类实例的完整集合：计数 / 序号 / 合并拆分留痕的唯一出处。"""

    def __init__(self, *, ledger_id: str = "", kind: str = "") -> None:
        self.ledger_id = str(ledger_id or "") or _id("ledge")
        self.kind = str(kind or "").strip()
        self._instances: dict[str, Instance] = {}
        self._audit: list[dict[str, Any]] = []
        self._revision = 0
        #: Append-only T077 lineage; current heads still live in ``_instances``.
        self._action_history: dict[str, list[ActionInstance]] = {}

    # -- 基本 -----------------------------------------------------------
    def __len__(self) -> int:
        return len(self._instances)

    @property
    def revision(self) -> int:
        return self._revision

    def get(self, instance_id: str) -> Instance | None:
        return self._instances.get(str(instance_id or ""))

    def get_action(self, instance_id: str) -> ActionInstance | None:
        """Return the current typed action head; rejected candidates return None."""

        instance = self.get(instance_id)
        return None if instance is None else instance.action_instance

    def list_actions(self, kind: str = "") -> list[ActionInstance]:
        return [
            item.action_instance for item in self.list(kind)
            if item.action_instance is not None
        ]

    def action_revisions(self, instance_id: str) -> tuple[ActionInstance, ...]:
        """Replay one action lineage, including rejected/superseded revisions."""

        return tuple(self._action_history.get(str(instance_id or ""), ()))

    def list(self, kind: str = "") -> list[Instance]:
        """按时间排序的实例清单（`kind` 为空则全部）。"""
        wanted = str(kind or "").strip()
        rows = [item for item in self._instances.values()
                if not wanted or item.kind == wanted]
        return sorted(rows, key=lambda item: (item.t_start, item.t_end, item.instance_id))

    def ordinal_map(self, kind: str = "") -> list[dict[str, Any]]:
        """当前序号映射：`[{ordinal, instance_id, at}]`（`at` = 该次发生的开始时间）。"""
        return [{"ordinal": index, "instance_id": item.instance_id, "at": item.t_start}
                for index, item in enumerate(self.list(kind), 1)]

    def audit(self) -> list[dict[str, Any]]:
        """合并/拆分审计（含前后计数与前后 ordinal_map）。返回深拷贝，改它不影响账本。"""
        return copy.deepcopy(self._audit)

    # -- 写 -------------------------------------------------------------
    def add(self, t_start: Any, t_end: Any, *, kind: str = "", method: str,
            measurement: Measurement | Mapping[str, Any] | None = None,
            evidence: Sequence[str] = (), instance_id: str = "",
            boundary: Mapping[str, float] | None = None) -> Instance:
        """登记一次发生。同一实例被重复识别请走 `merge()`，不要重复 `add()`。"""
        instance = Instance(
            instance_id=instance_id,
            kind=str(kind or self.kind),
            t_start=t_start,
            t_end=t_end,
            method=method,
            measurement=measurement,
            evidence=tuple(evidence or ()),
            boundary=dict(boundary or {}),
        )
        if instance.instance_id in self._instances:
            raise InvalidInstance(f"instance_id 已存在：{instance.instance_id}")
        self._instances[instance.instance_id] = instance
        self._revision += 1
        return instance

    def add_action(self, action: ActionInstance) -> ActionInstance:
        """Add a T077 action while retaining the legacy ``Instance`` projection."""

        if not isinstance(action, ActionInstance):
            raise TypeError("add_action requires a typed ActionInstance")
        instance_id = action.entry.instance_id
        if action.revision != 1 or action.supersedes:
            raise InvalidInstance("a new action head must start at revision=1 without supersedes")
        if instance_id in self._instances or instance_id in self._action_history:
            raise InvalidInstance(f"instance_id 已存在：{instance_id}")
        if self.kind and action.entry.kind != self.kind:
            raise InvalidInstance(
                f"action kind={action.entry.kind!r} does not match ledger kind={self.kind!r}"
            )
        if not self.kind:
            self.kind = action.entry.kind
        self._instances[instance_id] = _instance_from_action(action)
        self._action_history[instance_id] = [action]
        self._revision += 1
        return action

    def revise_action(self, replacement: ActionInstance) -> ActionInstance:
        """Append a same-identity action revision; rejected heads leave the current list."""

        if not isinstance(replacement, ActionInstance):
            raise TypeError("revise_action requires a typed ActionInstance")
        instance_id = replacement.entry.instance_id
        current = self.get_action(instance_id)
        if current is None:
            raise InvalidInstance(f"未知当前动作 instance_id：{instance_id!r}")
        if (
            replacement.revision != current.revision + 1
            or current.entry.instance_id not in replacement.supersedes
            or replacement.change_reason is None
        ):
            raise InvalidInstance("action revision must increment and supersede its current head with a reason")
        if (
            replacement.entry.kind != current.entry.kind
            or replacement.entry.action_criteria_ref != current.entry.action_criteria_ref
            or replacement.process_tracklet_id != current.process_tracklet_id
        ):
            raise InvalidInstance("action revision cannot change kind, criteria or process track")
        before_count = len(self._instances)
        before_ordinals = self.ordinal_map()
        rejected = replacement.entry.activity_observed is False
        if rejected:
            self._instances.pop(instance_id, None)
        else:
            self._instances[instance_id] = _instance_from_action(replacement)
        self._action_history[instance_id].append(replacement)
        self._revision += 1
        self._audit.append({
            "action": "reject_action" if rejected else "revise_action",
            "revision": self._revision,
            "action_revision": replacement.revision,
            "instance_id": instance_id,
            "supersedes": list(replacement.supersedes),
            "reason": replacement.change_reason.model_dump(mode="json"),
            "count_before": before_count,
            "count_after": len(self._instances),
            "ordinal_map_before": before_ordinals,
            "ordinal_map_after": self.ordinal_map(),
            "action_value": replacement.model_dump(mode="json"),
        })
        return replacement

    def reject_action(
        self,
        instance_id: str,
        *,
        counter_evidence: PhaseEvidence,
        reason: Reason,
    ) -> ActionInstance:
        """Reject a candidate by appending counter-evidence, never a sixth status."""

        current = self.get_action(instance_id)
        if current is None or current.entry.activity_status != "candidate":
            raise InvalidInstance("only a current action candidate can be rejected")
        if counter_evidence.evidence_mode != "counter_evidence":
            raise InvalidInstance("candidate rejection requires counter_evidence")
        if not reason.evidence_ids or counter_evidence.evidence_id not in reason.evidence_ids:
            raise InvalidInstance("candidate rejection reason must cite its counter evidence")
        entry = current.entry
        direct = list(entry.direct_evidence)
        pair = (counter_evidence.evidence_id, counter_evidence.evidence_mode)
        if pair not in {(item.evidence_id, item.evidence_mode) for item in direct}:
            direct.append(counter_evidence)
        payload = entry.model_dump(mode="python")
        payload.update({
            "activity_observed": False,
            "direct_evidence": tuple(direct),
            "evidence_ids": tuple(_evidence_union(
                entry.evidence_ids, (counter_evidence.evidence_id,), reason.evidence_ids,
            )),
            "phase_evidence": _phase_projection(direct, entry.phase_evidence),
        })
        rejected_entry = type(entry).model_validate(payload)
        replacement = ActionInstance(
            entry=rejected_entry,
            process_tracklet_id=current.process_tracklet_id,
            process_evidence_tracks=current.process_evidence_tracks,
            actor_attribution=current.actor_attribution,
            measurement=current.measurement,
            revision=current.revision + 1,
            supersedes=(current.entry.instance_id,),
            change_reason=reason,
        )
        return self.revise_action(replacement)

    def _merge_action_members(
        self,
        members: Sequence[Instance],
        *,
        keep_id: str,
        rule: str,
        evidence: Sequence[str],
    ) -> Instance:
        actions = [item.action_instance for item in members]
        if any(action is None for action in actions):
            raise InvalidInstance("typed actions and legacy instances cannot be merged together")
        typed = [action for action in actions if action is not None]
        kept = self._instances[keep_id].action_instance
        assert kept is not None
        process_tracks = {action.process_tracklet_id for action in typed}
        if len(process_tracks) != 1:
            raise InvalidInstance("cross-track or unresolved ID switch actions cannot be merged")
        actor_projections = {
            (action.entry.actor_entity_id, action.entry.actor_candidate_ids)
            for action in typed
        }
        if len(actor_projections) != 1:
            raise InvalidInstance("actions with different actor attribution cannot be merged")
        facets = {
            (
                action.entry.activity_status,
                action.entry.activity_observed,
                action.entry.outcome_observed,
                action.entry.outcome_status,
                action.entry.end_visibility,
            )
            for action in typed
        }
        if len(facets) != 1:
            raise InvalidInstance("actions with different lifecycle/outcome facets cannot be merged")
        measurement_targets = {
            signature for action in typed
            if (signature := _measurement_target_signature(action)) is not None
        }
        if len(measurement_targets) > 1:
            raise InvalidInstance("actions with different measurement target pairs cannot be merged")

        measurement = kept.measurement
        if measurement is None or measurement.validity != "valid":
            measurement = next(
                (
                    action.measurement for action in typed
                    if action.measurement is not None and action.measurement.validity == "valid"
                ),
                measurement,
            )
        direct: list[PhaseEvidence] = []
        seen_pairs: set[tuple[str, str]] = set()
        for action in typed:
            for item in action.entry.direct_evidence:
                pair = (item.evidence_id, item.evidence_mode)
                if pair not in seen_pairs:
                    seen_pairs.add(pair)
                    direct.append(item)
        process_tracks_by_evidence: dict[str, ProcessEvidenceTrack] = {}
        for action in typed:
            for item in action.process_evidence_tracks:
                process_tracks_by_evidence[item.evidence_id] = item

        first = members[0].action_instance
        last = max(typed, key=lambda action: (action.entry.t_end, action.entry.instance_id))
        assert first is not None
        merge_evidence = _evidence(evidence, "evidence", required=False)
        unknowns: list[Reason] = []
        for action in typed:
            for unknown in action.entry.unknowns:
                if unknown not in unknowns:
                    unknowns.append(unknown)
        payload = kept.entry.model_dump(mode="python")
        payload.update({
            "t_start": min(action.entry.t_start for action in typed),
            "t_end": max(action.entry.t_end for action in typed),
            "measurement_id": None if measurement is None else measurement.measurement_id,
            "evidence_ids": _evidence_union(
                *(action.entry.evidence_ids for action in typed), merge_evidence,
            ),
            "alternative_hypothesis_ids": _evidence_union(
                *(action.entry.alternative_hypothesis_ids for action in typed),
            ),
            "merged_from": _evidence_union(*(
                (*action.entry.merged_from, action.entry.instance_id) for action in typed
            )),
            "boundary": InstanceBoundary(
                start=first.entry.boundary.start,
                end=last.entry.boundary.end,
            ),
            "ordinal_map": {},
            "direct_evidence": tuple(direct),
            "phase_evidence": _phase_projection(direct, kept.entry.phase_evidence),
            "boundary_refinement_ids": _evidence_union(
                *(action.entry.boundary_refinement_ids for action in typed),
            ),
            "unknowns": tuple(unknowns),
        })
        merged_entry = type(kept.entry).model_validate(payload)
        merged_action = ActionInstance(
            entry=merged_entry,
            process_tracklet_id=kept.process_tracklet_id,
            process_evidence_tracks=tuple(
                process_tracks_by_evidence[item.evidence_id]
                for item in direct if item.evidence_mode == "process"
            ),
            actor_attribution=kept.actor_attribution,
            measurement=measurement,
            revision=kept.revision + 1,
            supersedes=tuple(action.entry.instance_id for action in typed),
            change_reason=None,
        )
        before_count = len(self._instances)
        before_ordinals = self.ordinal_map()
        for action in typed:
            self._instances.pop(action.entry.instance_id, None)
        merged = _instance_from_action(merged_action)
        self._instances[keep_id] = merged
        self._action_history[keep_id].append(merged_action)
        self._revision += 1
        self._audit.append({
            "action": "merge",
            "revision": self._revision,
            "action_revision": merged_action.revision,
            "rule": rule,
            "instance_ids": [action.entry.instance_id for action in typed],
            "kept": keep_id,
            "supersedes": list(merged_action.supersedes),
            "count_before": before_count,
            "count_after": len(self._instances),
            "ordinal_map_before": before_ordinals,
            "ordinal_map_after": self.ordinal_map(),
            "before_instances": [item.to_dict() for item in members],
            "evidence": list(merge_evidence),
        })
        return merged

    def merge(self, instance_ids: Sequence[str], *, rule: str,
              keep: str = "", evidence: Sequence[str] = ()) -> Instance:
        """合并同一实例的重复识别（同 kind、同 method）。

        保留 `keep`（默认时间最早者）的 `instance_id` 不变；被合并者进 `merged_from`；
        审计记录**合并前后计数 + 前后 ordinal_map + 规则**（FR-046）。
        """
        ids = [str(item or "").strip() for item in instance_ids]
        if len(ids) < 2:
            raise InvalidInstance("merge 至少需要 2 个 instance_id")
        if len(set(ids)) != len(ids):
            raise InvalidInstance("merge 的 instance_id 不能重复")
        missing = [item for item in ids if item not in self._instances]
        if missing:
            raise InvalidInstance(f"未知 instance_id：{', '.join(missing)}")
        if not str(rule or "").strip():
            raise InvalidInstance("merge 必须给规则（rule）：说不出凭什么合并就不许合并")
        rule_text = str(rule).strip()
        members = sorted((self._instances[item] for item in ids),
                         key=lambda item: (item.t_start, item.t_end, item.instance_id))
        kinds = {item.kind for item in members}
        methods = {item.method for item in members}
        if len(kinds) > 1:
            raise InvalidInstance(f"只能合并同类实例，收到 kinds={sorted(kinds)}")
        if len(methods) > 1:
            raise InvalidInstance(
                f"只能合并同方法实例，收到 methods={sorted(methods)}"
                "——方法不同意味着判据口径不同，合并会污染计数")
        keep_id = _text(keep, "keep", required=False) or members[0].instance_id
        if keep_id not in ids:
            raise InvalidInstance(f"keep={keep_id!r} 不在被合并的 id 里")
        kept = self._instances[keep_id]
        if any(item.action_instance is not None for item in members):
            return self._merge_action_members(
                members, keep_id=keep_id, rule=rule_text, evidence=evidence,
            )
        measurement = kept.measurement
        if not kept.is_countable:
            countable = [item for item in members if item.is_countable]
            if countable:
                best = max(countable, key=lambda item: (len(item.evidence), -item.t_start))
                measurement = best.measurement
        merged = Instance(
            instance_id=keep_id,
            kind=kept.kind,
            t_start=min(item.t_start for item in members),
            t_end=max(item.t_end for item in members),
            method=kept.method,
            measurement=measurement,
            evidence=_evidence_union(*(item.evidence for item in members)),
            merged_from=tuple(item.instance_id for item in members),
            boundary=kept.boundary,
        )
        before_count = len(self._instances)
        before_ordinals = self.ordinal_map()
        for item in ids:
            self._instances.pop(item, None)
        self._instances[keep_id] = merged
        self._revision += 1
        after_count = len(self._instances)
        self._audit.append({
            "action": "merge",
            "revision": self._revision,
            "rule": rule_text,
            "instance_ids": [item.instance_id for item in members],
            "kept": keep_id,
            "count_before": before_count,
            "count_after": after_count,
            "ordinal_map_before": before_ordinals,
            "ordinal_map_after": self.ordinal_map(),
            "before_instances": [item.to_dict() for item in members],
            "evidence": list(_evidence(evidence, "evidence", required=False)),
        })
        return merged

    def split(self, instance_id: str, at: Any, *, reason: str,
              evidence: Sequence[str] = ()) -> tuple[Instance, Instance]:
        """在 `at` 处把一条实例拆成两条。原 `instance_id` 留给**前一段**（历史引用不悬空），
        后一段生成新 id；`split_reason` 与审计记录保留拆分原因（FR-046）。"""
        instance = self._instances.get(str(instance_id or ""))
        if instance is None:
            raise InvalidInstance(f"未知 instance_id：{instance_id!r}")
        if instance.action_instance is not None:
            raise InvalidInstance("typed actions require split_action with two evidence-backed replacements")
        at_value = _time(at, "split at")
        if not instance.t_start < at_value < instance.t_end:
            raise InvalidInstance(
                f"split 点必须落在 ({instance.t_start}, {instance.t_end}) 内，收到 {at_value}")
        if not str(reason or "").strip():
            raise InvalidInstance("split 必须给原因（reason）：拆分口径必须留痕")
        reason_text = str(reason).strip()
        split_evidence = _evidence(evidence, "evidence", required=False)
        first = replace(
            instance,
            t_end=at_value,
            evidence=_evidence_union(instance.evidence, split_evidence),
            split_reason=reason_text,
        )
        second = replace(
            instance,
            instance_id=_id("inst"),
            t_start=at_value,
            evidence=_evidence_union(instance.evidence, split_evidence),
            split_reason=reason_text,
        )
        before_count = len(self._instances)
        before_ordinals = self.ordinal_map()
        self._instances[instance.instance_id] = first
        self._instances[second.instance_id] = second
        self._revision += 1
        self._audit.append({
            "action": "split",
            "revision": self._revision,
            "instance_id": instance.instance_id,
            "at": at_value,
            "reason": reason_text,
            "new_instance_id": second.instance_id,
            "count_before": before_count,
            "count_after": len(self._instances),
            "ordinal_map_before": before_ordinals,
            "ordinal_map_after": self.ordinal_map(),
            "before_instance": instance.to_dict(),
            "evidence": list(split_evidence),
        })
        return first, second

    def split_action(
        self,
        instance_id: str,
        at: Any,
        *,
        first: ActionInstance,
        second: ActionInstance,
        reason: Reason,
    ) -> tuple[ActionInstance, ActionInstance]:
        """Split only into independently evidenced typed halves.

        Copying one completed/candidate entry twice would fabricate a count.  The
        caller therefore supplies two T168-backed replacements; this gate checks
        their windows, track, actor, measurement and disjoint process evidence.
        """

        current = self.get_action(instance_id)
        if current is None:
            raise InvalidInstance(f"未知当前动作 instance_id：{instance_id!r}")
        if not isinstance(first, ActionInstance) or not isinstance(second, ActionInstance):
            raise TypeError("split_action requires two typed ActionInstance replacements")
        at_value = _time(at, "split at")
        if not current.entry.t_start < at_value < current.entry.t_end:
            raise InvalidInstance("split point must lie inside the original action")
        if not reason.evidence_ids:
            raise InvalidInstance("split_action requires evidence-backed bilingual reason")
        if first.entry.instance_id != instance_id or second.entry.instance_id == instance_id:
            raise InvalidInstance("split keeps the original id on the first half and needs a new second id")
        if second.entry.instance_id in self._instances or second.entry.instance_id in self._action_history:
            raise InvalidInstance("split second instance_id already exists")
        for replacement in (first, second):
            if (
                replacement.entry.kind != current.entry.kind
                or replacement.entry.action_criteria_ref != current.entry.action_criteria_ref
                or replacement.process_tracklet_id != current.process_tracklet_id
                or replacement.entry.actor_entity_id != current.entry.actor_entity_id
                or replacement.entry.actor_candidate_ids != current.entry.actor_candidate_ids
                or replacement.entry.activity_status != current.entry.activity_status
                or replacement.entry.activity_observed != current.entry.activity_observed
                or replacement.entry.outcome_observed != current.entry.outcome_observed
                or replacement.entry.outcome_status != current.entry.outcome_status
                or replacement.entry.end_visibility != current.entry.end_visibility
            ):
                raise InvalidInstance("split halves must preserve kind, criteria, track, actor and action facets")
        if (
            abs(first.entry.t_start - current.entry.t_start) > 1e-6
            or abs(first.entry.t_end - at_value) > 1e-6
            or abs(second.entry.t_start - at_value) > 1e-6
            or abs(second.entry.t_end - current.entry.t_end) > 1e-6
        ):
            raise InvalidInstance("split replacement windows must exactly partition the original")
        measurement_targets = {
            signature for action in (current, first, second)
            if (signature := _measurement_target_signature(action)) is not None
        }
        if len(measurement_targets) > 1:
            raise InvalidInstance("split cannot change the bound measurement target pair")
        if (
            first.measurement is not None
            and second.measurement is not None
            and first.measurement.measurement_id == second.measurement.measurement_id
        ):
            raise InvalidInstance("split halves cannot reuse one measurement for two counts")
        first_process = {item.evidence_id for item in first.process_evidence_tracks}
        second_process = {item.evidence_id for item in second.process_evidence_tracks}
        if first_process.intersection(second_process):
            raise InvalidInstance("split halves require disjoint direct process evidence")

        replacements: list[ActionInstance] = []
        for replacement in (first, second):
            payload = replacement.entry.model_dump(mode="python")
            payload.update({
                "split_reason": reason.code,
                "evidence_ids": _evidence_union(
                    replacement.entry.evidence_ids, reason.evidence_ids,
                ),
            })
            entry = type(replacement.entry).model_validate(payload)
            replacements.append(ActionInstance(
                entry=entry,
                process_tracklet_id=replacement.process_tracklet_id,
                process_evidence_tracks=replacement.process_evidence_tracks,
                actor_attribution=replacement.actor_attribution,
                measurement=replacement.measurement,
                revision=current.revision + 1,
                supersedes=(instance_id,),
                change_reason=reason,
            ))
        left, right = replacements
        before_count = len(self._instances)
        before_ordinals = self.ordinal_map()
        self._instances[instance_id] = _instance_from_action(left)
        self._instances[right.entry.instance_id] = _instance_from_action(right)
        self._action_history[instance_id].append(left)
        self._action_history[right.entry.instance_id] = [right]
        self._revision += 1
        self._audit.append({
            "action": "split_action",
            "revision": self._revision,
            "action_revision": left.revision,
            "instance_id": instance_id,
            "at": at_value,
            "reason": reason.model_dump(mode="json"),
            "supersedes": [instance_id],
            "new_instance_id": right.entry.instance_id,
            "count_before": before_count,
            "count_after": len(self._instances),
            "ordinal_map_before": before_ordinals,
            "ordinal_map_after": self.ordinal_map(),
            "before_instance": _instance_from_action(current).to_dict(),
        })
        return left, right

    # -- 计数 / 时长 ------------------------------------------------------
    def count(self, kind: str = "") -> dict[str, Any]:
        """计数（I10 / FR-043/044）：无 valid 判据不给数字，只给候选 + 完整实例清单。"""
        wanted = str(kind or "").strip()
        instances = self.list(wanted)
        missing = [item.instance_id for item in instances if not item.is_countable]
        countable = len(instances) - len(missing)
        methods = sorted({item.method for item in instances})
        if not instances:
            count: int | None = 0
            wording_zh = "台账里没有实例；这不等于全片没有——覆盖范围未声明前不能当否定结论"
            wording_en = ("no instance in the ledger; that is not evidence of absence - without a "
                          "declared coverage scope it cannot support a negative claim")
        elif not missing:
            count = len(instances)
            wording_zh = (f"观察到 {count} 次（判定方法：{'/'.join(methods)}；"
                          "判据见每个实例的 measurement）")
            wording_en = (f"observed {count} time(s) (methods: {', '.join(methods)}; "
                          "criteria are in each instance's measurement)")
        else:
            count = None
            wording_zh = (f"候选实例 {len(instances)} 个（不计数：{len(missing)} 个缺 valid "
                          f"measurement，其中 {countable} 个有判据也不足以为总数背书）")
            wording_en = (f"{len(instances)} candidate instance(s) (not counted: {len(missing)} "
                          f"lack a valid measurement; {countable} with criteria are not enough to "
                          "vouch for a total)")
        return {
            "kind": wanted or self.kind,
            "count": count,
            "candidates": len(instances),
            "countable": not missing,
            "missing_measurement": missing,
            "methods": methods,
            "instances": [item.to_dict() for item in instances],
            "wording_zh": wording_zh,
            "wording_en": wording_en,
        }

    def duration(self, *, kind: str = "", instance_id: str = "",
                 continuity_gap_s: Any = 1.0) -> dict[str, Any]:
        """时长上下界（FR-047/048）：±3s；实例之间不连续时 `contiguous=False` 并明说不连续。"""
        if instance_id:
            instance = self._instances.get(str(instance_id or ""))
            if instance is None:
                raise InvalidInstance(f"未知 instance_id：{instance_id!r}")
            bounds = instance.duration_bounds()
            bounds["kind"] = instance.kind
            return bounds
        gap = _num(continuity_gap_s, "continuity_gap_s")
        if gap < 0:
            raise LedgerError(f"continuity_gap_s 不能为负，收到 {gap!r}")
        instances = self.list(kind)
        if not instances:
            return {
                "kind": str(kind or self.kind), "instance_id": "",
                "at_least_s": 0.0, "at_most_s": 0.0,
                "uncertainty_s": DURATION_UNCERTAINTY_S,
                "contiguous": True, "segments": [], "gaps_s": [],
                "note_zh": "台账里没有实例：时长 0 秒（不代表全片没有）",
                "note_en": ("no instance in the ledger: 0 seconds "
                            "(that is not evidence of absence)"),
            }
        segments: list[dict[str, float]] = []
        for item in instances:
            if segments and item.t_start - segments[-1]["t_end"] <= gap:
                segments[-1]["t_end"] = max(segments[-1]["t_end"], item.t_end)
            else:
                segments.append({"t_start": item.t_start, "t_end": item.t_end})
        total = round(sum(segment["t_end"] - segment["t_start"] for segment in segments), 6)
        gaps = [round(segments[index]["t_start"] - segments[index - 1]["t_end"], 6)
                for index in range(1, len(segments))]
        at_least = round(max(0.0, total - DURATION_UNCERTAINTY_S), 3)
        at_most = round(total + DURATION_UNCERTAINTY_S, 3)
        contiguous = len(segments) == 1
        if contiguous:
            note_zh = (f"至少 {at_least:.1f} 秒（连续可见）；"
                       f"最多 {at_most:.1f} 秒（含推断段），±{DURATION_UNCERTAINTY_S:.0f}s")
            note_en = (f"at least {at_least:.1f}s (continuously visible); at most {at_most:.1f}s "
                       f"(including inferred gaps), ±{DURATION_UNCERTAINTY_S:.0f}s")
        else:
            shown = "、".join(f"{segment['t_start']:.1f}–{segment['t_end']:.1f}s"
                             for segment in segments)
            note_zh = (f"时长不连续：分 {len(segments)} 段（{shown}）；"
                       f"至少 {at_least:.1f} 秒；最多 {at_most:.1f} 秒（含推断段），"
                       f"±{DURATION_UNCERTAINTY_S:.0f}s")
            note_en = (f"duration is discontinuous: {len(segments)} segments ({shown.replace('、', ', ')}); "
                       f"at least {at_least:.1f}s; at most {at_most:.1f}s (including inferred gaps), "
                       f"±{DURATION_UNCERTAINTY_S:.0f}s")
        return {
            "kind": str(kind or self.kind), "instance_id": "",
            "at_least_s": at_least, "at_most_s": at_most,
            "uncertainty_s": DURATION_UNCERTAINTY_S,
            "contiguous": contiguous,
            "segments": segments,
            "gaps_s": gaps,
            "note_zh": note_zh,
            "note_en": note_en,
        }

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "ledger_id": self.ledger_id,
            "kind": self.kind,
            "revision": self._revision,
            "instances": [item.to_dict() for item in self.list()],
            "ordinal_map": self.ordinal_map(),
            "audit": self.audit(),
        }
        if self._action_history:
            payload["action_revisions"] = {
                instance_id: [action.model_dump(mode="json") for action in history]
                for instance_id, history in self._action_history.items()
            }
        return payload


class HoldingLedger:
    """持有关系 + 交接事件的容器（FR-037/038）。"""

    def __init__(self, *, ledger_id: str = "") -> None:
        self.ledger_id = str(ledger_id or "") or _id("holdbook")
        self._holdings: list[Holding] = []
        self._handovers: list[Handover] = []

    def add_holding(self, object_entity_id: str, t_start: Any, t_end: Any, *,
                    holder_entity_id: str = "", region_id: str = "",
                    evidence: Sequence[str], confidence: Any,
                    note_zh: str = "", note_en: str = "") -> Holding:
        holding = Holding(
            object_entity_id=object_entity_id,
            t_start=t_start,
            t_end=t_end,
            evidence=tuple(evidence or ()),
            confidence=confidence,
            holder_entity_id=holder_entity_id,
            region_id=region_id,
            note_zh=note_zh,
            note_en=note_en,
        )
        self._holdings.append(holding)
        return holding

    def add_handover(self, object_entity_id: str, t: Any, *,
                     from_holder_id: str = "", to_holder_id: str = "",
                     holding_id: str = "", evidence: Sequence[str],
                     confidence: Any = None, holder_confidence: Any = None,
                     object_confidence: Any = None,
                     unknown_holder: bool = False,
                     candidates: Sequence[Mapping[str, Any]] = (),
                     note_zh: str = "", note_en: str = "") -> Handover:
        """登记一次交接。置信优先用 `holder_confidence × object_confidence × 0.8` 的固定规则；
        `unknown_holder=True` 时用候选最高置信代替持有者置信，并保留候选清单。"""
        if confidence is not None and (holder_confidence is not None or object_confidence is not None):
            raise InvalidHandover("confidence 与 holder/object_confidence 只能给一种")
        if confidence is None:
            if object_confidence is None:
                raise InvalidHandover("缺 object_confidence（物体识别置信），无法按固定规则算交接置信")
            if unknown_holder:
                if not candidates:
                    raise InvalidHandover("unknown_holder=True 必须给候选")
                best = max(_confidence(item.get("confidence"), "candidate.confidence")
                           for item in candidates)
                confidence = handover_confidence(best, object_confidence)
            else:
                if holder_confidence is None:
                    raise InvalidHandover("缺 holder_confidence（持有者识别置信）")
                confidence = handover_confidence(holder_confidence, object_confidence)
        handover = Handover(
            object_entity_id=object_entity_id,
            t=t,
            evidence=tuple(evidence or ()),
            confidence=confidence,
            from_holder_id=from_holder_id,
            to_holder_id=to_holder_id,
            holding_id=holding_id,
            unknown_holder=bool(unknown_holder),
            candidates=tuple(candidates or ()),
            note_zh=note_zh,
            note_en=note_en,
        )
        self._handovers.append(handover)
        return handover

    def holdings(self, object_entity_id: str = "") -> list[Holding]:
        wanted = str(object_entity_id or "").strip()
        return [item for item in self._holdings
                if not wanted or item.object_entity_id == wanted]

    def handovers(self, object_entity_id: str = "") -> list[Handover]:
        wanted = str(object_entity_id or "").strip()
        return [item for item in self._handovers
                if not wanted or item.object_entity_id == wanted]

    def holder_at(self, object_entity_id: str, t: Any) -> Holding | None:
        """某时刻的持有关系。`None` 只表示**没有记录**，不是"没有持有者"。"""
        moment = _time(t, "t")
        matches = [item for item in self.holdings(object_entity_id)
                   if item.t_start <= moment <= item.t_end]
        return max(matches, key=lambda item: item.t_start) if matches else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ledger_id": self.ledger_id,
            "holdings": [item.to_dict() for item in self._holdings],
            "handovers": [item.to_dict() for item in self._handovers],
        }


__all__ = [
    "ActionInstance",
    "DURATION_UNCERTAINTY_S",
    "HANDOVER_CONFIDENCE_FACTOR",
    "HOLDER_KINDS",
    "Holding",
    "HoldingLedger",
    "Handover",
    "Instance",
    "InstanceLedger",
    "InvalidHandover",
    "InvalidHolding",
    "InvalidInstance",
    "InvalidMeasurement",
    "LedgerError",
    "MEASUREMENT_VALIDITIES",
    "Measurement",
    "handover_confidence",
]
