"""043 T047/T048: TaskContract-only NLU and versioned question-graph tool."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from panoptes.agent.loop.question_facts import TaskContractExtraction, extract_task_contract
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    BudgetUsage,
    ClaimPolicy,
    DeliveryRequirement,
    EvidencePolicy,
    Goal,
    IllegalTransitionError,
    LocalizedText,
    Preferences,
    QuestionGraph,
    QuestionNode,
    RequiredEvidence,
    ROI,
    Reason,
    Scope,
    Window,
)
from panoptes.agent.session.question_tools import (
    QuestionGraphUpdate,
    QuestionReopen,
    QuestionTransition,
    update_question_graph,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def _text(zh: str = "问题", en: str = "Question") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "evidence_ready", *evidence_ids: str) -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"), evidence_ids=evidence_ids)


def _criterion(kind: str = "answer", expression_ref: str | None = None) -> AcceptanceCriterion:
    return AcceptanceCriterion(
        criterion_id=f"crit_{kind}",
        kind=kind,
        description=_text("验收", "Acceptance"),
        evidence_policy_ref="policy/standard@1",
        expression_ref=expression_ref,
    )


def _node(
    question_id: str,
    *,
    parent_id: str | None = None,
    dependencies: tuple[str, ...] = (),
    status: str = "pending",
    requirement: str = "required",
    allowed_terminal_states: tuple[str, ...] = ("satisfied", "falsified"),
    criteria: tuple[AcceptanceCriterion, ...] | None = None,
    evidence_ids: tuple[str, ...] = (),
    status_reason: Reason | None = None,
) -> QuestionNode:
    return QuestionNode(
        question_id=question_id,
        parent_id=parent_id,
        text=_text(question_id, question_id),
        requirement=requirement,
        dependencies=dependencies,
        acceptance_criteria=criteria or (_criterion(),),
        required_evidence=RequiredEvidence(
            claim_types=("other",),
            observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=_reason("measurement_not_needed"),
            min_independent_sources=1,
        ),
        allowed_terminal_states=allowed_terminal_states,
        status=status,
        status_reason=status_reason,
        evidence_ids=evidence_ids,
    )


def _extraction() -> TaskContractExtraction:
    reason = _reason("measurement_not_needed")
    return TaskContractExtraction(
        goal=Goal(original_text="核查过程并交付报告", lang="zh", zh="核查过程并交付报告", en="Review the process and deliver a report"),
        scope=Scope(
            source_ids=("src_test",),
            windows=(Window(t_start=0, t_end=12, timebase_id="tb_test", timebase_version="1"),),
            rois=(ROI(kind="full_frame", coordinate_space="not_applicable"),),
            included_modalities=("visual",),
        ),
        hard_constraints=(),
        preferences=Preferences(language="zh", model_profile_id="profile_test", budget_preset="standard"),
        delivery_requirements=(DeliveryRequirement(
            delivery_id="del_report",
            kind="report",
            requirement="required",
            title=_text("报告", "Report"),
            validation_policy_ref="delivery/report@1",
        ),),
        evidence_policy=EvidencePolicy(
            policy_id="evidence_strict",
            version="1",
            strictness="strict",
            negative_policy_ref="policy/negative@1",
            claim_policies=(ClaimPolicy(
                claim_type="other",
                policy_ref="policy/other@1",
                measurement_requirement="not_applicable",
                measurement_not_applicable_reason=reason,
                content_verification_required=True,
                independent_verification_required=True,
            ),),
        ),
    )


def test_nlu_extraction_builds_only_task_contract_never_ops_or_path() -> None:
    extraction = _extraction()
    contract = extract_task_contract(
        extraction,
        task_contract_id="tsc_test",
        investigation_id="inv_test",
        tenant_id="tenant_test",
        user_id="user_test",
        as_of=NOW,
        created_at=NOW,
        budget_limits=BudgetUsage(),
    )
    assert contract.goal.original_text == "核查过程并交付报告"
    assert contract.scope.source_ids == ("src_test",)
    assert contract.preferences.budget_preset == "standard"
    assert contract.evidence_policy.strictness == "strict"
    assert [item.kind for item in contract.delivery_requirements] == ["report"]
    assert set(extraction.model_dump(mode="json")) == {
        "goal", "scope", "hard_constraints", "preferences", "delivery_requirements", "evidence_policy",
    }
    forbidden = {"ops", "path", "tools", "executor", "route", "fixed_steps"}
    assert forbidden.isdisjoint(contract.model_dump(mode="json"))
    with pytest.raises(ValidationError):
        TaskContractExtraction.model_validate(extraction.model_dump(mode="json") | {"ops": ["scan"]})


def test_create_question_graph_validates_dag_acceptance_and_appends_revision() -> None:
    update = QuestionGraphUpdate(
        investigation_id="inv_test",
        root_question_ids=("q_root",),
        questions=(
            _node("q_root"),
            _node("q_child", parent_id="q_root", dependencies=("q_root",)),
        ),
    )
    created = update_question_graph(None, update, as_of=NOW, question_graph_id="qg_test_r1")
    assert created.revision == 1
    assert created.status == "open"
    assert created.questions[1].dependencies == ("q_root",)

    investigating = update_question_graph(created, QuestionGraphUpdate(
        investigation_id="inv_test",
        transitions=(QuestionTransition(question_id="q_root", status="investigating"),),
    ), as_of=NOW)
    satisfied = update_question_graph(investigating, QuestionGraphUpdate(
        investigation_id="inv_test",
        transitions=(QuestionTransition(
            question_id="q_root", status="satisfied", reason=_reason("criterion_met", "obs_1"), evidence_ids=("obs_1",),
        ),),
    ), as_of=NOW)
    assert satisfied.revision == created.revision + 2
    assert satisfied.supersedes_graph_id == investigating.question_graph_id
    assert created.questions[0].status == "pending", "the old immutable graph is unchanged"


def test_empty_graph_unknown_dependency_and_cycle_are_rejected() -> None:
    with pytest.raises(ValueError, match="empty|空"):
        update_question_graph(None, QuestionGraphUpdate(
            investigation_id="inv_test", root_question_ids=(), questions=(),
        ), as_of=NOW)
    with pytest.raises(ValidationError, match="unknown dependency|不存在的依赖"):
        update_question_graph(None, QuestionGraphUpdate(
            investigation_id="inv_test",
            root_question_ids=("q_root",),
            questions=(_node("q_root", dependencies=("q_missing",)),),
        ), as_of=NOW)
    with pytest.raises(ValidationError, match="cycle|环"):
        update_question_graph(None, QuestionGraphUpdate(
            investigation_id="inv_test",
            root_question_ids=("q_a", "q_b"),
            questions=(_node("q_a", dependencies=("q_b",)), _node("q_b", dependencies=("q_a",))),
        ), as_of=NOW)


def test_acceptance_and_illegal_terminal_state_cannot_close_required_question() -> None:
    with pytest.raises(ValidationError, match="undeterminable|不可判定"):
        _node("q_root", allowed_terminal_states=("satisfied", "undeterminable"))

    graph = update_question_graph(None, QuestionGraphUpdate(
        investigation_id="inv_test", root_question_ids=("q_root",), questions=(_node("q_root"),),
    ), as_of=NOW)
    with pytest.raises(IllegalTransitionError):
        update_question_graph(graph, QuestionGraphUpdate(
            investigation_id="inv_test",
            transitions=(QuestionTransition(question_id="q_root", status="satisfied"),),
        ), as_of=NOW)
    with pytest.raises(ValueError, match="未闭合|open"):
        update_question_graph(graph, QuestionGraphUpdate(
            investigation_id="inv_test", close=True,
        ), as_of=NOW)


def test_open_and_explicit_reopen_use_distinct_revisioned_operations() -> None:
    satisfied_node = _node(
        "q_root", status="satisfied", evidence_ids=("obs_old",), status_reason=_reason("criterion_met", "obs_old"),
    )
    graph = QuestionGraph(
        question_graph_id="qg_test_r1",
        investigation_id="inv_test",
        revision=1,
        as_of=NOW,
        root_question_ids=("q_root",),
        questions=(satisfied_node,),
        status="closed",
    )
    reopened = update_question_graph(graph, QuestionGraphUpdate(
        investigation_id="inv_test",
        reopens=(QuestionReopen(
            question_id="q_root",
            reason=_reason("review_rejected", "obs_review"),
            evidence_ids=("obs_review",),
        ),),
    ), as_of=NOW)
    assert reopened.status == "open"
    assert reopened.revision == graph.revision + 1
    assert reopened.questions[0].status == "investigating"
    assert reopened.questions[0].reopened_from_question_id == "q_root"
    assert graph.status == "closed"

    with pytest.raises(IllegalTransitionError, match="reopen|重开"):
        update_question_graph(reopened, QuestionGraphUpdate(
            investigation_id="inv_test",
            reopens=(QuestionReopen(
                question_id="q_root", reason=_reason("review_rejected"), evidence_ids=("obs_again",),
            ),),
        ), as_of=NOW)
