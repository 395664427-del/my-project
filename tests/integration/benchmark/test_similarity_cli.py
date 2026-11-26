from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.eval_benchmark import main

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "specs/044-benchmark-vlx-harness/eval/paired-fixture.json"


def test_similarity_cli_writes_jsonl_and_bilingual_reports(tmp_path: Path) -> None:
    code = main(["similarity", "--input", str(FIXTURE), "--out", str(tmp_path)])
    assert code == 0
    similarity = tmp_path / "similarity.jsonl"
    zh = tmp_path / "report.zh.md"
    en = tmp_path / "report.en.md"
    assert similarity.is_file()
    assert zh.is_file() and en.is_file()
    row = json.loads(similarity.read_text().splitlines()[0])
    assert row["disclaimer"] == {"zh": "相似不代表正确", "en": "Similarity is not correctness"}
    assert "accuracy" not in row
    assert "相似不代表正确" in zh.read_text()
    assert "similarity is not correctness" in en.read_text()
    run = json.loads((tmp_path / "run.json").read_text())
    assert run["protocol_mode"] == "non_independent_regression"


def test_similarity_cli_is_fail_closed_on_bad_input(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "missing.json"
    code = main(["similarity", "--input", str(missing), "--out", str(tmp_path / "out")])
    assert code == 1
    captured = capsys.readouterr()
    assert '"status": "failed"' in captured.err


pytestmark = pytest.mark.integration
