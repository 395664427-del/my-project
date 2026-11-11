"""T026/T027 → T125：深推理判档（dispatch）与计划预算（plan_for）。

原文件 `test_planning_deep.py` 直接测 `planning.select_ladder`；T123 cutover 后
T125 删除旧路由，因此判档断言改为走唯一入口 `loop.dispatch.dispatch()`，
`plan_for` 的预算断言保留（用显式构造的 `LadderDecision`，不依赖被判档）。

**不新增关键词**：下面用的问题文本只用来触发既有意图层的 `deep_reasoning` /
`clarify` / `analyze` 事实，判档规则本身在 dispatch 里。
"""

from __future__ import annotations

from panoptes.agent.intent_models import IntentRecord, Slots
from panoptes.agent.loop.dispatch import TurnContext, dispatch
from panoptes.agent.planning import LadderDecision, plan_for


def _turn(text: str, *, videos: int = 1, force_deep: bool = False) -> TurnContext:
    return TurnContext(question=text, video_count=videos, force_deep=force_deep)


def test_deep_observation_stays_a2() -> None:
    plan = dispatch(_turn("仔细看第 12 秒的画面"))
    assert plan.level == "A2"
    assert plan.cost_hint["watched_frames"] == 45
    assert plan.cost_hint["calls"] == 12


def test_deep_event_question_still_goes_a3() -> None:
    plan = dispatch(_turn("这起事故是怎么发生的？请仔细看"))
    assert plan.level == "A3"
    assert plan.requires_confirmation is True


def test_explicit_deep_mode_forces_a2_for_event_question() -> None:
    """界面显式选「深度推理」时，分析类问句也进同一条取证循环。

    与关键词深推理不同：关键词仍尊重 A3 边界；显式模式是用户对取证路径的
    选择，不能被「分析」二字压回管线（宪法 IX）。
    """
    plan = dispatch(_turn("这起事故是怎么发生的？请仔细看", force_deep=True))
    assert plan.level == "A2"
    assert plan.cost_hint["watched_frames"] == 45
    assert plan.cost_hint["calls"] == 12


def test_explicit_deep_does_not_hijack_report_or_pipeline_request() -> None:
    plan = dispatch(_turn("帮我出一份完整报告", force_deep=True))
    assert plan.level == "A3"


def test_deep_budget_is_single_video_only() -> None:
    """多视频不走单视频深推理预算：仍是普通 A2 抽样（2 次调用 / 4 帧）。"""
    plan = dispatch(_turn("仔细看第 12 秒的画面", videos=2))
    assert plan.level == "A2"
    assert plan.cost_hint["watched_frames"] == 4


def test_plan_includes_reasoning_budget() -> None:
    intent = IntentRecord(
        intent="observe",
        slots=Slots(video_ids=["v1"], question_type="T2", deep_reasoning=True),
    )
    decision = LadderDecision("A2", decision_reason(), 12, 0.08, 180.0, 45)
    plan = plan_for(intent, decision)
    budget = plan["reasoning_budget"]
    assert budget["enabled"] is True
    assert budget["question_type"] == "T2"
    assert budget["rounds"] >= 3
    assert budget["max_frames"] >= 45   # 2026-11-01：上限提到 120（演示质量优先）
    assert budget["estimated_calls"] == decision.estimated_calls


def test_shallow_plan_disables_reasoning_budget() -> None:
    intent = IntentRecord(intent="search", slots=Slots(question_type=""))
    decision = LadderDecision("A1", decision_reason(), 1, 0.002, 6.0, 0)
    plan = plan_for(intent, decision)
    assert plan["reasoning_budget"]["enabled"] is False


def test_explicit_deep_with_vague_clarify_stays_a2() -> None:
    """回归修复（用户实测 bug）：mode=deep + 视频已附 + 意图层判 clarify
    （如"分析安全风险"）→ 仍进同一条取证循环，不得被 A0 逼问 target。"""
    plan = dispatch(_turn("分析安全风险", force_deep=True))
    assert plan.level == "A2"
    assert plan.cost_hint["watched_frames"] == 45


def test_clarify_needing_video_without_deep_still_a0() -> None:
    """非显式深推理时 clarify 维持 A0（原有行为不回退）。"""
    assert dispatch(_turn("分析安全风险")).level == "A0"


def test_clarify_without_video_and_deep_needs_target() -> None:
    """深推理但确实没带视频：仍应 A0 澄清（target 真缺失）。"""
    assert dispatch(_turn("分析安全风险", videos=0, force_deep=True)).level == "A0"


def decision_reason():
    from panoptes.agent.planning import localized

    return localized("测试：显式构造的档位理由", "test: explicitly constructed level reason")
