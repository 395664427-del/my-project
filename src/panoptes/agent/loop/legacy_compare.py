"""旧记录对比（只服务 offline 脚本，不参与路由）。

v3 之后没有档位，`classify_mismatch` 只用来把**历史 trace 的旧标签**与当前
`legacy_label` 的差异归类（`scripts/dispatch_compare.py`）。它不在执行路径上，
也不得被 core/agent_runtime 导入——`scripts/check_no_ladder.py` 不扫描本文件，
但 `loop/__init__` 不要把这里的东西再导出成运行时 API。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 避免 dispatch ↔ legacy_compare 循环导入
    from .dispatch import TurnContext

MISMATCH_CATEGORIES: tuple[str, ...] = (
    "explicit_selector_priority",
    "deep_priority",
    "clarify_gate",
    "metadata_question",
    "general_question",
    "report_or_task",
    "open_exploration_downgrade",
    "intent_branch",
    "capability_gap_downgrade",
    "unclassified",
)


def classify_mismatch(plan_label: str, oracle_label: str, context: TurnContext) -> str:
    """旧记录对比：把两个**标签**的差异归入类别；一致返回空串。"""
    plan = str(plan_label or "").upper()
    oracle = str(oracle_label or "").upper()
    if plan == oracle:
        return ""
    if context.requested and (plan == context.requested or oracle == context.requested):
        return "explicit_selector_priority"
    if context.reasoning == "deep" or context.force_deep:
        return "deep_priority"
    if {plan, oracle} == {"A2", "A3"} and context.observe_agent:
        return "open_exploration_downgrade"
    if (plan in ("A3", "A4") and oracle == "A2"
            and context.has_index is False and context.question_type == "T2"):
        return "capability_gap_downgrade"
    if plan == "A0" or oracle == "A0":
        return "clarify_gate"
    if plan == "A4" or oracle == "A4":
        return "report_or_task"
    return "unclassified"


__all__ = ["MISMATCH_CATEGORIES", "classify_mismatch"]
