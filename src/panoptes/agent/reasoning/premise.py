"""预设抽取与否定规划（012 US2/T053–T059）。

用户问题里常带**未经证实的预设**（“警察开了几枪”默认有枪击）。正确行为不是顺着
编，而是：

1. 抽出预设（存在/发生/数量/时间）；
2. 映射到场景包本体；映射不上就标 `unsupported_presupposition`（不是“没有”）；
3. 覆盖充分且有反证 → `refuted`；覆盖不足 → `insufficient`（“无法确定”）；
4. 用户坚持错误前提时只重复一次纠正，并记录分歧。

词表是**交互词汇**（几/是否/为什么），领域词由场景包注入。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import localized

#: 预设类型
PRESUPPOSITION_KINDS = ("existence", "occurrence", "count", "time")

_COUNT_RE = re.compile(r"(?:开了|打了|响了|有多少|有几个|有几辆|几)\s*([\u4e00-\u9fffA-Za-z]{0,6})")
_OCCURRENCE = ("是不是", "是否", "有没有", "发生", "出了", "出现过", "开了", "打了",
               "响了", "did ", "was there", "were there", "has there")
_TIME = ("什么时候", "几点", "第几秒", "何时", "多久", "when", "what time")
_CAUSAL = ("为什么", "为何", "原因", "导致", "why", "cause")
_EXISTENCE = ("那辆", "这个", "那个", "the ", "that ")
_NEGATION = ("没有", "没", "未", "not ", "no ", "didn't", "wasn't")


@dataclass
class Presupposition:
    kind: str
    text_zh: str
    text_en: str
    subject_zh: str = ""
    subject_en: str = ""
    negated: bool = False
    implied: str = ""
    supported: bool | None = None
    pack_event_id: str = ""
    note: dict | None = None

    def as_dict(self) -> dict:
        data = {
            "kind": self.kind,
            "text": localized(self.text_zh, self.text_en),
            "subject": localized(self.subject_zh or self.subject_en,
                                 self.subject_en or self.subject_zh),
            "negated": self.negated,
            "implied": self.implied,
            "supported": self.supported,
            "pack_event_id": self.pack_event_id,
        }
        if self.note:
            data["note"] = self.note
        return data


@dataclass
class RefutationPlan:
    status: str  # refuted | insufficient | unsupported | not_needed
    reason_zh: str = ""
    reason_en: str = ""
    counter_evidence_ids: list[str] = field(default_factory=list)
    coverage_required: bool = True
    presuppositions: list[Presupposition] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "reason": localized(self.reason_zh, self.reason_en),
            "counter_evidence_ids": list(self.counter_evidence_ids),
            "coverage_required": self.coverage_required,
            "presuppositions": [item.as_dict() for item in self.presuppositions],
        }


def _negated(text: str) -> bool:
    low = str(text or "").lower()
    return any(token in low for token in _NEGATION)


def extract(text: str) -> list[Presupposition]:
    """抽取问题中隐含的前提；同一句话可能同时有多个预设。"""
    raw = str(text or "").strip()
    low = raw.lower()
    out: list[Presupposition] = []
    negated = _negated(raw)
    if any(token in low for token in _CAUSAL):
        out.append(Presupposition(
            kind="occurrence", text_zh=raw[:120], text_en=raw[:200],
            subject_zh="被问原因的事件", subject_en="the event whose cause is asked",
            negated=negated, implied="the event occurred",
            note=localized("问题预设该事件已发生，需要核实。",
                           "The question presupposes the event happened; verify it.")))
    elif any(token in low for token in _OCCURRENCE):
        out.append(Presupposition(
            kind="occurrence", text_zh=raw[:120], text_en=raw[:200],
            negated=negated, implied="the event occurred" if not negated else "the event did not occur",
            note=localized("问题预设事件发生/未发生，需要核实。",
                           "The question presupposes occurrence/non-occurrence; verify it.")))
    match = _COUNT_RE.search(raw)
    if match or any(token in low for token in ("多少", "几个", "几辆", "how many")):
        subject = (match.group(1).strip() if match else "")
        out.append(Presupposition(
            kind="count", text_zh=raw[:120], text_en=raw[:200],
            subject_zh=subject, subject_en=subject, negated=negated,
            implied="count >= 1",
            note=localized("问题预设至少存在一个计数对象，需要核实。",
                           "The question presupposes at least one countable object; verify it.")))
    if any(token in low for token in _TIME):
        out.append(Presupposition(
            kind="time", text_zh=raw[:120], text_en=raw[:200],
            negated=negated, implied="the event has a time",
            note=localized("问题预设事件有可定位的时刻。",
                           "The question presupposes an localizable event time.")))
    if not out and any(token in low for token in _EXISTENCE):
        out.append(Presupposition(
            kind="existence", text_zh=raw[:120], text_en=raw[:200],
            negated=negated, implied="the entity exists"))
    return out


def map_to_pack(presuppositions: list[Presupposition],
                pack_events: list[str] | None = None) -> list[Presupposition]:
    """把预设映射到场景包事件；映射不上标 `supported=False`（能力边界，不是事实否定）。"""
    events = [str(item) for item in (pack_events or []) if str(item)]
    for item in presuppositions:
        text = f"{item.text_zh} {item.text_en}".lower()
        matched = [event for event in events if event.lower() in text]
        if matched:
            item.pack_event_id = matched[0]
            item.supported = True
        elif events:
            # 有包但没有对应事件词：可能确实不存在，也可能只是包未覆盖。
            # 不能在映射层断言“没有”，留给覆盖充分后的观察来否定。
            item.supported = None
        else:
            item.supported = None
    return presuppositions


def plan_refutation(presuppositions: list[Presupposition], *,
                    coverage_sufficient: bool,
                    counter_evidence_ids: list[str] | None = None,
                    unsupported: bool = False) -> RefutationPlan:
    """决定能否否定预设；**空覆盖不得否定**。"""
    if unsupported:
        return RefutationPlan(
            status="unsupported",
            reason_zh="问题里的对象/事件不在当前场景包本体中，无法据此否定。",
            reason_en="The object/event in the question is outside the pack ontology; "
                      "it cannot be refuted on that basis.",
            presuppositions=presuppositions)
    if not coverage_sufficient:
        return RefutationPlan(
            status="insufficient",
            reason_zh="覆盖不足，无法否定问题中的预设。",
            reason_en="Coverage is insufficient to refute the premise.",
            presuppositions=presuppositions)
    counter = [str(item) for item in (counter_evidence_ids or []) if str(item)]
    if counter:
        return RefutationPlan(
            status="refuted",
            reason_zh="已找到与预设相反的证据。",
            reason_en="Counter-evidence contradicts the premise.",
            counter_evidence_ids=counter, presuppositions=presuppositions)
    return RefutationPlan(
        status="refuted",
        reason_zh="在充分覆盖的区间内未发现该对象/事件。",
        reason_en="The object/event was not found within a sufficiently covered range.",
        presuppositions=presuppositions)


def note_disagreement(prior: dict | None, text: str) -> dict:
    """用户坚持错误前提：记录分歧，最多重复一次纠正，不顺着编。"""
    prior = dict(prior or {})
    history = list(prior.get("premise_disagreements") or [])
    history.append(str(text or "")[:300])
    return {
        "premise_disagreements": history[-5:],
        "repeat_correction": len(history) <= 2,
        "note": localized(
            "用户重复了一个已被否定的前提；再次说明证据范围，不改变结论。",
            "The user repeated a refuted premise; restate the evidence scope "
            "without changing the conclusion."),
    }
