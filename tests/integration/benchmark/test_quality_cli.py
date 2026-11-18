from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.eval_benchmark import main

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "specs/044-benchmark-vlx-harness/eval/paired-fixture.json"


def test_quality_cli_preserves_unknown_assessments_and_costs(tmp_path: Path) -> None:
    assert main(["quality", "--input", str(FIXTURE), "--out", str(tmp_path)]) == 0
    row = json.loads((tmp_path / "quality.jsonl").read_text().splitlines()[0])
    assert row["comparison"] == "undecidable"
    assert row["independent_quality_claim"] is False
    assert row["dimensions"]["semantic"]["status"] == "unknown"
    assert row["dimensions"]["cost"]["status"] == "comparable"
    costs = json.loads((tmp_path / "costs.json").read_text())
    assert costs["external"]["usage"]["input_tokens"] is None
    summary = json.loads((tmp_path / "quality-summary.json").read_text())
    assert summary["status"] == "not_run"
    assert summary["provisional"] is True


def test_quality_cli_source_groups_are_opt_in_and_remain_provisional(tmp_path: Path) -> None:
    groups = tmp_path / "groups.json"
    groups.write_text(json.dumps({"pair_contact_demo_1": "source_a"}))
    assert main([
        "quality", "--input", str(FIXTURE), "--out", str(tmp_path / "out"),
        "--source-groups", str(groups), "--bootstrap-replicates", "20",
    ]) == 0
    summary = json.loads((tmp_path / "out" / "quality-summary.json").read_text())
    assert summary["source_group_count"] == 1
    assert summary["provisional"] is True
    assert summary["independent_quality_claim"] is False


pytestmark = pytest.mark.integration
