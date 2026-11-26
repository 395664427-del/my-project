"""实体时间线六态状态机（033 · T044 · FR-032/033/034 · 不变量 I7）。

**为什么单独一个状态机**：跨时问题（"第 3 次出现是什么时候 / 中间去哪了 / 谁先谁后"）
不能靠摘要回答。时间线是这些问题的唯一载体，而**"没看到"与"不在"是两件事**——
所以每次状态迁移都必须带 `source=observed|inferred`，推断恢复必须降置信。

六态与合法迁移（`TRANSITIONS`）：

```
appearing ──▶ visible ──▶ occluded ──▶ reappeared ──▶ visible
                    │           │                        │
                    ├──▶ offscreen ──▶ reappeared          │
                    └──▶ lost（普通迁移的终态）◀──────────┘
```

四条纪律：

1. **每次迁移带时间 / 证据 / 置信 / source**：缺证据或时间倒退直接报错（I7：同一实体同一
   时刻不得有两个互斥状态）；
2. **推断不得写成观察**：`occluded` / `offscreen` / `reappeared` **只能** `source="inferred"`；
   置信按固定系数下降（`INFERRED_FACTORS`）：遮挡/离画 ×0.9、遮挡/离画后恢复 ×0.6、
   跨镜头恢复 ×0.5（并记 `cross_shot=True`）。系数是常量、可审，不由模型自述；
3. **不能静默拼接**：重复轨迹合并必须给 `rule` / `merge_score` / 证据；合并处插入一条
   `reappeared(inferred)` 的桥接迁移，置信 = `min(两段置信) × merge_score`
   （跨镜头合并再 ×0.5，两条独立不确定性不互相抵消），并把
   **合并前的两段原始迁移与合并后的迁移**一起写进 `MergeRecord`（前后都可审计）；
4. **`lost` 是普通迁移的终态**：跨度超过 lost 的再识别只能走 `merge()`（显式推断 + 审计），
   不允许 `add()` 续接——否则就是把"丢失后重新出现"伪装成连续可见。

**边界**：本模块不接检测/跟踪（那是 BUILD stage 与 `perception/mot.py` 的职责），
也不做外观 re-ID；调用方必须自己说明"这两段凭什么认为是同一实体"（`rule` + `merge_score`），
本模块只保证"这个判断被记录、被降置信、被审计"。
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, replace
from typing import Any, Mapping, Sequence

#: 六态（顺序即文档顺序，不是迁移顺序）。
TIMELINE_STATES: tuple[str, ...] = (
    "appearing", "visible", "occluded", "offscreen", "reappeared", "lost",
)

#: 合法迁移。`lost` 在普通迁移里是终态（跨 lost 的再识别只能走 `merge()`）。
TRANSITIONS: dict[str, frozenset[str]] = {
    "appearing": frozenset({"visible", "occluded", "lost"}),
    "visible": frozenset({"occluded", "offscreen", "lost"}),
    "occluded": frozenset({"reappeared", "offscreen", "lost"}),
    "offscreen": frozenset({"reappeared", "lost"}),
    "reappeared": frozenset({"visible", "occluded", "offscreen", "lost"}),
    "lost": frozenset(),
}

#: 只能以 `inferred` 出现的状态：它们是"看不见/重新看见"的推断，不是观测。
INFERRED_ONLY: frozenset[str] = frozenset({"occluded", "offscreen", "reappeared"})

#: 推断迁移的固定降置信系数（设计 §6.3 明确恢复系数；其余沿用"推断必降"的保守常量）。
INFERRED_FACTORS: dict[str, float] = {
    "appearing": 0.9,
    "visible": 0.9,
    "occluded": 0.9,
    "offscreen": 0.9,
    "reappeared": 0.6,
    "lost": 0.8,
}

#: 跨镜头恢复的系数（比同镜头遮挡恢复更低，并要求 `cross_shot=True`）。
CROSS_SHOT_FACTOR = 0.5

#: 允许的迁移来源。
SOURCES: tuple[str, ...] = ("observed", "inferred")


class TimelineError(ValueError):
    """时间线错误基类（继承 ValueError，便于调用方统一兜底）。"""


class InvalidTransition(TimelineError):
    """非法状态迁移（含首态不是 appearing、时间倒退）。"""


class InferredRequired(TimelineError):
    """`occluded`/`offscreen`/`reappeared` 被写成了 observed。"""


class MergeError(TimelineError):
    """轨迹合并前置条件不满足（重叠/顺序/规则缺失等）。"""


class IdSwitchError(MergeError):
    """An explicit tracker ID switch must break, never merge, continuity."""


def can_transition(current: str, target: str) -> bool:
    """当前状态能否迁到目标状态（不校验证据/时间去重等其它前置）。"""
    return str(target) in TRANSITIONS.get(str(current), frozenset())


def _num(value: Any, label: str) -> float:
    if isinstance(value, bool) or value is None:
        raise TimelineError(f"{label} 必须是数值，收到 {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise TimelineError(f"{label} 必须是数值，收到 {value!r}") from exc
    if not math.isfinite(number):
        raise TimelineError(f"{label} 必须是有限数值，收到 {value!r}")
    return number


def _evidence(values: Sequence[str] | None, label: str = "evidence") -> tuple[str, ...]:
    """证据帧列表：至少 1 条（FR-041：肯定性断言必须能落到帧上）。"""
    items = tuple(str(item).strip() for item in (values or ()))
    items = tuple(item for item in items if item)
    if not items:
        raise TimelineError(f"{label} 不能为空：没有证据帧的状态迁移不可审计")
    return items


def _confidence(value: Any, label: str = "confidence") -> float:
    number = _num(value, label)
    if not 0.0 <= number <= 1.0:
        raise TimelineError(f"{label} 必须在 0–1，收到 {number!r}")
    return round(number, 4)


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass(frozen=True)
class Transition:
    """一次状态迁移。不可变；`confidence` 是**已降置信**后的有效值。"""

    state: str
    t: float
    evidence: tuple[str, ...]
    confidence: float
    source: str = "observed"
    base_confidence: float | None = None
    cross_shot: bool = False
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        state = str(self.state or "")
        if state not in TIMELINE_STATES:
            raise InvalidTransition(f"未知时间线状态 {self.state!r}（允许：{'/'.join(TIMELINE_STATES)}）")
        source = str(self.source or "")
        if source not in SOURCES:
            raise TimelineError(f"source 必须是 observed|inferred，收到 {self.source!r}")
        t = _num(self.t, "t")
        if t < 0:
            raise TimelineError(f"t 不能为负，收到 {t!r}")
        confidence = _confidence(self.confidence)
        base = confidence if self.base_confidence is None else _confidence(
            self.base_confidence, "base_confidence")
        if self.cross_shot and state != "reappeared":
            raise TimelineError("cross_shot 只对 reappeared 有意义（跨镜头恢复）")
        object.__setattr__(self, "state", state)
        object.__setattr__(self, "source", source)
        object.__setattr__(self, "t", round(t, 6))
        object.__setattr__(self, "confidence", confidence)
        object.__setattr__(self, "base_confidence", base)
        object.__setattr__(self, "evidence", _evidence(self.evidence))
        for value, label in (
            (getattr(self, "ordinal", None), "ordinal"),
            (getattr(self, "revision", None), "revision"),
        ):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
                raise TimelineError(f"{label} 必须是 >=1 的整数，收到 {value!r}")

    @property
    def inferred(self) -> bool:
        return self.source == "inferred"

    def to_dict(self) -> dict[str, Any]:
        """Legacy 033 projection; its exact field set remains unchanged."""
        return {
            "state": self.state,
            "t": self.t,
            "evidence": list(self.evidence),
            "confidence": self.confidence,
            "base_confidence": self.base_confidence,
            "source": self.source,
            "cross_shot": self.cross_shot,
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }

    def to_versioned_dict(self) -> dict[str, Any]:
        return {
            **self.to_dict(),
            "ordinal": getattr(self, "ordinal", None),
            "revision": getattr(self, "revision", None),
        }


@dataclass(frozen=True)
class TimelineStateView:
    """A scoped state lookup, not a licence to infer presence or absence."""

    entity_id: str
    t: float
    status: str
    state: str | None
    ordinal: int | None
    revision: int | None
    source: str | None
    evidence: tuple[str, ...] = ()
    direct: bool = False
    note_zh: str = ""
    note_en: str = ""

    @property
    def strong_negative(self) -> bool:
        return False

    def as_strong_negative(self) -> dict[str, Any]:
        """Only a directly observed ``lost`` can negate observed visibility.

        Even that scoped statement is not evidence that the entity was absent.
        Unknown, inferred and non-direct states fail closed.
        """
        if self.status == "unknown" or self.state is None:
            raise TimelineError("unknown timeline state cannot support a strong negative / 未知不可写强否定")
        if not self.direct or self.source != "observed" or self.state != "lost" or not self.evidence:
            raise TimelineError("only direct observed lost evidence supports a scoped strong negative")
        if self.ordinal is None or self.revision is None:
            raise TimelineError("strong negative requires ordinal and revision provenance")
        return {
            "claim": "not_observed_visible",
            "entity_id": self.entity_id,
            "t": self.t,
            "evidence": list(self.evidence),
            "ordinal": self.ordinal,
            "revision": self.revision,
            "note_zh": "只否定该证据时刻的可见观察，不是实体不在场的证据",
            "note_en": "not evidence of absence; only visibility at the cited observation is negated",
        }


@dataclass(frozen=True)
class MergeRecord:
    """一次轨迹合并的审计记录。**合并前的两段原始迁移与合并后的迁移都在这里**。"""

    rule: str
    merge_score: float
    confidence: float
    at: float
    evidence: tuple[str, ...]
    before: Mapping[str, Any]
    after: tuple[Mapping[str, Any], ...]
    source_tracks: tuple[str, ...]
    cross_shot: bool = False
    merge_id: str = ""
    note_zh: str = ""
    note_en: str = ""

    def __post_init__(self) -> None:
        if not str(self.rule or "").strip():
            raise MergeError("合并必须有规则（rule）：说不出凭什么认为是同一实体就不许合并")
        score = _num(self.merge_score, "merge_score")
        if not 0.0 <= score <= 1.0:
            raise MergeError(f"merge_score 必须在 0–1，收到 {score!r}")
        object.__setattr__(self, "merge_score", round(score, 4))
        object.__setattr__(self, "confidence", _confidence(self.confidence))
        at = _num(self.at, "at")
        if at < 0:
            raise MergeError(f"合并时间 at 不能为负，收到 {at!r}")
        object.__setattr__(self, "at", round(at, 6))
        object.__setattr__(self, "evidence", _evidence(self.evidence))
        if not self.merge_id:
            object.__setattr__(self, "merge_id", _id("mrg"))

    def to_dict(self) -> dict[str, Any]:
        return {
            "merge_id": self.merge_id,
            "rule": self.rule,
            "merge_score": self.merge_score,
            "confidence": self.confidence,
            "at": self.at,
            "cross_shot": self.cross_shot,
            "evidence": list(self.evidence),
            "before": dict(self.before),
            "after": [dict(item) for item in self.after],
            "source_tracks": list(self.source_tracks),
            "note_zh": self.note_zh,
            "note_en": self.note_en,
        }


class EntityTimeline:
    """一个实体的状态迁移序列。写操作只有 `add()` 与 `merge()`；两者都可审计。"""

    def __init__(self, entity_id: str, *, track_ids: Sequence[str] = ()) -> None:
        entity_id = str(entity_id or "").strip()
        if not entity_id:
            raise TimelineError("EntityTimeline 需要 entity_id（自由文本不能代替实体 id）")
        self.entity_id = entity_id
        self._transitions: list[Transition] = []
        self._merges: list[MergeRecord] = []
        self._revision = 0
        self._next_ordinal = 1
        self.track_ids: list[str] = self._merge_tracks(track_ids)

    # -- 只读 -----------------------------------------------------------
    @property
    def revision(self) -> int:
        return self._revision

    @property
    def transitions(self) -> tuple[Transition, ...]:
        return tuple(self._transitions)

    @property
    def merges(self) -> tuple[MergeRecord, ...]:
        return tuple(self._merges)

    @property
    def current_state(self) -> str | None:
        return self._transitions[-1].state if self._transitions else None

    @property
    def span(self) -> tuple[float, float] | None:
        if not self._transitions:
            return None
        return (self._transitions[0].t, self._transitions[-1].t)

    @property
    def confidence(self) -> float:
        """实体级置信：取已观测迁移的最高置信（没有观测就用全部迁移的最高值）。

        合并置信按 `min(两段置信) × merge_score`（设计 §6.3），所以这里是"这段有多可信"，
        不是"整条链有多可信"——最弱环原则由调用方在因果层执行。
        """
        observed = [item.confidence for item in self._transitions if item.source == "observed"]
        pool = observed or [item.confidence for item in self._transitions]
        return round(max(pool), 4) if pool else 0.0

    def to_dict(self) -> dict[str, Any]:
        span = self.span
        return {
            "entity_id": self.entity_id,
            "track_ids": list(self.track_ids),
            "current_state": self.current_state,
            "confidence": self.confidence,
            "span": None if span is None else {"t_start": span[0], "t_end": span[1]},
            "transitions": [item.to_dict() for item in self._transitions],
            "merges": [item.to_dict() for item in self._merges],
        }

    def ordinal_map(self) -> list[dict[str, Any]]:
        """Stable append order plus the revision that introduced each state."""
        return [
            {
                "ordinal": getattr(item, "ordinal", None),
                "state": item.state,
                "t": item.t,
                "revision": getattr(item, "revision", None),
            }
            for item in self._transitions
        ]

    def to_versioned_dict(self) -> dict[str, Any]:
        """Additive 043 projection; use ``to_dict()`` for the frozen 033 shape."""
        return {
            **self.to_dict(),
            "revision": self.revision,
            "ordinal_map": self.ordinal_map(),
            "transitions": [item.to_versioned_dict() for item in self._transitions],
        }

    def state_at(self, t: Any, *, covered: bool = False) -> TimelineStateView:
        """Read a state without filling unobserved gaps with a strong negative.

        Exact transition timestamps are direct.  Between transitions, callers
        must explicitly declare continuous coverage; otherwise the lookup is
        unknown.  ``covered`` never upgrades inferred evidence to observed.
        """
        moment = _num(t, "t")
        if moment < 0:
            raise TimelineError("t 不能为负")
        candidates = [item for item in self._transitions if item.t <= moment]
        direct = bool(candidates and abs(candidates[-1].t - moment) <= 1e-9)
        if not candidates or (not direct and not covered):
            return TimelineStateView(
                entity_id=self.entity_id,
                t=round(moment, 6),
                status="unknown",
                state=None,
                ordinal=None,
                revision=self.revision or None,
                source=None,
                direct=False,
                note_zh="该时刻没有足够连续覆盖，状态未知，不能写成强否定",
                note_en="Insufficient continuous coverage at this instant; state is unknown, not a strong negative",
            )
        item = candidates[-1]
        return TimelineStateView(
            entity_id=self.entity_id,
            t=round(moment, 6),
            status="known",
            state=item.state,
            ordinal=getattr(item, "ordinal", None),
            revision=getattr(item, "revision", None),
            source=item.source,
            evidence=item.evidence,
            direct=direct,
            note_zh=item.note_zh,
            note_en=item.note_en,
        )

    def __len__(self) -> int:
        return len(self._transitions)

    # -- 写：状态迁移 ----------------------------------------------------
    def add(self, state: str, *, t: Any, confidence: Any, evidence: Sequence[str],
            source: str = "observed", cross_shot: bool = False,
            note_zh: str = "", note_en: str = "", track_id: str = "") -> Transition:
        """追加一次迁移。非法迁移/时间倒退/缺证据/推断写成观察都会抛错。"""
        state = str(state or "")
        if state not in TIMELINE_STATES:
            raise InvalidTransition(f"未知时间线状态 {state!r}（允许：{'/'.join(TIMELINE_STATES)}）")
        source = str(source or "")
        if source not in SOURCES:
            raise TimelineError(f"source 必须是 observed|inferred，收到 {source!r}")
        t_value = _num(t, "t")
        confidence_value = _confidence(confidence)
        if not self._transitions:
            if state != "appearing":
                raise InvalidTransition(
                    f"时间线必须以 appearing 开始，不能从 {state!r} 开始（没有「出现」就没有后续状态）")
        else:
            previous = self._transitions[-1]
            if t_value <= previous.t:
                raise InvalidTransition(
                    f"迁移时间必须严格递增（同一时刻不得有两个互斥状态）："
                    f"{previous.t} → {t_value}")
            if not can_transition(previous.state, state):
                raise InvalidTransition(
                    f"非法迁移 {previous.state!r} → {state!r}"
                    f"（允许：{'/'.join(sorted(TRANSITIONS[previous.state])) or '无（终态）'}）")
        if state in INFERRED_ONLY and source != "inferred":
            raise InferredRequired(
                f"{state!r} 是推断状态（看不见/重新看见），只能 source=inferred；"
                "把推断写成 observed 等于伪造观测")
        if cross_shot and state != "reappeared":
            raise TimelineError("cross_shot 只对 reappeared 有意义（跨镜头恢复）")
        factor = 1.0 if source == "observed" else INFERRED_FACTORS[state]
        if cross_shot:
            factor = CROSS_SHOT_FACTOR
        effective = round(min(1.0, max(0.0, confidence_value * factor)), 4)
        transition = Transition(
            state=state,
            t=t_value,
            evidence=tuple(evidence or ()),
            confidence=effective,
            source=source,
            base_confidence=confidence_value,
            cross_shot=bool(cross_shot),
            note_zh=note_zh,
            note_en=note_en,
        )
        # 033 freezes dataclasses.fields(Transition).  Version metadata is
        # attached out-of-band and exposed only by the additive 043 projection.
        object.__setattr__(transition, "ordinal", self._next_ordinal)
        object.__setattr__(transition, "revision", self._revision + 1)
        self._transitions.append(transition)
        self._next_ordinal += 1
        self._revision += 1
        if track_id:
            self.track_ids = self._merge_tracks([*self.track_ids, track_id])
        return transition

    # -- 写：轨迹合并 ----------------------------------------------------
    def merge(self, other: "EntityTimeline", *, rule: str, merge_score: Any,
              evidence: Sequence[str], cross_shot: bool = False,
              track_ids: Sequence[str] = (), note_zh: str = "",
              note_en: str = "", id_switch: bool = False) -> MergeRecord:
        """把**时间在后**的另一段轨迹合并进本时间线（显式推断 + 前后审计）。

        前置：两段同实体、时间不重叠且 `other` 严格在后。合并处插入一条
        `reappeared(inferred)` 桥接迁移（置信 = `min(两段置信) × merge_score`；
        `cross_shot=True` 时再乘跨镜系数 0.5），
        并丢弃 `other` 的首条 `appearing`（它现在只是同一实体的续段，原始记录仍在
        `MergeRecord.before` 里保留）。
        """
        if not isinstance(other, EntityTimeline):
            raise MergeError("merge 只接受 EntityTimeline")
        if other is self:
            raise MergeError("不能和自己合并")
        if id_switch:
            raise IdSwitchError("ID switch must break the timeline; merging is forbidden")
        if other.entity_id != self.entity_id:
            raise MergeError(
                f"实体不一致：{self.entity_id!r} != {other.entity_id!r}；"
                "不同实体不能合并，跨实体合并必须走人工确认")
        if not str(rule or "").strip():
            raise MergeError("合并必须有规则（rule）")
        score = _num(merge_score, "merge_score")
        if not 0.0 <= score <= 1.0:
            raise MergeError(f"merge_score 必须在 0–1，收到 {score!r}")
        if not tuple(item for item in (evidence or ()) if str(item).strip()):
            raise MergeError("合并必须有证据帧（evidence）：没有证据的合并不可审计")
        merge_evidence = _evidence(evidence, "evidence")
        if track_ids is None:
            raise MergeError("track_ids 必须是序列（可为空），不能是 None")
        if not self._transitions:
            raise MergeError("本时间线为空，没有可合并的段")
        if not other._transitions:
            raise MergeError("对方时间线为空，没有可合并的段")
        left_last = self._transitions[-1]
        right_first = other._transitions[0]
        if right_first.t <= left_last.t:
            raise MergeError(
                f"只能把时间在后的段合并进来：本段末 {left_last.t}s，对方首 {right_first.t}s；"
                "时间重叠的重复轨迹属于去重，不按轨迹合并处理")
        factor = CROSS_SHOT_FACTOR if cross_shot else 1.0
        merged_confidence = round(min(self.confidence, other.confidence) * score * factor, 4)
        merge_revision = self._revision + 1
        bridged = Transition(
            state="reappeared",
            t=right_first.t,
            evidence=merge_evidence,
            confidence=merged_confidence,
            source="inferred",
            base_confidence=merged_confidence,
            cross_shot=bool(cross_shot),
            note_zh=note_zh or f"轨迹合并（规则：{rule}，score={round(score, 4)}）："
                               "这里是推断续接，不是连续可见",
            note_en=note_en or (f"track merge (rule: {rule}, score={round(score, 4)}): "
                                "this is an inferred continuation, not continuous visibility"),
        )
        object.__setattr__(bridged, "ordinal", self._next_ordinal)
        object.__setattr__(bridged, "revision", merge_revision)
        continuation: list[Transition] = []
        next_ordinal = self._next_ordinal + 1
        for item in other._transitions[1:]:
            projected = replace(item)
            object.__setattr__(projected, "ordinal", next_ordinal)
            object.__setattr__(projected, "revision", merge_revision)
            continuation.append(projected)
            next_ordinal += 1
        # 原始两段先快照（before/after 都可审计），再改本时间线。
        before = {
            "left": [item.to_dict() for item in self._transitions],
            "right": [item.to_dict() for item in other._transitions],
        }
        self._transitions.append(bridged)
        # other 的首条 appearing 是"另一段轨迹的开始"，合并后不再是新出现。
        self._transitions.extend(continuation)
        self._next_ordinal = next_ordinal
        self._revision = merge_revision
        self.track_ids = self._merge_tracks([*self.track_ids, *other.track_ids, *track_ids])
        record = MergeRecord(
            rule=rule,
            merge_score=score,
            confidence=merged_confidence,
            at=right_first.t,
            evidence=merge_evidence,
            before=before,
            after=tuple(item.to_dict() for item in self._transitions),
            source_tracks=tuple(self.track_ids),
            cross_shot=bool(cross_shot),
        )
        self._merges.append(record)
        return record

    @staticmethod
    def _merge_tracks(values: Sequence[str]) -> list[str]:
        seen: list[str] = []
        for value in values:
            text = str(value or "").strip()
            if text and text not in seen:
                seen.append(text)
        return seen


__all__ = [
    "CROSS_SHOT_FACTOR",
    "EntityTimeline",
    "INFERRED_FACTORS",
    "INFERRED_ONLY",
    "IdSwitchError",
    "InvalidTransition",
    "InferredRequired",
    "MergeError",
    "MergeRecord",
    "SOURCES",
    "TIMELINE_STATES",
    "TRANSITIONS",
    "TimelineError",
    "TimelineStateView",
    "Transition",
    "can_transition",
]
