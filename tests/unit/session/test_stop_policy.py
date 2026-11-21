"""043 T019: deterministic complete/partial/unknown/blocked stop decisions.

All cases are offline mechanism tests.  The fixtures deliberately include a
model-looking complete answer, but only typed evidence/state can close a turn.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime

import pytest

from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    RequiredEvidence,
    Reason,
)
from panoptes.agent.session.state import (
    ArtifactRef,
    DeliveryAlternative,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
    Hypothesis,
    HypothesisAction,
    HypothesisSet,
)
from panoptes.agent.session.stop import (
    NoProgressSignal,
    StopPolicy,
    apply_reopen,
)
from panoptes.evidence.coverage import NegativeAssessment
from panoptes.evidence.graph import (
    Citation,
    Claim,
    ClaimPolicy,
    EvidenceGraph,
    Observation,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 11, 16, 12, 1, tzinfo=UTC)


def _text(zh: str = "文本", en: str = "Text") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _reason(code: str = "reason", *evidence_ids: str) -> Reason:
    return Reason(code=code, text=_text("原因", "Reason"), evidence_ids=evidence_ids)


def _criterion(kind: str = "answer", expression_ref: str | None = None) -> AcceptanceCriterion:
    return AcceptanceCriterion(
        criterion_id=f"crit_{kind}",
        kind=kind,
        description=_text("验收判据", "Acceptance criterion"),
        evidence_policy_ref="policy/standard@1",
        expression_ref=expression_ref,
    )


def _question(
    question_id: str = "q_root",
    *,
    parent_id: str | None = None,
    requirement: str = "required",
    status: str = "satisfied",
    allowed_terminal_states: tuple[str, ...] = ("satisfied", "falsified"),
) -> QuestionNode:
    criteria = (_criterion(),)
    if "undeterminable" in allowed_terminal_states:
        criteria += (_criterion("refutation", "criteria/prove-undeterminable@1"),)
    return QuestionNode(
        question_id=question_id,
        parent_id=parent_id,
        text=_text(question_id, question_id),
        requirement=requirement,
        dependencies=(),
        acceptance_criteria=criteria,
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",),
            observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=_reason("measurement_not_needed"),
            control_policy_ref=None,
            min_independent_sources=1,
        ),
        delivery_ids=("del_report",) if requirement == "required" else (),
        allowed_terminal_states=allowed_terminal_states,
        status=status,
        status_reason=_reason("criterion_met", "obs_1") if status != "pending" else None,
        reopened_from_question_id=None,
        evidence_ids=("obs_1",) if status != "pending" else (),
    )


def _graph(
    *nodes: QuestionNode,
    status: str | None = None,
) -> QuestionGraph:
    questions = nodes or (_question(),)
    graph_status = status or (
        "closed"
        if all(node.status in node.allowed_terminal_states for node in questions)
        else "open"
    )
    return QuestionGraph(
        question_graph_id="qg_case_r1",
        investigation_id="inv_case",
        revision=1,
        as_of=NOW,
        supersedes_graph_id=None,
        root_question_ids=(questions[0].question_id,),
        questions=questions,
        status=graph_status,
    )


def _action() -> HypothesisAction:
    return HypothesisAction(
        action_id="action_review_again",
        capability_id="video.review",
        arguments={"question_id": "q_root"},
        expected_evidence_gain=_text("取得新反证", "Obtain new counter-evidence"),
        why=_text("复核未闭合", "Review remains open"),
    )


def _hypothesis_set(
    *hypotheses: Hypothesis,
    status: str = "settled",
) -> HypothesisSet:
    return HypothesisSet(
        hypothesis_set_id="hs_case_r1",
        investigation_id="inv_case",
        revision=1,
        as_of=NOW,
        status=status,
        hypotheses=hypotheses,
        supersedes_set_id=None,
    )


def _hypothesis(
    *,
    hypothesis_id: str = "hyp_primary",
    status: str = "supported",
    with_action: bool = False,
) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=hypothesis_id,
        question_id="q_root",
        statement=_text("待检验解释", "Hypothesis under test"),
        status=status,
        support_evidence_ids=("obs_1",) if status in {"supported", "active"} else (),
        counter_evidence_ids=("obs_counter",) if status == "falsified" else (),
        unknowns=(),
        alternative_hypothesis_ids=(),
        next_actions=(_action(),) if with_action else (),
        mechanism_candidate=None,
        created_at=NOW,
        updated_at=NOW,
    )


def _delivery_state(status: str = "delivered") -> DeliveryState:
    delivered = status == "delivered"
    missing = status == "missing"
    return DeliveryState(
        delivery_state_id="ds_case_r1",
        investigation_id="inv_case",
        revision=1,
        as_of=NOW,
        contract_revision=1,
        items=(
            DeliveryItem(
                delivery_id="del_report",
                kind="report",
                requirement="required",
                title=_text("报告", "Report"),
                status=status,
                requested_claim_ids=("clm_1",),
                artifact_refs=(
                    ArtifactRef(
                        artifact_id="art_report",
                        kind="report",
                        sha256="a" * 64,
                        content_type="application/json",
                        size_bytes=128,
                        download_ref="artifacts/report.json",
                    ),
                ) if delivered else (),
                validation=DeliveryValidation(
                    exists=delivered,
                    schema_valid=delivered,
                    content_valid=delivered,
                    references_valid=delivered,
                    bilingual_valid=delivered,
                    checked_at=NOW if delivered else None,
                    error_codes=() if delivered else ("delivery_not_ready",),
                ),
                missing_reason=_reason("artifact_generation_failed") if missing else None,
                alternatives=(
                    DeliveryAlternative(
                        capability_id="delivery.retry",
                        description=_text("重试真实产物生成", "Retry real artifact generation"),
                    ),
                ) if missing else (),
                created_at=NOW,
                updated_at=NOW,
            ),
        ),
        status="complete" if delivered else "partial",
    )


def _budget() -> dict:
    return BudgetLedger("inv_case").snapshot()


def _window() -> dict:
    return {
        "t_start": 0.0,
        "t_end": 4.0,
        "timebase_id": "tb_video",
        "timebase_version": "1",
    }


def _roi() -> dict:
    return {
        "kind": "full_frame",
        "coordinate_space": "not_applicable",
        "bbox": None,
        "polygon": None,
        "frame_width": 640,
        "frame_height": 360,
        "srid": None,
        "target_entity_ids": [],
        "target_tracklet_ids": [],
    }


def _method() -> dict:
    return {
        "capability_id": "vision.inspect",
        "capability_version": "1",
        "provider_id": "offline-fixture",
        "provider_version": "1",
        "parameters_hash": "abcdef123456",
    }


def _observation() -> Observation:
    artifact = {"artifact_id": "art_frame", "kind": "frame", "sha256": "b" * 64}
    return Observation(
        observation_id="obs_1",
        investigation_id="inv_case",
        tenant_id="tenant",
        user_id="user",
        observation_type="visual",
        tool_invocation_id="call_1",
        source_id="video",
        content_hash="content-hash",
        timebase_id="tb_video",
        window=_window(),
        timestamps=({"t": 0.0, "frame_no": 0, "observation_id": "obs_1", "source_frame": None},),
        roi=_roi(),
        modality="visual",
        method=_method(),
        raw_artifact_refs=[artifact],
        payload={
            "summary": None,
            "quotes": [{
                "text": "synthetic observation",
                "lang": "en",
                "model_profile_id": "offline",
                "prompt_version": "1",
            }],
            "fields": {"synthetic": True},
        },
        validity={"state": "valid", "reason_code": None},
        semantic_status="succeeded",
        created_at=NOW,
        supersedes=[],
    )


def _layer(
    *,
    performed: bool = True,
    verdict: str | None = "supported",
    actual_read: bool = False,
) -> dict:
    reviewer = {
        "kind": "human",
        "reviewer_id": "reviewer_1",
        "version": "1",
        "context_hash": "review-context",
    }
    return {
        "execution_status": "performed" if performed else "not_performed",
        "verdict": verdict if performed else None,
        "method": "offline.pixel_review@1",
        "version": "1",
        "evidence_ids": ["obs_1"],
        "reads": [
            {
                "evidence_ref": {"kind": "observation", "id": "obs_1"},
                "artifact_ref": {"artifact_id": "art_frame", "kind": "frame", "sha256": "b" * 64},
                "read_status": "read",
            }
        ] if actual_read and performed else [],
        "limitations": [],
        "reviewer": reviewer,
        "checked_at": LATER.isoformat() if performed else None,
        "independence": {
            "status": "not_applicable",
            "basis": "not_applicable",
            "context_hash": None,
        },
    }


def _verification(
    *,
    missing: bool = False,
    not_performed_layer: str | None = None,
    unsupported_layer: str | None = None,
    content_without_read: bool = False,
) -> list[dict]:
    if missing:
        return []
    layers = {}
    for name in ("formal", "content", "reasoning"):
        layers[name] = _layer(
            performed=name != not_performed_layer,
            verdict="unsupported" if name == unsupported_layer else "supported",
            actual_read=name == "content" and not content_without_read,
        )
    return [{
        "verification_id": "ver_1",
        "claim_id": "clm_1",
        "revision": 1,
        "as_of": LATER.isoformat(),
        **layers,
        "independent": _layer(performed=False, verdict=None),
        "aspects": [{
            "aspect": "occurrence",
            "required_evidence_ids": ["obs_1"],
            **layers,
            "reopen_question_ids": ["q_root"] if unsupported_layer else [],
        }],
    }]


def _policy(claim_type: str) -> ClaimPolicy:
    return ClaimPolicy(
        claim_type=claim_type,
        policy_ref=f"policy/{claim_type}@1",
        measurement_requirement="not_applicable",
        measurement_not_applicable_reason=_reason("measurement_not_needed").model_dump(mode="python"),
        negative_assessment_ref="policy/negative@1" if claim_type == "negative" else None,
        triplet_required=False,
    )


def _evidence_graph(
    *,
    claim_type: str = "scene_attribute",
    verifications: list[dict] | None = None,
) -> EvidenceGraph:
    graph = EvidenceGraph(
        evidence_graph_id="evg_case",
        investigation_id="inv_case",
        tenant_id="tenant",
        user_id="user",
        revision=1,
        as_of=NOW,
        status="active",
        policy_version="1",
        observations=[],
        measurements=[],
        relations=[],
        claims=[],
        citations=[],
        verifications=[],
        head_claim_ids=[],
        supersedes_graph_id=None,
    )
    graph.add_observation(_observation())
    graph.add_citation(Citation(
        citation_id="cit_1",
        claim_id="clm_1",
        evidence_refs=[{"kind": "observation", "id": "obs_1"}],
        locators=[{
            "source_id": "video",
            "window": _window(),
            "frame_refs": [],
            "roi": _roi(),
            "artifact_ref": {"artifact_id": "art_frame", "kind": "frame", "sha256": "b" * 64},
            "access_state": "accessible",
        }],
        content_support="supported",
        verification_ids=["ver_1"],
    ))
    graph.verifications.extend(_verification() if verifications is None else verifications)
    graph.add_claim(Claim(
        claim_id="clm_1",
        claim_key="clk_case",
        revision=1,
        supersedes=[],
        as_of=LATER,
        recorded_at=LATER,
        statement={"zh": "证据支持的结论", "en": "Evidence-supported claim"},
        claim_type=claim_type,
        status="suspected",
        lifecycle_state="active",
        scope={"source_ids": ["video"], "windows": [_window()], "rois": [_roi()]},
        question_ids=["q_root"],
        evidence_ids=["obs_1"],
        citation_ids=["cit_1"],
        evidence_policy=_policy(claim_type),
        verification_ids=[] if verifications == [] else ["ver_1"],
        alternative_hypothesis_ids=(),
        conflicts=[],
        body_eligible=True,
        correction=None,
    ))
    return graph


def _negative_assessment(*, allowed: bool) -> NegativeAssessment:
    return NegativeAssessment(
        question_id="q_root",
        claim_id="clm_1",
        time_ok=allowed,
        space_ok=allowed,
        entity_ok=allowed,
        modality_ok=allowed,
        density_ok=allowed,
        control_ok=allowed,
        unknown_failed_clear=allowed,
        allowed=allowed,
        blockers=[] if allowed else ["sampling_gap_too_large"],
    )


def _inputs() -> dict:
    return {
        "question_graph": _graph(),
        "evidence_graph": _evidence_graph(),
        "hypothesis_set": _hypothesis_set(),
        "delivery_state": _delivery_state(),
        "budget_ledger": _budget(),
        "negative_assessments": (),
        "stop_reason": "goal_closed_low_gain",
        "iteration_limit_reached": False,
        "time_limit_reached": False,
        "withdrawn_evidence_ids": (),
        "critical_hypothesis_ids": (),
        "no_progress": None,
    }


def test_all_gates_pass_is_deterministic_and_model_declaration_is_not_a_gate() -> None:
    inputs = _inputs()
    policy = StopPolicy()
    first = policy.evaluate(**inputs)
    second = policy.evaluate(**deepcopy(inputs))

    assert first.status == "answered"
    assert first.answered is True
    assert first.reasons == ()
    assert first.reopen_question_ids == ()
    assert first.model_dump(mode="json") == second.model_dump(mode="json")

    inputs["stop_reason"] = "model_claimed_complete"
    asserted = policy.evaluate(**inputs)
    assert asserted.status == "partial"
    assert asserted.answered is False
    assert "illegal_stop_reason" in asserted.reason_codes


@pytest.mark.parametrize(
    ("reason", "expected_status", "expected_code"),
    [
        ("capability_blocked", "blocked", "capability_blocked"),
        ("no_progress_stop", "partial", "no_progress_stop"),
    ],
)
def test_non_answer_stop_reason_cannot_be_relabelled_as_complete(
    reason: str,
    expected_status: str,
    expected_code: str,
) -> None:
    inputs = _inputs()
    inputs["stop_reason"] = reason
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == expected_status
    assert expected_code in decision.reason_codes


def test_empty_question_graph_is_unknown_not_empty_plan_success() -> None:
    inputs = _inputs()
    inputs["question_graph"] = None
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "unknown"
    assert "question_graph_empty" in decision.reason_codes


def test_two_open_required_questions_remain_open_and_cannot_answer() -> None:
    inputs = _inputs()
    graph = _graph(
        _question(status="investigating"),
        _question("q_child", parent_id="q_root", status="investigating"),
    )
    inputs["question_graph"] = graph
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert decision.open_question_ids == ("q_root", "q_child")
    assert "required_questions_open" in decision.reason_codes


@pytest.mark.parametrize("resource", ["budget", "iteration", "time"])
def test_budget_iteration_and_time_limits_are_partial_never_complete(resource: str) -> None:
    inputs = _inputs()
    inputs["question_graph"] = _graph(_question(status="investigating"))
    if resource == "budget":
        budget = deepcopy(inputs["budget_ledger"])
        budget.update(stopped_by_budget=True, status="exhausted", balance_state="exhausted")
        inputs["budget_ledger"] = budget
        expected_reason = "budget_limit_reached"
    elif resource == "iteration":
        inputs["iteration_limit_reached"] = True
        expected_reason = "iteration_limit_reached"
    else:
        inputs["time_limit_reached"] = True
        expected_reason = "time_limit_reached"

    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert decision.open_question_ids == ("q_root",)
    assert expected_reason in decision.reason_codes
    assert decision.continue_investigation is False


def test_unknown_budget_balance_is_unknown_not_available_budget() -> None:
    inputs = _inputs()
    inputs["budget_ledger"] = {**inputs["budget_ledger"], "balance_state": "unknown"}
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "unknown"
    assert "budget_balance_unknown" in decision.reason_codes
    assert decision.continue_investigation is False


def test_missing_required_delivery_blocks_answer_and_reopens_acceptance() -> None:
    inputs = _inputs()
    inputs["delivery_state"] = _delivery_state("missing")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "required_delivery_incomplete" in decision.reason_codes
    assert decision.reopen_question_ids == ("q_root",)


@pytest.mark.parametrize("layer", ["formal", "content", "reasoning"])
def test_verification_not_performed_reopens_related_question(layer: str) -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(verifications=_verification(not_performed_layer=layer))
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "verification_not_performed" in decision.reason_codes
    assert decision.reopen_question_ids == ("q_root",)


@pytest.mark.parametrize("layer", ["formal", "content", "reasoning"])
def test_verification_rejection_reopens_and_reentry_is_idempotent(layer: str) -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(verifications=_verification(unsupported_layer=layer))
    inputs["hypothesis_set"] = _hypothesis_set(_hypothesis(with_action=True), status="open")

    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "verification_rejected" in decision.reason_codes
    assert decision.reopen_question_ids == ("q_root",)
    assert decision.continue_investigation is True

    original = inputs["question_graph"]
    reopened = apply_reopen(original, decision)
    assert reopened.revision == original.revision + 1
    assert reopened.questions[0].status == "investigating"
    assert reopened.questions[0].reopened_from_question_id == "q_root"
    assert original.questions[0].status == "satisfied"
    assert apply_reopen(reopened, decision).revision == reopened.revision

    inputs["question_graph"] = reopened
    reentered = StopPolicy().evaluate(**inputs)
    assert reentered.status == "partial"
    assert reentered.open_question_ids == ("q_root",)


def test_supported_content_without_an_actual_read_is_not_content_verified() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(
        verifications=_verification(content_without_read=True),
    )
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "content_read_required" in decision.reason_codes


def test_rejected_claim_still_reopens_after_it_was_filtered_from_body() -> None:
    inputs = _inputs()
    graph = _evidence_graph(verifications=_verification(unsupported_layer="content"))
    graph.claims[0] = graph.claims[0].model_copy(update={
        "status": "unreviewed",
        "body_eligible": False,
    })
    inputs["evidence_graph"] = graph

    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "unknown"
    assert "body_claim_missing" in decision.reason_codes
    assert "verification_rejected" in decision.reason_codes
    assert decision.reopen_question_ids == ("q_root",)


def test_evidence_withdrawal_reopens_dependent_question() -> None:
    inputs = _inputs()
    inputs["withdrawn_evidence_ids"] = ("obs_1",)
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "evidence_withdrawn" in decision.reason_codes
    assert decision.reopen_question_ids == ("q_root",)


def test_falsified_critical_hypothesis_reopens_but_falsified_alternative_is_allowed() -> None:
    inputs = _inputs()
    inputs["hypothesis_set"] = _hypothesis_set(_hypothesis(status="falsified"))
    inputs["critical_hypothesis_ids"] = ("hyp_primary",)
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "critical_hypothesis_falsified" in decision.reason_codes
    assert decision.reopen_question_ids == ("q_root",)

    inputs["critical_hypothesis_ids"] = ()
    alternative = StopPolicy().evaluate(**inputs)
    assert alternative.status == "answered"


def test_unresolved_alternative_hypothesis_cannot_be_silently_dropped() -> None:
    inputs = _inputs()
    inputs["hypothesis_set"] = _hypothesis_set(_hypothesis(status="active"), status="open")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "alternative_hypotheses_unresolved" in decision.reason_codes


@pytest.mark.parametrize(("allowed", "expected"), [(True, "answered"), (False, "partial")])
def test_negative_claim_requires_question_scoped_coverage_assessment(allowed: bool, expected: str) -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(claim_type="negative")
    inputs["negative_assessments"] = (_negative_assessment(allowed=allowed),)
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == expected
    if not allowed:
        assert "negative_coverage_insufficient" in decision.reason_codes
        assert decision.reopen_question_ids == ("q_root",)


def test_negative_claim_without_assessment_fails_closed() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(claim_type="negative")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "negative_coverage_missing" in decision.reason_codes


def test_only_explicitly_allowed_terminal_state_can_close_required_question() -> None:
    inputs = _inputs()
    inputs["question_graph"] = _graph(_question(status="capability_blocked"), status="blocked")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "blocked"
    assert decision.open_question_ids == ("q_root",)

    inputs["question_graph"] = _graph(_question(
        status="undeterminable",
        allowed_terminal_states=("satisfied", "undeterminable"),
    ))
    assert StopPolicy().evaluate(**inputs).status == "answered"


def test_optional_open_question_does_not_block_required_completion() -> None:
    inputs = _inputs()
    inputs["question_graph"] = _graph(
        _question(),
        _question("q_optional", parent_id="q_root", requirement="optional", status="investigating"),
    )
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "answered"
    assert decision.open_question_ids == ()


def test_no_progress_is_an_injected_interface_not_a_second_detector() -> None:
    inputs = _inputs()
    signal = NoProgressSignal(
        consecutive_no_gain=2,
        recovery_recommended="stop",
        reason=_reason("no_new_evidence"),
    )
    inputs["no_progress"] = signal
    decision = StopPolicy().evaluate(**inputs)
    assert decision.no_progress == signal
    assert decision.status == "partial"
    assert "no_progress_stop" in decision.reason_codes


def test_open_hypothesis_on_cancelled_question_does_not_block_completion() -> None:
    inputs = _inputs()
    superseded = _question("q_root", status="cancelled").model_copy(
        update={"status_reason": _reason("superseded_by_new_goal")}
    )
    inputs["question_graph"] = _graph(
        superseded,
        _question("q_next", parent_id="q_root", status="satisfied"),
        status="open",
    )
    inputs["evidence_graph"] = _evidence_graph()
    # Point claim to q_next instead of cancelled q_root
    claim = inputs["evidence_graph"].claims[0].model_copy(update={"question_ids": ["q_next"]})
    inputs["evidence_graph"] = inputs["evidence_graph"].model_copy(update={"claims": [claim]})
    inputs["hypothesis_set"] = _hypothesis_set(
        _hypothesis(hypothesis_id="hyp_reopen_q_root", status="active"),
        status="open",
    )
    decision = StopPolicy().evaluate(**inputs)
    assert "alternative_hypotheses_unresolved" not in decision.reason_codes


# 051 T004: the morning-run degradation lock. A rejected claim opens a reopen
# directive; reentry may run ONLY when the budget balance is known. The parallel
# cost race (051 L0.1) used to poison the balance to "unknown", which fail-closed
# continue_investigation and locked the already-built targeted re-evidence loop.
def test_known_balance_with_reopen_and_action_allows_reentry() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(
        verifications=_verification(unsupported_layer="content"))
    inputs["hypothesis_set"] = _hypothesis_set(
        _hypothesis(status="active", with_action=True), status="open")
    # default _budget() balance is within_limit (known)
    decision = StopPolicy().evaluate(**inputs)
    assert "budget_balance_unknown" not in decision.reason_codes
    assert "verification_rejected" in decision.reason_codes
    assert decision.continue_investigation is True


def test_unknown_balance_locks_reentry_even_with_reopen_and_action() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(
        verifications=_verification(unsupported_layer="content"))
    inputs["hypothesis_set"] = _hypothesis_set(
        _hypothesis(status="active", with_action=True), status="open")
    inputs["budget_ledger"] = {**inputs["budget_ledger"], "balance_state": "unknown"}
    decision = StopPolicy().evaluate(**inputs)
    assert "budget_balance_unknown" in decision.reason_codes
    assert decision.continue_investigation is False


# 051 L3.1: partial_verified granularity. The stop status mirrors the answer's
# "verified / [Unverified·Reopened]" split: a verified proposition subset coexisting
# with an explicitly rejected proposition is partial_verified, not a blanket partial.
# This refines granularity only — answered still requires zero findings, and a single
# rejected proposition with no verified remainder (or a delivery-only gap) stays partial.
def _add_proposition(graph: EvidenceGraph, claim_id: str, *, unsupported_layer: str | None = None) -> EvidenceGraph:
    cit_id = f"cit_{claim_id}"
    ver_id = f"ver_{claim_id}"
    graph.add_citation(Citation(
        citation_id=cit_id,
        claim_id=claim_id,
        evidence_refs=[{"kind": "observation", "id": "obs_1"}],
        locators=[{
            "source_id": "video",
            "window": _window(),
            "frame_refs": [],
            "roi": _roi(),
            "artifact_ref": {"artifact_id": "art_frame", "kind": "frame", "sha256": "b" * 64},
            "access_state": "accessible",
        }],
        content_support="supported",
        verification_ids=[ver_id],
    ))
    layers = {
        name: _layer(
            performed=True,
            verdict="unsupported" if name == unsupported_layer else "supported",
            actual_read=name == "content",
        )
        for name in ("formal", "content", "reasoning")
    }
    graph.verifications.append({
        "verification_id": ver_id,
        "claim_id": claim_id,
        "revision": 1,
        "as_of": LATER.isoformat(),
        **layers,
        "independent": _layer(performed=False, verdict=None),
        "aspects": [{
            "aspect": "occurrence",
            "required_evidence_ids": ["obs_1"],
            **layers,
            "reopen_question_ids": ["q_root"] if unsupported_layer else [],
        }],
    })
    graph.add_claim(Claim(
        claim_id=claim_id,
        claim_key=f"clk_{claim_id}",
        revision=1,
        supersedes=[],
        as_of=LATER,
        recorded_at=LATER,
        statement={"zh": "第二命题", "en": "Second proposition"},
        claim_type="scene_attribute",
        status="suspected",
        lifecycle_state="active",
        scope={"source_ids": ["video"], "windows": [_window()], "rois": [_roi()]},
        question_ids=["q_root"],
        evidence_ids=["obs_1"],
        citation_ids=[cit_id],
        evidence_policy=_policy("scene_attribute"),
        verification_ids=[ver_id],
        alternative_hypothesis_ids=(),
        conflicts=[],
        body_eligible=True,
        correction=None,
    ))
    return graph


def test_partial_verified_when_verified_subset_coexists_with_rejected_proposition() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _add_proposition(_evidence_graph(), "clm_2", unsupported_layer="content")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial_verified"
    assert decision.answered is False
    assert decision.verified_claim_ids == ("clm_1",)
    assert "verification_rejected" in decision.reason_codes


def test_all_propositions_verified_is_answered_not_partial_verified() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _add_proposition(_evidence_graph(), "clm_2")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "answered"
    assert decision.verified_claim_ids == ()


def test_all_propositions_rejected_is_not_partial_verified() -> None:
    inputs = _inputs()
    graph = _evidence_graph(verifications=_verification(unsupported_layer="content"))
    inputs["evidence_graph"] = _add_proposition(graph, "clm_2", unsupported_layer="content")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status != "partial_verified"
    assert decision.verified_claim_ids == ()
    assert "verification_rejected" in decision.reason_codes


def test_verified_subset_with_delivery_only_gap_stays_partial() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _add_proposition(_evidence_graph(), "clm_2")
    inputs["delivery_state"] = _delivery_state("missing")
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert "required_delivery_incomplete" in decision.reason_codes
    assert decision.verified_claim_ids == ()


def test_single_rejected_proposition_without_verified_remainder_stays_partial() -> None:
    inputs = _inputs()
    inputs["evidence_graph"] = _evidence_graph(verifications=_verification(unsupported_layer="content"))
    decision = StopPolicy().evaluate(**inputs)
    assert decision.status == "partial"
    assert decision.verified_claim_ids == ()
