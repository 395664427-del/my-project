"""043 T020 InvestigationSession lifecycle integration tests (offline SQLite only).

The fake runner stands in for the *same* ReAct runtime.  It never represents a
second planner: each invocation is explicitly planned/executed through T017.
"""
from __future__ import annotations

import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent import run_events
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    BudgetUsage,
    ClaimPolicy,
    DeliveryRequirement,
    EvidencePolicy,
    Goal,
    LocalizedText,
    Preferences,
    QuestionGraph,
    RequiredEvidence,
    Scope,
    TaskContract,
)
from panoptes.agent.session.errors import SessionError
from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    InMemoryExecutionLeaseStore,
    PlanRequest,
    ToolDescriptor,
)
from panoptes.agent.session.service import (
    InvestigationSession,
    SessionResult,
    SessionTurnResult,
)
from panoptes.agent.session.state import EvidenceGraphRef
from panoptes.agent.session.store import RevisionConflict
from panoptes.platform.db import Database

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.unit.session import test_stop_policy as stop_fixtures  # noqa: E402
from tests.unit.session.test_working_set import _assert_schema  # noqa: E402

OWNER = {"tenant_id": "tenant_test", "user_id": "user_test"}
INV = "inv_test"
Q_ROOT = "q_root"
CONFIG_HASH = "cfg_session_test"
ROOT = Path(__file__).resolve().parents[2]


def _text(zh: str = "文本", en: str = "Text") -> dict[str, str]:
    return {"zh": zh, "en": en}


def _reason(code: str = "measurement_not_needed") -> dict[str, Any]:
    return {"code": code, "text": _text("无需测量", "Measurement is not required"), "evidence_ids": []}


def _contract(*, revision: int = 1, goal: str = "investigate", delivery: bool = True) -> TaskContract:
    return TaskContract(
        task_contract_id=f"tsc_test_r{revision}",
        investigation_id=INV,
        tenant_id=OWNER["tenant_id"],
        user_id=OWNER["user_id"],
        revision=revision,
        supersedes=(f"tsc_test_r{revision - 1}",) if revision > 1 else (),
        as_of=stop_fixtures.NOW,
        goal=Goal(original_text=goal, lang="en", zh=goal, en=goal),
        scope=Scope(
            source_ids=("src_test",),
            windows=({
                "t_start": 0.0,
                "t_end": 4.0,
                "timebase_id": "tb_video",
                "timebase_version": "decoded-v1",
            },),
            rois=(stop_fixtures._roi(),),
            included_modalities=("visual",),
            excluded_modalities=(),
            target_entity_ids=(),
            target_tracklet_ids=(),
        ),
        hard_constraints=(),
        preferences=Preferences(language="zh", model_profile_id="fake-vision", budget_preset="standard"),
        evidence_policy=EvidencePolicy(
            policy_id="policy/test",
            version="1",
            strictness="standard",
            negative_policy_ref="policy/negative@1",
            claim_policies=(
                ClaimPolicy(
                    claim_type="scene_attribute",
                    policy_ref="policy/scene_attribute@1",
                    measurement_requirement="not_applicable",
                    measurement_not_applicable_reason=_reason(),
                    content_verification_required=True,
                    independent_verification_required=False,
                ),
            ),
        ),
        delivery_requirements=(
            DeliveryRequirement(
                delivery_id="del_report",
                kind="report",
                requirement="required",
                title=LocalizedText(zh="报告", en="Report"),
                validation_policy_ref="delivery/report@1",
            ),
        ) if delivery else (),
        budget_limits=BudgetUsage(
            model_calls=20,
            input_tokens=10_000,
            output_tokens=2_000,
            cpu_s=100,
            wall_s=100,
            decoded_frames=1_000,
            storage_bytes=1_000_000,
        ),
        status="active",
        created_by="user",
        created_at=stop_fixtures.NOW,
    )


