"""执行期策略：角色 × 工具 × 租户/用户（FR-044/052）。

提示词不是安全边界。每次工具调用都必须经过这里：
1. 角色必须已注册；
2. 工具必须已声明且在角色的 `ROLE_TOOLS` 内；
3. 请求必须带 `tenant_id + user_id`；
4. `write=True` 的工具一律拒绝——写操作只能由用户确认后走平台既有接口。

拒绝不是异常穿透到 HTTP 500：包装器返回结构化错误给模型，同时回调审计/运行记录。
这样模型能如实告诉用户"这个动作需要确认"，而不是把整个对话打挂。
"""

from __future__ import annotations

import functools
import json
import time
from dataclasses import dataclass
from typing import Any, Callable

from ...llm.credentials import redact
from .budget import BudgetExceeded, HarnessBudget
from .registry import REGISTRY, RoleRegistry, ToolNotAllowed, UnknownRole, UnknownTool
from .specs import ToolSpec


class PolicyDenied(PermissionError):
    """调用被策略拒绝；`code` 是稳定的机器可读原因。"""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        super().__init__(detail or code)


@dataclass(frozen=True)
class PolicyContext:
    """一次运行的最小身份上下文。"""

    tenant_id: str
    user_id: str
    request_id: str = ""
    task_id: str = ""
    conversation_id: str = ""
    language: str = "zh"

    def validate(self) -> None:
        if not str(self.tenant_id or "").strip() or not str(self.user_id or "").strip():
            raise PolicyDenied("missing_scope", "tenant_id and user_id are required")


def _summary(payload: Any, name: str) -> str:
    if isinstance(payload, str):
        try:
            data = json.loads(payload)
        except (TypeError, ValueError):
            return payload[:200]
    elif isinstance(payload, dict):
        data = payload
    else:
        return str(payload)[:200]
    if not isinstance(data, dict):
        return str(data)[:200]
    if data.get("error"):
        return f"{data['error']}: {str(data.get('hint') or data.get('detail') or '')[:120]}"
    # P2 工具（spec 027）：摘要要能看出检测/测量/OCR 到底给了什么。
    if isinstance(data.get("counts"), dict) and data.get("method"):
        return f"{sum(int(v) for v in data['counts'].values())} objects"
    if data.get("gap_px") is not None:
        return f"gap {data['gap_px']}px @ {data.get('t')}s"
    if data.get("ocr_text") or data.get("method") == "vision_ocr_vqa":
        return "ocr text"
    # 取证工具（spec 024）：摘要里带"看了哪一段"，运行记录与界面才可核对。
    window = data.get("window")
    if (isinstance(window, list) and len(window) == 2
            and data.get("tool") and data.get("frames") is not None):
        try:
            return (f"{data['tool']} {float(window[0]):.1f}-{float(window[1]):.1f}s "
                    f"{int(data['frames'])} frames")
        except (TypeError, ValueError):
            pass
    for key in ("events", "videos", "tasks", "packs", "decisions", "candidates",
                "hits", "measurements"):
        if key in data and isinstance(data[key], list):
            return f"{len(data[key])} {key}"
    if "report" in data:
        return f"{len(str(data.get('report') or ''))} chars"
    if "status" in data:
        return f"{data.get('status')} {data.get('stage', '')}".strip()
    if "service" in data:
        return str(data.get("service"))[:120]
    return name


