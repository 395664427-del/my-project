from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.eval.benchmark.contracts import (
    AuditItem,
    EgressGrant,
    ExternalCallManifest,
    Facet,
    HarnessAudit,
    ReportReviewSet,
    SseStats,
)
from panoptes.eval.benchmark.redaction import assert_sanitized

ROOT = Path(__file__).resolve().parents[3]
FEATURE = ROOT / "specs/044-benchmark-vlx-harness"
SCHEMAS = FEATURE / "contracts"


def load(name: str):
    return json.loads((FEATURE / name).read_text(encoding="utf-8"))


def validate(schema_name: str, value):
    schema = json.loads((SCHEMAS / schema_name).read_text(encoding="utf-8"))
    return list(Draft202012Validator(schema).iter_errors(value))


def audit_document():
    dimensions = [
        "planning", "execution", "tool_invocation", "evidence", "coverage",
        "measurement", "lifecycle", "stop_delivery", "report_compliance",
    ]
    return {
        "schema_version": "044-harness-audit@1",
        "audit_id": "audit_test",
        "our_attempt_id": "our_test",
        "rules_version": "044-harness-rules@1",
        "items": [
            {
                "dimension": dimension,
                "status": "pass",
                "required": True,
                "evidence_refs": [f"fixture://{dimension}"],
                "violation_codes": [],
                "detail_zh": "通过",
                "detail_en": "Pass",
            }
            for dimension in dimensions
        ],
        "maturity_decision": "mechanism_pass",
        "overall_limitations": [],
    }


def external_document():
    return {
        "schema_version": "044-external-call-manifest@1",
        "external_attempt_id": "vlx_test",
        "public_request_id": "chatcmpl_test",
        "endpoint_fingerprint": "endpoint-fixture",
        "model": "vlx-vr",
        "parameters_hash": "parameters-fixture",
        "egress_grant": {
            "grant_id": "grant_test",
            "tenant_id": "tenant_test",
            "user_id": "user_test",
            "case_id": "case_test",
            "attempt_id": "vlx_test",
            "approval_ref": "approval-fixture",
            "storage_key": "tasks/tenant_test/user_test/task_test/egress.mp4",
            "url_sha256": "a" * 64,
            "expires_at": "2026-11-17T01:00:00Z",
            "status": "deleted",
            "quarantine_ref": "quarantine/historical.json",
            "deleted_at": "2026-11-17T00:30:00Z",
            "deletion_error": None,
        },
        "status": "completed",
        "answer_artifact_ref": "answer_test",
        "sse_stats": {
            "event_count": 3,
            "response_bytes": 300,
            "answer_chars": 10,
            "reasoning_chars_discarded": 5,
            "reasoning_bytes_discarded": 5,
            "empty_choices_seen": True,
            "done_seen": True,
        },
        "stop_status": "not_requested",
        "stop_error": None,
        "late_result_status": "none",
        "usage": None,
        "created_at": "2026-11-17T00:00:00Z",
        "ended_at": "2026-11-17T00:30:00Z",
    }


def test_all_schemas_are_valid_and_fixtures_pass() -> None:
    for path in (SCHEMAS).glob("*.json"):
        Draft202012Validator.check_schema(json.loads(path.read_text(encoding="utf-8")))
    assert not validate("benchmark-run.schema.json", load("eval/paired-fixture.json"))
    assert not validate("report-review.schema.json", load("eval/report-review-fixture.json"))
    assert_sanitized(load("eval/paired-fixture.json"))
    assert_sanitized(load("eval/report-review-fixture.json"))


def test_harness_requires_each_dimension_exactly_once() -> None:
    document = audit_document()
    assert not validate("harness-audit.schema.json", document)
    assert HarnessAudit.model_validate(document).maturity_decision == "mechanism_pass"
    document["items"][0]["dimension"] = "execution"
    assert validate("harness-audit.schema.json", document)
    with pytest.raises(ValueError, match="nine audit dimensions"):
        HarnessAudit.model_validate(document)


def test_external_completion_requires_done_answer_and_cleanup() -> None:
    document = external_document()
    assert not validate("external-call-manifest.schema.json", document)
    assert ExternalCallManifest.model_validate(document).status == "completed"
    document["sse_stats"]["done_seen"] = False
    assert validate("external-call-manifest.schema.json", document)
    with pytest.raises(ValueError, match="DONE"):
        ExternalCallManifest.model_validate(document)
    document = external_document()
    document["egress_grant"]["status"] = "delete_failed"
    assert validate("external-call-manifest.schema.json", document)


def test_unknown_facet_cannot_have_score() -> None:
    value = {
        "verdict": "unknown", "score": 1.0, "our_refs": [], "external_refs": [],
        "reason_code": "missing_evidence", "detail_zh": "缺证据", "detail_en": "Missing evidence",
    }
    with pytest.raises(ValueError, match="unknown facet"):
        Facet.model_validate(value)


def test_formal_blind_review_requires_different_people() -> None:
    document = load("eval/report-review-fixture.json")
    assert ReportReviewSet.model_validate(document).formal_conclusion_allowed
    document["reviews"][1]["reviewer_id"] = document["reviews"][0]["reviewer_id"]
    with pytest.raises(ValueError, match="two different reviewers"):
        ReportReviewSet.model_validate(document)


def test_delete_failed_requires_persistent_quarantine_and_bilingual_error() -> None:
    grant = external_document()["egress_grant"]
    grant.update({
        "status": "delete_failed",
        "quarantine_ref": None,
        "deleted_at": None,
        "deletion_error": {
            "reason_code": "delete_failed",
            "detail_zh": "删除失败",
            "detail_en": "Deletion failed",
        },
    })
    with pytest.raises(ValueError, match="quarantine"):
        EgressGrant.model_validate(grant)


pytestmark = pytest.mark.contract
