"""把证据解读成结构化结论的模型适配器（012 research D9）。

模型在这里只做一件事：**在给定观察里找答案**，并按固定 JSON 返回。它不能新增
证据、不能引用未提供的帧、不能在覆盖不足时否定预设——这些约束同时写在提示词与
后处理里（提示词不是唯一防线）。

没有配置模型时返回 `NullInterpreter`，上层降级为“只列观察、不下结论”。
"""

from __future__ import annotations

import json
import re

from ...config import RunConfig
from ...llm.client import LLMClient
from ...llm.credentials import Gateway
from .ports import Interpretation, NullInterpreter

PROMPT_VERSION = "reasoning.interpret@1"
_JSON_RE = re.compile(r"\{.*\}", re.S)

_SYSTEM = """You answer questions about video evidence inside Video Arts.
Return ONE JSON object and nothing else:
{
  "answer_zh": "concise Simplified Chinese answer",
  "answer_en": "concise English answer",
  "time_s": 12.3 or null,
  "time_error_s": 0.5 or null,
  "count_value": 4 or null,
  "count_range": [3, 5] or null,
  "count_unit_zh": "辆",
  "count_unit_en": "vehicles",
  "chain": [{"t_s": 1.0, "label_zh": "...", "label_en": "...", "kind": "observed|inferred"}],
  "premise_status": "holds|refuted|unknown",
  "refutation_zh": "",
  "refutation_en": "",
  "insufficient_reason_zh": "",
  "insufficient_reason_en": "",
  "confidence": 0.0-1.0
}
Rules:
- Use ONLY the observations provided. Never invent frames, times or objects.
- Do not identify people or plates; do not determine fault or responsibility.
- If the observations do not answer the question, set answer to a short "cannot
  determine" statement, fill insufficient_reason_*, and lower confidence.
- Do NOT describe or judge coverage in answer_*. Coverage is declared separately
  by the system. If the visible frames cannot answer, say "cannot determine from
  the visible frames"; do not claim coverage is insufficient or the video was
  unwatched.
- premise_status may be "refuted" ONLY when coverage.sufficient is true and the
  observations show the presupposed object/event is absent. Otherwise "unknown".
- A chain node is "observed" only if an observation directly describes it; causal
  links ("triggers") require a measurement or two independent observations.
- Keep answers under 400 characters each."""


def _parse(text: str) -> dict | None:
    match = _JSON_RE.search(str(text or ""))
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _clamp(value, default: float = 0.0) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return default


