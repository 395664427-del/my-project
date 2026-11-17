"""043 T013：Session/WorkingSet 离线 SQLite 隔离、CAS、回滚与并发。"""
from __future__ import annotations

import inspect
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from panoptes.agent import run_events
from panoptes.agent.session.state import LateMergeError, RevisionConflictError, TraceRef, WorkingSet
from panoptes.agent.session.store import (
    InvestigationSessionStore,
    LateResultRejected,
    RevisionConflict,
    SessionNotFound,
    TraceCursorError,
    TraceUpstreamUnavailable,
)
from panoptes.platform.db import Database

OWNER = {"tenant_id": "tenant_demo", "user_id": "user_demo"}
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
PLANNED = (
    Path(__file__).resolve().parents[2]
    / "specs/041-run-trace-single-source/contracts/examples/valid/001-planned.json"
)


def _store(db: Database, **owner: str) -> InvestigationSessionStore:
    return InvestigationSessionStore(db, **(owner or OWNER))


def _create(store: InvestigationSessionStore, token: str, **kwargs) -> dict:
    return store.create_session(
        investigation_id=f"inv_{token}",
        trace_id=f"trc_{token}",
        run_id=f"run_{token}",
        video_id="v_demo",
        **kwargs,
    )


def _planned(db: Database, session: dict, *, parent_revision: int, token: str) -> dict:
    event = json.loads(PLANNED.read_text(encoding="utf-8"))
    for key in ("event_id", "seq", "recorded_at", "request_hash"):
        event.pop(key, None)
    event.update({
        "trace_id": session["trace_ref"]["trace_id"],
        "tenant_id": session["tenant_id"],
        "user_id": session["user_id"],
        "run_id": session["trace_ref"]["run_id"],
        "turn_id": f"turn_{token}",
        "invocation_id": f"call_{token}",
        # 041 ToolInvocation 的 revision 最小为 1：revision 0 只是空会话头，
        # 首个 planned 指向即将形成的 WorkingSet 1；后续 invocation 绑定当前输入修订。
        "working_set_revision": max(1, parent_revision),
        "idempotency_key": f"session.test.planned.{token}",
    })
    return run_events.append_trace_event(
        db,
        tenant_id=session["tenant_id"],
        user_id=session["user_id"],
        event=event,
    )


def _cursor(event: dict) -> TraceRef:
    return TraceRef.after_planned(
        trace_id=event["trace_id"],
        run_id=event["run_id"],
        last_event_id=event["event_id"],
        last_seq=event["seq"],
    )


def _snapshot(session: dict, event: dict, *, revision: int, token: str) -> WorkingSet:
    investigation_id = session["investigation_id"]
    at = NOW + timedelta(seconds=revision)
    reason = {
        "code": "measurement_not_needed",
        "text": {"zh": "此题只需视觉观察。", "en": "This question requires visual observation only."},
        "evidence_ids": [],
    }
    return WorkingSet.model_validate({
        "working_set_id": f"wrk_{token}_r{revision}",
        "investigation_id": investigation_id,
        "tenant_id": session["tenant_id"],
        "user_id": session["user_id"],
        "revision": revision,
        "parent_revision": revision - 1,
        "as_of": at,
        "created_at": at,
        "trace_cursor": _cursor(event),
        "task_contract_ref": {"task_contract_id": "tsc_test", "revision": 1},
        "question_graph": {
            "question_graph_id": f"qg_test_r{revision}",
            "investigation_id": investigation_id,
            "revision": revision,
            "as_of": at,
            "supersedes_graph_id": None,
            "root_question_ids": ["q_root"],
            "questions": [{
                "question_id": "q_root",
                "parent_id": None,
                "text": {"zh": "根问题", "en": "Root question"},
                "requirement": "required",
                "dependencies": [],
                "acceptance_criteria": [{
                    "criterion_id": "crit_answer",
                    "kind": "answer",
                    "description": {"zh": "回答判据", "en": "Answer criterion"},
                    "evidence_policy_ref": "policy/standard@1",
                    "expression_ref": None,
                }],
                "required_evidence": {
                    "claim_types": ["other"],
                    "observation_kinds": ["visual"],
                    "measurement_requirement": "not_applicable",
                    "measurement_not_applicable_reason": reason,
                    "control_policy_ref": None,
                    "min_independent_sources": 1,
                },
                "delivery_ids": [],
                "allowed_terminal_states": ["satisfied", "falsified"],
                "status": "pending",
                "status_reason": None,
                "reopened_from_question_id": None,
                "evidence_ids": [],
            }],
            "status": "open",
        },
        "entity_graph": {
            "entity_graph_id": "eg_test",
            "investigation_id": investigation_id,
            "revision": revision,
            "as_of": at,
            "status": "building",
            "entities": [],
            "tracklets": [],
            "regions": [],
            "timelines": [],
            "instances": [],
            "relation_ids": [],
            "count_semantics": {
                "detection_count": None,
                "unique_tracklet_count": None,
                "candidate_entity_count": None,
                "dedupe_policy": "not_applied",
                "fragmentation_policy": "not_applied",
            },
        },
        "hypothesis_set": {
            "hypothesis_set_id": "hs_test",
            "investigation_id": investigation_id,
            "revision": revision,
            "as_of": at,
            "status": "open",
            "hypotheses": [],
            "supersedes_set_id": None,
        },
        "evidence_graph_ref": {"graph_id": "evidence_test", "revision": revision, "head_claim_ids": []},
        "coverage_cube": {"investigation_id": investigation_id, "revision": revision},
        "budget_ledger": {"investigation_id": investigation_id, "revision": revision},
        "delivery_state": {
            "delivery_state_id": "ds_test",
            "investigation_id": investigation_id,
            "revision": revision,
            "as_of": at,
            "contract_revision": 1,
            "items": [],
            "status": "pending",
        },
        "source_joint_state": {},
        "evidence_unit_refs": [],
        "fingerprints": [{
            "source_id": "src_demo",
            "content_hash": "sha256:demo-content",
            "timebase_version": "decoded-v1",
            "index_version": "index-v1",
            "criteria_version": "criteria-v1",
            "model_profile_id": "profile-demo",
            "tool_versions": {"video.zoom": "1.0.0"},
            "prompt_version": "prompt-v1",
        }],
        "invalidations": [],
        "status": "current",
    })


