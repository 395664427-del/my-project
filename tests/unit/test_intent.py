"""011 单元：三层意图（这里测 L1 规则与槽位）、Answer Ladder 与计划。"""

from __future__ import annotations

import pytest

from panoptes.agent import intent as intent_mod
from panoptes.agent import planning
from panoptes.packs import loader as packs
from panoptes.platform.config import PlatformSettings

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("text, videos, expected", [
    ("你好", [], "observe"),
    ("你能做什么", [], "observe"),
    ("找白色面包车", ["v1"], "search"),
    ("画面里有没有人", ["v1"], "observe"),
    ("这段视频多长", ["v1"], "observe"),
    ("有没有交通事故", ["v1"], "analyze"),
    ("逆行了吗", ["v1"], "analyze"),
    ("这两段里有哪些相似片段", ["v1", "v2"], "compare"),
    ("谁的责任", ["v1"], "unsupported"),
    ("这是谁", ["v1"], "unsupported"),
])
def test_rule_intents(text, videos, expected) -> None:
    record = intent_mod.classify(text, context={"video_ids": videos})
    assert record.intent == expected


def test_event_terms_come_from_pack_aliases() -> None:
    terms = intent_mod.event_terms()
    assert "交通事故" in terms
    assert "逆行" in terms
    assert "水位超限" in terms  # 第二个包自动进入词表，核心未硬编码


def test_ambiguous_analysis_requires_clarification() -> None:
    record = intent_mod.classify("看看有没有问题", context={"video_ids": ["v1"]})
    assert record.intent == "analyze"
    assert "target" in record.missing_slots
    assert record.need_clarification is True
    assert record.slots.pack == ""


def test_prior_video_is_visible_before_clarification() -> None:
    """追问“这个视频”必须沿用上一轮附件，不能先判缺 video 再补。"""
    record = intent_mod.classify(
        "深度分析这个视频，是什么交通事故",
        context={}, prior={"video_ids": ["v1"]}, allow_model=False,
    )
    assert record.slots.video_ids == ["v1"]
    assert "video" not in record.missing_slots


def test_explicit_deep_bypasses_target_clarification_for_vague_risk_question() -> None:
    record = intent_mod.classify(
        "这个视频有什么风险？是什么风险？如何避免？",
        context={"video_ids": ["v1"]}, allow_model=False,
    )
    assert record.need_clarification is True  # 分析档确实缺具体 target
    decision = planning.select_ladder(
        record, context={"video_ids": ["v1"], "force_deep": True})
    assert decision.level == "A2"


@pytest.mark.parametrize("text", [
    "视频中有多少行人",
    "帮我分析这个视频里有多少行人",
    "看一下画面里有几个人",
])
def test_specific_count_question_is_observation_not_deep_analysis(text) -> None:
    """“分析”不能盖过具体的计数目标；否则会误提交事件检测管线。"""
    record = intent_mod.classify(text, context={"video_ids": ["v1"]})
    assert record.intent == "observe"
    decision = planning.select_ladder(record, context={"video_ids": ["v1"]})
    assert decision.level == "A2"


def test_vague_crowd_flow_request_still_asks_for_a_target() -> None:
    record = intent_mod.classify("分析一下人流", context={"video_ids": ["v1"]})
    assert record.intent == "analyze"
    assert "target" in record.missing_slots
    assert record.need_clarification is True
    assert planning.select_ladder(record, context={"video_ids": ["v1"]}).level == "A0"


def test_compare_needs_two_videos() -> None:
    record = intent_mod.classify("这两段里有哪些相似片段", context={"video_ids": ["v1"]})
    assert record.intent == "compare"
    assert "video_ids" in record.missing_slots
    assert record.need_clarification is True


def test_hard_constraints_and_product_redlines_are_attached() -> None:
    record = intent_mod.classify("有没有交通事故", context={"video_ids": ["v1"], "pack": "traffic"})
    assert record.hard_constraints["product_redlines"] == ["no_identity", "no_fault_determination"]
    assert record.hard_constraints["pack"] == "traffic"
    assert record.soft_constraints["lang"] == "zh"


