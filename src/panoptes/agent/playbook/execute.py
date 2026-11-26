"""Playbook 最小解释执行器（030 T022 / T031 / T033）。

职责
----
按 DAG 拓扑执行节点、绑定输入、按 `on_failure` 处置失败、强制 Claim 上限、写入逐节点
trace（SC-004 可回放的最小面），并提供内容寻址缓存与取消支持。

已实现
------
- 拓扑执行 + 输入绑定：`$input.x` / `$node.port`；**未声明 `inputs` 的节点**默认绑定
  流程级输入（`video.input` 这类源节点靠这条规则拿到上下文里的视频）。
- `when` 分支：`when=<变量>` / `when=!<变量>`（成对即二分支）；变量未声明时**放行**并记
  `when_unknown` 警告，不静默跳过。
- `checkpoint=true` / `human.confirm`：有决策来源（`context["confirm"]` 可调用对象或
  `human.confirm` handler）时等待 decision，超时按 `timeout` 降级；无来源时按节点的
  `on_failure` 处置。**不注册“自动批准”的 handler**——那等于伪造人工确认。
- 取消：`cancel_event`（含 `is_set()` 的对象/布尔）或 `cancel` 可调用对象；一旦置位即
  停止调度新节点并保留已完成结果。**已在执行的 handler 无法被强制打断**，如实记录。
- 失败处置：`degrade` → `degraded`（继续）；`stop` → `failed`（后续 `skipped`）；
  `ask_user` → `failed`（需人工，flow 无法自证完成）；`replan` → `degraded` 且显式标
  `not_implemented`（没有重规划引擎，绝不假装重规划过）；`retry` → 有界重试
  （`max_retries`，schema 上限 3），重试用尽按 `degraded` 记录 `retry_exhausted`。
- Claim 上限：`claim.emit` 输出 `confirmed` 而流程上限更低时整条 Claim 集**不入 trace**，
  记 `claim_rejections` 并让节点 `failed`、停止调度（T032 语义保持）。
- 冲突并列：节点输出里的 `conflicts` 原样进 `trace.conflicts`，不做“谁对谁错”的裁决。
- 缓存（T033）：确定性节点可命中 `cache` dict（默认 `None` 不启用），命中标 `cache_hit`；
  模型节点不缓存，标 `non_deterministic` + model/prompt/seed（prompt/seed 在 IR 里没有
  字段，显式给 `null`，等 schema 增量，不编一个版本号）。
  **声明与事实不符时以事实为准**：内置 IR 把 `skill.*` 声明成确定性，但管线内部可能真的
  发了模型调用；此时按输出里的 `usage.calls` 记 `model_calls`、写 `model_calls_observed`
  警告并跳过缓存——不拿“声明为确定性”去缓存一个含模型调用的结果。

**未实现（等 IR/schema 增量，不是“遗漏”）**
- 有界循环、枚举分支、子流程、汇合等待：`PackFlow@1` **没有** loop/subflow/enumerate 字段
  （`extra="forbid"`，写进去会校验失败）。本执行器不发明语法；在 schema + 校验 + lint +
  前端一起增量落地前，只有 DAG + `when` 二分支可用。文档与 trace 都不得声称支持循环。
- flow 级预算触顶即停（B7-1）：只在 `compile_flow`/`dry_run` 里给出上限；运行时预算闸门
  仍由各管线自己的 BudgetLedger 负责，执行器不做第二套计费。
- `plan_recorded` / `node.started` 等 run 事件（data-model §6）：属 T104（`run_events.py`）；
  本模块只产出结构化 trace，不写事件流。
"""

from __future__ import annotations

import copy
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from ...capabilities import node_adapters
from ...scenario.playbooks.schema import PackFlow, PlaybookNode, topological_order
from .compile import content_key, evaluate_when

NodeStatus = Literal["ok", "degraded", "failed", "skipped", "cancelled"]
Handler = Callable[[Any, dict[str, Any]], dict[str, Any]]

#: 重试没有意义的状态码（参数错了重试还是错；未实现重试也不会变实现）。
_NON_RETRYABLE = frozenset({"invalid_input", "not_implemented", "cancelled"})


class ClaimCeilingExceeded(RuntimeError):
    """运行时拒绝越级 Claim。"""


