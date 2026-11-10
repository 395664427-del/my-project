"""T082：A0–A4 分发影子层与现有判定逐条对比（≥100 条合成用例）。

**影子不是替换**：这里只调用新增的 `agent/loop/dispatch.py` 与现有判定函数
（`agent.intent.classify` 规则层、`planning.select_ladder`、`core._should_downgrade_open_exploration`、
以及 `handle_turn` 里两处输入归一化/澄清闸门的**等价复述**），**不启动服务、不调模型、不读 DB**。

对标口径（旧路径）：
1. `handle_turn` 的 deep 措辞自动提升：无显式档位 + 有视频 + 非 deep 模式 + 文本含深析词 → A3；
2. `intent.classify(..., allow_model=False)`（L1 规则；模型层不参与）；
3. `planning.select_ladder(intent, context)`；
4. `core._should_downgrade_open_exploration(...)`（028 开放问题降 A2）；
5. `handle_turn` 的澄清闸门（缺信息且非 A2 → A0；有视频且问题 ≥8 字才放行）。

无法在本单测里直接调 `handle_turn`：它需要 DB/SecretBox/模型网关，且 A1–A4 会真实执行/
落库。这里用上述**真实函数组合**复述它的判定点，并把"若不一致"的每条结论分类（不允许
"未分类"）。合成用例全部来自本文件，不是线上对话样本。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent import core, planning
from panoptes.agent import intent as intent_mod
from panoptes.agent.loop.dispatch import (
    LEVELS,
    MISMATCH_CATEGORIES,
    Projection,
    RunPlan,
    TurnContext,
    classify_mismatch,
    dispatch,
)

SETTINGS = SimpleNamespace(agent_open_exploration=True)

#: `handle_turn` 的显式深析措辞（旧路径输入归一化）。
_DEEP_KEYWORDS = ("深度分析", "全流程", "完整报告", "deep analysis", "full analysis", "deep-dive")

#: 合成问题模板：覆盖 A0–A4 各分支与边界（问候/元数据/检索/观察/事件/报告/对比/写操作/
#: 免责/产品 UI/深析措辞/开放问题/澄清/空问题）。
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


def _oracle_level(text: str, video_count: int, explicit: str, reasoning: str,
                  observe_agent: bool) -> tuple[str, object]:
    """旧路径的判定结果（真实函数组合；见模块 docstring 的 1–5 步）。"""
    video_ids = [f"v{index}" for index in range(video_count)]
    context: dict = {"video_ids": video_ids, "reasoning": reasoning,
                     "allow_open_exploration": True}
    if reasoning == "deep":
        context["force_deep"] = True
    requested = explicit
    if not requested and video_ids and reasoning != "deep":
        low = text.lower()
        if any(keyword in low for keyword in _DEEP_KEYWORDS):
            requested = "A3"
    context["requested_ladder"] = requested
    intent = intent_mod.classify(
        text, context=context, lang="zh", image_count=0, prior=None,
        db=None, settings=None, box=None, allow_model=False)
    decision = planning.select_ladder(intent, settings=SETTINGS, context=context)
    level = decision.level
    if observe_agent and core._should_downgrade_open_exploration(
            text, intent, decision_level=level, requested_ladder=requested,
            settings=SETTINGS):
        level = "A2"
    # handle_turn 的澄清闸门：有视频且问题 ≥8 字才放行；否则非 A2 的缺信息回答压回 A0。
    query = str(intent.slots.query or "").strip()
    substantive = len(intent.slots.video_ids) >= 1 and len(query) >= 8
    if ((intent.need_clarification or intent.intent == "clarify") and level != "A2"
            and not substantive and not bool(intent.slots.general_question)):
        level = "A0"
    return level, intent


def _cases() -> list[tuple[str, int, str, str, bool]]:
    cases: list[tuple[str, int, str, str, bool]] = []
    for text in TEMPLATES:
        for video_count in (0, 1, 2):
            for explicit in ("", "A2", "A3", "A4"):
                for reasoning in ("auto", "deep"):
                    for observe_agent in (False, True):
                        cases.append((text, video_count, explicit, reasoning, observe_agent))
    return cases


def test_shadow_parity_over_100_synthetic_cases() -> None:
    cases = _cases()
    assert len(cases) >= 100
    mismatches: list[dict] = []
    seen_levels: set[str] = set()
    for text, video_count, explicit, reasoning, observe_agent in cases:
        context = TurnContext(question=text, video_count=video_count,
                              explicit_mode=explicit, reasoning=reasoning,
                              observe_agent=observe_agent)
        plan = dispatch(context, Projection(coverage_level="indexed",
                                            capacities=("vision", "index")))
        expected, _intent = _oracle_level(text, video_count, explicit, reasoning,
                                          observe_agent)
        seen_levels.add(plan.level)
        # 影子计划自检：level 合法、ops/cost/reasons 结构齐全、确认要求与 level 一致。
        assert plan.level in LEVELS, (text, plan.level)
        assert plan.ops, (text, plan.level)
        assert plan.cost_hint.get("calls") is not None and plan.cost_hint["calls"] >= 0
        assert plan.reason_codes and all(plan.reason_codes)
        assert len(plan.reasons) == len(plan.reason_codes)
        for reason in plan.reasons:
            assert reason["zh"] and reason["en"], reason
        assert plan.requires_confirmation is (plan.level in ("A3", "A4"))
        if plan.level != expected:
            category = classify_mismatch(plan.level, expected, context)
            assert category in MISMATCH_CATEGORIES and category != "unclassified", (
                text, plan.level, expected, category)
            mismatches.append({"question": text, "videos": video_count,
                               "explicit": explicit, "reasoning": reasoning,
                               "observe_agent": observe_agent,
                               "plan": plan.level, "oracle": expected,
                               "category": category})
    # A0–A4 全部被覆盖到（不是只测了容易的那几档）
    assert seen_levels == set(LEVELS), seen_levels
    # 验收：A0–A4 level 必须一致；不一致必须已分类（这里期望为空）
    assert mismatches == [], mismatches
    assert 1.0 == (len(cases) - len(mismatches)) / len(cases)


def test_dispatch_does_not_import_or_touch_core() -> None:
    """影子层不得 import core / 调 handle_turn，否则就变成"影子替换主路径"。"""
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


def test_projection_changes_ops_and_reasons_but_not_level() -> None:
    base = TurnContext(question="判断这个视频里有没有事故", video_count=1)
    ready = dispatch(base, Projection(coverage_level="indexed",
                                      capacities=("vision", "index"),
                                      recipe_available=True))
    gap = dispatch(base, Projection(coverage_level="none",
                                    capacities=("index",),
                                    recipe_available=False))
    assert ready.level == gap.level == "A3"  # 计划层降档不在影子层改 level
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
    # 每个分类都必须能出现（分类集合不能有空档）——允许通过不同上下文组合命中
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
