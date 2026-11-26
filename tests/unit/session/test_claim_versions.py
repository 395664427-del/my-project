"""043 T099: persistent version graphs, historical answers and stale propagation.

Mechanism tests only: no model, media decoder or external provider is invoked.
"""
from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

import pytest

from panoptes.agent.loop.claims import ClaimHistory
from panoptes.evidence.adapters import visual_observation
from panoptes.evidence.graph import Claim, EvidenceGraph
from panoptes.evidence.store import EvidenceGraphStore
from panoptes.platform.db import Database

T0 = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 11, 16, 12, 1, tzinfo=UTC)
T2 = datetime(2026, 11, 16, 12, 2, tzinfo=UTC)
T3 = datetime(2026, 11, 16, 12, 3, tzinfo=UTC)
OWNER = {"tenant_id": "tenant_a", "user_id": "user_a"}
METHOD = {
    "capability_id": "fixture.observe",
    "capability_version": "1",
    "provider_id": "offline-fixture",
    "provider_version": "1",
    "parameters_hash": "fixture-parameters",
}
REVIEWER = {"kind": "human", "reviewer_id": "reviewer_a", "version": "1", "context_hash": None}


def _legacy_claim(claim_id: str = "clm_old", *, revision: int = 1) -> dict:
    return {
        "claim_id": claim_id,
        "claim_key": "clk_legacy",
        "revision": revision,
        "statement_zh": "旧结论",
        "statement_en": "Old claim",
        "lifecycle_state": "active",
        "body_eligible": True,
        "supersedes": [],
    }


def _create_investigation(db: Database) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?)",
            ("inv_versions", *OWNER.values(), T0.isoformat(), T0.isoformat()),
        )


def _graph() -> EvidenceGraph:
    graph = EvidenceGraph(
        evidence_graph_id="evg_versions",
        investigation_id="inv_versions",
        **OWNER,
        revision=1,
        as_of=T0,
        status="active",
        policy_version="1",
        observations=[],
        measurements=[],
        relations=[],
        claims=[],
        citations=[],
        verifications=[],
        head_claim_ids=[],
        supersedes_graph_id=None,
    )
    graph.add_observation(visual_observation(
        {"answer": "fixture pixels"},
        observation_id="obs_versions",
        investigation_id="inv_versions",
        **OWNER,
        tool_invocation_id="call_versions",
        source_id="video_a",
        window={"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_a", "timebase_version": "1"},
        timestamps=[0.5],
        method=METHOD,
        created_at=T0,
    ))
    graph.add_claim(Claim.model_validate({
        "claim_id": "clm_v1",
        "claim_key": "clk_case",
        "revision": 1,
        "supersedes": [],
        "as_of": T1,
        "recorded_at": T1,
        "statement": {"zh": "结论一", "en": "Claim one"},
        "claim_type": "scene_attribute",
        "status": "suspected",
        "lifecycle_state": "active",
        "scope": {
            "source_ids": ["video_a"],
            "windows": [{"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_a", "timebase_version": "1"}],
            "rois": [{"kind": "full_frame", "coordinate_space": "not_applicable"}],
        },
        "question_ids": ["q_case"],
        "evidence_ids": ["obs_versions"],
        "citation_ids": [],
        "evidence_policy": {
            "claim_type": "scene_attribute",
            "policy_ref": "policy.scene@1",
            "measurement_requirement": "optional",
            "measurement_not_applicable_reason": None,
            "negative_assessment_ref": None,
            "triplet_required": False,
        },
        "verification_ids": [],
        "alternative_hypothesis_ids": [],
        "conflicts": [],
        "body_eligible": False,
        "correction": None,
    }))
    return graph


def _seed_store(tmp_path: Path) -> tuple[Database, EvidenceGraphStore]:
    db = Database(tmp_path / "versions.db")
    _create_investigation(db)
    store = EvidenceGraphStore(db, **OWNER)
    store.save_graph(_graph())
    return db, store


