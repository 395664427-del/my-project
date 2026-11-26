"""043 T056/T057: ReAct stop proposals, bounded reopen and late isolation.

These are offline mechanism tests.  The fake model can only *propose* stopping;
``StopPolicy`` and the current WorkingSet/EvidenceGraph decide the outcome.  Every
re-entry calls the same HarnessRuntime through SessionRuntimeAdapter; there is no
second planner, verifier executor, or one-shot unsupported-claim filter.
"""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from panoptes.agent import run_events
from panoptes.agent.harness import HarnessBudget, HarnessRequest, HarnessResult, HarnessRuntime
from panoptes.agent.session.errors import SessionError
from panoptes.agent.session.invocation import ToolDescriptor
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.service import InvestigationSession, SessionTurnResult
from panoptes.agent.session.stop import StopPolicy
from panoptes.platform.db import Database
from panoptes.platform.modelconfig import Resolved

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tests.integration import test_session_runtime_adapter as runtime_fixtures  # noqa: E402
from tests.integration import test_session_service as service_fixtures  # noqa: E402
from tests.unit.session import test_stop_policy as stop_fixtures  # noqa: E402

INV = service_fixtures.INV
Q_ROOT = service_fixtures.Q_ROOT


@pytest.fixture(autouse=True)
def _require_react_sdk() -> None:
    pytest.importorskip("openjiuwen")


class FakeProposeStopReAct(HarnessRuntime):
    """One fake ReAct loop whose final stop claim is only a tool proposal."""

    def __init__(
        self,
        *,
        proposal: Callable[[int], dict[str, Any]] | None = None,
        before_stop: Callable[[HarnessRequest, int], None] | None = None,
    ) -> None:
        super().__init__(SimpleNamespace(
            agent_runtime="openjiuwen",
            agent_concurrency=1,
            agent_verify_ssl=False,
        ))
        self.proposal = proposal or (lambda _reentry: {})
        self.before_stop = before_stop
        self.run_calls: list[HarnessRequest] = []
        self.proposals: list[dict[str, Any]] = []

    def run(self, request: HarnessRequest) -> HarnessResult:
        reentry = len(self.run_calls)
        self.run_calls.append(request)
        assert self.registry.require("assistant", "propose_stop").name == "propose_stop"
        if self.before_stop is not None:
            self.before_stop(request, reentry)
        raw = request.tools["propose_stop"]._func(
            idempotency_key=f"fake-stop-proposal-{reentry:04d}",
            stop_reason="goal_closed_low_gain",
            **self.proposal(reentry),
        )
        self.proposals.append(json.loads(raw))
        # A model-looking declaration is deliberately not an authoritative status.
        return HarnessResult(
            ok=True,
            text="模型自称完整回答 / model declares a complete answer",
            engine_path="openjiuwen.ReActAgent",
            run_id=request.run_id,
            usage={"input_tokens": 10, "output_tokens": 5},
        )


def _descriptor(handler: Any = None) -> ToolDescriptor:
    return ToolDescriptor(
        capability_id="inspect_video_window",
        capability_version="1.0.0",
        provider_id="builtin.test",
        provider_version="1.0.0",
        input_schema=runtime_fixtures._provider_schema("inspect_video_window"),
        handler=handler,
    )


def _service(
    db: Database,
    runner: Any = None,
    *,
    tools: tuple[ToolDescriptor, ...] = (),
    graph: Any = ...,
) -> InvestigationSession:
    return InvestigationSession(
        db,
        **service_fixtures.OWNER,
        tools=tools,
        turn_runner=runner,
        evidence_graph_loader=lambda _ref: (
            service_fixtures.stop_fixtures._evidence_graph() if graph is ... else graph
        ),
        config_hash=service_fixtures.CONFIG_HASH,
        max_reentries=2,
    )


def _create(
    service: InvestigationSession,
    **changes: Any,
) -> service_fixtures.SessionResult:
    if "hypothesis_set" in changes:
        changes["hypothesis_set"] = changes["hypothesis_set"].model_copy(
            update={"investigation_id": INV},
        )
    return service.create(**service_fixtures._create_kwargs(**changes))


