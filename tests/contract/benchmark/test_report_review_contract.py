from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.eval.benchmark.contracts import ReportReviewSet
from panoptes.eval.benchmark.report_review import (
    REVIEW_DIMENSIONS,
    add_review,
    append_adjudication,
    assess_professionalism,
    validate_review_set,
)

ROOT = Path(__file__).resolve().parents[3]
FEATURE = ROOT / "specs/044-benchmark-vlx-harness"
FIXTURE = FEATURE / "eval/report-review-fixture.json"
SCHEMA = FEATURE / "contracts/report-review.schema.json"


def fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def schema_errors(document: dict) -> list:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    return list(Draft202012Validator(schema).iter_errors(document))


def test_frozen_fixture_round_trips_through_contract_and_formal_gate() -> None:
    document = fixture()
    assert not schema_errors(document)
    validated = validate_review_set(ReportReviewSet.model_validate(document))
    assert validated.formal_conclusion_allowed is True
    assert validated.model_dump(mode="json")["reviews"] == document["reviews"]
    assert validated.model_dump(mode="json")["adjudications"] == document["adjudications"]
    assert not schema_errors(validated.model_dump(mode="json"))


def test_single_reviewer_is_an_observation_not_a_formal_conclusion() -> None:
    document = fixture()
    document["reviews"] = document["reviews"][:1]
    document["adjudications"] = []
    document["source_reveal"] = None
    document["formal_conclusion_allowed"] = False
    assert not schema_errors(document)

    validated = validate_review_set(document)
    assert validated.formal_conclusion_allowed is False
    assert len(validated.reviews) == 1
    assert validated.source_reveal is None
    assert not schema_errors(validated.model_dump(mode="json"))


def test_failed_deidentification_still_has_valid_observation_contract_but_no_formal_gate() -> None:
    document = fixture()
    document["blind_items"][0]["deidentification_status"] = "failed"
    document["blind_items"][0]["source_identifier_findings"] = ["model_or_brand@chars:0-7"]
    document["source_reveal"] = None
    document["formal_conclusion_allowed"] = False

    validated = validate_review_set(document)
    assert validated.formal_conclusion_allowed is False
    assert validated.blind_items[0].source_identifier_findings
    assert not schema_errors(validated.model_dump(mode="json"))


def test_new_adjudication_appends_without_mutating_contract_history() -> None:
    review_set = validate_review_set(fixture()).model_copy(update={"source_reveal": None, "formal_conclusion_allowed": False})
    before = deepcopy(review_set.model_dump(mode="json"))
    adjudication = deepcopy(review_set.adjudications[0].model_dump(mode="json"))
    adjudication["adjudication_id"] = "adjudication_demo_2"
    adjudication["reason_zh"] = "第二次裁决仅追加记录，第一次裁决保持不变。"
    adjudication["reason_en"] = "The second adjudication is appended while the first remains unchanged."

    updated = append_adjudication(review_set, adjudication)
    assert updated.model_dump(mode="json")["reviews"] == before["reviews"]
    assert updated.model_dump(mode="json")["adjudications"][0] == before["adjudications"][0]
    assert len(updated.adjudications) == 2
    assert not schema_errors(updated.model_dump(mode="json"))


def test_missing_dimension_and_invalid_score_fail_schema_and_typed_rubric() -> None:
    document = fixture()
    del document["reviews"][0]["dimensions"]["delivery"]
    assert schema_errors(document)
    with pytest.raises(ValueError):
        validate_review_set(document)

    document = fixture()
    document["reviews"][0]["dimensions"]["compliance"] = 0
    assert schema_errors(document)
    with pytest.raises(ValueError):
        validate_review_set(document)


def test_duplicate_reviewer_and_unknown_adjudication_reference_are_rejected() -> None:
    document = fixture()
    document["reviews"][1]["reviewer_id"] = document["reviews"][0]["reviewer_id"]
    document["formal_conclusion_allowed"] = False
    document["source_reveal"] = None
    with pytest.raises(ValueError, match="two different reviewers|active review"):
        validate_review_set(document)

    document = fixture()
    document["source_reveal"] = None
    document["formal_conclusion_allowed"] = False
    document["adjudications"][0]["review_refs"][1] = "missing_review"
    with pytest.raises(ValueError, match="unknown review"):
        validate_review_set(document)


def test_compliance_hard_gates_cover_all_required_dimensions() -> None:
    assert len(REVIEW_DIMENSIONS) == 7
    high_scores = {name: 5 for name in REVIEW_DIMENSIONS}
    missing_delivery = assess_professionalism(
        high_scores,
        hard_failures={"delivery": ["promised_file_replaced_by_prose"]},
    )
    scope_violation = assess_professionalism(
        high_scores,
        hard_failures={"compliance": ["strong_negation_outside_observed_scope"]},
    )
    missing_bilingual = assess_professionalism(high_scores, hard_failures={"bilingual": ["missing_en"]})
    assert not missing_delivery.passed
    assert not scope_violation.passed
    assert not missing_bilingual.passed
    assert assess_professionalism(high_scores).passed


pytestmark = pytest.mark.contract
