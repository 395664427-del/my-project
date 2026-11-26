"""勘查的对外文案（032 · T045 / 宪法 IV）。

只放**面向用户**的枚举文案：状态、拒绝原因、缺口原因、角色名。中英成对，
`label()` 缺任何一边就直接报出 key，而不是悄悄回落成英文——缺翻是回归，不是小事。
"""

from __future__ import annotations

STATUS: dict[str, tuple[str, str]] = {
    "created": ("已创建", "created"),
    "running": ("勘查中", "running"),
    "awaiting_extension": ("等待预算确认", "awaiting budget approval"),
    "verifying": ("复核中", "verifying"),
    "answered": ("已作答", "answered"),
    "failed": ("失败", "failed"),
    "terminated": ("已终止（账本不自洽）", "terminated (ledger inconsistent)"),
    "cancelled": ("已取消", "cancelled"),
}

REJECTION: dict[str, tuple[str, str]] = {
    "already_looked": ("该区间已看过", "that span was already inspected"),
    "tool_not_allowed": ("当前角色不可用该原语", "primitive not allowed for this role"),
    "span_out_of_scope": ("区间超出视频范围", "span lies outside the video"),
    "budget_exhausted": ("预算不足", "budget exhausted"),
    "extension_locked": ("预算已冻结", "budget extension is locked"),
    "premise_false": ("问题前提不成立", "the premise does not hold"),
    "invariant_violated": ("账本校验失败", "ledger invariant violated"),
}

GAP: dict[str, tuple[str, str]] = {
    "unknown": ("未看", "not watched"),
    "failed": ("取证失败", "evidence collection failed"),
}

ROLE: dict[str, tuple[str, str]] = {
    "investigator": ("勘查员", "field investigator"),
    "verifier": ("复核员", "verifier"),
    "examiner": ("细查员", "examiner"),
}


def label(table: dict[str, tuple[str, str]], key: str, lang: str = "zh") -> str:
    """取双语文案；缺翻直接暴露 key，不静默回落。"""
    pair = table.get(str(key))
    if pair is None:
        return f"missing_label:{key}"
    return pair[1] if str(lang).lower().startswith("en") else pair[0]


def status_label(status: str, lang: str = "zh") -> str:
    return label(STATUS, status, lang)


def rejection_label(code: str, lang: str = "zh") -> str:
    return label(REJECTION, code, lang)


def gap_label(kind: str, lang: str = "zh") -> str:
    return label(GAP, kind, lang)


def role_label(role_id: str, lang: str = "zh") -> str:
    return label(ROLE, role_id, lang)


def all_tables() -> dict[str, dict[str, tuple[str, str]]]:
    return {"status": STATUS, "rejection": REJECTION, "gap": GAP, "role": ROLE}


__all__ = [
    "GAP", "REJECTION", "ROLE", "STATUS",
    "all_tables", "gap_label", "label", "rejection_label", "role_label", "status_label",
]