def _assert_same_not_found(left: Exception, right: Exception) -> None:
    assert isinstance(left, SessionNotFound)
    assert isinstance(right, SessionNotFound)
    assert left.status_code == right.status_code == 404
    assert left.as_dict(request_id="req_same") == right.as_dict(request_id="req_same")
    assert left.as_dict()["error"]["code"] == "not_found"


def test_revision_zero_root_child_and_owner_scoped_not_found(tmp_path: Path) -> None:
    db = Database(tmp_path / "create.db")
    store = _store(db)
    root = _create(store, "root")
    assert root["root_investigation_id"] == root["investigation_id"]
    assert root["parent_investigation_id"] is None
    assert root["working_set_revision"] == 0
    assert root["revision"] == 1
    assert root["trace_ref"]["last_event_id"] is None
    assert root["trace_ref"]["last_seq"] == 0
    assert store.current_working_set(root["investigation_id"]) is None

    child = _create(store, "child", parent_investigation_id=root["investigation_id"])
    assert child["parent_investigation_id"] == root["investigation_id"]
    assert child["root_investigation_id"] == root["investigation_id"]
    assert [item["investigation_id"] for item in store.list_sessions()] == [
        child["investigation_id"], root["investigation_id"],
    ]

    other = _store(db, tenant_id="tenant_other", user_id="user_other")
    with pytest.raises(SessionNotFound) as cross:
        other.get_session(root["investigation_id"])
    with pytest.raises(SessionNotFound) as missing:
        other.get_session("inv_missing")
    _assert_same_not_found(cross.value, missing.value)
    with pytest.raises(SessionNotFound):
        other.current_working_set(root["investigation_id"])
    with pytest.raises(SessionNotFound):
        other.create_session(
            investigation_id="inv_orphan",
            trace_id="trc_orphan",
            run_id="run_orphan",
            parent_investigation_id=root["investigation_id"],
        )
    assert other.list_sessions() == []


