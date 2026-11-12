"""Harness 工具目录与角色装配的静态契约。"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.agent.harness import REGISTRY, ROLE_TOOLS, TOOL_SPECS  # noqa: E402
from panoptes.agent.harness.toolkit import build_skopos_tools  # noqa: E402


def test_every_role_tool_is_declared_and_has_a_boundary():
    for role, names in ROLE_TOOLS.items():
        assert role in REGISTRY.roles()
        for name in names:
            spec = TOOL_SPECS[name]
            assert spec.name == name
            assert spec.description.strip()
            assert spec.boundary.strip(), f"{name} needs a boundary statement"
            assert spec.cost in ("zero_token", "model")


def test_free_signal_tools_are_zero_token_and_state_their_boundary():
    for name in ("get_l0_signals", "get_p2_evidence"):
        spec = TOOL_SPECS[name]
        assert spec.cost == "zero_token"
        assert "only" in spec.boundary.lower() or "只" in spec.boundary
    l4 = TOOL_SPECS["measure_candidate"]
    assert l4.cost == "zero_token"
    assert l4.tier == "L4"
    assert "suspected" in l4.boundary.lower() or "疑似" in l4.boundary
    assert "never" in l4.boundary.lower()


def test_no_ungated_write_tool_is_exposed_to_any_role():
    """FR-116：写工具可以被暴露，但必须自带「用户确认」闸门（self_gated）。

    没有闸门的写工具仍然不允许出现在任何角色里——策略层会直接拒绝调用。
    """
    for names in ROLE_TOOLS.values():
        for name in names:
            spec = TOOL_SPECS[name]
            assert (not spec.write) or spec.self_gated, name


def test_roles_are_enumerable_with_honest_status():
    snap = REGISTRY.snapshot()
    by_role = {r["role"]: r for r in snap["roles"]}
    assert by_role["assistant"]["status"] == "active"
    assert by_role["opsis"]["status"] == "partial"
    assert by_role["skopos"]["status"] == "assembly_only"
    assert "get_p2_evidence" in [t["name"] for t in by_role["opsis"]["tools"]]


def test_skopos_stub_reports_unavailable_instead_of_empty_success():
    import json

    tools = build_skopos_tools()
    payload = json.loads(tools["search_videos_by_text"]("追尾", 5))
    assert payload["service"] == "unavailable"
    assert payload["hits"] == []
    assert payload["query"] == "追尾"
