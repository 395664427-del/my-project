"""T145 / v3：分发契约 = 工具计划（没有档位、没有词表、没有意图 → 路径）。

保留的历史回归（换成工具断言）：

- 深析措辞 → 管线工具集（`analysis.deep`），而不是"自动升 A3"；
- 开放问题 → 有界取证工具集，且理由码还在；
- 显式选择器 A4 优先于开放问题降档；
- 无视频的开放问题不会凭空看片（只给 answer/clarify）；
- 投影只改工具集与理由，不改执行分支结构。
"""

from __future__ import annotations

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
    "",
    "你好",
    "你是谁",
    "你能做什么",
    "帮我写一份事故责任认定",
    "这个视频的时长是多少？",
    "去找红色毛衣的视频",
    "看看第 12 秒的画面",
    "这个视频里发生了什么？",
    "这个视频里有没有发生事故？",
    "给我这份视频的完整报告",
    "对这两个视频做对比调查",
    "把告警置为已处理",
    "分析这个视频的安全风险",
    "你对 AR HUD 有什么看法",
    "对这个视频做深度分析",
    "我要全流程分析",
    "随便聊聊",
    "这个视频里有人摔倒了吗",
    "检索一下上周的事故报告",
)


def _cases() -> list[tuple[str, int, str, str, bool]]:
    cases: list[tuple[str, int, str, str, bool]] = []
    for text in TEMPLATES:
        for video_count in (0, 1, 2):
            for requested in ("", "A2", "A3", "A4"):
                for reasoning in ("auto", "deep"):
                    for observe_agent in (False, True):
                        cases.append((text, video_count, requested, reasoning, observe_agent))
    return cases


def test_plan_structure_over_synthetic_grid() -> None:
    cases = _cases()
    assert len(cases) >= 100
    seen_shapes: set[str] = set()
    for text, video_count, requested, reasoning, observe_agent in cases:
        context = TurnContext(question=text, video_count=video_count,
                              requested=requested, reasoning=reasoning,
                              observe_agent=observe_agent)
        plan = dispatch(context, Projection(coverage_level="indexed",
                                            capacities=("vision", "index")))
        assert plan.tools, (text, plan)
        assert set(plan.ops) <= set(OPS), (text, plan.ops)
        assert [item["name"] for item in plan.tools] == list(plan.ops)
        assert plan.cost_hint.get("calls") is not None and plan.cost_hint["calls"] >= 0
        assert plan.reason_codes and all(plan.reason_codes)
        assert len(plan.reasons) == len(plan.reason_codes)
        for reason in plan.reasons:
            assert reason["zh"] and reason["en"], reason
        # 确认要求只由工具成本/权限决定（FR-116 / SC-029）。
        assert plan.requires_confirmation == bool(
            plan.cost_hint["calls"] >= 20
            or (set(plan.ops) & {"analysis.deep", "timeline.align"}
                and plan.shape in ("pipeline", "multi")))
        seen_shapes.add(plan.shape)
    assert {"answer", "search", "observe", "pipeline", "multi"} <= seen_shapes, seen_shapes


def test_dispatch_does_not_import_or_touch_core() -> None:
    """分发层不得 import core / 调 handle_turn，否则就变成"第二套主路径"。"""
    import ast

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
    context = TurnContext(question="这个视频里有没有发生事故？", video_count=1,
                          observe_agent=True)
    first = dispatch(context, Projection())
    second = dispatch(context, Projection())
    assert first.to_dict() == second.to_dict()
    assert "open_exploration" in first.reason_codes


def test_named_regressions_in_tool_terms() -> None:
    deep = dispatch(TurnContext(question="对这个视频做深度分析", video_count=1))
    assert "analysis.deep" in deep.ops
    assert deep.requires_confirmation is True

    open_question = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                         video_count=1, observe_agent=True))
    assert set(open_question.ops) & {"video.select_frames", "tool.evidence_loop"}
    assert "open_exploration" in open_question.reason_codes

    # 显式选择器 A4 优先于开放问题降档（宪法 IX：显式请求不能被自动规则吃掉）
    explicit = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                    video_count=1, observe_agent=True,
                                    requested="A4"))
    assert "timeline.align" in explicit.ops and explicit.requires_confirmation is True

    # 报告/全流程不降档
    report = dispatch(TurnContext(question="这个视频里有没有事故？请给完整报告",
                                  video_count=1, observe_agent=True))
    assert "analysis.deep" in report.ops
    assert "open_exploration" not in report.reason_codes

    # 无视频的开放问题只做澄清/答题，不能凭空看片
    no_video = dispatch(TurnContext(question="这个视频里有没有事故？", video_count=0))
    assert set(no_video.ops) <= {"answer.direct", "answer.clarify", "video.metadata.read"}


def test_explicit_deep_mode_keeps_the_deep_budget_estimate() -> None:
    plan = dispatch(TurnContext(question="这个视频有什么风险？",
                                video_count=1, force_deep=True))
    assert "tool.evidence_loop" in plan.ops
    assert plan.cost_hint["calls"] == 12
    assert plan.cost_hint["watched_frames"] == 45


def test_projection_changes_tools_and_reasons_not_confirmation_shape() -> None:
    base = TurnContext(question="判断这个视频里有没有事故", video_count=1)
    ready = dispatch(base, Projection(coverage_level="indexed",
                                      capacities=("vision", "index"),
                                      recipe_available=True))
    gap = dispatch(base, Projection(coverage_level="none",
                                    capacities=("index",),
                                    recipe_available=False))
    assert ready.shape == gap.shape == "pipeline"
    assert "recipe_gap_possible" in gap.reason_codes
    assert "vision_missing" in gap.reason_codes
    assert "retrieval.search" in ready.ops
    assert "retrieval.search" not in gap.ops  # 无索引投影时不再声称先检索


def test_legacy_label_is_derived_output_only() -> None:
    plan = dispatch(TurnContext(question="这个视频里发生了什么？", video_count=1))
    assert plan.legacy_label == "A3"
    assert "level" not in plan.to_dict()  # 契约里没有档位，只有 legacy_label
    assert plan.to_dict()["legacy_label"] == "A3"


def test_mismatch_classification_is_total_and_covers_categories() -> None:
    context = TurnContext(question="这个视频里有没有发生事故？", video_count=1,
                          requested="A4", observe_agent=True, reasoning="deep")
    assert classify_mismatch("A2", "A2", context) == ""
    for plan, oracle in (("A4", "A0"), ("A0", "A2"), ("A3", "A2")):
        got = classify_mismatch(plan, oracle, context)
        assert got in MISMATCH_CATEGORIES and got != "unclassified", (plan, oracle)
    assert classify_mismatch("A1", "A4", TurnContext(question="x")) in MISMATCH_CATEGORIES


def test_context_and_plan_validation() -> None:
    with pytest.raises(ValueError):
        TurnContext(question="x", requested="A9")
    assert TurnContext(question="x", video_count=-3).video_count == 0
    assert RunPlan().tools == () and RunPlan().legacy_label == "A2"