def test_revision_one_two_single_current_immutable_json_and_cursor_validation(tmp_path: Path) -> None:
    db = Database(tmp_path / "revisions.db")
    store = _store(db)
    session = _create(store, "history")
    first_event = _planned(db, session, parent_revision=0, token="history-one")
    first = _snapshot(session, first_event, revision=1, token="history-one")
    assert store.append_working_set(first, expected_parent_revision=0).revision == 1
    raw_first = dict(db.one("SELECT * FROM investigation_working_sets WHERE revision=1"))

    second_event = _planned(db, session, parent_revision=1, token="history-two")
    second = _snapshot(session, second_event, revision=2, token="history-two")
    assert store.append_working_set(second, expected_parent_revision=1).revision == 2
    old_row = dict(db.one("SELECT * FROM investigation_working_sets WHERE revision=1"))
    assert old_row["state_json"] == raw_first["state_json"]
    assert old_row["state_hash"] == raw_first["state_hash"]
    assert old_row["status"] == "superseded"
    assert store.get_working_set(session["investigation_id"], revision=1).status == "superseded"
    assert store.current_working_set(session["investigation_id"]).revision == 2
    assert store.working_set_history(session["investigation_id"]).current.revision == 2
    current_count = db.one(
        "SELECT COUNT(*) AS n FROM investigation_working_sets"
        " WHERE tenant_id=? AND user_id=? AND investigation_id=? AND status='current'",
        (OWNER["tenant_id"], OWNER["user_id"], session["investigation_id"]),
    )
    assert int(dict(current_count)["n"]) == 1
    head = store.get_session(session["investigation_id"])
    assert head["working_set_revision"] == 2
    assert head["trace_ref"]["last_event_id"] == second_event["event_id"]
    other = _store(db, tenant_id="tenant_other", user_id="user_other")
    with pytest.raises(SessionNotFound) as cross_history:
        other.get_working_set(session["investigation_id"], revision=1)
    with pytest.raises(SessionNotFound) as missing_history:
        other.get_working_set("inv_missing", revision=1)
    _assert_same_not_found(cross_history.value, missing_history.value)

    invalid_session = _create(store, "bad-cursor")
    invalid_event = _planned(db, invalid_session, parent_revision=0, token="bad-cursor")
    payload = _snapshot(invalid_session, invalid_event, revision=1, token="bad-cursor").model_dump(mode="python")
    payload["trace_cursor"] = TraceRef.after_planned(
        trace_id=invalid_event["trace_id"], run_id=invalid_event["run_id"],
        last_event_id="evt_not_committed", last_seq=invalid_event["seq"],
    )
    with pytest.raises(TraceCursorError):
        store.append_working_set(WorkingSet.model_validate(payload), expected_parent_revision=0)
    assert store.get_session(invalid_session["investigation_id"])["working_set_revision"] == 0
    assert store.current_working_set(invalid_session["investigation_id"]) is None


def test_session_head_cas_stale_parent_and_late_result_are_rejected(tmp_path: Path) -> None:
    db = Database(tmp_path / "cas.db")
    store = _store(db)
    session = _create(store, "cas")
    changed = store.update_session_head(session["investigation_id"], expected_revision=1, status="running")
    assert changed["revision"] == 2
    with pytest.raises(RevisionConflict) as stale_head:
        store.update_session_head(session["investigation_id"], expected_revision=1, status="answered")
    assert stale_head.value.expected_revision == 1
    assert stale_head.value.actual_revision == 2
    assert stale_head.value.as_dict()["error"]["code"] == "revision_conflict"

    first_event = _planned(db, session, parent_revision=0, token="cas-one")
    store.append_working_set(_snapshot(session, first_event, revision=1, token="cas-one"), expected_parent_revision=0)
    second_event = _planned(db, session, parent_revision=1, token="cas-two")
    second = _snapshot(session, second_event, revision=2, token="cas-two")
    with pytest.raises(RevisionConflict) as stale_parent:
        store.append_working_set(second, expected_parent_revision=0)
    assert isinstance(stale_parent.value, RevisionConflictError)
    with pytest.raises(LateResultRejected) as late:
        store.append_working_set(
            second,
            expected_parent_revision=1,
            invocation_working_set_revision=0,
        )
    assert isinstance(late.value, LateMergeError)
    assert store.get_session(session["investigation_id"])["working_set_revision"] == 1
    assert len(store.list_working_sets(session["investigation_id"])) == 1


def test_head_update_failure_rolls_back_snapshot_and_supersession_then_replays(tmp_path: Path) -> None:
    db = Database(tmp_path / "rollback.db")
    store = _store(db)
    session = _create(store, "rollback")
    first_event = _planned(db, session, parent_revision=0, token="rollback-one")
    store.append_working_set(
        _snapshot(session, first_event, revision=1, token="rollback-one"),
        expected_parent_revision=0,
    )
    raw_first = dict(db.one("SELECT * FROM investigation_working_sets WHERE revision=1"))
    second_event = _planned(db, session, parent_revision=1, token="rollback-two")
    second = _snapshot(session, second_event, revision=2, token="rollback-two")
    with db.tx() as cur:
        cur.execute(
            "CREATE TRIGGER fail_session_head_cas BEFORE UPDATE OF working_set_revision"
            " ON investigations WHEN NEW.working_set_revision = 2"
            " BEGIN SELECT RAISE(ABORT, 'injected_head_cas'); END"
        )
    with pytest.raises(sqlite3.IntegrityError, match="injected_head_cas"):
        store.append_working_set(second, expected_parent_revision=1)
    assert store.get_session(session["investigation_id"])["working_set_revision"] == 1
    assert store.current_working_set(session["investigation_id"]).revision == 1
    assert dict(db.one("SELECT * FROM investigation_working_sets WHERE revision=1")) == raw_first
    assert db.one("SELECT * FROM investigation_working_sets WHERE revision=2") is None

    # Trace-first 已提交的游标仍可重放；移除故障后同一个快照可安全重试。
    with db.tx() as cur:
        cur.execute("DROP TRIGGER fail_session_head_cas")
    assert store.append_working_set(second, expected_parent_revision=1).revision == 2
    assert store.current_working_set(session["investigation_id"]).trace_cursor.last_event_id == second_event["event_id"]


