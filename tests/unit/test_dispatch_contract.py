"""043 T052/T145: dispatch is only a budget/delivery projection.

It deliberately emits no tools, operations, shapes or confirmations.  The
authoritative InvestigationSession/ReAct chooses each concrete invocation after
an actual observation.  These tests replace the pre-cutover static tool-plan
assertions; they do not weaken the no-second-executor gate.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from panoptes.agent.loop.dispatch import (
    OPS,
    MISMATCH_CATEGORIES,
    Projection,
    RunPlan,
    TurnContext,
    classify_mismatch,
    dispatch,
)

TEMPLATES: tuple[str, ...] = (
    "", "你好", "你是谁", "你能做什么", "帮我写一份事故责任认定",
    "这个视频的时长是多少？", "去找红色毛衣的视频", "看看第 12 秒的画面",
    "这个视频里发生了什么？", "这个视频里有没有发生事故？",
    "给我这份视频的完整报告", "对这两个视频做对比调查", "把告警置为已处理",
    "分析这个视频的安全风险", "你对 AR HUD 有什么看法",
    "对这个视频做深度分析", "我要全流程分析", "随便聊聊",
    "这个视频里有人摔倒了吗", "检索一下上周的事故报告",
)


def _cases() -> list[tuple[str, int, str, str, bool]]:
    return [
        (text, video_count, requested, reasoning, observe_agent)
        for text in TEMPLATES
        for video_count in (0, 1, 2)
        for requested in ("", "A2", "A3", "A4")
        for reasoning in ("auto", "deep")
        for observe_agent in (False, True)
    ]


def test_every_template_is_only_a_budget_projection() -> None:
    cases = _cases()
    assert len(cases) >= 100
    for text, video_count, requested, reasoning, observe_agent in cases:
        context = TurnContext(question=text, video_count=video_count,
                              requested=requested, reasoning=reasoning,
                              observe_agent=observe_agent)
        plan = dispatch(context, Projection(coverage_level="indexed",
                                            capacities=("vision", "index")))
        assert plan.tools == () and plan.ops == (), (text, plan.tools)
        assert plan.shape == ""
        assert plan.requires_confirmation is False
        assert plan.cost_hint.get("calls") is not None and plan.cost_hint["calls"] >= 0
        assert plan.reason_codes == ("session_facade", "confirmation_per_invocation")
        assert len(plan.reasons) == len(plan.reason_codes)
        for reason in plan.reasons:
            assert reason["zh"] and reason["en"], reason


def test_dispatch_does_not_import_or_touch_core() -> None:
    source = (Path(__file__).resolve().parents[2] / "src" / "panoptes" / "agent"
              / "loop" / "dispatch.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported.append(str(node.module or ""))
        elif isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
    assert not any(module == "core" or module.endswith(".core") or module.endswith("agent")
                   for module in imported), imported
    calls = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            calls.add(func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", ""))
    assert "handle_turn" not in calls, calls
    first = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                 video_count=1, observe_agent=True))
    second = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                  video_count=1, observe_agent=True))
    assert first.to_dict() == second.to_dict()
    assert first.tools == () and first.reason_codes == (
        "session_facade", "confirmation_per_invocation")


def test_explicit_selectors_and_depth_only_change_budget_metadata() -> None:
    deep = dispatch(TurnContext(question="对这个视频做深度分析", video_count=1,
                                force_deep=True))
    assert deep.ops == ()
    assert deep.cost_hint["budget_preset"] == "thorough"
    assert deep.cost_hint["calls"] == 16

    explicit = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                    video_count=1, observe_agent=True,
                                    requested="A4"))
    assert explicit.ops == ()
    assert explicit.legacy_label == "A2"  # single video; selector is not execution


def test_projection_does_not_change_tool_identity_or_outputs() -> None:
    context = TurnContext(question="给我截图", video_count=1)
    ready = dispatch(context, Projection(coverage_level="indexed",
                                         capacities=("vision", "index"),
                                         recipe_available=True))
    gap = dispatch(context, Projection(coverage_level="none",
                                       capacities=("index",),
                                       recipe_available=False))
    assert ready.outputs == gap.outputs == ("answer", "screenshots")
    assert ready.tools == gap.tools == ()
    assert ready.reason_codes == gap.reason_codes


def test_legacy_label_is_derived_output_only() -> None:
    plan = dispatch(TurnContext(question="这个视频里发生了什么？", video_count=1))
    assert plan.legacy_label == "A2"
    assert "level" not in plan.to_dict()
    assert plan.to_dict()["legacy_label"] == "A2"
    multi = dispatch(TurnContext(question="对比这两段视频", video_count=2))
    assert multi.legacy_label == "A4"


def test_mismatch_classification_is_total_and_covers_categories() -> None:
    context = TurnContext(question="这个视频里有没有发生事故？", video_count=1,
                          requested="A4", observe_agent=True, reasoning="deep")
    assert classify_mismatch("A2", "A2", context) == ""
    for plan, oracle in (("A4", "A0"), ("A0", "A2"), ("A3", "A2")):
        got = classify_mismatch(plan, oracle, context)
        assert got in MISMATCH_CATEGORIES and got != "unclassified", (plan, oracle)
    assert classify_mismatch("A1", "A4", TurnContext(question="x")) in MISMATCH_CATEGORIES


def test_context_and_plan_validation() -> None:
    # Unknown legacy selectors are ignored, not used as execution gates.
    assert TurnContext(question="x", requested="A9").explicit_pipeline is False
    assert TurnContext(question="x", video_count=-3).video_count == 0
    assert RunPlan().tools == () and RunPlan().legacy_label == "A2"
    assert OPS == ()
