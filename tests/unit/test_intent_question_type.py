"""T024/T025：题型识别（规则优先、模型低置信留空）与深推理标志。"""

from __future__ import annotations

from panoptes.agent.intent_model import _question_type
from panoptes.agent.intent_rules import rule_classify
from panoptes.agent.reasoning.question import build_question_plan, parse_time_hint

CONTEXT = {"video_ids": ["v1"]}


def test_rule_question_types() -> None:
    cases = {
        "第一次出现是几分几秒？": "T2",
        "灯什么时候变红？": "T3",
        "路口一共有几辆车？": "T4",
        "为什么会追尾？": "T5",
        "警察开了几枪？": "T6",
        "是不是发生了碰撞？": "T6",
        "哪辆车先到路口？": "T7",
        "那辆车是什么颜色？": "T1",
        "把这段经过讲一下": "T8",
    }
    for text, expected in cases.items():
        record = rule_classify(text, context=CONTEXT)
        assert record.slots.question_type == expected, (text, record.slots.question_type)


def test_deep_flag_requires_explicit_wording() -> None:
    assert rule_classify("仔细看这段，第一次出现是几秒", context=CONTEXT).slots.deep_reasoning
    assert rule_classify("逐帧确认颜色变化", context=CONTEXT).slots.deep_reasoning
    assert not rule_classify("画面里有什么", context=CONTEXT).slots.deep_reasoning


def test_greeting_has_no_question_type() -> None:
    record = rule_classify("你好", context={"video_ids": []})
    assert record.slots.question_type == ""


def test_build_question_plan_has_required_slots() -> None:
    plan = build_question_plan("第一次出现是几分几秒？")
    assert plan.question_type == "T2"
    assert [slot.type for slot in plan.slots] == ["event", "time"]
    assert all(slot.status == "open" for slot in plan.slots)
    assert plan.needs_refutation is False

    refute = build_question_plan("警察开了几枪？")
    assert refute.question_type == "T6"
    assert refute.needs_refutation is True
    assert [slot.type for slot in refute.slots] == ["counter_evidence", "time"]


def test_parse_time_hint_handles_clock_and_seconds() -> None:
    assert parse_time_hint("3:44 发生了什么")["start_s"] == 224.0
    assert parse_time_hint("第 45 秒之后呢")["start_s"] == 40.0
    assert parse_time_hint("第 5 分钟呢")["start_s"] == 295.0
    assert parse_time_hint("发生了什么事") is None


def test_model_question_type_requires_confidence() -> None:
    assert _question_type({"question_type": "T6"}, 0.9) == "T6"
    assert _question_type({"question_type": "t4"}, 0.9) == "T4"
    assert _question_type({"question_type": "T6"}, 0.2) == ""
    assert _question_type({"question_type": "T9"}, 0.9) == ""
    assert _question_type({}, 0.9) == ""
