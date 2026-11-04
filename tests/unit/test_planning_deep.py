"""T026/T027：深推理判档与计划预算。"""

from __future__ import annotations

from panoptes.agent.intent_models import IntentRecord, Slots
from panoptes.agent.planning import plan_for, select_ladder


def _intent(*, deep: bool, question_type: str = "T2", video_ids=("v1",),
            intent: str = "observe", query: str = "") -> IntentRecord:
    return IntentRecord(
        intent=intent,  # type: ignore[arg-type]
        slots=Slots(video_ids=list(video_ids), question_type=question_type,
                    deep_reasoning=deep, query=query),
    )


def test_deep_observation_stays_a2() -> None:
    decision = select_ladder(_intent(deep=True))
    assert decision.level == "A2"
    assert decision.watched_frames == 45
    assert decision.estimated_calls == 12


def test_deep_event_question_still_goes_a3() -> None:
    decision = select_ladder(_intent(deep=True, intent="analyze", question_type="T5"))
    assert decision.level == "A3"


def test_explicit_deep_mode_forces_a2_for_event_question() -> None:
    """界面显式选“深度推理”时，分析类问句也进 012 控制器。

    与关键词深推理不同：关键词仍尊重 A3 边界；显式模式是用户对取证路径的
    选择，不能被“分析”二字压回管线。
    """
    decision = select_ladder(
        _intent(deep=True, intent="analyze", question_type="T5",
                query="这起事故是怎么发生的"),
        context={"force_deep": True, "video_ids": ["v1"]},
    )
    assert decision.level == "A2"
    assert decision.watched_frames == 45
    assert decision.estimated_calls == 12


def test_explicit_deep_does_not_hijack_report_or_pipeline_request() -> None:
    decision = select_ladder(
        _intent(deep=True, intent="analyze", question_type="T5",
                query="帮我出一份完整报告"),
        context={"force_deep": True, "video_ids": ["v1"]},
    )
    assert decision.level == "A3"


def test_deep_requires_single_video() -> None:
    decision = select_ladder(_intent(deep=True, video_ids=("v1", "v2")))
    assert decision.level == "A2"  # 多视频不走单视频深推理预算
    assert decision.watched_frames == 4


def test_plan_includes_reasoning_budget() -> None:
    intent = _intent(deep=True)
    decision = select_ladder(intent)
    plan = plan_for(intent, decision)
    budget = plan["reasoning_budget"]
    assert budget["enabled"] is True
    assert budget["question_type"] == "T2"
    assert budget["rounds"] >= 3
    assert budget["max_frames"] >= 45   # 2026-11-01：上限提到 120（演示质量优先）
    assert budget["estimated_calls"] == decision.estimated_calls


def test_shallow_plan_disables_reasoning_budget() -> None:
    intent = _intent(deep=False, question_type="", intent="search")
    decision = select_ladder(intent)
    plan = plan_for(intent, decision)
    assert plan["reasoning_budget"]["enabled"] is False


def test_explicit_deep_with_vague_clarify_stays_a2() -> None:
    """回归修复（用户实测 bug）：mode=deep + 视频已附 + 意图层判 clarify
    （如"分析安全风险"）→ 仍进 012 控制器，不得被 A0 逼问 target。"""
    decision = select_ladder(
        _intent(deep=True, intent="clarify", question_type="",
                query="分析安全风险"),
        context={"force_deep": True, "video_ids": ["v1"]},
    )
    assert decision.level == "A2"
    assert decision.watched_frames == 45


def test_clarify_needing_video_without_deep_still_a0() -> None:
    """非显式深推理时 clarify 维持 A0（原有行为不回退）。"""
    record = IntentRecord(
        intent="clarify",
        slots=Slots(video_ids=["v1"], question_type="", query="分析安全风险"),
        missing_slots=[], need_clarification=True,
    )
    decision = select_ladder(record, context={})
    assert decision.level == "A0"


def test_clarify_without_video_and_deep_needs_target() -> None:
    """深推理但确实没带视频：仍应 A0 澄清（target 真缺失）。"""
    decision = select_ladder(
        _intent(deep=True, intent="clarify", question_type="", video_ids=()),
        context={"force_deep": True},
    )
    assert decision.level == "A0"
