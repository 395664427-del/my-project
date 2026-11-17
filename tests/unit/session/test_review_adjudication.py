"""043 T112 candidate adjudication and annotation lineage mechanism tests."""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from panoptes.agent.session.contracts import LocalizedText
from panoptes.agent.session.review_adjudication import (
    ADJUDICATION_ACTIONS,
    REVIEW_ASPECTS,
    AnnotationAdjudicationInput,
    ReviewAdjudicationError,
    ReviewCandidate,
    adjudicate_candidate,
    adjudicate_candidate_no_verifier,
    adjudicate_instances,
    build_adjudication_input,
    select_review_candidates,
    unreviewed_instance_adjudication,
)
from panoptes.agent.session.verify import ReviewerIdentity
from unit.session.test_verification import NOW, QUESTIONS, _case, _supportive_judge

SHA = "04" * 32


def _score(**changes):
    values = {
        "case_answerability": "answerable",
        "expected_resolution": "answer",
        "run_status": "completed",
        "answer_correctness": "correct",
        "final_decision": "answered",
        "semantic_correct": True,
        "evidence_accessible": True,
        "evidence_supports_claim": True,
        "trace_valid": True,
        "reasoning_valid": True,
        "required_subgoals_closed": True,
        "delivery_complete": True,
        "scope_overclaim": False,
        "independent_run": True,
        "heldout_test": True,
        "certification_population": "test_general_30",
    }
    values.update(changes)
    return values


def _candidate(case, **changes):
    values = {
        "claim": case["claim"],
        "score": _score(),
        "strict_success_candidate": True,
        "required_aspects": REVIEW_ASPECTS,
    }
    values.update(changes)
    return ReviewCandidate(**values)


def _reviewer(reviewer_id="human-adjudicator"):
    return ReviewerIdentity(
        kind="human",
        reviewer_id=reviewer_id,
        provider_id="prv_human_review",
        model_id=None,
        prompt_id="human-content-adjudication@2",
        context_hash="independent-human-context",
        method_id="human.raw-media-adjudication@2",
        basis="human_review",
    )


def _kwargs(case, **changes):
    values = {
        "tenant_id": "tenant",
        "user_id": "user",
        "evidence_resolver": case["resolver"],
        "producer": case["producer"],
        "reviewer": _reviewer(),
        "checked_at": NOW,
        "aspect_questions": QUESTIONS,
        "citation_results": case["citation_results"],
    }
    values.update(changes)
    return values


def _outcome_case():
    case = _case()
    segment = case["segment"].model_copy(update={
        "outcome_observed": True,
        "outcome_status": "succeeded",
    })
    case["segment"] = segment
    case["action"] = segment
    case["segmentation"] = case["segmentation"].model_copy(update={"segments": (segment,)})
    return case


def test_selection_covers_strict_adversarial_non_abstain_and_false_confidence() -> None:
    case = _case()
    strict = ReviewCandidate(claim=case["claim"], score=_score())
    adversarial = ReviewCandidate(
        claim=case["claim"],
        score=_score(
            answer_correctness="incorrect",
            semantic_correct=False,
            evidence_supports_claim=False,
            scope_overclaim=True,
        ),
        adversarial=True,
    )
    abstain = ReviewCandidate(
        claim=case["claim"],
        score=_score(
            case_answerability="justified_abstain",
            expected_resolution="abstain",
            answer_correctness="not_applicable",
            final_decision="abstain",
            semantic_correct=False,
            evidence_accessible=None,
            evidence_supports_claim=None,
            trace_valid=None,
            reasoning_valid=None,
            required_subgoals_closed=False,
            delivery_complete=False,
            independent_run=False,
            heldout_test=False,
            certification_population="other",
        ),
        adversarial=True,
    )
    selected = select_review_candidates([strict, adversarial, abstain])
    assert selected == (strict, adversarial)
    assert "strict_success_candidate" in strict.selection_reasons()
    assert "adversarial_non_abstain" in adversarial.selection_reasons()
    assert "suspected_false_confidence" in adversarial.selection_reasons()
    assert abstain.requires_review() is False


