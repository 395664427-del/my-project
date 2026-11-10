"""成本账本（P0-6）：每一次模型/工具调用都必须可归因。

**问题**：此前 planner / revise / synthesis 的 token 完全不进账，像素工具把
`wall_ms/cpu_s` 写死 0，`run.used` 只来自观察 cost——于是"谁决定看这帧、花了多少"
答不出来，也无法与 `calls.jsonl` 对账。

**口径**：

- 每条 `CostEntry` 对应一次 invocation（含失败/迟到）；
- `role` 覆盖 make_plan / next_action / revise / vision / verifier / synthesis / merge / tool；
- `status` 与 `validity` 正交：`ok / error / timeout / late_after_cancel / unknown`；
- 未知用量写 `unknown`（`None`），**不得写 0**；
- `run.used = Σ entries`，逐笔可复算。
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Iterable

ROLES = (
    "make_plan", "next_action", "revise", "vision", "verifier",
    "synthesis", "merge", "tool",
)
STATUSES = ("ok", "error", "timeout", "late_after_cancel", "unknown")


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def new_entry(*, role: str, status: str = "ok", model: str = "",
              prompt_version: str = "", input_tokens: int | None = None,
              output_tokens: int | None = None, cached_tokens: int | None = None,
              image_count: int | None = None, wall_ms: float | None = None,
              cpu_s: float | None = None, frames: int | None = None,
              amount: float | None = None,
              provider: str = "", provider_request_id: str = "",
              error_type: str | None = None, run_id: str = "",
              parent_run_id: str = "", step_seq: int = 0,
              invocation_id: str = "") -> dict[str, Any]:
    """构造一条成本记录。未知用量用 ``None``，不要填 0。"""
    return {
        "entry_id": f"cost_{uuid.uuid4().hex[:12]}",
        "run_id": run_id,
        "parent_run_id": parent_run_id,
        "step_seq": int(step_seq),
        "invocation_id": invocation_id or f"call_{uuid.uuid4().hex[:12]}",
        "role": role if role in ROLES else "tool",
        "status": status if status in STATUSES else "unknown",
        "provider": str(provider or ""),
        "provider_request_id": str(provider_request_id or ""),
        "model": str(model or ""),
        "prompt_version": str(prompt_version or ""),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cached_tokens": cached_tokens,
        "image_count": image_count,
        "wall_ms": wall_ms,
        "cpu_s": cpu_s,
        "frames": frames,
        "amount": amount,
        "error_type": error_type,
        "at": now_iso(),
    }


def entry_from_llm(*, role: str, result: Any, model: str = "",
                   prompt_version: str = "", run_id: str = "",
                   step_seq: int = 0, wall_ms: float | None = None) -> dict[str, Any]:
    """从 `LLMResult`（或等价对象）生成记录；失败也记，且用量未知不填 0。"""
    ok = bool(getattr(result, "ok", False))
    error = str(getattr(result, "error", "") or "")
    latency = getattr(result, "latency_s", None)
    elapsed_ms = float(latency) * 1000.0 if latency is not None else wall_ms
    return new_entry(
        role=role,
        status="ok" if ok else ("timeout" if "timeout" in error.lower() else "error"),
        model=str(getattr(result, "model", "") or model or ""),
        prompt_version=prompt_version,
        input_tokens=getattr(result, "input_tokens", None),
        output_tokens=getattr(result, "output_tokens", None),
        wall_ms=elapsed_ms,
        run_id=run_id,
        step_seq=step_seq,
        error_type=error or None,
    )


def totals(entries: Iterable[dict[str, Any]]) -> dict[str, float]:
    """汇总；未知值不计入数值，但单独计数 ``unknown_entries``。"""
    out = {axis: 0.0 for axis in ("input_tokens", "output_tokens", "wall_ms", "cpu_s", "frames")}
    unknown = 0
    for entry in entries:
        if entry.get("input_tokens") is None and entry.get("output_tokens") is None:
            unknown += 1
        for axis in ("input_tokens", "output_tokens", "wall_ms", "cpu_s"):
            value = entry.get(axis)
            if value is None:
                continue
            out[axis] += float(value)
    out["unknown_entries"] = float(unknown)
    return out


def reconcile(entries: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """对账结果：条目数、token 合计、未知条目、按 role 分布。"""
    rows = list(entries)
    by_role: dict[str, int] = {}
    for entry in rows:
        role = str(entry.get("role") or "tool")
        by_role[role] = by_role.get(role, 0) + 1
    return {"entries": len(rows), **totals(rows), "by_role": by_role}


__all__ = [
    "ROLES",
    "STATUSES",
    "entry_from_llm",
    "new_entry",
    "now_iso",
    "reconcile",
    "totals",
]
