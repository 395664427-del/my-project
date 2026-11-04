"""判据渲染单测：声明式判据 → 统一提示词。

重点不是文案好不好看，而是**不允许退化成开放问句**：
正例、反例、反事实三段缺一不可；中英双语缺一即构造失败；闸门档不得要求 JSON。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.prompts.criteria import (
    Criterion,
    VerdictCriteria,
    build_criteria_prompt,
    render_prompt,
)
from panoptes.scenario.packs.train_verdict import (
    TRAIN_CRITERIA,
    build_gate_criteria,
    build_prompt,
)

CONTRACT = Path(__file__).resolve().parents[2] / "specs" / "031-adjudication-contract" / \
    "contracts" / "criteria.schema.json"


def _minimal(**over):
    base = dict(
        criteria_id="test.demo",
        version="1.0",
        subject_zh="某物",
        subject_en="something",
        positive=(Criterion("P1", "看得见", "visible"),),
        negative=(Criterion("N1", "看不见", "invisible"),),
        counterfactual="涂黑后还看得到吗？",
        counterfactual_en="Would it still be visible after blacking it out?",
        counterfactual_no="看不到 → 正常判",
        counterfactual_no_en="not visible → judge normally",
        counterfactual_yes="还看得到 → 按反例处理",
        counterfactual_yes_en="still visible → treat as negative",
        quote_hint="一句可见特征",
        quote_hint_en="one visible feature",
    )
    base.update(over)
    return VerdictCriteria(**base)


def test_train_prompt_has_all_three_sections():
    prompt = build_prompt()
    assert "【正例】" in prompt
    assert "【反例】" in prompt
    assert "【反事实检验】" in prompt


def test_every_criterion_code_appears_in_prompt():
    prompt = build_prompt()
    for c in (*TRAIN_CRITERIA.positive, *TRAIN_CRITERIA.negative):
        assert f"{c.code} {c.text_zh}" in prompt


def test_prompt_declares_field_and_json_only():
    prompt = build_prompt()
    assert '"train_present": true 或 false 或 null' in prompt
    assert "不要 markdown 代码块" in prompt


def test_render_is_deterministic():
    assert render_prompt(TRAIN_CRITERIA) == render_prompt(TRAIN_CRITERIA)


def test_criteria_without_negative_is_rejected():
    """没有反例的判据 = 开放问句，构造期就必须失败。"""
    with pytest.raises(ValueError):
        _minimal(negative=())


def test_duplicate_codes_are_rejected():
    with pytest.raises(ValueError):
        _minimal(positive=(Criterion("P1", "a", "a"), Criterion("P1", "b", "b")))


def test_missing_criteria_id_is_rejected():
    with pytest.raises(ValueError):
        _minimal(criteria_id="")


def test_missing_english_is_rejected():
    with pytest.raises(ValueError):
        _minimal(subject_en="")


def test_counterfactual_must_be_a_question():
    with pytest.raises(ValueError):
        _minimal(counterfactual="涂黑后仍然看得到", counterfactual_en="still visible")


def test_renderer_has_no_domain_words():
    """渲染器必须与领域无关（宪法 VII）：判据文本只来自场景包。"""
    src = Path(__file__).resolve().parents[2] / "src" / "panoptes" / "prompts" / "criteria.py"
    text = src.read_text(encoding="utf-8")
    for word in ("列车", "轨道", "行人", "车辆", "抛洒物", "逆行"):
        assert word not in text, f"渲染器里出现了领域词：{word}"


def test_gate_tier_asks_for_one_token_not_json():
    gate = build_criteria_prompt(build_gate_criteria())
    assert gate.tier == "gate"
    assert "不要输出 JSON" in gate.text
    assert "checks" not in gate.text
    assert "counterfactual" not in gate.text


def test_rendered_prompt_carries_refs():
    rendered = build_criteria_prompt(TRAIN_CRITERIA)
    assert rendered.criteria_ref == {"criteria_id": "rail.train_presence", "version": "2.0"}
    assert rendered.prompt_ref["name"] == "rail.train_presence"


def test_criteria_serialises_to_contract_schema():
    schema = json.loads(CONTRACT.read_text(encoding="utf-8"))
    try:
        from jsonschema import Draft202012Validator
    except Exception:  # pragma: no cover - jsonschema 缺失时跳过
        pytest.skip("jsonschema 不可用")
    Draft202012Validator(schema).validate(TRAIN_CRITERIA.to_dict())


def test_second_event_type_is_just_a_criteria_file():
    """SC-003：第二种事件类型只加一份判据，不新增解析器、不改管线。"""
    from panoptes.scenario.packs.escalator_verdict import (
        ESCALATOR_CRITERIA,
        build_prompt as build_escalator,
    )

    assert ESCALATOR_CRITERIA.criteria_id == "indoor.escalator_bulky_item"
    prompt = build_escalator()
    assert "【正例】" in prompt and "【反例】" in prompt and "【反事实检验】" in prompt


def test_second_event_type_matches_contract():
    from panoptes.scenario.packs.escalator_verdict import ESCALATOR_CRITERIA

    schema = json.loads(CONTRACT.read_text(encoding="utf-8"))
    try:
        from jsonschema import Draft202012Validator
    except Exception:  # pragma: no cover
        pytest.skip("jsonschema 不可用")
    Draft202012Validator(schema).validate(ESCALATOR_CRITERIA.to_dict())