class ExecutionError(RuntimeError):
    pass


@dataclass
class NodeResult:
    node_id: str
    status: NodeStatus
    output: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    cost_usd: float = 0.0
    frames: int = 0
    code: str = ""
    cache_hit: bool = False
    cache_key: str = ""
    attempts: int = 1
    deterministic: bool = True
    model: dict[str, Any] = field(default_factory=dict)
    model_calls: int = 0
    checkpoint: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "status": self.status,
            "code": self.code,
            "error": self.error,
            "cost_usd": self.cost_usd,
            "frames": self.frames,
            "output_keys": sorted(self.output),
            "cache_hit": self.cache_hit,
            "cache_key": self.cache_key,
            "attempts": self.attempts,
            "deterministic": self.deterministic,
            "model": dict(self.model),
            "model_calls": self.model_calls,
            "checkpoint": dict(self.checkpoint),
            "elapsed_ms": self.elapsed_ms,
        }


@dataclass
class RunTrace:
    flow_id: str
    version: str
    ir_hash: str
    claim_ceiling: str
    results: list[NodeResult] = field(default_factory=list)
    claims: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)
    degradations: list[str] = field(default_factory=list)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    claim_rejections: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    cache: dict[str, int] = field(
        default_factory=lambda: {
            "hits": 0,
            "misses": 0,
            "non_deterministic": 0,
            "skipped_model_calls": 0,
        }
    )
    cancelled: bool = False

    @property
    def status(self) -> NodeStatus:
        if any(item.status == "failed" for item in self.results):
            return "failed"
        if any(item.status == "degraded" for item in self.results):
            return "degraded"
        if self.cancelled or any(item.status == "cancelled" for item in self.results):
            return "cancelled"
        return "ok"

    def as_dict(self) -> dict[str, Any]:
        return {
            "flow_id": self.flow_id,
            "version": self.version,
            "ir_hash": self.ir_hash,
            "claim_ceiling": self.claim_ceiling,
            "status": self.status,
            "cancelled": self.cancelled,
            "results": [item.as_dict() for item in self.results],
            "claims": list(self.claims),
            "coverage": dict(self.coverage),
            "degradations": list(self.degradations),
            "conflicts": list(self.conflicts),
            "claim_rejections": list(self.claim_rejections),
            "warnings": list(self.warnings),
            "cache": dict(self.cache),
        }


# ---------------------------------------------------------------------------
# 输入绑定
# ---------------------------------------------------------------------------


def _resolve(binding: Any, context: dict[str, Any], outputs: dict[str, dict[str, Any]]) -> Any:
    text = str(binding or "").strip()
    if not text.startswith("$"):
        return binding
    body = text[1:]
    if body.startswith("input."):
        return context.get(body[len("input."):])
    if "." not in body:
        return None
    node_id, port = body.rsplit(".", 1)
    return (outputs.get(node_id) or {}).get(port)


