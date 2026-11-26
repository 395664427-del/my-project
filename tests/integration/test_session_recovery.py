"""043 T060 production recovery/fencing fault injection (SQLite only).

Each SC-012 fault class is injected ten times.  Provider handlers are fakes, but
all acceptance, lease CAS, WorkingSet revisions and 041 events use the production
SQLite implementation.  PostgreSQL is deliberately not claimed as tested.
"""
from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent import run_events
from panoptes.agent.jobs import runner as jobs
from panoptes.agent.session.service import SessionTurnResult
from panoptes.platform.db import Database
from tests.integration.test_session_service import (
    INV,
    OWNER,
    _contract,
    _create_kwargs,
    _descriptor,
    _outcome,
    _service,
    _tool_request,
)

pytestmark = pytest.mark.parametrize("iteration", range(10))


def _turn_job(
    db: Database,
    *,
    iteration: int,
    key_prefix: str = "http-turn",
    contract_revision: int = 2,
) -> dict[str, Any]:
    key = f"{key_prefix}-{iteration:02d}-0001"
    return jobs.create_job(
        db,
        **OWNER,
        video_id="src_test",
        question="investigate",
        preset="standard",
        lang="zh",
        max_steps=4,
        investigation_id=INV,
        idempotency_key=key,
        session_command={
            "kind": "turn",
            "task_contract": _contract(revision=contract_revision).model_dump(mode="json"),
            "expected_working_set_revision": 1 if contract_revision == 2 else 2,
            "idempotency_key": f"session-turn-{iteration:02d}-0001",
        },
    )


def _audit_cost_ids(db: Database, trace_id: str) -> list[str]:
    projected = run_events.trace_projection(db, **OWNER, trace_id=trace_id)
    return [entry["entry_id"] for entry in projected["audit_only_cost_entries"]]


def test_cancel_stops_new_calls_and_late_cost_is_audit_only(iteration: int, tmp_path: Path) -> None:
    db = Database(tmp_path / f"cancel-{iteration}.db")
    handler_calls: list[int] = []
    terminal: list[dict[str, Any]] = []
    holder: dict[str, Any] = {}

    def handler(_arguments: dict[str, Any]) -> Any:
        handler_calls.append(1)
        assert jobs.request_cancel(db, job_id=holder["job"]["job_id"], **OWNER)
        return _outcome(f"cancel_late_{iteration}")

    def turn_runner(context: Any) -> SessionTurnResult:
        planned = context.invocations.plan(
            _tool_request(context, f"turn.cancel.{iteration}.first"),
        )
        terminal.append(context.invocations.execute(
            planned["invocation_id"],
            current_working_set_revision=context.working_set.revision,
            gap_kind="time",
        ))
        if not context.cancelled():
            second = context.invocations.plan(
                _tool_request(context, f"turn.cancel.{iteration}.must-not-start"),
            )
            terminal.append(context.invocations.execute(second["invocation_id"], gap_kind="time"))
        return SessionTurnResult()

    service = _service(db, turn_runner, tools=(_descriptor(handler),))
    service.create(**_create_kwargs())
    holder["job"] = _turn_job(db, iteration=iteration)
    result = jobs.run_job(
        db,
        object(),
        holder["job"]["job_id"],
        session_service=service,
    )

    assert result["status"] == "cancelled"
    assert len(handler_calls) == 1
    assert [item["execution_status"] for item in terminal] == ["late_rejected"]
    current = service.store.current_working_set(INV)
    assert current is not None
    assert current.coverage_cube["observation_ids"] == []
    assert current.budget_ledger["entries"] == []
    assert _audit_cost_ids(db, result["trace_ref"]["trace_id"]) == [f"cost_cancel_late_{iteration}"]
    assert service.get(INV).session["status"] == "cancelled"
    # A terminal retry cannot start another provider/model invocation.
    assert jobs.run_job(
        db,
        object(),
        holder["job"]["job_id"],
        session_service=service,
    )["status"] == "cancelled"
    assert len(handler_calls) == 1


