"""043 T096: cross-source memory candidates, freshness and honest degradation."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from panoptes.agent import memory_recall
from panoptes.agent.loop import evidence_units
from panoptes.agent.loop.fingerprint import FINGERPRINT_ITEMS
from panoptes.evidence import memory
from panoptes.platform.db import Database
from panoptes.retrieval import segment_repo

pytestmark = pytest.mark.unit


def _fingerprint(video_id: str, generation: str) -> dict:
    return {
        "source_id": video_id,
        "content_hash": "a" * 64,
        "timebase_version": "decoded-pts@1",
        "index_version": generation,
        "criteria_version": "criteria@1",
        "model_profile_id": "vision@1",
        "tool_versions": {"scan": "scan@1"},
        "prompt_version": "prompt@1",
    }


def _index(
    db: Database,
    video_id: str,
    generation: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    created_at: str = "2026-11-16T10:00:00Z",
) -> None:
    segment_repo.create_segments(
        db,
        tenant_id=tenant_id,
        user_id=user_id,
        video_id=video_id,
        segments=[{
            "segment_id": f"seg_{tenant_id}_{user_id}_{video_id}_{generation}",
            "level": "segment",
            "t_start": 0.0,
            "t_end": 10.0,
            "method": "free_segment_v1",
            "version": generation,
            "created_at": created_at,
        }],
    )


def _summary(
    db: Database,
    record_id: str,
    video_id: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    text: str = "white van",
) -> None:
    memory.write_summary(db, memory.make_record(
        tenant_id=tenant_id,
        user_id=user_id,
        kind="semantic",
        video_id=video_id,
        summary_zh=f"白色面包车 {text}",
        summary_en=text,
        evidence_ids=["obs_source"],
        record_id=record_id,
        created_at="2026-11-16T10:00:00Z",
    ))


def _negative(
    db: Database,
    record_id: str,
    video_id: str,
    generation: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    text: str = "white van",
) -> None:
    memory.write_negative(db, memory.make_record(
        tenant_id=tenant_id,
        user_id=user_id,
        kind="negative",
        video_id=video_id,
        summary_zh=f"白色面包车 {text}",
        summary_en=f"{text} not seen",
        scope_time={"start_s": 0.0, "end_s": 10.0},
        coverage={
            "scanned_ranges": [[0.0, 10.0]],
            "unscanned_ranges": [],
            "sampling": {"fps": 2.0},
            "index_version": generation,
        },
        record_id=record_id,
        created_at="2026-11-16T10:00:00Z",
    ))


def _entity(
    db: Database,
    record_id: str,
    video_id: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_entities (entity_id, video_id, tenant_id, user_id,"
            " cls, first_t, track_json, appearance_json, merged_into, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (record_id, video_id, tenant_id, user_id, "vehicle", 1.0, "[]",
             json.dumps(["white van"]), None, "2026-11-16T10:00:00Z"),
        )


def _event(
    db: Database,
    record_id: str,
    video_id: str,
    generation: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_events (event_id, video_id, tenant_id, user_id,"
            " investigation_id, t_start, t_end, action, confidence, evidence_json, status,"
            " index_version, retracted_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (record_id, video_id, tenant_id, user_id, "inv_source", 1.0, 2.0,
             "white van leaves", "medium", "[]", "promoted", generation, None,
             "2026-11-16T10:00:00Z"),
        )


def _unit(
    db: Database,
    record_id: str,
    video_id: str,
    generation: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    fingerprint: dict | None = None,
) -> None:
    unit = evidence_units.build_unit(
        unit_id=record_id,
        question="Where is the white van?",
        lang="en",
        t_start=0.0,
        t_end=10.0,
        parent_segment_id="seg_source",
        method="semantic",
        valid=True,
        reason="",
        status="match",
        evidence_frames=[{"t": 1.0, "ref": "frame_source"}],
        answer_zh="白色面包车",
        answer_en="white van",
        answer_kind="text",
        investigation_id="inv_source",
        evidence_ids=["obs_source"],
        fingerprint=fingerprint or _fingerprint(video_id, generation),
    )
    assert evidence_units.store(
        db, unit, tenant_id=tenant_id, user_id=user_id, video_id=video_id
    )["stored"] is True


def _all_kinds(
    db: Database,
    *,
    prefix: str,
    video_id: str,
    generation: str,
    tenant_id: str = "t1",
    user_id: str = "u1",
) -> None:
    _event(db, f"{prefix}_event", video_id, generation, tenant_id=tenant_id, user_id=user_id)
    _entity(db, f"{prefix}_entity", video_id, tenant_id=tenant_id, user_id=user_id)
    _summary(db, f"{prefix}_timeline", video_id, tenant_id=tenant_id, user_id=user_id)
    _negative(
        db, f"{prefix}_negative", video_id, generation,
        tenant_id=tenant_id, user_id=user_id,
    )
    _unit(
        db, f"eu_{prefix}", video_id, generation,
        tenant_id=tenant_id, user_id=user_id,
    )


def _withdraw(
    db: Database,
    kind: str,
    record_id: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
) -> None:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_withdrawals (withdrawal_id, tenant_id, user_id,"
            " record_kind, record_id, reason, withdrawn_at) VALUES (?,?,?,?,?,?,?)",
            (f"wdr_{tenant_id}_{user_id}_{record_id}", tenant_id, user_id, kind, record_id,
             "review withdrawal", "2026-11-16T12:00:00Z"),
        )


def test_cross_source_recall_is_candidate_only_with_auditable_scores(tmp_path: Path) -> None:
    db = Database(tmp_path / "cross_source.db")
    _index(db, "v1", "idx_v1")
    _index(db, "v2", "idx_v2")
    _event(db, "evt_v1", "v1", "idx_v1")
    _summary(db, "sum_v1", "v1")
    _entity(db, "ent_v2", "v2")
    _negative(db, "neg_v2", "v2", "idx_v2")
    _unit(db, "eu_v2", "v2", "idx_v2")
    # Identically relevant foreign rows must never enter this owner's candidate set.
    _all_kinds(db, prefix="other_user", video_id="v3", generation="idx_v3", user_id="u2")
    _all_kinds(
        db, prefix="other_tenant", video_id="v4", generation="idx_v4", tenant_id="t2"
    )

    result = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van", limit=20
    )

    assert {item["kind"] for item in result["results"]} == set(memory_recall.KINDS)
    assert {item["video_id"] for item in result["results"]} == {"v1", "v2"}
    assert {item["record_id"] for item in result["results"]} == {
        "evt_v1", "sum_v1", "ent_v2", "neg_v2", "eu_v2"
    }
    assert result["candidate_only"] is True
    assert "不是证据或身份确认" in result["note_zh"]
    assert "not evidence or identity confirmation" in result["note_en"]
    for item in result["results"]:
        assert item["candidate_only"] is True
        assert item["is_evidence"] is False
        assert item["identity_confirmed"] is False
        assert item["can_cite"] is False
        assert item["score"] > 0
        assert item["reason_zh"] and item["reason_en"]
    unit = next(item for item in result["results"] if item["kind"] == "evidence_unit")
    assert set(FINGERPRINT_ITEMS).issubset(unit["evidence"]["fingerprint"])
    assert unit["evidence"]["fingerprint"]["index_version"] == "idx_v2"


def test_withdrawal_filters_all_five_sources_without_cross_owner_effect(tmp_path: Path) -> None:
    db = Database(tmp_path / "withdrawn.db")
    _index(db, "v1", "idx_v1")
    _all_kinds(db, prefix="mine", video_id="v1", generation="idx_v1")
    _summary(db, "theirs_timeline", "v2", tenant_id="t2", user_id="u2")

    for kind in memory_recall.KINDS:
        record_id = "eu_mine" if kind == "evidence_unit" else f"mine_{kind}"
        _withdraw(db, kind, record_id)
    # Same owner tuple as the first withdrawals cannot withdraw another owner's row.
    _withdraw(db, "timeline", "theirs_timeline")

    mine = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van", limit=20
    )
    theirs = memory_recall.recall(
        db, tenant_id="t2", user_id="u2", query="white van", kinds=["timeline"]
    )
    assert mine["results"] == []
    assert [item["record_id"] for item in theirs["results"]] == ["theirs_timeline"]


def test_real_generation_change_excludes_stale_and_incomplete_fingerprints(tmp_path: Path) -> None:
    db = Database(tmp_path / "generations.db")
    _index(db, "v1", "idx_v1")
    for suffix, generation in (("old", "idx_v1"), ("new", "idx_v2")):
        _event(db, f"evt_{suffix}", "v1", generation)
        _negative(db, f"neg_{suffix}", "v1", generation)
        _unit(db, f"eu_{suffix}", "v1", generation)

    initial = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["event", "negative", "evidence_unit"], limit=20,
    )
    assert {item["record_id"] for item in initial["results"]} == {
        "evt_old", "neg_old", "eu_old"
    }

    _index(db, "v1", "idx_v2", created_at="2026-11-16T11:00:00Z")
    incomplete = _fingerprint("v1", "idx_v2")
    incomplete["criteria_version"] = ""
    _unit(db, "eu_incomplete", "v1", "idx_v2", fingerprint=incomplete)
    wrong_source = _fingerprint("v2", "idx_v2")
    _unit(db, "eu_wrong_source", "v1", "idx_v2", fingerprint=wrong_source)

    current = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["event", "negative", "evidence_unit"], limit=20,
    )
    assert {item["record_id"] for item in current["results"]} == {
        "evt_new", "neg_new", "eu_new"
    }
    assert db.one("SELECT status FROM evidence_units WHERE unit_id = 'eu_old'")[
        "status"
    ] == "match"


def test_readiness_label_is_not_a_real_index_generation(tmp_path: Path) -> None:
    db = Database(tmp_path / "readiness.db")
    _index(db, "v1", "ready")
    _event(db, "evt_ready", "v1", "ready")
    _negative(db, "neg_ready", "v1", "ready")
    _unit(db, "eu_ready", "v1", "ready")

    result = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["event", "negative", "evidence_unit"], limit=20,
    )
    assert result["results"] == []


@pytest.mark.parametrize("mode", ["zero", "dimension", "none", "nan", "inf", "overflow"])
def test_unknown_embeddings_never_impersonate_semantic_scores(
    tmp_path: Path, mode: str
) -> None:
    db = Database(tmp_path / f"embedding_{mode}.db")
    _summary(db, "sum_1", "v1")

    class UnknownEmbedder:
        def embed_texts(self, texts):
            if mode == "zero":
                return [[0.0, 0.0] for _ in texts]
            if mode == "dimension":
                return [[1.0, 0.0], *[[1.0, 0.0, 0.0] for _ in texts[1:]]]
            if mode == "none":
                return [None for _ in texts]
            if mode == "overflow":
                return [[1e308, 1e308] for _ in texts]
            value = math.nan if mode == "nan" else math.inf
            return [[value, 0.0] for _ in texts]

    result = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["timeline"], embedder=UnknownEmbedder(),
    )
    assert result["semantic_used"] is False
    assert result["degraded"]["reason_code"] == "lexical_only"
    assert result["count"] == 1
    assert result["results"][0]["score"] == 0.6
    assert result["results"][0]["reason_zh"] == "词法命中"
    assert "lexical_score" not in result["results"][0]


def test_zero_relevance_and_empty_results_are_not_negative_answers(tmp_path: Path) -> None:
    db = Database(tmp_path / "empty.db")
    _summary(db, "sum_1", "v1")
    _negative(db, "neg_1", "v1", "idx_v1")

    cross_source = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="completely unrelated"
    )
    legacy = memory.recall(
        db, "t1", "u1", video_id="v1", question="completely unrelated"
    )
    foreign_user = memory_recall.recall(
        db, tenant_id="t1", user_id="u2", query="white van"
    )
    foreign_tenant = memory_recall.recall(
        db, tenant_id="t2", user_id="u1", query="white van"
    )
    empty_query = memory_recall.recall(db, tenant_id="t1", user_id="u1", query=" ")
    empty_event = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="completely unrelated", kinds=["event"]
    )

    for result in (cross_source, foreign_user, foreign_tenant, empty_query):
        assert result["available"] is True
        assert result["count"] == 0 and result["results"] == []
        if result is not empty_query:
            assert "不等于不存在" in result["note_zh"]
            assert "not evidence of absence" in result["note_en"]
    assert legacy == []
    assert empty_event["results"] == []
    assert empty_event["kinds_unavailable"] == []


def test_one_source_failure_is_explicit_and_does_not_hide_other_sources(tmp_path: Path) -> None:
    db = Database(tmp_path / "source_failure.db")
    _summary(db, "sum_1", "v1")
    with db.tx() as cur:
        cur.execute("DROP TABLE investigation_events")

    result = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["event", "timeline"],
    )
    assert result["available"] is True
    assert result["kinds_unavailable"] == ["event"]
    assert [item["record_id"] for item in result["results"]] == ["sum_1"]


def test_recall_does_not_create_a_second_retrieval_store(tmp_path: Path) -> None:
    db = Database(tmp_path / "no_second_store.db")
    _summary(db, "sum_1", "v1")
    before = {
        row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    memory_recall.recall(db, tenant_id="t1", user_id="u1", query="white van")
    after = {
        row["name"] for row in db.query("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert after == before
