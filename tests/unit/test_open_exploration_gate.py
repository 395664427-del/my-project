"""028 补口 / T145：开放问题降档门禁（G6）与升档提议。

G6 = 显式更深请求（旧选择器 /「深度分析」）被 028 的自动降档吃掉（违反宪法 IX）。
v3 起降档门禁在 `loop.dispatch` 的工具选择里（不再有 core 的 `_should_downgrade_*`
函数），这里直接测工具计划；穿透 `handle_turn` 的用例在 tests/integration。
"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent import core
from panoptes.agent.loop.dispatch import TurnContext, dispatch


def _intent(query: str, *, intent: str = "analyze", videos: list[str] | None = None):
    return SimpleNamespace(
        intent=intent,
        slots=SimpleNamespace(
            query=query, targets=[], general_question=False,
            video_ids=list(videos if videos is not None else ["v1"]),
            question_type="T5", pack="", scope="video", deep_reasoning=False,
            requested_ladder="", task_id="", time_range=None,
        ),
        need_clarification=False,
        unsupported_reason=None,
    )


def test_open_event_question_is_routed_to_the_same_react() -> None:
    text = "这个视频里到底有没有发生交通事故？"
    intent = _intent(text)
    assert core._open_exploration(text, intent) is True
    assert core._should_react_observe(
        text, intent, vision_ok=True, context={}, video_count=1) is True
    # 普通观察/元数据不受开放问题规则影响。
    observe = _intent("画面里有哪些人？")
    assert core._open_exploration("画面里有哪些人？", observe) is False
    # 多视频 / 非 auto 推理模式不进入单视频 A2 ReAct。
    assert core._should_react_observe(
        text, intent, vision_ok=True, context={}, video_count=2) is False
    assert core._should_react_observe(
        text, intent, vision_ok=True, context={"reasoning": "deep"},
        video_count=1) is False


def test_explicit_depth_selector_never_changes_the_budget_projection() -> None:
    text = "到底有没有发生交通事故？深度分析"
    for selector in ("A3", "A4"):
        plan = dispatch(TurnContext(question=text, video_count=1, observe_agent=True,
                                    requested=selector))
        assert plan.tools == () and plan.ops == ()
        assert plan.legacy_label == "A2"
        assert plan.reason_codes == ("session_facade", "confirmation_per_invocation")
    deep = dispatch(TurnContext(question=text, video_count=1, observe_agent=True,
                                force_deep=True))
    assert deep.cost_hint["budget_preset"] == "thorough"


def test_escalation_hint_proposes_pipeline_only_for_unmeasured_event_questions() -> None:
    text = "到底有没有发生交通事故？"
    hint = core._escalation_hint(_intent(text), text=text, observation_only=True,
                                 video_count=1, task=None)
    assert hint is not None
    assert hint["level"] == "A3" and hint["reason_code"] == "observation_only"
    assert hint["action"] == "submit_full_analysis"
    assert hint["estimated_calls"] == core._A3_ESTIMATE["calls"]
    assert hint["estimated_duration_s"] == core._A3_ESTIMATE["duration_s"]
    assert hint["zh"] and hint["en"]           # 双语（宪法 IV）
    # 已有成功任务：回答能引用测量，不再提议再跑一遍
    assert core._escalation_hint(_intent(text), text=text, observation_only=True,
                                 video_count=1, task={"status": "succeeded"}) is None
    # 非事件级问题 / 非观察计划 / 多视频：不提议
    for kwargs in (
        dict(text="画面里有哪些人？", observation_only=True, video_count=1, task=None),
        dict(text=text, observation_only=False, video_count=1, task=None),
        dict(text=text, observation_only=True, video_count=2, task=None),
    ):
        assert core._escalation_hint(_intent(kwargs["text"]), **kwargs) is None


def test_accepted_escalation_reads_prior_assistant_suggestion(monkeypatch) -> None:
    rows = [
        {"role": "user", "payload": {}},
        {"role": "assistant", "payload": {"suggested_next": [
            {"level": "A3", "action": "submit_full_analysis", "reason_code": "observation_only", "zh": "建议全流程", "en": "run full"}]}},
        {"role": "user", "payload": {}},
    ]
    monkeypatch.setattr(core.repo, "list_recent_messages", lambda *a, **k: rows)
    hit = core._accepted_escalation(None, "conv_1")
    assert hit is not None and hit["level"] == "A3"
    # 没有建议、或建议是更浅的档位：返回 None（不编造"用户接受了"）
    monkeypatch.setattr(core.repo, "list_recent_messages",
                        lambda *a, **k: [{"role": "assistant", "payload": {"suggested_next": []}}])
    assert core._accepted_escalation(None, "conv_1") is None
    assert core._accepted_escalation(None, "") is None
