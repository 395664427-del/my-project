"""G0 Setup manifests: honest parity blockage and V30 design review.

These tests validate documentation/manifests only. They do not run models, media,
migrations, credentials, browsers or the current production parity suite.
"""
from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.contract
REPO = Path(__file__).resolve().parents[2]
FEATURE = REPO / "specs/043-unified-investigation-session"


def test_parity_manifest_does_not_promote_historical_real_run() -> None:
    manifest = json.loads(
        (FEATURE / "contracts/parity-baseline.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "BLOCKED_CURRENT_WORKTREE_PARITY"
    assert manifest["current_result"] is None
    capture = manifest["current_capture"]
    assert capture["dirty"] is True
    assert capture["current_fingerprint_matched_real_run_available"] is False
    for asset in manifest["historical_assets"]:
        path = REPO / asset["path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == asset["sha256"]
        assert asset["evidence_class"] == "historical_REAL_RUN_non_current"
        assert asset["not_usable_for"] == "current-worktree SC-021 parity certification"


def test_parity_matrix_is_complete_and_explicitly_blocked() -> None:
    manifest = json.loads(
        (FEATURE / "contracts/parity-baseline.json").read_text(encoding="utf-8"))
    cases = manifest["required_case_matrix"]
    assert {case["case_id"] for case in cases} == {
        "traffic_p0_p6", "flow_stats", "zone_and_rail_monitoring",
        "superpod", "film_build", "unified_dialogue_tools",
    }
    required = {
        "case_id", "capability", "status", "source_media_sha256",
        "current_run_ref", "current_fingerprint", "expected_actual",
    }
    for case in cases:
        assert set(case) == required
        assert case["status"] == "BLOCKED"
        assert all(case[key] is None for key in required - {"case_id", "capability", "status"})
    rules = manifest["comparison_rules"]
    assert rules["planned_is_not_executed"] is True
    assert rules["unknown_usage_is_null_not_zero"] is True
    assert rules["historical_snapshot_can_be_promoted_without_current_fingerprint_match"] is False


def test_v30_design_review_preserves_revision_and_legacy_semantics() -> None:
    text = (FEATURE / "data-model.md").read_text(encoding="utf-8")
    assert "delivery_revision_id PK" in text
    assert "(tenant_id,user_id,investigation_id,delivery_id,revision)" in text
    assert "claim_key=''" in text
    assert "legacy_claim_key=legacy:<finding_id>" in text
    assert "partial unique" in text
    assert "空 TraceRef 表示 `trace_upstream_unavailable/legacy_unmigrated`" in text
    assert "V22 单数 `superseded_by` 通过反向只读投影" in text
    assert "evaluation-history-manifest.schema.json" in text


def test_v30_is_allocated_only_to_session_state_not_trace() -> None:
    path = REPO / "src/panoptes/platform/migrations.py"
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    versions: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name):
            continue
        if node.func.id not in {"_record", "_needs"} or len(node.args) < 2:
            continue
        version = node.args[1]
        if isinstance(version, ast.Constant) and isinstance(version.value, int):
            versions.add(version.value)
    assert 29 in versions
    assert 30 in versions, "T012 已实现 V30 Session/WorkingSet 增量"
    assert 31 in versions, "041 Trace envelope 已分配 V31"
    assert "investigation_working_sets" in text
    assert "agent_trace_heads" in text
    v30 = text.split("if _needs(db, 30):", 1)[1].split("if _needs(db, 31):", 1)[0]
    assert "agent_run_events" not in v30
    assert "agent_trace_heads" not in v30
