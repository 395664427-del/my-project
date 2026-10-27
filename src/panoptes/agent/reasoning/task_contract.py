"""Versioned open-question contract with explicit user-defined measurement rules."""
from __future__ import annotations

import re
from typing import Any

_OPERATORS = {"gt": lambda value, threshold: value > threshold,
              "gte": lambda value, threshold: value >= threshold,
              "lt": lambda value, threshold: value < threshold,
              "lte": lambda value, threshold: value <= threshold}


def evaluate_rule(rule: dict, value: float) -> bool:
    operator = str(rule.get("operator") or "")
    if operator not in _OPERATORS:
        raise ValueError("unsupported rule operator")
    return bool(_OPERATORS[operator](float(value), float(rule["threshold_s"])))


def build_question_contract(question: str) -> dict[str, Any]:
    text = str(question or "").strip()
    if not text:
        raise ValueError("question is required")
    tags: list[str] = []
    if re.search(r"多少|数量|统计|count|how many", text, re.I):
        tags.append("T3")
    if re.search(r"什么时候|何时|第几秒|when|time", text, re.I):
        tags.append("T2")
    if re.search(r"为什么|原因|推断|故障|why|cause|infer", text, re.I):
        tags.append("T5")
    if re.search(r"总结|分析|描述|summar|analy|describe", text, re.I):
        tags.append("T8")
    rules: list[dict] = []
    match = re.search(r"停留\s*(超过|不少于|至少|达到|小于|少于)\s*(\d+(?:\.\d+)?)\s*秒", text)
    if match:
        operators = {"超过": "gt", "不少于": "gte", "至少": "gte", "达到": "gte",
                     "小于": "lt", "少于": "lt"}
        rules.append({"rule_id": "rule_dwell_1", "kind": "dwell",
                      "operator": operators[match.group(1)],
                      "threshold_s": float(match.group(2)), "source": "user"})
        if "T4" not in tags:
            tags.append("T4")
    if re.search(r"有没有|是否|是不是|was there|whether", text, re.I):
        tags.append("T6")
    return {
        "schema_version": "reasoning.question@2", "question": text[:4000],
        "question_type": tags[0] if len(tags) == 1 else "untyped",
        "evaluation_tags": list(dict.fromkeys(tags)), "rules": rules,
        "output_requirements": {"evidence": True, "coverage": True, "bilingual": True},
    }
