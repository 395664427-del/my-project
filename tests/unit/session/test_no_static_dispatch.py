"""043 T050: no pre-ReAct planner, fixed sequence or second answer executor."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent import agent_runtime, assistant, core, planning, skills
from panoptes.agent.confirmation import ConfirmationError
from panoptes.agent.agent_runtime import PanoptesAgentRuntime
from panoptes.agent.assistant import Reply
from panoptes.agent.harness import HarnessResult
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

ROOT = Path(__file__).resolve().parents[3]
RUNTIME_PATH = ROOT / "src/panoptes/agent/agent_runtime.py"
SESSION_PATHS = (
    ROOT / "src/panoptes/agent/session/runtime.py",
    ROOT / "src/panoptes/agent/session/invocation.py",
)
CORE_PATH = ROOT / "src/panoptes/agent/core.py"
DISPATCH_PATH = ROOT / "src/panoptes/agent/loop/dispatch.py"
PLANNING_PATH = ROOT / "src/panoptes/agent/planning.py"


def _architecture_gate():
    path = ROOT / "scripts/check_session_architecture.py"
    spec = importlib.util.spec_from_file_location("t050_session_architecture", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _function(source: str, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    return None


def test_preplanner_symbols_and_fixed_prompt_sequence_are_removed() -> None:
    source = RUNTIME_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    function_names = {node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert "_evidence_plan_hint" not in function_names
    assert "_plan_block" not in function_names
    assert not any(
        isinstance(node, ast.Import)
        and any(alias.name == "plan_tools" or alias.name.endswith(".plan_tools") for alias in node.names)
        for node in ast.walk(tree)
    ), "PanoptesAgentRuntime must not import the old pre-ReAct planning library"

    gate = _architecture_gate()
    relative = "src/panoptes/agent/agent_runtime.py"
    findings = gate.scan_source(source, relative)
    assert not [item for item in findings if item.rule == "react_pre_planner"]
    assert not [item for item in findings if item.rule == "fixed_prompt_tool_sequence"]


def test_session_adapter_has_no_static_empty_args_or_planner_unit() -> None:
    gate = _architecture_gate()
    forbidden = {"static_empty_args", "react_pre_planner", "planner_unit", "fixed_prompt_tool_sequence"}
    for path in SESSION_PATHS:
        findings = gate.scan_source(
            path.read_text(encoding="utf-8"),
            str(path.relative_to(ROOT)),
        )
        assert not [item for item in findings if item.rule in forbidden], (
            path.name,
            [item.as_dict() for item in findings if item.rule in forbidden],
        )


def test_panoptes_run_has_zero_pre_react_model_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """An available evidence tool must not cause a model call before HarnessRuntime.run."""

    import panoptes.llm.client as llm_client

    planner_calls: list[str] = []
    react_calls = []

    class PlannerClient:
        def __init__(self, *args, **kwargs):
            planner_calls.append("pre-react")

        def call_text(self, *args, **kwargs):
            body = {
                "complexity": "deep",
                "steps": [{"tool": "zoom", "t0": 0, "t1": 2, "why": "legacy"}],
            }
            return SimpleNamespace(ok=True, text=json.dumps(body))

    monkeypatch.setattr(llm_client, "LLMClient", PlannerClient)
    monkeypatch.setattr(
        agent_runtime.modelconfig,
        "resolve",
        lambda *args, **kwargs: Resolved(
            source="test",
            base_url="https://models.example.test/v1",
            api_key="test-key",
            models=["fake-model"],
            fast_model="fake-model",
            strong_model="fake-model",
            vision=True,
        ),
    )
    monkeypatch.setattr(agent_runtime.modelconfig, "validate_endpoint", lambda *args: "")
    monkeypatch.setattr(
        agent_runtime,
        "_make_tools",
        lambda *args, **kwargs: {"inspect_video_window": object()},
    )
    monkeypatch.setattr(
        skills,
        "prompt_section",
        lambda *args, **kwargs: {},
    )

    settings = SimpleNamespace(
        agent_runtime="openjiuwen",
        agent_concurrency=1,
        agent_verify_ssl=False,
        agent_timeout_s=5,
        agent_max_evidence_calls=3,
        agent_max_tool_calls=6,
        agent_max_iterations=6,
    )
    runtime = PanoptesAgentRuntime(settings)
    monkeypatch.setattr(runtime, "_ensure_sdk", lambda: True)

    def run_react(request):
        react_calls.append(request)
        return HarnessResult(
            ok=True,
            text="react answer",
            engine_path="openjiuwen.ReActAgent",
            usage={"input_tokens": 10, "output_tokens": 3},
        )

    monkeypatch.setattr(runtime.harness, "run", run_react)
    reply = runtime.run(
        None,
        settings,
        None,
        tenant_id="tenant_test",
        user_id="user_test",
        profile_id="",
        lang="en",
        text="investigate the video",
        context={},
    )

    assert reply.ok
    assert len(react_calls) == 1, "exactly one authoritative ReAct execution"
    assert planner_calls == [], "no Planner/LLM call may precede that ReAct execution"
    assert reply.plan == {}, "no precomputed plan is exposed as this turn's execution plan"
    assert "Evidence plan proposed" not in react_calls[0].system_prompt


def test_answer_with_fallback_never_starts_a_second_model_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    second_answers = []

    def forbidden_second_answer(*args, **kwargs):
        second_answers.append((args, kwargs))
        return Reply(ok=True, text="second answer", engine="chat.completion")

    monkeypatch.setattr(assistant, "answer", forbidden_second_answer)
    react_failure = Reply(
        ok=False,
        reason="timeout",
        error="ReAct loop timed out",
        engine="openjiuwen.ReActAgent",
    )

    class FailedRuntime:
        def run(self, *args, **kwargs):
            return react_failure

    output = agent_runtime.answer_with_fallback(
        FailedRuntime(),
        None,
        None,
        None,
        user_id="user_test",
        tenant_id="tenant_test",
        profile_id="",
        lang="en",
        context={},
        conversation_id="conversation_test",
        text="question",
        history=[],
    )
    assert output is react_failure, "preserve the honest ReAct failure for the Session/core adapter"
    assert second_answers == []

    missing = agent_runtime.answer_with_fallback(
        None,
        None,
        None,
        None,
        user_id="user_test",
        tenant_id="tenant_test",
        profile_id="",
        lang="en",
        context={},
        conversation_id="conversation_test",
        text="question",
        history=[],
    )
    assert not missing.ok
    assert missing.engine == "openjiuwen.ReActAgent"
    assert second_answers == []


def test_answer_with_fallback_success_is_the_same_react_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        assistant,
        "answer",
        lambda *args, **kwargs: pytest.fail("second answer executor must remain uncalled"),
    )
    success = Reply(
        ok=True,
        text="react answer",
        engine="openjiuwen.ReActAgent",
        tool_trace=[{"tool": "detect_window"}],
    )

    class SuccessfulRuntime:
        def run(self, *args, **kwargs):
            return success

    assert (
        agent_runtime.answer_with_fallback(
            SuccessfulRuntime(),
            None,
            None,
            None,
            user_id="user_test",
            tenant_id="tenant_test",
            profile_id="",
            lang="en",
            context={},
            conversation_id="conversation_test",
            text="question",
            history=[],
        )
        is success
    )


def test_core_has_no_legacy_route_or_evidence_clearing() -> None:
    source = CORE_PATH.read_text(encoding="utf-8")
    handle = _function(source, "handle_turn")
    assert handle is not None
    called = {
        node.func.id
        for node in ast.walk(handle)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert called.isdisjoint({
        "plan_for", "_recipe_for", "_generic_steps", "_deep_reasoning",
        "_vision_observations", "_run_multi_video_loop",
    })
    assert "run_plan" not in ast.unparse(handle)
    assert "dispatch_mod.dispatch" not in ast.unparse(handle)
    gate = _architecture_gate()
    findings = gate.scan_source(source, "src/panoptes/agent/core.py")
    forbidden = {
        "shape_execution_branch",
        "intent_execution_branch",
        "accept_evidence_clear",
        "degraded_evidence_clear",
    }
    assert not [item for item in findings if item.rule in forbidden]
    # Compatibility labels are computed only after the Session has executed.
    body = ast.unparse(handle)
    assert body.index("service.turn(") < body.index("_legacy_level(")


def test_dispatch_has_zero_static_ops_and_confirmation_is_per_invocation() -> None:
    source = DISPATCH_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    assert not any(
        isinstance(node, ast.ImportFrom) and node.module in {"intent", "question_facts"}
        for node in ast.walk(tree)
    )
    gate = _architecture_gate()
    findings = gate.scan_source(source, "src/panoptes/agent/loop/dispatch.py")
    forbidden = {"static_empty_args", "intent_execution_branch", "shape_execution_branch"}
    assert not [item for item in findings if item.rule in forbidden]
    fast = core.dispatch_mod.dispatch(core.dispatch_mod.TurnContext(
        question="完整报告并提交分析",
        video_count=1,
        requested="A3",
        reasoning="off",
    ))
    deep = core.dispatch_mod.dispatch(core.dispatch_mod.TurnContext(
        question="第 2 秒有没有接触？",
        video_count=2,
        requested="A2",
        reasoning="deep",
        force_deep=True,
    ))
    assert fast.tools == deep.tools == ()
    assert fast.ops == deep.ops == ()
    assert not fast.requires_confirmation and not deep.requires_confirmation
    assert fast.cost_hint["budget_preset"] == "fast"
    assert deep.cost_hint["budget_preset"] == "thorough"
    assert fast.cost_hint["confirmation_scope"] == "tool_invocation"


def test_recipe_planner_symbols_and_static_plan_persistence_are_removed(tmp_path: Path) -> None:
    source = PLANNING_PATH.read_text(encoding="utf-8")
    names = {
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    assert {"plan_for", "_recipe_for", "_generic_steps"}.isdisjoint(names)
    db = Database(tmp_path / "static-plan-rejected.db")
    with pytest.raises(ConfirmationError):
        planning.persist_plan(
            db,
            {
                "plan_id": "plan_static",
                "run_id": "run_static",
                "level": "A3",
                "recipe_id": "traffic.quick.v1",
                "steps": [],
            },
            tenant_id="tenant_test",
            user_id="user_test",
        )
    assert planning.get_plan(db, "tenant_test", "user_test", "plan_static") is None


def _specific_invocation_plan(*, invocation_id: str = "call_specific_1") -> dict:
    return planning.tool_invocation_plan(
        {
            "invocation_id": invocation_id,
            "question_id": "q_turn_1",
            "capability_id": "run_pipeline",
            "arguments": {"video_id": "video_1", "window": [0.0, 2.0]},
            "why": {"zh": "需要这个具体管线调用。", "en": "This specific pipeline call is needed."},
            "expected_evidence_gain": {
                "zh": "获得测量和报告产物。",
                "en": "Obtain measurements and the report artifact.",
            },
            "estimated_usage": {"model_calls": 2, "input_tokens": 1000},
            "coverage_intent": [{"partition": "inspected", "window": [0.0, 2.0]}],
            "permission": "spend",
            "confirmation": {"required": True, "status": "pending"},
            "working_set_revision": 1,
        },
        plan_id="plan_specific_1",
        run_id="run_specific_1",
        conversation_id="conversation_specific",
        scope={"video_ids": ["video_1"]},
    )


def test_specific_invocation_is_the_only_confirmation_subject(tmp_path: Path) -> None:
    db = Database(tmp_path / "invocation-confirmation.db")
    plan = _specific_invocation_plan()
    planning.persist_plan(db, plan, tenant_id="tenant_test", user_id="user_test")
    confirmation = planning.issue_confirmation(
        db,
        plan,
        tenant_id="tenant_test",
        user_id="user_test",
        secret=b"unit-test-confirmation-secret",
    )
    approved = planning.confirm_plan(
        db,
        tenant_id="tenant_test",
        user_id="user_test",
        plan_id=plan["plan_id"],
        token=confirmation["confirmation_token"],
        secret=b"unit-test-confirmation-secret",
    )
    assert approved["kind"] == "tool_invocation"
    assert approved["tool_invocation"]["invocation_id"] == "call_specific_1"
    assert approved["tool_invocation"]["arguments"] == plan["tool_invocation"]["arguments"]
    assert approved["tool_invocation"]["confirmation"]["status"] == "approved"
    assert "steps" not in approved and "recipe_id" not in approved and "level" not in approved


def test_replan_requires_a_new_concrete_invocation_id() -> None:
    plan = _specific_invocation_plan()
    with pytest.raises(ConfirmationError):
        planning.replan(plan, {}, reason="same invocation cannot be revised in place")
    revised = planning.replan(
        plan,
        {"tool_invocation": {
            **plan["tool_invocation"],
            "invocation_id": "call_specific_2",
        }},
        reason="provider returned a new invocation revision",
    )
    assert revised["tool_invocation"]["invocation_id"] == "call_specific_2"
    assert revised["status"] == "awaiting_confirmation"
