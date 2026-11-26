from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.eval.benchmark.contracts import HarnessAudit
from panoptes.eval.benchmark.harness_audit import audit_trace
from scripts.eval_benchmark import main

ROOT = Path(__file__).resolve().parents[3]
FEATURE = ROOT / "specs/044-benchmark-vlx-harness"
FIXTURE = FEATURE / "eval/harness-trace-fixture.json"
SCHEMA = FEATURE / "contracts/harness-audit.schema.json"


def document() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def validate_output(audit: HarnessAudit) -> dict:
    payload = json.loads(json.dumps(audit.model_dump(mode="json"), ensure_ascii=False, allow_nan=False))
    errors = list(Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).iter_errors(payload))
    assert not errors, errors
    assert HarnessAudit.model_validate(payload) == audit
    assert len({item.dimension for item in audit.items}) == 9
    assert all(item.evidence_refs for item in audit.items if item.required)
    return payload


def test_recorded_trace_to_versioned_audit_json_round_trip(tmp_path: Path) -> None:
    audit = audit_trace(document())
    payload = validate_output(audit)
    destination = tmp_path / "harness-audit.json"
    destination.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    restored = HarnessAudit.model_validate(json.loads(destination.read_text(encoding="utf-8")))
    assert restored.maturity_decision == "mechanism_pass"
    assert restored.our_attempt_id == "our_attempt_demo_1"
    assert all(item.status == "pass" for item in restored.items)
    assert any(reason.reason_code == "real_run_not_attested" for reason in restored.overall_limitations)


def test_failed_and_not_run_items_survive_serialization_without_a_total_score(tmp_path: Path) -> None:
    failed_document = document()
    failed_document["executed_tools"] = []
    failed_payload = validate_output(audit_trace(failed_document))
    assert failed_payload["maturity_decision"] == "blocked"
    assert "total_score" not in failed_payload
    assert next(item for item in failed_payload["items"] if item["dimension"] == "execution")["status"] == "fail"
    assert next(item for item in failed_payload["items"] if item["dimension"] == "tool_invocation")["status"] == "not_run"

    not_run_document = document()
    for key in ("evidence", "coverage", "lifecycle", "report"):
        not_run_document[key] = None
    not_run_payload = validate_output(audit_trace(not_run_document))
    assert not_run_payload["maturity_decision"] == "not_run"
    assert all("score" not in item for item in not_run_payload["items"])

    # Different recorded facts produce different immutable audit identities.
    assert failed_payload["audit_id"] != not_run_payload["audit_id"]
    first = tmp_path / "failed.json"
    second = tmp_path / "not-run.json"
    first.write_text(json.dumps(failed_payload, ensure_ascii=False), encoding="utf-8")
    second.write_text(json.dumps(not_run_payload, ensure_ascii=False), encoding="utf-8")
    assert first.read_text(encoding="utf-8") != second.read_text(encoding="utf-8")


def test_audit_does_not_mutate_recorded_trace_or_promote_optional_not_run() -> None:
    source = document()
    source["evidence"]["measurement"] = None
    source["evidence"]["measurement_requirement"] = "not_applicable"
    source["evidence"]["measurement_not_applicable_reason"] = "纯文字观察，无需测量"
    before = deepcopy(source)
    payload = validate_output(audit_trace(source))
    assert source == before
    measurement = next(item for item in payload["items"] if item["dimension"] == "measurement")
    assert measurement["status"] == "not_run"
    assert measurement["required"] is False
    assert payload["maturity_decision"] == "mechanism_pass"


def test_harness_cli_writes_typed_audit_and_bilingual_report(tmp_path: Path) -> None:
    assert main(["harness-audit", "--input", str(FIXTURE), "--out", str(tmp_path)]) == 0
    payload = json.loads((tmp_path / "harness-audit.json").read_text())
    assert payload["maturity_decision"] == "mechanism_pass"
    assert len(payload["items"]) == 9
    assert (tmp_path / "report.zh.md").is_file()
    assert (tmp_path / "report.en.md").is_file()


def test_harness_cli_rejects_planned_only_execution(tmp_path: Path) -> None:
    source = document()
    source["executed_tools"] = []
    input_path = tmp_path / "planned-only.json"
    input_path.write_text(json.dumps(source, ensure_ascii=False))
    assert main(["harness-audit", "--input", str(input_path), "--out", str(tmp_path / "out")]) == 0
    payload = json.loads((tmp_path / "out" / "harness-audit.json").read_text())
    assert payload["maturity_decision"] == "blocked"
    execution = next(item for item in payload["items"] if item["dimension"] == "execution")
    assert execution["status"] == "fail"


pytestmark = pytest.mark.integration