def test_prior_constraints_are_reused_but_new_video_wins() -> None:
    record = intent_mod.classify(
        "有没有交通事故", context={"video_ids": ["v2"]},
        prior={"video_ids": ["v1"], "task_id": "task_1",
               "hard_constraints": {"pinned": True}},
    )
    assert record.slots.video_ids == ["v2"]
    assert record.slots.task_id == "task_1"
    assert record.hard_constraints["pinned"] is True


def test_ladder_honors_explicit_shallower_level() -> None:
    """用户显式选 A2 就做观察，不被意图分类静默升档。"""
    record = intent_mod.classify("有没有交通事故", context={"video_ids": ["v1"]})
    decision = planning.select_ladder(record, context={"video_ids": ["v1"], "requested_ladder": "A2"})
    assert decision.level == "A2"
    assert decision.watched_frames == 4


def test_ladder_honors_explicit_deeper_level_for_observation() -> None:
    """用户显式要 A3/A4 时不得按意图类型拒绝；缺 Recipe 由计划层报具体缺口。"""
    record = intent_mod.classify("视频中有多少行人", context={"video_ids": ["v1"]})
    decision = planning.select_ladder(
        record, context={"video_ids": ["v1"], "requested_ladder": "A3"})
    assert decision.level == "A3"
    assert decision.estimated_calls == 40


def test_ladder_allows_deeper_level_for_event_analysis() -> None:
    record = intent_mod.classify("有没有交通事故", context={"video_ids": ["v1"]})
    decision = planning.select_ladder(
        record, context={"video_ids": ["v1"], "requested_ladder": "A4"})
    assert decision.level == "A4"


def test_metadata_question_is_a0_and_declares_no_frames() -> None:
    record = intent_mod.classify("这段视频多长", context={"video_ids": ["v1"]})
    decision = planning.select_ladder(record, context={"video_ids": ["v1"]})
    assert decision.level == "A0"
    assert decision.watched_frames == 0


def test_plan_for_a3_is_declarative_and_requires_confirmation() -> None:
    settings = PlatformSettings(var_dir="/tmp/panoptes-test", repo_root="/tmp/panoptes-test")
    record = intent_mod.classify("有没有交通事故", context={"video_ids": ["v1"]})
    decision = planning.select_ladder(record, context={"video_ids": ["v1"]})
    pack = packs.load("traffic")
    plan = planning.plan_for(record, decision, pack=pack, settings=settings,
                             context={"video_ids": ["v1"]})
    assert plan["level"] == "A3"
    assert plan["confirm_required"] is True
    assert plan["status"] == "awaiting_confirmation"
    assert [s["id"] for s in plan["steps"]] == [
        "l0", "detect", "review", "measure", "evidence", "report"]
    assert plan["data_boundary"]["external_model_calls"] is True
    assert plan["degradation_risks"]
    assert plan["recipe_id"] == "traffic.deep_anomaly.v1"


def test_replan_records_diff_and_invalidates_confirmation() -> None:
    plan = {"plan_id": "p1", "run_id": "r1", "level": "A3", "version": 1,
            "status": "awaiting_confirmation", "scope": {"video_ids": ["v1"]},
            "estimated_cost": {"calls": 40}, "steps": []}
    updated = planning.replan(plan, {"estimated_cost": {"calls": 80},
                                     "scope": {"video_ids": ["v1", "v2"]}}, reason="new_video")
    assert updated["version"] == 2
    assert updated["status"] == "awaiting_confirmation"
    assert updated["diff_from_previous"]["reason"] == "new_video"
    assert "estimated_cost" in updated["diff_from_previous"]["changed"]


def test_product_ui_question_is_not_video_forensics() -> None:
    """2026-10-25 实测：带视频会话里“你还是深度推理啊，AR HUD”被当成视频内容问题，
    跑了一轮“未发现 AR HUD 图形界面元素”的取证。产品功能词必须短路到平台问答。"""
    record = intent_mod.classify("你还是深度推理啊，AR HUD", context={"video_ids": ["v1"]})
    assert record.slots.general_question is True
    assert record.slots.scope == "none"


def test_product_ui_terms_with_video_content_still_go_to_video() -> None:
    """真在问画面内容（“视频里/画面中”）时，不按产品问题短路。"""
    record = intent_mod.classify("视频画面里的 AR HUD 显示什么", context={"video_ids": ["v1"]})
    assert record.slots.general_question is False
