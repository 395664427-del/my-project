"""模型输出解析（宪法 Principle V 的关键落点）。

三条硬规则：

1. **结构化优先，逐级降级**：① 结构化 JSON → ② 自由文本**宽词表否定优先**解析；
2. **否定优先**：命中"事故/碰撞/追尾/接触…"且**未**命中"无事故/未发生/未见…"才判"有"；
3. **截断/空正文 = 解析失败，绝不等于"无异常"**（设计文档教训 8）：
   `max_tokens` 不足导致输出被截断时，必须返回 `parse_failed=True`。
   把截断当成"无事故"是本平台最危险的静默错误——它会制造虚假的"一切正常"。

返回类型刻意用三态：`True`（有）/ `False`（无）/ `None`（解析失败）。
调用方必须显式处理 `None`，不得用 if/else 把 `None` 混成 `False`。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

# 归一化：去掉空白与干扰符号，统一全角冒号
_WS_RE = re.compile(r"\s+")
_FENCE_RE = re.compile(r"```(?:json)?", re.IGNORECASE)

# --- 判定词表（宽词表 + 否定优先）--------------------------------------------
# 有异常（肯定）
POS_WORDS: tuple[str, ...] = (
    "有异常", "有事故", "异常", "事故", "碰撞", "追尾", "相撞", "撞上", "撞到", "撞向",
    "撞了", "接触", "贴靠", "剐蹭", "刮擦", "刮蹭", "倒地", "侧翻", "甩尾", "部件飞脱",
    "险情", "遮挡", "覆盖", "花屏",
)
# 无异常（否定）——判定优先级高于肯定词
NEG_WORDS: tuple[str, ...] = (
    "无异常", "无事故", "无碰撞", "未发生", "没有发生", "未出现", "没有出现",
    "没有碰撞", "未碰撞", "未见碰撞", "未检测到", "未见明显", "无明显", "未造成",
    "未接触", "没有接触", "未见接触", "全程正常", "一切正常", "未见异常", "正常",
)

# --- 结构化 verdict → 内部语义 ----------------------------------------------
_CONTACT_TOKENS = ("contact", "collision", "collide", "touch", "接触", "碰撞", "贴靠")
_NEAR_TOKENS = ("near_miss", "nearmiss", "near-miss", "险情", "未接触")
_NORMAL_TOKENS = ("normal", "正常", "无异常", "none")
_SUSPECT_TOKENS = ("suspected", "suspect", "uncertain", "疑似", "不确定")


@dataclass
class ParsedVerdict:
    """解析结果（三态语义见模块 docstring）。"""

    verdict: str | None = None
    """contact | near_miss | normal | suspected；解析失败为 None。"""

    is_event: bool | None = None
    """二态判定（滑窗用）：True/False/None（None = 解析失败）。"""

    dynamics: str = ""
    biography: str = ""
    entities: list[dict] = field(default_factory=list)
    confidence: float | None = None
    artifact_suspected: bool = False
    agrees_with_measurement: bool | None = None
    disagreement_note: str = ""
    reason: str = ""

    parse_failed: bool = False
    parse_note: str = ""
    structured: bool = False

    @property
    def is_contact(self) -> bool:
        return self.verdict == "contact"

    @property
    def is_suspected(self) -> bool:
        return self.verdict == "suspected"


def _normalize(text: str) -> str:
    t = _FENCE_RE.sub(" ", text or "")
    t = t.replace("：", ":").replace("【", "").replace("】", "")
    t = t.replace("*", "").replace("#", "").replace("“", "").replace("”", "")
    return _WS_RE.sub("", t)


def _extract_json_block(text: str) -> dict | None:
    """从文本中提取第一个可解析的 JSON 对象（容忍前后噪声与代码块围栏）。"""
    cleaned = _FENCE_RE.sub("\n", text or "")
    start = cleaned.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = cleaned[start : i + 1]
                    try:
                        obj = json.loads(candidate)
                    except ValueError:
                        break
                    if isinstance(obj, dict):
                        return obj
                    break
        start = cleaned.find("{", start + 1)
    return None


def _map_verdict(raw) -> str | None:
    if raw is None:
        return None
    low = str(raw).strip().lower()
    if not low:
        return None
    for tok in _SUSPECT_TOKENS:
        if tok in low:
            return "suspected"
    for tok in _CONTACT_TOKENS:
        if tok in low:
            return "contact"
    for tok in _NEAR_TOKENS:
        if tok in low:
            return "near_miss"
    for tok in _NORMAL_TOKENS:
        if tok in low:
            return "normal"
    return None


def _word_verdict(text: str) -> tuple[bool | None, str]:
    """自由文本的**否定优先**宽词表判定。

    Returns:
        (is_event, note)：is_event 为 None 表示两个词表都没命中——这是解析失败，
        **不是**"无异常"。
    """
    norm = _normalize(text)
    if not norm:
        return None, "空正文"
    neg_hit = [w for w in NEG_WORDS if w in norm]
    if neg_hit:
        return False, f"否定词命中：{neg_hit[0]}"
    pos_hit = [w for w in POS_WORDS if w in norm]
    if pos_hit:
        return True, f"肯定词命中：{pos_hit[0]}"
    return None, "既无肯定词也无否定词（宽词表未命中）"


def parse_sweep(text: str, *, truncated: bool = False) -> ParsedVerdict:
    """解析 P1 滑窗的两行输出。"""
    if truncated:
        return ParsedVerdict(
            parse_failed=True, parse_note="输出被 max_tokens 截断（按解析失败处理）"
        )
    if not (text or "").strip():
        return ParsedVerdict(parse_failed=True, parse_note="空正文")

    norm = _normalize(text)
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    dynamics = lines[0] if lines else ""

    # 明确标签优先
    if "判定:有异常" in norm or "判定:有事故" in norm:
        return ParsedVerdict(verdict="contact", is_event=True, dynamics=dynamics)
    if "判定:无异常" in norm or "判定:无事故" in norm:
        return ParsedVerdict(verdict="normal", is_event=False, dynamics=dynamics)

    is_event, note = _word_verdict(text)
    if is_event is None:
        return ParsedVerdict(
            parse_failed=True, dynamics=dynamics, parse_note=note
        )
    return ParsedVerdict(
        verdict="contact" if is_event else "normal",
        is_event=is_event,
        dynamics=dynamics,
        parse_note=note,
    )


def parse_structured(text: str, *, truncated: bool = False) -> ParsedVerdict:
    """解析 P2/P3/P4 的结构化（JSON）输出，失败时降级为自由文本解析。"""
    if truncated:
        return ParsedVerdict(
            parse_failed=True, parse_note="输出被 max_tokens 截断（按解析失败处理）"
        )
    if not (text or "").strip():
        return ParsedVerdict(parse_failed=True, parse_note="空正文")

    obj = _extract_json_block(text)
    if obj is not None:
        verdict = _map_verdict(obj.get("verdict"))
        entities = obj.get("entities") or []
        if not isinstance(entities, list):
            entities = []
        conf = obj.get("confidence")
        try:
            conf = float(conf) if conf is not None else None
        except (TypeError, ValueError):
            conf = None
        result = ParsedVerdict(
            verdict=verdict,
            dynamics=str(obj.get("dynamics") or ""),
            biography=str(obj.get("biography") or ""),
            entities=[e for e in entities if isinstance(e, dict)],
            confidence=conf,
            artifact_suspected=bool(obj.get("artifact_suspected") or False),
            reason=str(obj.get("reason") or ""),
            disagreement_note=str(obj.get("disagreement_note") or ""),
            structured=True,
        )
        if result.verdict is None:
            result.parse_failed = True
            result.parse_note = "JSON 可解析但 verdict 字段无法识别"
        return result

    # 降级：自由文本宽词表否定优先
    is_event, note = _word_verdict(text)
    if is_event is None:
        return ParsedVerdict(
            parse_failed=True, parse_note=f"JSON 解析失败且宽词表未命中（{note}）"
        )
    return ParsedVerdict(
        verdict="contact" if is_event else "normal",
        is_event=is_event,
        dynamics=text.strip()[:200],
        parse_note=f"JSON 解析失败，降级自由文本：{note}",
        structured=False,
    )


def is_parse_failure(verdict: ParsedVerdict) -> bool:
    """显式辅助：调用方应据此走"解析失败"分支，而不是"无异常"分支。"""
    return verdict.parse_failed or (verdict.verdict is None and verdict.is_event is None)