def _graph(*, status: str = "satisfied", revision: int = 1) -> QuestionGraph:
    node = stop_fixtures._question(status=status)
    graph = stop_fixtures._graph(node, status="closed" if status == "satisfied" else "open")
    payload = graph.model_dump(mode="python")
    payload.update({
        "question_graph_id": f"qg_test_r{revision}",
        "investigation_id": INV,
        "revision": revision,
        "supersedes_graph_id": f"qg_test_r{revision - 1}" if revision > 1 else None,
    })
    if status == "capability_blocked":
        payload["status"] = "blocked"
    return QuestionGraph.model_validate(payload)


def _closed_revision(graph: QuestionGraph) -> QuestionGraph:
    payload = graph.model_dump(mode="python")
    payload["revision"] = graph.revision + 1
    payload["question_graph_id"] = f"qg_test_r{graph.revision + 1}"
    payload["supersedes_graph_id"] = graph.question_graph_id
    payload["status"] = "closed"
    for node in payload["questions"]:
        if node["requirement"] == "required":
            node["status"] = "satisfied"
            node["status_reason"] = {
                "code": "criterion_met",
                "text": _text("判据已满足", "Criterion met"),
                "evidence_ids": ["obs_1"],
            }
            node["evidence_ids"] = ["obs_1"]
    return QuestionGraph.model_validate(payload)


def _hypotheses(kind: str = "settled"):
    if kind == "empty":
        return stop_fixtures._hypothesis_set(status="settled")
    status = "falsified" if kind == "critical" else "supported"
    result = stop_fixtures._hypothesis_set(
        stop_fixtures._hypothesis(status=status, with_action=True),
        status="open" if kind in {"reopen", "critical"} else "settled",
    )
    return result.model_copy(update={"investigation_id": INV})


def _deliveries(status: str = "delivered"):
    result = stop_fixtures._delivery_state(status)
    return result.model_copy(update={"investigation_id": INV})


def _source_refs() -> list[dict[str, Any]]:
    return [{
        "source_id": "src_test",
        "content_hash": "sha256:" + "a" * 64,
        "timebase_id": "tb_video",
        "timebase_version": "decoded-v1",
        "media_kind": "video",
        "duplicate_of": None,
        "independence_group_id": "source-group-test",
    }]


def _create_kwargs(**changes: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "investigation_id": INV,
        "task_contract": _contract(),
        "question_graph": _graph(),
        "source_refs": _source_refs(),
        "hypothesis_set": _hypotheses(),
        "delivery_state": _deliveries(),
        "idempotency_key": "create-session-0001",
        "prompt_version": "session.test@1",
    }
    value.update(changes)
    return value


def _usage(*, model_calls: int = 0, input_tokens: int = 0, output_tokens: int = 0) -> dict[str, Any]:
    from panoptes.agent.session.budget import DIMENSIONS

    return {
        **{dimension: 0 for dimension in DIMENSIONS},
        "model_calls": model_calls,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "unknown_dimensions": [],
    }


def _coverage_intent() -> dict[str, Any]:
    return {
        "question_id": Q_ROOT,
        "partition": "sampled",
        "window": _contract().scope.windows[0].model_dump(mode="json"),
        "roi": stop_fixtures._roi(),
        "modality": "visual",
        "max_gap_target_s": 1.0,
        "semantic_required": True,
        "measurement_required": False,
    }


def _tool_request(context: Any, key: str) -> PlanRequest:
    return PlanRequest(
        working_set_revision=context.working_set.revision,
        question_id=Q_ROOT,
        capability_id="fake.look",
        arguments={"window": "0-4"},
        why=_text("需要实际窗口证据", "Actual window evidence is needed"),
        expected_evidence_gain=_text("取得一个真实观察", "Obtain one actual observation"),
        gap_kind="time",
        estimated_usage=_usage(),
        coverage_intent=_coverage_intent(),
        idempotency_key=key,
    )


