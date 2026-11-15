"""T155 / FR-110：档位不得回潮（执行与计划代码禁止按 level 分支）。

门禁脚本 = `scripts/check_no_ladder.py`；本文件既测“当前仓库是干净的”，
也测“注入一条档位分支会被抓到”，避免门禁只是摆设。
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_no_ladder", REPO / "scripts" / "check_no_ladder.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module  # dataclass 需要模块在 sys.modules 里
    spec.loader.exec_module(module)
    return module


def test_repository_has_no_ladder_branches() -> None:
    gate = _gate()
    findings = gate.scan()
    assert findings == [], [item.as_dict() for item in findings]


def test_injected_level_comparison_is_caught() -> None:
    gate = _gate()
    source = "def f(plan):\n    if plan.level == 'A3':\n        return 1\n    return 0\n"
    found = gate.scan_source(source, "x.py")
    assert any(item.kind == "level_comparison" for item in found), found


def test_injected_dict_get_level_is_caught() -> None:
    gate = _gate()
    source = "def f(plan):\n    if plan.get('level') == 'A4':\n        return 1\n"
    found = gate.scan_source(source, "x.py")
    assert any(item.kind == "level_comparison" for item in found), found


def test_injected_ladder_literal_branch_is_caught() -> None:
    gate = _gate()
    source = "def f(x):\n    if x in ('A3', 'A4'):\n        return 1\n"
    found = gate.scan_source(source, "x.py")
    assert any(item.kind == "ladder_comparison" for item in found), found


def test_injected_levels_import_is_caught() -> None:
    gate = _gate()
    source = "from panoptes.agent.loop.dispatch import LEVELS\n"
    found = gate.scan_source(source, "x.py")
    assert any(item.kind == "levels_import" for item in found), found


def test_labels_and_mappings_are_allowed() -> None:
    gate = _gate()
    source = (
        "def f(compose, shape):\n"
        "    compose(level='A0', zh='x', en='y')\n"
        "    LABELS = {'A3': 'pipeline', 'A4': 'multi'}\n"
        "    return LABELS.get(shape, 'A2')\n"
    )
    assert gate.scan_source(source, "x.py") == []


def test_cli_exits_zero_and_reports_json() -> None:
    proc = subprocess.run([sys.executable, str(REPO / "scripts/check_no_ladder.py"), "--json"],
                          cwd=REPO, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is True and payload["findings"] == []


def test_cli_exits_nonzero_when_a_file_is_missing() -> None:
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts/check_no_ladder.py"),
         "--target", "src/panoptes/agent/loop/does_not_exist.py"],
        cwd=REPO, capture_output=True, text=True)
    assert proc.returncode == 1
    assert "missing" in proc.stdout
