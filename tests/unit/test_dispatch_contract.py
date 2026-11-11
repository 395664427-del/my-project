"""T082 / T125：分发契约与结构不变量（A0–A4 唯一入口）。

**历史**：本文件原名 `test_dispatch_shadow.py`，在 cutover 前用
`planning.select_ladder` 作 oracle 逐条对比 960 条合成用例（14/14 真实对话一致，
见 `docs/upgrade-v2/evidence/acceptance/dispatch-compare-2026-11-10.json`）。
T123 把 `handle_turn` 切到 `dispatch()` 之后，T125 删除了旧路由与词表副本，
oracle 不再存在；**真实对话的回归改由 parity 快照守**（`scripts/parity_snapshot.py`
+ `tests/contract/test_parity_baseline.py`），本文件只保留：

1. 结构不变量：level 合法、ops/cost/reasons 齐全、确认要求与 level 一致、
   合成网格覆盖 A0–A4 全部档位；
2. 具名回归：深析措辞、开放问题降档、显式档位优先、报告不降档、无视频只看元数据；
3. 纯函数纪律：不 import core、不调 `handle_turn`、同输入两次结果一致；
4. 不一致分类器仍是全函数（分类集合不能有空档）。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop.dispatch import (
    LEVELS,
    MISMATCH_CATEGORIES,
    Projection,
    RunPlan,
    TurnContext,
    classify_mismatch,
    dispatch,
)

#: 合成问题模板：覆盖 A0–A4 各分支与边界（问候/元数据/检索/观察/事件/报告/对比/写操作/
#: 免责/产品 UI/深析措辞/开放问题/澄清/空问题）。**不是线上对话样本。**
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
            for explicit in ("", "A2", "A3", "A4"):
                for reasoning in ("auto", "deep"):
                    for observe_agent in (False, True):
                        cases.append((text, video_count, explicit, reasoning, observe_agent))
    return cases


def test_dispatch_structure_over_synthetic_grid() -> None:
    cases = _cases()
    assert len(cases) >= 100
    seen_levels: set[str] = set()
    for text, video_count, explicit, reasoning, observe_agent in cases:
        context = TurnContext(question=text, video_count=video_count,
                              explicit_mode=explicit, reasoning=reasoning,
                              observe_agent=observe_agent)
        plan = dispatch(context, Projection(coverage_level="indexed",
                                            capacities=("vision", "index")))
        seen_levels.add(plan.level)
        assert plan.level in LEVELS, (text, plan.level)
        assert plan.ops, (text, plan.level)
        assert plan.cost_hint.get("calls") is not None and plan.cost_hint["calls"] >= 0
        assert plan.reason_codes and all(plan.reason_codes)
        assert len(plan.reasons) == len(plan.reason_codes)
        for reason in plan.reasons:
            assert reason["zh"] and reason["en"], reason
        assert plan.requires_confirmation is (plan.level in ("A3", "A4"))
    # A0–A4 全部被覆盖到（不是只测了容易的那几档）
    assert seen_levels == set(LEVELS), seen_levels


def test_dispatch_does_not_import_or_touch_core() -> None:
    """分发层不得 import core / 调 handle_turn，否则就变成"第二套主路径"。"""
    from pathlib import Path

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
    # 同一输入两次调用必须完全一致（纯函数），且不依赖时间/随机。
    context = TurnContext(question="这个视频里有没有发生事故？", video_count=1,
                          observe_agent=True)
    first = dispatch(context, Projection())
    second = dispatch(context, Projection())
    assert first.to_dict() == second.to_dict()
    assert first.level == "A2" and "open_exploration" in first.reason_codes


def test_named_regressions_deep_keyword_open_question_and_explicit_priority() -> None:
    deep = dispatch(TurnContext(question="对这个视频做深度分析", video_count=1))
    assert deep.level == "A3"  # core 的深析措辞自动提升
    assert deep.requires_confirmation is True

    open_question = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                         video_count=1, observe_agent=True))
    assert open_question.level == "A2"
    assert "open_exploration" in open_question.reason_codes

    # 显式 A4 优先于开放问题降档（宪法 IX：显式请求不能被自动规则吃掉）
    explicit = dispatch(TurnContext(question="这个视频里到底有没有发生碰撞？",
                                    video_count=1, observe_agent=True,
                                    explicit_mode="A4"))
    assert explicit.level == "A4" and explicit.requires_confirmation is True

    # 报告/全流程不降档
    report = dispatch(TurnContext(question="这个视频里有没有事故？请给完整报告",
                                  video_count=1, observe_agent=True))
    assert report.level == "A3"
    assert "open_exploration" not in report.reason_codes

    # 无视频的开放问题只做澄清/答题，不能凭空看片
    no_video = dispatch(TurnContext(question="这个视频里有没有事故？", video_count=0))
    assert no_video.level == "A0"


def test_explicit_deep_mode_keeps_the_deep_budget_estimate() -> None:
    """显式深推理的预算提示与 cutover 前一致（12 次调用 / 45 帧）。

    2026-11-11 T125 修：此前只按 `slots.deep_reasoning` 选预算表，
    用户显式点「深度推理」但问题里没有深析词时会显示 2 次调用/4 帧。
    """
    explicit = dispatch(TurnContext(question="这个视频有什么风险？",
                                    video_count=1, force_deep=True))
    assert explicit.level == "A2"
    assert explicit.cost_hint["calls"] == 12
    assert explicit.cost_hint["watched_frames"] == 45


def test_projection_changes_ops_and_reasons_but_not_level() -> None:
    base = TurnContext(question="判断这个视频里有没有事故", video_count=1)
    ready = dispatch(base, Projection(coverage_level="indexed",
                                      capacities=("vision", "index"),
                                      recipe_available=True))
    gap = dispatch(base, Projection(coverage_level="none",
                                    capacities=("index",),
                                    recipe_available=False))
    assert ready.level == gap.level == "A3"  # 计划层降档不在分发层改 level
    assert "recipe_gap_possible" in gap.reason_codes
    assert "vision_missing" in gap.reason_codes
    assert "retrieval.search" in ready.ops
    assert "retrieval.search" not in gap.ops  # 无索引投影时不再声称先检索


def test_mismatch_classification_is_total_and_covers_categories() -> None:
    context = TurnContext(question="这个视频里有没有发生事故？", video_count=1,
                          explicit_mode="A4", observe_agent=True, reasoning="deep")
    assert classify_mismatch("A2", "A2", context) == ""
    check = {
        "explicit_level_priority": ("A4", "A0"),
        "force_deep_priority": ("A0", "A2"),
        "open_exploration_downgrade": ("A3", "A2"),
    }
    for category, (plan, oracle) in check.items():
        got = classify_mismatch(plan, oracle, context)
        assert got in MISMATCH_CATEGORIES and got != "unclassified", (category, got)
    hit = {classify_mismatch(plan, oracle, context)
           for plan, oracle in (("A4", "A0"), ("A0", "A2"), ("A3", "A2"))}
    assert hit <= set(MISMATCH_CATEGORIES)
    assert classify_mismatch("A1", "A4", TurnContext(question="x")) in MISMATCH_CATEGORIES


def test_context_and_plan_validation() -> None:
    with pytest.raises(ValueError):
        TurnContext(question="x", explicit_mode="A9")
    # 负视频数按 0 处理，不炸
    assert TurnContext(question="x", video_count=-3).video_count == 0
    with pytest.raises(ValueError):
        RunPlan(level="A9")
    plan = dispatch(TurnContext(question="你好", video_count=0))
    assert plan.level == "A0"
    assert plan.cost_hint["calls"] == 0
    assert plan.to_dict()["level"] == "A0"