def test_restart_replays_after_seq_without_replaying_side_effects(iteration: int, tmp_path: Path) -> None:
    db = Database(tmp_path / f"restart-{iteration}.db")
    handler_calls: list[int] = []
    runner_calls: list[str] = []

    def handler(_arguments: dict[str, Any]) -> Any:
        handler_calls.append(1)
        return _outcome(f"restart_{iteration}")

    def turn_runner(context: Any) -> SessionTurnResult:
        runner_calls.append(context.run_id)
        planned = context.invocations.plan(
            _tool_request(context, f"turn.restart.{iteration}"),
        )
        terminal = context.invocations.execute(
            planned["invocation_id"],
            current_working_set_revision=context.working_set.revision,
            gap_kind="time",
        )
        assert terminal["execution_status"] == "succeeded"
        raise RuntimeError("injected process crash before WorkingSet merge")

    service = _service(db, turn_runner, tools=(_descriptor(handler),))
    service.create(**_create_kwargs())
    accepted = _turn_job(db, iteration=iteration)
    crashed = jobs.run_job(db, object(), accepted["job_id"], session_service=service)
    assert crashed["status"] == "failed"
    failed_job = jobs.get_job(db, job_id=accepted["job_id"], **OWNER)
    assert failed_job is not None
    assert len(handler_calls) == 1

    # A new facade models process restart.  Requeueing invalidates the dead lease;
    # the duplicate turn then reconciles 041 after the last consistent cursor.
    recovered = _service(db, turn_runner, tools=(_descriptor(handler),))
    resumed_job = jobs.resume_job(
        db,
        job_id=accepted["job_id"],
        **OWNER,
        expected_revision=failed_job["last_consistent_version"],
    )
    assert resumed_job is not None and resumed_job["status"] == "queued"
    recovered_result = jobs.run_job(
        db,
        object(),
        accepted["job_id"],
        session_service=recovered,
    )
    assert recovered_result["status"] == "queued"
    assert recovered_result["recovery_status"] == "replayed_incomplete"
    assert recovered_result["replayed_events"] >= 4
    assert recovered_result["side_effect_replays"] == 0
    assert len(handler_calls) == 1
    assert len(runner_calls) == 1
    current = recovered.store.current_working_set(INV)
    assert current is not None
    assert current.coverage_cube["observation_ids"] == [f"cov_restart_{iteration}"]
    assert [entry["entry_id"] for entry in current.budget_ledger["entries"]] == [
        f"cost_restart_{iteration}",
    ]

    # The production resume command only reconciles and queues the same Session.
    # It does not start another turn, tool, model or artifact side effect.
    resume_accepted = jobs.create_job(
        db,
        **OWNER,
        video_id="src_test",
        question="resume",
        preset="standard",
        lang="zh",
        max_steps=0,
        investigation_id=INV,
        idempotency_key=f"http-resume-{iteration:02d}-0001",
        session_command={
            "kind": "resume",
            "expected_working_set_revision": current.revision,
            "idempotency_key": f"session-resume-{iteration:02d}-0001",
        },
    )
    resumed = jobs.run_job(
        db,
        object(),
        resume_accepted["job_id"],
        session_service=recovered,
    )
    assert resumed["status"] == "succeeded"
    assert resumed["session_status"] == "queued"
    assert resumed["replayed_events"] == 0
    assert resumed["side_effect_replays"] == 0
    assert len(handler_calls) == 1
    assert len(runner_calls) == 1


