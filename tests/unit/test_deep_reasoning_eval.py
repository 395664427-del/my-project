"""T098–T101：评测 runner 的纯函数与 dry-run 诚实性。"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.eval import deep_reasoning
from panoptes.agent.reasoning.coverage import build_coverage


def _case(**overrides) -> dict:
    case = {
        "case_id": "dr_001",
        "question": "碰撞发生在第几秒？",
        "question_type": "T2",
        "answer": {"zh": "3.2 秒左右", "en": "Around 3.2 s"},
        "acceptable_answers": [{"zh": "3.2 秒", "en": "3.2 s"}],
        "reference_evidence": [{"start_s": 2.0, "end_s": 4.0, "kind": "event"}],
        "should_refuse": False,
    }
    case.update(overrides)
    return case


def test_load_cases_reads_60_drafts() -> None:
    cases = deep_reasoning.load_cases()
    assert len(cases) == 60
    assert all(case["case_id"].startswith("dr_") for case in cases)


def test_dry_run_reports_no_metrics(tmp_path: Path) -> None:
    report = deep_reasoning.run(out_dir=tmp_path, allow_cost=False)
    assert report["status"] == "dry_run"
    assert report["cases"] == 60
    assert report["metrics"]["answer_acceptability"] == "unverified"
    assert report["failures"] == []
    assert "未调用模型" in report["report_md"]


def test_parse_time_handles_clock_and_seconds() -> None:
    assert deep_reasoning.parse_time("事件发生在 3:44 附近") == 224.0
    assert deep_reasoning.parse_time("接触在 3.2 秒") == 3.2
    assert deep_reasoning.parse_time("无法确定") is None


def test_temporal_error_compares_to_event_centre() -> None:
    assert deep_reasoning.temporal_error("3.2 秒左右", _case()) == pytest.approx(0.2)
    assert deep_reasoning.temporal_error("无法确定", _case()) is None


def test_acceptable_and_refusal_rules() -> None:
    case = _case()
    assert deep_reasoning.acceptable("碰撞在 3.2 秒左右", case)
    assert not deep_reasoning.acceptable("画面里有三辆车", case)
    assert deep_reasoning.refuses("无法确定：证据不足")
    assert deep_reasoning.refusal_correct("无法确定", _case(should_refuse=True))
    assert not deep_reasoning.refusal_correct("碰撞在 3 秒", _case(should_refuse=True))


def test_coverage_completeness_uses_ranges() -> None:
    report = build_coverage(
        level="A2", video_ids=["v1"], duration_s=30.0,
        fine_ranges=[{"start_s": 0.0, "end_s": 10.0}],
        index_ranges=[{"start_s": 10.0, "end_s": 20.0}],
        sampling={"method": "m", "fps": 1.0, "max_frames": 45},
        index_version="v1", sufficient=True).as_dict()
    assert deep_reasoning.coverage_completeness(report) == 0.6667


def test_aggregate_splits_by_type() -> None:
    rows = [
        {"case_id": "dr_001", "question_type": "T2", "acceptable": True,
         "refusal_correct": True, "temporal_error_s": 0.5, "coverage": 0.8,
         "citation_rate": 1.0, "calls": 2, "tokens": 100, "termination": "sufficient",
         "latency_s": 1.0},
        {"case_id": "dr_002", "question_type": "T2", "acceptable": False,
         "refusal_correct": True, "temporal_error_s": None, "coverage": 0.4,
         "citation_rate": 0.5, "calls": 1, "tokens": 50, "termination": "budget",
         "latency_s": 0.5},
    ]
    metrics = deep_reasoning._aggregate(rows)
    assert metrics["cases"] == 2
    assert metrics["acceptable_rate"] == 0.5
    assert metrics["by_type"]["T2"]["cases"] == 2
    assert metrics["citation_rate"] == 0.75
