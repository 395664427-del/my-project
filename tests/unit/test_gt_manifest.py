"""T128：033 最小 GT 清单（16 例；unannotated 不进评分分母）。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
MANIFEST = REPO / "specs/033-agent-capability-system/gt/manifest.json"


def _module():
    spec = importlib.util.spec_from_file_location(
        "eval_033_gt", REPO / "scripts/eval_033_gt.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_manifest_has_sixteen_cases_across_five_kinds() -> None:
    data = _module().load(MANIFEST)
    assert len(data["cases"]) == 16
    counts = {}
    for case in data["cases"]:
        counts[case["kind"]] = counts.get(case["kind"], 0) + 1
    assert counts == {"handover": 4, "repeat": 4, "duration": 4, "film": 2, "audio": 2}


def test_every_case_has_window_expectation_and_source() -> None:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for case in data["cases"]:
        assert case["interval"]["end_s"] > case["interval"]["start_s"]
        assert case["expectation"]["zh"] and case["source"]
        assert case["video"]


def test_unannotated_cases_are_not_counted_as_usable() -> None:
    module = _module()
    summary = module.summarize(module.load(MANIFEST))
    assert summary["usable"] + summary["unannotated"] == 16
    assert summary["unannotated"] >= 12  # 素材缺口如实登记