def _outcome(tag: str) -> ExecutionOutcome:
    evidence = {"kind": "observation", "id": f"obs_{tag}"}
    method = {
        "capability_id": "fake.look",
        "capability_version": "1.0.0",
        "provider_id": "builtin.test",
        "provider_version": "1.0.0",
        "parameters_hash": "sha256:" + "b" * 64,
    }
    observation = {
        "evidence": evidence,
        "observation_type": "visual",
        "source_id": "src_test",
        "content_hash": "sha256:" + "a" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {"summary": "synthetic-observation"},
        "artifact_refs": [],
    }
    coverage = {
        "coverage_id": f"cov_{tag}",
        "question_id": Q_ROOT,
        "partition": "sampled",
        "window": _coverage_intent()["window"],
        "timestamps": [
            {"t": 0.5, "frame_no": 1, "observation_id": evidence["id"]},
            {"t": 1.5, "frame_no": 2, "observation_id": evidence["id"]},
        ],
        "max_gap_s": 2.5,
        "roi": stop_fixtures._roi(),
        "modality": "visual",
        "method": method,
        "semantic_status": "succeeded",
        "measurement_validity": "not_applicable",
        "evidence_refs": [evidence],
        "record_status": "committed",
        "supersedes": [],
        "derivation": "tool_result",
    }
    cost = {
        "entry_id": f"cost_{tag}",
        "kind": "direct_model",
        "capability_id": "fake.look",
        "model_profile_id": "fake-vision",
        "prompt_version": "session.test@1",
        "usage": _usage(model_calls=1, input_tokens=120, output_tokens=30),
    }
    return ExecutionOutcome(
        observations=(observation,),
        coverage_delta=(coverage,),
        cost_entries=(cost,),
        budget_left=_usage(),
        result={"summary": "synthetic-result"},
    )


def _descriptor(handler: Any = None) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id="fake.look",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema={
            "type": "object",
            "required": ["window"],
            "properties": {"window": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        },
        handler=handler,
    )


def _service(
    db: Database,
    runner: Any,
    *,
    tools: tuple[ToolDescriptor, ...] = (),
    graph: Any = ...,
    leases: Any = None,
    reentry_wall_budget_s: float = 185.0,
) -> InvestigationSession:
    return InvestigationSession(
        db,
        **OWNER,
        tools=tools,
        turn_runner=runner,
        evidence_graph_loader=lambda _ref: graph if graph is not ... else stop_fixtures._evidence_graph(),
        lease_store=leases or InMemoryExecutionLeaseStore(),
        config_hash=CONFIG_HASH,
        max_reentries=2,
        reentry_wall_budget_s=reentry_wall_budget_s,
    )


def _assert_session_schema(value: dict[str, Any]) -> None:
    schema = json.loads(
        (ROOT / "specs/043-unified-investigation-session/contracts/investigation-session.schema.json")
        .read_text(encoding="utf-8"),
    )
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(value))
    assert not errors, "; ".join(error.message for error in errors)


def test_create_is_schema_valid_persistent_and_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "create.db")
    service = _service(db, lambda _context: SessionTurnResult())
    first = service.create(**_create_kwargs())
    _assert_session_schema(first.session)
    _assert_schema("WorkingSet", first.session["working_set"])
    assert first.investigation_id == INV
    assert first.session["root_investigation_id"] == INV
    assert first.working_set_revision == 1
    assert first.session["trace_ref"]["last_seq"] == 2
    assert first.session["status"] == "created"
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 1
    before = run_events.read_trace(db, **OWNER, trace_id=first.trace_ref["trace_id"])

    for _ in range(10):
        replay = service.create(**_create_kwargs())
        assert replay.session == first.session
        assert replay.side_effect_replays == 0
    assert run_events.read_trace(db, **OWNER, trace_id=first.trace_ref["trace_id"]) == before

    changed = _create_kwargs(task_contract=_contract(goal="different"))
    with pytest.raises(SessionError) as denied:
        service.create(**changed)
    assert denied.value.code == "idempotency_conflict"
    assert run_events.read_trace(db, **OWNER, trace_id=first.trace_ref["trace_id"]) == before


def test_empty_question_graph_fails_before_creating_state(tmp_path: Path) -> None:
    db = Database(tmp_path / "empty.db")
    service = _service(db, lambda _context: SessionTurnResult())
    with pytest.raises(SessionError) as denied:
        service.create(**_create_kwargs(question_graph=None))
    assert denied.value.code == "question_graph_invalid"
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 0
    assert dict(db.one("SELECT COUNT(*) AS n FROM agent_run_events WHERE trace_id IS NOT NULL"))["n"] == 0


