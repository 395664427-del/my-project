"""T139 / FR-097/101：能力四要素（能力/输入/成本量纲/不可做什么）必须写全，且接口不破坏。"""

from __future__ import annotations

from panoptes.agent.loop import catalogue
from panoptes.agent.roles import catalog as roles_catalog
from panoptes.agent.tools import PRIMITIVES

REQUIRED = ("capability_zh", "capability_en", "input_zh", "input_en",
            "cost_unit", "cannot_zh", "cannot_en")


def test_every_primitive_has_the_four_descriptors() -> None:
    for op in PRIMITIVES:
        spec = roles_catalog.PRIMITIVE_SPECS[op]
        for key in REQUIRED:
            assert str(spec.get(key) or "").strip(), f"{op}.{key}"


def test_catalog_consistency_checks_descriptors() -> None:
    catalogue.assert_consistency()  # 缺字段会直接抛错


def test_card_reuses_the_same_descriptor_text() -> None:
    for op in PRIMITIVES:
        card = catalogue.tool_card(op, "zh")
        spec = roles_catalog.PRIMITIVE_SPECS[op]
        assert card["i18n"]["zh"] == spec["capability_zh"]
        assert card["i18n"]["en"] == spec["capability_en"]
        assert card["not_capable"]["zh"] == spec["cannot_zh"]
        assert card["not_capable"]["en"] == spec["cannot_en"]
        assert card["inputs"]["type"] == "object"


def test_catalog_rows_keep_legacy_fields_for_api_compatibility() -> None:
    rows = catalogue.catalog("en")
    assert len(rows) == len(PRIMITIVES)
    for row in rows:
        for key in ("op", "domain", "layer", "coverage", "cost_unit", "capability",
                    "input", "cannot", "status", "ready", "missing_reason", "tool_card"):
            assert key in row, key
