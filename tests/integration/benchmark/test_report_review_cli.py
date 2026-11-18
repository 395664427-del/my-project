from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.eval_benchmark import main

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "specs/044-benchmark-vlx-harness/eval/report-review-fixture.json"


def test_existing_blind_review_set_is_recomputed_and_written(tmp_path: Path) -> None:
    assert main(["report-review", "--input", str(FIXTURE), "--out", str(tmp_path)]) == 0
    result = json.loads((tmp_path / "report-review.json").read_text())
    assert result["formal_conclusion_allowed"] is True
    assert len(result["reviews"]) == 2
    assert len(result["adjudications"]) == 1
    assert (tmp_path / "report.zh.md").is_file()
    assert (tmp_path / "report.en.md").is_file()


def test_single_reviewer_cannot_formalize_conclusion(tmp_path: Path) -> None:
    document = json.loads(FIXTURE.read_text())
    document["reviews"] = document["reviews"][:1]
    document["adjudications"] = []
    document["source_reveal"] = None
    source = tmp_path / "single.json"
    source.write_text(json.dumps(document, ensure_ascii=False))
    assert main(["report-review", "--input", str(source), "--out", str(tmp_path / "out")]) == 0
    result = json.loads((tmp_path / "out" / "report-review.json").read_text())
    assert result["formal_conclusion_allowed"] is False


pytestmark = pytest.mark.integration