def test_turns_keep_session_id_and_duplicate_submission_has_no_second_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "turns.db")
    calls = []

    def runner(context: Any) -> SessionTurnResult:
        calls.append((context.run_id, context.turn_id, context.reentry))
        return SessionTurnResult()

    service = _service(db, runner)
    created = service.create(**_create_kwargs())
    first = service.turn(
        INV,
        task_contract=_contract(revision=2, goal="follow up"),
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="turn-follow-up-0001",
    )
    assert first.investigation_id == INV
    assert first.session["status"] == "answered"
    assert first.stop_decision is not None and first.stop_decision.status == "answered"
    assert first.session["task_contract"]["revision"] == 2
    assert first.run_id != created.run_id
    _assert_session_schema(first.session)
    before = run_events.read_trace(db, **OWNER, trace_id=first.trace_ref["trace_id"])

    for _ in range(10):
        replay = service.turn(
            INV,
            task_contract=_contract(revision=2, goal="follow up"),
            expected_working_set_revision=created.working_set_revision,
            idempotency_key="turn-follow-up-0001",
        )
        assert replay.session == first.session
    assert len(calls) == 1
    assert run_events.read_trace(db, **OWNER, trace_id=first.trace_ref["trace_id"]) == before

    with pytest.raises(SessionError) as conflict:
        service.turn(
            INV,
            task_contract=_contract(revision=2, goal="changed body"),
            expected_working_set_revision=created.working_set_revision,
            idempotency_key="turn-follow-up-0001",
        )
    assert conflict.value.code == "idempotency_conflict"
    assert len(calls) == 1

    second = service.turn(
        INV,
        task_contract=_contract(revision=3, goal="third question"),
        expected_working_set_revision=first.working_set_revision,
        idempotency_key="turn-third-question-0001",
    )
    assert second.investigation_id == first.investigation_id
    assert second.run_id != first.run_id
    assert second.turn_id != first.turn_id
    assert second.working_set_revision > first.working_set_revision
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 1
    assert len(calls) == 2


def test_follow_up_turn_reopens_closed_ledger_before_approved_expansion(tmp_path: Path) -> None:
    """A second turn reopens the ledger `close()`d by the first turn, then expands it.

    Regression: `_turn_start_snapshot` applied the approved expansion before reopening
    the restored projection, so any follow-up turn with a larger contract budget raised
    ``BudgetError: budget_closed`` and the chat surfaced "视频分析未完成（BudgetError）".
    """
    db = Database(tmp_path / "followup-budget.db")
    service = _service(db, lambda _context: SessionTurnResult())
    created = service.create(**_create_kwargs())
    first = service.turn(
        INV,
        task_contract=_contract(revision=2, goal="follow up"),
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="turn-follow-up-budget-0001",
    )
    assert first.session["status"] == "answered"
    closed = service.store.current_working_set(INV)
    assert closed.budget_ledger["status"] == "closed"

    payload = _contract(revision=3, goal="third question").model_dump(mode="python")
    payload["budget_limits"] = {**payload["budget_limits"], "model_calls": 60, "wall_s": 600}
    contract = TaskContract.model_validate(payload)
    approval = {
        "ref": "chat_turn_regression",
        "kind": "user",
        "config_hash": CONFIG_HASH,
        "approved_by": OWNER["user_id"],
        "approved_at": contract.as_of.isoformat(),
    }
    second = service.turn(
        INV,
        task_contract=contract,
        expected_working_set_revision=first.working_set_revision,
        idempotency_key="turn-follow-up-budget-0002",
        budget_expansion_approval=approval,
    )
    assert second.session["status"] == "answered"
    expanded = service.store.current_working_set(INV)
    assert expanded.budget_ledger["limits"]["model_calls"]["limit"] == 60
    assert expanded.budget_ledger["limits"]["wall_s"]["limit"] == 600
    assert [item["approval_source"] for item in expanded.budget_ledger["expansions"]] == ["user"]
    # The second turn closes its own projection again; reopening is per turn, not global.
    assert expanded.budget_ledger["status"] == "closed"


