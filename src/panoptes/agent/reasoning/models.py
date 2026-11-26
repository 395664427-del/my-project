"""深推理的领域模型（012 data-model §5；contracts/*.schema.json）。

两条硬规则在构造期就执行，而不是留给调用方：

1. `status=filled` 的槽位必须有证据；`insufficient/contradicted` 必须给双语说明。
   这样“没看到却填满”在类型层就写不出来。
2. 覆盖区间必须 `start_s <= end_s` 且互相不重叠；`CoverageReport` 构造时归一化，
   校验（scanned 与 unscanned 不相交、并集等于 scope）在 `coverage.validate` 里做。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

QuestionType = Literal["T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"]
SlotType = Literal["entity", "event", "time", "attribute", "relation", "counter_evidence"]
SlotStatus = Literal["open", "filled", "insufficient", "contradicted"]
RangeMode = Literal["fine", "index_only"]
TerminationReason = Literal[
    "sufficient", "budget", "low_gain", "oscillation", "failed", "cancelled"]
RoundAction = Literal["locate", "observe", "link", "assess"]

#: 题型的中英标签；用户可见，缺一即回归（宪法 IV）。
QUESTION_TYPE_LABELS: dict[str, tuple[str, str]] = {
    "T1": ("实体/属性", "Entity / attribute"),
    "T2": ("时序定位", "Temporal localization"),
    "T3": ("状态变化", "State change"),
    "T4": ("计数", "Counting"),
    "T5": ("前因后果", "Cause and effect"),
    "T6": ("假前提核查", "False-premise check"),
    "T7": ("关系判断", "Relation"),
    "T8": ("开放叙述", "Open narration"),
}


def localized(zh: str, en: str) -> dict[str, str]:
    """双语字典；空值用破折号补位，避免把缺翻写进契约。"""
    return {"zh": zh or en or "—", "en": en or zh or "—"}


def clamp_unit(value: float) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


class EvidenceSlot(BaseModel):
    """问题分解出的一条证据需求。"""

    model_config = ConfigDict(extra="forbid")

    slot_id: str = Field(pattern=r"^slot_[A-Za-z0-9]+$")
    type: SlotType
    target: dict[str, str]
    status: SlotStatus = "open"
    evidence_ids: list[str] = Field(default_factory=list)
    note: dict[str, str] | None = None
    created_at: str = ""

    @model_validator(mode="after")
    def _rules(self) -> "EvidenceSlot":
        for evidence_id in self.evidence_ids:
            if not evidence_id.startswith("obs_"):
                raise ValueError("evidence id 必须以 obs_ 开头")
        if self.status == "filled" and not self.evidence_ids:
            raise ValueError("filled 槽位必须至少有一个证据")
        if self.status in ("insufficient", "contradicted"):
            if not self.note or not self.note.get("zh") or not self.note.get("en"):
                raise ValueError("insufficient/contradicted 槽位必须给出双语 note")
        return self

    def as_dict(self) -> dict:
        data = self.model_dump(mode="json")
        if data.get("note") is None:
            data.pop("note", None)
        return data

    def as_trace_dict(self) -> dict:
        """trace 里的槽位不带 `created_at`（契约里该字段只在独立槽位文档上）。"""
        data = self.as_dict()
        data.pop("created_at", None)
        return data


@dataclass
class RoundTrace:
    round_index: int
    action: RoundAction
    candidate_windows: list[dict] = field(default_factory=list)
    frames_observed: int = 0
    vision_calls: int = 0
    observation_ids: list[str] = field(default_factory=list)
    slot_filled: int = 0
    slot_total: int = 0
    latency_ms: float = 0.0
    note: dict | None = None

    def as_dict(self) -> dict:
        data = {
            "round_index": self.round_index,
            "action": self.action,
            "candidate_windows": self.candidate_windows,
            "frames_observed": self.frames_observed,
            "vision_calls": self.vision_calls,
            "observation_ids": list(self.observation_ids),
            "slot_filled": self.slot_filled,
            "slot_total": self.slot_total,
            "latency_ms": round(float(self.latency_ms), 3),
        }
        if self.note:
            data["note"] = self.note
        return data


@dataclass
class Termination:
    reason: TerminationReason
    round: int
    note: dict

    def as_dict(self) -> dict:
        return {"reason": self.reason, "round": int(self.round), "note": self.note}


@dataclass
class CoverageReport:
    """查看范围声明；`scanned` 与 `unscanned` 的不相交校验在 `coverage.validate`。"""

    level: str
    scope: dict
    watched_frames: int = 0
    scanned_ranges: list[dict] = field(default_factory=list)
    unscanned_ranges: list[dict] = field(default_factory=list)
    sampling: dict = field(default_factory=lambda: {"method": "unknown", "fps": 0.0,
                                                    "max_frames": 0})
    index_version: str = "none"
    sufficient: bool = False
    notes: dict = field(default_factory=lambda: localized("", ""))
    created_at: str = ""

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "scope": self.scope,
            "watched_frames": int(self.watched_frames or 0),
            "scanned_ranges": self.scanned_ranges,
            "unscanned_ranges": self.unscanned_ranges,
            "sampling": self.sampling,
            "index_version": self.index_version or "none",
            "sufficient": bool(self.sufficient),
            "notes": self.notes,
            "created_at": self.created_at,
        }

    def as_trace_dict(self) -> dict:
        """trace 的 coverage 不带 `scope`/`created_at`（契约口径，scope 由顶层问题界定）。"""
        data = self.as_dict()
        data.pop("scope", None)
        data.pop("created_at", None)
        return data


@dataclass
class ReasoningState:
    """一次深推理的可序列化状态；RunRecord 与 trace 都以它为准。"""

    run_id: str
    tenant_id: str
    user_id: str
    question: str
    question_type: QuestionType
    conversation_id: str = ""
    video_id: str = ""
    slots: list[EvidenceSlot] = field(default_factory=list)
    rounds: list[RoundTrace] = field(default_factory=list)
    coverage: CoverageReport | None = None
    termination: Termination | None = None
    cost: dict = field(default_factory=lambda: {
        "calls": 0, "input_tokens": 0, "output_tokens": 0,
        "amount": 0.0, "currency": "USD",
    })
    versions: dict = field(default_factory=lambda: {
        "segment_index": "none", "prompt": "none", "model": "none",
    })
    degradations: list[dict] = field(default_factory=list)
    created_at: str = ""

    def open_slots(self) -> list[EvidenceSlot]:
        return [s for s in self.slots if s.status == "open"]

    def filled_slots(self) -> list[EvidenceSlot]:
        return [s for s in self.slots if s.status == "filled"]

    def evidence_ids(self) -> list[str]:
        out: list[str] = []
        for slot in self.slots:
            for evidence_id in slot.evidence_ids:
                if evidence_id not in out:
                    out.append(evidence_id)
        return out

    def slot_progress(self) -> tuple[int, int]:
        return len(self.filled_slots()), len(self.slots)

    def as_trace(self) -> dict:
        coverage = self.coverage.as_trace_dict() if self.coverage else None
        return {
            "run_id": self.run_id,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "question_type": self.question_type,
            "question": self.question[:4000],
            "slots": [s.as_trace_dict() for s in self.slots],
            "rounds": [r.as_dict() for r in self.rounds],
            "coverage": coverage,
            "termination": (self.termination.as_dict() if self.termination else None),
            "cost": self.cost,
            "versions": self.versions,
            "created_at": self.created_at,
        }


def range_dict(start_s: float, end_s: float, mode: RangeMode = "fine") -> dict:
    """区间字典；负值截到 0，倒序由 `coverage.normalize_ranges` 修正后才可发布。"""
    start = max(0.0, float(start_s))
    end = max(0.0, float(end_s))
    return {"start_s": round(start, 3), "end_s": round(end, 3), "mode": mode}


def finite(value: Any, default: float = 0.0) -> float:
    """把 None/NaN/inf 统一成有限数；JSON 不接受 NaN，也不能让脏数据进契约。"""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default
