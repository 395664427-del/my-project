"""052 D6（T015）：计数命题类型词形收敛 + 模板区剥离。

提示词模板表头 `Table 2 | Incident Type | Count` 不再使整轮命题被判
unique_entity_count（现状红：裸子串 "count" 命中）；真实计数问法不回归。
"""
from __future__ import annotations

from panoptes.agent.core import _infer_session_claim_types


def test_table_header_count_no_longer_misclassifies():
    prompt = (
        "You are a video violence incident analyst. Output: Table 1 | Time | Event. "
        "Table 2 | Incident Type | Count. Check the corridor carefully.")
    types = _infer_session_claim_types(prompt, video_count=1)
    assert "unique_entity_count" not in types      # 现状红


def test_real_count_questions_still_match():
    assert "unique_entity_count" in _infer_session_claim_types(
        "how many people are in the hall?", video_count=1)
    assert "unique_entity_count" in _infer_session_claim_types(
        "统计画面里有多少人", video_count=1)


def test_counting_gerund_and_phrase_forms_match():
    assert "unique_entity_count" in _infer_session_claim_types(
        "counting the passengers crossing the gate", video_count=1)
    assert "unique_entity_count" in _infer_session_claim_types(
        "count the number of vehicles", video_count=1)


def test_bare_count_word_in_instruction_still_tolerated():
    # 指令语境的 "count ..." 祈使句仍应命中（真实计数任务）
    assert "unique_entity_count" in _infer_session_claim_types(
        "Please count all pedestrians", video_count=1)
