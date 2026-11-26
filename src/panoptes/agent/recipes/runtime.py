"""Recipe DAG 执行器（011 FR-009–016/083/084）。

执行器的边界：

- **只执行已注册的 handler**；`use` 找不到 handler 时该步骤失败，按 `on_failure`
  处理，绝不“猜一个相似能力”继续跑。
- **预算与超时是硬边界**：调用/token/帧/墙钟任一超限即停止或按声明降级；
  超限事实写进返回的 `degradations`，调用方必须展示。
- **重规划不静默**：改变范围的步骤返回 `replan` 时，运行停在该检查点并带 diff，
  由上层重新请求用户确认（FR-084）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable

from ...platform.db import Database, now_iso
from ...platform.security import gen_id
from ..harness.budget import BudgetExceeded, HarnessBudget
from .schema import FailurePolicy, RecipeSpec, RecipeStep, topological_order


class RecipeBudgetExceeded(RuntimeError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


class RecipeStepFailed(RuntimeError):
    def __init__(self, code: str, detail: str = "", *, retryable: bool = False) -> None:
        self.code = code
        self.detail = detail
        self.retryable = retryable
        super().__init__(detail or code)


@dataclass
class RecipeBudget:
    max_cost_usd: float
    max_wall_s: float
    max_frames: int
    max_calls: int
    calls: int = 0
    cost_usd: float = 0.0
    frames: int = 0
    started_at: float = field(default_factory=time.monotonic)
    harness: HarnessBudget | None = None

    def elapsed_s(self) -> float:
        return time.monotonic() - self.started_at

    def spend(self, *, calls: int = 0, cost_usd: float = 0.0, frames: int = 0,
              input_tokens: int = 0, output_tokens: int = 0,
              model_calls: int = 0) -> None:
        if self.elapsed_s() > self.max_wall_s:
            raise RecipeBudgetExceeded("timeout", f"wall clock exceeded {self.max_wall_s:.0f}s")
        if self.harness is not None:
            try:
                for _ in range(max(0, int(calls))):
                    self.harness.before_tool()
                for _ in range(max(0, int(model_calls))):
                    self.harness.observe_model(
                        input_tokens if model_calls == 1 else 0,
                        output_tokens if model_calls == 1 else 0, available=True)
            except BudgetExceeded as exc:
                raise RecipeBudgetExceeded("calls" if exc.code == "tool_calls" else exc.code,
                                           exc.args[0] if exc.args else exc.code) from exc
        self.calls += max(0, int(calls))
        self.cost_usd += max(0.0, float(cost_usd))
        self.frames += max(0, int(frames))
        if self.calls > self.max_calls:
            raise RecipeBudgetExceeded("calls", f"call limit {self.max_calls} reached")
        if self.cost_usd > self.max_cost_usd:
            raise RecipeBudgetExceeded("cost", f"cost limit ${self.max_cost_usd:.2f} reached")
        if self.frames > self.max_frames:
            raise RecipeBudgetExceeded("frames", f"frame limit {self.max_frames} reached")

    def snapshot(self) -> dict:
        return {
            "calls": self.calls, "cost_usd": round(self.cost_usd, 4),
            "frames": self.frames, "elapsed_s": round(self.elapsed_s(), 3),
            "limits": {
                "max_calls": self.max_calls, "max_cost_usd": self.max_cost_usd,
                "max_frames": self.max_frames, "max_wall_s": self.max_wall_s,
            },
            "harness": self.harness.snapshot() if self.harness is not None else None,
        }


Handler = Callable[[RecipeStep, dict, dict], dict]


def _truthy(condition: str, context: dict, results: dict) -> bool:
    """极小的条件语言：只支持已声明的键，不 eval 用户输入。"""
    key = str(condition or "").strip()
    if not key:
        return True
    if key in ("true", "always"):
        return True
    if key in ("false", "never"):
        return False
    if key == "has_candidates":
        return bool((results.get("detect") or {}).get("candidates"))
    if key == "multi_video":
        return len(context.get("video_ids") or []) > 1
    if key == "has_video":
        return bool(context.get("video_ids"))
    return bool(context.get(key))


def _failure_for(step: RecipeStep, recipe: RecipeSpec) -> FailurePolicy:
    if step.on_failure:
        return step.on_failure
    if step.id in recipe.on_failure:
        return recipe.on_failure[step.id]
    return FailurePolicy(action="stop")


def _record_step(steps: list[dict], step: RecipeStep, *, status: str, started: float,
                 output: dict | None = None, error: str = "", degraded: bool = False,
                 attempt: int = 1, observation_ids: list[str] | None = None) -> dict:
    row = {
        "step_id": step.id,
        "use": step.use,
        "status": status,
        "latency_ms": round((time.monotonic() - started) * 1000, 1),
        "output_summary": _summarize(output or {}),
        "error_code": error,
        "degraded": degraded,
        "attempt": attempt,
        "observation_ids": observation_ids or [],
        "started_at": now_iso(),
    }
    steps.append(row)
    return row


def _summarize(output: dict) -> str:
    for key in ("summary", "status", "reason", "error"):
        if output.get(key):
            return str(output[key])[:240]
    if "candidates" in output:
        return f"{len(output.get('candidates') or [])} candidates"
    if "observations" in output:
        return f"{len(output.get('observations') or [])} observations"
    return ",".join(sorted(output))[:200]


def execute(recipe: RecipeSpec, context: dict, *, handlers: dict[str, Handler],
            emit: Callable[[str, dict], None] | None = None,
            run_id: str = "", max_replans: int = 1) -> dict:
    """同步执行一个 Recipe；返回可落库的 run 记录。"""
    run_id = run_id or gen_id("run_")
    budget = RecipeBudget(
        max_cost_usd=recipe.budgets.max_cost_usd,
        max_wall_s=recipe.budgets.max_wall_s,
        max_frames=recipe.budgets.max_frames,
        max_calls=recipe.budgets.max_calls,
        harness=HarnessBudget(
            max_tool_calls=int(recipe.budgets.max_calls),
            timeout_s=float(recipe.budgets.max_wall_s),
        ),
    )
    started_at = now_iso()
    steps: list[dict] = []
    results: dict[str, dict] = {}
    degradations: list[dict] = []
    status = "succeeded"
    failure_reason = ""
    replan: dict = {}
    checkpoints: list[str] = []
    checkpoint_set = set(recipe.checkpoints) | {
        f"after:{step.id}" for step in recipe.steps if step.checkpoint
    }

    def notify(kind: str, payload: dict) -> None:
        if emit is None:
            return
        try:
            emit(kind, {"run_id": run_id, "recipe_id": recipe.recipe_id, **payload})
        except Exception:
            # 事件总线故障不得让 Recipe 结果失真；降级事实记录在 run 记录里。
            degradations.append({
                "code": "event_bus_failed", "step": payload.get("step_id", ""),
                "reason": "SSE publish failed", "impact": "UI may not see this step live",
            })

    for step in topological_order(recipe):
        if status in ("failed", "awaiting_confirmation", "replanned"):
            _record_step(steps, step, status="skipped", started=time.monotonic(),
                         error="upstream_stopped")
            continue
        if not _truthy(step.when, context, results):
            _record_step(steps, step, status="skipped", started=time.monotonic(),
                         error="condition_false")
            continue
        handler = handlers.get(step.use)
        started = time.monotonic()
        notify("step.started", {"step_id": step.id, "use": step.use})
        if handler is None:
            _record_step(steps, step, status="failed", started=started,
                         error="handler_unavailable")
            failure = _failure_for(step, recipe)
            degradations.append({
                "code": "handler_unavailable", "step": step.id,
                "reason": f"no handler registered for {step.use}",
                "impact": failure.action,
            })
            if failure.action in ("degrade", "retry"):
                status = "degraded"
                continue
            status = "failed"
            failure_reason = f"handler_unavailable:{step.use}"
            break
        policy = _failure_for(step, recipe)
        attempt = 0
        while True:
            attempt += 1
            try:
                output = handler(step, context, results) or {}
                budget.spend(
                    calls=int(output.get("calls") or 0),
                    cost_usd=float(output.get("cost_usd") or 0.0),
                    frames=int(output.get("frames") or 0),
                    input_tokens=int(output.get("input_tokens") or 0),
                    output_tokens=int(output.get("output_tokens") or 0),
                    model_calls=int(output.get("model_calls") or 0),
                )
                results[step.id] = output
                degraded = bool(output.get("degraded"))
                _record_step(steps, step, status="degraded" if degraded else "succeeded",
                             started=started, output=output, degraded=degraded,
                             attempt=attempt, observation_ids=output.get("observation_ids") or [])
                if degraded:
                    degradations.append({
                        "code": output.get("degraded_reason") or "step_degraded",
                        "step": step.id,
                        "reason": output.get("degraded_detail") or "step reported degradation",
                        "impact": output.get("degraded_impact") or "partial result",
                    })
                    status = "degraded"
                notify("step.finished", {
                    "step_id": step.id, "status": "degraded" if degraded else "succeeded",
                    "summary": _summarize(output),
                })
                if step.id in {c.split(":", 1)[1] for c in checkpoint_set if c.startswith("after:")}:
                    checkpoints.append(f"after:{step.id}")
                    notify("step.checkpoint", {"step_id": step.id})
                if output.get("replan"):
                    replan = dict(output["replan"])
                    status = "replanned" if max_replans > 0 else "failed"
                    failure_reason = "replan_requested"
                    notify("run.replanned", {"step_id": step.id, "diff": replan})
                break
            except RecipeBudgetExceeded as exc:
                _record_step(steps, step, status="failed", started=started,
                             error=exc.code, attempt=attempt)
                degradations.append({
                    "code": "budget_exceeded", "step": step.id, "reason": exc.detail,
                    "impact": "run stopped at budget boundary",
                })
                status = "degraded"
                failure_reason = exc.code
                notify("run.degraded", {"step_id": step.id, "reason": exc.code})
                break
            except RecipeStepFailed as exc:
                if exc.retryable and attempt <= int(policy.max_retries or 0):
                    continue
                _record_step(steps, step, status="failed", started=started,
                             error=exc.code, attempt=attempt)
                if policy.action in ("retry", "degrade"):
                    degradations.append({
                        "code": exc.code, "step": step.id, "reason": exc.detail,
                        "impact": "degraded to declared fallback",
                    })
                    status = "degraded"
                    if policy.fallback and policy.fallback in handlers:
                        try:
                            fallback_out = handlers[policy.fallback](step, context, results) or {}
                            results[step.id] = fallback_out
                        except Exception:
                            pass
                    break
                if policy.action == "ask_user":
                    status = "awaiting_confirmation"
                    failure_reason = exc.code
                    notify("run.awaiting_confirmation", {"step_id": step.id, "reason": exc.code})
                    break
                if policy.action == "replan":
                    replan = {"step": step.id, "reason": exc.code, "action": "replan"}
                    status = "replanned" if max_replans > 0 else "failed"
                    failure_reason = exc.code
                    break
                status = "failed"
                failure_reason = exc.code
                notify("run.failed", {"step_id": step.id, "reason": exc.code})
                break
            except Exception as exc:  # noqa: BLE001 - handler 自身异常必须被记录
                if attempt <= int(policy.max_retries or 0):
                    continue
                _record_step(steps, step, status="failed", started=started,
                             error=type(exc).__name__, attempt=attempt)
                degradations.append({
                    "code": "step_exception", "step": step.id,
                    "reason": str(exc)[:240], "impact": policy.action,
                })
                if policy.action in ("degrade", "retry"):
                    status = "degraded"
                    break
                status = "failed"
                failure_reason = type(exc).__name__
                break
        if status in ("failed", "awaiting_confirmation", "replanned"):
            break

    if status == "succeeded" and degradations:
        status = "degraded"
    return {
        "run_id": run_id,
        "recipe_id": recipe.recipe_id,
        "recipe_version": recipe.version,
        "pack_id": recipe.pack_id,
        "status": status,
        "steps": steps,
        "checkpoints": checkpoints,
        "degradations": degradations,
        "failure_reason": failure_reason,
        "replan": replan,
        "budget": budget.snapshot(),
        "versions": {
            "recipe": f"{recipe.recipe_id}@{recipe.version}",
            "pack": recipe.pack_id,
        },
        "started_at": started_at,
        "ended_at": now_iso(),
    }


def persist(db: Database, run: dict, *, tenant_id: str, user_id: str,
            task_id: str = "", conversation_id: str = "") -> dict:
    """把 Recipe run 写入 `recipe_runs` / `recipe_steps`（只存摘要）。"""
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO recipe_runs (run_id, tenant_id, user_id, task_id, conversation_id,"
            " recipe_id, recipe_version, pack_id, status, failure_reason, budget_json,"
            " degradations_json, versions_json, started_at, ended_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                run["run_id"], tenant_id, user_id, task_id, conversation_id,
                run["recipe_id"], run["recipe_version"], run["pack_id"], run["status"],
                run.get("failure_reason", ""),
                _dumps(run.get("budget") or {}),
                _dumps(run.get("degradations") or []),
                _dumps(run.get("versions") or {}),
                run.get("started_at", ""), run.get("ended_at", ""),
            ),
        )
        for index, step in enumerate(run.get("steps") or []):
            cur.execute(
                "INSERT INTO recipe_steps (run_id, seq, step_id, use_id, status, latency_ms,"
                " observation_ids_json, error_code, degraded, attempt, output_summary)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run["run_id"], index, step["step_id"], step["use"], step["status"],
                    float(step.get("latency_ms") or 0.0),
                    _dumps(step.get("observation_ids") or []),
                    step.get("error_code", ""), 1 if step.get("degraded") else 0,
                    int(step.get("attempt") or 1), step.get("output_summary", ""),
                ),
            )
    return run


def _dumps(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, default=str)