def test_duplicate_http_acceptance_is_idempotent(iteration: int, tmp_path: Path) -> None:
    db = Database(tmp_path / f"duplicate-{iteration}.db")
    runner_calls: list[str] = []

    def turn_runner(context: Any) -> SessionTurnResult:
        runner_calls.append(context.run_id)
        return SessionTurnResult()

    service = _service(db, turn_runner)
    created = service.create(**_create_kwargs())
    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(_turn_job, db, iteration=iteration)
        replay_future = pool.submit(_turn_job, db, iteration=iteration)
        first = first_future.result(timeout=15)
        replay = replay_future.result(timeout=15)
    assert replay["job_id"] == first["job_id"]
    assert replay["investigation_id"] == first["investigation_id"]
    assert sum(bool(item.get("idempotent_replay")) for item in (first, replay)) == 1
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigation_jobs"))["n"] == 1

    with pytest.raises(jobs.JobIdempotencyConflict):
        jobs.create_job(
            db,
            **OWNER,
            video_id="src_test",
            question="different request body",
            preset="standard",
            lang="zh",
            max_steps=4,
            investigation_id=INV,
            idempotency_key=f"http-turn-{iteration:02d}-0001",
            session_command={
                "kind": "turn",
                "task_contract": _contract(revision=2, goal="different").model_dump(mode="json"),
                "expected_working_set_revision": 1,
                "idempotency_key": f"session-turn-{iteration:02d}-0001",
            },
        )
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigation_jobs"))["n"] == 1

    first_result = jobs.run_job(db, object(), first["job_id"], session_service=service)
    assert first_result["status"] == "succeeded"
    second_result = jobs.run_job(db, object(), first["job_id"], session_service=service)
    assert second_result["status"] == "succeeded"
    terminal_replay = _turn_job(db, iteration=iteration)
    assert terminal_replay["job_id"] == first["job_id"]
    assert terminal_replay["status"] == "succeeded"
    assert len(runner_calls) == 1
    assert service.store.get_session(INV)["working_set_revision"] > created.working_set_revision


def test_late_worker_cannot_overwrite_new_turn(iteration: int, tmp_path: Path) -> None:
    db = Database(tmp_path / f"late-{iteration}.db")
    provider_started = threading.Event()
    release_provider = threading.Event()
    old_run_ids: list[str] = []

    def slow_handler(_arguments: dict[str, Any]) -> Any:
        provider_started.set()
        assert release_provider.wait(timeout=15)
        return _outcome(f"late_revision_{iteration}")

    def old_turn_runner(context: Any) -> SessionTurnResult:
        old_run_ids.append(context.run_id)
        planned = context.invocations.plan(
            _tool_request(context, f"turn.late-revision.{iteration}"),
        )
        terminal = context.invocations.execute(
            planned["invocation_id"],
            current_working_set_revision=context.working_set.revision,
            gap_kind="time",
        )
        assert terminal["execution_status"] == "late_rejected"
        return SessionTurnResult()

    old_service = _service(db, old_turn_runner, tools=(_descriptor(slow_handler),))
    created = old_service.create(**_create_kwargs())
    new_service = _service(db, lambda _context: SessionTurnResult())

    with ThreadPoolExecutor(max_workers=1) as pool:
        old_future = pool.submit(
            old_service.turn,
            INV,
            task_contract=_contract(revision=2, goal="old worker"),
            expected_working_set_revision=created.working_set_revision,
            idempotency_key=f"turn-old-worker-{iteration:02d}-0001",
        )
        assert provider_started.wait(timeout=15)
        newer = new_service.turn(
            INV,
            task_contract=_contract(revision=3, goal="newer revision"),
            expected_working_set_revision=2,
            idempotency_key=f"turn-new-worker-{iteration:02d}-0001",
        )
        release_provider.set()
        older = old_future.result(timeout=15)

    assert newer.session["status"] == "answered"
    assert older.recovery_status == "superseded"
    assert older.session["task_contract"]["revision"] == 3
    assert older.working_set_revision == newer.working_set_revision
    current = new_service.store.current_working_set(INV)
    assert current is not None
    assert current.budget_ledger["entries"] == []
    assert current.coverage_cube["observation_ids"] == []
    assert _audit_cost_ids(db, newer.trace_ref["trace_id"]) == [f"cost_late_revision_{iteration}"]
    events = run_events.read_trace(db, **OWNER, trace_id=newer.trace_ref["trace_id"])
    completed_old = [
        event for event in events
        if event["run_id"] == old_run_ids[0]
        and event["event_type"] == "revised"
        and (event["payload"].get("changes", {}).get("session_service", {}) or {}).get(
            "command",
        ) == "turn_completed"
    ]
    assert completed_old == []
    assert not any(
        event["run_id"] == old_run_ids[0]
        and event["event_type"] == "finished"
        and event["payload"].get("scope") == "run"
        for event in events
    )


