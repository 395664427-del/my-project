"""T086 运行时影子接线：dispatch 每轮算一次，只记录对比，不改执行。"""

from __future__ import annotations

from panoptes.platform import agent_api as _agent_api


def _module():
    return _agent_api


def test_shadow_records_match_without_changing_result() -> None:
    module = _module()
    result = {
        "ladder": {"level": "A2"},
        "routing": {"level": "A2", "signals": {
            "video_count": 1, "vision_available": True,
            "has_index": True, "question_type": "T8"}},
        "answer": {"text": "ok"},
    }
    out = module._attach_dispatch_shadow(
        result, text="第 5 秒画面里有什么？", video_ids=["v1"], context={})
    shadow = out["dispatch_shadow"]
    assert shadow["applied"] is False
    assert shadow["oracle_level"] == "A2"
    assert shadow["legacy_label"] == "A2" and shadow["match"] is True
    assert shadow["tools"] == [], "043 后 dispatch 不再给出静态工具计划"
    assert shadow["reason_codes"] == ["session_facade", "confirmation_per_invocation"]
    assert out["answer"] == {"text": "ok"}  # 执行结果不变


def test_shadow_mismatch_is_recorded_not_applied() -> None:
    module = _module()
    result = {
        "ladder": {"level": "A3"},
        "routing": {"level": "A3", "signals": {
            "video_count": 0, "vision_available": False,
            "has_index": None, "question_type": "T1"}},
    }
    out = module._attach_dispatch_shadow(
        result, text="你好", video_ids=[], context={})
    shadow = out["dispatch_shadow"]
    assert shadow["applied"] is False
    assert shadow["match"] in (True, False)
    if shadow["match"] is False:
        assert shadow["reasons"]


def test_shadow_failure_does_not_raise_or_break_result() -> None:
    module = _module()
    result = {"ladder": {"level": "A0"},
              "routing": {"level": "A0", "signals": "not-a-mapping"}}
    out = module._attach_dispatch_shadow(result, text="hi", video_ids=[], context={})
    assert out["ladder"] == {"level": "A0"}
    assert out["dispatch_shadow"]["applied"] is False
    assert out["dispatch_shadow"]["match"] is None


def test_shadow_reuses_core_dispatch_when_recorded() -> None:
    """T123：core 已用 dispatch；routing.dispatch 同源时不再二次计算。"""
    module = _module()
    result = {
        "ladder": {"level": "A2"},
        "routing": {"level": "A2",
                    "dispatch": {"version": "dispatch.toolplan@2",
                                 "legacy_label": "A2",
                                 "tools": [],
                                 "budget": {"calls": 4, "watched_frames": 24},
                                 "requires_confirmation": False,
                                 "reason_codes": ["video_agent_loop"]},
                    "signals": {"video_count": 1}},
    }
    out = module._attach_dispatch_shadow(
        result, text="第 5 秒画面里有什么？", video_ids=["v1"], context={})
    shadow = out["dispatch_shadow"]
    assert shadow["source"] == "core" and shadow["applied"] is True
    assert shadow["match"] is True
    assert shadow["tools"] == []
    assert shadow["reason_codes"] == ["video_agent_loop"]
