"""T108：60 秒墙钟基准的统计口径与 markdown 声明。

只测纯函数 + `--help` 的懒加载；不跑真实模型网关、不依赖 DB。
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "bench_60s.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("bench_60s", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_summarize_odd_samples() -> None:
    mod = _load_module()
    summary = mod._summarize([12.0, 10.0, 11.0])
    assert summary["median_s"] == 11.0
    assert summary["mean_s"] == 11.0
    assert summary["min_s"] == 10.0
    assert summary["max_s"] == 12.0
    assert summary["spread_s"] == 2.0
    assert summary["runs"] == 3


def test_summarize_even_samples_takes_middle_mean() -> None:
    mod = _load_module()
    summary = mod._summarize([4.0, 1.0, 3.0, 2.0])
    assert summary["median_s"] == 2.5
    assert summary["mean_s"] == 2.5
    assert summary["spread_s"] == 3.0
    assert summary["runs"] == 4


def test_summarize_single_sample() -> None:
    mod = _load_module()
    summary = mod._summarize([7.5])
    assert summary["median_s"] == 7.5
    assert summary["mean_s"] == 7.5
    assert summary["min_s"] == 7.5
    assert summary["max_s"] == 7.5
    assert summary["spread_s"] == 0.0
    assert summary["runs"] == 1


def test_summarize_rejects_empty_samples() -> None:
    mod = _load_module()
    try:
        mod._summarize([])
    except ValueError:
        return
    raise AssertionError("空样本必须报错，不能返回 0 值摘要")


def test_markdown_contains_median_and_scope_declaration() -> None:
    mod = _load_module()
    summary = mod._summarize([10.0, 12.0, 11.0])
    markdown = mod._render_markdown(
        summary,
        {
            "video_id": "v_demo",
            "video_duration_s": 60.0,
            "video_fps": 25.0,
            "samples": [10.0, 12.0, 11.0],
            "model": "off",
        },
    )
    assert "中位数" in markdown
    assert "11.000" in markdown
    assert "口径声明" in markdown
    assert "time.perf_counter" in markdown
    assert "无法判定" in markdown
    assert "不能替代" in markdown


def test_markdown_reports_baseline_delta_and_verdict() -> None:
    mod = _load_module()
    summary = mod._summarize([11.0, 11.0, 11.0])
    markdown = mod._render_markdown(
        summary,
        {
            "video_id": "v_demo",
            "video_duration_s": 60.0,
            "samples": [11.0, 11.0, 11.0],
            "baseline": {"median_s": 10.0, "source": "old-summary.json"},
        },
    )
    assert "+10.0%" in markdown
    assert "满足" in markdown

    worse = mod._render_markdown(
        mod._summarize([14.0]),
        {
            "video_id": "v_demo",
            "video_duration_s": 60.0,
            "baseline": {"median_s": 10.0, "source": "old-summary.json"},
        },
    )
    assert "+40.0%" in worse
    assert "不满足" in worse


def test_markdown_flags_non_60s_material() -> None:
    mod = _load_module()
    markdown = mod._render_markdown(
        mod._summarize([1.0]),
        {"video_id": "v_short", "video_duration_s": 42.583},
    )
    assert "≠ 60 秒" in markdown


def test_output_paths_write_md_and_same_stem_json() -> None:
    mod = _load_module()
    md_path, json_path = mod._output_paths("docs/upgrade-v2/benchmarks/2026-11.md")
    assert md_path.name == "2026-11.md"
    assert json_path.name == "2026-11.json"
    assert md_path.parent == json_path.parent


def test_help_does_not_import_panoptes() -> None:
    """`--help` 必须在 argparse 处结束：不得加载模型客户端/网关。"""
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
    assert "usage:" in proc.stdout
    assert proc.stdout.rstrip().endswith("HEAVY="), proc.stdout
