from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from panoptes.eval.benchmark.contracts import BenchmarkRun, LocalizedReason
from panoptes.eval.benchmark.quality import compare_cost_dimensions, evaluate_pair

ROOT = Path(__file__).resolve().parents[3]
FEATURE = ROOT / "specs/044-benchmark-vlx-harness"
FIXTURE = FEATURE / "eval/paired-fixture.json"
SCHEMA = FEATURE / "contracts/quality-outcome.schema.json"


def pair_document():
    run = BenchmarkRun.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))
    return run.attempts[0]


def score_payload(**updates):
    payload = {
        "case_answerability": "answerable",
        "expected_resolution": "answer",
        "run_status": "completed",
        "answer_correctness": "correct",
        "final_decision": "answered",
        "semantic_correct": True,
        "evidence_accessible": True,
        "evidence_supports_claim": True,
        "trace_valid": True,
        "reasoning_valid": True,
        "required_subgoals_closed": True,
        "delivery_complete": True,
        "scope_overclaim": False,
        "independent_run": True,
        "heldout_test": True,
        "certification_population": "test_general_30",
    }
    payload.update(updates)
    return payload


def assessment(payload):
    return {"score": payload, "time": True, "measurement": True}


def validate_schema(outcome):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return list(Draft202012Validator(schema).iter_errors(outcome.model_dump(mode="json")))


def test_quality_outcome_matches_frozen_json_schema() -> None:
    outcome = evaluate_pair(
        pair_document(),
        our=assessment(score_payload(evidence_supports_claim=False)),
        external=assessment(score_payload()),
        protocol_mode="fresh_independent",
        adjudication_refs=["gt://independent/contract-case"],
    )
    assert not validate_schema(outcome), validate_schema(outcome)
    assert outcome.dimensions.semantic.our is True
    assert outcome.dimensions.evidence.our is False
    assert all(item.detail_zh and item.detail_en for item in outcome.limitations)


def test_regression_and_unknown_costs_validate_without_fake_values() -> None:
    outcome = evaluate_pair(pair_document())
    assert not validate_schema(outcome), validate_schema(outcome)
    assert outcome.protocol_mode == "non_independent_regression"
    assert outcome.independent_quality_claim is False
    assert outcome.comparison == "undecidable"
    input_tokens = compare_cost_dimensions(pair_document())["input_tokens"]
    assert input_tokens.status == "unknown"
    assert input_tokens.our is None
    assert input_tokens.external is None
    assert pair_document().external_cost.usage.input_tokens is None


def test_localized_limitations_require_both_languages() -> None:
    with pytest.raises(ValidationError):
        LocalizedReason.model_validate({
            "reason_code": "missing_english",
            "detail_zh": "缺英文",
            "detail_en": "",
        })


pytestmark = pytest.mark.contract
