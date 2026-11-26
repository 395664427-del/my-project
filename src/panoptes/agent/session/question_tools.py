"""043 T048: typed, immutable ``update_question_graph`` domain tool.

The tool validates a complete proposed graph before exposing it to the session.
It performs no tool selection and has no persistence or runtime side effects.
A caller merges the returned revision into WorkingSet through the normal
session/trace protocol.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import Field, StrictBool, model_validator

from .contracts import (
    AwareDatetime,
    InvestigationId,
    NonEmptyStr,
    QuestionGraph,
    QuestionGraphId,
    QuestionId,
    QuestionNode,
    QuestionStatus,
    Reason,
    SessionContractModel,
)


class QuestionTransition(SessionContractModel):
    """One explicit forward state-machine edge."""

    question_id: QuestionId
    status: QuestionStatus
    reason: Reason | None = None
    evidence_ids: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _unique_evidence(self) -> QuestionTransition:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("transition evidence_ids must be unique")
        return self


class QuestionReopen(SessionContractModel):
    """A review/withdrawal/refutation edge, never a direct terminal overwrite."""

    question_id: QuestionId
    reason: Reason
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_evidence(self) -> QuestionReopen:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("reopen evidence_ids must be unique")
        return self


class QuestionGraphUpdate(SessionContractModel):
    """Full structural proposal plus explicit status operations.

    ``questions``/``root_question_ids`` may be omitted for a status-only
    update.  Supplying an empty list is different: it is always rejected as an
    empty graph, never interpreted as a successful empty plan.
    """

    investigation_id: InvestigationId
    root_question_ids: tuple[QuestionId, ...] | None = None
    questions: tuple[QuestionNode, ...] | None = None
    transitions: tuple[QuestionTransition, ...] = ()
    reopens: tuple[QuestionReopen, ...] = ()
    close: StrictBool = False

    @model_validator(mode="after")
    def _non_empty_and_unambiguous(self) -> QuestionGraphUpdate:
        if self.questions is not None and not self.questions:
            raise ValueError("question graph must not be empty / 空子问题图")
        if self.root_question_ids is not None and not self.root_question_ids:
            raise ValueError("question graph roots must not be empty / 空根问题")
        operation_ids = [item.question_id for item in (*self.transitions, *self.reopens)]
        if len(set(operation_ids)) != len(operation_ids):
            raise ValueError("a question may have at most one status operation per update")
        if (
            self.questions is None
            and self.root_question_ids is None
            and not self.transitions
            and not self.reopens
            and not self.close
        ):
            raise ValueError("question graph update is empty")
        return self


def _next_graph_id(current: str, revision: int) -> str:
    base = re.sub(r"_r\d+$", "", current)
    return f"{base}_r{revision}"


def _open_status(questions: tuple[QuestionNode, ...]) -> str:
    required = [item for item in questions if item.requirement == "required"]
    if required and all(item.status == "cancelled" for item in required):
        return "cancelled"
    if any(item.status == "capability_blocked" for item in required):
        return "blocked"
    return "open"


def _graph_payload(
    graph: QuestionGraph,
    *,
    questions: tuple[QuestionNode, ...],
    roots: tuple[QuestionId, ...],
    as_of: AwareDatetime,
    new_graph_id: str | None,
) -> dict[str, Any]:
    revision = graph.revision + 1
    payload = graph.model_dump(mode="python")
    payload.update({
        "question_graph_id": new_graph_id or _next_graph_id(graph.question_graph_id, revision),
        "revision": revision,
        "as_of": as_of,
        "supersedes_graph_id": graph.question_graph_id,
        "root_question_ids": roots,
        "questions": questions,
        "status": _open_status(questions),
    })
    return payload


def _initial_graph(
    update: QuestionGraphUpdate,
    *,
    as_of: AwareDatetime,
    question_graph_id: str | None,
) -> QuestionGraph:
    if update.questions is None or update.root_question_ids is None:
        raise ValueError("initial question graph requires explicit questions and roots")
    graph_id = question_graph_id or f"qg_{update.investigation_id.removeprefix('inv_')}_r1"
    return QuestionGraph(
        question_graph_id=graph_id,
        investigation_id=update.investigation_id,
        revision=1,
        as_of=as_of,
        supersedes_graph_id=None,
        root_question_ids=update.root_question_ids,
        questions=update.questions,
        status=_open_status(update.questions),
    )


def _check_structural_edit(current: QuestionGraph, proposed: tuple[QuestionNode, ...]) -> None:
    """Required questions cannot disappear or be terminal-overwritten silently."""

    old = {item.question_id: item for item in current.questions}
    new = {item.question_id: item for item in proposed}
    missing_required = sorted(
        question_id for question_id, item in old.items()
        if item.requirement == "required" and question_id not in new
    )
    if missing_required:
        raise ValueError(f"required questions cannot be silently removed: {missing_required}")
    for question_id, previous in old.items():
        replacement = new.get(question_id)
        if replacement is None:
            continue
        if previous.status != replacement.status:
            raise ValueError(
                f"status of {question_id} must change through transitions/reopens, not structural overwrite",
            )
        if previous.requirement == "required" and replacement.requirement != "required":
            raise ValueError(f"required question {question_id} cannot be silently made optional")


def update_question_graph(
    current: QuestionGraph | Mapping[str, Any] | None,
    update: QuestionGraphUpdate | Mapping[str, Any],
    *,
    as_of: AwareDatetime | None = None,
    question_graph_id: QuestionGraphId | None = None,
) -> QuestionGraph:
    """Validate and append one or more explicit revisions to a QuestionGraph.

    Structural edits create one revision.  Every transition/reopen/close then
    uses the existing deterministic state machine and appends its own revision;
    no failed operation mutates the input graph.
    """

    before = (
        current
        if current is None or isinstance(current, QuestionGraph)
        else QuestionGraph.model_validate(current)
    )
    change = update if isinstance(update, QuestionGraphUpdate) else QuestionGraphUpdate.model_validate(update)
    if before is not None and before.investigation_id != change.investigation_id:
        raise ValueError("question graph investigation_id cannot change")
    timestamp = as_of or (before.as_of if before is not None else datetime.now(UTC))

    if before is None:
        graph = _initial_graph(change, as_of=timestamp, question_graph_id=question_graph_id)
    else:
        graph = before
        if change.questions is not None or change.root_question_ids is not None:
            questions = change.questions if change.questions is not None else before.questions
            roots = change.root_question_ids if change.root_question_ids is not None else before.root_question_ids
            _check_structural_edit(before, questions)
            graph = QuestionGraph.model_validate(_graph_payload(
                before,
                questions=questions,
                roots=roots,
                as_of=timestamp,
                new_graph_id=question_graph_id,
            ))

    for transition in change.transitions:
        graph = graph.transition(
            transition.question_id,
            transition.status,
            reason=transition.reason,
            evidence_ids=transition.evidence_ids,
            as_of=timestamp,
        )
    for reopen in change.reopens:
        graph = graph.reopen(
            reopen.question_id,
            reason=reopen.reason,
            evidence_ids=reopen.evidence_ids,
            as_of=timestamp,
        )
    if change.close:
        graph = graph.close(as_of=timestamp)
    return graph


__all__ = [
    "QuestionGraphUpdate",
    "QuestionReopen",
    "QuestionTransition",
    "update_question_graph",
]
