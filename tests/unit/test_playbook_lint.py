"""030 SOP lint：五问缺字段必须被拦。"""

from __future__ import annotations

import pytest

from panoptes.agent.playbook.errors import Issue
from panoptes.agent.playbook.lint import sop_lint
from panoptes.agent.playbook.validate import validate_flow
from panoptes.scenario.playbooks.schema import PackFlow

from playbook_helpers import flow, node, payload


def codes(issues: list[Issue]) -> set[str]:
    return {issue.code for issue in issues}


def test_valid_flow_lints_clean():
    assert sop_lint(flow()) == []


def test_missing_rationale_is_error():
    data = payload()
    node(data, "scope")["rationale"] = None
    issues = sop_lint(PackFlow.model_validate(data))
    assert "rationale_missing" in codes(issues)
    assert all(issue.severity == "error" for issue in issues if issue.code == "rationale_missing")


def test_missing_acceptance_is_error():
    data = payload()
    node(data, "report")["acceptance"] = None
    assert "acceptance_missing" in codes(sop_lint(PackFlow.model_validate(data)))


def test_model_node_without_failure_is_error():
    data = payload()
    skill = node(data, "skill")
    skill["operator"] = "model"
    skill["model"] = {"tier": "fast", "deterministic": False}
    skill.pop("on_failure")
    assert "failure_policy_missing" in codes(sop_lint(PackFlow.model_validate(data)))


def test_confirmed_coverage_too_low_is_error():
    data = payload()
    data["evidence_contract"]["min_coverage"] = "index_only"
    assert "confirmed_coverage_too_low" in codes(sop_lint(PackFlow.model_validate(data)))


def test_monitoring_missing_is_error():
    data = payload()
    data["monitoring"] = {"progress": [], "coverage": [], "conflicts": [], "stop_conditions": []}
    issues = codes(sop_lint(PackFlow.model_validate(data)))
    assert "monitoring_missing" in issues


def test_validate_flow_accepts_valid_flow():
    assert validate_flow(flow()) == []


def test_validate_flow_rejects_missing_binding():
    data = payload()
    node(data, "scope")["inputs"] = {}
    assert "input_not_bound" in codes(validate_flow(PackFlow.model_validate(data)))


def test_validate_flow_rejects_missing_binding_node():
    data = payload()
    node(data, "scope")["inputs"] = {"video": "$missing.video"}
    assert "binding_node_missing" in codes(validate_flow(PackFlow.model_validate(data)))


def test_validate_flow_rejects_type_mismatch():
    data = payload()
    node(data, "scope")["inputs"] = {"video": "$claim.claims"}
    assert "port_type_mismatch" in codes(validate_flow(PackFlow.model_validate(data)))
