"""043 T010：TaskContract 与 QuestionGraph 的纯离线确定性测试。"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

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
    TaskContract,
    Window,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
SESSION_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "specs/043-unified-investigation-session/contracts/investigation-session.schema.json"
    ).read_text(encoding="utf-8"),
)


def _assert_schema(definition: str, value: object) -> None:
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$ref": f"#/$defs/{definition}",
        "$defs": SESSION_SCHEMA["$defs"],
    }
    Draft202012Validator(schema).validate(value)


def _text(zh: str = "问题", en: str = "Question") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "evidence_ready", *evidence_ids: str) -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"), evidence_ids=evidence_ids)


def _criteria(kind: str = "answer", expression_ref: str | None = None) -> AcceptanceCriterion:
    return AcceptanceCriterion(
        criterion_id=f"crit_{kind}",
        kind=kind,
        description=_text("验收判据", "Acceptance criterion"),
        evidence_policy_ref="policy/standard@1",
        expression_ref=expression_ref,
    )


def _required_evidence() -> RequiredEvidence:
    return RequiredEvidence(
        claim_types=["other"],
        observation_kinds=["visual"],
        measurement_requirement="not_applicable",
        measurement_not_applicable_reason=_reason("measurement_not_needed"),
        control_policy_ref=None,
        min_independent_sources=1,
    )


def _node(
    question_id: str,
    *,
    parent_id: str | None = None,
    dependencies: tuple[str, ...] = (),
    requirement: str = "required",
    status: str = "pending",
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
        acceptance_criteria=criteria or (_criteria(),),
        required_evidence=_required_evidence(),
        delivery_ids=(),
        allowed_terminal_states=allowed_terminal_states,
        status=status,
        status_reason=status_reason,
        reopened_from_question_id=None,
        evidence_ids=evidence_ids,
    )


def _graph(
    questions: tuple[QuestionNode, ...],
    roots: tuple[str, ...] = ("q_root",),
    *,
    status: str = "open",
    revision: int = 1,
) -> QuestionGraph:
    return QuestionGraph(
        question_graph_id=f"qg_test_r{revision}",
        investigation_id="inv_test",
        revision=revision,
        as_of=NOW,
        supersedes_graph_id=None if revision == 1 else f"qg_test_r{revision - 1}",
        root_question_ids=roots,
        questions=questions,
        status=status,
    )


def _task_contract(status: str = "draft") -> TaskContract:
    full_frame = ROI(kind="full_frame", coordinate_space="not_applicable")
    return TaskContract(
        task_contract_id="tsc_test",
        investigation_id="inv_test",
        tenant_id="tenant_test",
        user_id="user_test",
        revision=1,
        supersedes=(),
        as_of=NOW,
        goal=Goal(original_text="调查视频", lang="zh", zh="调查视频", en="Investigate the video"),
        scope=Scope(
            source_ids=("src_test",),
            windows=(Window(t_start=0, t_end=10, timebase_id="tb_test", timebase_version="1"),),
            rois=(full_frame,),
            included_modalities=("visual",),
            excluded_modalities=(),
            target_entity_ids=(),
            target_tracklet_ids=(),
        ),
        hard_constraints=(),
        preferences=Preferences(language="zh", model_profile_id="profile_test", budget_preset="standard"),
        evidence_policy=EvidencePolicy(
            policy_id="evidence_standard",
            version="1",
            strictness="standard",
            negative_policy_ref="policy/negative@1",
            claim_policies=(
                ClaimPolicy(
                    claim_type="other",
                    policy_ref="policy/other@1",
                    measurement_requirement="not_applicable",
                    measurement_not_applicable_reason=_reason("measurement_not_needed"),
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
                title=_text("报告", "Report"),
                validation_policy_ref="delivery/report@1",
            ),
        ),
        budget_limits=BudgetUsage(),
        status=status,
        created_by="user",
        created_at=NOW,
    )


def test_task_contract_is_goal_and_scope_only() -> None:
    contract = _task_contract()
    assert contract.status == "draft"
    assert contract.scope.source_ids == ("src_test",)
    assert contract.budget_limits.model_calls is None

    payload = contract.model_dump(mode="json")
    payload["fixed_steps"] = ["scan", "zoom"]
    with pytest.raises(ValidationError, match="fixed_steps"):
        TaskContract.model_validate(payload)


def test_active_task_contract_requires_non_empty_goal_and_source() -> None:
    payload = _task_contract("active").model_dump(mode="json")
    payload["goal"]["original_text"] = ""
    with pytest.raises(ValidationError):
        TaskContract.model_validate(payload)

    payload = _task_contract("active").model_dump(mode="json")
    payload["scope"]["source_ids"] = []
    with pytest.raises(ValidationError):
        TaskContract.model_validate(payload)


def test_task_contract_and_question_graph_match_authoritative_json_schema() -> None:
    _assert_schema("TaskContract", _task_contract("active").model_dump(mode="json"))
    graph = _graph((_node("q_root"), _node("q_child", parent_id="q_root")))
    _assert_schema("QuestionGraph", graph.model_dump(mode="json"))


def test_empty_question_graph_is_not_a_plan() -> None:
    with pytest.raises(ValidationError):
        _graph((), roots=())


def test_unknown_dependency_cycle_and_unreachable_required_node_are_rejected() -> None:
    with pytest.raises(ValidationError, match="不存在的依赖|unknown dependency"):
        _graph((_node("q_root", dependencies=("q_missing",)),))

    cyclic = (
        _node("q_a", dependencies=("q_b",)),
        _node("q_b", dependencies=("q_a",)),
    )
    with pytest.raises(ValidationError, match="环|cycle"):
        _graph(cyclic, roots=("q_a", "q_b"))

    unreachable = (_node("q_root"), _node("q_orphan"))
    with pytest.raises(ValidationError, match="根节点不可达|unreachable"):
        _graph(unreachable)


def test_all_required_nodes_must_reach_allowed_terminal_states() -> None:
    graph = _graph((_node("q_root"), _node("q_child", parent_id="q_root")))
    with pytest.raises(ValueError, match="未闭合|open"):
        graph.close(as_of=NOW)

    investigating = graph.transition("q_root", "investigating", as_of=NOW)
    satisfied = investigating.transition(
        "q_root", "satisfied", evidence_ids=("obs_root",), as_of=NOW,
    )
    with pytest.raises(ValueError, match="未闭合|open"):
        satisfied.close(as_of=NOW)

    investigating = satisfied.transition("q_child", "investigating", as_of=NOW)
    complete = investigating.transition(
        "q_child", "satisfied", evidence_ids=("obs_child",), as_of=NOW,
    )
    closed = complete.close(as_of=NOW)

    assert closed.status == "closed"
    assert closed.required_open_question_ids == ()
    assert closed.revision == 6
    assert graph.questions[0].status == "pending", "旧图是不可变快照"


def test_illegal_terminal_status_and_budget_unknown_cannot_close_graph() -> None:
    payload = _node("q_root").model_dump(mode="json")
    payload["allowed_terminal_states"] = ["capability_blocked"]
    with pytest.raises(ValidationError):
        QuestionNode.model_validate(payload)

    blocked = _graph((_node("q_root", status="capability_blocked"),), status="blocked")
    with pytest.raises(ValueError, match="未闭合|open"):
        blocked.close(as_of=NOW)

    with pytest.raises(ValidationError, match="未闭合|open"):
        _graph(
            (
                _node(
                    "q_root",
                    status="undeterminable",
                    evidence_ids=("obs_budget_review",),
                    status_reason=_reason("budget_exhausted", "obs_budget_review"),
                ),
            ),
            status="closed",
        )


def test_undeterminable_terminal_requires_explicit_proof_criterion_and_evidence() -> None:
    with pytest.raises(ValidationError, match="不可判定|undeterminable"):
        _node("q_root", allowed_terminal_states=("satisfied", "undeterminable"))

    criteria = (
        _criteria(),
        _criteria("refutation", "criteria/prove-undeterminable@1"),
    )
    with pytest.raises(ValidationError, match="证据|evidence"):
        _node(
            "q_root",
            status="undeterminable",
            allowed_terminal_states=("satisfied", "undeterminable"),
            criteria=criteria,
            status_reason=_reason("undeterminability_proven"),
        )

    proven = _node(
        "q_root",
        status="undeterminable",
        allowed_terminal_states=("satisfied", "undeterminable"),
        criteria=criteria,
        evidence_ids=("obs_exhaustive_review",),
        status_reason=_reason("undeterminability_proven", "obs_exhaustive_review"),
    )
    closed = _graph((proven,), status="closed")
    assert closed.required_open_question_ids == ()


def test_reopen_appends_revision_and_restores_investigating() -> None:
    satisfied = _node(
        "q_root",
        status="satisfied",
        evidence_ids=("obs_old",),
        status_reason=_reason("criterion_met", "obs_old"),
    )
    graph = _graph((satisfied,), status="closed")
    reopened = graph.reopen(
        "q_root",
        reason=_reason("review_rejected", "obs_review"),
        evidence_ids=("obs_review",),
        as_of=NOW,
    )

    assert reopened.revision == graph.revision + 1
    assert reopened.supersedes_graph_id == graph.question_graph_id
    assert reopened.status == "open"
    assert reopened.questions[0].status == "investigating"
    assert reopened.questions[0].reopened_from_question_id == "q_root"
    assert set(reopened.questions[0].evidence_ids) == {"obs_old", "obs_review"}
    assert graph.questions[0].status == "satisfied"

    with pytest.raises(IllegalTransitionError, match="reopen|重开"):
        reopened.reopen(
            "q_root",
            reason=_reason("review_rejected", "obs_review_2"),
            evidence_ids=("obs_review_2",),
            as_of=NOW,
        )


def test_direct_pending_to_satisfied_transition_is_rejected() -> None:
    graph = _graph((_node("q_root"),))
    with pytest.raises(IllegalTransitionError):
        graph.transition("q_root", "satisfied", as_of=NOW)
