"""T088：机制级消融的统计口径与 fixture 断言。

只测纯函数 + 两条真实库代码路径的 fixture 结果；不读媒体、不调用模型网关。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "run_ablation.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("run_ablation", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_stats_odd_samples() -> None:
    mod = _load_module()
    stats = mod._stats([1.0, 2.0, 3.0])
    assert stats["runs"] == 3
    assert stats["median"] == 2.0
    assert stats["mean"] == 2.0
    assert stats["variance"] == 2.0 / 3.0
    assert stats["stdev"] > 0
    assert stats["min"] == 1.0
    assert stats["max"] == 3.0


def test_stats_even_samples() -> None:
    mod = _load_module()
    stats = mod._stats([4.0, 1.0, 3.0, 2.0])
    assert stats["runs"] == 4
    assert stats["median"] == 2.5
    assert stats["mean"] == 2.5
    assert stats["variance"] == 1.25


def test_stats_single_and_empty() -> None:
    mod = _load_module()
    single = mod._stats([7.5])
    assert single["runs"] == 1
    assert single["median"] == 7.5
    assert single["variance"] == 0.0
    try:
        mod._stats([])
    except ValueError:
        return
    raise AssertionError("空样本必须报错，不能返回 0 方差")


def test_summarize_runs_reports_runs_median_variance() -> None:
    mod = _load_module()
    summary = mod._summarize_runs([
        {"metrics": {"frames": 24.0, "target_hit": 1.0}, "wall_ms": 10.0},
        {"metrics": {"frames": 24.0, "target_hit": 1.0}, "wall_ms": 14.0},
        {"metrics": {"frames": 24.0, "target_hit": 1.0}, "wall_ms": 12.0},
    ])
    assert summary["summary"]["frames"]["runs"] == 3
    assert summary["summary"]["frames"]["median"] == 24.0
    assert summary["summary"]["frames"]["variance"] == 0.0
    assert summary["wall_ms"]["median"] == 12.0
    assert len(summary["samples"]) == 3


def test_delta_uses_medians_and_pct() -> None:
    mod = _load_module()
    control = {"frames": {"median": 24.0}, "target_hit": {"median": 1.0}}
    treatment = {"frames": {"median": 16.0}, "target_hit": {"median": 1.0}}
    delta = mod._delta(control, treatment)
    assert delta["frames"]["delta"] == -8.0
    assert delta["frames"]["delta_pct"] == pytest.approx(-100.0 / 3.0)
    assert delta["target_hit"]["delta"] == 0.0


def test_fixed_vs_dynamic_fixture_uses_real_locate_paths() -> None:
    mod = _load_module()
    sample = mod._scenario_fixed_vs_dynamic()
    fixed = sample["arms"]["fixed_window_fallback"]
    dynamic = sample["arms"]["dynamic_candidate_ranking"]
    assert fixed["target_hit"] == 1
    assert dynamic["target_hit"] == 1
    assert fixed["windows"] == 3
    assert dynamic["windows"] == 2
    assert dynamic["frames"] < fixed["frames"]
    assert dynamic["covered_s"] < fixed["covered_s"]
    assert dynamic["target_frame_ratio"] > fixed["target_frame_ratio"]


def test_memory_fixture_timeline_answers_ordinals() -> None:
    mod = _load_module()
    sample = mod._scenario_memory()
    timeline = sample["arms"]["entity_timeline"]
    no_memory = sample["arms"]["no_memory_null"]
    assert timeline["ordinal_correct"] == 3
    assert timeline["new_windows"] == 0
    assert timeline["confidence_recorded"] == 3
    # T173: no_memory 臂不得硬编码 0 分，未跑实测必须标为 blocked(not_run)。
    assert no_memory["status"] == "blocked(not_run)"
    assert no_memory["ordinal_correct"] is None
    assert no_memory["new_windows"] is None
    assert sample["fixture"]["expected_occurrences_s"] == [2.0, 9.0, 17.0]


def test_verifier_fixture_blocks_false_claims() -> None:
    mod = _load_module()
    sample = mod._scenario_verifier()
    gate = sample["arms"]["verifier_gate"]
    no_gate = sample["arms"]["no_verifier_structural"]
    assert gate["in_body"] == 3
    assert gate["false_in_body"] == 0
    assert gate["body_precision"] == 1.0
    assert gate["judge_calls"] == 3
    assert no_gate["in_body"] == 5
    assert no_gate["false_in_body"] == 2
    assert no_gate["judge_calls"] == 0


def test_run_mechanism_marks_scope_and_repeats() -> None:
    mod = _load_module()
    report = mod._run_mechanism(("verifier",), 3)
    assert report["mode"] == "mechanism"
    # T173: gateway_calls == 0 时不得声称 passed/ok/measured，必须标 blocked(no_model_call)。
    assert report["status"] == "blocked(no_model_call)"
    assert report["repeats"] == 3
    assert report["gateway_calls"] == 0
    assert report["scope"]["mechanism_only"] is True
    assert report["scope"]["real_model"] is False
    assert "不得写成" in " ".join(report["scope"]["not_a_conclusion"])
    arm = report["scenarios"]["verifier"]["arms"]["verifier_gate"]
    assert arm["summary"]["false_in_body"]["runs"] == 3
    assert arm["summary"]["false_in_body"]["variance"] == 0.0
    assert report["scenarios"]["verifier"]["wall_ms"]["runs"] == 3


def test_real_mode_writes_blocked_report(tmp_path) -> None:
    mod = _load_module()
    out = tmp_path / "ablation-real.json"
    code = mod.main(["--real", "--out", str(out)])
    assert code == 3
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["mode"] == "real"
    assert report["status"] == "blocked"
    assert "gateway" in report["blocked_reason"]
    assert report["gateway_calls"] == 0
    assert report["scope"]["mechanism_only"] is False


def test_help_does_not_import_panoptes() -> None:
    code = (
        "import runpy, sys\n"
        f"sys.argv = [{str(SCRIPT)!r}, '--help']\n"
        "try:\n"
        f"    runpy.run_path({str(SCRIPT)!r}, run_name='__main__')\n"
        "except SystemExit:\n"
        "    pass\n"
        "heavy = [m for m in sys.modules if m == 'panoptes' or m.startswith('panoptes.')]\n"
        "print('HEAVY=' + ','.join(heavy))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.rstrip().endswith("HEAVY="), proc.stdout
