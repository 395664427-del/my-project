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


def test_open_event_question_on_one_video_stays_observational() -> None:
    text = "这个视频里到底有没有发生交通事故？"
    plan = dispatch(TurnContext(question=text, video_count=1, observe_agent=True))
    assert "analysis.deep" not in plan.ops
    assert "open_exploration" in plan.reason_codes
    # 普通观察/元数据不受开放问题规则影响
    observe = dispatch(TurnContext(question="画面里有哪些人？", video_count=1,
                                   observe_agent=True))
    assert observe.shape in ("observe", "loop")
    # 多视频不降档（事件问题仍是管线；对比类才是统一时间线）
    multi = dispatch(TurnContext(question=text, video_count=2, observe_agent=True))
    assert multi.shape == "pipeline"
    assert "open_exploration" not in multi.reason_codes


def test_g6_explicit_deeper_request_is_never_downgraded() -> None:
    """G6：显式更深请求优先于开放探索的自动降档（宪法 IX）。"""
    text = "到底有没有发生交通事故？深度分析"
    for selector in ("A3", "A4"):
        plan = dispatch(TurnContext(question=text, video_count=1, observe_agent=True,
                                    requested=selector))
        assert "open_exploration" not in plan.reason_codes, selector
        assert plan.shape in ("pipeline", "multi"), selector
    # 显式报告/全流程措辞（NLU 的 requests_report 事实）也不降档
    for phrase in ("请出报告", "走全流程", "提交分析"):
        plan = dispatch(TurnContext(question=phrase + text, video_count=1,
                                    observe_agent=True))
        assert "open_exploration" not in plan.reason_codes, phrase
    # 关闭开放探索开关：同一句话不降档
    closed = dispatch(TurnContext(question="到底有没有发生交通事故？", video_count=1,
                                  observe_agent=True, open_exploration=False))
    assert "open_exploration" not in closed.reason_codes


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
