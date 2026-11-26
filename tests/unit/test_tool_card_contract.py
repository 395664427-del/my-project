"""v3 契约：工具卡（FR-115 / SC-028）。"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

REPO = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO / "specs/033-agent-capability-system/contracts"
                     / "tool-card.json").read_text(encoding="utf-8"))

CARD = {
    "name": "count_instances",
    "layer": "measurement",
    "inputs": {"type": "object"},
    "cost": {"tokens": 0, "wall_s": 12, "frames": 240, "small_model": True},
    "permission": "read",
    "coverage": {"lane": "measured", "density_fps": 2.0},
    "failure": {"code": "detector_missing", "fallback": "退回视觉候选（不计数）"},
    "evidence": {"shape": "instances"},
    "not_capable": {"zh": "不做身份认定", "en": "no identity determination"},
    "i18n": {"zh": "按判据逐实例计数", "en": "count instances with a criterion"},
}


def test_valid_card_passes() -> None:
    jsonschema.validate(CARD, SCHEMA)


@pytest.mark.parametrize("drop", ["cost", "permission", "not_capable", "evidence"])
def test_card_requires_every_field(drop: str) -> None:
    card = dict(CARD)
    card.pop(drop)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(card, SCHEMA)


def test_layer_and_permission_are_closed_enums() -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CARD, "layer": "magic"}, SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CARD, "permission": "admin"}, SCHEMA)


def test_cost_must_declare_small_model_and_non_negative() -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CARD, "cost": {"tokens": 0, "wall_s": 1,
                                              "frames": 10}}, SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CARD, "cost": {**CARD["cost"], "tokens": -1}}, SCHEMA)


def test_not_capable_is_bilingual() -> None:
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({**CARD, "not_capable": {"zh": "不做身份认定"}}, SCHEMA)


# -- 目录投影（T149）：工具卡不是第二份真相，而是既有目录的装配 -------------

def test_every_primitive_projects_a_valid_card() -> None:
    from panoptes.agent.loop import catalogue
    from panoptes.agent.tools import PRIMITIVES

    for op in PRIMITIVES:
        card = catalogue.tool_card(op)
        jsonschema.validate(card, SCHEMA)
        assert card["name"] == op


def test_catalog_entries_carry_the_same_card() -> None:
    from panoptes.agent.loop import catalogue

    for entry in catalogue.catalog():
        assert entry["tool_card"]["name"] == entry["op"]
        assert entry["tool_card"]["layer"] in {
            "free_signal", "measurement", "semantics", "platform"}


def test_zero_token_ops_declare_zero_tokens() -> None:
    from panoptes.agent.loop import catalogue

    for op in ("catalog", "skim", "ascend", "track", "measure"):
        assert catalogue.tool_card(op)["cost"]["tokens"] == 0, op


def test_local_measurement_ops_declare_small_model() -> None:
    from panoptes.agent.loop import catalogue

    assert catalogue.tool_card("measure")["cost"]["small_model"] is True
    assert catalogue.tool_card("track")["cost"]["small_model"] is True
    assert catalogue.tool_card("review")["cost"]["small_model"] is False