def _adapter(
    service: InvestigationSession,
    fake: HarnessRuntime,
    current: Any,
    evidence_graph: Any,
) -> SessionRuntimeAdapter:
    ledger = service._restore_ledger(current.budget_ledger)
    wrapper = service._wrapper(
        investigation_id=INV,
        trace_id=current.trace_cursor.trace_id,
        run_id=current.trace_cursor.run_id,
        turn_id=f"turn_{INV}_react_stop",
        ledger=ledger,
    )
    return SessionRuntimeAdapter(
        fake,
        invocations=wrapper,
        working_set=current,
        stop_policy=StopPolicy(),
        working_set_writer=service._writer,
        evidence_graph_loader=lambda _ref: evidence_graph,
    )


def _run(adapter: SessionRuntimeAdapter, *, reentry: int = 0) -> Any:
    return adapter.run(
        query=str(reentry),
        system_prompt="Choose tools from observations; proposing a stop never proves completion.",
        model="fake-model",
        resolved=SimpleNamespace(api_key="test-key", base_url="http://fake.test/v1"),
    )


def _two_open_graph() -> Any:
    graph = stop_fixtures._graph(
        stop_fixtures._question(status="investigating"),
        stop_fixtures._question("q_child", parent_id="q_root", status="investigating"),
    )
    return graph.model_copy(update={"investigation_id": INV})


def _unsupported_graph() -> Any:
    return stop_fixtures._evidence_graph(
        verifications=stop_fixtures._verification(unsupported_layer="content"),
    )


@pytest.mark.parametrize(
    ("case", "expected_status", "expected_reason"),
    [
        ("empty_plan", "unknown", "question_graph_empty"),
        ("two_open", "partial", "required_questions_open"),
        ("missing_delivery", "partial", "required_delivery_incomplete"),
        ("budget_exhausted", "partial", "budget_limit_reached"),
        ("unsupported", "partial", "verification_rejected"),
        ("withdrawn", "partial", "evidence_withdrawn"),
    ],
)
def test_sc005_react_stop_proposal_never_overrides_policy(
    tmp_path: Path,
    case: str,
    expected_status: str,
    expected_reason: str,
) -> None:
    db = Database(tmp_path / f"sc005-{case}.db")
    kwargs: dict[str, Any] = {
        "hypothesis_set": service_fixtures._hypotheses("empty"),
    }
    if case == "two_open":
        kwargs["question_graph"] = _two_open_graph()
    if case == "missing_delivery":
        kwargs["delivery_state"] = service_fixtures._deliveries("missing")
    if case == "budget_exhausted":
        contract = service_fixtures._contract()
        limits = contract.budget_limits.model_copy(update={"model_calls": 0})
        kwargs["task_contract"] = contract.model_copy(update={"budget_limits": limits})
    service = _service(db)
    _create(service, **kwargs)
    current = service.store.current_working_set(INV)
    assert current is not None
    if case == "empty_plan":
        # Creation rejects an empty plan; this fail-closed read projection also
        # proves that a damaged/legacy empty graph cannot be closed by ReAct.
        current = current.model_copy(update={"question_graph": None})
    if case == "budget_exhausted":
        ledger = service._restore_ledger(current.budget_ledger)
        ledger._recompute()
        current = current.model_copy(update={"budget_ledger": ledger.snapshot()})
    graph = _unsupported_graph() if case == "unsupported" else stop_fixtures._evidence_graph()
    proposal = (
        (lambda _reentry: {"withdrawn_evidence_ids": ["obs_1"]})
        if case == "withdrawn"
        else (lambda _reentry: {})
    )
    fake = FakeProposeStopReAct(proposal=proposal)
    adapter = _adapter(service, fake, current, graph)

    result = _run(adapter)

    assert result.harness.ok
    assert result.stop_decision is not None
    assert result.stop_decision.status == expected_status
    assert result.stop_decision.status != "answered"
    assert expected_reason in result.stop_decision.reason_codes
    assert fake.proposals[-1]["status"] == expected_status
    assert fake.proposals[-1]["stop_reason"] == "goal_closed_low_gain"
    if case == "two_open":
        assert set(result.stop_decision.open_question_ids) == {"q_root", "q_child"}
    fake.shutdown()


