"""T015：三个能力域各加一项能力后，分发指纹不变（SC-001 / FR-013）。

这里的"加一项能力"用运行时注入模拟：新增 op + 四要素 + 状态 + 域/层/覆盖，
不碰 `agent/core.py`、`agent/planning.py`、`agent/intent_rules.py`。
如果哪天有人为了新能力在分发里加一个关键词/类型分支，`fingerprint()` 会变，
本用例与 `test_dispatch_baseline.py` 同时失败。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from panoptes.agent.loop import catalogue
from panoptes.agent.roles import catalog as roles_catalog
from panoptes.agent.tools import registry

REPO = Path(__file__).resolve().parents[2]
BASELINE = (REPO / "specs" / "033-agent-capability-system" / "contracts"
            / "dispatch-baseline.json")


def _fingerprint_module():
    path = REPO / "scripts" / "dispatch_fingerprint.py"
    spec = importlib.util.spec_from_file_location("dispatch_fingerprint", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _inject(monkeypatch, *, op: str, domain: str, layer: str,
            coverage: tuple[str, ...], cost_unit: str) -> None:
    """按真实登记路径注入一项能力：目录三层 + 注册表状态 + 四要素。"""
    spec = {
        "capability_zh": f"测试能力 {op}", "capability_en": f"test capability {op}",
        "input_zh": "区间", "input_en": "span", "cost_unit": cost_unit,
        "cannot_zh": "仅用于分发零增长测试", "cannot_en": "dispatch zero-growth test only",
    }
    monkeypatch.setattr(catalogue, "PRIMITIVES", tuple(catalogue.PRIMITIVES) + (op,))
    monkeypatch.setattr(catalogue, "PRIMITIVE_SPECS",
                        {**roles_catalog.PRIMITIVE_SPECS, op: spec})
    monkeypatch.setattr(catalogue, "DOMAIN", {**catalogue.DOMAIN, op: domain})
    monkeypatch.setattr(catalogue, "LAYER", {**catalogue.LAYER, op: layer})
    monkeypatch.setattr(catalogue, "COVERAGE", {**catalogue.COVERAGE, op: coverage})
    monkeypatch.setattr(registry, "STATUS", {**registry.STATUS, op: "missing"})
    monkeypatch.setattr(registry, "MISSING_REASON",
                        {**registry.MISSING_REASON, op: ("测试能力未接线", "test capability is not wired")})


@pytest.mark.parametrize("op,domain,layer,coverage,cost_unit", [
    ("ocr_probe", "see", "semantic", ("sampled",), "tokens"),          # 读字
    ("track_probe", "track", "measurement", ("measured",), "zero_token"),  # 跟踪
    ("ref_probe", "compare", "orchestration", ("measured",), "cpu_s"),     # 参照对比
])
def test_new_capability_in_three_domains_keeps_dispatch(monkeypatch, op, domain,
                                                        layer, coverage, cost_unit) -> None:
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    module = _fingerprint_module()
    before = module.fingerprint()
    assert before["combined"] == baseline["combined"], "基线本身已漂移，先修基线"

    _inject(monkeypatch, op=op, domain=domain, layer=layer,
            coverage=coverage, cost_unit=cost_unit)
    # 注入后目录必须自洽（声明 == 文档 == 状态 == 域 == 层）。
    catalogue.assert_consistency()
    rows = {row["op"]: row for row in catalogue.catalog("zh")}
    assert op in rows
    assert rows[op]["domain"] == domain
    assert rows[op]["layer"] == layer
    assert rows[op]["coverage"] == list(coverage)
    assert rows[op]["cost_unit"] == cost_unit
    assert rows[op]["status"] == "missing" and rows[op]["missing_reason"]

    # 分发模块零改动：同一份源码重新计算，指纹必须与基线一致。
    after = module.fingerprint()
    assert after["combined"] == before["combined"]
    assert after["modules"]["panoptes.agent.core"]["handle_turn"] == \
        baseline["modules"]["panoptes.agent.core"]["handle_turn"]