def _bind_inputs(
    flow: PackFlow,
    node: PlaybookNode,
    context: dict[str, Any],
    outputs: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """显式 `inputs` 按绑定求值；未声明时默认绑定流程级输入（源节点用）。"""
    if node.inputs:
        return {
            name: _resolve(binding, context, outputs)
            for name, binding in node.inputs.items()
        }
    return {spec.name: context.get(spec.name) for spec in flow.inputs}


# ---------------------------------------------------------------------------
# 取消
# ---------------------------------------------------------------------------


class _Cancellation:
    """取消信号：`cancel` 可调用对象 / `cancel_event`（Event 或布尔）。"""

    def __init__(self, *, cancel: Any = None, cancel_event: Any = None) -> None:
        self._sources = [item for item in (cancel, cancel_event) if item is not None]
        self.warning = ""

    def is_set(self) -> bool:
        for source in self._sources:
            try:
                if isinstance(source, bool):
                    if source:
                        return True
                elif hasattr(source, "is_set") and callable(source.is_set):
                    if bool(source.is_set()):
                        return True
                elif callable(source):
                    if bool(source()):
                        return True
                elif source:
                    return True
            except Exception as exc:  # noqa: BLE001 - 探测失败不当作取消（不伪造取消）
                if not self.warning:
                    self.warning = f"cancel_probe_failed:{type(exc).__name__}"
                return False
        return False


# ---------------------------------------------------------------------------
# 节点调用与失败处置
# ---------------------------------------------------------------------------


@dataclass
class _Attempt:
    status: str  # "ok" | "error"
    output: dict[str, Any] = field(default_factory=dict)
    code: str = ""
    error: str = ""
    attempts: int = 1


def _failure_policy(node: PlaybookNode) -> tuple[str, int]:
    policy = node.on_failure
    if policy is None:
        return "stop", 0
    return policy.action, int(policy.max_retries or 0)


def _is_deterministic(node: PlaybookNode) -> bool:
    """确定性节点 = 声明 deterministic 且不使用模型（operator/model tier 都不涉模型）。"""
    return (
        bool(node.model.deterministic)
        and node.operator not in ("model", "agent")
        and node.model.tier == "none"
    )


def _observed_model_calls(output: dict[str, Any]) -> int:
    """从节点输出里读**实际**发生的模型调用数。

    为什么要读实际值：内置 IR 目前把 `skill.*` 声明成 `deterministic=true, tier=none`，
    但渲染类管线内部会发模型调用。声明与事实不符时，执行器如实显示实际调用，
    并且**不把这种结果写进缓存**——缓存一个含模型调用的结果会让“同输入同输出”
    变成一句空话（SC-008）。
    """
    usage = output.get("usage") if isinstance(output.get("usage"), dict) else {}
    for key in ("calls", "model_calls"):
        raw = usage.get(key)
        if raw is None:
            continue
        try:
            count = int(float(raw))
        except (TypeError, ValueError):
            continue
        if count > 0:
            return count
    marker = output.get("model_calls")
    try:
        return max(0, int(marker or 0))
    except (TypeError, ValueError):
        return 0


def _model_meta(node: PlaybookNode) -> dict[str, Any]:
    if _is_deterministic(node):
        return {}
    return {
        "model": None,
        "prompt_version": None,
        "seed": None,
        "tier": node.model.tier,
        "max_calls": node.model.max_calls,
        "max_frames": node.model.max_frames,
        "note": (
            "PackFlow@1 的 node.model 没有 model/prompt/seed 字段，此处显式 null；"
            "不编造版本号，等 IR 增量"
        ),
    }


def _outcome_code(output: dict[str, Any]) -> tuple[str, str]:
    """把 handler 返回的 `status` 变成失败码；返回 `("", "")` 表示成功。"""
    raw = output.get("status", "ok")
    code = str(raw or "ok")
    if code == "ok":
        return "", ""
    if code in node_adapters.FAILURE_CODES:
        reason = str(output.get("reason") or "")
        return code, f"{code}:{reason}" if reason else code
    # 未知状态码不得静默当成成功（那是“伪造 ok”）
    return "invalid_input", f"unknown_status:{code}"


def _invoke_once(
    node: PlaybookNode,
    inputs: dict[str, Any],
    handlers: dict[str, Handler],
) -> _Attempt:
    handler = handlers.get(node.type) or node_adapters.get_handler(node.type)
    if handler is None:
        return _Attempt(status="error", code="handler_missing", error="handler_missing")
    try:
        output = handler(node, dict(inputs))
    except node_adapters.AdapterError as exc:
        code = exc.code if exc.code in node_adapters.FAILURE_CODES else "handler_error"
        detail = " / ".join(item for item in (exc.detail_zh, exc.detail_en) if item) or exc.detail
        return _Attempt(
            status="error",
            code=code,
            error=f"{code}:AdapterError:{detail or exc}",
        )
    except Exception as exc:  # noqa: BLE001 - handler 失败按节点策略处置
        return _Attempt(
            status="error",
            code="handler_error",
            error=f"handler_error:{type(exc).__name__}:{exc}",
        )
    if not isinstance(output, dict):
        raise ExecutionError(f"handler 返回值必须是 dict，实际 {type(output)!r}")
    code, error = _outcome_code(output)
    if not code:
        return _Attempt(status="ok", output=output)
    return _Attempt(status="error", output=output, code=code, error=error)


def _invoke_with_retry(
    node: PlaybookNode,
    inputs: dict[str, Any],
    handlers: dict[str, Handler],
) -> _Attempt:
    action, max_retries = _failure_policy(node)
    max_attempts = 1 + (max_retries if action == "retry" else 0)
    attempt = _invoke_once(node, inputs, handlers)
    attempts = 1
    while attempt.status != "ok" and attempts < max_attempts:
        if action != "retry" or attempt.code in _NON_RETRYABLE:
            break
        attempts += 1
        attempt = _invoke_once(node, inputs, handlers)
    attempt.attempts = attempts
    return attempt


def _apply_failure_policy(
    node: PlaybookNode,
    attempt: _Attempt,
    trace: RunTrace,
) -> tuple[NodeStatus, bool, str, str]:
    """返回 `(status, stop, code, error)`；degrade 类同时写 `trace.degradations`。"""
    action, _max_retries = _failure_policy(node)
    code = attempt.code or "handler_error"
    if action == "degrade":
        trace.degradations.append(f"{node.id}:{code}")
        return "degraded", False, code, attempt.error
    if action == "stop":
        return "failed", True, code, attempt.error
    if action == "ask_user":
        return "failed", True, code, f"awaiting_user:{attempt.error}"
    if action == "replan":
        trace.degradations.append(f"{node.id}:not_implemented")
        return "degraded", False, "not_implemented", f"not_implemented:replan:{attempt.error}"
    # retry：已在上游做有界重试；用尽后按“数据缺失”降级，不伪造成功
    trace.degradations.append(f"{node.id}:retry_exhausted")
    return "degraded", False, code, f"retry_exhausted({attempt.attempts}):{attempt.error}"


def _absorb_output(
    node: PlaybookNode,
    output: dict[str, Any],
    trace: RunTrace,
    flow: PackFlow,
) -> None:
    """把节点输出合并进 trace；越级 Claim 在合并前整条拒绝（原子）。"""
    conflicts = output.get("conflicts")
    if isinstance(conflicts, list):
        trace.conflicts.extend(item for item in conflicts if isinstance(item, dict))
    coverage = output.get("coverage")
    if isinstance(coverage, dict):
        trace.coverage.update(coverage)
    claims = output.get("claims")
    if claims is None:
        return
    if not isinstance(claims, list):
        raise ExecutionError(f"{node.id}.claims 必须是数组，实际 {type(claims)!r}")
    rejected: list[dict[str, Any]] = []
    if flow.claim_ceiling != "confirmed":
        for claim in claims:
            if isinstance(claim, dict) and str(claim.get("status", "")) == "confirmed":
                rejected.append(claim)
    if rejected:
        for claim in rejected:
            trace.claim_rejections.append({
                "node_id": node.id,
                "claim_id": claim.get("id", "?"),
                "status": "confirmed",
                "claim_ceiling": flow.claim_ceiling,
                "code": "claim_ceiling_exceeded",
                "reason": (
                    f"Claim {claim.get('id', '?')} 越级 confirmed；"
                    f"该 Playbook 上限是 {flow.claim_ceiling}"
                ),
            })
        raise ClaimCeilingExceeded(
            f"Claim {rejected[0].get('id', '?')} 越级 confirmed；"
            f"该 Playbook 上限是 {flow.claim_ceiling}"
        )
    trace.claims.extend(claims)


# ---------------------------------------------------------------------------
# checkpoint / human.confirm
# ---------------------------------------------------------------------------


@dataclass
class _Gate:
    status: NodeStatus
    output: dict[str, Any] = field(default_factory=dict)
    code: str = ""
    error: str = ""
    stop: bool = False


_APPROVE_WORDS = frozenset({"approve", "approved", "confirm", "confirmed", "yes", "ok", "accept", "accepted"})
_REJECT_WORDS = frozenset({"reject", "rejected", "deny", "denied", "no", "refuse", "refused"})


def _normalize_decision(output: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """把 handler 的 decision 归一成 approve / reject / unknown（不认识就当 parse_error）。"""
    decision = output.get("decision")
    approved_flag = output.get("approved")
    verdict = ""
    if isinstance(decision, dict):
        approved_flag = decision.get("approved", approved_flag)
        verdict = str(decision.get("verdict") or decision.get("status") or "").strip().lower()
    elif decision is not None:
        verdict = str(decision).strip().lower()
    if approved_flag is True or verdict in _APPROVE_WORDS:
        return "approve", output
    if approved_flag is False or verdict in _REJECT_WORDS:
        return "reject", output
    return "unknown", output


def _call_with_timeout(fn: Callable[[], Any], timeout_s: float) -> tuple[str, Any]:
    """在线程里等 decision；超时返回 `("timeout", None)`。

    诚实边界：Python 无法强制杀死卡住的线程，超时后该线程仍在后台运行（daemon），
    其迟到结果会被丢弃。这是“有界等待”，不是“可抢占执行”。
    """
    if timeout_s <= 0:
        return "done", fn()
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001 - 交给主线程判断
            box["error"] = exc

    thread = threading.Thread(target=target, name="playbook-checkpoint", daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        return "timeout", None
    if "error" in box:
        raise box["error"]
    return "done", box.get("value")


def _confirm_timeout(node: PlaybookNode, context: dict[str, Any], default_s: float) -> float:
    for raw in (node.params.get("timeout_s"), context.get("confirm_timeout_s"), default_s):
        if raw is None:
            continue
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            continue
    return 0.0


def _confirm_provider(
    handlers: dict[str, Handler],
    context: dict[str, Any],
) -> tuple[Handler | None, str]:
    provider = context.get("confirm")
    if callable(provider):
        return provider, "context.confirm"
    handler = handlers.get("human.confirm") or node_adapters.get_handler("human.confirm")
    if handler is not None:
        return handler, "handler:human.confirm"
    return None, ""


def _human_confirm(
    node: PlaybookNode,
    inputs: dict[str, Any],
    handlers: dict[str, Handler],
    context: dict[str, Any],
    default_timeout_s: float,
    trace: RunTrace,
) -> _Gate:
    """等待人工决策；无来源或超时都按 `on_failure` 如实处置。"""
    provider, source = _confirm_provider(handlers, context)
    action, _max_retries = _failure_policy(node)
    if provider is None:
        # 没有决策来源：绝不自动批准
        if action == "degrade":
            trace.degradations.append(f"{node.id}:checkpoint_no_handler")
            return _Gate("degraded", {}, "unavailable", "checkpoint_no_handler:no_decision_source")
        if action == "replan":
            trace.degradations.append(f"{node.id}:not_implemented")
            return _Gate("degraded", {}, "not_implemented", "not_implemented:replan:checkpoint_no_handler")
        if action == "retry":
            trace.degradations.append(f"{node.id}:checkpoint_no_handler")
            return _Gate("degraded", {}, "unavailable", "checkpoint_no_handler:retry_without_source")
        prefix = "awaiting_user:" if action == "ask_user" else ""
        return _Gate("failed", {}, "unavailable", f"{prefix}checkpoint_no_handler:no_decision_source", stop=True)

    timeout_s = _confirm_timeout(node, context, default_timeout_s)
    try:
        state, value = _call_with_timeout(lambda: provider(node, dict(inputs)), timeout_s)
    except Exception as exc:  # noqa: BLE001 - 决策来源故障不得当成“已批准”
        code = "handler_error"
        if action == "degrade":
            trace.degradations.append(f"{node.id}:{code}")
            return _Gate("degraded", {}, code, f"checkpoint_handler_error:{type(exc).__name__}:{exc}")
        return _Gate("failed", {}, code, f"checkpoint_handler_error:{type(exc).__name__}:{exc}", stop=True)
    if state == "timeout":
        trace.degradations.append(f"{node.id}:timeout")
        return _Gate(
            "degraded",
            {"decision": None, "approved": None, "timed_out": True, "timeout_s": timeout_s},
            "timeout",
            f"checkpoint_timeout:{timeout_s}s",
        )
    if not isinstance(value, dict):
        trace.degradations.append(f"{node.id}:parse_error")
        return _Gate(
            "degraded",
            {"decision": value, "approved": None},
            "parse_error",
            f"checkpoint_decision_not_dict:{type(value).__name__}",
        )
    verdict, payload = _normalize_decision(value)
    output = {"decision": payload, "source": source, "approved": verdict == "approve"}
    if verdict == "approve":
        return _Gate("ok", output)
    if verdict == "reject":
        return _Gate("failed", output, "checkpoint_rejected", "checkpoint_rejected:human_rejected", stop=True)
    trace.degradations.append(f"{node.id}:parse_error")
    return _Gate("degraded", output, "parse_error", f"checkpoint_decision_invalid:{payload.get('decision')!r}")


# ---------------------------------------------------------------------------
# 执行
# ---------------------------------------------------------------------------


def execute_flow(
    flow: PackFlow,
    handlers: dict[str, Handler] | None = None,
    context: dict[str, Any] | None = None,
    *,
    cache: dict[str, Any] | None = None,
    cancel: Callable[[], Any] | None = None,
    cancel_event: Any = None,
    confirm_timeout_s: float = 0.0,
) -> RunTrace:
    """解释执行一张 Playbook。

    位置参数顺序保持 `(flow, handlers, context)` 不变（向后兼容）；
    `cache` / `cancel` / `cancel_event` / `confirm_timeout_s` 都是新增关键字参数，
    默认值不改变既有行为。

    `cache` 是**调用方持有**的 dict（内容寻址键 → 输出）。默认 `None` 表示不启用；
    缓存只保存确定性节点的**成功**输出（降级输出不缓存，避免把一次故障当成永久事实）。
    """
    handler_map = dict(handlers or {})
    ctx = dict(context or {})
    cancellation = _Cancellation(cancel=cancel, cancel_event=cancel_event)
    outputs: dict[str, dict[str, Any]] = {}
    trace = RunTrace(
        flow_id=flow.flow_id,
        version=flow.version,
        ir_hash=flow.semantic_hash(),
        claim_ceiling=flow.claim_ceiling,
    )
    stop = False
    for node in topological_order(flow):
        deterministic = _is_deterministic(node)
        model_meta = _model_meta(node)
        if cancellation.is_set():
            trace.cancelled = True
        if trace.cancelled:
            trace.results.append(NodeResult(
                node_id=node.id,
                status="cancelled",
                error="cancelled_before_start",
                deterministic=deterministic,
                model=model_meta,
            ))
            continue
        if stop:
            trace.results.append(NodeResult(
                node_id=node.id,
                status="skipped",
                error="stopped_by_previous_failure",
                deterministic=deterministic,
                model=model_meta,
            ))
            continue
        enabled, resolved = evaluate_when(node.when, ctx)
        if not resolved:
            trace.warnings.append(f"when_unknown:{node.when}")
        if not enabled:
            trace.results.append(NodeResult(
                node_id=node.id,
                status="skipped",
                error=f"when_false:{node.when}",
                deterministic=deterministic,
                model=model_meta,
            ))
            continue
        inputs = _bind_inputs(flow, node, ctx, outputs)

        # ---- 内容寻址缓存（只对确定性节点）----
        cache_key = ""
        gated = bool(node.checkpoint) or node.type == "human.confirm"
        if not deterministic:
            trace.cache["non_deterministic"] += 1
        elif cache is not None and not gated:
            # 人工确认的语义是“这一次批准”，不是可重放结果：checkpoint 节点不进缓存
            cache_key = content_key(flow, node, inputs)
            cached = cache.get(cache_key)
            if isinstance(cached, dict):
                trace.cache["hits"] += 1
                output = copy.deepcopy(cached)
                try:
                    _absorb_output(node, output, trace, flow)
                except ClaimCeilingExceeded as exc:
                    trace.results.append(NodeResult(
                        node_id=node.id,
                        status="failed",
                        error=f"claim_ceiling_exceeded:{exc}",
                        code="claim_ceiling_exceeded",
                        cache_hit=True,
                        cache_key=cache_key,
                        deterministic=deterministic,
                        model=model_meta,
                    ))
                    stop = True
                    continue
                outputs[node.id] = output
                trace.results.append(NodeResult(
                    node_id=node.id,
                    status="ok",
                    output=output,
                    cache_hit=True,
                    cache_key=cache_key,
                    deterministic=deterministic,
                    model=model_meta,
                ))
                continue
            trace.cache["misses"] += 1

        # ---- checkpoint（人工确认）----
        checkpoint_meta: dict[str, Any] = {}
        if node.type == "human.confirm":
            gate = _human_confirm(node, inputs, handler_map, ctx, confirm_timeout_s, trace)
            if gate.status == "ok":
                outputs[node.id] = gate.output
            else:
                if gate.stop:
                    stop = True
            trace.results.append(NodeResult(
                node_id=node.id,
                status=gate.status,
                output=gate.output,
                error=gate.error,
                code=gate.code,
                checkpoint=gate.output,
                deterministic=deterministic,
                model=model_meta,
            ))
            continue
        if node.checkpoint:
            gate = _human_confirm(node, inputs, handler_map, ctx, confirm_timeout_s, trace)
            checkpoint_meta = dict(gate.output)
            if gate.status != "ok":
                if gate.stop:
                    stop = True
                trace.results.append(NodeResult(
                    node_id=node.id,
                    status=gate.status,
                    output=gate.output,
                    error=f"checkpoint_gate:{gate.error}" if gate.error else "checkpoint_gate",
                    code=gate.code,
                    checkpoint=checkpoint_meta,
                    deterministic=deterministic,
                    model=model_meta,
                ))
                continue

        # ---- 执行节点 ----
        started = time.perf_counter()
        attempt = _invoke_with_retry(node, inputs, handler_map)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)

        if attempt.status == "ok":
            output = attempt.output
            try:
                _absorb_output(node, output, trace, flow)
            except ClaimCeilingExceeded as exc:
                trace.results.append(NodeResult(
                    node_id=node.id,
                    status="failed",
                    error=f"claim_ceiling_exceeded:{exc}",
                    code="claim_ceiling_exceeded",
                    attempts=attempt.attempts,
                    deterministic=deterministic,
                    model=model_meta,
                    checkpoint=checkpoint_meta,
                    elapsed_ms=elapsed_ms,
                ))
                stop = True
                continue
            outputs[node.id] = output
            degradation = (
                output.get("degradation") if isinstance(output.get("degradation"), dict) else None
            )
            # IR 说“确定性”，但输出里有实际模型调用：照实记录，且**不写缓存**
            observed_calls = _observed_model_calls(output)
            if observed_calls and cache_key:
                trace.cache["skipped_model_calls"] += 1
                trace.warnings.append(f"model_calls_observed:{node.id}:{observed_calls}")
                cache_key = ""
            if degradation is None:
                if cache is not None and deterministic and cache_key:
                    cache[cache_key] = copy.deepcopy(output)
                trace.results.append(NodeResult(
                    node_id=node.id,
                    status="ok",
                    output=output,
                    attempts=attempt.attempts,
                    cache_key=cache_key,
                    deterministic=deterministic,
                    model=model_meta,
                    model_calls=observed_calls,
                    checkpoint=checkpoint_meta,
                    elapsed_ms=elapsed_ms,
                ))
            else:
                # 部分成功：保留真实输出，但节点按 degraded 记录（不缓存）
                code = str(degradation.get("code") or "unavailable")
                trace.degradations.append(f"{node.id}:{code}")
                trace.results.append(NodeResult(
                    node_id=node.id,
                    status="degraded",
                    output=output,
                    error=f"{code}:{degradation.get('reason', '')}".rstrip(":"),
                    code=code,
                    attempts=attempt.attempts,
                    deterministic=deterministic,
                    model=model_meta,
                    model_calls=observed_calls,
                    checkpoint=checkpoint_meta,
                    elapsed_ms=elapsed_ms,
                ))
            continue

        if attempt.code == "cancelled":
            trace.cancelled = True
            trace.results.append(NodeResult(
                node_id=node.id,
                status="cancelled",
                output=attempt.output,
                error=f"cancelled:{attempt.error}",
                code="cancelled",
                attempts=attempt.attempts,
                deterministic=deterministic,
                model=model_meta,
                checkpoint=checkpoint_meta,
                elapsed_ms=elapsed_ms,
            ))
            continue

        status, should_stop, code, error = _apply_failure_policy(node, attempt, trace)
        stop = stop or should_stop
        trace.results.append(NodeResult(
            node_id=node.id,
            status=status,
            output=attempt.output,
            error=error,
            code=code,
            attempts=attempt.attempts,
            deterministic=deterministic,
            model=model_meta,
            checkpoint=checkpoint_meta,
            elapsed_ms=elapsed_ms,
        ))

    if cancellation.warning:
        trace.warnings.append(cancellation.warning)
    return trace


__all__ = [
    "ClaimCeilingExceeded",
    "ExecutionError",
    "Handler",
    "NodeResult",
    "RunTrace",
    "execute_flow",
]