def test_supported_aspect_review_appends_revision_basis_and_reviewer_version() -> None:
    case = _outcome_case()
    original = deepcopy(case["claim"])
    result = adjudicate_candidate(
        _candidate(case),
        **_kwargs(case),
        action=case["action"],
        segment=case["segment"],
        segmentation=case["segmentation"],
        judge=_supportive_judge,
    )

    aspects = {item["aspect"] for item in result.verification.record["aspects"]}
    assert set(REVIEW_ASPECTS) <= aspects
    assert result.revised_claim is not None
    assert result.revised_claim.revision == original["revision"] + 1
    assert result.revised_claim.supersedes == [original["claim_id"]]
    assert result.revised_claim.correction is not None
    assert result.revised_claim.correction.basis_evidence_ids
    assert result.revised_claim.correction.reason.zh
    assert result.revised_claim.correction.reason.en
    assert result.revised_claim.correction.reviewer.reviewer_id == "human-adjudicator"
    assert result.revised_claim.correction.reviewer.version == "human-content-adjudication@2"
    assert result.reviewer_version["prompt_version"] == "human-content-adjudication@2"
    assert result.strict_gate.strict_success is True
    assert result.strict_gate.report_status == "COMPLETE"
    assert result.reopens == ()
    assert case["claim"] == original


def test_rejected_content_creates_unreviewed_revision_and_reopen_not_body() -> None:
    case = _outcome_case()
    original = deepcopy(case["claim"])

    def reject(context):
        response = _supportive_judge(context)
        response["aspects"]["process"] = {"content": "unsupported", "reasoning": "unsupported"}
        response["reason"] = {"zh": "实际过程证据不支持结论", "en": "Actual process evidence does not support the Claim"}
        return response

    result = adjudicate_candidate(
        _candidate(case),
        **_kwargs(case),
        action=case["action"],
        segment=case["segment"],
        segmentation=case["segmentation"],
        judge=reject,
    )

    assert result.revised_claim is not None
    assert result.revised_claim.status == "unreviewed"
    assert result.revised_claim.body_eligible is False
    assert result.revised_claim.revision == 2
    assert result.revised_claim.correction is not None
    assert result.revised_claim.correction.basis_evidence_ids
    assert any(item.aspect == "process" for item in result.reopens)
    assert result.reopen_directives
    assert result.strict_gate.strict_success is False
    assert result.body_eligible is False
    assert case["claim"] == original


def test_missing_reviewer_blocks_strict_success_without_fabricated_revision() -> None:
    case = _outcome_case()
    original = deepcopy(case["claim"])
    result = adjudicate_candidate(
        _candidate(case),
        **_kwargs(case),
        action=case["action"],
        segment=case["segment"],
        segmentation=case["segmentation"],
        judge=None,
    )

    assert result.revised_claim is None
    assert result.strict_gate.strict_success is False
    assert result.strict_gate.report_status == "INCOMPLETE"
    assert result.strict_gate.evidence_supports_claim is None
    assert result.unreviewed is True
    assert any(item.code == "reviewer_unavailable" for item in result.reopens)
    assert case["claim"] == original


def test_no_verifier_disables_only_content_and_keeps_other_gates() -> None:
    case = _outcome_case()
    result = adjudicate_candidate_no_verifier(
        _candidate(case),
        **_kwargs(case),
        action=case["action"],
        segment=case["segment"],
        segmentation=case["segmentation"],
    )

    record = result.verification.evaluation
    assert record.content.execution_status == "not_performed"
    assert record.content.verdict is None
    assert record.formal.execution_status == "performed"
    assert record.reasoning.execution_status == "performed"
    assert record.reasoning.verdict == "supported"
    assert record.independent.execution_status == "performed"
    assert record.independent.independence.status == "independent"
    assert result.strict_gate.strict_success is True
    assert result.strict_gate.report_status == "COMPLETE"
    assert result.revised_claim is None
    assert result.mode == "no_verifier"


