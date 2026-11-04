"""030 IR schema：合法/非法、DAG、Claim 上限、语义哈希。"""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from panoptes.scenario.playbooks.schema import PackFlow

from playbook_helpers import flow, node, payload


def test_valid_flow_builds_and_hash_is_stable():
    first = flow()
    second = flow()
    assert first.flow_id == "demo.events"
    assert first.semantic_hash() == second.semantic_hash()
    assert len(first.semantic_hash()) == 64


def test_hash_changes_with_semantics():
    data = payload()
    data["budgets"]["max_calls"] = 5
    changed = PackFlow.model_validate(data)
    assert changed.semantic_hash() != flow().semantic_hash()


def test_duplicate_node_id_rejected():
    data = payload()
    data["nodes"].append(copy.deepcopy(node(data, "input")))
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)


def test_cycle_rejected():
    data = payload()
    node(data, "input")["needs"] = ["report"]
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)


def test_confirmed_requires_measurement_node():
    data = payload()
    node(data, "skill")["layer"] = "semantics"
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)


def test_confirmed_requires_fine_coverage():
    data = payload()
    data["evidence_contract"]["fine_coverage_for_confirmed"] = False
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)


def test_confirmed_requires_measurement_evidence():
    data = payload()
    data["evidence_contract"]["required_evidence"] = ["frame", "model_quote"]
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)


def test_missing_needs_target_rejected():
    data = payload()
    node(data, "scope")["needs"] = ["missing"]
    with pytest.raises(ValidationError):
        PackFlow.model_validate(data)
