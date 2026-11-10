"""T014：分发基线指纹——文档字符串可改，词表/分支不可悄悄变。"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "dispatch_fingerprint.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("dispatch_fingerprint", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_baseline_matches_current_dispatch() -> None:
    proc = subprocess.run([sys.executable, str(SCRIPT), "--check"],
                          cwd=REPO, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "OK dispatch baseline" in proc.stdout


def test_docstring_change_does_not_change_fingerprint() -> None:
    mod = _load_module()
    a = 'def f():\n    """old"""\n    return ["车牌"]\n'
    b = 'def f():\n    """new docs"""\n    return ["车牌"]\n'
    assert mod.fingerprint_source(a, ["f"]) == mod.fingerprint_source(b, ["f"])


def test_word_table_change_changes_fingerprint() -> None:
    mod = _load_module()
    a = '_TERMS = ["车牌"]\n'
    b = '_TERMS = ["车牌", "包里"]\n'
    assert mod.fingerprint_source(a, ["_TERMS"]) != mod.fingerprint_source(b, ["_TERMS"])


def test_non_dispatch_body_change_is_ignored() -> None:
    """函数体里加一句普通语句（不碰分支/调用）不应触发分发漂移。"""
    mod = _load_module()
    a = 'def f(x):\n    if x: return 1\n    return 0\n'
    b = 'def f(x):\n    label = "citation"\n    if x: return 1\n    return 0\n'
    assert mod.fingerprint_source(a, ["f"]) == mod.fingerprint_source(b, ["f"])


def test_missing_symbol_is_a_drift() -> None:
    mod = _load_module()
    hashes = mod.fingerprint_source("def other():\n    pass\n", ["handle_turn"])
    assert "handle_turn" in hashes
    assert hashes["handle_turn"] == mod.fingerprint_source(
        "def other():\n    pass\n", ["handle_turn"])["handle_turn"]
