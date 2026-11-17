"""043 T066: V30 graph persistence, historical restore and withdrawal propagation."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from panoptes.evidence.adapters import adapt_measurement_result, visual_observation
from panoptes.evidence.graph import Claim, Citation, EvidenceGraph, Relation
from panoptes.evidence.store import EvidenceGraphStore, EvidenceNotFound, EvidenceRevisionConflict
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


def make_observation() -> object:
    return visual_observation(
        {"answer": "fixture pixels"},
        observation_id="obs_1",
        investigation_id="inv_case",
        **OWNER,
        tool_invocation_id="call_1",
        source_id="video_a",
        window={"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_a", "timebase_version": "1"},
        timestamps=[0.5],
        method=METHOD,
        created_at=T0,
    )


def make_graph() -> EvidenceGraph:
    graph = EvidenceGraph(
        evidence_graph_id="evg_case",
        investigation_id="inv_case",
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
    graph.add_observation(make_observation())
    return graph


def make_claim(claim_id: str = "clm_v1", *, revision: int = 1, at: datetime = T1) -> Claim:
    superseded = [] if revision == 1 else [f"clm_v{revision - 1}"]
    correction = None
    if revision > 1:
        correction = {
            "from_claim_ids": superseded,
            "to_claim_id": claim_id,
            "reason": {"zh": "新证据改判", "en": "Correction from new evidence"},
            "basis_evidence_ids": ["obs_1"],
            "reviewer": REVIEWER,
        }
    return Claim.model_validate({
        "claim_id": claim_id,
        "claim_key": "clk_case",
        "revision": revision,
        "supersedes": superseded,
        "as_of": at,
        "recorded_at": at,
        "statement": {"zh": "结论", "en": "Claim"},
        "claim_type": "scene_attribute",
        "status": "suspected",
        "lifecycle_state": "active",
        "scope": {
            "source_ids": ["video_a"],
            "windows": [{"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_a", "timebase_version": "1"}],
            "rois": [{"kind": "full_frame", "coordinate_space": "not_applicable"}],
        },
        "question_ids": ["q_case"],
        "evidence_ids": ["obs_1"],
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
        "correction": correction,
    })


def create_investigation(db: Database, investigation_id: str = "inv_case", **owner: str) -> None:
    owner = owner or OWNER
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?)",
            (investigation_id, owner["tenant_id"], owner["user_id"], T0.isoformat(), T0.isoformat()),
        )


def insert_report(db: Database, report_id: str, claim_id: str, revision: int, at: datetime) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO reasoning_reports (report_id, report_version, report_run_id, run_id,"
            " tenant_id, user_id, answer_version, snapshot_id, template_id, report_json, status, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                report_id,
                1,
                "run_report",
                "run_report",
                OWNER["tenant_id"],
                OWNER["user_id"],
                revision,
                "snapshot",
                "template",
                json.dumps({"claims": [{"claim_id": claim_id, "claim_revision": revision, "as_of": at.isoformat()}]}),
                "ready",
                at.isoformat(),
            ),
        )


def test_revision_restore_is_append_only_and_marks_historical_report_stale(tmp_path: Path) -> None:
    db = Database(tmp_path / "evidence.db")
    create_investigation(db)
    store = EvidenceGraphStore(db, **OWNER)
    graph = make_graph()
    graph.add_claim(make_claim())
    store.save_graph(graph)
    original = store.get_claim("inv_case", "clm_v1").model_dump(mode="json")
    insert_report(db, "report_v1", "clm_v1", 1, T1)

    appended = store.append_claim_revision(
        "inv_case",
        make_claim("clm_v2", revision=2, at=T2),
        expected_revision=graph.revision,
    )
    assert appended.claim_id == "clm_v2"
    assert store.get_claim("inv_case", "clm_v1").model_dump(mode="json") == original

    current = store.load_graph("inv_case")
    assert current.head_claim_ids == ["clm_v2"]
    assert [item.claim_id for item in current.claims_as_of(T1)] == ["clm_v1"]
    restored = store.load_graph("inv_case", as_of=T1)
    assert restored.head_claim_ids == ["clm_v1"]
    assert [item.claim_id for item in restored.claims] == ["clm_v1"]
    report = db.one("SELECT status FROM reasoning_reports WHERE report_id = 'report_v1'")
    assert dict(report)["status"] == "stale"

    conflicting = make_claim("clm_bad", revision=2, at=T2)
    with pytest.raises(EvidenceRevisionConflict):
        store.append_claim_revision("inv_case", conflicting, expected_revision=current.revision)


def test_withdrawal_appends_revision_and_supersedes_dependent_delivery(tmp_path: Path) -> None:
    db = Database(tmp_path / "withdraw.db")
    create_investigation(db)
    store = EvidenceGraphStore(db, **OWNER)
    graph = make_graph()
    graph.add_claim(make_claim())
    graph.add_claim(make_claim("clm_v2", revision=2, at=T2))
    store.save_graph(graph)
    restored_v1 = store.load_graph("inv_case", as_of=T1)
    assert restored_v1.head_claim_ids == ["clm_v1"]
    assert restored_v1.as_of == T1
    insert_report(db, "report_v2", "clm_v2", 2, T2)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_delivery_items (delivery_revision_id, investigation_id,"
            " tenant_id, user_id, delivery_id, contract_revision, kind, requirement, title_json,"
            " status, requested_claim_ids_json, artifact_refs_json, validation_json, missing_reason_json,"
            " alternatives_json, revision, as_of, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "dlr_v1", "inv_case", OWNER["tenant_id"], OWNER["user_id"], "delivery_report", 1,
                "report", "required", json.dumps({"zh": "报告", "en": "Report"}), "delivered",
                json.dumps(["clm_v2"]), "[]", "{}", None, "[]", 1, T2.isoformat(), T2.isoformat(), T2.isoformat(),
            ),
        )

    withdrawn = store.withdraw_claim(
        "inv_case",
        "clk_case",
        claim_id="clm_v3",
        as_of=T3,
        reason={"zh": "原证据被撤回", "en": "The supporting evidence was withdrawn"},
        reviewer=REVIEWER,
        basis_evidence_ids=["obs_1"],
        expected_revision=graph.revision,
    )
    assert withdrawn.lifecycle_state == "withdrawn"
    assert withdrawn.body_eligible is False
    current = store.load_graph("inv_case")
    assert current.head_claim_ids == ["clm_v3"]
    assert current.claims[0].lifecycle_state == "active"
    assert current.claims[1].lifecycle_state == "active"
    assert current.claims[2].lifecycle_state == "withdrawn"
    assert [item.claim_id for item in store.load_graph("inv_case", as_of=T2).claims_as_of(T2)] == ["clm_v2"]
    assert dict(db.one("SELECT status FROM reasoning_reports WHERE report_id = 'report_v2'"))["status"] == "stale"
    delivery = db.one(
        "SELECT status, revision FROM investigation_delivery_items WHERE delivery_id = 'delivery_report'"
        " ORDER BY revision DESC LIMIT 1"
    )
    assert dict(delivery)["status"] == "superseded"
    assert dict(delivery)["revision"] == 2


def test_full_typed_graph_round_trip_includes_relation_citation_and_verification(tmp_path: Path) -> None:
    db = Database(tmp_path / "full_graph.db")
    create_investigation(db)
    store = EvidenceGraphStore(db, **OWNER)
    window = {"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_a", "timebase_version": "1"}
    bundle = adapt_measurement_result(
        {"metric": "gap", "value": 0.0, "unit": "px", "validity": "valid"},
        observation_id="obs_1",
        investigation_id="inv_case",
        **OWNER,
        tool_invocation_id="call_measure",
        source_id="video_a",
        window=window,
        timestamps=[0.5],
        method=METHOD,
        created_at=T0,
        measurement_id="mea_gap",
        question_id="q_case",
        targets=[
            {"entity_id": "ent_a", "tracklet_id": "trk_a", "role": "subject"},
            {"entity_id": "ent_b", "tracklet_id": "trk_b", "role": "object"},
        ],
    )
    graph = make_graph()
    graph.observations.clear()
    graph.add_observation(bundle.observation)
    graph.add_measurement(bundle.measurement)
    roi = {"kind": "full_frame", "coordinate_space": "not_applicable"}
    graph.add_relation(Relation.model_validate({
        "relation_id": "rel_mechanism",
        "relation_type": "mechanism",
        "subject": {"entity_id": "ent_a", "tracklet_id": "trk_a"},
        "object": {"entity_id": "ent_b", "tracklet_id": "trk_b"},
        "predicate": "transfers_momentum",
        "window": window,
        "time_order": {
            "subject_window": {**window, "t_end": 0.4},
            "object_window": {**window, "t_start": 0.4},
            "order": "before",
            "tolerance_s": 0.0,
            "evidence_ids": ["obs_1"],
        },
        "evidence_ids": ["obs_1", "mea_gap"],
        "mechanism_evidence_ids": ["mea_gap"],
        "alternative_explanations": [],
        "alternative_search": {
            "status": "none_identified",
            "query": {
                "description": {"zh": "检索替代解释", "en": "Search alternatives"},
                "windows": [window],
                "rois": [roi],
                "methods": [METHOD],
            },
            "evidence_ids": ["obs_1"],
            "unknowns": [],
            "evaluated_at": T0.isoformat(),
        },
        "validity": "valid",
        "method": METHOD,
        "revision": 1,
        "as_of": T1.isoformat(),
        "supersedes": [],
    }))
    graph.add_citation(Citation.model_validate({
        "citation_id": "cit_1",
        "claim_id": "clm_v1",
        "evidence_refs": [{"kind": "observation", "id": "obs_1"}],
        "locators": [{
            "source_id": "video_a",
            "window": window,
            "frame_refs": [],
            "roi": roi,
            "artifact_ref": None,
            "access_state": "accessible",
        }],
        "content_support": "supported",
        "verification_ids": ["ver_1"],
    }))
    graph.verifications.append({"verification_id": "ver_1", "claim_id": "clm_v1", "as_of": T1.isoformat()})
    claim_payload = make_claim().model_dump(mode="json")
    claim_payload.update({
        "citation_ids": ["cit_1"],
        "verification_ids": ["ver_1"],
        "body_eligible": True,
    })
    graph.add_claim(Claim.model_validate(claim_payload))

    store.save_graph(graph)
    restored = store.load_graph("inv_case")
    assert [item.observation_id for item in restored.observations] == ["obs_1"]
    assert [item.measurement_id for item in restored.measurements] == ["mea_gap"]
    assert [item.relation_id for item in restored.relations] == ["rel_mechanism"]
    assert [item.citation_id for item in restored.citations] == ["cit_1"]
    assert restored.verifications[0]["verification_id"] == "ver_1"
    assert restored.claims[0].body_eligible is True


def test_cross_tenant_and_cross_user_are_indistinguishable_from_missing(tmp_path: Path) -> None:
    db = Database(tmp_path / "isolation.db")
    create_investigation(db)
    store = EvidenceGraphStore(db, **OWNER)
    graph = make_graph()
    graph.add_claim(make_claim())
    store.save_graph(graph)

    for owner in ({"tenant_id": "tenant_b", "user_id": "user_a"}, {"tenant_id": "tenant_a", "user_id": "user_b"}):
        outsider = EvidenceGraphStore(db, **owner)
        assert outsider.find_graph("inv_case") is None
        assert outsider.find_claim("inv_case", "clm_v1") is None
        with pytest.raises(EvidenceNotFound) as cross:
            outsider.load_graph("inv_case")
        with pytest.raises(EvidenceNotFound) as missing:
            outsider.load_graph("inv_missing")
        assert cross.value.code == missing.value.code == "not_found"
        with pytest.raises(EvidenceNotFound):
            outsider.get_claim("inv_case", "clm_v1")