def _float_or_none(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _count_range(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    left, right = _int_or_none(value[0]), _int_or_none(value[1])
    if left is None or right is None:
        return None
    return [min(left, right), max(left, right)]


def _chain(value) -> list[dict]:
    out: list[dict] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        label_zh = str(item.get("label_zh") or item.get("label_en") or "").strip()
        label_en = str(item.get("label_en") or label_zh).strip()
        if not label_zh:
            continue
        kind = "observed" if str(item.get("kind")) == "observed" else "inferred"
        out.append({
            "t_s": _float_or_none(item.get("t_s")),
            "label_zh": label_zh[:200],
            "label_en": label_en[:200],
            "kind": kind,
        })
    return sorted(out, key=lambda node: node["t_s"] if node["t_s"] is not None else 1e9)


class LLMInterpreter:
    """基于 OpenAI 兼容文本网关的结构化解读。"""

    def __init__(self, *, resolved, model: str = "", lang: str = "zh",
                 timeout_s: float = 45.0) -> None:
        self.model = str(model or getattr(resolved, "fast_model", "") or
                         getattr(resolved, "strong_model", "") or "")
        self.lang = lang
        self.timeout_s = timeout_s
        self.client = LLMClient(
            Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                    source=resolved.source),
            RunConfig(lang=lang, timeout_s=timeout_s, max_retries=0,
                      fast_model=self.model, strong_model=self.model),
        )

    def _user_prompt(self, question: str, question_type: str,
                     observations: list[dict], coverage: dict) -> str:
        lines = [f"Question: {question}", f"Question type: {question_type}",
                 "Coverage (authoritative): " + json.dumps(
                     {
                         "sufficient": coverage.get("sufficient"),
                         "scanned_ranges": coverage.get("scanned_ranges"),
                         "unscanned_ranges": coverage.get("unscanned_ranges"),
                         "sampling": coverage.get("sampling"),
                         "index_version": coverage.get("index_version"),
                     }, ensure_ascii=False)[:2000],
                 "Observations (each is citable evidence):"]
        for index, obs in enumerate(observations[:48], 1):
            summary = obs.get("summary") or {}
            lines.append(json.dumps({
                "n": index,
                "t_start": obs.get("t_start"),
                "t_end": obs.get("t_end"),
                "capability": obs.get("capability_id"),
                "text_zh": str(summary.get("zh") or "")[:800],
                "text_en": str(summary.get("en") or "")[:800],
            }, ensure_ascii=False))
        return "\n".join(lines)

    def interpret(self, *, question: str, question_type: str,
                  observations: list[dict], coverage: dict,
                  lang: str = "zh") -> Interpretation:
        if not self.model:
            return Interpretation(ok=False, error="model_not_configured")
        result = self.client.call_text(
            [{"role": "system", "content": _SYSTEM},
             {"role": "user", "content": self._user_prompt(
                 question, question_type, observations, coverage)}],
            model=self.model, max_tokens=900, timeout=self.timeout_s, temperature=0.0,
        )
        if not result.ok:
            error = "timeout" if "timeout" in str(result.error or "").lower() else "model_error"
            return Interpretation(ok=False, error=error,
                                  input_tokens=int(result.input_tokens or 0),
                                  output_tokens=int(result.output_tokens or 0))
        data = _parse(result.text or "")
        if not data:
            return Interpretation(ok=False, error="parse_error",
                                  input_tokens=int(result.input_tokens or 0),
                                  output_tokens=int(result.output_tokens or 0))
        premise = str(data.get("premise_status") or "unknown").lower()
        if premise not in ("holds", "refuted", "unknown"):
            premise = "unknown"
        # 后处理防线：覆盖不足时，“否定”一律降为 unknown。
        if premise == "refuted" and not bool(coverage.get("sufficient")):
            premise = "unknown"
        answer_zh = str(data.get("answer_zh") or "").strip()
        answer_en = str(data.get("answer_en") or "").strip()
        return Interpretation(
            ok=True,
            answer_zh=answer_zh[:800],
            answer_en=answer_en[:800],
            time_s=_float_or_none(data.get("time_s")),
            time_error_s=_float_or_none(data.get("time_error_s")),
            count_value=_int_or_none(data.get("count_value")),
            count_range=_count_range(data.get("count_range")),
            count_unit_zh=str(data.get("count_unit_zh") or "")[:40],
            count_unit_en=str(data.get("count_unit_en") or "")[:40],
            chain=_chain(data.get("chain")),
            premise_status=premise,
            refutation_zh=str(data.get("refutation_zh") or "")[:600],
            refutation_en=str(data.get("refutation_en") or "")[:600],
            insufficient_reason_zh=str(data.get("insufficient_reason_zh") or "")[:400],
            insufficient_reason_en=str(data.get("insufficient_reason_en") or "")[:400],
            confidence=_clamp(data.get("confidence")),
            input_tokens=int(result.input_tokens or 0),
            output_tokens=int(result.output_tokens or 0),
        )


def build_interpreter(resolved, *, lang: str = "zh", timeout_s: float = 45.0):
    """工厂：未配置模型时返回 NullInterpreter，而不是伪造一个空解读。"""
    if resolved is None:
        return NullInterpreter()
    if not (getattr(resolved, "configured", False)
            and getattr(resolved, "base_url", "") and getattr(resolved, "api_key", "")):
        return NullInterpreter()
    return LLMInterpreter(resolved=resolved, lang=lang, timeout_s=timeout_s)
