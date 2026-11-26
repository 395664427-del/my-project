"""运行上界与成本归属（FR-010/027/047）。

预算在这里只做**执行期止损**，不替代 `BudgetLedger` 的按分钟视频口径：
- 对话：主题是墙钟与工具调用次数；
- Opsis 阶段决策：调用前用 `can_afford` 看 `BudgetLedger` 剩余额度，调用后再
  `ledger.record_call(...)` 记账，避免"agent 调用不计入预算"的暗账。

`usage_available` 是诚实字段：SDK 没有返回用量时保持 False，**不把 0 当成真实用量**。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field


class BudgetExceeded(RuntimeError):
    """运行上界触发；调用方必须回退或终止，不得静默超支。"""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(detail or code)


@dataclass
class HarnessBudget:
    #: 2026-11-20 默认上限翻倍（6→12 / 12→24 / 40→80），与 effort 表翻倍一致；
    #: 视频调查轮实际由 EffortProfile 投影覆盖这些默认值。
    max_iterations: int = 12
    max_tool_calls: int = 24
    max_input_tokens: int = 0
    max_output_tokens: int = 0
    timeout_s: float = 80.0

    iterations: int = 0
    tool_calls: int = 0
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    usage_available: bool = False
    started_at: float = field(default_factory=time.monotonic)

    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_at

    def remaining_s(self) -> float:
        if self.timeout_s <= 0:
            return float("inf")
        return max(0.0, self.timeout_s - self.elapsed_s())

    def check_deadline(self) -> None:
        if self.timeout_s > 0 and self.elapsed_s() >= self.timeout_s:
            raise BudgetExceeded("timeout", f"wall clock exceeded {self.timeout_s:.0f}s")

    def begin_iteration(self) -> None:
        self.check_deadline()
        self.iterations += 1
        if self.max_iterations > 0 and self.iterations > self.max_iterations:
            raise BudgetExceeded(
                "iterations", f"iteration limit {self.max_iterations} reached")

    def before_tool(self) -> None:
        self.check_deadline()
        self.tool_calls += 1
        if self.max_tool_calls > 0 and self.tool_calls > self.max_tool_calls:
            raise BudgetExceeded(
                "tool_calls", f"tool-call limit {self.max_tool_calls} reached")

    def observe_model(self, input_tokens: int = 0, output_tokens: int = 0,
                      *, available: bool = True) -> None:
        self.model_calls += 1
        if available:
            self.usage_available = True
            self.input_tokens += max(0, int(input_tokens or 0))
            self.output_tokens += max(0, int(output_tokens or 0))
            if self.max_input_tokens > 0 and self.input_tokens > self.max_input_tokens:
                raise BudgetExceeded(
                    "input_tokens",
                    f"input-token limit {self.max_input_tokens} reached")
            if self.max_output_tokens > 0 and self.output_tokens > self.max_output_tokens:
                raise BudgetExceeded(
                    "output_tokens",
                    f"output-token limit {self.max_output_tokens} reached")

    def can_afford(self, calls: int = 1, tokens: int = 0) -> bool:
        if bool(getattr(self, "_tool_budget_exhausted", False)):
            return False
        need = max(1, int(calls or 1))
        if self.max_tool_calls > 0 and (self.tool_calls + need) > self.max_tool_calls:
            return False
        if self.max_iterations > 0 and self.iterations >= self.max_iterations:
            return False
        if self.max_input_tokens and self.input_tokens + tokens > self.max_input_tokens:
            return False
        return not (self.timeout_s > 0 and self.elapsed_s() >= self.timeout_s)

    def snapshot(self) -> dict:
        return {
            "iterations": self.iterations,
            "tool_calls": self.tool_calls,
            "model_calls": self.model_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "usage_available": self.usage_available,
            "elapsed_s": round(self.elapsed_s(), 3),
            "max_iterations": self.max_iterations,
            "max_tool_calls": self.max_tool_calls,
            "max_input_tokens": self.max_input_tokens,
            "timeout_s": self.timeout_s,
        }