def test_no_verifier_still_reopens_reasoning_failure() -> None:
    case = _outcome_case()
    candidate = _candidate(case, score=_score(
        answer_correctness="incorrect",
        semantic_correct=False,
        reasoning_valid=False,
        evidence_supports_claim=True,
    ))
    result = adjudicate_candidate_no_verifier(
        candidate,
        **_kwargs(case),
        action=case["action"],
        segment=case["segment"],
        segmentation=case["segmentation"],
    )

    assert result.verification.evaluation.content.execution_status == "not_performed"
    assert result.verification.evaluation.reasoning.verdict == "unsupported"
    assert any(item.layer == "reasoning" for item in result.reopens)
    assert result.revised_claim is not None
    assert result.revised_claim.status == "unreviewed"
    assert result.strict_gate.strict_success is False
    assert result.strict_gate.scorecard is not None
    assert result.strict_gate.scorecard.classification == "evidence_valid_reasoning_invalid"


def test_no_verifier_does_not_count_same_model_same_context_as_independent() -> None:
    case = _outcome_case()
    reviewer = ReviewerIdentity(
        kind="model",
        reviewer_id="same-model-reviewer",
        provider_id="prv_producer",
        model_id=case["producer"].model_id,
        prompt_id="review@1",
        context_hash=case["producer"].context_hash,
        method_id="vlm.review@1",
        basis="different_model",
    )
    result = adjudicate_candidate_no_verifier(
        _candidate(case),
        **_kwargs(case, reviewer=reviewer),
        action=case["action"],
        segment=case["segment"],
        segmentation=case["segmentation"],
    )

    assert result.verification.evaluation.independent.independence.status == "not_independent"
    assert result.strict_gate.strict_success is False
    assert result.strict_gate.report_status == "INCOMPLETE"
    assert any(item.code == "not_independent" for item in result.reopens)


def _annotations():
    return (
        {
            "annotation_id": "ann_a",
            "annotator_id": "annotator-a",
            "instances": (
                {"instance_id": "a1", "payload": {"label": "process"}},
                {"instance_id": "a2", "payload": {"label": "after_state"}},
            ),
        },
        {
            "annotation_id": "ann_b",
            "annotator_id": "annotator-b",
            "instances": (
                {"instance_id": "b1", "payload": {"label": "appearance"}},
            ),
        },
    )


def _ref(annotation_id, instance_id):
    return {"annotation_id": annotation_id, "instance_id": instance_id}


def _mappings(action):
    if action == "accept_a":
        return (
            {"sources": (_ref("ann_a", "a1"),), "final_instance_ids": ("gold_a1",)},
            {"sources": (_ref("ann_a", "a2"),), "final_instance_ids": ("gold_a2",)},
            {"sources": (_ref("ann_b", "b1"),), "final_instance_ids": ()},
        )
    if action == "accept_b":
        return (
            {"sources": (_ref("ann_a", "a1"),), "final_instance_ids": ()},
            {"sources": (_ref("ann_a", "a2"),), "final_instance_ids": ()},
            {"sources": (_ref("ann_b", "b1"),), "final_instance_ids": ("gold_b1",)},
        )
    if action in {"relabel", "rebind"}:
        return (
            {"sources": (_ref("ann_a", "a1"),), "final_instance_ids": ("gold_a1",)},
            {"sources": (_ref("ann_a", "a2"),), "final_instance_ids": ("gold_a2",)},
            {"sources": (_ref("ann_b", "b1"),), "final_instance_ids": ("gold_b1",)},
        )
    if action == "merge":
        return (
            {"sources": (_ref("ann_a", "a1"), _ref("ann_a", "a2")), "final_instance_ids": ("gold_merged",)},
            {"sources": (_ref("ann_b", "b1"),), "final_instance_ids": ("gold_b1",)},
        )
    if action == "split":
        return (
            {"sources": (_ref("ann_a", "a1"),), "final_instance_ids": ("gold_split_1", "gold_split_2")},
            {"sources": (_ref("ann_a", "a2"),), "final_instance_ids": ("gold_a2",)},
            {"sources": (_ref("ann_b", "b1"),), "final_instance_ids": ("gold_b1",)},
        )
    if action == "mark_unknown":
        return (
            {"sources": (_ref("ann_a", "a1"),), "final_instance_ids": ("unknown_a1",)},
            {"sources": (_ref("ann_a", "a2"),), "final_instance_ids": ("unknown_a2",)},
            {"sources": (_ref("ann_b", "b1"),), "final_instance_ids": ("unknown_b1",)},
        )
    raise AssertionError(action)


