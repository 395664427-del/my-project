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
        """有 valid measurement 才可计数（I10）。"""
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
        return {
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

    # -- 基本 -----------------------------------------------------------
    def __len__(self) -> int:
        return len(self._instances)

    @property
    def revision(self) -> int:
        return self._revision

    def get(self, instance_id: str) -> Instance | None:
        return self._instances.get(str(instance_id or ""))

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
        return {
            "ledger_id": self.ledger_id,
            "kind": self.kind,
            "revision": self._revision,
            "instances": [item.to_dict() for item in self.list()],
            "ordinal_map": self.ordinal_map(),
            "audit": self.audit(),
        }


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