def test_sqlite_concurrent_working_set_cas_has_exactly_one_winner(tmp_path: Path) -> None:
    db = Database(tmp_path / "concurrency.db")
    store = _store(db)
    session = _create(store, "race")
    first_event = _planned(db, session, parent_revision=0, token="race-zero")
    store.append_working_set(_snapshot(session, first_event, revision=1, token="race-zero"), expected_parent_revision=0)
    candidates = []
    for index in range(12):
        event = _planned(db, session, parent_revision=1, token=f"race-{index}")
        candidates.append(_snapshot(session, event, revision=2, token=f"race-{index}"))

    def append(snapshot: WorkingSet) -> str:
        try:
            store.append_working_set(snapshot, expected_parent_revision=1)
            return "committed"
        except RevisionConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=12) as pool:
        outcomes = list(pool.map(append, candidates))
    assert outcomes.count("committed") == 1
    assert outcomes.count("conflict") == 11
    assert store.get_session(session["investigation_id"])["working_set_revision"] == 2
    assert len(store.list_working_sets(session["investigation_id"])) == 2
    rows = db.query(
        "SELECT revision FROM investigation_working_sets WHERE status='current'"
        " AND tenant_id=? AND user_id=? AND investigation_id=?",
        (OWNER["tenant_id"], OWNER["user_id"], session["investigation_id"]),
    )
    assert [int(dict(row)["revision"]) for row in rows] == [2]


def test_trace_event_revision_never_impersonates_session_current(tmp_path: Path) -> None:
    db = Database(tmp_path / "trace-not-current.db")
    store = _store(db)
    session = _create(store, "not-current")
    # 上游后续事件可推进到其他计划 revision；Session current 只由会话头 CAS 决定。
    # 快照仍引用自己合法的 revision-1 planned，而不是借用 Trace 最大 revision。
    event = _planned(db, session, parent_revision=1, token="not-current-first")
    _planned(db, session, parent_revision=999, token="not-current-later")
    assert store.get_session(session["investigation_id"])["working_set_revision"] == 0
    assert store.current_working_set(session["investigation_id"]) is None
    snapshot = _snapshot(session, event, revision=1, token="not-current")
    assert store.append_working_set(snapshot, expected_parent_revision=0).revision == 1
    assert store.get_session(session["investigation_id"])["working_set_revision"] == 1


def test_legacy_session_is_read_only_projection_and_trace_upgrade_is_explicit(tmp_path: Path) -> None:
    db = Database(tmp_path / "legacy-store.db")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO investigations (investigation_id, tenant_id, user_id, video_id, role_id,"
            " status, preset, question_zh, question_en, state_version, job_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "inv_legacy", OWNER["tenant_id"], OWNER["user_id"], "v_old", "investigator",
                "answered", "standard", "旧问题", "Legacy question", 7, "job_old", "now", "now",
            ),
        )
    store = _store(db)
    session = store.get_session("inv_legacy")
    assert session["root_investigation_id"] == "inv_legacy"
    assert session["trace_ref"] == {}
    assert session["working_set_revision"] == 0
    assert session["revision"] == 7

    planned_session = _create(store, "legacy-cursor-source")
    event = _planned(db, planned_session, parent_revision=0, token="legacy-cursor-source")
    snapshot = _snapshot(session, event, revision=1, token="legacy-cursor-source")
    with pytest.raises(TraceUpstreamUnavailable):
        store.append_working_set(snapshot, expected_parent_revision=0)
    with pytest.raises(TraceUpstreamUnavailable):
        store.refresh_trace_ref("inv_legacy", expected_revision=7)
    with pytest.raises(TraceUpstreamUnavailable):
        store.update_session_head("inv_legacy", expected_revision=7, status="running")
    assert store.get_session("inv_legacy")["state_version"] == 7
    assert store.current_working_set("inv_legacy") is None


def test_postgresql_cas_is_statically_scoped() -> None:
    lock_source = inspect.getsource(InvestigationSessionStore._lock_session)
    source = inspect.getsource(InvestigationSessionStore.append_working_set)
    assert "FOR UPDATE" in lock_source
    assert "working_set_revision = ?" in source
    assert "MAX(working_set_revision)" not in source
    assert "pg_advisory" not in lock_source  # 行锁足够；不伪称已做 PG 并发实测


def test_postgresql_live_cas_is_unmeasured() -> None:
    pytest.skip("离线 SQLite 已测回滚/隔离/并发；真实 PostgreSQL live CAS 本轮明确 unmeasured")
