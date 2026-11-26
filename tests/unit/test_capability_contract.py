"""T099：能力目录契约与代码投影逐字段一致（FR-006/007/008）。

契约是**静态事实**（op/域/层/覆盖语义/成本量纲）的唯一登记处；运行时状态
（ready/degraded/missing）只在每行的 `status` 里出现，且必须落在 allowed 集内。
任何"代码里加了能力、契约没登记"或"契约写了、代码没投影"都会在这里失败。
"""

from __future__ import annotations

import json
from pathlib import Path

from panoptes.agent.loop import catalogue, coverage
from panoptes.agent.tools import PRIMITIVES

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / "specs" / "033-agent-capability-system" / "contracts" / "capability-catalog.json"


def _load() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def test_contract_ops_match_declared_primitives() -> None:
    contract = _load()
    declared = [item["op"] for item in contract["capabilities"]]
    assert declared == list(PRIMITIVES), "契约顺序必须与 PRIMITIVES 一致（单一真相源）"
    assert len(set(declared)) == len(declared), "契约里不得有重复 op"


def test_static_facts_match_contract() -> None:
    contract = _load()
    allowed_domains = set(contract["domains"])
    allowed_layers = set(contract["layers"])
    allowed_units = set(contract["cost_units"])
    rows = {row["op"]: row for row in catalogue.catalog("zh")}
    assert set(rows) == {item["op"] for item in contract["capabilities"]}

    for spec in contract["capabilities"]:
        row = rows[spec["op"]]
        assert row["domain"] == spec["domain"], f"{spec['op']} domain 漂移"
        assert row["layer"] == spec["layer"], f"{spec['op']} layer 漂移"
        assert row["coverage"] == spec["coverage"], f"{spec['op']} coverage 漂移"
        assert row["cost_unit"] == spec["cost_unit"], f"{spec['op']} cost_unit 漂移"
        # 契约自身也必须落在允许枚举内，避免"两边一起写错"。
        assert spec["domain"] in allowed_domains
        assert spec["layer"] in allowed_layers
        assert spec["cost_unit"] in allowed_units
        assert set(spec["coverage"]) <= set(contract["coverage_values"])


def test_runtime_rows_have_required_fields_and_allowed_status() -> None:
    contract = _load()
    fields = contract["runtime_fields"]
    statuses = set(contract["status_values"])
    for lang in ("zh", "en"):
        for row in catalogue.catalog(lang):
            for field in fields:
                assert field in row, f"{row['op']} 缺字段 {field}"
            assert row["status"] in statuses, f"{row['op']} status={row['status']}"
            assert row["ready"] == (row["status"] == "ready")
            if row["status"] == "missing":
                assert str(row["missing_reason"]).strip(), f"{row['op']} missing 必须带原因"
            # 双语四要素不得为空（宪法 IV）。
            assert str(row["capability"]).strip()
            assert str(row["input"]).strip()
            assert str(row["cannot"]).strip()


def test_coverage_vocabulary_is_six_partitions() -> None:
    contract = _load()
    expected = set(coverage.LANES) | {"unknown"}
    assert set(contract["coverage_values"]) == expected
    for spec in contract["capabilities"]:
        assert set(spec["coverage"]) <= set(coverage.LANES), (
            f"{spec['op']} 不得直接写 unknown（它是导出量）")


def test_consistency_gate_still_holds() -> None:
    # 契约测试与运行时自检必须同时成立，缺一不能算"目录可查"。
    catalogue.assert_consistency()
