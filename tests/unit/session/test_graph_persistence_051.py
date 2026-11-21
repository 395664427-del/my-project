"""051 L5.1: the session-produced evidence graph persists and is auditable.

Regression for the morning-run audit gap: the session path held the reviewed graph
only in memory (core._graph_loader read the captured turn result), so
investigation_evidence_edges / investigation_findings stayed empty and the
verification records behind degradation codes were unrecoverable after exit
(Constitution XII). core.py now calls EvidenceGraphStore.save_graph after the turn.

This test bridges the real session builder (build_turn_evidence_graph) to the V30
store: the graph a turn produces must round-trip through save_graph/load_graph with
its observation, claim and verification intact, and land as DB rows.
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from panoptes.agent.session.graph_builder import build_turn_evidence_graph
from panoptes.agent.session.invocation import observation_envelope
from panoptes.evidence.graph import (
    MethodRef, Observation, ObservationPayload, ObservationValidity, ROI, Window,
)
from panoptes.evidence.store import EvidenceGraphStore
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit

INV = "inv_persist_051"
TENANT = "tenant_p"
USER = "user_p"


class _Question:
    def __init__(self, question_id: str = "q_turn_1") -> None:
        self.question_id = question_id
        self.requirement = "required"
        self.status = "investigating"

        class _Required:
            claim_types = ("scene_attribute",)
            observation_kinds = ("visual", "tool_output")
            measurement_requirement = "not_applicable"

        self.required_evidence = _Required()


class _Graph:
    def __init__(self, questions) -> None:
        self.questions = questions


def _typed_observation() -> Observation:
    return Observation(
        observation_id="obs_persist_051_1",
        investigation_id=INV,
        tenant_id=TENANT,
        user_id=USER,
        observation_type="visual",
        tool_invocation_id="call_persist_051_1",
        source_id="video_1",
        content_hash="a" * 64,
        timebase_id="tb_1",
        window=Window(t_start=0.0, t_end=2.0, timebase_id="tb_1", timebase_version="1"),
        timestamps=[{"t": 0.5, "frame_no": 12, "observation_id": "obs_persist_051_1",
                     "source_frame": None}],
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=MethodRef(
            capability_id="video.zoom", capability_version="1.0.0",
            provider_id="builtin.eyes", provider_version="1.0.0",
            parameters_hash="sha256:" + "b" * 64,
        ),
        payload=ObservationPayload(summary=None, quotes=[], fields={"frames": 12}),
        validity=ObservationValidity(state="valid"),
        semantic_status="succeeded",
        created_at=datetime.now(UTC),
    )


def _create_investigation(db: Database) -> None:
    now = datetime.now(UTC).isoformat()
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?)",
            (INV, TENANT, USER, now, now),
        )


def test_session_graph_round_trips_through_store(tmp_path: Path) -> None:
    db = Database(tmp_path / "persist_051.db")
    _create_investigation(db)
    graph = build_turn_evidence_graph(
        investigation_id=INV, tenant_id=TENANT, user_id=USER,
        policy_version="session.policy@1",
        question_graph=_Graph([_Question()]),
        envelopes=[observation_envelope(_typed_observation())],
        answer_text="画面里有一辆车经过。",
    )
    assert graph.claims and graph.verifications  # builder produced claim + review

    store = EvidenceGraphStore(db, tenant_id=TENANT, user_id=USER)
    store.save_graph(graph)

    restored = store.load_graph(INV)
    assert [o.observation_id for o in restored.observations] == ["obs_persist_051_1"]
    assert len(restored.claims) == len(graph.claims)
    assert restored.head_claim_ids == graph.head_claim_ids
    assert restored.verifications, "four-layer verification records must survive"


def test_persistence_lands_auditable_db_rows(tmp_path: Path) -> None:
    db = Database(tmp_path / "persist_051_rows.db")
    _create_investigation(db)
    graph = build_turn_evidence_graph(
        investigation_id=INV, tenant_id=TENANT, user_id=USER,
        policy_version="session.policy@1",
        question_graph=_Graph([_Question()]),
        envelopes=[observation_envelope(_typed_observation())],
        answer_text="画面里有一辆车经过。",
    )
    EvidenceGraphStore(db, tenant_id=TENANT, user_id=USER).save_graph(graph)

    findings = db.query(
        "SELECT finding_id FROM investigation_findings WHERE investigation_id = ?", (INV,))
    assert findings, "claim must be persisted to investigation_findings"
    edges = db.query(
        "SELECT edge_kind FROM investigation_evidence_edges WHERE investigation_id = ?", (INV,))
    kinds = {row["edge_kind"] for row in edges}
    assert "verification" in kinds, "verification node must be persisted for audit"
    assert "observation" in kinds
