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
