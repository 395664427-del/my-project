"""T145 / v3：深推理与显式选择器在**工具计划**下的行为（不再断言档位）。

不新增关键词：下面用的问题文本只用来触发既有意图层的 `deep_reasoning` /
`clarify` / `analyze` 事实；工具选择规则本身在 dispatch 里。
"""

from __future__ import annotations

from panoptes.agent.loop.dispatch import TurnContext, dispatch


def _turn(text: str, *, videos: int = 1, force_deep: bool = False,
          requested: str = "") -> TurnContext:
    return TurnContext(question=text, video_count=videos, force_deep=force_deep,
                       requested=requested)


def test_deep_observation_uses_the_evidence_loop() -> None:
    plan = dispatch(_turn("仔细看第 12 秒的画面"))
    assert "temporal.index" in plan.ops and "tool.evidence_loop" in plan.ops
    assert plan.cost_hint["watched_frames"] == 45
    assert plan.cost_hint["calls"] == 12


def test_deep_event_question_goes_to_the_pipeline() -> None:
    plan = dispatch(_turn("这起事故是怎么发生的？请仔细看"))
    assert "analysis.deep" in plan.ops
    assert plan.requires_confirmation is True


def test_explicit_deep_mode_forces_the_evidence_loop_for_event_questions() -> None:
    """界面显式选「深度推理」时，分析类问句也进同一条取证循环。"""
    plan = dispatch(_turn("这起事故是怎么发生的？请仔细看", force_deep=True))
    assert "tool.evidence_loop" in plan.ops
    assert plan.cost_hint["watched_frames"] == 45


def test_explicit_deep_does_not_hijack_report_or_pipeline_request() -> None:
    plan = dispatch(_turn("帮我出一份完整报告", force_deep=True))
    assert "analysis.deep" in plan.ops


def test_deep_budget_is_single_video_only() -> None:
    """多视频不走单视频深推理预算：仍是普通观察（2 次调用 / 4 帧）。"""
    plan = dispatch(_turn("仔细看第 12 秒的画面", videos=2))
    assert "video.select_frames" in plan.ops
    assert plan.cost_hint["watched_frames"] == 4


def test_legacy_selector_maps_to_tools_not_to_a_level() -> None:
    plan = dispatch(_turn("这个视频里发生了什么？", requested="A2"))
    assert "video.select_frames" in plan.ops or "tool.evidence_loop" in plan.ops
    assert "analysis.deep" not in plan.ops
    assert plan.legacy_label == "A2"
