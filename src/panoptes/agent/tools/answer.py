"""`answer` 原语（032 · T040）：收尾的唯一出口。

真正的闸门逻辑在 `loop/transitions.answer`（证据必填、缺口对账、`no_anomaly`
准入）。这里只做两件事：把 `answer` 动作的参数翻译成结论/局限，并保证**同一个
闸门不会被绕过**——不存在第二条"直接返回文本"的出口。
"""

from __future__ import annotations

from typing import Any

from ..loop import transitions as tr
from ..loop.state import InvestigationState


def build(state: InvestigationState, args: dict[str, Any], *,
          corrections: list[dict[str, Any]] | None = None,
          limitations_zh: list[str] | None = None,
          limitations_en: list[str] | None = None) -> dict[str, Any]:
    """由 `answer` 动作参数生成合规答案。校验失败抛 `ValueError`/`ContractError`。"""
    decision = str((args or {}).get("decision") or "finish")
    claims = list((args or {}).get("claims") or [])
    if not claims:
        # 允许只给 claim_ids，由调用方把已有结论装进来；这里不凭空造结论。
        claim_ids = list((args or {}).get("claim_ids") or [])
        claims = [f for f in state.findings if f.get("finding_id") in claim_ids]
    if decision != "finish":
        raise ValueError(f"unsupported_decision:{decision}")
    return tr.answer(state, claims=claims, corrections=corrections,
                     limitations_zh=limitations_zh, limitations_en=limitations_en,
                     decision="finish",
                     stopped_by_budget=bool((args or {}).get("requested")))


__all__ = ["build"]
