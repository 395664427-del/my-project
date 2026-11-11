"""T122 parity 基线契约（033 FR-109 / SC-013）。

**不在这里跑真实模型**：完整 `--check` 需要网关与十几分钟，属人工验收。CI 只守住
基线本身与对比逻辑的"牙齿"：

1. 基线是 10 条真实对话 + 21 道 QA，字段完整、无失败行；
2. 对比只比确定性字段（时间/耗时/成本/模型措辞不参与）；
3. 对比**能发现**真实差异（防止写成一个永远返回零差异的空壳）。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract

REPO = Path(__file__).resolve().parents[2]
BASELINE = REPO / "specs/033-agent-capability-system/parity/baseline-2026-11-11.json"


def _load_module():
    spec = importlib.util.spec_from_file_location(
        "parity_snapshot", REPO / "scripts/parity_snapshot.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def baseline() -> dict:
    assert BASELINE.is_file(), f"parity 基线缺失：{BASELINE}（先跑 scripts/parity_snapshot.py --snapshot）"
    return json.loads(BASELINE.read_text(encoding="utf-8"))


def test_baseline_covers_ten_conversations_and_21_qa(baseline: dict) -> None:
    assert baseline["schema_version"] == "parity/1"
    assert baseline["mode"] == "real", "基线必须是真实模型跑出来的（用户选择 B）"
    assert baseline["model"], "基线必须记录模型名，便于日后复现"
    assert len(baseline["conversations"]) == 10
    assert len(baseline["qa"]) == 21


def test_baseline_rows_are_complete_and_error_free(baseline: dict) -> None:
    for row in baseline["conversations"]:
        assert row["tag"] and row["question"]
        assert row.get("level"), f"{row['tag']} 没有 routed level"
        assert "error" not in row, f"{row['tag']} 快照失败：{row.get('error')}"
        assert isinstance(row.get("requires_confirmation"), bool)
        assert "claims" in (row.get("answer") or {})
        # 内部字段不落基线（防止把耗时当契约）。
        assert "traceback" not in row
    for row in baseline["qa"]:
        assert row["id"] and row["question"]
        assert "error" not in row, f"{row['id']} 快照失败：{row.get('error')}"
        answer = row.get("answer") or {}
        assert "coverage" in answer and set(answer["coverage"]) == {
            "inspected", "measured", "sampled", "indexed", "unknown", "failed"}


def test_compare_is_self_consistent(baseline: dict) -> None:
    module = _load_module()
    result = module.compare(baseline, baseline)
    assert result["zero_diff"] is True and result["diff_count"] == 0


def test_compare_detects_real_regression(baseline: dict) -> None:
    module = _load_module()
    mutated = json.loads(json.dumps(baseline))
    first = mutated["conversations"][0]
    first["level"] = "A4" if first["level"] != "A4" else "A0"
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is False
    assert any("level" in diff for diff in result["diffs"])


def test_compare_ignores_timing_and_cost(baseline: dict) -> None:
    module = _load_module()
    mutated = json.loads(json.dumps(baseline))
    mutated["conversations"][0]["elapsed_s"] = 999.9
    mutated["qa"][0]["elapsed_s"] = 999.9
    mutated["qa"][0]["model_calls"] = 42
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is True, result["diffs"]


def test_qa_model_drift_is_observational_not_failure(baseline: dict) -> None:
    """真实模型 + 模型 planner 每次动作不同：QA 覆盖/条数变化只记漂移，不算回归。"""
    module = _load_module()
    mutated = json.loads(json.dumps(baseline))
    row = mutated["qa"][0]
    row["answer"]["coverage"]["sampled"] = round(
        float(row["answer"]["coverage"]["sampled"]) + 7.5, 1)
    row["answer"]["gaps"] = int(row["answer"]["gaps"]) + 1
    result = module.compare(baseline, mutated)
    assert result["zero_diff"] is True
    assert result["observational_count"] >= 2
    assert result["hard_diffs"] == []


def test_compare_flags_missing_and_extra_cases(baseline: dict) -> None:
    module = _load_module()
    missing = json.loads(json.dumps(baseline))
    dropped = missing["qa"].pop()
    result = module.compare(baseline, missing)
    assert any(dropped["id"] in diff for diff in result["diffs"])
    extra = json.loads(json.dumps(baseline))
    extra["qa"].append({**extra["qa"][0], "id": "new-case"})
    result = module.compare(baseline, extra)
    assert any("new-case" in diff for diff in result["diffs"])
