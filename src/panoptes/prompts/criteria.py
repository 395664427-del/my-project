"""裁决提示词的声明式渲染（2026-11-04，VSS 正反例/反事实范式的平台化）。

问题：每个场景都在手写一段"你有没有看到异常？"的提示词，写法各不相同，
判据藏在字符串里，无法复用、无法 lint、无法跨场景对比。

做法：场景包声明一份 `VerdictCriteria`（正例清单 + 反例清单 + 一个反事实问题 +
证据字段），本模块把它渲染成统一格式的提示词；解析侧统一走
`agent.verdict.parse_verdict`。新增事件类型 = 加一份判据，不改渲染器、不改管线。

边界（宪法 VII）：本模块**不含任何领域词**——具体判定的对象、地点、设备名称
只出现在 `scenario/packs/*` 的判据里，渲染器本身与行业无关。

参考：NVIDIA VSS 的 alert verification prompt——显式列举正负判据相对泛化 prompt
官方称"cuts false-positive rates by an order of magnitude"，并用反事实检验
（freeze test）把物理判据编码进问句，让 VLM 只做可证伪的确认。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TIERS = ("gate", "verdict", "narrative")


@dataclass(frozen=True)
class Criterion:
    """一条判据：简短编号 + 中英双语的事实描述。"""

    code: str
    text_zh: str
    text_en: str = ""

    @property
    def kind(self) -> str:
        return "positive" if self.code.upper().startswith("P") else "negative"


@dataclass(frozen=True)
class VerdictCriteria:
    """一份场景包声明的裁决判据。"""

    subject_zh: str
    """判定对象的中文名（渲染进默认开头）。"""

    positive: tuple[Criterion, ...]
    """正例：全部满足才可判 present=true。"""

    negative: tuple[Criterion, ...]
    """反例：命中任意一条即判 present=false。"""

    counterfactual: str
    """反事实问题（中文问句），把判据变成可证伪检验。"""

    counterfactual_yes: str
    """反事实答案为"是"（证据不在判定区域）时的处理。"""

    counterfactual_no: str
    """反事实答案为"否"（证据确实在判定区域）时的处理。"""

    quote_hint: str
    """证据原话的填写要求。"""

    criteria_id: str = ""
    """稳定标识，如 rail.train_presence。"""

    version: str = "1.0"
    """判据集版本（也是提示词版本）。"""

    field: str = "present"
    """判定字段名（解析时传给 `parse_verdict(key=...)`）。"""

    intro: str = ""
    """开头一句；留空则用 `判断画面中是否有{subject_zh}。`"""

    subject_en: str = ""
    counterfactual_en: str = ""
    counterfactual_yes_en: str = ""
    counterfactual_no_en: str = ""
    quote_hint_en: str = ""

    tier: str = "verdict"
    rules: tuple[str, ...] = ()
    with_confidence: bool = True

    def __post_init__(self) -> None:
        if not self.criteria_id:
            raise ValueError("criteria_id 必填（判据是包资产，必须有稳定标识）")
        if not re.match(r"^[a-z0-9]+([._-][a-z0-9]+)*$", self.criteria_id):
            raise ValueError(f"criteria_id 不合法：{self.criteria_id}")
        if not re.match(r"^\d+\.\d+$", self.version):
            raise ValueError(f"version 必须是 x.y：{self.version}")
        if self.tier not in TIERS:
            raise ValueError(f"tier 必须是 {TIERS} 之一：{self.tier}")
        if not self.positive or not self.negative:
            raise ValueError("正例与反例都不能为空——没有反例的裁决等于开放问句")
        codes = [c.code for c in (*self.positive, *self.negative)]
        if len(set(codes)) != len(codes):
            raise ValueError(f"判据编号重复：{codes}")
        for c in (*self.positive, *self.negative):
            if not c.text_zh.strip() or not c.text_en.strip():
                raise ValueError(f"判据 {c.code} 的中英描述都不能为空（宪法 IV）")
        for name, zh, en in (
            ("subject", self.subject_zh, self.subject_en),
            ("counterfactual", self.counterfactual, self.counterfactual_en),
            ("counterfactual_yes", self.counterfactual_yes, self.counterfactual_yes_en),
            ("counterfactual_no", self.counterfactual_no, self.counterfactual_no_en),
            ("quote_hint", self.quote_hint, self.quote_hint_en),
        ):
            if not zh.strip() or not en.strip():
                raise ValueError(f"{name} 必须中英双语齐备（宪法 IV）")
        for q in (self.counterfactual, self.counterfactual_en):
            if "？" not in q and "?" not in q:
                raise ValueError("反事实必须是问句——陈述句会让模型自由发挥")

    @property
    def checks_schema(self) -> str:
        return ", ".join(f'"{c.code}": true/false' for c in self.positive)

    def to_dict(self) -> dict:
        """导出为 contracts/criteria.schema.json 的结构（供包契约使用）。"""
        return {
            "criteria_id": self.criteria_id,
            "version": self.version,
            "subject_zh": self.subject_zh,
            "subject_en": self.subject_en,
            "field": self.field,
            "tier": self.tier,
            "positive": [
                {"code": c.code, "kind": "positive", "text_zh": c.text_zh, "text_en": c.text_en}
                for c in self.positive
            ],
            "negative": [
                {"code": c.code, "kind": "negative", "text_zh": c.text_zh, "text_en": c.text_en}
                for c in self.negative
            ],
            "counterfactual": {
                "question_zh": self.counterfactual,
                "question_en": self.counterfactual_en,
                "yes_zh": self.counterfactual_yes,
                "yes_en": self.counterfactual_yes_en,
                "no_zh": self.counterfactual_no,
                "no_en": self.counterfactual_no_en,
            },
            "quote_hint_zh": self.quote_hint,
            "quote_hint_en": self.quote_hint_en,
        }


@dataclass(frozen=True)
class RenderedPrompt:
    """渲染结果：提示词正文 + 可进记录的引用信息。"""

    text: str
    criteria_ref: dict = field(default_factory=dict)
    prompt_ref: dict = field(default_factory=dict)
    tier: str = "verdict"


_DEFAULT_RULES = (
    "只有证据不足或画面被遮挡才可写 null；不得因为“看不清”直接写 {field}=false。",
    "quote 必须是画面里看得到的东西，不要复述提示词。",
)


def build_criteria_prompt(criteria: VerdictCriteria) -> RenderedPrompt:
    """把判据渲染成提示词，并带上判据/提示词版本（FR-009）。"""
    return RenderedPrompt(
        text=_render_text(criteria),
        criteria_ref={"criteria_id": criteria.criteria_id, "version": criteria.version},
        prompt_ref={"name": criteria.criteria_id, "version": criteria.version},
        tier=criteria.tier,
    )


def render_prompt(criteria: VerdictCriteria) -> str:
    """只要提示词正文（兼容旧调用方）。"""
    return _render_text(criteria)


def _render_text(c: VerdictCriteria) -> str:
    lines: list[str] = [c.intro or f"判断画面中是否有{c.subject_zh}。", ""]

    lines.append(f"【正例】以下 {len(c.positive)} 条全部满足，才可判 {c.field}=true：")
    lines.extend(f"{k.code} {k.text_zh}" for k in c.positive)
    lines.append("")

    lines.append(f"【反例】命中任意一条即判 {c.field}=false：")
    lines.extend(f"{k.code} {k.text_zh}" for k in c.negative)
    lines.append("")

    lines.append(f"【反事实检验】{c.counterfactual}")
    lines.append(f"- {c.counterfactual_no}")
    lines.append(f"- {c.counterfactual_yes}")
    lines.append("")

    if c.tier == "gate":
        # 闸门档：只要一个判定，不要 JSON、不要解释（FR-008）
        lines.append("不要输出 JSON、不要解释。只输出一个词：true、false 或 null。")
        lines.append("")
        lines.append("硬性要求：")
        lines.extend(f"- {r.format(field=c.field)}" for r in _DEFAULT_RULES)
        return "\n".join(lines) + "\n"

    lines.append("只输出下面这个 JSON，不要 markdown 代码块、不要额外文字：")
    neg_first, neg_last = c.negative[0].code, c.negative[-1].code
    payload = [
        f'{{"{c.field}": true 或 false 或 null,',
        f' "checks": {{{c.checks_schema}}},',
        f' "negative_hit": "{neg_first}..{neg_last} 中最先命中的一条，未命中写 null",',
        ' "counterfactual": "能/不能 + 一句理由",',
        f' "quote": "{c.quote_hint}"',
    ]
    if c.with_confidence:
        payload[-1] += ','
        payload.append(' "confidence": "high|medium|low"')
    payload[-1] += "}"
    lines.extend(payload)
    lines.append("")

    lines.append("硬性要求：")
    rules = tuple(r.format(field=c.field) for r in _DEFAULT_RULES) + tuple(c.rules)
    lines.extend(f"- {r}" for r in rules)
    return "\n".join(lines) + "\n"
