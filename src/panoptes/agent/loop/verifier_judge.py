"""复核 judge 适配器（033 T117 / FR-062）。

**复核员不是第二个勘查员**：它只收到 `verifier.build_context()` 产出的隔离上下文
（主张 + 证据 + 判据，没有推理链/历史/视频/工具），用独立提示版本回答三态。

本模块只做一件事：把"已解析的模型档案"变成 `verifier.verify_claim(judge=...)` 需要的
可调用对象，并把每次调用的用量留在 `judge.usage` 里供成本入账。

三条纪律：

1. **没有模型就返回 `None`**——调用方据此如实写"未复核"，不得伪造 supported。
2. **调用失败抛异常**：`verifier._run_judge` 会把异常落成 `undecidable`（不落 supported）。
3. **不打印、不落盘凭证**：密钥只在 `Gateway` 内存对象里，异常信息经既有脱敏链。
"""

from __future__ import annotations

from typing import Any, Callable

from ..roles import verifier


def build_judge(resolved: Any, *, lang: str = "zh", timeout_s: float = 60.0,
                max_tokens: int = 400) -> Callable[[dict[str, Any]], Any] | None:
    """从已解析的模型档案造一个复核 judge；不可用时返回 `None`（不假装）。"""
    if resolved is None or not getattr(resolved, "configured", False):
        return None
    model = str(getattr(resolved, "fast_model", "")
                or getattr(resolved, "strong_model", "") or "")
    if not model:
        return None

    from ...llm.client import LLMClient, RunConfig
    from ...llm.credentials import Gateway

    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                source=getattr(resolved, "source", "")),
        RunConfig(lang=lang, timeout_s=float(timeout_s), max_retries=0,
                  fast_model=model, strong_model=model))

    def judge(context: dict[str, Any]) -> str:
        prompt = verifier.render_prompt(context, lang=lang)
        result = client.call_text(
            [{"role": "user", "content": prompt}], model=model,
            max_tokens=int(max_tokens), timeout=float(timeout_s), temperature=0.0)
        judge.usage.append(result)  # type: ignore[attr-defined]
        if not getattr(result, "ok", False):
            raise RuntimeError(f"reviewer_call_failed:{getattr(result, 'error', '') or 'unknown'}")
        return str(getattr(result, "text", "") or "")

    judge.usage = []  # type: ignore[attr-defined]
    judge.model = model  # type: ignore[attr-defined]
    judge.prompt_version = verifier.PROMPT_VERSION  # type: ignore[attr-defined]
    return judge


def cost_entries(judge: Any) -> list[dict[str, Any]]:
    """把 judge 的每次调用转成 CostEntry（role=verifier）；未知用量留 `None`。"""
    from . import cost as cost_mod

    entries: list[dict[str, Any]] = []
    for usage in getattr(judge, "usage", None) or []:
        latency = getattr(usage, "latency_s", None)
        entries.append(cost_mod.new_entry(
            role="verifier",
            status="ok" if getattr(usage, "ok", False) else "error",
            model=str(getattr(judge, "model", "") or ""),
            prompt_version=str(getattr(judge, "prompt_version", "") or ""),
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
            image_count=0,
            wall_ms=(float(latency) * 1000.0) if latency is not None else None,
            error_type=None if getattr(usage, "ok", False) else str(
                getattr(usage, "error", "") or "reviewer_error"),
        ))
    return entries


__all__ = ["build_judge", "cost_entries"]
