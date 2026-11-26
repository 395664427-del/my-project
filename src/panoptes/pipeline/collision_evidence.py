"""碰撞证据评估：把模型/窗口原话里的接触与碰撞后果收成可复核的布尔量。

**为什么需要这一层**：P4 的 `collision` 判据要求“冲击转折 + 间隙归零”，
它只能证明**被跟踪的那两个目标**没有贴到零距离，不能证明画面里没有碰撞。
实测中 L4 常把测量种子选到同框的无关车辆上（例如自车撞上前车引擎盖，
它却在测右侧车道两辆车），于是真实碰撞被降成 `near_miss`，报告写成
“未接触”。这不是诚实降级，是把“没测到”说成了“没发生”。

本模块只做**证据归集**，不做物理收口：
- `contact`：原话出现未被否定的“发生碰撞/相撞/追尾/撞上”等接触表述；
- `strong`：出现气囊弹出、引擎盖/前挡风被覆盖、侧翻/翻滚等碰撞后果；
- `stopped`：出现“车速降到 0 / 车辆最终停下”等骤停线索（单独不足以定性）。

`supports_collision()` 给出是否足以把事件类型提升为 `collision`（状态仍可能是
`suspected`，由 P5 的测量门禁决定）。领域词表只在这里做通用接触/后果识别，
事件名与分类仍由场景包负责。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..packs.hooks import traffic_hooks

_HOOKS = traffic_hooks()

#: 明确接触/碰撞表述。`碰撞风险`、`碰撞预警` 不算接触（见 `_RISK_SUFFIX`）。
_CONTACT_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE) for p in _HOOKS.contact_patterns
)

#: 碰撞后果（强线索）：出现即说明“碰撞已经发生”，即使 L4 没测到归零。
_STRONG_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE) for p in _HOOKS.strong_patterns
)

#: 骤停线索：单独不足以定性碰撞（可能是急刹），只作为接触的佐证。
_STOPPED_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE) for p in _HOOKS.stopped_patterns
)

_NEGATIONS = tuple(_HOOKS.negations)
#: `碰撞风险/碰撞预警` 是风险提示，不是接触。
_RISK_SUFFIX = tuple(_HOOKS.risk_suffix)
_CONTEXT = 14


@dataclass
class CollisionEvidence:
    """从一段或多段模型原话中归集出的碰撞证据。"""

    contact: bool = False
    strong: bool = False
    stopped: bool = False
    sources: int = 0
    """出现接触或强后果的**独立文本**数量（同一段多词只算一次）。"""
    reasons: list[str] = field(default_factory=list)
    """命中的短原话片段，供报告/局限引用；不补写未出现的内容。"""


def _negated(text: str, start: int, end: int) -> bool:
    prefix = text[max(0, start - _CONTEXT):start].casefold()
    suffix = text[end:end + _CONTEXT].casefold()
    return any(neg in prefix or neg in suffix for neg in _NEGATIONS)


def _hits(text: str, patterns: tuple[re.Pattern[str], ...], *, skip_risk: bool) -> list[str]:
    out: list[str] = []
    for pattern in patterns:
        for match in pattern.finditer(text):
            if _negated(text, match.start(), match.end()):
                continue
            if skip_risk:
                suffix = text[match.end():match.end() + 8].casefold()
                if suffix.startswith(_RISK_SUFFIX):
                    continue
            snippet = " ".join(match.group(0).split())
            if snippet and snippet not in out:
                out.append(snippet)
    return out


def assess_collision(texts: list[str] | tuple[str, ...]) -> CollisionEvidence:
    """汇总多段原话的碰撞证据；空文本/否定语境不计入。"""
    evidence = CollisionEvidence()
    seen: set[str] = set()
    for raw in texts:
        text = str(raw or "").strip()
        if not text:
            continue
        contact_hits = _hits(text, _CONTACT_PATTERNS, skip_risk=True)
        strong_hits = _hits(text, _STRONG_PATTERNS, skip_risk=False)
        stopped_hits = _hits(text, _STOPPED_PATTERNS, skip_risk=False)
        if contact_hits:
            evidence.contact = True
        if strong_hits:
            evidence.strong = True
        if stopped_hits:
            evidence.stopped = True
        if contact_hits or strong_hits:
            evidence.sources += 1
        for hit in contact_hits + strong_hits + stopped_hits:
            if hit not in seen:
                seen.add(hit)
                evidence.reasons.append(hit)
    # “发生碰撞”已包含“碰撞”，报告里只留信息量更大的那条。
    evidence.reasons = [
        r for r in evidence.reasons
        if not any(r != other and r in other for other in evidence.reasons)
    ]
    return evidence


def supports_collision(
    evidence: CollisionEvidence | None,
    *,
    impact: bool,
    gap_zero: bool,
) -> tuple[bool, str]:
    """碰撞类型提升门槛。

    - 强后果（气囊/引擎盖遮挡/侧翻等）单独即可提升：这些后果不可能由“未接触”产生；
    - 接触 + 冲击/归零/骤停 任一 → 提升；
    - 接触但 L4 全无支持时，要求至少两段独立原话都提到接触（降低单窗误报）。

    提升只改**事件类型**；是否 `confirmed` 仍由 P5 的 L4 收口决定。
    """
    if evidence is None:
        return False, ""
    if evidence.strong:
        return True, "strong_consequence"
    if evidence.contact:
        if impact or gap_zero or evidence.stopped:
            return True, "contact_with_l4_or_stop"
        if evidence.sources >= 2:
            return True, "multiple_contact_sources"
    return False, ""
