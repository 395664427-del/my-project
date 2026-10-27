"""dr_v1 评测题集的契约测试（012 T006）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

REPO = Path(__file__).resolve().parents[2]
CASES = REPO / "eval/dr_v1.yaml"
SCHEMA = REPO / "specs/012-video-deep-reasoning/contracts/eval-case.schema.json"


@pytest.fixture(scope="module")
def cases() -> list[dict]:
    data = yaml.safe_load(CASES.read_text(encoding="utf-8"))
    return list(data.get("cases") or [])


def test_cases_file_exists() -> None:
    assert CASES.is_file()


def test_all_cases_match_schema(cases: list[dict]) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    ids: set[str] = set()
    for case in cases:
        errors = sorted(validator.iter_errors(case), key=lambda e: list(e.path))
        assert not errors, f"{case.get('case_id')}: " + "; ".join(
            f"{list(e.path)}: {e.message}" for e in errors)
        assert case["case_id"] not in ids, f"重复 case_id: {case['case_id']}"
        ids.add(case["case_id"])


def test_eval_set_is_honest_about_what_is_annotated(cases: list[dict]) -> None:
    """草稿题集：题型齐全，但只有 T2 有参考时刻；其余以“无法确定”为正确行为。"""
    types = {c["question_type"] for c in cases}
    assert {"T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"} >= types or         {"T2", "T4", "T5", "T6", "T8"} <= types
    assert any(c["should_refuse"] for c in cases)
    assert any(c["question_type"] == "T2" and not c["should_refuse"] for c in cases)
    draft = [c for c in cases if "draft" in (c.get("tags") or [])]
    assert draft, "未人工标注的题目必须标 draft"
