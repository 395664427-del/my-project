"""028 补口：开放问题降档门禁（G6）与升档提议的纯逻辑单测。

G6 = 显式更深请求（UI 档位 / 「深度分析」）被 028 的自动降档吃掉（违反宪法 IX）。
这里只测判定与载荷，不碰数据库/网络；穿透 `handle_turn` 的用例在 tests/integration。
"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.agent import core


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


def _settings(**overrides):
    values = {"agent_open_exploration": True, "agent_react_plan": True}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_downgrade_only_for_open_event_questions_on_one_video() -> None:
    text = "这个视频里到底有没有发生交通事故？"
    assert core._should_downgrade_open_exploration(
        text, _intent(text), decision_level="A3", settings=_settings())
    # 普通观察/元数据不降档
    assert not core._should_downgrade_open_exploration(
        "画面里有哪些人？", _intent("画面里有哪些人？", intent="observe"),
        decision_level="A3", settings=_settings())
    assert not core._should_downgrade_open_exploration(
        "这个视频多长？", _intent("这个视频多长？", intent="observe"),
        decision_level="A3", settings=_settings())
    # 多视频 / 非 A3A4 / 开关关闭
    assert not core._should_downgrade_open_exploration(
        text, _intent(text, videos=["v1", "v2"]),
        decision_level="A3", settings=_settings())
    assert not core._should_downgrade_open_exploration(
        text, _intent(text), decision_level="A2", settings=_settings())
    assert not core._should_downgrade_open_exploration(
        text, _intent(text), decision_level="A3",
        settings=_settings(agent_open_exploration=False))


def test_g6_explicit_deeper_request_is_never_downgraded() -> None:
    """G6：显式更深请求优先于开放探索的自动降档（宪法 IX）。"""
    text = "到底有没有发生交通事故？深度分析"
    # 显式档位（UI / API ladder）
    for ladder in ("A3", "A4", "a3"):
        assert not core._should_downgrade_open_exploration(
            text, _intent(text), decision_level="A3", requested_ladder=ladder,
            settings=_settings()), ladder
    # 显式报告/全流程措辞（_is_explicit_report 已覆盖）
    for phrase in ("请出报告", "走全流程", "提交分析"):
        assert not core._should_downgrade_open_exploration(
            phrase + text, _intent(phrase + text), decision_level="A3",
            settings=_settings())
    # 但没有任何显式信号的同一句话仍然降档
    assert core._should_downgrade_open_exploration(
        "到底有没有发生交通事故？", _intent("到底有没有发生交通事故？"),
        decision_level="A3", settings=_settings())


def test_escalation_hint_proposes_a3_only_for_unmeasured_event_questions() -> None:
    text = "到底有没有发生交通事故？"
    hint = core._escalation_hint(_intent(text), text=text, level="A2",
                                 video_count=1, task=None)
    assert hint is not None
    assert hint["level"] == "A3" and hint["reason_code"] == "observation_only"
    assert hint["action"] == "submit_full_analysis"
    assert hint["estimated_calls"] == core._A3_ESTIMATE["calls"]
    assert hint["estimated_duration_s"] == core._A3_ESTIMATE["duration_s"]
    assert hint["zh"] and hint["en"]           # 双语（宪法 IV）
    # 已有成功任务：回答能引用测量，不再提议再跑一遍
    assert core._escalation_hint(_intent(text), text=text, level="A2", video_count=1,
                                 task={"status": "succeeded"}) is None
    # 非事件级问题 / 非 A2 / 多视频：不提议
    for kwargs in (
        dict(text="画面里有哪些人？", level="A2", video_count=1, task=None),
        dict(text=text, level="A3", video_count=1, task=None),
        dict(text=text, level="A2", video_count=2, task=None),
    ):
        assert core._escalation_hint(_intent(kwargs["text"]), **kwargs) is None


def test_accepted_escalation_reads_prior_assistant_suggestion(monkeypatch) -> None:
    rows = [
        {"role": "user", "payload": {}},
        {"role": "assistant", "payload": {"suggested_next": [
            {"level": "A3", "reason_code": "observation_only", "zh": "建议全流程", "en": "run full"}]}},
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