def test_rebuild_restores_terminal_head_after_crash_without_new_snapshot(tmp_path: Path) -> None:
    db = Database(tmp_path / "terminal-head.db")
    service = _service(db, lambda _context: SessionTurnResult())
    created = service.create(**_create_kwargs())
    service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="turn-terminal-head-0001",
    )
    head = service.store.get_session(INV)
    service.store.update_session_head(INV, expected_revision=head["revision"], status="running")
    revision = service.store.current_working_set(INV).revision
    rebuilt = service.rebuild(INV)
    assert rebuilt.session["status"] == "answered"
    assert rebuilt.replayed_events == 0
    assert rebuilt.working_set_revision == revision


def test_execution_lease_conflict_prevents_any_new_trace_or_runner_call(tmp_path: Path) -> None:
    db = Database(tmp_path / "lease.db")
    leases = InMemoryExecutionLeaseStore()
    calls = []
    service = _service(db, lambda context: calls.append(context) or SessionTurnResult(), leases=leases)
    created = service.create(**_create_kwargs())
    lease = leases.acquire(key=f"{created.trace_ref['trace_id']}:session-execution", owner="other-worker")
    assert lease is not None
    before = run_events.read_trace(db, **OWNER, trace_id=created.trace_ref["trace_id"])
    try:
        with pytest.raises(SessionError) as denied:
            service.turn(
                INV,
                task_contract=_contract(revision=2),
                expected_working_set_revision=created.working_set_revision,
                idempotency_key="turn-lease-conflict-0001",
            )
        assert denied.value.code == "execution_lease_unavailable"
        assert calls == []
        assert run_events.read_trace(db, **OWNER, trace_id=created.trace_ref["trace_id"]) == before
    finally:
        leases.release(lease)


def test_stale_revision_cas_is_rejected_before_runner(tmp_path: Path) -> None:
    db = Database(tmp_path / "cas.db")
    calls = []
    service = _service(db, lambda context: calls.append(context) or SessionTurnResult())
    created = service.create(**_create_kwargs())
    with pytest.raises(RevisionConflict) as denied:
        service.turn(
            INV,
            task_contract=_contract(revision=2),
            expected_working_set_revision=created.working_set_revision - 1,
            idempotency_key="turn-stale-revision-0001",
        )
    assert denied.value.expected_revision == 0
    assert denied.value.actual_revision == created.working_set_revision
    assert calls == []
    service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=created.working_set_revision,
        idempotency_key="turn-cas-winner-0001",
    )
    assert len(calls) == 1
    with pytest.raises(RevisionConflict):
        service.turn(
            INV,
            task_contract=_contract(revision=3),
            expected_working_set_revision=created.working_set_revision,
            idempotency_key="turn-stale-revision-0002",
        )
    assert len(calls) == 1


def test_trace_first_cas_loser_cannot_be_replayed_over_winner(tmp_path: Path) -> None:
    db = Database(tmp_path / "cas-race.db")
    barrier = threading.Barrier(2)
    winner_started = threading.Event()
    allow_winner_to_finish = threading.Event()
    runner_calls = []

    def runner(context: Any) -> SessionTurnResult:
        runner_calls.append(context.run_id)
        winner_started.set()
        assert allow_winner_to_finish.wait(timeout=10)
        return SessionTurnResult()

    first = _service(db, runner, leases=InMemoryExecutionLeaseStore())
    second = _service(db, runner, leases=InMemoryExecutionLeaseStore())
    created = first.create(**_create_kwargs())
    for service in (first, second):
        original = service._append_snapshot

        def gated(previous: Any, candidate: Any, *, _original=original, **kwargs: Any) -> Any:
            if previous is not None and previous.revision == 1 and candidate.revision == 2:
                barrier.wait(timeout=10)
            return _original(previous, candidate, **kwargs)

        service._append_snapshot = gated  # type: ignore[method-assign]

    def invoke(service: InvestigationSession, key: str) -> Any:
        try:
            return service.turn(
                INV,
                task_contract=_contract(revision=2, goal=key),
                expected_working_set_revision=created.working_set_revision,
                idempotency_key=key,
            )
        except Exception as exc:  # the expected CAS loser is asserted below
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(invoke, first, "turn-race-alpha-0001"),
            pool.submit(invoke, second, "turn-race-beta-0001"),
        ]
        assert winner_started.wait(timeout=10)
        before_replay = second.get(INV).session["task_contract"]
        rebuilt = second.rebuild(INV)
        # The CAS loser has a committed Trace-first command but no accepted turn.
        assert rebuilt.session["task_contract"] == before_replay
        assert len(runner_calls) == 1
        allow_winner_to_finish.set()
        outcomes = [future.result(timeout=10) for future in futures]
    winners = [item for item in outcomes if isinstance(item, SessionResult)]
    losers = [item for item in outcomes if isinstance(item, RevisionConflict)]
    assert len(winners) == len(losers) == 1
    assert len(runner_calls) == 1
    final = first.get(INV)
    assert final.session["task_contract"]["goal"]["original_text"] == \
        winners[0].session["task_contract"]["goal"]["original_text"]
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 1


