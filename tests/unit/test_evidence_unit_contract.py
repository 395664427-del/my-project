"""v3 契约：问题级证据单元（FR-117 / SC-030）。"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO / "specs/033-agent-capability-system/contracts"
                     / "evidence-unit.json").read_text(encoding="utf-8"))

UNIT = {
    "unit_id": "eu_abc12345",
    "question": {"text": "第 3 秒有几辆车？", "lang": "zh", "hash": "abc12345"},
    "window": {"t_start": 2.0, "t_end": 4.0},
    "parent_segment_id": "seg_0001",
    "method": "detect_window",
    "validity": {"valid": True, "reason": ""},
    "status": "match",
    "evidence_frames": [{"t": 3.0, "ref": "var/frames/0003.jpg"}],
    "answer": {"zh": "2 辆", "en": "2 vehicles", "kind": "count"},
    "idempotency_key": "q-abc12345-2.0-4.0-detect",
    "version": 1,
    "fingerprint": {"index_version": "idx_v1", "tool_version": "detect@1"},
    "provenance": {"investigation_id": "inv_test01", "evidence_ids": ["obs_1"]},
}


def test_valid_unit_passes() -> None:
    jsonschema.validate(UNIT, SCHEMA)


def test_status_is_the_three_state_contract() -> None:
    for status in ("match", "mismatch", "stale"):
        jsonschema.validate({**UNIT, "status": status}, SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**UNIT, "status": "ok"}, SCHEMA)


def test_provenance_is_required() -> None:
    unit = dict(UNIT)
    unit.pop("provenance")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(unit, SCHEMA)


def test_evidence_frames_cannot_be_empty() -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**UNIT, "evidence_frames": []}, SCHEMA)


def test_invalid_measurement_must_carry_a_reason() -> None:
    """valid=False 时 reason 由写入方校验；契约层至少保证字段存在。"""
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**UNIT, "validity": {"valid": False}}, SCHEMA)


def test_idempotency_key_required() -> None:
    unit = dict(UNIT)
    unit.pop("idempotency_key")
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(unit, SCHEMA)
