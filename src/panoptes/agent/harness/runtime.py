"""通用 ReAct 执行器：构造 agent、装配工具、跑循环、记录、回退。

这里只认识 openjiuwen 与 harness 自己的类型，不认识平台 DB / FastAPI。平台工具
仍由调用方（`agent_runtime.py` 或 `pipeline/agent_stage.py`）提供，经 `ToolPolicy`
包装后交给本模块。

失败不是异常穿透：`HarnessResult.ok=False` 带 `engine_path` 与原因，调用方据此
回退确定性路径并如实上报（宪法 Principle V）。
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import copy
import importlib.metadata
import json
import os
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from ...llm.credentials import redact
from .budget import BudgetExceeded, HarnessBudget
from .context import ContextWindow, SessionKey
from .policy import PolicyContext, ToolPolicy
from .registry import REGISTRY, RoleRegistry
from .runlog import DbRunLog, RunRecord, new_run_id, now_iso

ENGINE_REACT = "openjiuwen.ReActAgent"
ENGINE_FALLBACK = "deterministic_fallback"

WING_A_TOOLS: frozenset[str] = frozenset({
    "refer_window",
    "reid_compare",
    "interact_attribute",
    "segment_mask",
})
ABLATION_ARMS: frozenset[str] = frozenset({
    "baseline_no_rails",
    "wing_b_rails_only",
    "wing_ab_full",
})


def resolve_ablation_arm(requested: str = "") -> str:
    """Resolve the active 045 3-arm ablation configuration (FR-015)."""
    candidate = str(requested or os.environ.get("PANOPTES_045_ABLATION_ARM") or "wing_ab_full").strip().lower()
    return candidate if candidate in ABLATION_ARMS else "wing_ab_full"


def configure_sdk_logging() -> None:
    """把 SDK 日志压到 ERROR，并禁止写文件（prompt/工具结果属于用户数据）。"""
    try:
        from openjiuwen.core.common.logging.default.constant import DEFAULT_INNER_LOG_CONFIG
        from openjiuwen.core.common.logging.log_config import configure_log_config

        cfg = copy.deepcopy(DEFAULT_INNER_LOG_CONFIG)
        cfg.update({"level": "ERROR", "output": ["console"], "propagate": False})
        configure_log_config(cfg)
    except Exception:
        pass


class LoopThread:
    """openjiuwen 的 Runner 需要常驻 asyncio 事件循环；平台是同步/请求线程模型。"""

    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._started = threading.Event()

    def ensure(self) -> asyncio.AbstractEventLoop:
        if self.loop is not None and self._thread and self._thread.is_alive():
            return self.loop
        self._started.clear()

        def _run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self.loop = loop
            self._started.set()
            loop.run_forever()

        self._thread = threading.Thread(target=_run, name="panoptes-agent-loop", daemon=True)
        self._thread.start()
        if not self._started.wait(timeout=10):
            raise RuntimeError("openjiuwen event loop did not start")
        assert self.loop is not None
        return self.loop

    def submit(self, coro, timeout: float = 60.0) -> Any:
        loop = self.ensure()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            raise

    def shutdown(self) -> None:
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.loop.stop)
        if self._thread is not None:
            self._thread.join(timeout=5)
        self.loop = None
        self._thread = None


@dataclass
class HarnessRequest:
    role: str
    query: str
    system_prompt: str
    tools: dict[str, Callable[..., Any]]
    policy_context: PolicyContext
    model: str
    resolved: Any
    budget: HarnessBudget = field(default_factory=HarnessBudget)
    run_id: str = ""
    run_log: Any = None
    conversation_id: str = ""
    task_id: str = ""
    prompt_version: str = ""
    pack: str = ""
    agent_name: str = ""
    agent_description: str = ""
    history: list[dict] | None = None
    dynamic_context: str = ""
    ablation_arm: str = ""
    rail_trace_emitter: Any = None
    rails: tuple[Any, ...] = ()
    context_processors: tuple[tuple[str, Any], ...] = ()


@dataclass
class HarnessResult:
    ok: bool
    text: str = ""
    engine_path: str = ENGINE_REACT
    reason: str = ""
    error: str = ""
    tool_trace: list[dict] = field(default_factory=list)
    run_id: str = ""
    usage: dict = field(default_factory=dict)
    latency_ms: int = 0
    sdk_version: str = ""
    ablation_arm: str = "wing_ab_full"
    rail_events: list[dict] = field(default_factory=list)

    def meta(self) -> dict:
        return {
            "engine": self.engine_path,
            "fallback_reason": "" if self.ok else (self.error or self.reason),
            "run_id": self.run_id,
            "usage": self.usage,
            "sdk_version": self.sdk_version,
            "ablation_arm": self.ablation_arm,
            "rail_events": list(self.rail_events),
        }


def _usage_from_sink(usage_sink: dict[str, Any]) -> dict[str, Any]:
    """Build an accumulated usage dict from ``usage_sink`` without dropping partial counts."""
    model_calls = int(usage_sink.get("model_calls", 0) or 0)
    if usage_sink.get("available"):
        return {
            "input_tokens": int(usage_sink.get("input_tokens", 0) or 0),
            "output_tokens": int(usage_sink.get("output_tokens", 0) or 0),
            "model_calls": model_calls,
            "usage_available": True,
        }
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "model_calls": model_calls,
        "usage_available": False,
    }


class HarnessRuntime:
    """一个进程一份；并发由信号量限制，每次运行使用独立工具 card id 与 session。"""

    def __init__(self, settings: Any, *, registry: RoleRegistry | None = None) -> None:
        self.settings = settings
        self.registry = registry or REGISTRY
        self.mode = (getattr(settings, "agent_runtime", "auto") or "auto").lower()
        self.available: bool | None = None if self.mode != "off" else False
        self.sdk_version = ""
        self.import_error = (
            "disabled by PANOPTES_AGENT_RUNTIME=off" if self.mode == "off" else "")
        self._loop = LoopThread()
        self._runner_started = False
        self._lock = threading.Lock()
        self._sem = threading.BoundedSemaphore(max(1, int(getattr(
            settings, "agent_concurrency", 2) or 2)))
        self._runs = 0
        self._ok = 0
        self._failed = 0
        self._last_error = ""
        self._last_latency_ms = 0
        self._thinking_unsupported: set[str] = set()
        # 060：拒绝 temperature 参数的模型（实测 kimi-k3 系 400 invalid_parameter_error）。
        self._temperature_unsupported: set[str] = set()

    @staticmethod
    def _mentions_thinking_error(exc: BaseException) -> bool:
        msg = str(exc or "").lower()
        return any(tok in msg for tok in ("thinking", "extra_body", "reasoning_effort"))

    @staticmethod
    def _mentions_temperature_error(exc: BaseException) -> bool:
        return "temperature" in str(exc or "").lower()

    @staticmethod
    def _mentions_top_p_error(exc: BaseException) -> bool:
        return "top_p" in str(exc or "").lower()

    def _main_loop_temperature(self, model: str) -> float | None:
        """060：已学会拒绝采样参数的模型返回 None（不发送），其余保持 0.2。"""
        return None if model in self._temperature_unsupported else 0.2

    def _configure_model_sampling(self, config: Any, model: str, tools: Mapping[str, Any]) -> None:
        """060：temperature/top_p/thinking 发送策略。

        采样参数必须**显式赋 None**（而非跳过赋值）：SDK 仅在值为 None 时省略
        参数，跳过赋值会落回 SDK 默认（temperature=0.95 / top_p=0.1），kimi-k3 系
        逐个拒绝（容器实测第二/三轮）。学会拒绝 temperature 或 top_p 任一即同时
        省略两者——省略 top_p 只是用服务端默认，对只拒 temperature 的模型无害。
        """
        if config.model_config_obj is not None:
            if model in self._temperature_unsupported:
                config.model_config_obj.temperature = None
                config.model_config_obj.top_p = None
            else:
                config.model_config_obj.temperature = 0.2
            if self._should_disable_main_loop_thinking(model, tools):
                config.model_config_obj.extra_body = {"thinking": {"type": "disabled"}}

    def _should_disable_main_loop_thinking(self, model: str, tools: Mapping[str, Any]) -> bool:
        if "inspect_video_window" not in tools:
            return False
        mode = str(os.environ.get("PANOPTES_AGENT_MAIN_LOOP_THINKING", "") or "").strip().lower()
        if mode in {"enabled", "on", "true", "1"}:
            return False
        m_name = str(model or "").strip()
        if not m_name or m_name in self._thinking_unsupported:
            return False
        m_low = m_name.lower()
        # 060：MiniMax 系强制 adaptive thinking（网关 2013 实证：thinking.type=disabled
        # 与 reasoning.effort=none 均被拒）；kimi-k3 系对 thinking=disabled 不返回 400
        # 而是挂起连接（2026-11-25 容器实测：首次调用 16 分钟无响应），同列先验。
        if ("glm-" in m_low or "minimax" in m_low or "kimi-k3" in m_low
                or m_low.startswith(("o1", "o3", "o4"))):
            return False
        return True

    # -- lifecycle -----------------------------------------------------
    def ensure_sdk(self) -> bool:
        if self.available is not None:
            return self.available
        with self._lock:
            if self.available is not None:
                return self.available
            if self.mode == "off":
                self.available = False
                self.import_error = "disabled by PANOPTES_AGENT_RUNTIME=off"
                return False
            try:
                configure_sdk_logging()
                import openjiuwen  # noqa: F401
                from openjiuwen.core.foundation.tool.tool import tool  # noqa: F401
                from openjiuwen.core.runner import Runner  # noqa: F401
                from openjiuwen.core.single_agent.agents.react_agent import (  # noqa: F401
                    ReActAgent, ReActAgentConfig)
                from openjiuwen.core.single_agent.schema.agent_card import AgentCard  # noqa: F401

                try:
                    self.sdk_version = importlib.metadata.version("openjiuwen")
                except Exception:
                    self.sdk_version = "unknown"
                self.available = True
                self.import_error = ""
            except Exception as exc:  # SDK 不可用是可接受的回退路径，但必须如实记录
                self.available = False
                self.import_error = f"{type(exc).__name__}: {redact(str(exc))[:240]}"
            return self.available

    def ensure_runner(self) -> None:
        if self._runner_started:
            return
        from openjiuwen.core.runner import Runner

        async def _boot() -> None:
            await Runner.start()

        self._loop.submit(_boot(), timeout=60)
        self._runner_started = True

    def shutdown(self) -> None:
        self._loop.shutdown()

    # -- helpers -------------------------------------------------------
    @staticmethod
    def text_of(result: Any) -> str:
        if result is None:
            return ""
        if isinstance(result, str):
            return result
        if isinstance(result, dict):
            for key in ("output", "content", "text", "answer", "response"):
                if key in result:
                    inner = result[key]
                    if isinstance(inner, str) and inner.strip():
                        return inner
                    if isinstance(inner, dict):
                        got = HarnessRuntime.text_of(inner)
                        if got:
                            return got
                    if inner is not None and not isinstance(inner, (str, dict, list)):
                        for attr in ("content", "text"):
                            v = getattr(inner, attr, None)
                            if isinstance(v, str) and v.strip():
                                return v
            return json.dumps(result, ensure_ascii=False, default=str)
        for attr in ("content", "text", "output"):
            v = getattr(result, attr, None)
            if isinstance(v, str) and v.strip():
                return v
        return str(result)

    @staticmethod
    def usage_of(result: Any) -> tuple[dict, bool]:
        """从 SDK 结果里取用量；取不到就返回 `( {}, False )`，不伪造 0。"""
        raw = None
        if isinstance(result, dict):
            raw = result.get("usage") or result.get("token_usage")
        else:
            for attr in ("usage", "token_usage"):
                raw = getattr(result, attr, None)
                if raw is not None:
                    break
        if raw is None:
            return {}, False
        if not isinstance(raw, dict):
            raw = {k: getattr(raw, k) for k in ("input_tokens", "output_tokens",
                                                "total_tokens", "prompt_tokens",
                                                "completion_tokens")
                   if getattr(raw, k, None) is not None}
        data = {
            "input_tokens": int(raw.get("input_tokens") or raw.get("prompt_tokens") or 0),
            "output_tokens": int(raw.get("output_tokens") or raw.get("completion_tokens") or 0),
        }
        return data, True

    @staticmethod
    def usage_numbers(meta: Any) -> tuple[int, int] | None:
        """从 SDK 的 usage_metadata 中取 (input, output)；取不到返回 None。"""
        if meta is None:
            return None

        def _get(name: str) -> int | None:
            value = meta.get(name) if isinstance(meta, dict) else getattr(meta, name, None)
            if value is None:
                return None
            try:
                return int(value)
            except (TypeError, ValueError):
                return None

        inp = _get("input_tokens")
        if inp is None:
            inp = _get("prompt_tokens")
        out = _get("output_tokens")
        if out is None:
            out = _get("completion_tokens")
        if inp is None and out is None:
            return None
        return (inp or 0, out or 0)

    def _attach_usage_callback(self, agent: Any, sink: dict) -> tuple[Any, Any]:
        """看护 ReAct 的每一次模型调用，累计 token。

        SDK 的最终结果只含 `output`，不含 usage；用量在 `AFTER_MODEL_CALL` 的
        `response.usage_metadata` 上。拿不到就保持 `available=False`，不伪造 0。
        """
        from openjiuwen.core.single_agent.rail.base import AgentCallbackEvent

        async def _on_model(ctx: Any) -> None:
            response = getattr(getattr(ctx, "inputs", None), "response", None)
            if response is not None:
                # 051 L0.2/T021：主循环每次模型调用计数，供会话账本如实入账
                # （只计次，不伪造 token；token 仍以下方 usage_metadata 为准）。
                sink["model_calls"] = int(sink.get("model_calls", 0)) + 1
                c_txt = getattr(response, "content", None)
                if isinstance(c_txt, str) and c_txt.strip():
                    sink["last_content"] = c_txt.strip()
                r_txt = getattr(response, "reasoning_content", None)
                if isinstance(r_txt, str) and r_txt.strip():
                    sink["last_reasoning"] = r_txt.strip()
            meta = getattr(response, "usage_metadata", None)
            if meta is None and isinstance(response, dict):
                meta = response.get("usage_metadata") or response.get("usage")
            nums = self.usage_numbers(meta)
            if nums is not None:
                sink["input_tokens"] += nums[0]
                sink["output_tokens"] += nums[1]
                sink["available"] = True

        async def _register() -> Any:
            await agent.register_callback(AgentCallbackEvent.AFTER_MODEL_CALL, _on_model)
            return _on_model

        callback = self._loop.submit(_register(), timeout=10)
        return AgentCallbackEvent, callback

    @staticmethod
    def _configure_model_limits(config: Any, *, max_tokens: int = 2000) -> None:
        """Bind every ReAct model call to the approved HTTP/output envelope.

        openjiuwen defaults to three additional OpenAI-SDK retries and no output
        limit. Two additional retries mean at most three HTTP attempts; the
        explicit token limit prevents an unbounded provider-side response.
        """
        if config.model_client_config is None or config.model_config_obj is None:
            raise ValueError("ReAct model limits require complete client/request config")
        config.model_client_config.max_retries = 2
        config.model_config_obj.max_tokens = int(max_tokens)

    def _configure_tls(self, config: Any) -> None:
        if not bool(getattr(self.settings, "agent_verify_ssl", True)):
            return
        import certifi

        cert_path = Path(certifi.where()).resolve()
        os.environ.setdefault("SAFE_CERT_DIR", str(cert_path.parent))
        config.model_client_config.ssl_cert = str(cert_path)

    def _build_agent(self, req: HarnessRequest, run_id: str,
                     trace: list[dict]) -> tuple[Any, dict[str, Any], list[Any]]:
        from openjiuwen.core.runner import Runner
        from openjiuwen.core.single_agent.agents.react_agent import (
            ReActAgent, ReActAgentConfig)
        from openjiuwen.core.single_agent.schema.agent_card import AgentCard

        policy = ToolPolicy(self.registry, budget=req.budget)
        arm = resolve_ablation_arm(req.ablation_arm)
        tools: dict[str, Any] = {}
        for name, fn in req.tools.items():
            if arm in {"baseline_no_rails", "wing_b_rails_only"} and name in WING_A_TOOLS:
                continue
            self.registry.spec(name)
            # 每次运行唯一 card id，避免并发时 Runner.resource_mgr 的同名覆盖。
            fn.card.id = f"panoptes.{run_id}.{fn.card.name}"

            def _on_step(record: dict, _name: str = name) -> None:
                trace.append({
                    "tool": _name,
                    "latency_ms": record.get("latency_ms", 0),
                    "ok": bool(record.get("ok")),
                    "summary": record.get("summary", ""),
                    "stage": record.get("stage", ""),
                    "cost_kind": record.get("cost_kind", "zero_token"),
                })
                if req.run_log is not None:
                    req.run_log.step(
                        run_id, kind="tool", name=_name,
                        stage=record.get("stage", ""),
                        status=record.get("status", "ok"),
                        latency_ms=record.get("latency_ms", 0),
                        cost_kind=record.get("cost_kind", "zero_token"),
                        cost_tokens=record.get("cost_tokens", 0),
                        summary=record.get("summary", ""),
                        error=record.get("error", ""),
                    )

            # 注意：`@tool` 返回的是 LocalFunction（Tool 子类），不是普通函数。
            # 直接 functools.wraps 会把它降级成 function，Runner 会报
            # "expected Tool, got function"；因此替换它的内部 `_func`，
            # 保留 Tool 类型与已生成的参数 schema。
            fn._func = policy.wrap(
                req.role, name, req.policy_context, fn._func, on_step=_on_step)
            tools[name] = fn

        registered: list[Any] = []
        try:
            for fn in tools.values():
                res = Runner.resource_mgr.add_tool(fn)
                if getattr(res, "is_err", lambda: False)():
                    raise RuntimeError(f"tool registration failed: {fn.card.name}")
                registered.append(fn)
            config = (ReActAgentConfig()
                      .configure_model_client(
                          provider="OpenAI", api_key=req.resolved.api_key,
                          api_base=req.resolved.base_url, model_name=req.model,
                          verify_ssl=bool(getattr(self.settings, "agent_verify_ssl", True)))
                      .configure_max_iterations(max(1, int(req.budget.max_iterations or 6)))
                      .configure_prompt_template([{
                          "role": "system", "content": req.system_prompt,
                      }]))
            self._configure_model_limits(
                config,
                max_tokens=8192 if "inspect_video_window" in tools else 2000,
            )
            self._configure_tls(config)
            processors = list(req.context_processors or ())
            tail_vwm_ref = ""
            dyn_ctx_txt = str(getattr(req, "dynamic_context", "") or "").strip()
            dyn_delivered_by_vwm = False
            if arm in {"wing_b_rails_only", "wing_ab_full"} and hasattr(config, "configure_context_processors"):
                has_vwm = any(str(name).startswith("VisualWorkingMemory") for name, _ in processors)
                planning_rail = next(
                    (
                        r for r in (req.rails or ())
                        if r is not None and hasattr(r, "build_hint_packet") and hasattr(r, "render_prompt_section")
                    ),
                    None,
                )
                if has_vwm and dyn_ctx_txt:
                    from .visual_working_memory import get_memory_processor

                    for proc_name, proc_cfg in processors:
                        if str(proc_name).startswith("VisualWorkingMemory"):
                            active_proc = get_memory_processor(str(getattr(proc_cfg, "processor_ref_id", "") or ""))
                            if active_proc is not None:
                                active_proc.set_dynamic_runtime_context(dyn_ctx_txt)
                                dyn_delivered_by_vwm = True
                                break
                elif not has_vwm and (planning_rail is not None or dyn_ctx_txt):
                    from .visual_working_memory import (
                        VisualWorkingMemoryProcessor,
                        build_context_processor_entry,
                    )

                    tail_proc = VisualWorkingMemoryProcessor(
                        investigation_id=f"tail_{run_id}",
                        planning_hints_provider=(
                            lambda r=planning_rail: str(getattr(r, "latest_rendered_hints", "") or "")
                        ) if planning_rail is not None else None,
                        dynamic_context_provider=(lambda txt=dyn_ctx_txt: txt) if dyn_ctx_txt else None,
                    )
                    entry = build_context_processor_entry(tail_proc)
                    if entry is not None:
                        processors.append((entry[0], entry[1]))
                        tail_vwm_ref = entry[2]
                        if dyn_ctx_txt:
                            dyn_delivered_by_vwm = True
            if (
                processors
                and arm in {"wing_b_rails_only", "wing_ab_full"}
                and hasattr(config, "configure_context_processors")
            ):
                config.configure_context_processors(processors)
            self._configure_model_sampling(config, req.model, tools)
            card = AgentCard(
                id=f"panoptes-{req.role}-{run_id}",
                name=req.agent_name or f"Video Arts {req.role}",
                description=req.agent_description or f"Video Arts {req.role} agent")
            agent = ReActAgent(card=card)
            if tail_vwm_ref:
                agent._panoptes_tail_vwm_ref = tail_vwm_ref
            agent._panoptes_dyn_delivered = dyn_delivered_by_vwm
            agent.configure(config)
            for fn in tools.values():
                result = agent.ability_manager.add(fn.card)
                if getattr(result, "added", True) is False:
                    raise RuntimeError(f"ability registration failed: {fn.card.name}")
            if req.rails and arm in {"wing_b_rails_only", "wing_ab_full"}:
                async def _register_rails() -> None:
                    for rail in req.rails:
                        if rail is not None:
                            await agent.register_rail(rail)

                self._loop.submit(_register_rails(), timeout=10)
            return agent, tools, registered
        except Exception:
            if tail_vwm_ref:
                from .visual_working_memory import unregister_memory_processor

                unregister_memory_processor(tail_vwm_ref)
            for fn in registered:
                try:
                    Runner.resource_mgr.remove_tool(fn.card.id)
                except Exception:
                    pass
            raise

    async def _run_coro(self, agent: Any, query: str, session_id: str) -> Any:
        from openjiuwen.core.runner import Runner

        try:
            return await Runner.run_agent(
                agent,
                {
                    "query": query,
                    "conversation_id": session_id,
                    "_steering_queue": asyncio.Queue(),
                },
            )
        finally:
            try:
                await Runner.release(session_id)
            except Exception:
                pass

    # -- execution -----------------------------------------------------
    def run(self, req: HarnessRequest) -> HarnessResult:
        run_id = req.run_id or new_run_id(f"{req.role}-{req.policy_context.task_id or 'chat'}")
        req.run_id = run_id
        t0 = time.time()
        self._runs += 1

        record = RunRecord(
            id=run_id, role=req.role, engine_path=ENGINE_REACT,
            tenant_id=req.policy_context.tenant_id, user_id=req.policy_context.user_id,
            task_id=req.task_id or req.policy_context.task_id,
            conversation_id=req.conversation_id or req.policy_context.conversation_id,
            sdk_version=self.sdk_version, model=req.model,
            model_tier="fast", prompt_version=req.prompt_version, pack=req.pack,
            status="running", started_at=now_iso(),
        )
        log = req.run_log
        if log is not None:
            try:
                log.start(record)
            except Exception:
                log = None

        def _finish(status: str, reason: str = "",
                    usage: dict | None = None) -> None:
            if log is not None:
                try:
                    log.finish(run_id, status, failure_reason=reason, usage=usage)
                except Exception:
                    pass

        if self.mode == "off":
            self._failed += 1
            _finish("failed", "disabled")
            return HarnessResult(ok=False, engine_path=ENGINE_REACT, reason="disabled",
                                 error="disabled by PANOPTES_AGENT_RUNTIME=off",
                                 run_id=run_id, sdk_version=self.sdk_version)
        if not self.ensure_sdk():
            self._failed += 1
            self._last_error = self.import_error
            _finish("failed", f"sdk_unavailable: {self.import_error}")
            return HarnessResult(ok=False, engine_path=ENGINE_FALLBACK,
                                 reason="sdk_unavailable", error=self.import_error,
                                 run_id=run_id, sdk_version=self.sdk_version)

        trace: list[dict] = []
        tools: dict[str, Any] = {}
        agent: Any = None
        usage_event: Any = None
        usage_cb: Any = None
        usage_sink = {"input_tokens": 0, "output_tokens": 0, "available": False,
                      "model_calls": 0}
        arm = resolve_ablation_arm(req.ablation_arm)
        from .rails import RailTraceEmitter

        emitter = req.rail_trace_emitter or RailTraceEmitter()
        with self._sem:
            attempt = 0
            while attempt < 3:
                attempt += 1
                agent = None
                usage_event = None
                usage_cb = None
                tools = {}
                try:
                    req.budget.check_deadline()
                    req.budget.begin_iteration()
                    self.ensure_runner()
                    agent, tools, _registered = self._build_agent(req, run_id, trace)
                    usage_event, usage_cb = self._attach_usage_callback(agent, usage_sink)
                    effective_q = req.query
                    _dyn = str(getattr(req, "dynamic_context", "") or "").strip()
                    if _dyn and not getattr(agent, "_panoptes_dyn_delivered", False):
                        effective_q = f"{req.query}\n\n{_dyn}" if req.query else _dyn
                    out = self._loop.submit(
                        self._run_coro(agent, effective_q, f"panoptes-{req.role}-{run_id}"),
                        timeout=max(0.1, req.budget.remaining_s()),
                    )
                    answer = self.text_of(out).strip()
                    # SDK 迭代触顶时返回 {"output": "Max iterations reached without
                    # completion", "result_type": "error"}。旧判断只匹配 "maximum
                    # iterations"，与 SDK 实际措辞 "Max iterations reached" 失配，
                    # 错误串会被当成正常答案流入 claim/复核管线（2026-11-20 修）。
                    result_type = str(out.get("result_type") or "") if isinstance(out, dict) else ""
                    low = answer.lower()
                    hit_iteration_cap = "maximum iterations" in low or "max iterations" in low
                    if not answer or hit_iteration_cap or result_type == "error":
                        fallback_ans = str(
                            usage_sink.get("last_content")
                            or usage_sink.get("last_reasoning")
                            or ""
                        ).strip()
                        # 058 P0：触顶/错误不得伪装 ok=True。旧代码拿 last_content（可能是
                        # 带工具调用的中间前导语）覆盖成成功终答，泄漏内部重试话术。
                        # 改为诚实 raise BudgetExceeded（ok=False），前导语仅作降级文本进 error。
                        if hit_iteration_cap:
                            raise BudgetExceeded("iterations", fallback_ans or answer)
                        if result_type == "error":
                            raise BudgetExceeded(
                                "incomplete",
                                fallback_ans or answer or "ReAct stopped without a final answer")
                        if fallback_ans:
                            answer = fallback_ans
                    if not answer:
                        raise RuntimeError("SDK returned an empty answer")
                    if usage_sink["available"]:
                        usage = {"input_tokens": usage_sink["input_tokens"],
                                 "output_tokens": usage_sink["output_tokens"],
                                 "model_calls": int(usage_sink.get("model_calls", 0))}
                        available = True
                    else:
                        usage, available = self.usage_of(out)
                        if available:
                            # 051 L0.2：SDK 最终结果带 usage 时同样暴露主循环调用计数。
                            usage["model_calls"] = int(usage_sink.get("model_calls", 0))
                    req.budget.observe_model(
                        usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                        available=available)
                    if not available:
                        usage = {"input_tokens": 0, "output_tokens": 0,
                                 "usage_available": False}
                    else:
                        usage["usage_available"] = True
                    latency = round((time.time() - t0) * 1000, 1)
                    if log is not None:
                        try:
                            log.step(run_id, kind="model", name=req.model,
                                     status="ok", latency_ms=latency,
                                     cost_kind="model",
                                     cost_tokens=int(usage.get("input_tokens", 0)),
                                     summary=f"{len(answer)} chars",
                                     payload={"usage_available": available, "ablation_arm": arm})
                        except Exception:
                            pass
                    self._ok += 1
                    self._last_latency_ms = latency
                    self._last_error = ""
                    _finish("succeeded", usage=usage)
                    return HarnessResult(
                        ok=True, text=answer, engine_path=ENGINE_REACT,
                        tool_trace=trace, run_id=run_id, usage=usage,
                        latency_ms=int(latency), sdk_version=self.sdk_version,
                        ablation_arm=arm, rail_events=emitter.snapshot())
                except concurrent.futures.TimeoutError:
                    timeout_usage = _usage_from_sink(usage_sink)
                    self._failed += 1
                    self._last_error = "agent timeout"
                    _finish("failed", "timeout", usage=timeout_usage)
                    return HarnessResult(
                        ok=False, engine_path=ENGINE_REACT, reason="timeout",
                        error="ReAct loop timed out", tool_trace=trace, run_id=run_id,
                        usage=timeout_usage,
                        latency_ms=int((time.time() - t0) * 1000),
                        sdk_version=self.sdk_version)
                except BudgetExceeded as exc:
                    budget_usage = _usage_from_sink(usage_sink)
                    self._failed += 1
                    self._last_error = str(exc)
                    _finish("failed", f"budget_exceeded: {exc.code}", usage=budget_usage)
                    return HarnessResult(
                        ok=False, engine_path=ENGINE_REACT, reason="budget_exceeded",
                        error=f"{exc.code}: {exc}", tool_trace=trace, run_id=run_id,
                        usage=budget_usage,
                        latency_ms=int((time.time() - t0) * 1000),
                        sdk_version=self.sdk_version)
                except Exception as exc:
                    # 060：参数兼容探测（thinking/temperature/top_p）——尚无任何成功
                    # 模型调用时被拒，学习并去掉对应参数重发；每类参数至多学习一次，
                    # 兼容重试至多 2 次（采样 + thinking），绝不无限循环，
                    # 也绝不在已取证后静默改参数重跑。
                    if int(usage_sink.get("model_calls", 0) or 0) == 0:
                        learned = False
                        if (self._mentions_thinking_error(exc)
                                and req.model not in self._thinking_unsupported):
                            self._thinking_unsupported.add(req.model)
                            learned = True
                        if ((self._mentions_temperature_error(exc)
                             or self._mentions_top_p_error(exc))
                                and req.model not in self._temperature_unsupported):
                            self._temperature_unsupported.add(req.model)
                            learned = True
                        if learned and attempt < 3:
                            continue
                    self._failed += 1
                    err = redact(f"{type(exc).__name__}: {exc}")[:300]
                    self._last_error = err
                    _finish("failed", err)
                    return HarnessResult(
                        ok=False, engine_path=ENGINE_REACT, reason="failed", error=err,
                        tool_trace=trace, run_id=run_id,
                        latency_ms=int((time.time() - t0) * 1000),
                        sdk_version=self.sdk_version)
                finally:
                    if usage_cb is not None and agent is not None:
                        async def _unregister(
                            _ag: Any = agent,
                            _ev: Any = usage_event,
                            _cb: Any = usage_cb,
                        ) -> None:
                            await _ag.agent_callback_manager.unregister(_ev, _cb)

                        try:
                            self._loop.submit(_unregister(), timeout=5)
                        except Exception:
                            pass
                    if agent is not None and getattr(agent, "_panoptes_tail_vwm_ref", ""):
                        from .visual_working_memory import unregister_memory_processor

                        unregister_memory_processor(getattr(agent, "_panoptes_tail_vwm_ref", ""))
                    if tools:
                        from openjiuwen.core.runner import Runner

                        for fn in tools.values():
                            try:
                                Runner.resource_mgr.remove_tool(fn.card.id)
                            except Exception:
                                pass

    def status(self, db: Any = None, *, tenant_id: str = "", user_id: str = "") -> dict:
        self.ensure_sdk()
        roles = self.registry.snapshot()
        result = {
            "runtime": (ENGINE_REACT if self.available else
                        ("not_loaded" if self.available is None else "unavailable")),
            "mode": self.mode,
            "sdk_version": self.sdk_version,
            "import_error": self.import_error,
            "runner_started": self._runner_started,
            "loop_thread": bool(self._loop._thread and self._loop._thread.is_alive()),
            "runs": self._runs, "ok": self._ok, "failed": self._failed,
            "last_error": self._last_error,
            "last_latency_ms": self._last_latency_ms,
            "roles": roles["roles"],
        }
        if db is not None:
            try:
                log = DbRunLog(db)
                result["runs_by_role"] = {
                    role["role"]: log.counts(
                        role["role"], tenant_id=tenant_id, user_id=user_id)
                    for role in roles["roles"]}
            except Exception:
                pass
        return result


class ContextBuilder:
    """把历史消息按窗口策略拼成提示词片段（供调用方复用）。"""

    def __init__(self, window: ContextWindow | None = None) -> None:
        self.window = window or ContextWindow()

    def render(self, history: list[dict] | None, lang: str = "zh") -> str:
        return self.window.render(history, lang)

    @staticmethod
    def key(tenant_id: str, user_id: str, *, conversation_id: str = "",
            task_id: str = "") -> SessionKey:
        return SessionKey(tenant_id=tenant_id, user_id=user_id,
                          conversation_id=conversation_id, task_id=task_id)