@pytest.mark.parametrize(
    ("graph_status", "loader", "expected"),
    [
        ("satisfied", "valid", "answered"),
        ("investigating", "valid", "partial"),
        ("satisfied", "none", "unknown"),
        ("capability_blocked", "valid", "blocked"),
    ],
)
def test_stop_policy_drives_all_four_outcomes(
    tmp_path: Path,
    graph_status: str,
    loader: str,
    expected: str,
) -> None:
    db = Database(tmp_path / f"stop-{expected}.db")
    graph = None if loader == "none" else stop_fixtures._evidence_graph()
    service = _service(db, lambda _context: SessionTurnResult(), graph=graph)
    service.create(**_create_kwargs(question_graph=_graph(status=graph_status)))
    result = service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key=f"turn-stop-{expected}-0001",
    )
    assert result.stop_decision is not None
    assert result.stop_decision.status == expected
    assert result.stop_status == expected
    expected_session = {"answered": "answered", "partial": "partial", "unknown": "partial", "blocked": "failed"}
    assert result.session["status"] == expected_session[expected]


def test_missing_required_delivery_cannot_be_answered(tmp_path: Path) -> None:
    db = Database(tmp_path / "missing-delivery.db")
    service = _service(db, lambda _context: SessionTurnResult())
    service.create(**_create_kwargs(delivery_state=_deliveries("missing")))
    result = service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key="turn-missing-delivery-0001",
    )
    assert result.stop_status == "partial"
    assert "required_delivery_incomplete" in result.stop_decision.reason_codes
    assert result.stop_decision.reopen_question_ids == (Q_ROOT,)


@pytest.mark.parametrize("trigger", ["verification_rejected", "withdrawn", "critical_falsified"])
def test_reopen_reenters_same_runner_with_budget_then_closes(tmp_path: Path, trigger: str) -> None:
    db = Database(tmp_path / f"reopen-{trigger}.db")
    calls = []

    def runner(context: Any) -> SessionTurnResult:
        calls.append(context.reentry)
        if context.reentry == 0:
            if trigger == "verification_rejected":
                graph = stop_fixtures._evidence_graph(
                    verifications=stop_fixtures._verification(unsupported_layer="content"),
                )
                kwargs = {}
            else:
                graph = stop_fixtures._evidence_graph()
                kwargs = (
                    {"withdrawn_evidence_ids": ("obs_1",)}
                    if trigger == "withdrawn"
                    else {"critical_hypothesis_ids": ("hyp_primary",)}
                )
            return SessionTurnResult(evidence_graph=graph, stop_kwargs=kwargs)
        return SessionTurnResult(
            updates={"question_graph": _closed_revision(context.working_set.question_graph)},
            evidence_graph=stop_fixtures._evidence_graph(),
        )

    hypothesis_kind = "critical" if trigger == "critical_falsified" else "reopen"
    service = _service(db, runner)
    service.create(**_create_kwargs(hypothesis_set=_hypotheses(hypothesis_kind)))
    result = service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key=f"turn-{trigger}-reentry-0001",
    )
    assert calls == [0, 1]
    assert result.stop_status == "answered"
    assert Q_ROOT in result.reopened_question_ids
    assert result.session["working_set"]["question_graph"]["questions"][0]["status"] == "satisfied"
    assert result.session["working_set"]["question_graph"]["revision"] >= 3