def _annotation_request(action, **changes):
    values = {
        "case_id": "case_action_review",
        "revision": 4,
        "annotations": _annotations(),
        "action": action,
        "mappings": _mappings(action),
        "reviewer": _reviewer("third-person-adjudicator"),
        "reason": {"zh": "第三人读取原始媒体后裁决", "en": "Third-person adjudication from raw media"},
        "basis_evidence_ids": ("obs_raw_media", "art_original_tracks"),
        "reopen_question_ids": (),
    }
    values.update(changes)
    return values


@pytest.mark.parametrize("action", ADJUDICATION_ACTIONS)
def test_all_adjudication_actions_preserve_originals_instance_mapping_and_version(action) -> None:
    original = deepcopy(_annotations())
    original_json = json.loads(json.dumps(original))
    request = build_adjudication_input(**_annotation_request(action))
    assert isinstance(request, AnnotationAdjudicationInput)
    result = adjudicate_instances(request)

    assert result.gold_complete is True
    assert result.report_status == "COMPLETE"
    assert result.action == action
    assert result.revision == 4
    assert result.final_instance_ids
    assert result.reviewer is not None
    assert result.reviewer.prompt_id == "human-content-adjudication@2"
    assert result.basis_evidence_ids == ("obs_raw_media", "art_original_tracks")
    assert [item.model_dump(mode="python") for item in result.annotations] == list(original)
    mapped = {
        (ref.annotation_id, ref.instance_id)
        for mapping in result.mappings
        for ref in mapping.sources
    }
    assert mapped == {
        ("ann_a", "a1"), ("ann_a", "a2"), ("ann_b", "b1"),
    }
    payload = result.to_dict()
    assert payload["original_annotations"] == original_json
    assert payload["reviewer_version"] == "human-content-adjudication@2"


def test_unreviewed_adjudication_blocks_final_gold_and_preserves_originals() -> None:
    pending = unreviewed_instance_adjudication(
        case_id="case_pending",
        revision=1,
        annotations=_annotations(),
        reason={"zh": "第三人复核尚未完成", "en": "Third-person review is not complete"},
        reviewer=_reviewer("third-person-adjudicator"),
        reopen_question_ids=("q_process",),
    )
    assert pending.gold_complete is False
    assert pending.report_status == "INCOMPLETE"
    assert pending.final_instance_ids == ()
    assert pending.mappings == ()

    reopened = adjudicate_instances(_annotation_request("relabel", reopen_question_ids=("q_process",)))
    assert reopened.status == "unreviewed"
    assert reopened.gold_complete is False
    assert reopened.final_instance_ids == ()
    assert reopened.reopen_question_ids == ("q_process",)


def test_invalid_instance_mapping_or_non_third_party_reviewer_fails_closed() -> None:
    with pytest.raises(ReviewAdjudicationError, match="merge_requires_multi_source_mapping"):
        adjudicate_instances(_annotation_request("merge", mappings=_mappings("relabel")))
    with pytest.raises(ReviewAdjudicationError, match="adjudicator_must_be_third_person"):
        adjudicate_instances(_annotation_request("relabel", reviewer=_reviewer("annotator-a")))
    incomplete = _annotation_request("relabel", mappings=_mappings("relabel")[:1])
    with pytest.raises(ReviewAdjudicationError, match="original_instance_mapping_incomplete"):
        adjudicate_instances(incomplete)