def test_react_stop_policy_has_answered_and_blocked_controls(tmp_path: Path) -> None:
    for status, graph_status in (("answered", "satisfied"), ("blocked", "capability_blocked")):
        db = Database(tmp_path / f"control-{status}.db")
        service = _service(db)
        _create(
            service,
            question_graph=service_fixtures._graph(status=graph_status),
            hypothesis_set=service_fixtures._hypotheses("empty"),
        )
        current = service.store.current_working_set(INV)
        fake = FakeProposeStopReAct()
        result = _run(_adapter(service, fake, current, stop_fixtures._evidence_graph()))
        assert result.stop_decision is not None
        assert result.stop_decision.status == status
        assert result.stop_decision.answered is (status == "answered")
        fake.shutdown()


def test_empty_plan_is_rejected_before_any_session_or_react_side_effect(tmp_path: Path) -> None:
    db = Database(tmp_path / "empty-create.db")
    fake = FakeProposeStopReAct()
    service = _service(db, lambda _context: _run(_adapter(service, fake, None, None)))
    with pytest.raises(SessionError) as denied:
        _create(service, question_graph=None)
    assert denied.value.code == "question_graph_invalid"
    assert fake.run_calls == []
    assert dict(db.one("SELECT COUNT(*) AS n FROM investigations"))["n"] == 0
    fake.shutdown()


def _tool_envelope(key: str, reentry: int) -> dict[str, Any]:
    call = runtime_fixtures._model_call("inspect_video_window")
    envelope = json.loads(call["function"]["arguments"])
    envelope["idempotency_key"] = key
    envelope["why"] = {
        "zh": f"重入 {reentry} 需要当前窗口的新证据。",
        "en": f"Re-entry {reentry} needs new evidence from the current window.",
    }
    return envelope


