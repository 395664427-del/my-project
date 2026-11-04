"""031 US4 / SC-005：输出档位决定成本形态。

CI 里不调真实网关，只断言"要求模型输出什么"的结构差异：
闸门档只要一个判定词，裁决档要完整 JSON + 证据字段。
真实输出长度比在 quickstart 场景 4 的冒烟里记录。
"""

from __future__ import annotations

from panoptes.agent.verdict import parse_verdict, tier_summary
from panoptes.prompts.criteria import build_criteria_prompt
from panoptes.scenario.packs.train_verdict import (
    TRAIN_CRITERIA,
    build_gate_criteria,
)


def test_gate_prompt_asks_for_one_word_and_no_json():
    gate = build_criteria_prompt(build_gate_criteria()).text
    assert "只输出一个词" in gate
    assert "不要输出 JSON" in gate
    for field in ("checks", "negative_hit", "counterfactual", "confidence"):
        assert f'"{field}"' not in gate


def test_verdict_prompt_requires_structured_evidence():
    text = build_criteria_prompt(TRAIN_CRITERIA).text
    for field in ("checks", "negative_hit", "counterfactual", "quote", "confidence"):
        assert f'"{field}"' in text


def test_gate_and_verdict_are_recorded_with_their_tier():
    gate = parse_verdict("true", tier="gate")
    verdict = parse_verdict(
        '{"train_present": false, "checks": {"P1": false, "P2": false, "P3": false},'
        ' "negative_hit": "N4", "counterfactual": "不能，轨道带上没有车体",'
        ' "quote": "轨道带上只有道砟和行人", "confidence": "high"}',
        tier="verdict")
    assert gate.tier == "gate" and verdict.tier == "verdict"
    summary = tier_summary([gate, verdict])
    assert summary["gate"]["count"] == 1 and summary["verdict"]["count"] == 1
    # 结构上闸门输出必然短于裁决输出（真实比值见 quickstart 冒烟）
    assert summary["gate"]["avg_chars"] < summary["verdict"]["avg_chars"] / 3