class ToolPolicy:
    """把注册表检查 + 执行记录包成一个工具包装器。"""

    def __init__(self, registry: RoleRegistry | None = None,
                 on_denied: Callable[[dict], None] | None = None,
                 budget: HarnessBudget | None = None) -> None:
        self.registry = registry or REGISTRY
        self.on_denied = on_denied
        # 预算必须在**每次工具执行前**扣减：只在收尾时看 `tool_calls` 等于事后记账，
        # 第 N+1 次调用已经发生了，费用也已经付了。
        self.budget = budget

    def check(self, role: str, name: str, ctx: PolicyContext) -> ToolSpec:
        ctx.validate()
        try:
            spec = self.registry.require(role, name)
        except UnknownRole:
            raise PolicyDenied("unknown_role", f"role {role!r} is not registered") from None
        except UnknownTool:
            raise PolicyDenied("unknown_tool", f"tool {name!r} is not declared") from None
        except ToolNotAllowed:
            raise PolicyDenied("tool_not_allowed",
                               f"role {role!r} may not call {name!r}") from None
        if spec.write and not getattr(spec, "self_gated", False):
            # FR-116：确认按工具，而不是按档位。`self_gated` 的工具自己持有
            # 「先计划 → 用户原话确认 → 再执行」的闸门（run_pipeline），策略层不重复拦。
            raise PolicyDenied("write_not_allowed",
                               f"write tool {name!r} requires user confirmation")
        return spec

    def wrap(self, role: str, name: str, ctx: PolicyContext,
             fn: Callable[..., Any], *,
             on_step: Callable[[dict], None] | None = None) -> Callable[..., Any]:
        """返回带策略与步骤记录的同步工具函数。

        用 ``functools.wraps`` 保留原签名——openjiuwen 的 ``tool()`` 装饰器靠签名
        生成 JSON Schema，包成 ``*args, **kwargs`` 会让模型看不到参数。
        """
        policy = self

        @functools.wraps(fn)
        def guarded(*args: Any, **kwargs: Any) -> Any:
            t0 = time.time()
            try:
                if policy.budget is not None:
                    policy.budget.before_tool()
                spec = policy.check(role, name, ctx)
            except BudgetExceeded as exc:
                record = {
                    "tool": name, "ok": False, "status": "denied",
                    "latency_ms": round((time.time() - t0) * 1000, 1),
                    "cost_kind": "zero_token", "cost_tokens": 0,
                    "summary": f"budget_exceeded:{exc.code}", "error": "budget_exceeded",
                }
                if policy.on_denied is not None:
                    try:
                        policy.on_denied(record)
                    except Exception:
                        pass
                if on_step is not None:
                    on_step(record)
                return json.dumps({
                    "error": "budget_exceeded",
                    "code": f"budget_exceeded:{exc.code}",
                    "hint": ("本次运行预算已触顶，不能再调用工具；请基于已有证据回答并说明缺口。"
                             if ctx.language != "en" else
                             "The run budget is exhausted; do not call more tools. Answer from "
                             "existing evidence and state the gap."),
                }, ensure_ascii=False)
            except PolicyDenied as exc:
                record = {
                    "tool": name, "ok": False, "status": "denied",
                    "latency_ms": round((time.time() - t0) * 1000, 1),
                    "cost_kind": "zero_token", "cost_tokens": 0,
                    "summary": exc.code, "error": exc.code,
                }
                if policy.on_denied is not None:
                    try:
                        policy.on_denied(record)
                    except Exception:
                        pass
                if on_step is not None:
                    on_step(record)
                return json.dumps({
                    "error": "tool_not_allowed",
                    "code": exc.code,
                    "hint": ("这个动作需要用户确认或不在当前角色权限内；不要声称已经执行。"
                             "This action needs user confirmation or is outside this role."),
                }, ensure_ascii=False)
            try:
                out = fn(*args, **kwargs)
                status, error = "ok", ""
            except Exception as exc:  # noqa: BLE001 - 工具失败要如实返回给模型
                status = "error"
                error = redact(f"{type(exc).__name__}: {exc}")[:240]
                out = json.dumps({"error": "tool_failed", "detail": error,
                                  "hint": "Report the failure; do not guess the result."},
                                 ensure_ascii=False)
            record = {
                "tool": name, "ok": status == "ok", "status": status,
                "latency_ms": round((time.time() - t0) * 1000, 1),
                "cost_kind": spec.cost,
                # 单次工具调用不直接产生 token；模型调用总量由运行级 usage 记录。
                "cost_tokens": 0,
                "summary": _summary(out, name)[:200],
                "error": error,
                "stage": spec.stage,
            }
            if on_step is not None:
                on_step(record)
            return out

        return guarded
