"""043 T095: one withdrawal predicate across every current memory read path.

Historical rows and historical report bodies stay immutable.  Current reads use
NOT EXISTS or the equivalent in-memory filter; index generations are checked
independently from withdrawal state.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from panoptes.agent import memory_provenance as provenance
from panoptes.agent import memory_recall
from panoptes.agent.loop import evidence_units
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.stop import ReopenDirective, StopDecision, apply_reopen
from panoptes.evidence import memory
from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import LocalizedText as EvidenceText
from panoptes.models.budget import BudgetLedger
from panoptes.models.event import Event
from panoptes.models.profile import AnalysisPlan, VideoProfile
from panoptes.models.report import Report
from panoptes.pipeline import p6_report
from panoptes.platform.db import Database
from panoptes.retrieval import segment_repo

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
COVERAGE = {
    "scanned_ranges": [[0.0, 10.0]],
    "unscanned_ranges": [],
    "sampling": {"fps": 2.0},
    "index_version": "idx_v1",
}
FINGERPRINT = {
    "source_id": "v1",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "idx_v1",
    "criteria_version": "criteria@1",
    "model_profile_id": "vision@1",
    "tool_versions": {"scan": "scan@1"},
    "prompt_version": "prompt@1",
}


def _withdraw(
    db: Database,
    kind: str,
    record_id: str,
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    at: str = "2026-11-16T12:00:00Z",
) -> None:
    """Seed the append-only fact directly, including future record kinds."""
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO memory_withdrawals (withdrawal_id, tenant_id, user_id,"
            " record_kind, record_id, reason, withdrawn_at) VALUES (?,?,?,?,?,?,?)",
            (f"wdr_{kind}_{record_id}", tenant_id, user_id, kind, record_id,
             "review withdrawal", at),
        )


def _summary(
    db: Database,
    record_id: str = "sum_1",
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    text: str = "white van",
) -> dict:
    record = memory.make_record(
        tenant_id=tenant_id,
        user_id=user_id,
        kind="semantic",
        video_id="v1",
        summary_zh=f"白色面包车 {text}",
        summary_en=text,
        evidence_ids=["obs_1"],
        record_id=record_id,
        created_at="2026-11-16T10:00:00Z",
    )
    return memory.write_summary(db, record)


def _negative(
    db: Database,
    record_id: str = "neg_1",
    *,
    index_version: str = "idx_v1",
    text: str = "white van",
) -> dict:
    record = memory.make_record(
        tenant_id="t1",
        user_id="u1",
        kind="negative",
        video_id="v1",
        summary_zh=f"白色面包车 {text}",
        summary_en=f"{text} not seen",
        scope_time={"start_s": 0.0, "end_s": 10.0},
        coverage={**COVERAGE, "index_version": index_version},
        record_id=record_id,
        created_at="2026-11-16T10:00:00Z",
    )
    return memory.write_negative(db, record)


def _observation(db: Database, observation_id: str = "obs_1") -> None:
    obs = evidence_store.make_observation(
        observation_id=observation_id,
        tenant_id="t1",
        user_id="u1",
        source_type="frame",
        source_id="v1:1.0",
        modality="visual",
        summary=EvidenceText(zh="白色面包车", en="white van"),
        capability_id="vlm.frame_qa",
        version="1.0",
        start_s=1.0,
        end_s=1.0,
    )
    evidence_store.create_observation(db, obs, video_id="v1")


def _unit(
    db: Database,
    unit_id: str = "eu_1",
    *,
    tenant_id: str = "t1",
    user_id: str = "u1",
    index_version: str = "idx_v1",
) -> dict:
    unit = evidence_units.build_unit(
        unit_id=unit_id,
        question="Where is the white van?",
        lang="en",
        t_start=0.0,
        t_end=10.0,
        parent_segment_id="seg_1",
        method="semantic",
        valid=True,
        reason="",
        status="match",
        evidence_frames=[{"t": 1.0, "ref": "frame_1"}],
        answer_zh="白色面包车",
        answer_en="white van",
        answer_kind="text",
        investigation_id="inv_1",
        evidence_ids=["obs_1"],
        fingerprint={**FINGERPRINT, "index_version": index_version},
    )
    assert evidence_units.store(
        db, unit, tenant_id=tenant_id, user_id=user_id, video_id="v1"
    )["stored"] is True
    return unit


def _seed_index(db: Database, version: str, created_at: str) -> None:
    segment_repo.create_segments(
        db,
        tenant_id="t1",
        user_id="u1",
        video_id="v1",
        segments=[{
            "segment_id": f"seg_{version}",
            "level": "segment",
            "t_start": 0.0,
            "t_end": 10.0,
            "method": "free_segment_v1",
            "version": version,
            "created_at": created_at,
        }],
    )


def test_summaries_negative_observations_planning_and_followup_share_filter(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "memory.db")
    _summary(db)
    _negative(db)
    _observation(db)
    assert len(memory.list_summaries(db, "t1", "u1", video_id="v1")) == 1
    assert len(memory.list_negative_findings(db, "t1", "u1", video_id="v1")) == 1
    assert len(memory.observations_as_records(db, "t1", "u1", video_id="v1")) == 1

    _withdraw(db, "timeline", "sum_1")
    _withdraw(db, "negative", "neg_1")
    _withdraw(db, "observation", "obs_1")

    assert memory.list_summaries(db, "t1", "u1", video_id="v1") == []
    assert memory.list_negative_findings(db, "t1", "u1", video_id="v1") == []
    assert memory.observations_as_records(db, "t1", "u1", video_id="v1") == []
    # ReasoningController's MemoryPort uses this same recall for planning and follow-ups.
    assert memory.recall(db, "t1", "u1", video_id="v1", question="white van") == []
    # Filtering changes visibility only; it never deletes or rewrites source history.
    assert db.one("SELECT COUNT(*) AS n FROM memory_summaries")["n"] == 1
    assert db.one("SELECT COUNT(*) AS n FROM negative_findings")["n"] == 1
    assert db.one("SELECT COUNT(*) AS n FROM observations")["n"] == 1


def test_shared_predicate_supports_evidence_units_owners_and_historical_cutoff(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "units.db")
    unit = _unit(db)
    _unit(db, "eu_other", tenant_id="t2", user_id="u2")
    _withdraw(db, "evidence_unit", unit["unit_id"])
    _withdraw(db, "evidence_unit", "eu_other", tenant_id="t2", user_id="u2")

    mine = memory.load_withdrawals(db, tenant_id="t1", user_id="u1")
    theirs = memory.load_withdrawals(db, tenant_id="t2", user_id="u2")
    assert memory.filter_withdrawn(
        [unit], record_kind="evidence_unit", withdrawn=mine
    ) == []
    assert memory.filter_withdrawn(
        [unit], record_kind="evidence_unit", withdrawn=theirs
    ) == [unit]
    assert memory.is_withdrawn(
        db, tenant_id="t1", user_id="u1",
        record_kind="evidence_unit", record_id=unit["unit_id"],
    ) is True
    assert memory.is_withdrawn(
        db, tenant_id="t1", user_id="u1",
        record_kind="evidence_unit", record_id=unit["unit_id"],
        as_of="2026-11-16T11:00:00Z",
    ) is False
    # A historical read before the withdrawal can explain the then-current state.
    assert memory.filter_withdrawn(
        [unit], record_kind="evidence_unit", withdrawn=mine,
        as_of="2026-11-16T11:00:00Z",
    ) == [unit]

    sql, params = memory.not_withdrawn_sql(
        table_alias="u", record_id_column="unit_id", record_kind="evidence_unit"
    )
    assert "NOT EXISTS" in sql
    assert "w.tenant_id = u.tenant_id" in sql
    assert "w.user_id = u.user_id" in sql
    assert "w.record_id = u.unit_id" in sql
    assert params == ("evidence_unit",)
    with pytest.raises(memory.MemoryError):
        memory.not_withdrawn_sql(
            table_alias="u; DROP TABLE observations", record_id_column="unit_id",
            record_kind="evidence_unit",
        )


def test_cross_memory_search_covers_all_record_kinds(tmp_path: Path) -> None:
    db = Database(tmp_path / "search.db")
    _summary(db)
    _negative(db)
    _unit(db)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigation_entities (entity_id, video_id, tenant_id, user_id,"
            " cls, first_t, track_json, appearance_json, merged_into, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("ent_1", "v1", "t1", "u1", "vehicle", 1.0, "[]",
             json.dumps(["white van"]), None, "2026-11-16T10:00:00Z"),
        )
        cur.execute(
            "INSERT INTO investigation_events (event_id, video_id, tenant_id, user_id,"
            " investigation_id, t_start, t_end, action, confidence, evidence_json, status,"
            " index_version, retracted_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("evt_1", "v1", "t1", "u1", "inv_1", 1.0, 2.0, "white van leaves",
             "medium", "[]", "promoted", "idx_v1", None, "2026-11-16T10:00:00Z"),
        )
    before = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van", limit=20
    )
    assert {item["kind"] for item in before["results"]} == set(memory_recall.KINDS)

    for kind, record_id in (
        ("timeline", "sum_1"),
        ("negative", "neg_1"),
        ("evidence_unit", "eu_1"),
        ("entity", "ent_1"),
        ("event", "evt_1"),
    ):
        _withdraw(db, kind, record_id)
    after = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van", limit=20
    )
    assert after["results"] == []
    assert after["count"] == 0


def test_index_generation_change_excludes_only_stale_current_recall(tmp_path: Path) -> None:
    db = Database(tmp_path / "generations.db")
    _seed_index(db, "idx_v1", "2026-11-16T10:00:00Z")
    _negative(db, "neg_old", index_version="idx_v1")
    _negative(db, "neg_new", index_version="idx_v2")
    _unit(db, "eu_old", index_version="idx_v1")
    _unit(db, "eu_new", index_version="idx_v2")
    initial = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["negative", "evidence_unit"], limit=20,
    )
    assert {item["record_id"] for item in initial["results"]} == {"neg_old", "eu_old"}

    _seed_index(db, "idx_v2", "2026-11-16T11:00:00Z")
    current = memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["negative", "evidence_unit"], limit=20,
    )
    assert {item["record_id"] for item in current["results"]} == {"neg_new", "eu_new"}
    # The legacy recall exposes stale audit metadata; it never promotes old generations.
    legacy = memory.recall(
        db, "t1", "u1", video_id="v1", question="white van", kinds=("negative",)
    )
    assert {item["record_id"]: item["stale"] for item in legacy} == {
        "neg_old": True,
        "neg_new": False,
    }
    assert db.one(
        "SELECT status FROM evidence_units WHERE unit_id = 'eu_old'"
    )["status"] == "match"


def test_late_arriving_record_cannot_resurrect_withdrawn_identity(tmp_path: Path) -> None:
    db = Database(tmp_path / "late.db")
    # Simulates a delayed writer racing an already committed append-only withdrawal.
    _withdraw(db, "timeline", "sum_late")
    _withdraw(db, "evidence_unit", "eu_late")
    _summary(db, "sum_late")
    _unit(db, "eu_late")

    assert memory.list_summaries(db, "t1", "u1", video_id="v1") == []
    assert memory_recall.recall(
        db, tenant_id="t1", user_id="u1", query="white van",
        kinds=["timeline", "evidence_unit"],
    )["results"] == []
    assert db.one("SELECT COUNT(*) AS n FROM memory_summaries")["n"] == 1
    assert db.one("SELECT COUNT(*) AS n FROM evidence_units")["n"] == 1


def test_repeated_withdrawal_is_idempotent_and_append_only(tmp_path: Path) -> None:
    db = Database(tmp_path / "idempotent.db")
    _summary(db)
    first = provenance.withdraw(
        db, tenant_id="t1", user_id="u1", kind="timeline", record_id="sum_1"
    )
    second = provenance.withdraw(
        db, tenant_id="t1", user_id="u1", kind="timeline", record_id="sum_1",
        reason="a later duplicate must not replace the first reason",
    )
    assert first["withdrawn"] is True
    assert second["already"] is True and second["withdrawn"] is False
    rows = db.query("SELECT * FROM memory_withdrawals")
    assert len(rows) == 1
    assert rows[0]["reason"] == ""
    assert db.one("SELECT content_en FROM memory_summaries WHERE summary_id = 'sum_1'")[
        "content_en"
    ] == "white van"


def _event(event_id: str, start: float) -> Event:
    return Event.model_validate({
        "event_id": event_id,
        "video_id": "v1",
        "type": "near_miss",
        "severity": "low",
        "label": "near_miss",
        "t_start": start,
        "t_end": start + 1.0,
        "confidence": 0.8,
        "state": "suspected",
        "name_zh": "险情",
        "name_en": "Near miss",
        "guidance_zh": "建议人工复核。",
        "guidance_en": "Recommend human review.",
        "evidence": {
            "frames": [f"frames/{event_id}.jpg"],
            "measurement": {"method": "template_match", "verdict": "near_miss"},
            "model_quotes": [f"model observation for {event_id}"],
        },
    })


def _report() -> Report:
    return Report(
        lang="zh",
        profile=VideoProfile(
            video_id="v1", path="v1.mp4", n_frames=30, fps=10.0, width=640, height=360
        ),
        plan=AnalysisPlan(window_s=2.0, stride_s=1.0, fps=10, width=640),
        events=[_event("evt_1", 0.0), _event("evt_2", 1.0)],
        ledger=BudgetLedger(
            video_duration_s=2.0,
            max_calls_per_minute=30,
            max_input_tokens_per_minute=600000,
        ),
        generated_at="2026-11-16T10:00:00Z",
    )


def test_current_report_filters_withdrawal_but_historical_body_is_unchanged() -> None:
    report = _report()
    historical = p6_report.render_markdown(report, lang="zh")
    original = report.model_dump(mode="json")
    withdrawn = [{"record_kind": "event", "record_id": "evt_1",
                  "withdrawn_at": "2026-11-16T12:00:00Z"}]

    projected = p6_report.project_current_report(report, withdrawn_records=withdrawn)
    assert [item.event_id for item in projected.events] == ["evt_2"]
    assert report.model_dump(mode="json") == original
    current_zh = p6_report.render_markdown(
        report, lang="zh", withdrawn_records=withdrawn
    )
    current_en = p6_report.render_markdown(
        report, lang="en", withdrawn_records=withdrawn
    )
    assert "evt_1" not in current_zh
    assert "evt_2" in current_zh
    assert "记忆撤回" in current_zh
    assert "memory withdrawal" in current_en
    assert "Partial result" in current_en
    fully_withdrawn = p6_report.render_markdown(
        report, lang="zh",
        withdrawn_records=[
            {"record_kind": "event", "record_id": "evt_1"},
            {"record_kind": "event", "record_id": "evt_2"},
        ],
    )
    assert "部分结果" in fully_withdrawn
    assert "不得据此宣称未检出" in fully_withdrawn
    assert "未发现达到阈值" not in fully_withdrawn
    # Omitting the explicit current-read set is the historical/legacy render path.
    assert p6_report.render_markdown(report, lang="zh") == historical
    assert "evt_1" in historical


def _closed_graph() -> QuestionGraph:
    return QuestionGraph(
        question_graph_id="qg_withdrawal",
        investigation_id="inv_withdrawal",
        revision=1,
        as_of=NOW,
        supersedes_graph_id=None,
        root_question_ids=("q_root",),
        status="closed",
        questions=(QuestionNode(
            question_id="q_root",
            parent_id=None,
            text=LocalizedText(zh="根问题", en="Root question"),
            requirement="required",
            dependencies=(),
            acceptance_criteria=(AcceptanceCriterion(
                criterion_id="crit_answer",
                kind="answer",
                description=LocalizedText(zh="回答判据", en="Answer criterion"),
                evidence_policy_ref="policy/standard@1",
            ),),
            required_evidence=RequiredEvidence(
                claim_types=("other",),
                observation_kinds=("visual",),
                measurement_requirement="not_applicable",
                measurement_not_applicable_reason=Reason(
                    code="measurement_not_needed",
                    text=LocalizedText(zh="无需测量", en="No measurement needed"),
                ),
                min_independent_sources=1,
            ),
            allowed_terminal_states=("satisfied",),
            status="satisfied",
            status_reason=None,
            reopened_from_question_id=None,
            evidence_ids=("obs_1",),
        ),),
    )


def test_current_question_graph_reopens_with_append_only_revision(tmp_path: Path) -> None:
    original = _closed_graph()
    db = Database(tmp_path / "reopen.db")
    _withdraw(db, "observation", "obs_1")
    withdrawn_ids = tuple(
        item["record_id"] for item in memory.load_withdrawals(
            db, tenant_id="t1", user_id="u1"
        )
    )
    decision = StopDecision(
        status="partial",
        stop_reason="goal_closed_low_gain",
        reasons=(),
        reopen_directives=(ReopenDirective(
            question_id="q_root",
            reason=Reason(
                code="evidence_withdrawn",
                text=LocalizedText(zh="证据已撤回", en="Evidence withdrawn"),
                evidence_ids=withdrawn_ids,
            ),
        ),),
    )
    reopened = apply_reopen(original, decision)
    assert original.questions[0].status == "satisfied"
    assert original.revision == 1
    assert reopened.questions[0].status == "investigating"
    assert reopened.questions[0].reopened_from_question_id == "q_root"
    assert reopened.revision == 2
    assert reopened.supersedes_graph_id == original.question_graph_id
    # Replaying the same withdrawal cannot create another revision or reopen twice.
    assert apply_reopen(reopened, decision) is reopened