def test_claim_history_snapshot_preserves_history_but_withdrawal_leaves_no_answer() -> None:
    history = ClaimHistory()
    first = _legacy_claim()
    history.add(first, at=T1.isoformat())
    second = {
        **_legacy_claim("clm_new", revision=2),
        "supersedes": ["clm_old"],
        "statement_zh": "新结论",
    }
    history.add(second, at=T2.isoformat())
    withdrawn = {
        **_legacy_claim("clm_gone", revision=3),
        "supersedes": ["clm_new"],
        "lifecycle_state": "withdrawn",
        "body_eligible": False,
    }
    history.add(withdrawn, at=T3.isoformat())

    assert [item["claim_id"] for item in history.answers_at(T1.isoformat())] == ["clm_old"]
    assert [item["claim_id"] for item in history.answers_at(T2.isoformat())] == ["clm_new"]
    assert history.answers_at(T3.isoformat()) == []
    current = history.accessible_snapshot(T3.isoformat())
    assert current["claims"][0]["claim_id"] == "clm_gone"
    assert current["claims"][0]["accessible"] is False
    assert current["stale_claim_ids"] == ["clm_old", "clm_new"]
    historical = history.accessible_snapshot(T2.isoformat())
    assert historical["claims"][0]["accessible"] is True


def test_typed_store_replays_hypothesis_memory_instance_answer_and_report_family(tmp_path: Path) -> None:
    _db, store = _seed_store(tmp_path)
    records = [
        ("hypothesis", {
            "hypothesis_id": "hyp_v1", "record_key": "hypothesis_case", "revision": 1,
            "as_of": T1.isoformat(), "claim_ids": ["clm_v1"], "status": "active",
        }),
        ("memory", {
            "memory_id": "mem_v1", "record_key": "memory_case", "revision": 1,
            "as_of": T1.isoformat(), "hypothesis_ids": ["hyp_v1"],
            "approval_status": "approved", "status": "active",
        }),
        ("instance", {
            "instance_id": "inst_v1", "record_key": "instance_case", "revision": 1,
            "as_of": T2.isoformat(), "claim_ids": ["clm_v1"], "status": "active",
        }),
        ("report", {
            "report_id": "rep_v1", "record_key": "report_case", "revision": 1,
            "as_of": T2.isoformat(), "instance_ids": ["inst_v1"], "status": "ready",
        }),
        ("answer", {
            "answer_id": "ans_v1", "record_key": "answer_case", "revision": 1,
            "as_of": T2.isoformat(), "report_ids": ["rep_v1"], "status": "ready",
            "text": {"zh": "回答", "en": "Answer"},
        }),
    ]
    for family, record in records:
        store.append_version("inv_versions", family, record)

    snapshot = store.accessible_snapshot("inv_versions", T2.isoformat())
    assert snapshot["claims"][0]["claim_id"] == "clm_v1"
    assert [item["record_id"] for item in snapshot["instances"]] == ["inst_v1"]
    assert [item["record_id"] for item in snapshot["reports"]] == ["rep_v1"]
    assert [item["record_id"] for item in store.answers_as_of("inv_versions", T2.isoformat())] == ["ans_v1"]
    assert store.answers_as_of("inv_versions", T1.isoformat()) == []
    assert [item["record_id"] for item in store.report_family_as_of("inv_versions", T2.isoformat())] == ["rep_v1"]

    store.withdraw_claim(
        "inv_versions", "clk_case", claim_id="clm_v2", as_of=T3,
        reason={"zh": "撤回依据", "en": "Basis withdrawn"}, reviewer=REVIEWER,
        basis_evidence_ids=["obs_versions"],
    )

    historical = store.accessible_snapshot("inv_versions", T2.isoformat())
    assert historical["answers"][0]["accessible"] is True
    current = store.accessible_snapshot("inv_versions", T3.isoformat())
    assert current["claims"][0]["lifecycle_state"] == "withdrawn"
    for family in ("hypotheses", "memories", "instances", "reports", "answers"):
        assert current[family][0]["accessible"] is False
        assert current[family][0]["status"] in {"stale", "withdrawn"}
    assert store.answers_as_of("inv_versions", T3.isoformat()) == []
    assert store.report_family_as_of("inv_versions", T3.isoformat())[0]["status"] == "stale"
    history = store.version_history("inv_versions", "answer", record_key="answer_case")
    assert [item["revision"] for item in history] == [1, 2]
    assert history[0]["status"] == "ready"  # append-only: the old answer was not rewritten