@pytest.mark.parametrize("trigger", ["unsupported", "withdrawn", "critical_falsified"])
def test_reopen_reenters_same_session_react_with_budget_and_is_idempotent(
    tmp_path: Path,
    trigger: str,
) -> None:
    db = Database(tmp_path / f"reopen-react-{trigger}.db")
    handler_calls: list[int] = []
    adapters: list[SessionRuntimeAdapter] = []
    runner_reentries: list[int] = []
    budget_entries_at_entry: list[int] = []
    run_turn_ids: list[tuple[str, str]] = []

    def handler(_arguments: dict[str, Any]) -> Any:
        handler_calls.append(1)
        return runtime_fixtures._outcome(
            _descriptor(),
            tag=f"{trigger}-{len(handler_calls)}",
            suggested_next_tool=None,
            cost_kind="direct_model",
        )

    def before_stop(request: HarnessRequest, reentry: int) -> None:
        raw = request.tools["inspect_video_window"]._func(**_tool_envelope(
            f"{trigger}.tool.{reentry}.evidence",
            reentry,
        ))
        response = json.loads(raw)
        assert response["execution_status"] == "succeeded", response

    def proposal(reentry: int) -> dict[str, Any]:
        if reentry:
            return {}
        if trigger == "withdrawn":
            return {"withdrawn_evidence_ids": ["obs_1"]}
        if trigger == "critical_falsified":
            return {"critical_hypothesis_ids": ["hyp_primary"]}
        return {}

    fake = FakeProposeStopReAct(proposal=proposal, before_stop=before_stop)

    def runner(context: Any) -> Any:
        runner_reentries.append(context.reentry)
        budget_entries_at_entry.append(len(context.working_set.budget_ledger["entries"]))
        run_turn_ids.append((context.run_id, context.turn_id))
        graph = _unsupported_graph() if trigger == "unsupported" and context.reentry == 0 \
            else stop_fixtures._evidence_graph()
        adapter = SessionRuntimeAdapter(
            fake,
            invocations=context.invocations,
            working_set=context.working_set,
            stop_policy=StopPolicy(),
            working_set_writer=context.working_set_writer,
            evidence_graph_loader=lambda _ref: graph,
        )
        adapters.append(adapter)
        result = _run(adapter, reentry=context.reentry)
        if context.reentry == 0:
            return result
        return SessionTurnResult(
            working_set=result.working_set,
            updates={"question_graph": service_fixtures._closed_revision(
                context.working_set.question_graph,
            )},
            evidence_graph=result.evidence_graph,
            stop_kwargs=result.stop_kwargs,
        )

    service = _service(db, runner, tools=(_descriptor(handler),))
    hypothesis_kind = "critical" if trigger == "critical_falsified" else "reopen"
    created = _create(service, hypothesis_set=service_fixtures._hypotheses(hypothesis_kind))
    turn_kwargs = {
        "task_contract": service_fixtures._contract(revision=2),
        "expected_working_set_revision": created.working_set_revision,
        "idempotency_key": f"turn-{trigger}-react-reentry-0001",
    }

    first = service.turn(INV, **turn_kwargs)

    assert first.stop_status == "answered"
    assert runner_reentries == [0, 1]
    assert len(fake.run_calls) == 2
    assert len({context_run for context_run, _turn in run_turn_ids}) == 1
    assert len({context_turn for _run, context_turn in run_turn_ids}) == 1
    assert first.investigation_id == INV
    assert Q_ROOT in first.reopened_question_ids
    assert first.session["working_set"]["question_graph"]["questions"][0]["status"] == "satisfied"
    assert budget_entries_at_entry[0] == 0
    assert budget_entries_at_entry[1] >= 1, "the reopened ReAct inherits prior real cost"
    assert len(first.session["working_set"]["budget_ledger"]["entries"]) == 2
    assert len(handler_calls) == 2
    assert all(adapter.stop_decision is not None for adapter in adapters)
    commands = [
        event["payload"]["changes"]["session_service"]["command"]
        for event in run_events.read_trace(db, **service_fixtures.OWNER, trace_id=first.trace_ref["trace_id"])
        if event["event_type"] == "revised"
        and "session_service" in event["payload"].get("changes", {})
    ]
    assert commands.count("reentry") == 1
    assert commands.count("turn_completed") == 1
    assert dict(db.one("SELECT COUNT(*) AS n FROM agent_runs"))["n"] == 0

    before = run_events.read_trace(db, **service_fixtures.OWNER, trace_id=first.trace_ref["trace_id"])
    for _ in range(10):
        replay = service.turn(INV, **turn_kwargs)
        assert replay.session == first.session
        assert replay.stop_status == "answered"
    assert len(fake.run_calls) == 2
    assert len(handler_calls) == 2
    assert run_events.read_trace(db, **service_fixtures.OWNER, trace_id=first.trace_ref["trace_id"]) == before
    fake.shutdown()


class _StopProposalHttpModel:
    """Minimal OpenAI-compatible server for the real HarnessRuntime path."""

    def __init__(self) -> None:
        self.bodies: list[dict[str, Any]] = []
        self.decisions: list[dict[str, Any]] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                fake.bodies.append(body)
                tool_messages = [item for item in body.get("messages", []) if item.get("role") == "tool"]
                if not tool_messages:
                    message = {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "fake_stop_proposal",
                            "type": "function",
                            "function": {
                                "name": "propose_stop",
                                "arguments": json.dumps({
                                    "idempotency_key": "http-stop-proposal-0001",
                                    "stop_reason": "goal_closed_low_gain",
                                }),
                            },
                        }],
                    }
                    finish = "tool_calls"
                else:
                    decision = json.loads(tool_messages[-1]["content"])
                    fake.decisions.append(decision)
                    message = {
                        "role": "assistant",
                        "content": f"model observed policy status={decision['status']}",
                    }
                    finish = "stop"
                response = {
                    "id": "chatcmpl-stop-proposal",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "fake-model",
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                }
                raw = json.dumps(response).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        return Handler

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def test_real_harness_tool_policy_executes_stop_proposal_in_same_react(tmp_path: Path) -> None:
    db = Database(tmp_path / "real-harness-stop.db")
    service = _service(db)
    _create(service, hypothesis_set=service_fixtures._hypotheses("empty"))
    current = service.store.current_working_set(INV)
    http = _StopProposalHttpModel()
    harness = runtime_fixtures._harness()
    try:
        adapter = _adapter(service, harness, current, stop_fixtures._evidence_graph())
        result = adapter.run(
            query="closed investigation",
            system_prompt="Propose stopping when ready; only the policy decision is authoritative.",
            model="fake-model",
            resolved=Resolved(
                source="test",
                base_url=http.base_url,
                api_key="test-key",
                fast_model="fake-model",
                strong_model="fake-model",
                models=["fake-model"],
                vision=True,
            ),
            budget=HarnessBudget(max_iterations=3, max_tool_calls=2, timeout_s=20),
        )
        assert result.harness.ok, result.harness.error
        assert result.stop_decision is not None
        assert result.stop_decision.status == "answered"
        assert [item["status"] for item in http.decisions] == ["answered"]
        assert len(http.bodies) == 2, "one proposal turn and one final answer, no pre-planner"
        assert [item["tool"] for item in result.harness.tool_trace] == ["propose_stop"]
        assert dict(db.one("SELECT COUNT(*) AS n FROM agent_runs"))["n"] == 0
    finally:
        harness.shutdown()
        http.close()


