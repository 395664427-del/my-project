"""Bilingual completeness and typed schema/state mapping for extensions."""
from __future__ import annotations

import pytest

from panoptes.agent.loop.verdict_map import UnknownState, map_schema_state
from panoptes.agent.session.extensions import EXTENSION_ERROR_MESSAGES, ExtensionError
from panoptes.providers.manifest import ProviderCapability
from tests.unit.session.test_extension_catalog import _catalog, _register


def _assert_bilingual_error(error: dict) -> None:
    assert error["code"]
    assert error["message"]["zh"].strip()
    assert error["message"]["en"].strip()
    assert error["detail_zh"] == error["message"]["zh"]
    assert error["detail_en"] == error["message"]["en"]


def test_every_public_extension_error_has_complete_zh_and_en() -> None:
    assert EXTENSION_ERROR_MESSAGES
    for code, messages in EXTENSION_ERROR_MESSAGES.items():
        assert set(messages) == {"zh", "en"}, code
        assert messages["zh"].strip(), code
        assert messages["en"].strip(), code
        _assert_bilingual_error(ExtensionError(code).as_dict())


@pytest.mark.parametrize(
    ("value", "source", "target", "expected"),
    [
        ("supported", "verifier", "claim", "confirmed"),
        ("confirmed", "claim", "verdict", "confirmed"),
        ("rejected", "verdict", "verifier", "unsupported"),
        ("undecidable", "verifier", "review", "unreviewed"),
        ("unreviewed", "review", "verifier", "undecidable"),
    ],
)
def test_provider_typed_schema_state_mapping(value, source, target, expected) -> None:
    assert map_schema_state(value, source_schema=source, target_schema=target) == expected


def test_unknown_provider_state_never_silently_becomes_unreviewed() -> None:
    with pytest.raises(UnknownState) as caught:
        map_schema_state("provider_crashed", source_schema="verifier", target_schema="claim")
    text = str(caught.value)
    assert "unknown" in text and "未知" in text


def test_knowledge_gap_and_provider_tool_card_keep_bilingual_fields() -> None:
    catalog = _catalog()
    projected, _ = _register(catalog, ProviderCapability.VISUAL_QUALITY, "prv_i18n")
    card = projected["tool_card"]
    for field in ("not_capable", "i18n"):
        assert card[field]["zh"].strip()
        assert card[field]["en"].strip()

    pack = __import__("tests.unit.session.test_knowledge_pack", fromlist=["valid_payload"]).valid_payload()
    registered_pack = catalog.register_knowledge_pack(pack)
    resolved = catalog.resolve_knowledge_task(registered_pack["pack_id"], "not_declared")
    assert resolved["code"] == "capability_gap"
    assert resolved["detail_zh"].strip()
    assert resolved["detail_en"].strip()
    assert resolved["alternatives"]