def test_cancel_fences_late_response_and_keeps_real_cost_audit_only(tmp_path: Path) -> None:
    db = Database(tmp_path / "late.db")
    handler_calls = []
    terminal = []
    cancel_results = []
    holder: dict[str, Any] = {}

    def handler(_arguments: dict[str, Any]) -> ExecutionOutcome:
        handler_calls.append(1)
        service = holder["service"]
        revision = service.store.get_session(INV)["working_set_revision"]
        cancel_results.append(service.cancel(
            INV,
            expected_working_set_revision=revision,
            idempotency_key="cancel-late-response-0001",
        ))
        return _outcome("late_real_cost")

    def runner(context: Any) -> SessionTurnResult:
        planned = context.invocations.plan(_tool_request(context, "turn.late.fake.look"))
        terminal.append(context.invocations.execute(
            planned["invocation_id"],
            current_working_set_revision=context.working_set.revision,
            gap_kind="time",
        ))
        if not context.cancelled():
            # A cancellation must prevent any subsequent provider/model invocation.
            second = context.invocations.plan(_tool_request(context, "turn.after.cancel.must.not.run"))
            terminal.append(context.invocations.execute(second["invocation_id"], gap_kind="time"))
        return SessionTurnResult()

    service = _service(db, runner, tools=(_descriptor(handler),))
    holder["service"] = service
    service.create(**_create_kwargs())
    result = service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key="turn-late-response-0001",
    )
    assert len(handler_calls) == 1
    assert len(cancel_results) == 1
    assert cancel_results[0].session["status"] == "cancelled"
    assert result.session["status"] == "cancelled"
    assert [item["execution_status"] for item in terminal] == ["late_rejected"]
    assert len(terminal) == 1, "no new invocation may be planned after cancellation"

    current = service.store.current_working_set(INV)
    assert current is not None
    assert current.coverage_cube["observation_ids"] == []
    assert current.budget_ledger["entries"] == []
    projection = run_events.trace_projection(db, **OWNER, trace_id=result.trace_ref["trace_id"])
    assert projection["observations"] == []
    assert projection["coverage_delta"] == []
    assert len(projection["unmerged_coverage"]) == 1
    assert len(projection["quarantined_evidence_refs"]) == 1
    assert [entry["entry_id"] for entry in projection["audit_only_cost_entries"]] == ["cost_late_real_cost"]
    assert projection["audit_only_cost_entries"][0]["usage"]["model_calls"] == 1
    late = [event for event in projection["events"] if event["event_type"] == "rejected"]
    assert len(late) == 1
    assert late[0]["payload"]["rejection_kind"] == "late_result"
    assert late[0]["payload"]["state_effect"] == "audit_only"

    revision_before_rebuild = current.revision
    late_rebuilt = service.rebuild(INV)
    assert late_rebuilt.working_set_revision == revision_before_rebuild
    assert [entry["entry_id"] for entry in late_rebuilt.audit_only_cost_entries] == ["cost_late_real_cost"]
    duplicate_turn = service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key="turn-late-response-0001",
    )
    assert duplicate_turn.recovery_status == "cancelled"
    assert duplicate_turn.session["status"] == "cancelled"
    assert len(handler_calls) == 1

    before = len(projection["events"])
    for _ in range(10):
        replay = service.cancel(
            INV,
            expected_working_set_revision=2,
            idempotency_key="cancel-late-response-0001",
        )
        assert replay.session["status"] == "cancelled"
    assert len(handler_calls) == 1
    assert len(run_events.read_trace(db, **OWNER, trace_id=result.trace_ref["trace_id"])) == before


