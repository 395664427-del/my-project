"""043 T022 compound-skill nesting over the sole invocation/trace runtime.

A compound skill is a deterministic adapter over already catalogued tools.  It does
not choose an Agent, create a planner, start a run, or keep an event/cost store.
Every actual child is planned and executed by the same ``ToolInvocationWrapper``
as its parent, with 041 ``parent_invocation_id`` supplying the nesting relation.

Child observations, coverage and costs are written once by their own invocation.
The parent result contains only references and execution receipts, so projecting
the parent can never double-merge evidence or double-count model/local usage.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any

from .. import run_events
from .budget import DIMENSIONS
from .invocation import (
    ExecutionOutcome,
    InvocationError,
    PlanRequest,
    ToolDescriptor,
    ToolExecutionError,
    ToolInvocationWrapper,
)


@dataclass(frozen=True)
class CompoundSkillDescriptor:
    """A catalog/decomposition declaration, not an executable pipeline.

    ``as_tool_descriptor()`` deliberately defaults to no handler.  Consequently a
    generic descriptor cannot pretend to run media or a model before a real caller
    supplies an implementation through the ordinary invocation runtime.
    """

    capability_id: str
    step_capability_ids: tuple[str, ...]
    capability_version: str = "1.0.0"
    provider_id: str = "builtin.compound.descriptor"
    provider_version: str = "1.0.0"
    permission: str = "read"
    input_schema: Mapping[str, Any] = field(
        default_factory=lambda: {"type": "object", "additionalProperties": False},
    )

    def __post_init__(self) -> None:
        if not self.capability_id or not self.step_capability_ids:
            raise ValueError("compound descriptor requires capability and step ids")
        if len(set(self.step_capability_ids)) != len(self.step_capability_ids):
            raise ValueError("duplicate compound step capability id")
        if self.capability_id in self.step_capability_ids:
            raise ValueError("compound descriptor cannot contain itself")
        if self.permission not in {"read", "spend", "write"}:
            raise ValueError("invalid compound permission")

    def as_tool_descriptor(
        self,
        *,
        handler: Callable[[dict[str, Any]], ExecutionOutcome | Mapping[str, Any]] | None = None,
    ) -> ToolDescriptor:
        """Project to T017 without introducing a different execution engine."""
        return ToolDescriptor(
            capability_id=self.capability_id,
            capability_version=self.capability_version,
            provider_id=self.provider_id,
            provider_version=self.provider_version,
            input_schema=dict(self.input_schema),
            handler=handler,
            permission=self.permission,
            engine="openjiuwen.ReActAgent",
        )


def generic_compound_descriptors() -> tuple[CompoundSkillDescriptor, ...]:
    """Describe existing compound surfaces without executing any of them.

    The tuples are decomposition metadata only.  Actual invocations still require
    complete per-step ``PlanRequest`` values supplied by the current ReAct/caller.
    """
    definitions = (
        (
            "compound.pipeline.p0_p6",
            tuple(f"pipeline.p{index}" for index in range(7)),
        ),
        (
            "compound.statistics",
            (
                "statistics.scan",
                "statistics.ledger",
                "statistics.crops",
                "statistics.report",
                "statistics.hud",
            ),
        ),
        (
            "compound.monitoring",
            (
                "monitoring.scan",
                "monitoring.ledger",
                "monitoring.crops",
                "monitoring.report",
                "monitoring.hud",
            ),
        ),
        (
            "compound.superpod",
            (
                "superpod.plan",
                "superpod.execute",
                "superpod.merge",
                "superpod.coverage",
                "superpod.cost",
            ),
        ),
        (
            "compound.film_index",
            (
                "film.probe",
                "film.shots",
                "film.scenes",
                "film.characters",
                "film.acts",
                "film.qa",
            ),
        ),
    )
    return tuple(
        CompoundSkillDescriptor(capability_id=capability_id, step_capability_ids=steps)
        for capability_id, steps in definitions
    )


@dataclass(frozen=True)
class CompoundSkillCandidate:
    """Offline candidate metadata bound to an existing family, never a new family.

    Certification is deliberately not a writable flag on this declaration.  The
    separate T147 evaluator derives any certified state from real T147/T159
    evidence; this offline candidate therefore always projects as non-certified.
    """

    skill_id: str
    version: str
    descriptor: CompoundSkillDescriptor
    manifest_ref: str
    certification_ref: str

    @property
    def status(self) -> str:
        return "candidate"

    @property
    def certified(self) -> bool:
        return False


def traffic_report_candidate() -> CompoundSkillCandidate:
    """Wrap the traffic report in the existing P0–P6 family, not a sixth family."""

    descriptor = next(
        item for item in generic_compound_descriptors()
        if item.capability_id == "compound.pipeline.p0_p6"
    )
    return CompoundSkillCandidate(
        skill_id="traffic_report",
        version="1.0.0",
        descriptor=descriptor,
        manifest_ref="skills/traffic_report/manifest.json",
        certification_ref="specs/043-unified-investigation-session/eval/certification.md",
    )


def traffic_report_compound_descriptor() -> CompoundSkillDescriptor:
    """Return the exact reusable decomposition consumed by T017/T022."""

    return traffic_report_candidate().descriptor


def investigate_source_compound_descriptor() -> ToolDescriptor:
    """Expose the shared source-child tool through the compound catalog facade."""
    from .multisource import investigate_source_descriptor

    return investigate_source_descriptor()


class CompoundSkillExecutor:
    """Execute declared child requests inside one already-executing parent.

    The executor is intentionally synchronous and fail-fast.  It neither retries
    nor skips a failed child and never confirms a pending invocation.  A parent
    succeeds only when every declared child actually executed and succeeded.
    """

    def __init__(
        self,
        invocations: ToolInvocationWrapper,
        *,
        wall_clock: Callable[[], float] = time.monotonic,
        cpu_clock: Callable[[], float] = time.process_time,
    ) -> None:
        self.invocations = invocations
        self._wall_clock = wall_clock
        self._cpu_clock = cpu_clock
        # The ordinary T017 wrapper calls handlers with arguments only.  This
        # ContextVar supplies the already-executing parent identity to the compound
        # adapter without changing that wrapper or introducing a second runtime.
        self._active_parent: ContextVar[tuple[str, Any] | None] = ContextVar(
            f"compound_parent_{id(self)}",
            default=None,
        )

    def _discover_executing_parent(self, descriptor: CompoundSkillDescriptor) -> str:
        """Recover the parent from 041 when the stock Session adapter executes it.

        ``SessionRuntimeAdapter`` intentionally calls the ordinary wrapper directly.
        In that path there is no ContextVar, so the currently executing invocation
        for this run/turn/capability is the only safe parent identity.  Ambiguity is
        rejected rather than guessing.
        """
        events = run_events.read_trace(
            self.invocations.db,
            self.invocations.tenant_id,
            self.invocations.user_id,
            self.invocations.trace_id,
        )
        candidates = [
            view
            for view in run_events.project_trace(events)["invocations"].values()
            if view["run_id"] == self.invocations.run_id
            and view["turn_id"] == self.invocations.turn_id
            and view["execution_status"] == "executing"
            and view["planned"]["payload"]["capability"]["capability_id"] == descriptor.capability_id
        ]
        if len(candidates) != 1:
            raise ToolExecutionError("compound_parent_context_required")
        return candidates[0]["invocation_id"]

    @staticmethod
    def _argument_steps(parent: Mapping[str, Any], value: Any) -> tuple[PlanRequest, ...]:
        if not isinstance(value, list):
            raise ToolExecutionError("compound_steps_required")
        allowed = {
            "capability_id", "arguments", "why", "expected_evidence_gain", "gap_kind",
            "estimated_usage", "coverage_intent", "idempotency_key", "hypothesis_id",
            "estimated_budget_left", "money", "spend_policy", "essential", "invocation_id",
            "plan_revision", "occurred_at",
        }
        required = {
            "capability_id", "arguments", "why", "expected_evidence_gain", "gap_kind",
            "estimated_usage", "coverage_intent", "idempotency_key",
        }
        requests: list[PlanRequest] = []
        try:
            for item in value:
                if not isinstance(item, Mapping) or not required <= set(item) or set(item) - allowed:
                    raise ToolExecutionError("compound_invalid_step_request")
                requests.append(PlanRequest(
                    working_set_revision=parent["working_set_revision"],
                    question_id=parent["question_id"],
                    hypothesis_id=item.get("hypothesis_id", parent["hypothesis_id"]),
                    parent_invocation_id=parent["invocation_id"],
                    capability_id=item["capability_id"],
                    arguments=dict(item["arguments"]),
                    why=dict(item["why"]),
                    expected_evidence_gain=dict(item["expected_evidence_gain"]),
                    gap_kind=item["gap_kind"],
                    estimated_usage=dict(item["estimated_usage"]),
                    estimated_budget_left=(
                        dict(item["estimated_budget_left"])
                        if item.get("estimated_budget_left") is not None else None
                    ),
                    coverage_intent=dict(item["coverage_intent"]),
                    idempotency_key=item["idempotency_key"],
                    invocation_id=item.get("invocation_id"),
                    money=item.get("money"),
                    spend_policy=item.get("spend_policy"),
                    essential=bool(item.get("essential", False)),
                    plan_revision=int(item.get("plan_revision", 1)),
                    occurred_at=item.get("occurred_at"),
                ))
        except (TypeError, ValueError):
            raise ToolExecutionError("compound_invalid_step_request") from None
        return tuple(requests)

    def as_tool_descriptor(self, descriptor: CompoundSkillDescriptor) -> ToolDescriptor:
        """Bind a declared parent to this executor's ordinary T017 execution.

        Callers may use :meth:`execute` with a separate request iterable, or the
        stock ``ToolInvocationWrapper.execute`` with complete child intents in
        ``arguments["steps"]``.  Both paths use the same wrapper and 041 parent.
        This method never generates a plan on the model's behalf.
        """

        def handler(arguments: dict[str, Any]) -> ExecutionOutcome:
            active = self._active_parent.get()
            if active is None:
                parent_invocation_id = self._discover_executing_parent(descriptor)
                parent = self.invocations.get(parent_invocation_id)
                requests = self._argument_steps(parent, arguments.get("steps"))
            else:
                parent_invocation_id, supplied_steps = active
                parent = self.invocations.get(parent_invocation_id)
                if parent["capability_id"] != descriptor.capability_id:
                    raise ToolExecutionError("compound_parent_context_required")
                steps = supplied_steps(arguments) if callable(supplied_steps) else supplied_steps
                requests = tuple(steps)
            if parent["capability_id"] != descriptor.capability_id:
                raise ToolExecutionError("compound_parent_context_required")
            if tuple(request.capability_id for request in requests) != descriptor.step_capability_ids:
                raise ToolExecutionError("compound_steps_mismatch")
            return self.run(parent_invocation_id=parent_invocation_id, steps=requests)

        return descriptor.as_tool_descriptor(handler=handler)

    def execute(
        self,
        parent_invocation_id: str,
        *,
        steps: Iterable[PlanRequest] | Callable[[dict[str, Any]], Iterable[PlanRequest]],
        current_working_set_revision: int | None = None,
        gap_kind: str | None = None,
        hypothesis_id: str | None = None,
        spend_policy: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute one registered parent through the same T017 wrapper.

        The context is scoped to this invocation and reset in ``finally``.  Nested
        child executions still use ``self.run`` and therefore share the same trace,
        run, lease, revision fencing and late-result policy.
        """
        token = self._active_parent.set((parent_invocation_id, steps))
        try:
            return self.invocations.execute(
                parent_invocation_id,
                current_working_set_revision=current_working_set_revision,
                gap_kind=gap_kind,
                hypothesis_id=hypothesis_id,
                spend_policy=spend_policy,
            )
        finally:
            self._active_parent.reset(token)

    @staticmethod
    def _unique(values: Iterable[str]) -> list[str]:
        return list(dict.fromkeys(values))

    def _report(
        self,
        parent_invocation_id: str,
        receipts: list[dict[str, Any]],
        planned_ids: list[str],
        failures: list[dict[str, Any]],
    ) -> dict[str, Any]:
        accepted = [item for item in receipts if item["execution_status"] != "late_rejected"]
        late = [item for item in receipts if item["execution_status"] == "late_rejected"]

        def refs(name: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            values = [ref for receipt in rows for ref in receipt[name]]
            by_id = {ref["id"]: ref for ref in values}
            return [by_id[ref_id] for ref_id in self._unique(ref["id"] for ref in values)]

        def named(name: str, key: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            values = [value for receipt in rows for value in receipt[name]]
            by_id = {value[key]: value for value in values}
            return [by_id[value_id] for value_id in self._unique(value[key] for value in values)]

        cost_entry_ids = self._unique(
            entry_id for receipt in accepted for entry_id in receipt["cost_entry_ids"]
        )
        audit_only_cost_entry_ids = self._unique(
            entry_id for receipt in late for entry_id in receipt["cost_entry_ids"]
        )
        return {
            "schema_version": "panoptes.compound_execution@1",
            "parent_invocation_id": parent_invocation_id,
            "status": "failed" if failures else "succeeded",
            "steps": receipts,
            "actual_child_invocation_ids": [
                receipt["invocation_id"] for receipt in receipts
            ],
            "planned_child_invocation_ids": planned_ids,
            "evidence_refs": refs("evidence_refs", accepted),
            "coverage_refs": refs("coverage_refs", accepted),
            "cost_entry_ids": cost_entry_ids,
            "artifacts": named("artifacts", "artifact_id", accepted),
            "deliveries": named("deliveries", "delivery_id", accepted),
            "audit_only_cost_entry_ids": audit_only_cost_entry_ids,
            "audit_only_artifacts": named("artifacts", "artifact_id", late),
            "audit_only_deliveries": named("deliveries", "delivery_id", late),
            "failures": failures,
        }

    def _parent_outcome(
        self,
        parent: Mapping[str, Any],
        report: dict[str, Any],
        *,
        wall_started: float,
        cpu_started: float,
    ) -> ExecutionOutcome:
        """Account only for this orchestrator; child entries stay with children."""
        usage: dict[str, Any] = {dimension: 0 for dimension in DIMENSIONS}
        usage["wall_s"] = max(0.0, float(self._wall_clock() - wall_started))
        usage["cpu_s"] = max(0.0, float(self._cpu_clock() - cpu_started))
        usage["unknown_dimensions"] = []
        entry = {
            "entry_id": f"cost_{parent['invocation_id']}_compound",
            "kind": "tool",
            "capability_id": parent["capability_id"],
            "model_profile_id": None,
            "prompt_version": None,
            "usage": usage,
        }
        return ExecutionOutcome(cost_entries=(entry,), result=report)

    def _terminal_result(self, invocation_id: str) -> dict[str, Any]:
        events = run_events.read_trace(
            self.invocations.db,
            self.invocations.tenant_id,
            self.invocations.user_id,
            self.invocations.trace_id,
        )
        for event in reversed(events):
            if event.get("invocation_id") != invocation_id:
                continue
            if event["event_type"] == "finished" and event["payload"].get("scope") == "invocation":
                return dict(event["payload"].get("result") or {})
            if event["event_type"] == "rejected" \
                    and event["payload"].get("rejection_kind") == "late_result":
                return dict(event["payload"]["late_result"].get("result") or {})
        return {}

    def _receipt(self, terminal: Mapping[str, Any]) -> dict[str, Any]:
        execution = terminal["execution"]
        assert execution is not None  # caller accepts actual executions only
        evidence_refs = [
            {"kind": "observation", "id": evidence_id}
            for evidence_id in execution["observation_ids"]
        ]
        coverage_refs = [
            {"kind": "coverage", "id": coverage_id}
            for coverage_id in execution["coverage_observation_ids"]
        ]
        result = self._terminal_result(terminal["invocation_id"])
        return {
            "invocation_id": terminal["invocation_id"],
            "capability_id": terminal["capability_id"],
            "execution_status": terminal["execution_status"],
            "arguments": execution["actual_arguments"],
            "arguments_hash": execution["actual_arguments_hash"],
            "why": terminal["why"],
            "expected_evidence_gain": terminal["expected_evidence_gain"],
            "estimated_cost": terminal["estimated_cost"],
            "actual_budget_left": terminal["actual_budget_left"],
            "coverage_intent": terminal["coverage_intent"],
            "evidence_refs": evidence_refs,
            "coverage_refs": coverage_refs,
            "cost_entry_ids": execution["cost_entry_ids"],
            "artifacts": list(result.get("artifacts") or []),
            "deliveries": list(result.get("deliveries") or []),
            "error": execution["error"],
        }

    @staticmethod
    def _failure(
        terminal: Mapping[str, Any] | None,
        *,
        invocation_id: str | None,
        code: str,
    ) -> dict[str, Any]:
        return {
            "invocation_id": invocation_id,
            "execution_status": terminal["execution_status"] if terminal else "not_executed",
            "code": code,
        }

    def run(
        self,
        *,
        parent_invocation_id: str,
        steps: Iterable[PlanRequest],
    ) -> ExecutionOutcome:
        """Plan/execute each request once and return the parent's safe outcome.

        Replaying the same requests returns the existing 041 invocations.  Evidence
        and coverage references are gathered from accepted terminal projections;
        late executions therefore cannot contribute valid parent references.
        """
        wall_started = self._wall_clock()
        cpu_started = self._cpu_clock()
        parent = self.invocations.get(parent_invocation_id)
        requests = tuple(steps)
        receipts: list[dict[str, Any]] = []
        planned_ids: list[str] = []
        failures: list[dict[str, Any]] = []

        def finish(code: str | None = None) -> ExecutionOutcome:
            report = self._report(parent_invocation_id, receipts, planned_ids, failures)
            outcome = self._parent_outcome(
                parent,
                report,
                wall_started=wall_started,
                cpu_started=cpu_started,
            )
            if code is not None:
                raise ToolExecutionError(code, outcome=outcome)
            return outcome

        if parent["execution_status"] != "executing":
            failures.append(self._failure(
                parent,
                invocation_id=parent_invocation_id,
                code="compound_parent_not_executing",
            ))
            return finish("compound_parent_not_executing")
        if not requests:
            failures.append(self._failure(
                None,
                invocation_id=None,
                code="compound_no_executed_steps",
            ))
            return finish("compound_no_executed_steps")

        invalid_request = any(
            not isinstance(request, PlanRequest)
            or request.working_set_revision != parent["working_set_revision"]
            or request.parent_invocation_id not in {None, parent_invocation_id}
            for request in requests
        )
        if invalid_request:
            failures.append(self._failure(
                None,
                invocation_id=None,
                code="compound_invalid_step_request",
            ))
            return finish("compound_invalid_step_request")
        idempotency_keys = [request.idempotency_key for request in requests]
        if len(set(idempotency_keys)) != len(idempotency_keys):
            failures.append(self._failure(
                None,
                invocation_id=None,
                code="compound_invalid_step_request",
            ))
            return finish("compound_invalid_step_request")

        for request in requests:
            child_request = replace(request, parent_invocation_id=parent_invocation_id)
            terminal: dict[str, Any] | None = None
            child_id = request.invocation_id
            try:
                planned = self.invocations.plan(child_request)
                child_id = planned["invocation_id"]
                planned_ids.append(child_id)
                terminal = self.invocations.execute(child_id)
            except (InvocationError, run_events.TraceEventError) as exc:
                failures.append(self._failure(
                    terminal,
                    invocation_id=child_id,
                    code=exc.code,
                ))
                return finish("compound_child_not_executed")

            if terminal["execution"] is None:
                failures.append(self._failure(
                    terminal,
                    invocation_id=terminal["invocation_id"],
                    code="compound_child_not_executed",
                ))
                return finish("compound_child_not_executed")

            receipt = self._receipt(terminal)
            receipts.append(receipt)
            if terminal["execution_status"] != "succeeded":
                error = terminal["execution"].get("error") or {}
                failures.append(self._failure(
                    terminal,
                    invocation_id=terminal["invocation_id"],
                    code=error.get("code") or terminal["execution_status"],
                ))
                code = (
                    "compound_child_late_rejected"
                    if terminal["execution_status"] == "late_rejected"
                    else "compound_child_failed"
                )
                return finish(code)

        return finish()


__all__ = [
    "CompoundSkillCandidate",
    "CompoundSkillDescriptor",
    "CompoundSkillExecutor",
    "generic_compound_descriptors",
    "investigate_source_compound_descriptor",
    "traffic_report_candidate",
    "traffic_report_compound_descriptor",
]
