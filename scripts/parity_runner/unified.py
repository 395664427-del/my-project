"""Direct PanoptesAgentRuntime.run invocation construction for unified parity.

The CLI and tests construct/validate arguments only. Real ReAct execution remains
blocked until the outer runner's full enforcement gates are implemented.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
import ast
import contextlib

from .acceptance import build_tool_execution_policy
from .common import RunnerError, canonical_sha256, require, valid_id


@dataclass(frozen=True)
class UnifiedInvocation:
    run_kwargs: dict[str, Any]
    settings_overrides: dict[str, Any]
    prompt_sha256: str
    tool_defaults: dict[str, Any]

    def sanitized(self) -> dict[str, Any]:
        """Never serialize text/history/prompt; expose only argument shape and hashes."""
        return {
            "entrypoint": "PanoptesAgentRuntime.run",
            "answer_with_fallback": False,
            "second_turn": False,
            "run_positional_arguments": ["db", "settings", "box"],
            "run_keyword_arguments": {
                "tenant_id": self.run_kwargs["tenant_id"],
                "user_id": self.run_kwargs["user_id"],
                "profile_id": self.run_kwargs["profile_id"],
                "lang": self.run_kwargs["lang"],
                "history": None,
                "context": {
                    "video_id": self.run_kwargs["context"]["video_id"],
                    "video_ids": list(self.run_kwargs["context"]["video_ids"]),
                    "fresh_independent": True,
                    "prior_coverage": None,
                },
                "conversation_id": self.run_kwargs["conversation_id"],
                "timeout_s": self.run_kwargs["timeout_s"],
                "tool_execution_policy": self.run_kwargs["tool_execution_policy"],
                "text_sha256": self.prompt_sha256,
            },
            "settings_overrides": dict(self.settings_overrides),
            "preplan_model_calls": 0,
            "preplan_proof": "query_time.explicit_seconds(prompt) is non-empty; PanoptesAgentRuntime uses the same predicate to skip _evidence_plan_hint",
            "tool_defaults": dict(self.tool_defaults),
            "prompt_persisted": False,
        }


def build_unified_invocation(unit: dict[str, Any], *, tenant_id: str, user_id: str,
                             profile_id: str, video_id: str,
                             conversation_id: str) -> UnifiedInvocation:
    require(unit.get("unit_id") == "unified_dialogue", "UNIFIED_UNIT_REQUIRED",
            "只能为 unified_dialogue 构造直接 runtime 调用。",
            "Only unified_dialogue can construct the direct runtime invocation.")
    for name, value in (("tenant_id", tenant_id), ("user_id", user_id),
                        ("profile_id", profile_id), ("video_id", video_id),
                        ("conversation_id", conversation_id)):
        require(valid_id(value), "UNIFIED_ID_REQUIRED",
                f"unified 需要有效 {name}。", f"Unified requires a valid {name}.")
    parameters = (unit.get("execution") or {}).get("parameters") or {}
    prompt = parameters.get("user_prompt")
    require(isinstance(prompt, str) and prompt.strip(), "UNIFIED_PROMPT_MISSING",
            "当前 preflight 缺少 unified user_prompt。",
            "The current preflight lacks the unified user_prompt.")
    from panoptes.agent import query_time

    require(bool(query_time.explicit_seconds(prompt)), "UNIFIED_PREPLAN_ZERO_NOT_PROVEN",
            "unified 未能用 runtime 同一谓词证明 pre-plan=0。",
            "Unified pre-plan=0 is not proven by the runtime's own explicit-seconds predicate.")
    policy = build_tool_execution_policy(unit)
    timeout_s = parameters.get("run_timeout_s")
    require(isinstance(timeout_s, (int, float)) and not isinstance(timeout_s, bool)
            and 0 < timeout_s <= 130,
            "UNIFIED_TIMEOUT_INVALID", "unified wall timeout 必须在 (0,130]。",
            "The unified wall timeout must be in (0, 130].")
    settings = {
        "agent_max_iterations": parameters["agent_max_iterations"],
        "agent_max_tool_calls": parameters["agent_max_tool_calls"],
        "agent_max_evidence_calls": parameters["agent_max_evidence_calls"],
        "agent_evidence_frames": parameters["agent_evidence_frames"],
        "agent_evidence_frames_max": parameters["agent_evidence_frames_max"],
        "agent_timeout_s": timeout_s,
        "agent_react_plan": True,
        "agent_general_tools": False,
        "agent_web_search": False,
        "agent_web_fetch": False,
    }
    kwargs = {
        "tenant_id": tenant_id,
        "user_id": user_id,
        "profile_id": profile_id,
        "lang": "zh",
        "text": prompt,
        "history": None,
        "context": {
            "video_id": video_id,
            "video_ids": [video_id],
            "fresh_independent": True,
            "prior_coverage": None,
        },
        "conversation_id": conversation_id,
        "timeout_s": timeout_s,
        "tool_execution_policy": policy,
    }
    defaults = {
        "inspect_video_window": {
            "fps": parameters["inspect_fps"],
            "max_frames": parameters["agent_evidence_frames_max"],
            "require_direct_visual": True,
        },
        "crop_window": {
            "window_s": list(parameters["crop_window_s"]),
            "model_calls": parameters["crop_model_calls"],
            "source_frames_cap": parameters["crop_source_frames"],
        },
    }
    return UnifiedInvocation(kwargs, settings, canonical_sha256(prompt), defaults)


def static_preplan_calls(source: str) -> list[dict[str, Any]]:
    """Report pre-ReAct planning calls in PanoptesAgentRuntime.run without executing it."""
    tree = ast.parse(source)
    runtime = next((node for node in tree.body if isinstance(node, ast.ClassDef)
                    and node.name == "PanoptesAgentRuntime"), None)
    if runtime is None:
        return [{"error": "RUNTIME_CLASS_MISSING"}]
    run = next((node for node in runtime.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == "run"), None)
    if run is None:
        return [{"error": "RUNTIME_RUN_MISSING"}]
    names = {"_evidence_plan_hint", "_plan_block", "heuristic_plan"}
    findings: list[dict[str, Any]] = []
    for node in ast.walk(run):
        if not isinstance(node, ast.Call):
            continue
        function = node.func
        name = function.id if isinstance(function, ast.Name) else (
            function.attr if isinstance(function, ast.Attribute) else "")
        if name in names:
            findings.append({"call": name, "line": node.lineno})
    return findings


@contextlib.contextmanager
def preplan_guard(runtime_module: Any):
    """Runtime fail-closed guard: preplan hooks cannot call a model before ReAct."""
    names = ("_evidence_plan_hint", "_plan_block")
    originals = {name: getattr(runtime_module, name, None) for name in names}

    def denied(*args, **kwargs):
        raise RunnerError("UNIFIED_PREPLAN_NOT_ZERO",
                          "检测到 ReAct 前的规划模型调用，已拒绝。",
                          "A planning model call before ReAct was detected and denied.")

    for name in names:
        if originals[name] is not None:
            setattr(runtime_module, name, denied)
    plan_tools = getattr(runtime_module, "plan_tools", None)
    original_heuristic = getattr(plan_tools, "heuristic_plan", None)
    if original_heuristic is not None:
        plan_tools.heuristic_plan = denied
    try:
        yield
    finally:
        for name, original in originals.items():
            if original is not None:
                setattr(runtime_module, name, original)
        if original_heuristic is not None:
            plan_tools.heuristic_plan = original_heuristic


def run_with_preplan_guard(runtime: Any, runtime_module: Any, db: Any, settings: Any,
                           box: Any, invocation: UnifiedInvocation) -> Any:
    """Execute exactly one direct run inside the preplan guard (used by offline tests)."""
    for key, value in invocation.settings_overrides.items():
        setattr(settings, key, value)
    with preplan_guard(runtime_module):
        return runtime.run(db, settings, box, **invocation.run_kwargs)


def execute_unified_invocation(runtime: Any, db: Any, settings: Any, box: Any,
                               invocation: UnifiedInvocation, *,
                               full_enforcement_ready: bool = False) -> Any:
    """Call runtime.run directly, never answer_with_fallback or a second turn.

    This function defaults to fail-closed even for a supplied runtime. The CLI does
    not expose a bypass for ``full_enforcement_ready``.
    """
    from .readiness import enforcement_blockers

    if not full_enforcement_ready or enforcement_blockers():
        raise RunnerError(
            "UNIFIED_ENFORCEMENT_BLOCKED",
            "unified 全部执行门未封口，拒绝启动 ReAct。",
            "Unified enforcement is incomplete; ReAct execution is denied.",
        )
    if runtime is None or runtime.__class__.__name__ != "PanoptesAgentRuntime":
        raise RunnerError(
            "REAL_RUNTIME_REQUIRED",
            "只接受真实 PanoptesAgentRuntime，禁止 mock/Stub/fallback。",
            "Only the real PanoptesAgentRuntime is accepted; mocks/stubs/fallbacks are forbidden.",
        )
    from panoptes.agent import agent_runtime

    return run_with_preplan_guard(runtime, agent_runtime, db, settings, box, invocation)