def test_stale_job_lease_cannot_overwrite_new_revision(iteration: int, tmp_path: Path) -> None:
    db = Database(tmp_path / f"lease-{iteration}.db")
    accepted = jobs.create_job(
        db,
        **OWNER,
        video_id="src_test",
        question="lease fencing",
        preset="standard",
        lang="zh",
        max_steps=1,
    )
    job_id = accepted["job_id"]
    old_lease = jobs.mark_running(db, job_id, "old-worker", expected_revision=0)
    assert old_lease is not None
    with db.tx() as cur:
        cur.execute(
            "UPDATE investigation_jobs SET lease_until = ? WHERE job_id = ?",
            ("2000-01-01T00:00:00Z", job_id),
        )
    new_lease = jobs.mark_running(db, job_id, "new-worker", expected_revision=0)
    assert new_lease is not None
    assert new_lease.fencing_token != old_lease.fencing_token
    assert jobs.mark_running(
        db,
        job_id,
        old_lease.owner,
        expected_revision=0,
        fencing_token=old_lease.fencing_token,
    ) is None

    def state(version: int, marker: str) -> Any:
        return SimpleNamespace(
            raw={"state_version": version},
            to_dict=lambda: {"state_version": version, "marker": marker},
        )

    assert jobs.persist_state(
        db,
        job_id,
        state(1, "new winner"),
        owner=new_lease.owner,
        fencing_token=new_lease.fencing_token,
        expected_revision=0,
    )
    assert not jobs.persist_state(
        db,
        job_id,
        state(1, "old overwrite"),
        owner=old_lease.owner,
        fencing_token=old_lease.fencing_token,
        expected_revision=0,
    )
    assert not jobs.persist_state(
        db,
        job_id,
        state(1, "unfenced overwrite"),
        expected_revision=1,
    ), "an active lease also rejects writes that omit owner/token"
    assert not jobs._finish(
        db,
        job_id,
        "failed",
        error="old terminal overwrite",
        owner=old_lease.owner,
        fencing_token=old_lease.fencing_token,
        expected_revision=0,
    )
    current = jobs.get_job(db, job_id=job_id, **OWNER)
    assert current is not None
    assert current["status"] == "running"
    assert current["lease_fencing_token"] == new_lease.fencing_token
    assert json.loads(current["state_json"])["marker"] == "new winner"
    assert jobs.persist_state(
        db,
        job_id,
        state(2, "new final"),
        owner=new_lease.owner,
        fencing_token=new_lease.fencing_token,
        expected_revision=1,
    )
    assert jobs._finish(
        db,
        job_id,
        "succeeded",
        owner=new_lease.owner,
        fencing_token=new_lease.fencing_token,
        expected_revision=2,
    )
    final = jobs.get_job(db, job_id=job_id, **OWNER)
    assert final is not None
    assert final["status"] == "succeeded"
    assert json.loads(final["state_json"])["marker"] == "new final"
    other = jobs.create_job(
        db,
        **OWNER,
        video_id="src_test",
        question="resume token invalidation",
        preset="standard",
        lang="zh",
        max_steps=1,
    )
    other_id = other["job_id"]
    previous = jobs.mark_running(db, other_id, "previous-worker", expected_revision=0)
    assert previous is not None
    assert jobs._finish(
        db,
        other_id,
        "failed",
        owner=previous.owner,
        fencing_token=previous.fencing_token,
        expected_revision=0,
    )
    requeued = jobs.resume_job(db, job_id=other_id, **OWNER, expected_revision=0)
    assert requeued is not None and requeued["status"] == "queued"
    assert jobs.mark_running(
        db,
        other_id,
        previous.owner,
        expected_revision=0,
        fencing_token=previous.fencing_token,
    ) is None, "resume must invalidate every prior fencing token"
