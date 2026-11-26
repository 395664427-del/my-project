"""契约测试：3 份 JSON Schema 与运行时记录结构一致（031 T002）。

不做业务断言，只保证"我们承诺的结构"确实成立——
尤其 `negative.minItems=1`（缺反例即不完整）与 `unreviewed` 必须带 `reason_code`。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.verdict import parse_verdict
from panoptes.scenario.packs.train_verdict import TRAIN_CRITERIA

CONTRACTS = Path(__file__).resolve().parents[2] / "specs" / "031-adjudication-contract" / "contracts"


def _load(name: str) -> dict:
    return json.loads((CONTRACTS / name).read_text(encoding="utf-8"))


def test_schemas_are_valid_draft_2020_12():
    pytest.importorskip("jsonschema")
    from jsonschema import Draft202012Validator

    for name in ("criteria.schema.json", "verdict-record.schema.json", "pack-verdict.schema.json"):
        Draft202012Validator.check_schema(_load(name))


def test_negative_criteria_are_mandatory():
    schema = _load("criteria.schema.json")
    assert schema["properties"]["negative"]["minItems"] == 1
    assert schema["properties"]["positive"]["minItems"] == 1


def test_train_criteria_matches_contract():
    pytest.importorskip("jsonschema")
    from jsonschema import Draft202012Validator

    Draft202012Validator(_load("criteria.schema.json")).validate(TRAIN_CRITERIA.to_dict())


def test_unreviewed_carries_reason_code():
    pytest.importorskip("jsonschema")
    from jsonschema import Draft202012Validator

    v = parse_verdict("", key="train_present")
    doc = {
        "attempts": [{
            "state": v.state,
            "reason_code": v.reason_code,
            "parse_mode": v.parse_mode,
            "evidence": {
                "quote": v.quote,
                "checks": v.checks,
                "negative_hit": v.negative_hit,
                "counterfactual_answer": v.counterfactual,
            },
            "confidence": v.confidence,
            "criteria_ref": {"criteria_id": "rail.train_presence", "version": "2.0"},
            "prompt_ref": {"name": "rail.train_presence", "version": "2.0"},
            "model": "test-model",
            "at": "2026-11-04T00:00:00+08:00",
            "raw_excerpt": "",
        }],
        "consistency": "single",
        "final_state": "unreviewed",
        "evidence_complete": False,
    }
    Draft202012Validator(_load("verdict-record.schema.json")).validate(doc)


def test_confirmed_must_not_carry_reason_code():
    from panoptes.agent.verdict import Verdict

    with pytest.raises(ValueError):
        Verdict("confirmed", "json", reason_code="timeout")
