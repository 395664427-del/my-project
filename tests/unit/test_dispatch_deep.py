"""043 T052: depth preferences change only budget limits, never a tool list."""
from __future__ import annotations

from panoptes.agent.loop.dispatch import TurnContext, dispatch


def _turn(text: str, *, videos: int = 1, force_deep: bool = False,
          requested: str = "") -> TurnContext:
    return TurnContext(question=text, video_count=videos, force_deep=force_deep,
                       requested=requested)


def test_default_depth_uses_standard_budget() -> None:
    plan = dispatch(_turn("仔细看第 12 秒的画面"))
    assert plan.ops == ()
    assert plan.cost_hint["budget_preset"] == "standard"
    assert plan.cost_hint["calls"] == 8


def test_force_deep_uses_thorough_budget() -> None:
    plan = dispatch(_turn("这起事故是怎么发生的？请仔细看", force_deep=True))
    assert plan.ops == ()
    assert plan.cost_hint["budget_preset"] == "thorough"
    assert plan.cost_hint["calls"] == 16


def test_report_request_is_not_downgraded_by_budget() -> None:
    plan = dispatch(_turn("帮我出一份完整报告", force_deep=True))
    assert plan.ops == ()
    assert plan.cost_hint["budget_preset"] == "thorough"


def test_deep_budget_on_multi_video_keeps_a4_projection() -> None:
    plan = dispatch(_turn("仔细看第 12 秒的画面", videos=2, force_deep=True))
    assert plan.ops == ()
    assert plan.cost_hint["calls"] == 16
    assert plan.legacy_label == "A4"


def test_legacy_selector_is_not_an_execution_gate() -> None:
    plan = dispatch(_turn("这个视频里发生了什么？", requested="A2"))
    assert plan.ops == ()
    assert plan.legacy_label == "A2"


def test_explicit_reasoning_off_uses_fast_budget() -> None:
    plan = dispatch(TurnContext(question="这个视频里发生了什么？", video_count=1,
                                reasoning="off"))
    assert plan.ops == ()
    assert plan.cost_hint["budget_preset"] == "fast"
    assert plan.cost_hint["calls"] == 4
