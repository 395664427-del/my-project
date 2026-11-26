"""012/011 单元：快/深路由的判定顺序与理由码（单一判定点）。

用户要求（2026-10-27）："模式应该是 agentic：基于用户的提示词和视频内容，判断是快速
出来还是深度推理，这个逻辑需要梳理一下"。这里把判定顺序钉成可执行断言：
显式模式 > 服务端开关 > 视觉可用性 > 提示词 > 索引 > 题型。
"""

from __future__ import annotations

import pytest

from panoptes.agent import routing

pytestmark = pytest.mark.unit


def _decide(**kw):
    base = dict(reasoning_mode="auto", settings_enabled=True, vision_ok=True,
                prompt_requests_depth=False, has_index=True, question_type="T1")
    base.update(kw)
    return routing.deep_decision(**base)


def test_explicit_modes_win_over_every_other_signal():
    assert _decide(reasoning_mode="off", prompt_requests_depth=True,
                   question_type="T5") == (False, "forced_fast")
    # 显式 deep 即使没索引、题型简单也照做（宪法 IX：显式选择直接执行）
    assert _decide(reasoning_mode="deep", has_index=False,
                   question_type="T1") == (True, "forced_deep")


def test_auto_routes_by_prompt_content_then_index_then_question_type():
    assert _decide(prompt_requests_depth=True, has_index=False)[1] == "prompt_requests_depth"
    assert _decide(has_index=False)[1] == "index_missing"
    assert _decide(question_type="T5")[1] == "question_type_needs_sequence"
    assert _decide(question_type="T1") == (False, "single_pass_sufficient")


def test_auto_never_pretends_to_observe_without_vision():
    """没有可用视觉模型时 auto 不启用深推理；理由码要说"没有"，不能说"没问题"。"""
    assert _decide(vision_ok=False) == (False, "vision_unavailable")
    assert _decide(settings_enabled=False)[1] == "deep_disabled_by_setting"


def test_record_is_bilingual_and_hides_signals_that_were_not_used():
    rec = routing.record(requested="auto", level="A0", executed="answer",
                         reason_code="direct_answer", intent="observe",
                         video_count=1)
    assert rec["policy"] == "auto" and rec["level"] == "A0"
    assert rec["reason"]["zh"] and rec["reason"]["en"]
    # A0 不查索引：信号必须是 None（"没查"≠"没有"）
    assert rec["signals"]["has_index"] is None
    assert rec["signals"]["vision_available"] is None


def test_record_policy_reflects_forced_modes():
    assert routing.record(requested="analysis", level="A2", executed="observe",
                          reason_code="forced_fast")["policy"] == "forced_fast"
    assert routing.record(requested="deep", level="A2", executed="deep",
                          reason_code="forced_deep")["policy"] == "forced_deep"


def test_level_reasons_cover_event_pipeline_and_retrieval():
    assert routing.reason_for_level("A3", intent="analyze") == "event_level_task"
    assert routing.reason_for_level("A4", intent="compare") == "multi_video"
    assert routing.reason_for_level("A3", intent="act") == "write_action"
    assert routing.reason_for_level("A1", intent="search") == "retrieve"
    assert routing.reason_for_level("A1", intent="report", has_task=True) == "read_report"
    assert routing.reason_for_level("A0", intent="clarify") == "need_clarification"
    assert routing.executed_for_level("A3") == "pipeline"
    assert routing.executed_for_level("A2", deep=True) == "deep"


def test_every_reason_code_is_bilingual():
    for code, (zh, en) in routing.REASONS.items():
        assert zh and en, code
        assert zh != code and en != code, code


def test_mode_labels_are_bilingual():
    assert routing.mode_label("auto", "zh") == "自动（Agent 判档）"
    assert routing.mode_label("auto", "en") == "Auto (agent decides)"
