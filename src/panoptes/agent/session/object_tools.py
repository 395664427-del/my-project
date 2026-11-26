"""Model-facing adapters for the typed investigation-state tools.

The model *proposes*; the session *owns* identity and *applies*.  This module is
the only place where a model-authored intent becomes a domain mutation:

* the investigation id, the question id and the hypothesis id are derived or
  validated against the live session state — they are never taken from the
  model, for the same reason the coverage question id is session-owned
  (T172/T182): an agent that may invent its own identity can also answer a
  different question than the one that was asked;
* every cited evidence id must already exist among the session's accepted
  observations, so a model cannot mint a citation that was never observed;
* the structural boilerplate a model should not have to author (acceptance
  criteria, required-evidence policy, hypothesis timestamps, ids) is derived
  deterministically here;
* every mutation is validated by the existing domain tools
  (:mod:`question_tools`, :mod:`hypothesis_tools`) and returned as an immutable
  state object.  Nothing here persists: the session merges the returned object
  into its WorkingSet through the normal revision protocol.

The entity registry is deliberately **not** here.  ``EntityRegistry`` has no
home in the WorkingSet, and the session's ``EntityGraph`` demands geometry that
only the perception layer can supply; counts must be derived from detection
evidence, never asserted by the model.  That bridge is tracked separately
instead of being faked here.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from typing import Any

from .contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from .hypothesis_tools import HypothesisSetRevision, update_hypotheses
from .question_tools import update_question_graph
from .state import Hypothesis, HypothesisSet, HypothesisUnknown, HypothesisAction

#: Model-facing actions.  One action per call keeps the schema flat and the
#: failure attributable — a rejected call names the action that was refused.
QUESTION_ACTIONS = ("add", "transition", "reopen")
HYPOTHESIS_ACTIONS = ("add", "support", "falsify", "undetermined", "withdraw")

#: The claim policy the derived acceptance criteria point at.  It names the
#: session's own claim policy rather than inventing a per-model policy.
EVIDENCE_POLICY_REF = "investigation-session-claim-policy@1.0"

#: Reason codes are machine-readable; the model supplies the human text.
REASON_CODES = {
    "add": "sub_question_added",
    "transition": "question_status_changed",
    "reopen": "question_reopened",
    "support": "hypothesis_supported",
    "falsify": "hypothesis_falsified",
    "undetermined": "hypothesis_undetermined",
    "withdraw": "hypothesis_withdrawn",
    "propose_claim": "claim_proposed",
}

CLAIM_PROPOSAL_TYPES = (
    "scene_attribute",
    "temporal_localization",
    "unique_entity_count",
    "action_count_attribution",
    "holding_handover",
    "mechanism",
    "cross_source_association",
    "negative",
    "high_risk_event",
    "other",
)
CLAIM_POLARITIES = ("affirmative", "negative", "uncertain")


class ObjectToolError(ValueError):
    """A model-authored mutation was refused before it touched the session."""

    def __init__(self, code: str, detail_zh: str, detail_en: str) -> None:
        super().__init__(code)
        self.code = str(code or "object_tool_error")
        self.detail_zh = str(detail_zh or "")
        self.detail_en = str(detail_en or "")

    def as_payload(self) -> dict[str, Any]:
        return {
            "error": self.code,
            "reason_code": self.code,
            "detail_zh": self.detail_zh,
            "detail_en": self.detail_en,
        }


def _text(zh: str, en: str, *, field: str) -> LocalizedText:
    """Bilingual text is mandatory: the session speaks two languages."""

    value_zh = str(zh or "").strip()
    value_en = str(en or "").strip()
    if not value_zh or not value_en:
        raise ObjectToolError(
            "missing_bilingual_text",
            f"{field} 必须同时给出中文与英文 / both zh and en are required for {field}",
            f"{field} must carry both the zh and the en text",
        )
    return LocalizedText(zh=value_zh, en=value_en)


def _reason(
    code: str,
    zh: str,
    en: str,
    evidence_ids: Sequence[str],
) -> Reason:
    return Reason(
        code=code,
        text=_text(zh, en, field="reason"),
        evidence_ids=tuple(evidence_ids),
    )


def _evidence(
    evidence_ids: Iterable[str],
    known: Iterable[str] | None,
) -> tuple[str, ...]:
    """Only already-observed evidence may be cited."""

    ids = tuple(dict.fromkeys(
        str(item).strip() for item in (evidence_ids or ()) if str(item).strip()
    ))
    if known is None:
        return ids
    accepted = set(known)
    unknown = [item for item in ids if item not in accepted]
    if unknown:
        raise ObjectToolError(
            "unknown_evidence_id",
            f"引用的证据不在本次会话已接受的观测里：{unknown}",
            f"cited evidence is not among the session's accepted observations: {unknown}",
        )
    return ids


def _initial_status(status: str) -> str:
    """A newly added sub-question starts as planned, not as a conclusion."""

    wanted = str(status or "").strip().lower()
    if wanted in {"pending", "investigating"}:
        return wanted
    return "investigating"


def _next_question_id(graph: QuestionGraph) -> str:
    used = {node.question_id for node in graph.questions}
    index = 1
    while f"q_{index}" in used:
        index += 1
    return f"q_{index}"


def _next_hypothesis_ids(hypotheses: Iterable[Hypothesis], count: int) -> tuple[str, ...]:
    used = {item.hypothesis_id for item in hypotheses}
    taken: list[str] = []
    index = 1
    while len(taken) < count:
        candidate = f"hyp_{index}"
        index += 1
        if candidate in used:
            continue
        taken.append(candidate)
    return tuple(taken)


def _open_required_question(graph: QuestionGraph) -> str | None:
    for node in graph.questions:
        if node.requirement == "required" and node.status not in node.allowed_terminal_states:
            return node.question_id
    return graph.questions[0].question_id if graph.questions else None


def _domain(operation: Any, *, code: str) -> Any:
    """Run a domain operation and translate its refusal into a tool error.

    The domain state machine and its validators own the rules; the model only
    ever sees the reason, never a Python traceback.
    """

    try:
        return operation()
    except ObjectToolError:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        message = str(exc)
        raise ObjectToolError(
            code,
            f"会话状态拒绝了这次修改：{message}",
            f"the session state refused this change: {message}",
        ) from exc


def _replace(hypothesis: Hypothesis, **changes: Any) -> Hypothesis:
    """Rebuild a hypothesis through validation — never a blind ``model_copy``."""

    payload = hypothesis.model_dump(mode="python")
    payload.update(changes)
    return Hypothesis.model_validate(payload)


def apply_question_action(
    graph: QuestionGraph,
    *,
    action: str,
    question_id: str = "",
    parent_question_id: str = "",
    text_zh: str = "",
    text_en: str = "",
    requirement: str = "optional",
    status: str = "",
    reason_zh: str = "",
    reason_en: str = "",
    evidence_ids: Sequence[str] = (),
    known_evidence_ids: Iterable[str] | None = None,
) -> QuestionGraph:
    """Apply one model-authored question-graph operation.

    The investigation id is taken from the graph, never from the model.
    """

    verb = str(action or "").strip().lower()
    if verb not in QUESTION_ACTIONS:
        raise ObjectToolError(
            "unknown_action",
            f"未知的动作：{verb}；可用动作：{', '.join(QUESTION_ACTIONS)}",
            f"unknown action: {verb}; allowed: {', '.join(QUESTION_ACTIONS)}",
        )
    evidence = _evidence(evidence_ids, known_evidence_ids)

    if verb == "add":
        text = _text(text_zh, text_en, field="text")
        parent = str(parent_question_id or "").strip()
        if not parent:
            parent = _open_required_question(graph) or ""
        if not parent:
            raise ObjectToolError(
                "no_parent_question",
                "当前问题图没有可挂载的父问题",
                "the question graph has no parent question to attach to",
            )
        known_ids = {node.question_id for node in graph.questions}
        if parent not in known_ids:
            raise ObjectToolError(
                "unknown_parent_question",
                f"父问题不存在：{parent}",
                f"unknown parent question: {parent}",
            )
        new_id = _next_question_id(graph)
        node = QuestionNode(
            question_id=new_id,
            parent_id=parent,
            text=text,
            requirement="required" if str(requirement or "").strip().lower() == "required" else "optional",
            acceptance_criteria=(AcceptanceCriterion(
                criterion_id=f"{new_id}_ac1",
                kind="evidence",
                description=text,
                evidence_policy_ref=EVIDENCE_POLICY_REF,
            ),),
            required_evidence=RequiredEvidence(
                claim_types=("answer",),
                measurement_requirement="optional",
                min_independent_sources=1,
            ),
            status=_initial_status(status),
        )
        return _domain(lambda: update_question_graph(graph, {
            "investigation_id": graph.investigation_id,
            "questions": (*graph.questions, node),
            "root_question_ids": graph.root_question_ids,
        }), code="question_update_rejected")

    target = str(question_id or "").strip()
    if not target:
        raise ObjectToolError(
            "missing_question_id",
            "该动作必须给出 question_id",
            "this action requires a question_id",
        )
    if verb == "transition":
        wanted = str(status or "").strip()
        if not wanted:
            raise ObjectToolError(
                "missing_status",
                "状态迁移必须给出 status",
                "a transition requires a status",
            )
        return _domain(lambda: update_question_graph(graph, {
            "investigation_id": graph.investigation_id,
            "transitions": ({
                "question_id": target,
                "status": wanted,
                "reason": _reason(REASON_CODES["transition"], reason_zh, reason_en, evidence),
                "evidence_ids": list(evidence),
            },),
        }), code="question_update_rejected")

    return _domain(lambda: update_question_graph(graph, {
        "investigation_id": graph.investigation_id,
        "reopens": ({
            "question_id": target,
            "reason": _reason(REASON_CODES["reopen"], reason_zh, reason_en, evidence),
            "evidence_ids": list(evidence),
        },),
    }), code="question_update_rejected")


def apply_hypothesis_action(
    hypothesis_set: HypothesisSet | HypothesisSetRevision,
    graph: QuestionGraph,
    *,
    action: str,
    hypothesis_id: str = "",
    question_id: str = "",
    statement_zh: str = "",
    statement_en: str = "",
    alternative_zh: str = "",
    alternative_en: str = "",
    alternative_relation: str = "counter",
    reason_zh: str = "",
    reason_en: str = "",
    unknown_zh: str = "",
    unknown_en: str = "",
    next_capability_id: str = "",
    next_arguments: dict[str, Any] | None = None,
    next_why_zh: str = "",
    next_why_en: str = "",
    evidence_ids: Sequence[str] = (),
    known_evidence_ids: Iterable[str] | None = None,
) -> HypothesisSet:
    """Apply one model-authored hypothesis operation.

    A hypothesis is only accepted together with the competing explanation it
    has to be told apart from; a model that cannot name one records the
    unknown and a falsifiable next action instead of inventing a rival.
    """

    verb = str(action or "").strip().lower()
    if verb not in HYPOTHESIS_ACTIONS:
        raise ObjectToolError(
            "unknown_action",
            f"未知的动作：{verb}；可用动作：{', '.join(HYPOTHESIS_ACTIONS)}",
            f"unknown action: {verb}; allowed: {', '.join(HYPOTHESIS_ACTIONS)}",
        )
    evidence = _evidence(evidence_ids, known_evidence_ids)
    current = list(hypothesis_set.hypotheses) if hypothesis_set is not None else []
    investigation_id = (
        hypothesis_set.investigation_id if hypothesis_set is not None else graph.investigation_id
    )
    now = datetime.now(UTC)

    if verb == "add":
        statement = _text(statement_zh, statement_en, field="statement")
        owner = str(question_id or "").strip() or (_open_required_question(graph) or "")
        if not owner:
            raise ObjectToolError(
                "no_question_id",
                "无法确定假设所属的子问题",
                "cannot resolve the sub-question this hypothesis belongs to",
            )
        if owner not in {node.question_id for node in graph.questions}:
            raise ObjectToolError(
                "unknown_question_id",
                f"子问题不存在：{owner}",
                f"unknown sub-question: {owner}",
            )
        rival = _text(alternative_zh, alternative_en, field="alternative")
        primary_id, rival_id = _next_hypothesis_ids(current, 2)
        relation = str(alternative_relation or "counter").strip().lower()
        if relation not in {"support", "counter"}:
            raise ObjectToolError(
                "invalid_alternative_relation",
                "alternative_relation 只能是 support 或 counter",
                "alternative_relation must be support or counter",
            )
        primary = Hypothesis(
            hypothesis_id=primary_id,
            question_id=owner,
            statement=statement,
            status="proposed",
            support_evidence_ids=evidence,
            alternative_hypothesis_ids=(rival_id,),
            created_at=now,
            updated_at=now,
        )
        rival_hypothesis = Hypothesis(
            hypothesis_id=rival_id,
            question_id=owner,
            statement=rival,
            status="proposed",
            support_evidence_ids=evidence if relation == "support" else (),
            counter_evidence_ids=evidence if relation == "counter" else (),
            alternative_hypothesis_ids=(primary_id,),
            created_at=now,
            updated_at=now,
        )
        return _as_set(_domain(lambda: update_hypotheses(hypothesis_set, {
            "investigation_id": investigation_id,
            "hypotheses": (*current, primary, rival_hypothesis),
        }), code="hypothesis_update_rejected"))

    target = str(hypothesis_id or "").strip()
    if not target:
        raise ObjectToolError(
            "missing_hypothesis_id",
            "该动作必须给出 hypothesis_id",
            "this action requires a hypothesis_id",
        )
    by_id = {item.hypothesis_id: item for item in current}
    if target not in by_id:
        raise ObjectToolError(
            "unknown_hypothesis_id",
            f"假设不存在：{target}",
            f"unknown hypothesis: {target}",
        )
    previous = by_id[target]

    if verb == "support":
        if not evidence:
            raise ObjectToolError(
                "evidence_required",
                "支持一个假设必须给出证据 id",
                "supporting a hypothesis requires evidence ids",
            )
        changed = _replace(
            previous,
            status="supported",
            support_evidence_ids=tuple(dict.fromkeys((*previous.support_evidence_ids, *evidence))),
            updated_at=now,
        )
    elif verb == "falsify":
        if not evidence:
            raise ObjectToolError(
                "evidence_required",
                "否证一个假设必须给出反证 id",
                "falsifying a hypothesis requires counter-evidence ids",
            )
        changed = _replace(
            previous,
            status="falsified",
            counter_evidence_ids=tuple(dict.fromkeys((*previous.counter_evidence_ids, *evidence))),
            updated_at=now,
        )
    elif verb == "withdraw":
        changed = _replace(previous, status="withdrawn", updated_at=now)
    else:  # undetermined
        unknown = HypothesisUnknown(
            code=REASON_CODES["undetermined"],
            text=_text(unknown_zh or reason_zh, unknown_en or reason_en, field="unknown"),
        )
        capability = str(next_capability_id or "").strip()
        if not capability:
            raise ObjectToolError(
                "missing_next_action",
                "未定的假设必须给出一个可执行的证伪动作（capability_id）",
                "an undetermined hypothesis requires a falsifiable next action (capability_id)",
            )
        why = _text(next_why_zh or reason_zh, next_why_en or reason_en, field="next_action")
        action_item = HypothesisAction(
            action_id=f"{target}_act_{len(previous.next_actions) + 1}",
            capability_id=capability,
            arguments=dict(next_arguments or {}),
            expected_evidence_gain=why,
            why=why,
        )
        changed = _replace(
            previous,
            status="undetermined",
            unknowns=(*previous.unknowns, unknown),
            next_actions=(*previous.next_actions, action_item),
            updated_at=now,
        )

    updated = tuple(
        changed if item.hypothesis_id == target else item for item in current
    )
    return _as_set(_domain(lambda: update_hypotheses(hypothesis_set, {
        "investigation_id": investigation_id,
        "hypotheses": updated,
    }), code="hypothesis_update_rejected"))


def _as_set(revision: HypothesisSetRevision) -> HypothesisSet:
    """Project the revision down to the session's ``HypothesisSet`` field type.

    ``HypothesisSetRevision`` carries the alternative-search fact, which the
    WorkingSet's ``hypothesis_set`` field does not model; keeping the revision
    would break the strict (``extra="forbid"``) snapshot round-trip.
    """

    payload = revision.model_dump(mode="python")
    payload.pop("alternative_search", None)
    return HypothesisSet.model_validate(payload)


def apply_claim_proposal(
    question_graph: QuestionGraph,
    *,
    question_id: str = "",
    claim_type: str = "",
    polarity: str = "affirmative",
    statement_zh: str = "",
    statement_en: str = "",
    evidence_ids: Sequence[str] = (),
    target_handles: Sequence[str] = (),
    model_quote: str | None = None,
    known_evidence_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Validate and mint one session-owned in-loop ClaimProposal (always unreviewed)."""
    import hashlib

    qnodes = {item.question_id: item for item in question_graph.questions}
    chosen_qid = str(question_id or "").strip()
    if not chosen_qid:
        for item in question_graph.questions:
            if item.requirement == "required" and item.status in {"open", "investigating", "reopened"}:
                chosen_qid = item.question_id
                break
    if not chosen_qid or chosen_qid not in qnodes:
        raise ObjectToolError(
            "unknown_question_id",
            f"子问题 {chosen_qid or '<empty>'} 不在当前问题图中。",
            f"Question id {chosen_qid or '<empty>'} is not in the current question graph.",
        )

    ctype = str(claim_type or "").strip()
    if ctype not in CLAIM_PROPOSAL_TYPES:
        raise ObjectToolError(
            "invalid_claim_type",
            f"不支持的命题类型：{ctype or '<empty>'}。",
            f"Unsupported claim_type: {ctype or '<empty>'}.",
        )
    pol = str(polarity or "affirmative").strip()
    if pol not in CLAIM_POLARITIES:
        raise ObjectToolError(
            "invalid_claim_polarity",
            f"不支持的命题极性：{pol or '<empty>'}。",
            f"Unsupported polarity: {pol or '<empty>'}.",
        )
    stmt = _text(statement_zh, statement_en, field="statement")

    known = {str(item) for item in known_evidence_ids if str(item)}
    cited = list(dict.fromkeys(str(item).strip() for item in (evidence_ids or ()) if str(item).strip()))
    if not cited:
        raise ObjectToolError(
            "evidence_ids_required",
            "propose_claim 必须至少引用一条已被本会话接受的观测 evidence_id。",
            "propose_claim must cite at least one accepted observation evidence_id.",
        )
    unknown_ev = [eid for eid in cited if eid not in known]
    if unknown_ev:
        raise ObjectToolError(
            "unknown_evidence_id",
            f"命题引用了本次会话尚未接受的观测：{unknown_ev}。",
            f"Claim proposal cites evidence not yet accepted in this session: {unknown_ev}.",
        )

    seed = f"{question_graph.investigation_id}\0{chosen_qid}\0{ctype}\0{pol}\0{stmt.zh}\0{stmt.en}\0{','.join(cited)}"
    proposal_id = "clmp_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:16]
    handles = list(dict.fromkeys(str(h).strip() for h in (target_handles or ()) if str(h).strip()))
    proposal: dict[str, Any] = {
        "proposal_id": proposal_id,
        "question_id": chosen_qid,
        "claim_type": ctype,
        "polarity": pol,
        "statement": {"zh": stmt.zh, "en": stmt.en},
        "evidence_ids": cited,
        "model_quote": str(model_quote) if model_quote is not None else None,
        "status": "suspected",
        "body_eligible": False,
    }
    if handles:
        proposal["target_handles"] = handles
    return proposal


__all__ = [
    "CLAIM_POLARITIES",
    "CLAIM_PROPOSAL_TYPES",
    "EVIDENCE_POLICY_REF",
    "HYPOTHESIS_ACTIONS",
    "QUESTION_ACTIONS",
    "ObjectToolError",
    "apply_claim_proposal",
    "apply_hypothesis_action",
    "apply_question_action",
]