def test_stop_proposal_rejects_model_status_and_replays_idempotently(tmp_path: Path) -> None:
    db = Database(tmp_path / "stop-proposal-idempotency.db")
    service = _service(db)
    _create(service, hypothesis_set=service_fixtures._hypotheses("empty"))
    current = service.store.current_working_set(INV)
    fake = FakeProposeStopReAct()
    adapter = _adapter(service, fake, current, stop_fixtures._evidence_graph())
    tool = adapter.harness_tools()["propose_stop"]

    forced = json.loads(tool._func(
        idempotency_key="forced-answer-0001",
        stop_reason="goal_closed_low_gain",
        status="answered",
    ))
    assert forced["error"] == "stop_proposal_rejected"
    assert forced["code"] == "invalid_stop_proposal"
    assert adapter.stop_decision is None

    first = json.loads(tool._func(
        idempotency_key="idem-stop-proposal-0001",
        stop_reason="goal_closed_low_gain",
    ))
    replay = json.loads(tool._func(
        idempotency_key="idem-stop-proposal-0001",
        stop_reason="goal_closed_low_gain",
    ))
    conflict = json.loads(tool._func(
        idempotency_key="idem-stop-proposal-0001",
        stop_reason="user_requested_stop",
    ))
    assert first["status"] == replay["status"] == "answered"
    assert first["idempotent_replay"] is False
    assert replay["idempotent_replay"] is True
    assert conflict["error"] == "stop_proposal_rejected"
    assert conflict["code"] == "idempotency_conflict"
    fake.shutdown()


def test_no_progress_is_advisory_until_react_proposes_stop(tmp_path: Path) -> None:
    db = Database(tmp_path / "no-progress-react.db")

    def handler(_arguments: dict[str, Any]) -> Any:
        tag = len(handler.calls)
        handler.calls.append(1)
        return runtime_fixtures._outcome(
            _descriptor(),
            tag=f"duplicate-{tag}",
            suggested_next_tool=None,
            cost_kind="direct_model",
        )

    handler.calls = []
    service = _service(db, tools=(_descriptor(handler),))
    _create(service, hypothesis_set=service_fixtures._hypotheses("empty"))
    current = service.store.current_working_set(INV)
    fake = FakeProposeStopReAct()
    adapter = _adapter(service, fake, current, stop_fixtures._evidence_graph())
    tools = adapter.harness_tools()

    assessments = []
    for index in range(6):
        response = json.loads(tools["inspect_video_window"]._func(**_tool_envelope(
            f"no-progress.tool.{index}.duplicate",
            0,
        )))
        assert response["execution_status"] == "succeeded", response
        assessments.append(response["progress"])
        assert adapter.stop_decision is None, "progress detection never terminates the loop itself"

    assert assessments[0]["consecutive_no_gain"] == 0
    assert assessments[1]["consecutive_no_gain"] == 1
    assert assessments[1]["recovery_recommended"] is None
    assert assessments[2]["recovery_recommended"] == "change_window"
    assert assessments[3]["recovery_recommended"] == "change_method"
    assert assessments[4]["recovery_recommended"] == "backtrack"
    assert assessments[-1]["recovery_recommended"] == "stop"
    assert assessments[-1]["consecutive_no_gain"] == 5

    result = _run(adapter)
    assert result.stop_decision is not None
    assert result.stop_decision.status == "partial"
    assert "no_progress_stop" in result.stop_decision.reason_codes
    assert result.stop_decision.no_progress is not None
    assert result.stop_decision.no_progress.consecutive_no_gain == 5
    assert result.stop_decision.continue_investigation is False
    fake.shutdown()


