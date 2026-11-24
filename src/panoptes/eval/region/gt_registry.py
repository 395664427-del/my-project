"""055 US7：多机位区域级独立 GT 登记表与 provisional 门禁（FR-029/SC-008）。

gold 必须独立（宪法 VI）：GT 不得取自被测系统自身输出。采标完成前所有质量指标
``provisional``；blocked 槽位诚实占位，不伪造分数。本模块只做登记/门禁判定，
不计算准确率（指标真实解析比对在 score.py，待 GT 就绪）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: 采标状态三态（无第四态）。
SLOT_STATES = ("blocked", "annotating", "ready")

#: 最小样本量（协议 §3.6）：未达 → provisional + underpowered。
MIN_EVENT_COUNT = 50
MIN_EVENT_SEGMENTS = 10
MIN_STATE_INTERVALS = 20
MIN_STATE_SEGMENTS = 5


@dataclass(frozen=True)
class GTSlot:
    """一个多机位素材采标槽位。"""

    slot_id: str
    source_ids: tuple[str, ...]
    duration_s: float
    status: str = "blocked"
    kind: str = "event"  # event | state
    gt_event_count: int = 0
    gt_interval_count: int = 0
    annotator_agreement: float | None = None  # Cohen's κ，双标一致率
    content_hashes: tuple[str, ...] = ()
    alignment: str = "unknown"  # shared | measured | unknown
    notes_zh: str = ""
    notes_en: str = ""

    def __post_init__(self) -> None:
        if self.status not in SLOT_STATES:
            raise ValueError(f"invalid GT slot status: {self.status}")
        if self.kind not in ("event", "state"):
            raise ValueError(f"invalid GT slot kind: {self.kind}")
        if self.status == "ready" and not self.content_hashes:
            raise ValueError("ready GT slot must register content hashes (no-leak archive)")


@dataclass
class GTRegistry:
    """GT 登记表：槽位集合 + 就绪/阻塞计数 + provisional 门禁。"""

    version: str = "region_gt_v1"
    slots: list[GTSlot] = field(default_factory=list)

    @property
    def ready_slots(self) -> list[GTSlot]:
        return [s for s in self.slots if s.status == "ready"]

    @property
    def blocked_slots(self) -> list[GTSlot]:
        return [s for s in self.slots if s.status != "ready"]

    @property
    def ready_event_count(self) -> int:
        return sum(s.gt_event_count for s in self.ready_slots if s.kind == "event")

    @property
    def ready_event_segments(self) -> int:
        return sum(1 for s in self.ready_slots if s.kind == "event")

    @property
    def ready_state_intervals(self) -> int:
        return sum(s.gt_interval_count for s in self.ready_slots if s.kind == "state")

    @property
    def ready_state_segments(self) -> int:
        return sum(1 for s in self.ready_slots if s.kind == "state")

    def certification(self, kind: str = "event") -> dict[str, Any]:
        """质量认证资格判定（诚实）：blocked>0 或样本不足 → provisional。

        返回 ``{provisional, underpowered, certified, blocked_count, ready_count,
        ready_events, ready_segments, reasons_zh, reasons_en}``。``certified`` 仅在
        全部相关槽位 ready 且达最小样本量时为 True；否则一律 provisional。
        """
        relevant = [s for s in self.slots if s.kind == kind]
        blocked = [s for s in relevant if s.status != "ready"]
        ready = [s for s in relevant if s.status == "ready"]
        reasons_zh: list[str] = []
        reasons_en: list[str] = []
        if blocked:
            reasons_zh.append(f"{len(blocked)} 个 {kind} 槽位待采标（blocked/annotating）")
            reasons_en.append(f"{len(blocked)} {kind} slots pending annotation")
        if kind == "event":
            events, segments = self.ready_event_count, self.ready_event_segments
            underpowered = events < MIN_EVENT_COUNT or segments < MIN_EVENT_SEGMENTS
            if underpowered:
                reasons_zh.append(
                    f"事件样本不足（{events}<{MIN_EVENT_COUNT} 事件或 {segments}<{MIN_EVENT_SEGMENTS} 段）")
                reasons_en.append("event sample underpowered")
        else:
            intervals, segments = self.ready_state_intervals, self.ready_state_segments
            underpowered = intervals < MIN_STATE_INTERVALS or segments < MIN_STATE_SEGMENTS
            if underpowered:
                reasons_zh.append(
                    f"状态区间样本不足（{intervals}<{MIN_STATE_INTERVALS} 区间或 {segments}<{MIN_STATE_SEGMENTS} 段）")
                reasons_en.append("state sample underpowered")
        provisional = bool(blocked) or underpowered
        return {
            "provisional": provisional,
            "underpowered": underpowered,
            "certified": not provisional,
            "blocked_count": len(blocked),
            "ready_count": len(ready),
            "ready_events": self.ready_event_count,
            "ready_intervals": self.ready_state_intervals,
            "ready_segments": (self.ready_event_segments if kind == "event"
                               else self.ready_state_segments),
            "reasons_zh": reasons_zh,
            "reasons_en": reasons_en,
        }


def load_registry(path: str | Path) -> GTRegistry:
    """从 JSON 加载登记表；缺文件→空表（全 provisional，诚实）。"""
    p = Path(path)
    if not p.exists():
        return GTRegistry()
    raw = json.loads(p.read_text(encoding="utf-8"))
    slots = [GTSlot(
        slot_id=str(s["slot_id"]),
        source_ids=tuple(s.get("source_ids") or ()),
        duration_s=float(s.get("duration_s") or 0.0),
        status=str(s.get("status") or "blocked"),
        kind=str(s.get("kind") or "event"),
        gt_event_count=int(s.get("gt_event_count") or 0),
        gt_interval_count=int(s.get("gt_interval_count") or 0),
        annotator_agreement=s.get("annotator_agreement"),
        content_hashes=tuple(s.get("content_hashes") or ()),
        alignment=str(s.get("alignment") or "unknown"),
        notes_zh=str(s.get("notes_zh") or ""),
        notes_en=str(s.get("notes_en") or ""),
    ) for s in raw.get("slots") or ()]
    return GTRegistry(version=str(raw.get("version") or "region_gt_v1"), slots=slots)
