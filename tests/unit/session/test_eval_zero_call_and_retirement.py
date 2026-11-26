"""043 T173: counterexample tests for retired evaluators and zero-call hard gates."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from panoptes.eval import bench, deep_reasoning

REPO = Path(__file__).resolve().parents[3]


def _load_script(name: str):
    path = REPO / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"test_{name}_mod", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_deep_reasoning_retires_legacy_controller_by_default(tmp_path: Path) -> None:
    report = deep_reasoning.run(allow_cost=True, limit=3, out_dir=tmp_path)
    assert report["status"] == "retired"
    assert report["retired"] is True
    assert report["model_calls"] == 0
    assert report["metrics"]["answer_acceptability"] == "unverified"


def test_deep_reasoning_zero_calls_never_writes_measured_and_keeps_errors_in_denominator(
    tmp_path: Path,
) -> None:
    calls = 0

    def zero_call_runner(case: dict, **_kwargs) -> dict:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TimeoutError("gateway timeout")
        return {
            "case_id": case["case_id"],
            "question_type": case["question_type"],
            "answer_zh": "3.2 秒左右",
            "coverage": {},
            "citations": [],
            "cost": {"calls": 0, "input_tokens": 0},
            "termination": "route_error",
            "latency_s": 0.01,
        }

    report = deep_reasoning.run(
        allow_cost=True, limit=2, out_dir=tmp_path / "zero", case_runner=zero_call_runner,
    )
    assert report["status"] == "blocked(no_model_call)"
    assert report["status"] != "measured"
    assert report["model_calls"] == 0
    assert report["metrics"]["cases"] == 2
    assert report["metrics"]["errors_in_denominator"] == 2
    assert report["metrics"]["answer_acceptability"] == "unverified"


def test_deep_reasoning_real_failure_remains_in_aggregate_denominator(tmp_path: Path) -> None:
    index = 0

    def mixed_runner(case: dict, **_kwargs) -> dict:
        nonlocal index
        index += 1
        if index == 1:
            raise RuntimeError("route_error")
        return {
            "case_id": case["case_id"],
            "question_type": case["question_type"],
            "answer_zh": str((case.get("answer") or {}).get("zh") or "无法确定"),
            "coverage": {},
            "citations": [{"citation_id": "c1", "accessible": True}],
            "cost": {"calls": 2, "input_tokens": 20},
            "termination": "answered",
            "latency_s": 0.2,
        }

    report = deep_reasoning.run(
        allow_cost=True, limit=2, out_dir=tmp_path / "mixed", case_runner=mixed_runner,
    )
    assert report["status"] == "measured"
    assert report["metrics"]["cases"] == 2
    assert report["metrics"]["error_count"] == 1
    # Only at most 1 of 2 succeeded because the failed case stayed in denominator.
    assert report["metrics"]["acceptable_rate"] <= 0.5


def test_bench_zero_calls_or_retired_never_emits_measured(tmp_path: Path) -> None:
    manifest = REPO / "eval" / "bench" / "traffic_quality_v1" / "manifest.yaml"
    gt = REPO / "eval" / "seed" / "gt_v3.yaml"
    no_cost = bench.run(
        manifest_path=manifest, gt_path=gt, out_dir=tmp_path / "no_cost",
        allow_cost=False, case_filter=["motorcycle_into_van_c01"],
    )
    assert no_cost.status == "blocked(no_model_call)"
    assert no_cost.model_calls == 0
    assert any("blocked(no_model_call)" in item for item in no_cost.failures)

    retired = bench.run(
        manifest_path=manifest, gt_path=gt, out_dir=tmp_path / "retired",
        allow_cost=True, case_filter=["motorcycle_into_van_c01"],
    )
    assert retired.status == "retired"
    assert any("retired" in item for item in retired.failures)


def test_eval_investigation_qa_blocks_zero_model_calls_and_retires_default(
    tmp_path: Path,
) -> None:
    qa = _load_script("eval_investigation_qa")
    neg = {"expect": "negative", "forbid_terms": ["逃出"]}
    answer = {
        "claims": [{"statement_zh": "未观察到动物逃出；未做语义解读。", "evidence": [{"observation_id": "obs_1"}]}],
        "coverage": {"unknown": [], "failed": []},
        "gaps": [],
    }
    res = qa.score(neg, answer, "", model_calls=0)
    assert res["verdict"] == "blocked(no_model_call)"
    summary = qa.summarize_rows([
        {"verdict": "ERROR", "model_calls": 0},
        {"verdict": "blocked(no_model_call)", "model_calls": 0},
    ])
    assert summary["status"] == "blocked(no_model_call)"
    assert summary["total"] == 2
    out_md = tmp_path / "qa" / "report.md"
    assert qa.main(["--out", str(out_md)]) == 3
    assert "retired" in (tmp_path / "qa" / "results.jsonl").read_text(encoding="utf-8")


def test_eval_evidence_loop_removes_history_autobind_and_keeps_errors(tmp_path: Path) -> None:
    script_text = (REPO / "scripts" / "eval_evidence_loop.py").read_text(encoding="utf-8")
    assert "repo.list_tasks" not in script_text
    assert "agent_runtime.answer_with_fallback" not in script_text

    mod = _load_script("eval_evidence_loop")
    out_json = tmp_path / "loop.json"
    assert mod.main(["--out", str(out_json)]) == 3
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["status"] == "retired"

    summary = mod.summarize_results([
        {"id": "c1", "model_calls": 0, "window_recall": 0.0, "answer_recall": 0.0, "error": "TimeoutError"},
        {"id": "c2", "model_calls": 0, "window_recall": 1.0, "answer_recall": 1.0},
    ])
    assert summary["status"] == "blocked(no_model_call)"
    assert summary["cases"] == 2
    assert summary["errors"] == 1
    assert summary["window_recall"] == "unverified"


def test_run_ablation_retires_default_and_never_hardcodes_no_memory_zero(
    tmp_path: Path,
) -> None:
    mod = _load_script("run_ablation")
    out_json = tmp_path / "ablation.json"
    assert mod.main(["--out", str(out_json)]) == 3
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["status"] == "retired"

    sample = mod._scenario_memory()
    assert sample["arms"]["no_memory_null"]["status"] == "blocked(not_run)"
    assert sample["arms"]["no_memory_null"]["ordinal_correct"] is None
