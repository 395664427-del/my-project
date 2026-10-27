"""Final publication gate for evidence status, negation and inference labels."""
from __future__ import annotations

from copy import deepcopy


def apply_answer_gate(answer: dict, *, evidence_sufficient: bool,
                      negation_eligible: bool) -> dict:
    gated = deepcopy(answer)
    interpretation = dict(gated.get("interpretation") or {})
    if not evidence_sufficient:
        gated["evidence_status"] = "insufficient"
    else:
        gated["evidence_status"] = "sufficient"
    if interpretation.get("premise_status") == "refuted" and not (
            evidence_sufficient and negation_eligible):
        interpretation["premise_status"] = "unknown"
        interpretation["refutation"] = {"zh": "", "en": ""}
        text = dict(gated.get("text") or {})
        text["zh"] = "无法确定：当前细看覆盖不足，不能据此否定视频中的内容。"
        text["en"] = "Cannot determine: fine-grained coverage is insufficient to refute this content."
        gated["text"] = text
        gated["evidence_status"] = "insufficient"
        limits = list(gated.get("limitations") or [])
        if "negation_coverage_insufficient" not in limits:
            limits.append("negation_coverage_insufficient")
        gated["limitations"] = limits
    statements = []
    for statement in gated.get("statements") or []:
        item = dict(statement)
        if item.get("mode") == "inferred":
            item["review_status"] = "pending"
        elif item.get("mode") == "observed" and not item.get("citation_ids"):
            item["mode"] = "inferred"
            item["review_status"] = "pending"
        statements.append(item)
    if statements:
        gated["statements"] = statements
    gated["interpretation"] = interpretation
    return gated