def test_generic_report_revision_stales_old_answer_without_staling_new_report(tmp_path: Path) -> None:
    _db, store = _seed_store(tmp_path)
    store.append_version("inv_versions", "report", {
        "report_id": "rep_rev1", "record_key": "report_revision", "revision": 1,
        "as_of": T1.isoformat(), "claim_ids": ["clm_v1"], "status": "ready",
    })
    store.append_version("inv_versions", "answer", {
        "answer_id": "ans_rev1", "record_key": "answer_revision", "revision": 1,
        "as_of": T1.isoformat(), "report_ids": ["rep_rev1"], "status": "ready",
    })
    store.append_version("inv_versions", "report", {
        "report_id": "rep_rev2", "record_key": "report_revision", "revision": 2,
        "supersedes": ["rep_rev1"], "as_of": T2.isoformat(),
        "claim_ids": ["clm_v1"], "status": "ready",
    })
    current = store.accessible_snapshot("inv_versions", T2.isoformat())
    assert [item["record_id"] for item in current["reports"]] == ["rep_rev2"]
    assert current["reports"][0]["accessible"] is True
    assert current["answers"][0]["status"] == "stale"
    assert store.answers_as_of("inv_versions", T1.isoformat())[0]["record_id"] == "ans_rev1"
    assert store.answers_as_of("inv_versions", T2.isoformat()) == []


def test_existing_answer_snapshot_is_accessible_historically_and_stale_after_withdrawal(tmp_path: Path) -> None:
    db, store = _seed_store(tmp_path)
    store.append_version("inv_versions", "instance", {
        "instance_id": "inst_snap", "record_key": "instance_snap", "as_of": T2.isoformat(),
        "claim_ids": ["clm_v1"], "status": "active",
    })
    answer = {"text": {"zh": "历史回答", "en": "Historical answer"}, "claim_ids": ["clm_v1"]}
    trace = {"investigation_id": "inv_versions", "instance_ids": ["inst_snap"]}
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO reasoning_answer_snapshots (snapshot_id, run_id, tenant_id, user_id,"
            " answer_version, answer_json, trace_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (
                "ans_snapshot", "run_snapshot", OWNER["tenant_id"], OWNER["user_id"], 1,
                json.dumps(answer), json.dumps(trace), T2.isoformat(),
            ),
        )

    historical = store.accessible_answer_snapshot(
        "run_snapshot", 1, investigation_id="inv_versions", as_of=T2,
    )
    assert historical is not None
    assert historical["accessible"] is True
    assert historical["stale"] is False
    assert historical["answer"] == answer

    store.withdraw_claim(
        "inv_versions", "clk_case", claim_id="clm_v2", as_of=T3,
        reason={"zh": "撤回依据", "en": "Basis withdrawn"}, reviewer=REVIEWER,
        basis_evidence_ids=["obs_versions"],
    )
    current = store.accessible_answer_snapshot(
        "run_snapshot", 1, investigation_id="inv_versions", as_of=T3,
    )
    assert current is not None
    assert current["accessible"] is False
    assert current["stale"] is True
    assert "stale_claim_reference" in current["reason_codes"]
    assert current["answer"] == answer  # stale projection never rewrites the immutable answer
    outsider = EvidenceGraphStore(db, tenant_id="tenant_a", user_id="user_b")
    assert outsider.accessible_answer_snapshot(
        "run_snapshot", 1, investigation_id="inv_versions", as_of=T3,
    ) is None
    assert outsider.accessible_answer_snapshot(
        "missing", 1, investigation_id="inv_versions", as_of=T3,
    ) is None


def test_version_graph_cross_owner_is_same_as_missing(tmp_path: Path) -> None:
    _db, store = _seed_store(tmp_path)
    store.append_version("inv_versions", "instance", {
        "instance_id": "inst_private", "record_key": "private", "as_of": T1.isoformat(),
        "claim_ids": ["clm_v1"],
    })
    outsider = EvidenceGraphStore(store.db, tenant_id="tenant_a", user_id="user_b")
    assert outsider.accessible_snapshot("inv_missing", T2.isoformat()) is None
    assert outsider.accessible_snapshot("inv_versions", T2.isoformat()) is None
    assert outsider.version_history("inv_versions", "instance") == []
