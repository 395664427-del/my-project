"""030 契约：agent-policy 模型是源，schema 是产物；agent 面不得 confirmed。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from panoptes.agent.policy import PlaybookAgentPolicy

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "specs/030-scenario-playbook/contracts/agent-policy.schema.json"


def _sample() -> dict:
    return {
        "schema_version": "agent-policy@1",
        "policy_id": "traffic.agent_default",
        "display_name": {"zh": "交通默认代理策略", "en": "Traffic default agent policy"},
        "claim_ceiling": "suspected",
        "scenes": ["road_traffic"],
        "tools": [
            {"name": "detect_window", "max_calls": 2, "max_frames": 6, "window_max_s": 20},
            {"name": "measure_gap_window", "max_calls": 1, "max_frames": 8, "window_max_s": 20},
            {"name": "inspect_video_window", "max_calls": 2, "max_frames": 12, "window_max_s": 20},
        ],
        "windows": {"min_s": 2, "default_s": 8, "max_s": 20},
        "budgets": {"max_calls": 6, "max_frames": 60, "max_wall_s": 180, "max_cost_usd": 0.5},
        "replan": {
            "max_rounds": 2,
            "triggers": ["insufficient_coverage", "conflict"],
            "require_event": True,
        },
        "deviations": {
            "allowed": ["window", "tool", "order"],
            "require_event": True,
            "reject_new_nodes": True,
            "reject_new_tools": True,
        },
        "answer": {
            "coverage_required": True,
            "list_unwatched": True,
            "cite_evidence": True,
            "no_full_video_claim": True,
        },
        "forbidden": {
            "new_nodes": True,
            "new_tools": True,
            "code_exec": True,
            "http": True,
            "file_write": True,
        },
    }


def test_schema_on_disk_matches_model() -> None:
    on_disk = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert on_disk == PlaybookAgentPolicy.model_json_schema(), (
        "agent-policy.schema.json 与模型不一致，请运行 "
        "`python scripts/export_playbook_contracts.py`"
    )


def test_valid_policy_loads() -> None:
    policy = PlaybookAgentPolicy.model_validate(_sample())
    assert policy.claim_ceiling == "suspected"
    assert [tool.name for tool in policy.tools][0] == "detect_window"


def test_confirmed_ceiling_is_rejected() -> None:
    payload = _sample()
    payload["claim_ceiling"] = "confirmed"
    with pytest.raises(ValidationError):
        PlaybookAgentPolicy.model_validate(payload)


def test_tool_budget_sum_is_enforced() -> None:
    payload = _sample()
    payload["budgets"]["max_calls"] = 3
    with pytest.raises(ValidationError):
        PlaybookAgentPolicy.model_validate(payload)


def test_unknown_field_is_rejected() -> None:
    payload = _sample()
    payload["allow_confirmed"] = True
    with pytest.raises(ValidationError):
        PlaybookAgentPolicy.model_validate(payload)


def test_replan_rounds_are_bounded() -> None:
    payload = _sample()
    payload["replan"]["max_rounds"] = 4
    with pytest.raises(ValidationError):
        PlaybookAgentPolicy.model_validate(payload)
