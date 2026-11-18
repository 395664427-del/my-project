from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.eval.benchmark.contracts import (
    BenchmarkRun,
    Dimension,
    QualityDimensions,
    QualityOutcome,
    Scorecard,
)
from panoptes.eval.benchmark.report import write_quality_outputs, write_report_review_outputs

ROOT = Path(__file__).resolve().parents[3]
FEATURE = ROOT / "specs/044-benchmark-vlx-harness"


def load(name: str):
    return json.loads((FEATURE / name).read_text(encoding="utf-8"))


def scorecard() -> Scorecard:
    return Scorecard(
        classification="complete_correct",
        strict_success=True,
        false_confidence=False,
        denominator_included=True,
        rules_version="043-investigation-score@1",
        violations=[],
    )


def test_quality_report_marks_regression_as_non_independent(tmp_path: Path) -> None:
    run = BenchmarkRun.model_validate(load("eval/paired-fixture.json"))
    outcome = QualityOutcome(
        schema_version="044-quality-outcome@1",
        quality_id="quality_demo",
        pair_id="pair_contact_demo_1",
        protocol_mode="non_independent_regression",
        our_scorecard=scorecard(),
        external_scorecard=scorecard(),
        dimensions=QualityDimensions(
            semantic=Dimension(our=True, external=True, status="comparable"),
            time=Dimension(our=0.0, external=0.0, status="comparable"),
            measurement=Dimension(our=True, external=True, status="comparable"),
            evidence=Dimension(our=True, external=True, status="comparable"),
            cost=Dimension(our=1.0, external=1.2, status="comparable"),
        ),
        comparison="both_correct",
        difference_kind="both_correct",
        adjudication_refs=[],
        independent_quality_claim=False,
        limitations=[],
    )
    zh, en = write_quality_outputs(run, [outcome], tmp_path)
    assert "不是独立质量声明" in zh.read_text()
    assert "not an independent quality claim" in en.read_text()
    row = json.loads((tmp_path / "quality.jsonl").read_text().splitlines()[0])
    assert row["independent_quality_claim"] is False


def test_blind_review_report_preserves_formal_gate(tmp_path: Path) -> None:
    from panoptes.eval.benchmark.contracts import ReportReviewSet

    review = ReportReviewSet.model_validate(load("eval/report-review-fixture.json"))
    zh, en = write_report_review_outputs(review, tmp_path)
    assert "双人独立评审" in zh.read_text()
    assert "Independent dual review" in en.read_text()


pytestmark = pytest.mark.unit