def test_cancelled_reentry_late_result_is_quarantined_and_duplicate_does_not_reexecute(
    tmp_path: Path,
) -> None:
    db = Database(tmp_path / "cancel-reopened-react.db")
    fake: FakeProposeStopReAct
    adapters: list[SessionRuntimeAdapter] = []
    handler_calls: list[int] = []
    run_ids: list[str] = []

    def handler(_arguments: dict[str, Any]) -> Any:
        handler_calls.append(1)
        revision = service.store.get_session(INV)["working_set_revision"]
        service.cancel(
            INV,
            expected_working_set_revision=revision,
            idempotency_key="cancel-reopened-react-0001",
        )
        return runtime_fixtures._outcome(
            _descriptor(),
            tag="cancelled-reentry-late",
            suggested_next_tool=None,
            cost_kind="direct_model",
        )

    def before_stop(request: HarnessRequest, reentry: int) -> None:
        if reentry == 1:
            raw = request.tools["inspect_video_window"]._func(**_tool_envelope(
                "cancelled.reentry.tool.late",
                reentry,
            ))
            assert json.loads(raw)["execution_status"] == "late_rejected"

    fake = FakeProposeStopReAct(before_stop=before_stop)

    def runner(context: Any) -> Any:
        run_ids.append(context.run_id)
        graph = _unsupported_graph() if context.reentry == 0 else stop_fixtures._evidence_graph()
        adapter = SessionRuntimeAdapter(
            fake,
            invocations=context.invocations,
            working_set=context.working_set,
            stop_policy=StopPolicy(),
            working_set_writer=context.working_set_writer,
            evidence_graph_loader=lambda _ref: graph,
        )
        adapters.append(adapter)
        return _run(adapter, reentry=context.reentry)

    service = _service(db, runner, tools=(_descriptor(handler),))
    created = _create(service, hypothesis_set=service_fixtures._hypotheses("reopen"))
    turn_kwargs = {
        "task_contract": service_fixtures._contract(revision=2),
        "expected_working_set_revision": created.working_set_revision,
        "idempotency_key": "turn-cancel-reopened-react-0001",
    }
    result = service.turn(INV, **turn_kwargs)

    assert result.session["status"] == "cancelled"
    assert result.recovery_status == "cancelled"
    assert len(fake.run_calls) == 2
    assert len(set(run_ids)) == 1
    assert len(handler_calls) == 1
    current = service.store.current_working_set(INV)
    assert current is not None
    assert current.coverage_cube["observation_ids"] == []
    assert current.budget_ledger["entries"] == []
    projection = run_events.trace_projection(db, **service_fixtures.OWNER, trace_id=result.trace_ref["trace_id"])
    assert projection["observations"] == []
    assert projection["coverage_delta"] == []
    assert len(projection["unmerged_coverage"]) == 1
    assert len(projection["quarantined_evidence_refs"]) == 1
    assert [entry["entry_id"] for entry in projection["audit_only_cost_entries"]] == [
        "cost_cancelled-reentry-late_inspect_video_window_direct_model",
    ]
    progress = adapters[-1].progress_assessments[-1]
    assert progress.accepted is False
    assert progress.consecutive_no_gain == 0

    before = len(projection["events"])
    for _ in range(10):
        replay = service.turn(INV, **turn_kwargs)
        assert replay.session["status"] == "cancelled"
        assert replay.recovery_status == "cancelled"
    assert len(fake.run_calls) == 2
    assert len(handler_calls) == 1
    assert len(run_events.read_trace(db, **service_fixtures.OWNER, trace_id=result.trace_ref["trace_id"])) == before
    fake.shutdown()
