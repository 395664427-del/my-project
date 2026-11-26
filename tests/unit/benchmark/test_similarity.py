from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.eval.benchmark.contracts import BenchmarkRun, Facet
from panoptes.eval.benchmark.similarity import compare_answers, compare_time, lexical_similarity

ROOT = Path(__file__).resolve().parents[3]
FIXTURE = ROOT / "specs/044-benchmark-vlx-harness/eval/paired-fixture.json"
SCHEMA = ROOT / "specs/044-benchmark-vlx-harness/contracts/similarity-result.schema.json"


def run_document() -> BenchmarkRun:
    return BenchmarkRun.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_identical_structured_answers_agree_and_validate_schema() -> None:
    result = compare_answers(run_document().attempts[0])
    assert result.facets.conclusion.verdict == "agree"
    assert result.facets.detection_count.score == 1.0
    assert result.facets.unique_tracklet_count.score == 1.0
    assert result.time_comparison.iou == 1.0
    assert result.disclaimer["zh"] == "相似不代表正确"
    errors = list(Draft202012Validator(json.loads(SCHEMA.read_text())).iter_errors(result.model_dump(mode="json")))
    assert not errors, errors


def test_count_channels_never_collapse_into_one_count() -> None:
    run = run_document()
    pair = run.attempts[0]
    pair.external_answer.structured_facets["detection_count"] = 9
    pair.external_answer.structured_facets["unique_tracklet_count"] = 2
    result = compare_answers(pair)
    assert result.facets.detection_count.verdict == "conflict"
    assert result.facets.unique_tracklet_count.verdict == "agree"
    assert any(difference.kind == "count" for difference in result.differences)


def test_missing_time_is_unknown_not_zero_error() -> None:
    run = run_document()
    pair = run.attempts[0]
    pair.external_answer.structured_facets.pop("time_windows")
    result = compare_answers(pair)
    assert result.time_comparison.status == "missing_one_side"
    assert result.time_comparison.iou is None
    assert result.time_comparison.center_mae_s is None


def test_half_open_interval_iou_and_boundary_errors() -> None:
    comparison = compare_time(
        {"alignment_ref": "timing@1", "time_windows": [{"start_s": 0.0, "end_s": 4.0, "alignment_ref": "timing@1"}]},
        {"alignment_ref": "timing@1", "time_windows": [{"start_s": 2.0, "end_s": 6.0, "alignment_ref": "timing@1"}]},
    )
    assert comparison.status == "comparable"
    assert comparison.iou == pytest.approx(1 / 3)
    assert comparison.center_mae_s == 2
    assert comparison.boundary_mae_s == 2


def test_point_events_use_absolute_error_not_fake_iou() -> None:
    comparison = compare_time(
        {"alignment_ref": "timing@1", "point_events": [{"point_s": 2.0}]},
        {"alignment_ref": "timing@1", "point_events": [{"point_s": 2.5}]},
    )
    assert comparison.status == "comparable"
    assert comparison.iou is None
    assert comparison.center_mae_s == 0.5


def test_zero_length_window_is_rejected() -> None:
    with pytest.raises(ValueError, match="half-open positive"):
        compare_time(
            {"alignment_ref": "timing@1", "time_windows": [{"start_s": 1.0, "end_s": 1.0}]},
            {"alignment_ref": "timing@1", "time_windows": [{"start_s": 1.0, "end_s": 2.0}]},
        )


def test_lexical_similarity_is_deterministic_and_empty_is_unknown() -> None:
    assert lexical_similarity("接触 4 秒", "接触 4 秒").score == 1.0
    assert lexical_similarity("", "").__class__ is type(None)


def test_unknown_facet_requires_bilingual_reason() -> None:
    with pytest.raises(ValueError, match="localized reason"):
        Facet(
            verdict="unknown", score=None, our_refs=[], external_refs=[],
            reason_code=None, detail_zh=None, detail_en=None,
        )


pytestmark = pytest.mark.unit
