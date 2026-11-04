"""029 US3：客户版能力目录契约（FR-013/014/015/016/017/019，SC-003）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from panoptes.capabilities.catalog import build_catalog
from panoptes.capabilities.registry import build_registry
from panoptes.platform.config import PlatformSettings

SCHEMA = Path(__file__).resolve().parents[2] / (
    "specs/029-extension-contract/contracts/capability-catalog.schema.json"
)


@pytest.fixture(scope="module")
def catalog():
    return build_catalog(build_registry(PlatformSettings()))


def test_catalog_matches_contract(catalog):
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(catalog)


def test_no_internal_fields_leak(catalog):
    for item in catalog["items"]:
        assert "resources" not in item
        assert not any("key" in key.lower() and "monkey" not in key.lower() for key in item)


def test_unknown_items_carry_reason(catalog):
    for item in catalog["items"]:
        if item["quality"]["status"] == "unknown":
            assert item["unknown_reason"] in (
                "no_weights", "no_baseline", "gateway_unavailable", "not_evaluated"
            )
        else:
            assert "unknown_reason" not in item


def test_coverage_adds_up(catalog):
    coverage = catalog["coverage"]
    assert coverage["measured"] + coverage["unknown"] == coverage["total"]
    assert sum(coverage["unknown_reasons"].values()) == coverage["unknown"]


def test_edge_filter_marks_inapplicable():
    edge = build_catalog(build_registry(PlatformSettings()), deployment="edge")
    for item in edge["items"]:
        if item["applicable"]:
            continue
        assert item["unavailable_reason"]["zh"]
        assert item["unavailable_reason"]["en"]
        assert isinstance(item["alternatives"], list)


def test_every_item_is_bilingual(catalog):
    for item in catalog["items"]:
        assert item["display_name"]["zh"] and item["display_name"]["en"]
        assert item["cost"]["currency"] and item["cost"]["unit"]
        assert item["latency"]["p95_ms"] >= item["latency"]["p50_ms"]
