"""三态裁决的公共契约（2026-11-04，借鉴 NVIDIA VSS 复核范式的平台化）。

VSS 把"模型判定"拆成三件可复用的东西，这三件事每个场景都要重复一遍，所以做成基础能力：

1. **三态 + 独立失败态**：`confirmed / rejected / unreviewed`。
   `unreviewed`（对应 VSS 的 `verification-failed`）是独立状态，**绝不等于 rejected**——
   网关超时、输出截断、解析失败都必须落在这里，而不是被写成"没有"（宪法 V）。
2. **可证伪判据**：正例清单 + 反例清单 + 一个反事实问题（见 `prompts/criteria.py`），
   而不是"有没有异常"这种开放问句。
3. **证据原话**：结论必须带 `quote / checks / negative_hit / counterfactual` 与时间点，人可复核。

本模块只放**与领域无关**的数据结构与解析；领域判据（P1..N4 这类）由场景包声明
（`scenario/packs/*`，宪法 VII），提示词由 `prompts/criteria.py` 渲染。

术语映射（与既有 spec 对齐）：

| 本模块 | `017` 实时运行时 | NVIDIA VSS |
|---|---|---|
| `confirmed` | `confirmed` | `confirmed` |
| `rejected` | `refuted` | `rejected` |
| `unreviewed` | `verification-failed` | `verification-failed` |

用法：

    from panoptes.agent.verdict import parse_verdict, VerdictRecord
    v = parse_verdict(raw, key="train_present", truncated=res.truncated)
    if v.state == "unreviewed":
        note.append(v.reason_zh)
    else:
        event["confirmed"] = v.confirmed
        event["model_quote"] = v.evidence_quote or v.raw
    record = VerdictRecord.from_attempts([v, v2])
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

CONFIRMED = "confirmed"
REJECTED = "rejected"
UNREVIEWED = "unreviewed"
STATES = (CONFIRMED, REJECTED, UNREVIEWED)

#: 解析来源（成功时用来说"这条结论是怎么读出来的"）
PARSE_MODES = ("json", "bare", "substring", "none")

#: 未复核的封闭原因集合（FR-003）
REASON_CODES = (
    "truncated",
    "timeout",
    "empty",
    "unparsable",
    "insufficient_evidence",
    "criteria_conflict",
    "budget_exhausted",
)

REASON_LABELS = {
    "truncated": "输出被截断",
    "timeout": "网关超时/不可用",
    "empty": "空响应",
    "unparsable": "无法解析",
    "insufficient_evidence": "模型自判证据不足",
    "criteria_conflict": "正例与反例同时命中",
    "budget_exhausted": "预算耗尽",
}

PARSE_LABELS = {
    "json": "结构化 JSON",
    "bare": "裸判定",
    "substring": "文本回退",
    "none": "无",
}

TIERS = ("gate", "verdict", "narrative")

_NULLISH = {"", "null", "none", "unknown", "不确定"}
_MISSING = object()


@dataclass(frozen=True)
class Verdict:
    """一次裁决的完整结果（可序列化，可进审计）。"""

    state: str
    parse_mode: str = "none"
    reason_code: str | None = None
    quote: str = ""
    checks: dict[str, bool] = field(default_factory=dict)
    negative_hit: str | None = None
    counterfactual: str = ""
    confidence: str = ""
    tier: str = "verdict"
    time_span: tuple[float, float] | None = None
    raw: str = ""

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"未知裁决状态：{self.state}")
        if self.parse_mode not in PARSE_MODES:
            raise ValueError(f"未知解析来源：{self.parse_mode}")
        if self.reason_code is not None and self.reason_code not in REASON_CODES:
            raise ValueError(f"未知失败原因：{self.reason_code}")
        if self.state == UNREVIEWED and self.reason_code is None:
            raise ValueError("unreviewed 必须带 reason_code（宪法 V）")
        if self.state != UNREVIEWED and self.reason_code is not None:
            raise ValueError("confirmed/rejected 不得带 reason_code")

    @property
    def confirmed(self) -> bool | None:
        """True / False / None（未复核）——给只认布尔的旧调用方。"""
        return {CONFIRMED: True, REJECTED: False}.get(self.state)

    @property
    def reviewed(self) -> bool:
        return self.state != UNREVIEWED

    @property
    def how(self) -> str:
        """兼容旧接口：成功时给解析来源，未复核时给原因。"""
        return self.reason_code or self.parse_mode

    @property
    def evidence_quote(self) -> str:
        return self.quote or self.raw[:200]

    @property
    def reason_zh(self) -> str:
        """一句人话，用于日志/报告脚注（不含凭证、不含原文长文本）。"""
        if self.state == UNREVIEWED:
            return f"未复核（{REASON_LABELS.get(self.reason_code or '', self.reason_code)}）"
        label = PARSE_LABELS.get(self.parse_mode, self.parse_mode)
        return f"{'确认' if self.confirmed else '否决'}（{label}）"

    @classmethod
    def from_dict(cls, doc: dict) -> "Verdict":
        """从落库记录还原（031 FR-012：按记录内嵌的当时版本读，不重算）。"""
        ev = doc.get("evidence") or {}
        span = doc.get("time_span")
        return cls(
            state=doc["state"],
            parse_mode=doc.get("parse_mode") or "none",
            reason_code=doc.get("reason_code"),
            quote=ev.get("quote") or "",
            checks=dict(ev.get("checks") or {}),
            negative_hit=ev.get("negative_hit"),
            counterfactual=ev.get("counterfactual_answer") or "",
            confidence=doc.get("confidence") or "",
            tier=doc.get("tier") or "verdict",
            time_span=(float(span[0]), float(span[1])) if span else None,
        )

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "parse_mode": self.parse_mode,
            "reason_code": self.reason_code,
            "confirmed": self.confirmed,
            "evidence": {
                "quote": self.quote,
                "checks": dict(self.checks),
                "negative_hit": self.negative_hit,
                "counterfactual_answer": self.counterfactual,
            },
            "confidence": self.confidence,
            "tier": self.tier,
            "time_span": list(self.time_span) if self.time_span else None,
        }


def _from_json(data: dict, key: str, raw: str) -> Verdict | None:
    """从已解析的 JSON 对象里取判定；取不到返回 None（交给文本回退）。"""
    checks_raw = data.get("checks")
    checks = (
        {str(k): bool(v) for k, v in checks_raw.items() if isinstance(v, bool)}
        if isinstance(checks_raw, dict) else {}
    )
    neg = data.get("negative_hit")
    negative_hit = None if neg in (None, "", "null", "None") else str(neg)[:24]
    kwargs = {
        "quote": str(data.get("quote") or "")[:400],
        "checks": checks,
        "negative_hit": negative_hit,
        "counterfactual": str(data.get("counterfactual") or "")[:400],
        "confidence": str(data.get("confidence") or "")[:20],
        "raw": raw[:400],
    }
    val = data.get(key, _MISSING)
    if val is _MISSING:
        return None

    def _conflict() -> bool:
        """正例全中 + 命中反例 → 判据冲突（FR-013）。"""
        return bool(checks) and all(checks.values()) and bool(negative_hit)

    if val is True or val is False:
        if val is True and _conflict():
            return Verdict(UNREVIEWED, "json", reason_code="criteria_conflict", **kwargs)
        return Verdict(CONFIRMED if val else REJECTED, "json", **kwargs)
    if val is None:
        return Verdict(UNREVIEWED, "json", reason_code="insufficient_evidence", **kwargs)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("true", "yes", "是"):
            if _conflict():
                return Verdict(UNREVIEWED, "json", reason_code="criteria_conflict", **kwargs)
            return Verdict(CONFIRMED, "json", **kwargs)
        if low in ("false", "no", "否"):
            return Verdict(REJECTED, "json", **kwargs)
        if low in _NULLISH:
            return Verdict(UNREVIEWED, "json", reason_code="insufficient_evidence", **kwargs)
    return Verdict(UNREVIEWED, "json", reason_code="unparsable", **kwargs)


def parse_verdict(
    raw: str,
    *,
    key: str = "present",
    truncated: bool = False,
    tier: str = "verdict",
    time_span: tuple[float, float] | None = None,
) -> Verdict:
    """把模型原始输出解析成三态裁决。

    优先级：截断 > JSON > 裸判定 > 文本回退 > 无法解析。
    `truncated=True` 时**不看内容**，直接 unreviewed——半截 JSON 里的 `true`
    不能当结论（宪法 V）。
    """
    text = (raw or "").strip()
    extra = {"tier": tier, "time_span": time_span}
    if truncated:
        return Verdict(UNREVIEWED, "none", reason_code="truncated", raw=text[:400], **extra)
    if not text:
        return Verdict(UNREVIEWED, "none", reason_code="empty", **extra)

    block = re.search(r"\{.*\}", text, re.S)
    if block:
        try:
            data = json.loads(block.group(0))
        except ValueError:
            data = None
        if isinstance(data, dict):
            parsed = _from_json(data, key, text)
            if parsed is not None:
                return Verdict(**{**parsed.__dict__, **extra})

    low = text.lower()
    if low in ("true", "false"):  # 闸门档：模型只回一个 token
        state = CONFIRMED if low == "true" else REJECTED
        return Verdict(state, "bare", raw=text[:200], **extra)
    for value, state in (("true", CONFIRMED), ("false", REJECTED)):
        if f'"{key}": {value}' in low or f"'{key}': {value}" in low:
            return Verdict(state, "substring", raw=text[:400], **extra)
    if f'"{key}": null' in low or f"'{key}': null" in low:
        return Verdict(UNREVIEWED, "none", reason_code="insufficient_evidence",
                       raw=text[:400], **extra)
    return Verdict(UNREVIEWED, "none", reason_code="unparsable", raw=text[:400], **extra)


@dataclass(frozen=True)
class VerdictRecord:
    """同一候选的多次裁决（FR-014：不一致不得只留最后一次）。"""

    attempts: tuple[Verdict, ...]
    consistency: str
    final_state: str | None
    evidence_complete: bool

    @classmethod
    def from_attempts(cls, attempts: list[Verdict] | tuple[Verdict, ...]) -> "VerdictRecord":
        items = tuple(attempts)
        if not items:
            raise ValueError("VerdictRecord 至少需要一次尝试")
        states = {a.state for a in items}
        if len(items) == 1:
            consistency = "single"
            final_state = items[0].state
        elif len(states) == 1:
            consistency = "consistent"
            final_state = items[0].state
        else:
            consistency = "inconsistent"
            final_state = None  # 不替人决定
        return cls(
            attempts=items,
            consistency=consistency,
            final_state=final_state,
            evidence_complete=any(bool(a.quote) for a in items),
        )

    @property
    def displayable(self) -> bool:
        """报告正文只允许引用"有最终结论且证据完整"的记录。"""
        return self.final_state is not None and self.evidence_complete

    def to_dict(self) -> dict:
        return {
            "attempts": [a.to_dict() for a in self.attempts],
            "consistency": self.consistency,
            "final_state": self.final_state,
            "evidence_complete": self.evidence_complete,
        }


def tier_summary(verdicts: list[Verdict]) -> dict[str, dict]:
    """按输出档位汇总调用与输出长度（SC-005 的度量口径）。

    不依赖计费系统：用输出字符数作为长度代理，够用来比较
    "闸门档比裁决档短一个量级"这件事。
    """
    out: dict[str, dict] = {}
    for v in verdicts:
        row = out.setdefault(v.tier, {"count": 0, "chars": 0, "unreviewed": 0})
        row["count"] += 1
        row["chars"] += len(v.raw)
        row["unreviewed"] += 1 if v.state == UNREVIEWED else 0
    for row in out.values():
        row["avg_chars"] = round(row["chars"] / row["count"], 1) if row["count"] else 0.0
    return out
