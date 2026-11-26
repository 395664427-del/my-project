"""题型识别与证据槽位（012 FR-001–007；spec §问题分类 T1–T8）。

**先槽位、后取证**：问题先被分解成“必须被证据填满的需求”，循环才知道该看什么。
规则优先、零 token；模型兜底在 `question_model` 扩展点（本轮只留接口，不默认调用）。
这里的词表是**平台交互词汇**（何时/多少/为什么），不含任何领域事件词。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import EvidenceSlot, QuestionType, localized

#: 题型 -> 必需的槽位类型（顺序即取证顺序）。
REQUIRED_SLOTS: dict[str, list[tuple[str, str, str]]] = {
    "T1": [("entity", "问题指向的实体", "the entity asked about"),
           ("attribute", "被问的属性", "the asked attribute")],
    "T2": [("event", "被定位的事件", "the event to localize"),
           ("time", "事件时刻", "the event time")],
    "T3": [("attribute", "变化前状态", "state before the change"),
           ("attribute", "变化后状态", "state after the change"),
           ("time", "变化时刻", "the change time")],
    "T4": [("entity", "被计数对象", "objects to count"),
           ("attribute", "数量与去重方法", "count and deduplication method")],
    "T5": [("event", "前因节点", "the preceding node"),
           ("event", "接触/结果节点", "the contact/result node"),
           ("relation", "节点间机制", "mechanism between nodes")],
    "T6": [("counter_evidence", "预设的反证", "counter-evidence for the premise"),
           ("time", "覆盖时段", "the covered period")],
    "T7": [("entity", "关系双方", "both sides of the relation"),
           ("relation", "关系方向", "the direction of the relation")],
    "T8": [("event", "被叙述的事件", "the narrated event"),
           ("time", "事件时段", "the event period")],
}

_TEMPORAL = (
    "什么时候", "何时", "第几秒", "几分几秒", "第一次", "最后一次", "多久",
    "隔了多久", "多长时间", "哪一秒", "when", "what time", "how long",
    "first time", "last time", "at what second",
)
_PREMISE = (
    "是不是", "是否", "有没有", "是否发生", "开了几枪", "打了几枪", "几枪",
    "响了几声", "是不是真的", "did ", "was there", "were there", "how many shots",
)
_CAUSAL = (
    "为什么", "为何", "原因", "导致", "前因后果", "怎么发生", "怎么会",
    "why", "cause", "caused", "lead to", "led to", "what led",
)
_STATE = (
    "变红", "变绿", "变黄", "变成", "变色", "变了", "状态变化", "什么时候变色",
    "turn red", "turn green", "change color", "changed color", "switch to",
)
_COUNT = (
    "多少", "几个", "几辆", "几台", "几条", "几位", "几名", "几件", "几处",
    "how many", "count", "number of",
)
_RELATION = (
    "谁先", "先后", "关系", "同时", "在之前", "在之后", "哪辆车先", "哪辆先",
    "哪个先", "先到", "before or after", "which first", "which one first",
    "relationship", "relative order",
)
_ATTRIBUTE = (
    "什么颜色", "穿的", "穿着", "车牌", "文字", "写的什么", "写着什么",
    "戴", "手里", "外观", "什么车", "什么型号", "what color", "wearing",
    "license plate", "read the", "text on", "what kind of", "what model",
)
_OPEN = (
    "发生了什么", "经过", "发生了什么", "总结", "描述一下", "叙述",
    "what happened", "summarize", "describe what happened", "walk me through",
)


def _hits(text: str, terms: tuple[str, ...]) -> list[str]:
    low = str(text or "").lower()
    return [term for term in terms if term.lower() in low]


def classify_question_type(text: str) -> QuestionType:
    """规则优先级：假前提 > 状态变化 > 时序 > 计数 > 因果 > 关系 > 属性 > 开放。"""
    raw = str(text or "")
    if (_hits(raw, _PREMISE)
            or re.search(r"(开了|打了|响了几)\s*[一二两三四五六七八九十\d]+\s*[枪声次]", raw)
            or re.search(r"有[^，。？！?]{0,16}吗", raw)):
        return "T6"
    if _hits(raw, _STATE):
        return "T3"
    if _hits(raw, _TEMPORAL):
        return "T2"
    if _hits(raw, _COUNT):
        return "T4"
    if _hits(raw, _CAUSAL):
        return "T5"
    if _hits(raw, _RELATION):
        return "T7"
    if _hits(raw, _ATTRIBUTE):
        return "T1"
    return "T8"


def _slot_id(kind: str, index: int) -> str:
    # 契约要求 `^slot_[A-Za-z0-9]+$`：槽位类型里的下划线不进 id。
    return f"slot_{kind.replace('_', '')}{index}"


def _slot_of(question_type: str) -> list[EvidenceSlot]:
    slots: list[EvidenceSlot] = []
    for index, (kind, zh, en) in enumerate(REQUIRED_SLOTS[question_type], 1):
        slots.append(EvidenceSlot(
            slot_id=_slot_id(kind, index), type=kind,  # type: ignore[arg-type]
            target=localized(zh, en),
            status="open",
        ))
    return slots


@dataclass
class QuestionPlan:
    """一次提问的结构化理解结果。"""

    question_type: QuestionType
    slots: list[EvidenceSlot] = field(default_factory=list)
    needs_refutation: bool = False
    time_hint: dict | None = None
    reason: str = ""

    def as_dict(self) -> dict:
        return {
            "question_type": self.question_type,
            "slots": [slot.as_dict() for slot in self.slots],
            "needs_refutation": self.needs_refutation,
            "time_hint": self.time_hint,
            "reason": self.reason,
        }


def parse_time_hint(text: str) -> dict | None:
    """从问题里抓一个显式时刻/区间（`3:44`、`第 45 秒`、`第 5 分钟`）。

    只是**提示**：定位仍以索引与观察为准；解析不出就返回 None，不猜。
    """
    raw = str(text or "")
    match = re.search(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", raw)
    if match:
        first, second, third = match.groups()
        if third is not None:
            total = int(first) * 3600 + int(second) * 60 + int(third)
        else:
            total = int(first) * 60 + int(second)
        return {"start_s": float(total), "end_s": float(total) + 15.0}
    match = re.search(r"第\s*(\d+(?:\.\d+)?)\s*(秒|s|分钟|分|min)", raw, re.IGNORECASE)
    if match:
        value = float(match.group(1))
        unit = match.group(2).lower()
        at = value * 60 if unit in ("分钟", "分", "min") else value
        return {"start_s": max(0.0, at - 5.0), "end_s": at + 10.0}
    return None


def build_question_plan(text: str, *, question_type: str = "",
                        deep: bool = False) -> QuestionPlan:
    """构造问题计划；显式 `question_type` 优先于规则（用户可指定）。"""
    kind = question_type if question_type in REQUIRED_SLOTS else classify_question_type(text)
    slots = _slot_of(kind)
    hint = parse_time_hint(text)
    reason = "explicit" if question_type in REQUIRED_SLOTS else "rule"
    if deep:
        reason += "+deep"
    return QuestionPlan(
        question_type=kind,  # type: ignore[arg-type]
        slots=slots, needs_refutation=(kind == "T6"), time_hint=hint, reason=reason,
    )
