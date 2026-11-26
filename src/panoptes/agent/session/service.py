"""043 T020 InvestigationSession lifecycle facade.

The facade composes the already implemented T013 store, T016 ledger, T017
invocation/lease wrapper, T018 ReAct adapter and T019 stop policy.  It has no
planner, model call, event table, event enum, sequence allocator, trace writer or
second state/cost authority.  Every fact is appended through 041; every mutable
WorkingSet write goes through the store's revision CAS.

Trace-first recovery is deliberate: a service command can commit before its CAS.
``rebuild`` therefore starts at the last consistent snapshot, consumes only
041 ``after_seq`` pages, and replays projections without invoking a provider.
Invocation results from an old revision or a cancelled session can only be
late-rejected and audit-only; their evidence and coverage never enter WorkingSet.
"""
from __future__ import annotations

import copy
import hashlib
import time
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import Field, ValidationError

from ...evidence.graph import EvidenceGraph
from ...platform.db import Database
from .. import run_events
from .budget import BudgetLedger
from .contracts import (
    QuestionGraph,
    Reason,
    SessionContractModel,
    TaskContract,
)
from .errors import SessionError
from .extensions import bind_invocation, descriptor_available, ensure_descriptor_active
from .invocation import (
    ExecutionLeaseStore,
    ExecutionOutcome,
    InMemoryExecutionLeaseStore,
    InvocationError,
    PlanRequest,
    ToolDescriptor,
    ToolInvocationWrapper,
)
from .runtime import ToolObservationHook
from .state import (
    Compression,
    CountSemantics,
    DeliveryState,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from .stop import StopDecision, StopPolicy, apply_reopen
from .store import InvestigationSessionStore, RevisionConflict

_PRODUCER = {"component": "investigation-session-service", "version": "1.0.0"}
_ORIGIN = {
    "kind": "runtime",
    "source": "runtime",
    "source_id": None,
    "source_run_id": None,
    "source_seq": None,
    "migration_id": None,
    "losses": [],
}
_COMMAND_FIELD = "session_service"
_TERMINAL_INVOCATIONS = {"succeeded", "failed", "cancelled", "late_rejected"}
_ACCEPTED_INVOCATIONS = {"succeeded", "failed"}


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _json(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {str(key): _json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(item) for item in value]
    return copy.deepcopy(value)


def _key(value: str) -> str:
    key = str(value or "").strip()
    if len(key) < 8:
        raise SessionError("idempotency_key_required")
    return key


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()[:24]


def _reason(code: str, zh: str, en: str) -> dict[str, Any]:
    return {"code": code, "text": {"zh": zh, "en": en}, "evidence_refs": []}


def _effective_reentry_wall_s(explicit: float | None, contract_wall_s: float | None) -> float:
    """052 T027：复核重入墙钟预算随合同墙钟缩放。

    - 显式传参（含单测注入小超时）严格优先；
    - 未指定时取 ``max(370.0, contract_wall_s × 0.85)``——050 预算翻倍后
      high/medium(960s)→816s、max/long(3000s)→2550s，重入不再被固定 370s
      拦死（交通 544s 触发复核重入即被旧值锁死的实测）。
    """
    if explicit is not None:
        return max(0.0, float(explicit))
    wall = float(contract_wall_s or 0.0)
    return max(370.0, wall * 0.85)


class SourceRef(SessionContractModel):
    """The schema-level source identity; duplicate hashes are not independent."""

    source_id: str
    content_hash: str = Field(min_length=8)
    timebase_id: str
    timebase_version: str
    media_kind: str
    duplicate_of: str | None
    independence_group_id: str


@dataclass(frozen=True)
class SessionTurnResult:
    """One result from the caller-supplied *same* ReAct runtime.

    ``updates`` contains only ordinary WorkingSet domain changes.  The facade
    supplies the committed trace cursor and CAS; a runner never writes a head.
    ``evidence_graph`` and ``stop_kwargs`` are inputs to T019, not a stop verdict.
    """

    working_set: WorkingSet | None = None
    updates: Mapping[str, Any] = field(default_factory=dict)
    evidence_graph: EvidenceGraph | None = None
    stop_kwargs: Mapping[str, Any] = field(default_factory=dict)
    execution_outcome: ExecutionOutcome | None = None
    #: T170: the HarnessResult of the single ReAct turn, when the caller ran one
    #: through the SessionRuntimeAdapter.  ``core._reply_from_runtime`` reads it
    #: to project the user-visible answer; without it the Session path could
    #: execute but never answer.
    harness: Any = None
    multi_reply: Any = None


@dataclass
class SessionTurnContext:
    """Dependencies for one entry into the existing ReAct execution loop."""

    investigation_id: str
    run_id: str
    turn_id: str
    working_set: WorkingSet
    invocations: ToolInvocationWrapper
    ledger: BudgetLedger
    reentry: int
    _cancelled: Callable[[], bool]
    _writer: Callable[[WorkingSet, WorkingSet], WorkingSet]
    source_request: Any = None
    task_contract: TaskContract | None = None
    reopen_feedback: tuple[dict[str, Any], ...] = ()
    prior_evidence_graph: EvidenceGraph | None = None

    def cancelled(self) -> bool:
        return bool(self._cancelled())

    def working_set_writer(self, previous: WorkingSet, candidate: WorkingSet) -> WorkingSet:
        return self._writer(previous, candidate)


@dataclass(frozen=True)
class SessionResult:
    """A schema session plus non-authoritative lifecycle/read metadata."""

    session: dict[str, Any]
    stop_decision: StopDecision | None = None
    replayed_events: int = 0
    side_effect_replays: int = 0
    recovery_status: str | None = None
    reopened_question_ids: tuple[str, ...] = ()
    audit_only_cost_entries: tuple[dict[str, Any], ...] = ()
    unmerged_coverage: tuple[dict[str, Any], ...] = ()
    quarantined_evidence_refs: tuple[dict[str, Any], ...] = ()
    multisource: dict[str, Any] | None = None

    @property
    def investigation_id(self) -> str:
        return self.session["investigation_id"]

    @property
    def run_id(self) -> str:
        return self.session["run_id"]

    @property
    def turn_id(self) -> str:
        return self.session["turn_id"]

    @property
    def working_set_revision(self) -> int:
        return int(self.session["working_set"]["revision"])

    @property
    def trace_ref(self) -> dict[str, Any]:
        return self.session["trace_ref"]

    @property
    def stop_status(self) -> str | None:
        return self.stop_decision.status if self.stop_decision is not None else None

    def to_dict(self) -> dict[str, Any]:
        """Return the API projection; ``session`` alone is the strict JSON Schema."""

        result = {
            "session": copy.deepcopy(self.session),
            "stop_status": self.stop_status,
            "stop_decision": (
                self.stop_decision.model_dump(mode="json") if self.stop_decision is not None else None
            ),
            "replayed_events": self.replayed_events,
            "side_effect_replays": self.side_effect_replays,
            "recovery_status": self.recovery_status,
            "reopened_question_ids": list(self.reopened_question_ids),
            "audit_only_cost_entries": copy.deepcopy(list(self.audit_only_cost_entries)),
            "unmerged_coverage": copy.deepcopy(list(self.unmerged_coverage)),
            "quarantined_evidence_refs": copy.deepcopy(list(self.quarantined_evidence_refs)),
        }
        if self.multisource is not None:
            result["multisource"] = copy.deepcopy(self.multisource)
        return result


class TurnRunner(Protocol):
    def __call__(self, context: SessionTurnContext) -> SessionTurnResult | Mapping[str, Any] | Any: ...


class _CancelFenceWrapper(ToolInvocationWrapper):
    """T017 plus a session-level cancellation fence; no new execution policy."""

    def __init__(self, *args: Any, cancelled: Callable[[], bool], **kwargs: Any) -> None:
        self._session_cancelled = cancelled
        super().__init__(*args, **kwargs)

    def _guard_extension(self, capability_id: str) -> None:
        descriptor = self.tools.get(capability_id)
        if descriptor is not None:
            ensure_descriptor_active(descriptor)

    def plan(self, request: PlanRequest | Mapping[str, Any]) -> dict[str, Any]:
        if self._session_cancelled():
            raise InvocationError("invocation_cancelled")
        capability_id = request.capability_id if isinstance(request, PlanRequest) else str(request["capability_id"])
        self._guard_extension(capability_id)
        return super().plan(request)

    def plan_many(self, requests: Iterable[PlanRequest | Mapping[str, Any]]) -> list[dict[str, Any]]:
        if self._session_cancelled():
            raise InvocationError("invocation_cancelled")
        normalized = list(requests)
        for request in normalized:
            capability_id = request.capability_id if isinstance(request, PlanRequest) else str(request["capability_id"])
            self._guard_extension(capability_id)
        return super().plan_many(normalized)

    def execute(self, invocation_id: str, **kwargs: Any) -> dict[str, Any]:
        if self._session_cancelled():
            view = self._view(invocation_id)
            if view["execution_status"] not in _TERMINAL_INVOCATIONS:
                current = int(kwargs.get("current_working_set_revision") or view["working_set_revision"])
                return self.cancel(invocation_id, current_working_set_revision=current)
            return self.get(invocation_id)
        planned = self._planned(invocation_id)
        capability_id = str(planned["payload"]["capability"]["capability_id"])
        self._guard_extension(capability_id)
        context = self._context(
            invocation_id,
            gap_kind=kwargs.get("gap_kind"),
            hypothesis_id=kwargs.get("hypothesis_id"),
            spend_policy=kwargs.get("spend_policy"),
        )
        with bind_invocation(
            invocation_id=invocation_id,
            question_id=context.request.question_id,
            idempotency_key=planned["idempotency_key"],
            coverage_intent=planned["payload"]["coverage_intent"][0],
            investigation_id=self.investigation_id,
            working_set_revision=planned["working_set_revision"],
        ):
            return super().execute(invocation_id, **kwargs)

    def _late_reason(self, invocation_id: str, lease: Any, supplied_revision: int | None) -> str | None:
        if self._session_cancelled():
            return "rejected_cancelled"
        planned = self._planned(invocation_id)
        capability_id = str(planned["payload"]["capability"]["capability_id"])
        descriptor = self.tools.get(capability_id)
        if descriptor is not None and not descriptor_available(descriptor):
            return "rejected_superseded"
        return super()._late_reason(invocation_id, lease, supplied_revision)


@dataclass
class _ActiveTurn:
    run_id: str
    turn_id: str
    invocations: ToolInvocationWrapper
    cancelled: bool = False


class InvestigationSession:
    """The only lifecycle facade; all model execution remains in ``turn_runner``."""

    def __init__(
        self,
        db: Database | InvestigationSessionStore,
        *,
        tenant_id: str | None = None,
        user_id: str | None = None,
        tools: Iterable[ToolDescriptor] = (),
        turn_runner: TurnRunner | None = None,
        evidence_graph_loader: Callable[[EvidenceGraphRef], EvidenceGraph | None] | None = None,
        lease_store: ExecutionLeaseStore | None = None,
        config_hash: str = "investigation-session@1",
        clock: Callable[[], str] | None = None,
        max_reentries: int = 1,
        reentry_wall_budget_s: float | None = None,
        cancellation_provider: Callable[[str], bool] | None = None,
    ) -> None:
        if isinstance(db, InvestigationSessionStore):
            self.store = db
            self.db = db.db
        else:
            if not tenant_id or not user_id:
                raise ValueError("tenant_id and user_id are required")
            self.db = db
            self.store = InvestigationSessionStore(db, tenant_id=tenant_id, user_id=user_id)
        self.tenant_id = self.store.tenant_id
        self.user_id = self.store.user_id
        self.tools = tuple(tools)
        if len({item.capability_id for item in self.tools}) != len(self.tools):
            raise ValueError("duplicate capability_id")
        self.turn_runner = turn_runner
        self.evidence_graph_loader = evidence_graph_loader or (lambda _ref: None)
        self.leases = lease_store or InMemoryExecutionLeaseStore()
        if not config_hash:
            raise ValueError("config_hash is required")
        self.config_hash = config_hash
        self.clock = clock or _now
        if isinstance(max_reentries, bool) or not isinstance(max_reentries, int) or max_reentries < 0:
            raise ValueError("max_reentries must be a non-negative integer")
        self.max_reentries = max_reentries
        # 052 T027：显式传参（含单测注入小超时）严格优先；None = 未指定，由 _drive
        # 按合同墙钟动态缩放（见 _effective_reentry_wall_s）。
        self._explicit_reentry_wall_s = (
            None if reentry_wall_budget_s is None
            else max(0.0, float(reentry_wall_budget_s))
        )
        self.reentry_wall_budget_s = self._explicit_reentry_wall_s
        self._cancellation_provider = cancellation_provider
        self._active: dict[str, _ActiveTurn] = {}

    def with_cancellation_provider(
        self,
        provider: Callable[[str], bool],
    ) -> InvestigationSession:
        """Bind a job's durable cancellation flag without sharing mutable turn state.

        The returned facade reuses the same store, tools, ReAct runner, ledger
        projection, invocation leases and 041 trace.  Only its short-lived active
        turn registry is new.  Production runners use this instead of monkeypatching
        a shared service or maintaining a second cancellation ledger.
        """

        return InvestigationSession(
            self.store,
            tools=self.tools,
            turn_runner=self.turn_runner,
            evidence_graph_loader=self.evidence_graph_loader,
            lease_store=self.leases,
            config_hash=self.config_hash,
            clock=self.clock,
            max_reentries=self.max_reentries,
            reentry_wall_budget_s=self.reentry_wall_budget_s,
            cancellation_provider=provider,
        )

    def _cancel_requested(self, investigation_id: str) -> bool:
        return bool(
            self._cancellation_provider is not None
            and self._cancellation_provider(investigation_id)
        )

    # ------------------------------------------------------------------ helpers

    def _events(self, trace_id: str) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        after = 0
        while True:
            page = run_events.read_trace(
                self.db,
                self.tenant_id,
                self.user_id,
                trace_id,
                after_seq=after,
                limit=1000,
            )
            if not page:
                return result
            result.extend(page)
            after = int(page[-1]["seq"])
            if len(page) < 1000:
                return result

    @staticmethod
    def _service_data(event: Mapping[str, Any]) -> dict[str, Any] | None:
        if event.get("event_type") != "revised":
            return None
        changes = event.get("payload", {}).get("changes", {})
        value = changes.get(_COMMAND_FIELD) if isinstance(changes, Mapping) else None
        return dict(value) if isinstance(value, Mapping) else None

    def _commands(self, trace_id: str, *, kind: str | None = None) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        result = []
        for event in self._events(trace_id):
            data = self._service_data(event)
            if data is not None and (kind is None or data.get("command") == kind):
                result.append((event, data))
        return result

    def _command(
        self,
        trace_id: str,
        key: str,
        *,
        kinds: tuple[str, ...],
    ) -> tuple[dict[str, Any], dict[str, Any]] | None:
        matches = [
            (event, data)
            for event, data in self._commands(trace_id)
            if data.get("idempotency_key") == key and data.get("command") in kinds
        ]
        return matches[-1] if matches else None

    @staticmethod
    def _check_command(command: tuple[dict[str, Any], dict[str, Any]], request_hash: str) -> None:
        if command[1].get("request_hash") != request_hash:
            raise SessionError("idempotency_conflict", status=409)

    def _trace_id(self, investigation_id: str) -> str:
        head = self.store.get_session(investigation_id)
        raw = head.get("trace_ref") or {}
        if not raw.get("trace_id"):
            from .store import TraceUpstreamUnavailable

            raise TraceUpstreamUnavailable()
        return str(raw["trace_id"])

    def _base_event(
        self,
        event_type: str,
        *,
        trace_id: str,
        run_id: str,
        turn_id: str,
        working_set_revision: int,
        idempotency_key: str,
        caused_by_event_id: str | None,
        payload: dict[str, Any],
        occurred_at: str | None = None,
    ) -> dict[str, Any]:
        return {
            "schema_version": run_events.TRACE_CONTRACT_VERSION,
            "trace_id": trace_id,
            "event_type": event_type,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "run_id": run_id,
            "turn_id": turn_id,
            "invocation_id": None,
            "parent_invocation_id": None,
            "working_set_revision": working_set_revision,
            "idempotency_key": idempotency_key,
            "occurred_at": occurred_at or self.clock(),
            "caused_by_event_id": caused_by_event_id,
            "producer": copy.deepcopy(_PRODUCER),
            "origin": copy.deepcopy(_ORIGIN),
            "payload": payload,
        }

    def _append(self, event: dict[str, Any]) -> dict[str, Any]:
        return run_events.append_trace_event(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            event=event,
        )

    def _append_service_command(
        self,
        *,
        trace_id: str,
        run_id: str,
        turn_id: str,
        working_set_revision: int,
        key: str,
        kind: str,
        data: Mapping[str, Any],
        cause: dict[str, Any],
        contract: TaskContract,
    ) -> dict[str, Any]:
        previous_commands = self._commands(trace_id)
        command_revision = len(previous_commands) + 1
        body = {
            "command": kind,
            "idempotency_key": key,
            "run_id": run_id,
            "turn_id": turn_id,
            "working_set_revision": working_set_revision,
            "command_revision": command_revision,
            **copy.deepcopy(dict(data)),
        }
        event = self._base_event(
            "revised",
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=working_set_revision,
            idempotency_key=f"session.{kind}.{key}",
            caused_by_event_id=cause["event_id"],
            payload={
                "subject": {"kind": "working_set", "id": trace_id},
                "from_revision": command_revision,
                "to_revision": command_revision + 1,
                "supersedes_event_ids": [cause["event_id"]],
                "reason": _reason(
                    f"session_{kind}",
                    "调查会话命令已追加，按 041 与 WorkingSet CAS 对账。",
                    "The session command was appended for 041/WorkingSet CAS reconciliation.",
                ),
                "evidence_refs": [{"kind": "artifact", "id": contract.task_contract_id}],
                "changes": {_COMMAND_FIELD: body},
                "as_of": self.clock(),
                "state_effect": "new_revision_only",
            },
        )
        appended = self._append(event)
        returned = self._service_data(appended)
        if returned != body:
            # Another writer won the same event idempotency key.  Its typed body,
            # not our occurred_at, decides whether the requests are equivalent.
            if returned is None or returned.get("request_hash") != body.get("request_hash"):
                raise SessionError("idempotency_conflict", status=409)
        return appended

    def _cursor(self, event: Mapping[str, Any]) -> TraceRef:
        return TraceRef.after_planned(
            trace_id=str(event["trace_id"]),
            run_id=str(event["run_id"]),
            last_event_id=str(event["event_id"]),
            last_seq=int(event["seq"]),
        )

    def _append_snapshot(
        self,
        previous: WorkingSet | None,
        candidate: WorkingSet,
        *,
        invocation_revision: int | None = None,
    ) -> WorkingSet:
        expected = previous.revision if previous is not None else 0
        return self.store.append_working_set(
            candidate,
            expected_parent_revision=expected,
            invocation_working_set_revision=invocation_revision,
        )

    def _next_snapshot(
        self,
        previous: WorkingSet,
        event: Mapping[str, Any],
        **changes: Any,
    ) -> WorkingSet:
        token = _digest(self.tenant_id, self.user_id, previous.investigation_id, "working-set")
        return previous.next_revision(
            trace_cursor=self._cursor(event),
            as_of=_dt(str(event["occurred_at"])),
            new_working_set_id=f"wrk_{token}_r{previous.revision + 1}",
            **changes,
        )

    def _writer(self, previous: WorkingSet, candidate: WorkingSet) -> WorkingSet:
        return self._append_snapshot(previous, candidate, invocation_revision=previous.revision)

    # ------------------------------------------------------------------ creation

    @staticmethod
    def _bootstrap_tool() -> ToolDescriptor:
        return ToolDescriptor(
            capability_id="session.bootstrap",
            capability_version="1.0.0",
            provider_id="builtin.session",
            provider_version="1.0.0",
            input_schema={
                "type": "object",
                "required": ["operation", "request_hash"],
                "properties": {
                    "operation": {"const": "initialize"},
                    "request_hash": {"type": "string", "minLength": 8},
                },
                "additionalProperties": False,
            },
            handler=None,
        )

    def _new_ledger(self, investigation_id: str, contract: TaskContract, *, token: str) -> BudgetLedger:
        limits = contract.budget_limits.model_dump(mode="python")
        return BudgetLedger(
            investigation_id,
            budget_ledger_id=f"bl_{token}",
            limits=limits,
            as_of=contract.created_at.isoformat(),
        )

    @staticmethod
    def _restore_ledger(snapshot: Mapping[str, Any]) -> BudgetLedger:
        """Restore T016's projection, without creating another cost source."""

        investigation_id = str(snapshot["investigation_id"])
        ledger = BudgetLedger(
            investigation_id,
            budget_ledger_id=str(snapshot["budget_ledger_id"]),
            limits={
                name: values.get("limit")
                for name, values in snapshot.get("limits", {}).items()
            },
            as_of=str(snapshot["as_of"]),
        )
        # T016 has no separate snapshot importer.  Restore its validated public
        # snapshot in place; subsequent writes still go only through consume/close.
        ledger.revision = int(snapshot["revision"])
        ledger.status = str(snapshot["status"])
        ledger.balance_state = str(snapshot["balance_state"])
        ledger.stopped_by_budget = bool(snapshot["stopped_by_budget"])
        ledger._entries = copy.deepcopy(list(snapshot.get("entries", [])))
        ledger._expansions = copy.deepcopy(list(snapshot.get("expansions", [])))
        ledger._degradations = copy.deepcopy(list(snapshot.get("degradations", [])))
        events: dict[str, list[dict[str, Any]]] = {}
        for entry in ledger._entries:
            events.setdefault(str(entry["trace_event_id"]), []).append(copy.deepcopy(entry))
        ledger._events = events
        return ledger

    def _wrapper(
        self,
        *,
        investigation_id: str,
        trace_id: str,
        run_id: str,
        turn_id: str,
        ledger: BudgetLedger,
        bootstrap: bool = False,
    ) -> _CancelFenceWrapper:
        def cancelled() -> bool:
            active = self._active.get(investigation_id)
            if active is not None and active.cancelled:
                return True
            if self._cancel_requested(investigation_id):
                return True
            return self.store.get_session(investigation_id)["status"] in {"cancelling", "cancelled"}

        return _CancelFenceWrapper(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            investigation_id=investigation_id,
            tools=(self._bootstrap_tool(),) if bootstrap else self.tools,
            config_hash=self.config_hash,
            ledger=ledger,
            lease_store=self.leases,
            revision_provider=lambda: self.store.get_session(investigation_id)["working_set_revision"],
            clock=self.clock,
            cancelled=cancelled,
        )

    def _initial_snapshot(
        self,
        *,
        investigation_id: str,
        contract: TaskContract,
        graph: QuestionGraph,
        source_refs: tuple[SourceRef, ...],
        fingerprints: tuple[Fingerprint, ...] | None,
        entity_graph: Any,
        hypothesis_set: Any,
        delivery_state: DeliveryState | None,
        coverage_cube: Mapping[str, Any] | None,
        ledger: BudgetLedger,
        cursor: TraceRef,
        occurred_at: str,
        prompt_version: str,
    ) -> WorkingSet:
        token = _digest(self.tenant_id, self.user_id, investigation_id, "initial")
        at = _dt(occurred_at)
        if fingerprints is None:
            fingerprints = tuple(
                Fingerprint(
                    source_id=source.source_id,
                    content_hash=source.content_hash,
                    timebase_version=source.timebase_version,
                    index_version="none",
                    criteria_version=contract.evidence_policy.version,
                    model_profile_id=contract.preferences.model_profile_id,
                    tool_versions=(
                        {item.capability_id: item.capability_version for item in self.tools}
                        or {"session.bootstrap": "1.0.0"}
                    ),
                    prompt_version=prompt_version,
                )
                for source in source_refs
            )
        if entity_graph is None:
            entity_graph = {
                "entity_graph_id": f"eg_{token}",
                "investigation_id": investigation_id,
                "revision": 1,
                "as_of": at,
                "status": "building",
                "entities": (),
                "tracklets": (),
                "regions": (),
                "timelines": (),
                "instances": (),
                "relation_ids": (),
                "count_semantics": CountSemantics(
                    detection_count=None,
                    unique_tracklet_count=None,
                    candidate_entity_count=None,
                    dedupe_policy="not_applied",
                    fragmentation_policy="not_applied",
                ),
            }
        if hypothesis_set is None:
            hypothesis_set = {
                "hypothesis_set_id": f"hs_{token}",
                "investigation_id": investigation_id,
                "revision": 1,
                "as_of": at,
                "status": "open",
                "hypotheses": (),
                "supersedes_set_id": None,
            }
        if delivery_state is None:
            delivery_state = DeliveryState.model_validate({
                "delivery_state_id": f"ds_{token}",
                "investigation_id": investigation_id,
                "revision": 1,
                "as_of": at,
                "contract_revision": contract.revision,
                "items": [
                    {
                        "delivery_id": item.delivery_id,
                        "kind": item.kind,
                        "requirement": item.requirement,
                        "title": item.title,
                        "status": "pending",
                        "requested_claim_ids": (),
                        "artifact_refs": (),
                        "validation": {
                            "exists": False,
                            "schema_valid": False,
                            "content_valid": False,
                            "references_valid": False,
                            "bilingual_valid": False,
                            "checked_at": None,
                            "error_codes": ("delivery_not_ready",),
                        },
                        "missing_reason": None,
                        "alternatives": (),
                        "created_at": at,
                        "updated_at": at,
                    }
                    for item in contract.delivery_requirements
                ],
                "status": "pending",
            })
        if coverage_cube is None:
            coverage_cube = {
                "coverage_cube_id": f"cc_{token}",
                "investigation_id": investigation_id,
                "revision": 1,
                "as_of": at.isoformat(),
                "observation_ids": [],
                "partitions": {
                    name: [] for name in ("inspected", "measured", "sampled", "indexed", "failed", "unknown")
                },
                "failed_history": [],
                "negative_assessments": [],
            }
        return WorkingSet.model_validate({
            "working_set_id": f"wrk_{token}_r1",
            "investigation_id": investigation_id,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "revision": 1,
            "parent_revision": 0,
            "as_of": at,
            "created_at": at,
            "trace_cursor": cursor,
            "task_contract_ref": TaskContractRef(
                task_contract_id=contract.task_contract_id,
                revision=contract.revision,
            ),
            "question_graph": graph,
            "entity_graph": entity_graph,
            "hypothesis_set": hypothesis_set,
            "evidence_graph_ref": EvidenceGraphRef(graph_id=f"evg_{token}", revision=1, head_claim_ids=()),
            "coverage_cube": coverage_cube,
            "budget_ledger": ledger.snapshot(),
            "delivery_state": delivery_state,
            "source_joint_state": {
                "sources": [
                    {
                        "source_id": source.source_id,
                        "child_investigation_id": None,
                        "status": "pending",
                        "clock_offset_s": None,
                        "clock_uncertainty_s": None,
                        "topology_ref": None,
                        "evidence_ids": [],
                        "failed_ranges": [],
                    }
                    for source in source_refs
                ],
                "selection_reason": None,
                "conflict_ids": [],
            },
            "evidence_unit_refs": (),
            "fingerprints": fingerprints,
            "invalidations": (),
            "compression": Compression(),
            "status": "current",
        })

    def create(
        self,
        *,
        task_contract: TaskContract | Mapping[str, Any],
        question_graph: QuestionGraph | Mapping[str, Any] | None,
        source_refs: Iterable[SourceRef | Mapping[str, Any]],
        idempotency_key: str,
        investigation_id: str | None = None,
        conversation_id: str | None = None,
        parent_investigation_id: str | None = None,
        fingerprints: Iterable[Fingerprint | Mapping[str, Any]] | None = None,
        entity_graph: Any = None,
        hypothesis_set: Any = None,
        delivery_state: DeliveryState | Mapping[str, Any] | None = None,
        coverage_cube: Mapping[str, Any] | None = None,
        prompt_version: str = "session.react@1",
    ) -> SessionResult:
        """Create revision 1 from a non-empty initial assess; never run a provider."""

        key = _key(idempotency_key)
        investigation_id = investigation_id or f"inv_{_digest(self.tenant_id, self.user_id, 'create', key)}"
        trace_id = f"trc_{_digest(self.tenant_id, self.user_id, investigation_id, 'trace')}"
        run_id = f"run_{_digest(self.tenant_id, self.user_id, investigation_id, 'create-run')}"
        turn_id = f"turn_{_digest(self.tenant_id, self.user_id, investigation_id, 'create-turn')}"
        try:
            contract = task_contract if isinstance(task_contract, TaskContract) else TaskContract.model_validate(task_contract)
            sources = tuple(
                item if isinstance(item, SourceRef) else SourceRef.model_validate(item) for item in source_refs
            )
        except (ValidationError, TypeError, ValueError) as exc:
            raise SessionError("schema_validation_failed") from exc
        try:
            graph = question_graph if isinstance(question_graph, QuestionGraph) else (
                QuestionGraph.model_validate(question_graph) if question_graph is not None else None
            )
        except (ValidationError, TypeError, ValueError) as exc:
            raise SessionError("question_graph_invalid") from exc
        if graph is None or not graph.questions or not any(
            item.requirement == "required" for item in graph.questions
        ):
            raise SessionError("question_graph_invalid")
        if not sources:
            raise SessionError("schema_validation_failed")
        if contract.investigation_id != investigation_id or graph.investigation_id != investigation_id:
            raise SessionError("question_graph_invalid")
        if contract.tenant_id != self.tenant_id or contract.user_id != self.user_id:
            from .store import SessionNotFound

            raise SessionNotFound()
        if {item.source_id for item in sources} != set(contract.scope.source_ids):
            raise SessionError("schema_validation_failed")
        by_hash: dict[str, SourceRef] = {}
        for source in sources:
            previous = by_hash.get(source.content_hash)
            if previous is not None and previous.independence_group_id != source.independence_group_id \
                    and source.duplicate_of is None:
                raise SessionError("independence_violation")
            by_hash[source.content_hash] = source
        normalized_fingerprints = None if fingerprints is None else tuple(
            item if isinstance(item, Fingerprint) else Fingerprint.model_validate(item) for item in fingerprints
        )
        if delivery_state is not None and not isinstance(delivery_state, DeliveryState):
            delivery_state = DeliveryState.model_validate(delivery_state)
        request_hash = run_events.canonical_hash({
            "kind": "create",
            "investigation_id": investigation_id,
            "conversation_id": conversation_id,
            "parent_investigation_id": parent_investigation_id,
            "task_contract": _json(contract),
            "question_graph": _json(graph),
            "source_refs": _json(sources),
            "fingerprints": _json(normalized_fingerprints),
            "entity_graph": _json(entity_graph),
            "hypothesis_set": _json(hypothesis_set),
            "delivery_state": _json(delivery_state),
            "coverage_cube": _json(coverage_cube),
            "prompt_version": prompt_version,
        })
        existing = self.store.find_session(investigation_id)
        if existing is not None:
            command = self._command(trace_id, key, kinds=("create",))
            if command is not None:
                self._check_command(command, request_hash)
                return self._result(investigation_id)
            planned = [
                event for event in self._events(trace_id)
                if event["event_type"] == "planned"
                and event["idempotency_key"] == f"session.create.bootstrap.{key}"
            ]
            if not planned or planned[0]["payload"]["requested_args"].get("request_hash") != request_hash:
                raise SessionError("idempotency_conflict", status=409)
        else:
            self.store.create_session(
                investigation_id=investigation_id,
                trace_id=trace_id,
                run_id=run_id,
                video_id=sources[0].source_id,
                conversation_id=conversation_id,
                parent_investigation_id=parent_investigation_id,
                question_zh=contract.goal.zh,
                question_en=contract.goal.en,
                preset=contract.preferences.budget_preset,
            )
        token = _digest(self.tenant_id, self.user_id, investigation_id, "ledger")
        ledger = self._new_ledger(investigation_id, contract, token=token)
        current = self.store.current_working_set(investigation_id)
        if current is None:
            wrapper = self._wrapper(
                investigation_id=investigation_id,
                trace_id=trace_id,
                run_id=run_id,
                turn_id=turn_id,
                ledger=ledger,
                bootstrap=True,
            )
            bootstrap = wrapper.plan(PlanRequest(
                working_set_revision=1,
                question_id=graph.root_question_ids[0],
                capability_id="session.bootstrap",
                arguments={"operation": "initialize", "request_hash": request_hash},
                why={"zh": "提交首个计划游标以建立可恢复快照。", "en": "Commit the first plan cursor for a recoverable snapshot."},
                expected_evidence_gain={"zh": "仅初始化，不执行媒体或模型调用。", "en": "Initialization only; no media or model execution."},
                gap_kind="time",
                estimated_usage={dimension: 0 for dimension in (
                    "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s", "decoded_frames", "storage_bytes",
                )},
                coverage_intent={
                    "question_id": graph.root_question_ids[0],
                    "partition": "indexed",
                    "window": contract.scope.windows[0].model_dump(mode="json"),
                    "roi": contract.scope.rois[0].model_dump(mode="json"),
                    "modality": contract.scope.included_modalities[0],
                    "max_gap_target_s": None,
                    "semantic_required": False,
                    "measurement_required": False,
                },
                idempotency_key=f"session.create.bootstrap.{key}",
            ))
            bootstrap_event = next(
                event for event in self._events(trace_id)
                if event["event_id"] == bootstrap["invocation_event_refs"]["planned_event_id"]
            )
            command_event = self._append_service_command(
                trace_id=trace_id,
                run_id=run_id,
                turn_id=turn_id,
                working_set_revision=1,
                key=key,
                kind="create",
                data={
                    "request_hash": request_hash,
                    "task_contract": _json(contract),
                    "source_refs": _json(sources),
                    "question_graph": _json(graph),
                    "response": {"status": "created"},
                },
                cause=bootstrap_event,
                contract=contract,
            )
            initial = self._initial_snapshot(
                investigation_id=investigation_id,
                contract=contract,
                graph=graph,
                source_refs=sources,
                fingerprints=normalized_fingerprints,
                entity_graph=entity_graph,
                hypothesis_set=hypothesis_set,
                delivery_state=delivery_state,
                coverage_cube=coverage_cube,
                ledger=ledger,
                cursor=self._cursor(command_event),
                occurred_at=command_event["occurred_at"],
                prompt_version=prompt_version,
            )
            current = self._append_snapshot(None, initial)
        return self._result(investigation_id, working_set=current)

    # ------------------------------------------------------------------ execution

    def _validate_turn_contract(self, current: WorkingSet, contract: TaskContract) -> None:
        if contract.investigation_id != current.investigation_id \
                or contract.tenant_id != self.tenant_id or contract.user_id != self.user_id:
            from .store import SessionNotFound

            raise SessionNotFound()
        if contract.revision <= current.task_contract_ref.revision:
            raise SessionError("revision_conflict", status=409)

    @staticmethod
    def _sanitize_graph_delivery_ids(
        graph: QuestionGraph,
        delivery: DeliveryState,
    ) -> QuestionGraph:
        valid_ids = {item.delivery_id for item in delivery.items}
        updated_questions = []
        changed = False
        for q in graph.questions:
            filtered = tuple(did for did in q.delivery_ids if did in valid_ids)
            if filtered != q.delivery_ids:
                q = q.model_copy(update={"delivery_ids": filtered})
                changed = True
            updated_questions.append(q)
        if not changed:
            return graph
        return graph.model_copy(update={"questions": tuple(updated_questions)})

    @staticmethod
    def _apply_turn_budget_expansion(
        ledger: BudgetLedger,
        contract: TaskContract,
        approval: Mapping[str, Any] | None,
        *,
        config_hash: str,
    ) -> None:
        if approval is None:
            return
        contract_limits = contract.budget_limits.model_dump(mode="python")
        delta: dict[str, float] = {}
        for dim, new_lim in contract_limits.items():
            old_lim = ledger._limits.get(dim)
            if new_lim is not None and old_lim is not None and float(new_lim) > float(old_lim):
                delta[dim] = float(new_lim) - float(old_lim)
        if delta:
            ledger.expand(
                delta=delta,
                reason={
                    "zh": "用户发起新一轮对话追问扩展预算",
                    "en": "User-initiated follow-up turn budget expansion",
                },
                approval=approval,
                config_hash=config_hash,
            )

    @staticmethod
    def _withdraw_cancelled_hypotheses(
        hypothesis_set: HypothesisSet | None,
        graph: QuestionGraph | None,
        at: datetime,
    ) -> HypothesisSet | None:
        if hypothesis_set is None or graph is None:
            return None
        cancelled_qids = {
            item.question_id for item in graph.questions if item.status == "cancelled"
        }
        if not cancelled_qids:
            return None
        changed = False
        updated: list[Any] = []
        for hyp in hypothesis_set.hypotheses:
            if (
                hyp.question_id in cancelled_qids
                and hyp.status in {"proposed", "active", "undetermined"}
            ):
                updated.append(hyp.model_copy(update={
                    "status": "withdrawn",
                    "updated_at": at,
                }))
                changed = True
            else:
                updated.append(hyp)
        if not changed:
            return None
        has_open = any(
            h.status in {"proposed", "active", "undetermined"}
            for h in updated
        )
        base_id = hypothesis_set.hypothesis_set_id.split("_cancel_r")[0]
        return HypothesisSet.model_validate({
            "hypothesis_set_id": f"{base_id}_cancel_r{hypothesis_set.revision + 1}",
            "investigation_id": hypothesis_set.investigation_id,
            "revision": hypothesis_set.revision + 1,
            "as_of": at,
            "status": "open" if has_open else "settled",
            "hypotheses": tuple(updated),
            "supersedes_set_id": hypothesis_set.hypothesis_set_id,
        })

    def _turn_start_snapshot(
        self,
        current: WorkingSet,
        contract: TaskContract,
        graph: QuestionGraph | None,
        delivery: DeliveryState | None,
        event: Mapping[str, Any],
        *,
        budget_expansion_approval: Mapping[str, Any] | None = None,
    ) -> WorkingSet:
        changes: dict[str, Any] = {
            "task_contract_ref": TaskContractRef(
                task_contract_id=contract.task_contract_id,
                revision=contract.revision,
            ),
        }
        effective_delivery: DeliveryState
        if delivery is not None:
            effective_delivery = delivery
            changes["delivery_state"] = delivery
        elif current.delivery_state.contract_revision != contract.revision:
            effective_delivery = current.delivery_state.model_copy(update={
                "revision": current.delivery_state.revision + 1,
                "contract_revision": contract.revision,
                "as_of": _dt(str(event["occurred_at"])),
            })
            changes["delivery_state"] = effective_delivery
        else:
            effective_delivery = current.delivery_state
        effective_graph = graph if graph is not None else current.question_graph
        sanitized_graph = self._sanitize_graph_delivery_ids(effective_graph, effective_delivery)
        if graph is not None or sanitized_graph is not current.question_graph:
            changes["question_graph"] = sanitized_graph
        withdrawn_hs = self._withdraw_cancelled_hypotheses(
            current.hypothesis_set,
            sanitized_graph,
            _dt(str(event["occurred_at"])),
        )
        if withdrawn_hs is not None:
            changes["hypothesis_set"] = withdrawn_hs
        # A new turn gets a fresh active projection while preserving every prior
        # cost entry.  Cumulative caps only grow via explicit approved expansion.
        ledger = self._restore_ledger(current.budget_ledger)
        # `close()` only terminates the turn that closed it: a new turn reopens the
        # same projection *before* accepting approved expansion.  Otherwise a follow-up
        # turn expands a closed ledger and raises `budget_closed`, which surfaces to the
        # user as "视频分析未完成（BudgetError）".
        ledger.status = "exhausted" if ledger.stopped_by_budget else "active"
        if ledger.stopped_by_budget:
            ledger.balance_state = "exhausted"
        self._apply_turn_budget_expansion(
            ledger,
            contract,
            budget_expansion_approval,
            config_hash=self.config_hash,
        )
        # An approved expansion can lift exhausted -> active; project the state again.
        if ledger.stopped_by_budget:
            ledger.status = "exhausted"
            ledger.balance_state = "exhausted"
        else:
            ledger.status = "active"
            ledger._recompute()
        ledger.revision += 1
        ledger.as_of = str(event["occurred_at"])
        changes["budget_ledger"] = ledger.snapshot()
        candidate = self._next_snapshot(current, event, **changes)
        return candidate

    def _request_hash(
        self,
        kind: str,
        key: str,
        investigation_id: str,
        expected_revision: int,
        contract: TaskContract | None,
        extra: Mapping[str, Any] | None = None,
    ) -> str:
        return run_events.canonical_hash({
            "kind": kind,
            "idempotency_key": key,
            "investigation_id": investigation_id,
            "expected_working_set_revision": expected_revision,
            "task_contract": _json(contract),
            "extra": _json(extra or {}),
        })

    def turn(
        self,
        investigation_id: str,
        *,
        task_contract: TaskContract | Mapping[str, Any],
        expected_working_set_revision: int,
        idempotency_key: str,
        question_graph: QuestionGraph | Mapping[str, Any] | None = None,
        delivery_state: DeliveryState | Mapping[str, Any] | None = None,
        budget_expansion_approval: Mapping[str, Any] | None = None,
    ) -> SessionResult:
        """Run/replay one turn on the same Session ID with CAS+lease fencing."""

        key = _key(idempotency_key)
        contract = task_contract if isinstance(task_contract, TaskContract) else TaskContract.model_validate(task_contract)
        try:
            graph = question_graph if isinstance(question_graph, QuestionGraph) else (
                QuestionGraph.model_validate(question_graph) if question_graph is not None else None
            )
        except (ValidationError, TypeError, ValueError) as exc:
            raise SessionError("question_graph_invalid") from exc
        if question_graph is not None and graph is not None and (
            not graph.questions or not any(item.requirement == "required" for item in graph.questions)
        ):
            raise SessionError("question_graph_invalid")
        delivery = delivery_state if isinstance(delivery_state, DeliveryState) else (
            DeliveryState.model_validate(delivery_state) if delivery_state is not None else None
        )
        request_hash = self._request_hash(
            "turn", key, investigation_id, expected_working_set_revision, contract,
            {"question_graph": _json(graph), "delivery_state": _json(delivery)},
        )
        trace_id = self._trace_id(investigation_id)
        completed = self._command(trace_id, key, kinds=("turn_completed",))
        if completed is not None:
            self._check_command(completed, request_hash)
            rebuilt = self.rebuild(investigation_id)
            response = completed[1].get("response", {})
            decision = response.get("stop_decision")
            return self._result(
                investigation_id,
                working_set=rebuilt.session["working_set"],
                stop_decision=StopDecision.model_validate(decision) if decision else None,
                replayed_events=rebuilt.replayed_events,
                reopened_question_ids=tuple(response.get("reopened_question_ids", ())),
            )
        started = self._command(trace_id, key, kinds=("turn_started",))
        if started is not None:
            self._check_command(started, request_hash)
            rebuilt = self.rebuild(investigation_id)
            return self._result(
                investigation_id,
                working_set=rebuilt.session["working_set"],
                replayed_events=rebuilt.replayed_events,
                recovery_status=(
                    "cancelled"
                    if self.store.get_session(investigation_id)["status"] in {"cancelling", "cancelled"}
                    else "replayed_incomplete"
                ),
                audit_only_cost_entries=rebuilt.audit_only_cost_entries,
                unmerged_coverage=rebuilt.unmerged_coverage,
                quarantined_evidence_refs=rebuilt.quarantined_evidence_refs,
            )
        if self.turn_runner is None:
            raise SessionError("provider_unavailable", status=503)
        head = self.store.get_session(investigation_id)
        if head["status"] == "archived":
            raise SessionError("superseded", status=409)
        if head["status"] in {"cancelling", "cancelled"}:
            raise SessionError("session_cancelled", status=409)
        actual_revision = int(head["working_set_revision"])
        if actual_revision != expected_working_set_revision:
            raise RevisionConflict(
                expected_revision=expected_working_set_revision,
                actual_revision=actual_revision,
            )
        current = self.store.current_working_set(investigation_id)
        if current is None:
            raise SessionError("session_state_invalid", status=409)
        self._validate_turn_contract(current, contract)
        if graph is not None and graph.investigation_id != investigation_id:
            raise SessionError("question_graph_invalid")
        run_id = f"run_{_digest(self.tenant_id, self.user_id, investigation_id, 'turn-run', key)}"
        turn_id = f"turn_{_digest(self.tenant_id, self.user_id, investigation_id, 'turn-id', key)}"
        lease = self.leases.acquire(key=f"{trace_id}:session-execution", owner=uuid.uuid4().hex)
        if lease is None:
            raise SessionError("execution_lease_unavailable", status=409)
        try:
            previous_command = self._commands(trace_id)[-1][0]
            command_data: dict[str, Any] = {
                "request_hash": request_hash,
                "task_contract": _json(contract),
                "question_graph": _json(graph),
                "delivery_state": _json(delivery),
                "expected_working_set_revision": expected_working_set_revision,
            }
            if budget_expansion_approval is not None:
                command_data["budget_expansion_approval"] = _json(budget_expansion_approval)
            started_event = self._append_service_command(
                trace_id=trace_id,
                run_id=run_id,
                turn_id=turn_id,
                working_set_revision=current.revision + 1,
                key=key,
                kind="turn_started",
                data=command_data,
                cause=previous_command,
                contract=contract,
            )
            current = self._turn_start_snapshot(
                current, contract, graph, delivery, started_event,
                budget_expansion_approval=budget_expansion_approval,
            )
            current = self._append_snapshot(
                self.store.current_working_set(investigation_id),
                current,
            )
            head = self.store.get_session(investigation_id)
            self.store.update_session_head(
                investigation_id,
                expected_revision=head["revision"],
                status="running",
            )
            return self._drive(
                investigation_id=investigation_id,
                trace_id=trace_id,
                run_id=run_id,
                turn_id=turn_id,
                current=current,
                contract=contract,
                key=key,
                request_hash=request_hash,
                started_event=started_event,
            )
        finally:
            self.leases.release(lease)
            self._active.pop(investigation_id, None)

    def _superseded_result(self, investigation_id: str, trace_id: str) -> SessionResult:
        """Project the newer winner; never finish or merge the losing run."""

        projection = run_events.project_trace(self._events(trace_id))
        return self._result(
            investigation_id,
            recovery_status="superseded",
            audit_only_cost_entries=tuple(projection["audit_only_cost_entries"]),
            unmerged_coverage=tuple(projection["unmerged_coverage"]),
            quarantined_evidence_refs=tuple(projection["quarantined_evidence_refs"]),
        )

    def _cancel_external_turn(
        self,
        investigation_id: str,
        *,
        run_id: str,
        current: WorkingSet,
    ) -> SessionResult:
        head = self.store.get_session(investigation_id)
        if head["status"] != "cancelled":
            latest = self.store.current_working_set(investigation_id) or current
            self.cancel(
                investigation_id,
                expected_working_set_revision=latest.revision,
                idempotency_key=f"external-cancel-{run_id}",
            )
        return self._result(investigation_id, recovery_status="cancelled")

    @staticmethod
    def _collect_reopen_feedback(
        decision: StopDecision,
        evidence_graph: EvidenceGraph | None,
    ) -> tuple[dict[str, Any], ...]:
        """Summarize rejected/unverified Claims and StopPolicy reopen directives for same-agent reentry."""
        items: list[dict[str, Any]] = []
        directives_by_q = {item.question_id: item for item in decision.reopen_directives}
        covered_questions: set[str] = set()
        if evidence_graph is not None:
            by_id = {claim.claim_id: claim for claim in evidence_graph.claims}
            heads = [
                by_id[cid] for cid in evidence_graph.head_claim_ids if cid in by_id
            ] or list(evidence_graph.claims)
            ver_by_id = {
                str(rec.get("verification_id")): rec
                for rec in (evidence_graph.verifications or ())
                if isinstance(rec, Mapping)
            }
            for claim in heads:
                if claim.body_eligible and claim.status not in {"unreviewed", "falsified", "retracted"}:
                    continue
                ver = next(
                    (ver_by_id[vid] for vid in reversed(claim.verification_ids) if vid in ver_by_id),
                    None,
                )
                reopen_code = ""
                reason_zh = ""
                reason_en = ""
                missing_ids: list[str] = []
                if ver is not None:
                    for layer_name in ("content", "reasoning", "formal", "independent"):
                        layer = ver.get(layer_name) or {}
                        verdict = str(layer.get("verdict") or "")
                        exec_status = str(layer.get("execution_status") or "")
                        if exec_status == "not_performed" or verdict in {"unsupported", "undecidable", "not_checked"}:
                            if not reopen_code:
                                reopen_code = f"{layer_name}_{verdict or exec_status}"
                            for lim in layer.get("limitations") or ():
                                if isinstance(lim, Mapping):
                                    reason_zh = reason_zh or str(lim.get("zh") or "")
                                    reason_en = reason_en or str(lim.get("en") or "")
                    for aspect in ver.get("aspects") or ():
                        if not isinstance(aspect, Mapping):
                            continue
                        for layer_name in ("content", "reasoning", "formal"):
                            layer = aspect.get(layer_name) or {}
                            if str(layer.get("verdict") or "") in {"unsupported", "undecidable"}:
                                missing_ids.extend(
                                    str(eid) for eid in (aspect.get("required_evidence_ids") or ()) if str(eid)
                                )
                if claim.correction is not None:
                    reason_zh = reason_zh or str(claim.correction.reason.zh or "")
                    reason_en = reason_en or str(claim.correction.reason.en or "")
                qids = [str(qid) for qid in claim.question_ids]
                covered_questions.update(qids)
                for qid in qids:
                    directive = directives_by_q.get(qid)
                    if directive is not None:
                        reopen_code = reopen_code or directive.reason.code
                        reason_zh = reason_zh or directive.reason.text.zh
                        reason_en = reason_en or directive.reason.text.en
                        missing_ids.extend(
                            str(eid) for eid in directive.reason.evidence_ids if str(eid)
                        )
                items.append({
                    "claim_id": claim.claim_id,
                    "question_ids": qids,
                    "statement": claim.statement.model_dump(mode="json"),
                    "reopen_code": reopen_code or "verification_rejected",
                    "reason_zh": reason_zh or "该命题未通过独立内容复核，需补充直接视觉/测量证据。",
                    "reason_en": reason_en or "This proposition failed independent verification and needs targeted re-observation.",
                    "missing_evidence_ids": list(dict.fromkeys(missing_ids or claim.evidence_ids)),
                })
        for directive in decision.reopen_directives:
            if directive.question_id in covered_questions:
                continue
            items.append({
                "claim_id": None,
                "question_ids": [directive.question_id],
                "statement": {},
                "reopen_code": directive.reason.code,
                "reason_zh": directive.reason.text.zh,
                "reason_en": directive.reason.text.en,
                "missing_evidence_ids": [str(eid) for eid in directive.reason.evidence_ids if str(eid)],
            })
        return tuple(items)


    def _drive(
        self,
        *,
        investigation_id: str,
        trace_id: str,
        run_id: str,
        turn_id: str,
        current: WorkingSet,
        contract: TaskContract,
        key: str,
        request_hash: str,
        started_event: dict[str, Any],
    ) -> SessionResult:
        reopened: list[str] = []
        decision: StopDecision | None = None
        pending_reopen_feedback: tuple[dict[str, Any], ...] = ()
        prior_evidence_graph: EvidenceGraph | None = None
        drive_started_mono = time.monotonic()
        for reentry in range(self.max_reentries + 1):
            latest = self.store.current_working_set(investigation_id) or current
            if latest.trace_cursor.run_id != run_id:
                return self._superseded_result(investigation_id, trace_id)
            current = latest
            if self._cancel_requested(investigation_id):
                return self._cancel_external_turn(investigation_id, run_id=run_id, current=current)
            ledger = self._restore_ledger(current.budget_ledger)
            wrapper = self._wrapper(
                investigation_id=investigation_id,
                trace_id=trace_id,
                run_id=run_id,
                turn_id=turn_id,
                ledger=ledger,
            )
            active = _ActiveTurn(run_id=run_id, turn_id=turn_id, invocations=wrapper)
            self._active[investigation_id] = active
            context = SessionTurnContext(
                investigation_id=investigation_id,
                run_id=run_id,
                turn_id=turn_id,
                working_set=current,
                invocations=wrapper,
                ledger=ledger,
                reentry=reentry,
                _cancelled=lambda active=active: active.cancelled or self._cancel_requested(investigation_id),
                _writer=self._writer,
                task_contract=contract,
                reopen_feedback=pending_reopen_feedback,
                prior_evidence_graph=prior_evidence_graph,
            )
            raw = self.turn_runner(context)  # type: ignore[misc]
            latest = self.store.current_working_set(investigation_id) or current
            if latest.trace_cursor.run_id != run_id:
                return self._superseded_result(investigation_id, trace_id)
            current = latest
            if active.cancelled or self._cancel_requested(investigation_id) \
                    or self.store.get_session(investigation_id)["status"] in {"cancelling", "cancelled"}:
                return self._cancel_external_turn(investigation_id, run_id=run_id, current=current)
            result = self._coerce_turn_result(raw)
            if result.working_set is not None and result.working_set != current:
                if result.working_set.revision != current.revision + 1:
                    raise SessionError("revision_conflict", status=409)
                current = self._append_snapshot(current, result.working_set)
            if result.updates:
                current = self._append_runtime_updates(
                    current,
                    result.updates,
                    contract=contract,
                    key=key,
                    request_hash=request_hash,
                    reentry=reentry,
                )
            kwargs = dict(result.stop_kwargs)
            stop_reason = str(kwargs.pop("stop_reason", "goal_closed_low_gain"))
            evidence_graph = result.evidence_graph or self.evidence_graph_loader(current.evidence_graph_ref)
            decision = self._stop(current, evidence_graph, stop_reason=stop_reason, **kwargs)
            reopened_graph = apply_reopen(current.question_graph, decision)
            new_reopened = [
                item for item in decision.reopen_question_ids if item not in reopened
            ]
            reopened.extend(new_reopened)
            must_reopen = reopened_graph.revision != current.question_graph.revision
            contract_wall_s = float(
                getattr(getattr(contract, "budget_limits", None), "wall_s", 0.0) or 0.0)
            reentry_budget_ok = (
                time.monotonic() - drive_started_mono
            ) < _effective_reentry_wall_s(self._explicit_reentry_wall_s, contract_wall_s)
            if decision.continue_investigation and reentry < self.max_reentries and reentry_budget_ok:
                pending_reopen_feedback = self._collect_reopen_feedback(decision, evidence_graph)
                prior_evidence_graph = evidence_graph
                current = self._append_reentry(
                    current,
                    reopened_graph,
                    contract=contract,
                    key=key,
                    request_hash=request_hash,
                    reentry=reentry,
                    run_id=run_id,
                    turn_id=turn_id,
                )
                continue
            if decision.continue_investigation and (reentry >= self.max_reentries or not reentry_budget_ok):
                kwargs["time_limit_reached" if not reentry_budget_ok else "iteration_limit_reached"] = True
                decision = self._stop(current, evidence_graph, stop_reason=stop_reason, **kwargs)
            if must_reopen:
                current = self._append_reentry(
                    current,
                    reopened_graph,
                    contract=contract,
                    key=key,
                    request_hash=request_hash,
                    reentry=reentry,
                    run_id=run_id,
                    turn_id=turn_id,
                )
            break
        assert decision is not None
        return self._finish_turn(
            investigation_id=investigation_id,
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            current=current,
            contract=contract,
            key=key,
            request_hash=request_hash,
            started_event=started_event,
            decision=decision,
            reopened=tuple(reopened),
        )

    @staticmethod
    def _coerce_turn_result(raw: Any) -> SessionTurnResult:
        if isinstance(raw, SessionTurnResult):
            return raw
        if isinstance(raw, Mapping):
            return SessionTurnResult(**dict(raw))
        working_set = getattr(raw, "working_set", None)
        if isinstance(working_set, WorkingSet):
            # SessionRuntimeResult carries the proposal inputs, not an authoritative
            # terminal status.  _drive always re-runs StopPolicy after applying CAS
            # updates so later domain writes cannot reuse a stale adapter decision.
            return SessionTurnResult(
                working_set=working_set,
                updates=getattr(raw, "updates", None),
                evidence_graph=getattr(raw, "evidence_graph", None),
                stop_kwargs=getattr(raw, "stop_kwargs", {}) or {},
                harness=getattr(raw, "harness", None),
                # 055 T021：multi_reply 透传（此前被丢弃，core 读点永不可达）。
                multi_reply=getattr(raw, "multi_reply", None),
            )
        raise TypeError("turn_runner must return SessionTurnResult, a mapping, or SessionRuntimeResult")

    def _stop(
        self,
        current: WorkingSet,
        evidence_graph: EvidenceGraph | None,
        *,
        stop_reason: str,
        **kwargs: Any,
    ) -> StopDecision:
        return StopPolicy().evaluate_working_set(
            current,
            evidence_graph=evidence_graph,
            stop_reason=stop_reason,
            **kwargs,
        )

    def _append_runtime_updates(
        self,
        current: WorkingSet,
        updates: Mapping[str, Any],
        *,
        contract: TaskContract,
        key: str,
        request_hash: str,
        reentry: int,
    ) -> WorkingSet:
        trace_id = current.trace_cursor.trace_id
        run_id = current.trace_cursor.run_id
        turn_id = self._commands(trace_id, kind="turn_started")[-1][1]["turn_id"]
        previous = self._commands(trace_id)[-1][0]
        event = self._append_service_command(
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=current.revision + 1,
            key=f"{key}.runtime.{reentry}.{current.revision}",
            kind="runtime_update",
            data={"request_hash": request_hash, "updates": _json(updates)},
            cause=previous,
            contract=contract,
        )
        candidate = self._next_snapshot(current, event, **dict(updates))
        return self._append_snapshot(current, candidate)

    def _append_reentry(
        self,
        current: WorkingSet,
        graph: QuestionGraph,
        *,
        contract: TaskContract,
        key: str,
        request_hash: str,
        reentry: int,
        run_id: str,
        turn_id: str,
    ) -> WorkingSet:
        trace_id = current.trace_cursor.trace_id
        previous = self._commands(trace_id)[-1][0]
        event = self._append_service_command(
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=current.revision + 1,
            key=f"{key}.reentry.{reentry}.{current.revision}",
            kind="reentry",
            data={
                "request_hash": request_hash,
                "question_graph": _json(graph),
            },
            cause=previous,
            contract=contract,
        )
        candidate = self._next_snapshot(
            current,
            event,
            **(
                {"question_graph": graph}
                if graph.revision > current.question_graph.revision
                else {}
            ),
        )
        return self._append_snapshot(current, candidate)

    def _finish_turn(
        self,
        *,
        investigation_id: str,
        trace_id: str,
        run_id: str,
        turn_id: str,
        current: WorkingSet,
        contract: TaskContract,
        key: str,
        request_hash: str,
        started_event: dict[str, Any],
        decision: StopDecision,
        reopened: tuple[str, ...],
    ) -> SessionResult:
        latest = self.store.current_working_set(investigation_id)
        if latest is None or latest.revision != current.revision \
                or latest.trace_cursor.run_id != run_id:
            return self._superseded_result(investigation_id, trace_id)
        session_status = {
            "answered": "answered",
            "partial_verified": "partial",
            "partial": "partial",
            "unknown": "partial",
            "blocked": "failed",
        }[decision.status]
        trace_status = {
            "answered": "succeeded",
            "partial_verified": "partial",
            "partial": "partial",
            "unknown": "partial",
            "blocked": "failed",
        }[decision.status]
        ledger = self._restore_ledger(current.budget_ledger)
        if ledger.status != "closed":
            ledger.close(session_status, at=self.clock())
        response = {
            "status": session_status,
            "stop_status": decision.status,
            "stop_decision": decision.model_dump(mode="json"),
            "reopened_question_ids": list(reopened),
        }
        completed = self._append_service_command(
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=current.revision + 1,
            key=key,
            kind="turn_completed",
            data={
                "request_hash": request_hash,
                "task_contract": _json(contract),
                "response": response,
                "budget_ledger": ledger.snapshot(),
            },
            cause=started_event,
            contract=contract,
        )
        current = self._append_snapshot(
            current,
            self._next_snapshot(current, completed, budget_ledger=ledger.snapshot()),
        )
        current = self._append_terminal(
            current=current,
            run_id=run_id,
            turn_id=turn_id,
            status=trace_status,
            cause=completed,
            started_at=started_event["occurred_at"],
            reason=decision.reasons[0] if decision.reasons else None,
            response=response,
            contract=contract,
        )
        head = self.store.get_session(investigation_id)
        self.store.update_session_head(
            investigation_id,
            expected_revision=head["revision"],
            status=session_status,
        )
        return self._result(
            investigation_id,
            working_set=current,
            stop_decision=decision,
            reopened_question_ids=reopened,
        )

    def _append_terminal(
        self,
        *,
        current: WorkingSet,
        run_id: str,
        turn_id: str,
        status: str,
        cause: Mapping[str, Any],
        started_at: str,
        reason: Any,
        response: Mapping[str, Any],
        contract: TaskContract,
    ) -> WorkingSet:
        trace_id = current.trace_cursor.trace_id
        if reason is None:
            terminal_reason = None
        elif hasattr(reason, "model_dump"):
            value = reason.model_dump(mode="json")
            terminal_reason = {
                "code": value["code"],
                "text": value["text"],
                "evidence_refs": [
                    {"kind": "observation", "id": evidence_id}
                    for evidence_id in value.get("evidence_ids", [])
                ],
            }
        else:
            terminal_reason = reason
        if status != "succeeded" and terminal_reason is None:
            terminal_reason = _reason(
                "session_incomplete",
                "调查未形成完整回答，已保留未闭合状态。",
                "The investigation is incomplete; open state was preserved.",
            )
        base = {
            "attempt": None,
            "status": status,
            "started_at": started_at,
            "ended_at": self.clock(),
            "actual_cost": None,
            "coverage_refs": [],
            "evidence_refs": [],
            "terminal_reason": terminal_reason,
            "degradations": [],
            "result": {"status": response.get("status"), "stop_status": response.get("stop_status")},
        }
        turn_event = self._append(self._base_event(
            "finished",
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=current.revision,
            idempotency_key=f"session.turn.finished.{turn_id}",
            caused_by_event_id=cause["event_id"],
            payload={"scope": "turn", **copy.deepcopy(base)},
        ))
        run_event = self._append(self._base_event(
            "finished",
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=current.revision,
            idempotency_key=f"session.run.finished.{run_id}",
            caused_by_event_id=turn_event["event_id"],
            payload={"scope": "run", **copy.deepcopy(base)},
        ))
        return self._append_snapshot(current, self._next_snapshot(current, run_event))

    # ------------------------------------------------------------------ cancel / resume / rebuild

    def cancel(
        self,
        investigation_id: str,
        *,
        expected_working_set_revision: int,
        idempotency_key: str,
    ) -> SessionResult:
        """Stop new calls first; late provider output can only be audit-only."""

        key = _key(idempotency_key)
        trace_id = self._trace_id(investigation_id)
        request_hash = self._request_hash(
            "cancel", key, investigation_id, expected_working_set_revision, None,
        )
        existing = self._command(trace_id, key, kinds=("cancel",))
        if existing is not None:
            self._check_command(existing, request_hash)
            return self._result(investigation_id, recovery_status="cancelled")
        head = self.store.get_session(investigation_id)
        if head["working_set_revision"] != expected_working_set_revision:
            raise RevisionConflict(
                expected_revision=expected_working_set_revision,
                actual_revision=int(head["working_set_revision"]),
            )
        if head["status"] == "cancelled":
            # A different key cannot rewrite the already cancelled session.
            raise SessionError("session_cancelled", status=409)
        current = self.store.current_working_set(investigation_id)
        if current is None:
            raise SessionError("session_state_invalid", status=409)
        head = self.store.update_session_head(
            investigation_id,
            expected_revision=head["revision"],
            status="cancelling",
        )
        active = self._active.get(investigation_id)
        if active is not None:
            active.cancelled = True
            projection = run_events.project_trace(active.invocations._events())
            for invocation_id, view in projection["invocations"].items():
                if view["run_id"] != active.run_id or view["execution_status"] in _TERMINAL_INVOCATIONS:
                    continue
                active.invocations.cancel(
                    invocation_id,
                    current_working_set_revision=current.revision,
                )
        commands = self._commands(trace_id)
        if not commands:
            raise SessionError("session_state_invalid", status=409)
        previous = commands[-1][0]
        contract = self._current_contract(investigation_id)
        ledger = self._restore_ledger(current.budget_ledger)
        if ledger.status != "closed":
            ledger.close("cancelled", at=self.clock())
        response = {"status": "cancelling", "stop_status": None}
        event = self._append_service_command(
            trace_id=trace_id,
            run_id=active.run_id if active is not None else previous["run_id"],
            turn_id=active.turn_id if active is not None else previous["turn_id"],
            working_set_revision=current.revision + 1,
            key=key,
            kind="cancel",
            data={
                "request_hash": request_hash,
                "task_contract": _json(contract),
                "response": response,
                "budget_ledger": ledger.snapshot(),
            },
            cause=previous,
            contract=contract,
        )
        current = self._append_snapshot(
            current,
            self._next_snapshot(current, event, budget_ledger=ledger.snapshot()),
        )
        current = self._append_terminal(
            current=current,
            run_id=event["run_id"],
            turn_id=event["turn_id"],
            status="cancelled",
            cause=event,
            started_at=previous["occurred_at"],
            reason=_reason("cancelled_by_user", "用户取消调查。", "The investigation was cancelled by the user."),
            response=response,
            contract=contract,
        )
        head = self.store.get_session(investigation_id)
        self.store.update_session_head(
            investigation_id,
            expected_revision=head["revision"],
            status="cancelled",
        )
        return self._result(investigation_id, working_set=current, recovery_status="cancelled")

    def rebuild(self, investigation_id: str) -> SessionResult:
        """Replay 041 after the last consistent snapshot; execute zero handlers."""

        trace_id = self._trace_id(investigation_id)
        current = self.store.current_working_set(investigation_id)
        if current is None:
            raise SessionError("session_state_invalid", status=409)
        after = int(current.trace_cursor.last_seq or 0)
        events = self._events(trace_id)
        pending = [event for event in events if int(event["seq"]) > after]
        replayed = 0
        audit: list[dict[str, Any]] = []
        unmerged: list[dict[str, Any]] = []
        quarantined: list[dict[str, Any]] = []
        for event in pending:
            replayed += 1
            data = self._service_data(event)
            if data is not None:
                kind = data.get("command")
                if kind in {
                    "turn_started", "reentry", "runtime_update", "multisource_update",
                    "turn_completed", "cancel", "resume",
                }:
                    current = self._replay_command_snapshot(current, event, data, kind)
                continue
            event_type = event["event_type"]
            if event_type == "rejected" and event["payload"].get("rejection_kind") == "late_result":
                late = event["payload"]["late_result"]
                audit.extend(copy.deepcopy(late["actual_cost"]["entries"]))
                unmerged.extend(copy.deepcopy(late["unmerged_coverage"]))
                quarantined.extend(copy.deepcopy(late["quarantined_evidence_refs"]))
                continue
            if event_type == "finished" and event["payload"].get("scope") == "invocation":
                current = self._replay_invocation(current, event)
                continue
            if event_type == "finished" and event["payload"].get("scope") in {"turn", "run"}:
                current = self._append_snapshot(current, self._next_snapshot(current, event))
        run_status = run_events.project_trace(events)["run_status"].get(current.trace_cursor.run_id)
        if run_status is not None:
            restored_status = {
                "succeeded": "answered",
                "partial": "partial",
                "failed": "failed",
                "cancelled": "cancelled",
            }[run_status["status"]]
            head = self.store.get_session(investigation_id)
            if head["status"] != restored_status:
                self.store.update_session_head(
                    investigation_id,
                    expected_revision=head["revision"],
                    status=restored_status,
                )
        return self._result(
            investigation_id,
            working_set=current,
            replayed_events=replayed,
            audit_only_cost_entries=tuple(audit),
            unmerged_coverage=tuple(unmerged),
            quarantined_evidence_refs=tuple(quarantined),
        )

    def _replay_command_snapshot(
        self,
        current: WorkingSet,
        event: Mapping[str, Any],
        data: Mapping[str, Any],
        kind: str,
    ) -> WorkingSet:
        changes: dict[str, Any] = {}
        target_revision = int(data.get("working_set_revision") or 0)
        if target_revision != current.revision + 1:
            # Trace-first commands can lose the subsequent CAS race.  Their facts
            # remain auditable, but the losing transition must never be replayed
            # over the winner's newer WorkingSet.
            return current
        if kind == "turn_started":
            contract = TaskContract.model_validate(data["task_contract"])
            changes["task_contract_ref"] = TaskContractRef(
                task_contract_id=contract.task_contract_id,
                revision=contract.revision,
            )
            ledger = self._restore_ledger(current.budget_ledger)
            self._apply_turn_budget_expansion(
                ledger,
                contract,
                data.get("budget_expansion_approval"),
                config_hash=self.config_hash,
            )
            ledger.status = "exhausted" if ledger.stopped_by_budget else "active"
            if ledger.stopped_by_budget:
                ledger.balance_state = "exhausted"
            else:
                ledger._recompute()
            ledger.revision += 1
            ledger.as_of = str(event["occurred_at"])
            changes["budget_ledger"] = ledger.snapshot()
            if data.get("delivery_state") is None \
                    and current.delivery_state.contract_revision != contract.revision:
                changes["delivery_state"] = current.delivery_state.model_copy(update={
                    "revision": current.delivery_state.revision + 1,
                    "contract_revision": contract.revision,
                    "as_of": _dt(str(event["occurred_at"])),
                })
        if data.get("question_graph") is not None:
            replay_graph = QuestionGraph.model_validate(data["question_graph"])
            if replay_graph.revision > current.question_graph.revision:
                changes["question_graph"] = replay_graph
        if data.get("delivery_state") is not None:
            changes["delivery_state"] = DeliveryState.model_validate(data["delivery_state"])
        if kind in {"runtime_update", "multisource_update"}:
            changes.update(copy.deepcopy(data.get("updates") or {}))
        if data.get("budget_ledger") is not None:
            changes["budget_ledger"] = copy.deepcopy(data["budget_ledger"])
        if "question_graph" in changes or "delivery_state" in changes:
            raw_delivery = changes.get("delivery_state", current.delivery_state)
            eff_delivery = (
                raw_delivery
                if isinstance(raw_delivery, DeliveryState)
                else DeliveryState.model_validate(raw_delivery)
            )
            raw_graph = changes.get("question_graph", current.question_graph)
            eff_graph = (
                raw_graph
                if isinstance(raw_graph, QuestionGraph)
                else QuestionGraph.model_validate(raw_graph)
            )
            sanitized_graph = self._sanitize_graph_delivery_ids(eff_graph, eff_delivery)
            if "question_graph" in changes or sanitized_graph is not current.question_graph:
                changes["question_graph"] = sanitized_graph
            withdrawn_hs = self._withdraw_cancelled_hypotheses(
                current.hypothesis_set,
                sanitized_graph,
                _dt(str(event["occurred_at"])),
            )
            if withdrawn_hs is not None:
                changes["hypothesis_set"] = withdrawn_hs
        if not changes:
            return self._append_snapshot(current, self._next_snapshot(current, event))
        return self._append_snapshot(current, self._next_snapshot(current, event, **changes))

    def _replay_invocation(self, current: WorkingSet, terminal: Mapping[str, Any]) -> WorkingSet:
        invocation_id = terminal.get("invocation_id")
        if not invocation_id or terminal["payload"].get("status") not in _ACCEPTED_INVOCATIONS:
            return current
        if int(terminal.get("working_set_revision") or 0) != current.revision:
            # A normally finished old invocation cannot be merged into this newer
            # snapshot.  New late output itself is handled only by T017 late_rejected.
            return current
        trace_id = current.trace_cursor.trace_id
        run_id = str(terminal["run_id"])
        turn_id = str(terminal["turn_id"])
        ledger = self._restore_ledger(current.budget_ledger)
        wrapper = self._wrapper(
            investigation_id=current.investigation_id,
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            ledger=ledger,
        )

        def writer(previous: WorkingSet, candidate: WorkingSet) -> WorkingSet:
            cursor = self._cursor(terminal)
            payload = candidate.model_dump(mode="python")
            payload["trace_cursor"] = cursor
            candidate = WorkingSet.model_validate(payload)
            return self._append_snapshot(previous, candidate, invocation_revision=previous.revision)

        hook = ToolObservationHook(
            invocations=wrapper,
            working_set=current,
            writer=writer,
        )
        merge = hook.observe(str(invocation_id))
        return hook.working_set if merge.merged else current

    def resume(
        self,
        investigation_id: str,
        *,
        expected_working_set_revision: int,
        idempotency_key: str,
    ) -> SessionResult:
        """Reconcile after_seq, then mark the same session queued without new calls."""

        key = _key(idempotency_key)
        trace_id = self._trace_id(investigation_id)
        request_hash = self._request_hash(
            "resume", key, investigation_id, expected_working_set_revision, None,
        )
        existing = self._command(trace_id, key, kinds=("resume",))
        if existing is not None:
            self._check_command(existing, request_hash)
            return self._result(investigation_id)
        head = self.store.get_session(investigation_id)
        if head["working_set_revision"] != expected_working_set_revision:
            raise RevisionConflict(
                expected_revision=expected_working_set_revision,
                actual_revision=int(head["working_set_revision"]),
            )
        if head["status"] == "archived":
            raise SessionError("superseded", status=409)
        rebuilt = self.rebuild(investigation_id)
        current = self.store.current_working_set(investigation_id)
        if current is None:
            raise SessionError("session_state_invalid", status=409)
        commands = self._commands(trace_id)
        previous = commands[-1][0]
        contract = self._current_contract(investigation_id)
        run_id = f"run_{_digest(self.tenant_id, self.user_id, investigation_id, 'resume-run', key)}"
        turn_id = f"turn_{_digest(self.tenant_id, self.user_id, investigation_id, 'resume-turn', key)}"
        event = self._append_service_command(
            trace_id=trace_id,
            run_id=run_id,
            turn_id=turn_id,
            working_set_revision=current.revision + 1,
            key=key,
            kind="resume",
            data={
                "request_hash": request_hash,
                "task_contract": _json(contract),
                "response": {"status": "queued"},
                "replayed_events": rebuilt.replayed_events,
            },
            cause=previous,
            contract=contract,
        )
        current = self._append_snapshot(current, self._next_snapshot(current, event))
        head = self.store.get_session(investigation_id)
        self.store.update_session_head(
            investigation_id,
            expected_revision=head["revision"],
            status="queued",
        )
        return self._result(
            investigation_id,
            working_set=current,
            replayed_events=rebuilt.replayed_events,
        )

    # ------------------------------------------------------------------ multi-source

    def multisource(
        self,
        context: SessionTurnContext,
        sources: Iterable[Any],
        *,
        topology: Any = None,
    ) -> Any:
        """Bind T120-T124 to the current parent ReAct/041 invocation context."""

        from .multisource import MultiSourceCoordinator

        joint_state = None
        trace_id = self._trace_id(context.investigation_id)
        for _event, data in reversed(self._commands(trace_id, kind="multisource_update")):
            if data.get("joint_state") is not None \
                    and int(data.get("working_set_revision") or 0) <= context.working_set.revision:
                joint_state = data["joint_state"]
                break
        return MultiSourceCoordinator(
            self,
            context,
            sources,
            topology=topology,
            joint_state=joint_state,
        )

    def apply_multisource_update(
        self,
        context: SessionTurnContext,
        *,
        updates: Mapping[str, Any],
        joint_state: Any,
        selection_reason: Reason,
        idempotency_key: str,
    ) -> WorkingSet:
        """Persist one accepted parent projection and its rich trace evidence.

        Only the unchanged SourceJointState schema subset enters WorkingSet.  The
        rich joint state (timezone, failures, dependencies and costs) is stored in
        the same 041 command, so it remains recoverable without a second ledger.
        """

        investigation_id = context.investigation_id
        current = self.store.current_working_set(investigation_id)
        if current is None or current.trace_cursor.run_id != context.run_id:
            raise SessionError("superseded", status=409)
        allowed = {"question_graph", "hypothesis_set", "evidence_graph_ref", "source_joint_state"}
        unknown = set(updates) - allowed
        if unknown:
            raise SessionError("invalid_parent_update", status=409)
        normalized = dict(updates)
        if "question_graph" in normalized and not isinstance(normalized["question_graph"], QuestionGraph):
            normalized["question_graph"] = QuestionGraph.model_validate(normalized["question_graph"])
        if "hypothesis_set" in normalized and not isinstance(normalized["hypothesis_set"], HypothesisSet):
            normalized["hypothesis_set"] = HypothesisSet.model_validate(normalized["hypothesis_set"])
        if "evidence_graph_ref" in normalized and not isinstance(normalized["evidence_graph_ref"], EvidenceGraphRef):
            normalized["evidence_graph_ref"] = EvidenceGraphRef.model_validate(normalized["evidence_graph_ref"])
        trace_id = current.trace_cursor.trace_id
        contract = self._current_contract(investigation_id)
        previous = self._commands(trace_id)[-1][0]
        request_hash = self._request_hash(
            "multisource_update",
            idempotency_key,
            investigation_id,
            current.revision,
            contract,
            {
                "updates": _json(normalized),
                "joint_state": _json(joint_state),
                "selection_reason": selection_reason.model_dump(mode="json"),
            },
        )
        event = self._append_service_command(
            trace_id=trace_id,
            run_id=context.run_id,
            turn_id=context.turn_id,
            working_set_revision=current.revision + 1,
            key=f"{idempotency_key}.parent",
            kind="multisource_update",
            data={
                "request_hash": request_hash,
                "updates": _json(normalized),
                "joint_state": _json(joint_state),
                "selection_reason": selection_reason.model_dump(mode="json"),
                "response": {"status": "accepted"},
            },
            cause=previous,
            contract=contract,
        )
        candidate = self._next_snapshot(current, event, **normalized)
        return self._append_snapshot(current, candidate)

    # ------------------------------------------------------------------ projections

    def _current_contract(self, investigation_id: str) -> TaskContract:
        trace_id = self._trace_id(investigation_id)
        for _event, data in reversed(self._commands(trace_id)):
            if data.get("task_contract") is not None:
                return TaskContract.model_validate(data["task_contract"])
        raise SessionError("session_state_invalid", status=409)

    def _result(
        self,
        investigation_id: str,
        *,
        working_set: WorkingSet | Mapping[str, Any] | None = None,
        stop_decision: StopDecision | None = None,
        replayed_events: int = 0,
        recovery_status: str | None = None,
        reopened_question_ids: tuple[str, ...] = (),
        audit_only_cost_entries: tuple[dict[str, Any], ...] = (),
        unmerged_coverage: tuple[dict[str, Any], ...] = (),
        quarantined_evidence_refs: tuple[dict[str, Any], ...] = (),
        multisource: dict[str, Any] | None = None,
    ) -> SessionResult:
        head = self.store.get_session(investigation_id)
        current = working_set if isinstance(working_set, WorkingSet) else self.store.current_working_set(investigation_id)
        if current is None:
            raise SessionError("session_state_invalid", status=409)
        trace_id = self._trace_id(investigation_id)
        commands = self._commands(trace_id)
        sources: Any = None
        for _event, data in commands:
            if data.get("source_refs") is not None:
                sources = copy.deepcopy(data["source_refs"])
        if sources is None:
            raise SessionError("session_state_invalid", status=409)
        contract = self._current_contract(investigation_id)
        if multisource is None:
            for _event, data in reversed(commands):
                if data.get("command") == "multisource_update" and data.get("joint_state") is not None \
                        and int(data.get("working_set_revision") or 0) <= current.revision:
                    multisource = copy.deepcopy(data["joint_state"])
                    break
        current_run_id = current.trace_cursor.run_id
        latest = next(
            (
                data
                for _event, data in reversed(commands)
                if data.get("run_id") == current_run_id
            ),
            commands[-1][1] if commands else {},
        )
        terminal_reason = None
        for event in reversed(self._events(trace_id)):
            if event["event_type"] == "finished" and event["payload"].get("scope") == "run" \
                    and event["run_id"] == current_run_id:
                raw = event["payload"].get("terminal_reason")
                if raw is not None:
                    terminal_reason = {
                        "code": raw["code"],
                        "text": copy.deepcopy(raw["text"]),
                        "evidence_ids": [item["id"] for item in raw.get("evidence_refs", [])],
                    }
                break
        session = {
            "schema_version": "1.1.0",
            "investigation_id": investigation_id,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "conversation_id": head.get("conversation_id"),
            "parent_investigation_id": head.get("parent_investigation_id"),
            "root_investigation_id": head.get("root_investigation_id") or investigation_id,
            "source_refs": sources,
            "task_contract": contract.model_dump(mode="json"),
            "working_set": current.model_dump(mode="json"),
            "trace_ref": copy.deepcopy(head["trace_ref"]),
            "status": head["status"],
            "run_id": current_run_id,
            "turn_id": latest.get("turn_id") or current_run_id,
            "revision": int(head["revision"]),
            "terminal_reason": terminal_reason,
            "created_at": head["created_at"],
            "updated_at": head["updated_at"],
            "as_of": current.as_of.isoformat(),
        }
        return SessionResult(
            session=session,
            stop_decision=stop_decision,
            replayed_events=replayed_events,
            recovery_status=recovery_status,
            reopened_question_ids=reopened_question_ids,
            audit_only_cost_entries=audit_only_cost_entries,
            unmerged_coverage=unmerged_coverage,
            quarantined_evidence_refs=quarantined_evidence_refs,
            multisource=multisource,
        )

    def get(self, investigation_id: str) -> SessionResult:
        return self._result(investigation_id)


def build_shadow_comparison(
    *,
    primary: Any,
    shadow: Any,
    trace: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """T178: build a side-effect-free shadow comparison record (applied=False)."""
    trace_map = dict(trace or {})
    primary_ok = bool(getattr(primary, "ok", False))
    shadow_ok = bool(shadow is not None and getattr(shadow, "ok", False))
    primary_text = str(getattr(primary, "text", "") or "").strip()
    shadow_text = str(getattr(shadow, "text", "") or "").strip() if shadow is not None else ""
    primary_tools = list(getattr(primary, "tool_trace", None) or ())
    shadow_tools = list(getattr(shadow, "tool_trace", None) or ()) if shadow is not None else []
    reason_code = str(
        trace_map.get("reason_code")
        or (getattr(shadow, "reason", "") if shadow is not None else "")
        or ("ok" if shadow_ok else "shadow_unavailable")
    )
    return {
        "applied": False,
        "status": "compared" if shadow_ok else "shadow_failed",
        "reason_code": reason_code,
        "primary_ok": primary_ok,
        "shadow_ok": shadow_ok,
        "primary_engine": str(getattr(primary, "engine", "") or ""),
        "shadow_engine": str(getattr(shadow, "engine", "") or "") if shadow is not None else None,
        "text_match": bool(shadow_ok and primary_text == shadow_text),
        "primary_tool_count": len(primary_tools),
        "shadow_tool_count": len(shadow_tools),
        "tool_count_delta": len(shadow_tools) - len(primary_tools),
        "inheritance": copy.deepcopy(trace_map.get("inheritance")),
    }


InvestigationSessionService = InvestigationSession

__all__ = [
    "InvestigationSession",
    "InvestigationSessionService",
    "SessionResult",
    "SessionTurnContext",
    "SessionTurnResult",
    "SourceRef",
    "TurnRunner",
    "build_shadow_comparison",
]
