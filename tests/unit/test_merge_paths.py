"""T084：A0/A1/A2 合并路径（033 P8 · S3 影子实现 · 未接分发）。

机制级验收：

1. **三路径**：不需要证据 → `direct`；能用索引/产物答 → `retrieval`（工具）；
   要看画面且视觉可用 → `observe`（工具子集）。
2. **澄清 = 缺槽**：缺 video/target/time_range 等槽位时 `direct` + `clarifying_slots`，
   不是另开一类"澄清意图"。
3. **缺能力不硬选**：无模型/无索引/无视觉时给降级原因并回退；
   既不能检索也不能看画面时如实说"未检索/未看画面"。
4. 输出确定：ops 是 `PRIMITIVES` 的子集且按枚举顺序；同输入重复调用一致。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import merge_paths as mp
from panoptes.agent.tools import PRIMITIVES

VIDEO = {"id": "v_0123456789abcdef", "duration_s": 42.58}
CAPS = {"has_model": True, "has_vision": True}


def path_of(question: str, context: dict | None = None) -> dict:
    return mp.merged_path(question, context or {})


def codes(result: dict) -> list[str]:
    return [item["code"] for item in result["reasons"]]


# ---------------------------------------------------------------------------
# 三路径
# ---------------------------------------------------------------------------
def test_general_question_answers_directly() -> None:
    result = path_of("今天几号？")
    assert result["path"] == "direct"
    assert result["ops"] == []
    assert result["clarifying_slots"] == []
    assert result["requires_clarification"] is False
    assert result["degraded"] is False
    assert "direct_no_evidence_needed" in codes(result)
    assert result["reasons_zh"] and result["reasons_en"]


def test_metadata_question_is_direct_even_with_video() -> None:
    result = path_of("这段视频时长多少？", {"video": VIDEO, **CAPS})
    assert result["path"] == "direct"
    assert result["ops"] == []
    assert "direct_metadata" in codes(result)
    assert "不逐帧看画面" in result["reasons"][0]["zh"]


def test_retrieval_uses_index_tool() -> None:
    result = path_of("之前有没有拍到白色面包车的片段？",
                     {"has_model": True, "has_index": True})
    assert result["path"] == "retrieval"
    assert result["ops"] == ["skim"]
    assert result["clarifying_slots"] == []
    assert "retrieval_tool" in codes(result)
    assert "检索是工具" in result["reasons"][0]["zh"]


def test_retrieval_can_use_existing_artifacts_without_index() -> None:
    result = path_of("上次的报告里写了什么？",
                     {"has_model": True, "task_id": "task_0123456789", "has_artifacts": True})
    assert result["path"] == "retrieval"
    assert result["ops"] == ["catalog"]
    assert "retrieval_tool" in codes(result)


def test_observe_is_a_tool_subset() -> None:
    result = path_of("第 3 秒画面里有几个人？", {"video": VIDEO, **CAPS})
    assert result["path"] == "observe"
    assert result["ops"] == ["scan", "focus", "revisit"]
    assert set(result["ops"]) <= set(PRIMITIVES)
    assert "observe_tool_subset" in codes(result)
    assert "不做事件定性" in result["reasons"][0]["zh"]


def test_observe_ops_expand_with_detector_and_ocr() -> None:
    result = path_of("第 3 秒画面里有几个人？", {
        "video": VIDEO, **CAPS, "has_detector": True, "has_ocr": True})
    assert result["path"] == "observe"
    assert result["ops"] == [op for op in PRIMITIVES
                             if op in {"scan", "focus", "revisit", "track", "measure", "read_text"}]
    assert "track" in result["ops"] and "measure" in result["ops"]
    assert "read_text" in result["ops"]


# ---------------------------------------------------------------------------
# 澄清 = 缺槽
# ---------------------------------------------------------------------------
def test_missing_video_slot_triggers_clarification() -> None:
    result = path_of("视频里有没有人闯入？")
    assert result["path"] == "direct"
    assert result["requires_clarification"] is True
    assert result["clarifying_slots"] == ["video_id"]
    assert "clarify_missing_slots" in codes(result)
    assert "视频" in result["reasons"][0]["zh"]
    assert "video" in result["reasons"][0]["en"]


def test_declared_and_required_slots_are_reported_in_order() -> None:
    result = path_of("看看有没有异常", {"slots": {"target": ""}, "video": VIDEO})
    assert result["clarifying_slots"] == ["target"]

    required = path_of("看一下这段", {"video": VIDEO, "required_slots": ["time_range"]})
    assert required["clarifying_slots"] == ["time_range"]

    combined = path_of("看看有没有异常", {"slots": {"target": "", "time_range": ""},
                                          "required_slots": ["target"]})
    assert combined["clarifying_slots"] == ["time_range", "target"]


def test_empty_question_asks_for_the_question() -> None:
    result = path_of("   ")
    assert result["clarifying_slots"] == ["question"]
    assert result["requires_clarification"] is True


def test_retrieval_does_not_require_a_specific_video() -> None:
    result = path_of("之前有没有拍到白色面包车的片段？", {"has_model": True, "has_index": True})
    assert result["clarifying_slots"] == []
    assert result["path"] == "retrieval"


# ---------------------------------------------------------------------------
# 缺能力不硬选（降级）
# ---------------------------------------------------------------------------
def test_observe_degrades_to_retrieval_without_vision() -> None:
    result = path_of("视频里有没有人闯入？", {
        "video": VIDEO, "has_model": True, "has_vision": False, "has_index": True})
    assert result["path"] == "retrieval"
    assert result["degraded"] is True
    assert result["degradation"]["code"] == "vision_missing_fallback_retrieval"
    assert "不冒充已看" in result["degradation"]["zh"]
    assert "without pretending" in result["degradation"]["en"]


def test_observe_degrades_to_direct_without_vision_or_index() -> None:
    result = path_of("视频里有没有人闯入？", {"video": VIDEO})
    assert result["path"] == "direct"
    assert result["ops"] == []
    assert result["degraded"] is True
    assert result["degradation"]["code"] == "vision_missing"
    assert "没看" in result["degradation"]["zh"] and "没异常" in result["degradation"]["zh"]
    assert "not watched" in result["degradation"]["en"]


def test_retrieval_without_index_but_with_video_and_vision_falls_to_observe() -> None:
    result = path_of("之前有没有拍到白色面包车的片段？",
                     {"video": VIDEO, "has_model": True, "has_vision": True})
    assert result["path"] == "observe"
    assert result["degraded"] is True
    assert result["degradation"]["code"] == "index_missing_fallback_observe"


def test_retrieval_without_index_or_video_falls_to_direct() -> None:
    result = path_of("之前有没有拍到白色面包车的片段？", {})
    assert result["path"] == "direct"
    assert result["degraded"] is True
    assert result["degradation"]["code"] == "retrieval_unavailable_no_video"


def test_retrieval_without_model_is_lexical_only() -> None:
    result = path_of("之前有没有拍到白色面包车的片段？", {"has_index": True})
    assert result["path"] == "retrieval"
    assert result["ops"] == ["skim"]
    assert result["degraded"] is True
    assert result["degradation"]["code"] == "model_missing_lexical_only"
    assert "词法" in result["degradation"]["zh"]
    assert "lexical" in result["degradation"]["en"]


def test_undeclared_capabilities_are_flagged_not_guessed() -> None:
    result = path_of("第 3 秒画面里有几个人？", {"video": VIDEO, "has_model": True, "has_vision": True})
    assert result["path"] == "observe"
    assert "capabilities_undeclared" not in codes(result)  # 已声明
    assert result["declared_capabilities"]["has_vision"] is True

    missing = path_of("第 3 秒画面里有几个人？", {"video": VIDEO, "has_vision": True})
    assert missing["path"] == "retrieval" or missing["path"] == "direct"
    assert "capabilities_undeclared" in codes(missing) or "vision_missing" in codes(missing)


# ---------------------------------------------------------------------------
# 显式请求
# ---------------------------------------------------------------------------
def test_explicit_retrieval_is_honored() -> None:
    result = path_of("第 3 秒画面里有几个人？", {
        "video": VIDEO, **CAPS, "has_index": True, "requested_path": "search"})
    assert result["explicit_request"] == "retrieval"
    assert result["path"] == "retrieval"
    assert "explicit_path" in codes(result)


def test_explicit_unavailable_path_is_not_hard_selected() -> None:
    result = path_of("视频里有没有人闯入？", {
        "video": VIDEO, "has_model": True, "has_vision": False, "has_index": True,
        "requested_path": "observe"})
    assert result["explicit_request"] == "observe"
    assert result["path"] != "observe"
    result_codes = codes(result)
    assert "requested_path_unavailable" in result_codes
    assert result["path"] == "retrieval"


# ---------------------------------------------------------------------------
# 确定性与结构
# ---------------------------------------------------------------------------
def test_ops_are_primitives_in_enum_order_and_deterministic() -> None:
    contexts = [
        {"video": VIDEO, **CAPS},
        {"video": VIDEO, **CAPS, "has_detector": True, "has_ocr": True},
        {"has_model": True, "has_index": True},
    ]
    questions = ["第 3 秒画面里有几个人？", "第 3 秒画面里有几个人？",
                 "之前有没有拍到白色面包车的片段？"]
    for question, context in zip(questions, contexts, strict=True):
        first = path_of(question, context)
        second = path_of(question, context)
        assert first == second
        assert first["ops"] == [op for op in PRIMITIVES if op in set(first["ops"])]
        assert set(first["ops"]) <= set(PRIMITIVES)


def test_output_has_bilingual_declarations_and_notes() -> None:
    result = path_of("第 3 秒画面里有几个人？", {"video": VIDEO, **CAPS})
    assert result["reasons_zh"] and result["reasons_en"]
    assert all(item["zh"] and item["en"] for item in result["reasons"])
    assert result["notes_zh"] and result["notes_en"]
    assert any("影子实现" in note for note in result["notes_zh"])
    assert any("not wired" in note for note in result["notes_en"])
