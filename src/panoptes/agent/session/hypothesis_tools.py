"""043 T049/T081: typed, evidence-bound ``update_hypotheses`` tool.

This is an immutable domain projection, not a planner, evidence store or second
executor.  Alternative explanations are retained by id.  When a real search
finds no second explanation, the result records that unknown and a falsifiable
next action instead of manufacturing a plausible hypothesis.
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import Field, StrictBool, model_validator

from .contracts import (
    AwareDatetime,
    InvestigationId,
    NonEmptyStr,
    SessionContractModel,
)
from .state import (
    Hypothesis,
    HypothesisAction,
    HypothesisSet,
    HypothesisSetId,
    HypothesisUnknown,
    NegativeMemoryRef,
)


class AlternativeSearch(SessionContractModel):
    """Auditable outcome of looking for a second, evidence-backed explanation."""

    status: Literal["identified", "none_identified"]
    query: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...] = ()
    unknowns: tuple[HypothesisUnknown, ...] = ()
    next_actions: tuple[HypothesisAction, ...] = ()

    @model_validator(mode="after")
    def _actual_search_and_honest_unknown(self) -> AlternativeSearch:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("alternative-search evidence_ids must be unique")
        action_ids = [item.action_id for item in self.next_actions]
        if len(set(action_ids)) != len(action_ids):
            raise ValueError("alternative-search action_id values must be unique")
        if self.status == "none_identified" and not self.unknowns:
            raise ValueError(
                "none_identified requires an explicit unknown, never a fabricated alternative / 必须显式未知",
            )
        return self


class HypothesisReopen(SessionContractModel):
    """New evidence, withdrawal or review rejection reopens a closed hypothesis."""

    hypothesis_id: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_evidence(self) -> HypothesisReopen:
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("hypothesis-reopen evidence_ids must be unique")
        return self


class HypothesisSetUpdate(SessionContractModel):
    """A full hypothesis proposal plus alternative-search and reopen facts."""

    investigation_id: InvestigationId
    hypotheses: tuple[Hypothesis, ...] | None = None
    alternative_search: AlternativeSearch | None = None
    reopens: tuple[HypothesisReopen, ...] = ()
    negative_memories: tuple[NegativeMemoryRef, ...] = ()
    settle: StrictBool = False

    @model_validator(mode="after")
    def _unambiguous_update(self) -> HypothesisSetUpdate:
        ids = [item.hypothesis_id for item in self.reopens]
        if len(set(ids)) != len(ids):
            raise ValueError("a hypothesis may be reopened at most once per update")
        memory_ids = [item.unit_id for item in self.negative_memories]
        if len(set(memory_ids)) != len(memory_ids):
            raise ValueError("negative memory unit_id values must be unique")
        if (
            self.hypotheses is None
            and self.alternative_search is None
            and not self.reopens
            and not self.settle
        ):
            raise ValueError("hypothesis update is empty")
        return self


class HypothesisSetRevision(HypothesisSet):
    """HypothesisSet plus the alternative-search fact absent from the T011 base."""

    alternative_search: AlternativeSearch | None = None


def _next_set_id(current: str, revision: int) -> str:
    base = re.sub(r"_r\d+$", "", current)
    return f"{base}_r{revision}"


def _revision(
    current: HypothesisSetRevision,
    *,
    hypotheses: tuple[Hypothesis, ...],
    alternative_search: AlternativeSearch | None,
    status: Literal["open", "settled"],
    as_of: AwareDatetime,
    new_set_id: str | None = None,
) -> HypothesisSetRevision:
    revision = current.revision + 1
    payload = current.model_dump(mode="python")
    payload.update({
        "hypothesis_set_id": new_set_id or _next_set_id(current.hypothesis_set_id, revision),
        "revision": revision,
        "as_of": as_of,
        "status": status,
        "hypotheses": hypotheses,
        "supersedes_set_id": current.hypothesis_set_id,
        "alternative_search": alternative_search,
    })
    return HypothesisSetRevision.model_validate(payload)


def _as_revision(current: HypothesisSet | Mapping[str, Any]) -> HypothesisSetRevision:
    if isinstance(current, HypothesisSetRevision):
        return current
    if isinstance(current, HypothesisSet):
        return HypothesisSetRevision.model_validate(current.model_dump(mode="python"))
    return HypothesisSetRevision.model_validate(current)


def _initial(
    update: HypothesisSetUpdate,
    *,
    as_of: AwareDatetime,
    hypothesis_set_id: str | None,
) -> HypothesisSetRevision:
    set_id = hypothesis_set_id or f"hs_{update.investigation_id.removeprefix('inv_')}_r1"
    return HypothesisSetRevision(
        hypothesis_set_id=set_id,
        investigation_id=update.investigation_id,
        revision=1,
        as_of=as_of,
        status="open",
        hypotheses=update.hypotheses or (),
        supersedes_set_id=None,
        alternative_search=update.alternative_search,
    )


def _check_status_edits(
    before: HypothesisSetRevision,
    proposed: tuple[Hypothesis, ...],
    reopen_ids: set[str],
) -> None:
    old = {item.hypothesis_id: item for item in before.hypotheses}
    for item in proposed:
        previous = old.get(item.hypothesis_id)
        if previous is None or previous.status == item.status:
            continue
        if item.hypothesis_id in reopen_ids and item.status == "active" \
                and previous.status in {"supported", "falsified", "undetermined"}:
            continue
        if previous.status == item.status:
            continue
        if previous.status in {"proposed", "active"} and item.status in {
            "supported", "falsified", "undetermined", "withdrawn",
        }:
            continue
        if previous.status in {"supported", "falsified", "undetermined"} \
                and item.status in {"active", "withdrawn"} and item.hypothesis_id in reopen_ids:
            continue
        raise ValueError(
            f"illegal hypothesis status edit {previous.status} -> {item.status}; use an explicit operation",
        )


def _check_alternatives(graph: HypothesisSetRevision) -> None:
    by_id = {item.hypothesis_id: item for item in graph.hypotheses}
    linked = {
        alternative_id
        for item in graph.hypotheses if item.status != "withdrawn"
        for alternative_id in item.alternative_hypothesis_ids
        if by_id[alternative_id].status != "withdrawn"
    }
    for item in graph.hypotheses:
        for alternative_id in item.alternative_hypothesis_ids:
            alternative = by_id[alternative_id]
            if alternative.status != "withdrawn" and not (
                alternative.support_evidence_ids or alternative.counter_evidence_ids
            ):
                raise ValueError(
                    f"alternative hypothesis {alternative_id} requires supporting or counter evidence / 替代解释需证据",
                )
    search = graph.alternative_search
    if search is None:
        if not linked:
            raise ValueError(
                "alternative explanations require an identified link or an explicit search/unknown / 替代解释",
            )
        return
    if search.status == "identified" and not linked:
        raise ValueError("identified alternative search requires at least one alternative hypothesis link")
    if search.status == "none_identified":
        if linked:
            raise ValueError("none_identified cannot silently discard existing alternative hypotheses")
        has_action = bool(search.next_actions) or any(
            item.next_actions for item in graph.hypotheses if item.status != "withdrawn"
        )
        if not has_action:
            raise ValueError(
                "none_identified requires a falsifiable next action or capability-backed attempt / 需要证伪动作",
            )


def _reopen(
    current: HypothesisSetRevision,
    request: HypothesisReopen,
    *,
    as_of: AwareDatetime,
) -> HypothesisSetRevision:
    by_id = {item.hypothesis_id: item for item in current.hypotheses}
    if request.hypothesis_id not in by_id:
        raise KeyError(request.hypothesis_id)
    hypothesis = by_id[request.hypothesis_id]
    if hypothesis.status not in {"supported", "falsified", "undetermined"}:
        raise ValueError("only supported/falsified/undetermined hypotheses can be reopened")
    payload = hypothesis.model_dump(mode="python")
    payload.update({
        "status": "active",
        "counter_evidence_ids": tuple(dict.fromkeys((
            *hypothesis.counter_evidence_ids,
            *request.evidence_ids,
        ))),
        "updated_at": as_of,
    })
    changed = Hypothesis.model_validate(payload)
    return _revision(
        current,
        hypotheses=tuple(
            changed if item.hypothesis_id == changed.hypothesis_id else item
            for item in current.hypotheses
        ),
        alternative_search=current.alternative_search,
        status="open",
        as_of=as_of,
    )


def update_hypotheses(
    current: HypothesisSet | Mapping[str, Any] | None,
    update: HypothesisSetUpdate | Mapping[str, Any],
    *,
    as_of: AwareDatetime | None = None,
    hypothesis_set_id: HypothesisSetId | None = None,
) -> HypothesisSetRevision:
    """Validate evidence/memory gates and return a new immutable set revision."""

    change = update if isinstance(update, HypothesisSetUpdate) else HypothesisSetUpdate.model_validate(update)
    # Gate every supplied negative memory before it can enter support, counter-
    # evidence, alternative-search evidence or a subsequent planning context.
    for memory in change.negative_memories:
        memory.as_evidence_unit_ref()

    before = None if current is None else _as_revision(current)
    if before is not None:
        if before.investigation_id != change.investigation_id:
            raise ValueError("hypothesis set investigation_id cannot change")
        if before.status == "withdrawn":
            raise ValueError("a withdrawn hypothesis set cannot be updated in place")
    timestamp = as_of or (before.as_of if before is not None else datetime.now(UTC))

    if before is None:
        graph = _initial(change, as_of=timestamp, hypothesis_set_id=hypothesis_set_id)
    else:
        graph = before
        structural = change.hypotheses is not None or (
            change.alternative_search is not None
            and change.alternative_search != before.alternative_search
        )
        if structural:
            hypotheses = change.hypotheses if change.hypotheses is not None else before.hypotheses
            search = change.alternative_search or before.alternative_search
            _check_status_edits(before, hypotheses, {item.hypothesis_id for item in change.reopens})
            graph = _revision(
                before,
                hypotheses=hypotheses,
                alternative_search=search,
                status="open",
                as_of=timestamp,
                new_set_id=hypothesis_set_id,
            )

    for reopen in change.reopens:
        graph = _reopen(graph, reopen, as_of=timestamp)
    if change.settle:
        if not graph.hypotheses:
            raise ValueError("an empty/unknown hypothesis set cannot be settled as complete")
        if before is None and not change.reopens:
            payload = graph.model_dump(mode="python")
            payload["status"] = "settled"
            graph = HypothesisSetRevision.model_validate(payload)
        else:
            graph = _revision(
                graph,
                hypotheses=graph.hypotheses,
                alternative_search=graph.alternative_search,
                status="settled",
                as_of=timestamp,
            )
    _check_alternatives(graph)
    return graph


__all__ = [
    "AlternativeSearch",
    "HypothesisReopen",
    "HypothesisSetRevision",
    "HypothesisSetUpdate",
    "update_hypotheses",
]
