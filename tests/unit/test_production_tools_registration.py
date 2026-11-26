"""T150 第二批：生产工具是否真的注册到了助手（而不是只写了函数）。"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

from panoptes.agent import agent_runtime
from panoptes.agent.harness.specs import ROLE_TOOLS, TOOL_SPECS
from panoptes.agent.loop import catalogue

REPO = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO / "specs/033-agent-capability-system/contracts"
                     / "tool-card.json").read_text(encoding="utf-8"))

NEW_TOOLS = ("crop_window", "skim_fast", "bbox_overlay", "render_hud",
             "build_index", "run_stage", "run_pipeline")

PRODUCTION_TOOLS = ("report_export", "screenshot_bundle") + NEW_TOOLS


def test_new_tools_are_declared_with_boundaries() -> None:
    for name in NEW_TOOLS:
        spec = TOOL_SPECS[name]
        assert spec.name == name
        assert spec.boundary.strip(), name
        assert spec.description.strip(), name


def test_run_pipeline_is_self_gated_and_declared_write() -> None:
    spec = TOOL_SPECS["run_pipeline"]
    assert spec.write is True
    assert spec.self_gated is True
    # 其它新工具不允许走"自证"通道：它们没有用户确认闸门。
    for name in NEW_TOOLS:
        if name == "run_pipeline":
            continue
        assert TOOL_SPECS[name].self_gated is False


def test_assistant_role_lists_every_production_tool() -> None:
    for name in PRODUCTION_TOOLS:
        assert name in ROLE_TOOLS["assistant"], name


def test_runtime_registers_them_as_callable_tools() -> None:
    source = (REPO / "src/panoptes/agent/agent_runtime.py").read_text(encoding="utf-8")
    for name in NEW_TOOLS:
        assert f'@tool(name="{name}"' in source, name
        assert f'"{name}": {name}' in source, name


def test_every_production_tool_has_a_schema_valid_card() -> None:
    names = set(catalogue.PRODUCTION)
    assert names == set(PRODUCTION_TOOLS)
    cards = catalogue.production_catalog()
    assert len(cards) == len(names)
    for card in cards:
        jsonschema.validate(card, SCHEMA)


def test_production_cards_are_bilingual_and_declare_cost() -> None:
    for card in catalogue.production_catalog("en"):
        assert card["i18n"]["zh"] and card["i18n"]["en"]
        assert card["not_capable"]["zh"] and card["not_capable"]["en"]
        assert card["cost"]["tokens"] >= 0
        assert card["failure"]["code"] and card["failure"]["fallback"]


def test_run_pipeline_card_marks_spend_and_confirmation() -> None:
    card = catalogue.production_card("run_pipeline")
    assert card["permission"] == "spend"
    assert card["evidence"]["shape"] == "report"
    assert "确认" in card["not_capable"]["zh"]
    assert "confirmation" in card["not_capable"]["en"]


@pytest.mark.parametrize("name", NEW_TOOLS)
def test_unknown_cards_are_none(name: str) -> None:
    assert catalogue.production_card(name) is not None
    assert catalogue.production_card("nope_not_a_tool") is None


def test_agent_module_exports_tool_description() -> None:
    for name in NEW_TOOLS:
        assert name in agent_runtime.TOOL_SPECS
        assert "Limits:" in agent_runtime.TOOL_SPECS[name]