def test_resume_rebuilds_after_seq_without_replaying_side_effects_and_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "recovery.db")
    handler_calls = []
    runner_calls = []

    def handler(_arguments: dict[str, Any]) -> ExecutionOutcome:
        handler_calls.append(1)
        return _outcome("recovered_once")

    def runner(context: Any) -> SessionTurnResult:
        runner_calls.append(context.run_id)
        planned = context.invocations.plan(_tool_request(context, "turn.recovery.fake.look"))
        terminal = context.invocations.execute(
            planned["invocation_id"],
            current_working_set_revision=context.working_set.revision,
            gap_kind="time",
        )
        assert terminal["execution_status"] == "succeeded"
        raise RuntimeError("injected crash before WorkingSet merge and turn completion")

    leases = InMemoryExecutionLeaseStore()
    service = _service(db, runner, tools=(_descriptor(handler),), leases=leases)
    service.create(**_create_kwargs())
    with pytest.raises(RuntimeError, match="injected crash"):
        service.turn(
            INV,
            task_contract=_contract(revision=2),
            expected_working_set_revision=1,
            idempotency_key="turn-recovery-crash-0001",
        )
    assert len(handler_calls) == 1
    before = service.store.current_working_set(INV)
    assert before is not None
    assert before.coverage_cube["observation_ids"] == []
    assert before.budget_ledger["entries"] == []

    recovered_service = _service(db, runner, tools=(_descriptor(handler),), leases=leases)
    rebuilt = recovered_service.rebuild(INV)
    assert rebuilt.replayed_events >= 4
    assert rebuilt.side_effect_replays == 0
    assert len(handler_calls) == 1
    recovered = recovered_service.store.current_working_set(INV)
    assert recovered is not None
    assert recovered.revision > before.revision
    assert recovered.coverage_cube["observation_ids"] == ["cov_recovered_once"]
    assert [entry["entry_id"] for entry in recovered.budget_ledger["entries"]] == ["cost_recovered_once"]
    assert recovered.evidence_graph_ref.revision > before.evidence_graph_ref.revision
    cursor = recovered.trace_cursor.last_seq

    for _ in range(10):
        replay = recovered_service.rebuild(INV)
        assert replay.replayed_events == 0
        assert replay.working_set_revision == recovered.revision
        assert len(handler_calls) == 1
    assert len(recovered_service.store.list_working_sets(INV)) == len(service.store.list_working_sets(INV))

    resumed = recovered_service.resume(
        INV,
        expected_working_set_revision=recovered.revision,
        idempotency_key="resume-after-crash-0001",
    )
    assert resumed.session["status"] == "queued"
    assert resumed.replayed_events == 0
    assert resumed.side_effect_replays == 0
    assert len(handler_calls) == 1
    assert resumed.trace_ref["last_seq"] > cursor
    before_resume_replay = run_events.read_trace(db, **OWNER, trace_id=resumed.trace_ref["trace_id"])
    for _ in range(10):
        again = recovered_service.resume(
            INV,
            expected_working_set_revision=recovered.revision,
            idempotency_key="resume-after-crash-0001",
        )
        assert again.session == resumed.session
    assert run_events.read_trace(db, **OWNER, trace_id=resumed.trace_ref["trace_id"]) == before_resume_replay
    assert len(handler_calls) == 1

    # Retrying the original failed turn must reconcile, never execute the handler again.
    duplicate = recovered_service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key="turn-recovery-crash-0001",
    )
    assert duplicate.recovery_status == "replayed_incomplete"
    assert len(handler_calls) == 1
    assert len(runner_calls) == 1


def test_reentry_wall_budget_stops_gracefully_with_time_limit_reached(tmp_path: Path) -> None:
    db = Database(tmp_path / "wall-budget.db")
    calls = []

    def runner(context: Any) -> SessionTurnResult:
        calls.append(context.reentry)
        return SessionTurnResult(
            evidence_graph=stop_fixtures._evidence_graph(
                verifications=stop_fixtures._verification(unsupported_layer="content"),
            ),
        )

    service = _service(db, runner, reentry_wall_budget_s=0.0)
    service.create(**_create_kwargs(hypothesis_set=_hypotheses("reopen")))
    result = service.turn(
        INV,
        task_contract=_contract(revision=2),
        expected_working_set_revision=1,
        idempotency_key="turn-wall-budget-stop-0001",
    )
    assert calls == [0]
    assert result.stop_status == "partial"
    assert result.stop_decision is not None
    assert "time_limit_reached" in result.stop_decision.reason_codes
    assert Q_ROOT in result.reopened_question_ids
