"""原语注册表（032 · T039）。

**一处声明、三处消费**：角色子集（`roles/catalog`）、执行分发（`loop/execute`）、
能力目录（`capabilities/registry`）都从这张表读，避免"声明了但跑不了"或反过来。
"""

from __future__ import annotations

from typing import Any

from . import PRIMITIVES

#: 每个原语当前的真实接线状态。`ready` 表示有实现；`degraded` 表示能跑但依赖
#: 外部条件（索引/模型）；`missing` 表示尚未接线，调用会如实返回 unavailable。
STATUS: dict[str, str] = {
    "catalog": "degraded",      # 依赖分段索引
    "skim": "degraded",         # 依赖检索索引
    "scan": "ready",
    "focus": "ready",
    "track": "missing",
    "measure": "missing",       # 等两套测量实现收敛
    "read_text": "missing",     # 需要视觉档案
    "search_speech": "missing", # 无音频管线
    "revisit": "ready",         # 复用 scan
    "ascend": "ready",          # 纯记账，不产生证据
    "review": "missing",        # 需要模型
    "answer": "ready",
}

#: 未接线原语的**具体原因**（双语）。缺能力时必须说得出来（宪法 IX 的精神）。
MISSING_REASON: dict[str, tuple[str, str]] = {
    "track": ("跨镜头实体跟踪尚未接入", "cross-shot entity tracking is not wired"),
    "measure": ("测量端口尚无唯一实现（仓库现有两套，需先收敛）",
                "no single measurement implementation yet (two exist in the repo)"),
    "read_text": ("OCR 尚未接入勘查循环（需要视觉档案）",
                  "OCR is not wired into the loop (needs a vision profile)"),
    "search_speech": ("本版本没有音频管线", "no audio pipeline in this version"),
    "review": ("复核员角色尚未接入模型", "the verifier role is not wired to a model"),
}


def is_registered(op: str) -> bool:
    return str(op) in PRIMITIVES


def is_ready(op: str) -> bool:
    return STATUS.get(str(op)) == "ready"


def describe(lang: str = "zh") -> list[dict[str, Any]]:
    """能力目录可消费的清单。health 不撒谎：missing 就是 missing。"""
    zh = lang != "en"
    out: list[dict[str, Any]] = []
    for op in PRIMITIVES:
        status = STATUS.get(op, "missing")
        reason_zh, reason_en = MISSING_REASON.get(op, ("", ""))
        out.append({
            "op": op,
            "status": status,
            "ready": status == "ready",
            "note": (reason_zh if zh else reason_en) if status == "missing" else "",
        })
    return out


__all__ = ["MISSING_REASON", "STATUS", "describe", "is_ready", "is_registered"]
