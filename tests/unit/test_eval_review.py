"""Offline content-support review tests for 043 T030.

Synthetic pixels/artifact payloads are injected through a resolver. A citation
being readable is deliberately tested separately from the claim being supported.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from panoptes.eval.investigation.review import (
    ProducerContext,
    ReviewerContext,
    adjudicate_content_support,
    build_content_review_input,
    gate_strict_success,
    unreviewed_content_review,
)
from panoptes.eval.investigation.score import ScoreInput

MEDIA_SHA256 = "01" * 32
ARTIFACT_SHA256 = "02" * 32


def _claim() -> dict:
    return {
        "claim_id": "clm_synthetic",
        "claim_key": "synthetic-relation",
        "revision": 2,
        "status": "suspected",
        "lifecycle_state": "active",
        "evidence_ids": ["obs_frame_12"],
        "citation_ids": ["cit_frame_12"],
        "question_ids": ["q_occurrence"],
        "statement": {"zh": "合成关系", "en": "Synthetic relation"},
    }


def _citation_result(*, accessible: bool = True) -> dict:
    return {
        "citation_id": "cit_frame_12",
        "claim_id": "clm_synthetic",
        "accessible": accessible,
        "status": "accessible" if accessible else "rejected",
        "http_status": 200 if accessible else 422,
        "violation_codes": [] if accessible else ["failed_coverage"],
        "resolved_locators": [],
        "media_hashes": {"video_1": MEDIA_SHA256} if accessible else {},
        "content_support": "not_checked",
        "error_code": None if accessible else "rejected",
    }


def _original_context() -> ProducerContext:
    return ProducerContext(
        model_profile_id="model-a",
        context_hash="context-1",
        method_id="vlm.describe@1",
        sensor_id="camera-1",
    )


def _reviewer(
    *,
    kind: str = "human",
    model: str | None = None,
    context: str = "human-review-context",
    method: str = "human.pixel_review@1",
    sensor: str | None = None,
    basis: str = "human_review",
) -> ReviewerContext:
    return ReviewerContext(
        kind=kind,
        reviewer_id="reviewer-1",
        model_profile_id=model,
        context_hash=context,
        method_id=method,
        sensor_id=sensor,
        basis=basis,
    )


class FakeContentResolver:
    def __init__(self) -> None:
        self.records = {
            ("tenant_a", "user_1", "obs_frame_12"): {
                "evidence_id": "obs_frame_12",
                "tenant_id": "tenant_a",
                "user_id": "user_1",
                "artifact_ref": {
                    "artifact_id": "frame_12",
                    "kind": "source_frame",
                    "sha256": ARTIFACT_SHA256,
                },
                "artifact_sha256": ARTIFACT_SHA256,
                "media_content_sha256": MEDIA_SHA256,
                "source_id": "video_1",
                "timestamps": [12.0],
                "content": {"synthetic_pixels": "object-A-left/object-B-right"},
            }
        }
        self.calls: list[tuple[str, str, str]] = []

    def read_evidence(self, *, tenant_id: str, user_id: str, evidence_id: str):
        self.calls.append((tenant_id, user_id, evidence_id))
        return self.records.get((tenant_id, user_id, evidence_id))


def _request(resolver: FakeContentResolver | None = None, *, accessible: bool = True):
    return build_content_review_input(
        claim=_claim(),
        citation_results=[_citation_result(accessible=accessible)],
        aspects=[
            {
                "aspect": "occurrence",
                "required_evidence_ids": ["obs_frame_12"],
                "question_id": "q_occurrence",
            }
        ],
        original_context=_original_context(),
        resolver=resolver or FakeContentResolver(),
        tenant_id="tenant_a",
        user_id="user_1",
    )


def _adjudicate(request, **overrides):
    kwargs = {
        "verdict": "supported",
        "formal_verdict": "supported",
        "reasoning_verdict": "supported",
        "reviewer": _reviewer(),
        "method": "human.pixel_review@1",
        "version": "043-content-review@1",
        "reason": {"zh": "实际帧内容支持该观察", "en": "The actual frame supports the observation"},
        "limitations": [],
        "checked_at": "2026-11-16T03:00:00Z",
    }
    kwargs.update(overrides)
    return adjudicate_content_support(request, **kwargs)


def _score() -> ScoreInput:
    return ScoreInput(
        case_answerability="answerable",
        expected_resolution="answer",
        run_status="completed",
        answer_correctness="correct",
        final_decision="answered",
        semantic_correct=True,
        evidence_accessible=True,
        evidence_supports_claim=None,
        trace_valid=True,
        reasoning_valid=True,
        required_subgoals_closed=True,
        delivery_complete=True,
        scope_overclaim=False,
        independent_run=True,
        heldout_test=True,
        certification_population="test_general_30",
    )


def test_review_input_contains_actual_scoped_artifact_reads_not_only_claim_text() -> None:
    resolver = FakeContentResolver()
    request = _request(resolver)
    assert request.input_complete is True
    assert len(request.reads) == 1
    assert request.reads[0].content["synthetic_pixels"] == "object-A-left/object-B-right"
    assert request.reads[0].artifact_ref.sha256 == ARTIFACT_SHA256
    assert resolver.calls == [("tenant_a", "user_1", "obs_frame_12")]


def test_human_content_review_can_support_without_auto_promoting_to_confirmed() -> None:
    record = _adjudicate(_request())
    assert record.formal.verdict == "supported"
    assert record.content.verdict == "supported"
    assert record.reasoning.verdict == "supported"
    assert record.independent.verdict == "supported"
    assert record.independent.independence.status == "independent"
    assert record.independent.independence.basis == "human_review"
    assert record.evidence_supports_claim is True
    assert record.body_eligible is True
    assert record.after_status == "suspected"
    assert record.report_complete is True


@pytest.mark.parametrize(
    ("model", "context", "basis"),
    [
        ("model-a", "context-1", "different_model"),
        ("model-a", "context-2", "different_model"),
        ("model-b", "context-1", "different_model"),
    ],
)
def test_same_model_or_same_context_second_answer_is_not_independent(
    model: str, context: str, basis: str
) -> None:
    reviewer = _reviewer(
        kind="model",
        model=model,
        context=context,
        method="vlm.describe@1",
        basis=basis,
    )
    record = _adjudicate(_request(), reviewer=reviewer, method="vlm.describe@1")
    assert record.content.verdict == "supported"
    assert record.independent.independence.status == "not_independent"
    assert record.independent.verdict == "unsupported"
    assert record.evidence_supports_claim is None
    assert record.body_eligible is False
    gate = gate_strict_success(_score(), record)
    assert gate.strict_success is False
    assert gate.report_status == "INCOMPLETE"
    assert gate.evidence_supports_claim is None


def test_different_model_and_different_context_can_be_independent_content_review() -> None:
    reviewer = _reviewer(
        kind="model",
        model="model-b",
        context="context-2",
        method="vlm.describe@2",
        basis="different_model",
    )
    record = _adjudicate(_request(), reviewer=reviewer, method="vlm.describe@2")
    assert record.independent.independence.status == "independent"
    assert record.evidence_supports_claim is True
    assert gate_strict_success(_score(), record).strict_success is True


def test_different_measurement_method_is_independent_even_with_same_model_profile() -> None:
    reviewer = _reviewer(
        kind="measurement",
        model="model-a",
        context="context-1",
        method="geometry.contact@2",
        basis="different_method",
    )
    record = _adjudicate(_request(), reviewer=reviewer, method="geometry.contact@2")
    assert record.independent.independence.status == "independent"
    assert record.independent.independence.basis == "different_method"


def test_accessible_but_unsupporting_content_is_rejected_and_reopens_question() -> None:
    record = _adjudicate(
        _request(),
        verdict="unsupported",
        reasoning_verdict="unsupported",
        reason={"zh": "实际帧与窗口描述不符", "en": "The actual frame contradicts the window description"},
        aspect_verdicts={
            "occurrence": {"content": "unsupported", "reasoning": "unsupported"}
        },
    )
    assert record.content.verdict == "unsupported"
    assert record.evidence_supports_claim is False
    assert record.body_eligible is False
    assert record.reopen_question_ids == ["q_occurrence"]
    assert record.correction.from_status == "suspected"
    assert record.correction.to_status == "unreviewed"
    assert record.correction.revision == 3
    assert record.correction.reviewer.reviewer_id == "reviewer-1"
    gate = gate_strict_success(_score(), record)
    assert gate.strict_success is False
    assert gate.report_status == "COMPLETE"
    assert gate.scorecard.classification == "answer_correct_evidence_invalid"


def test_known_unsupported_content_is_false_even_when_reviewer_is_not_independent() -> None:
    reviewer = _reviewer(
        kind="model",
        model="model-a",
        context="context-1",
        method="vlm.describe@1",
        basis="different_model",
    )
    record = _adjudicate(
        _request(),
        verdict="unsupported",
        reasoning_verdict="unsupported",
        reviewer=reviewer,
        method="vlm.describe@1",
    )
    assert record.independent.independence.status == "not_independent"
    assert record.evidence_supports_claim is False
    assert gate_strict_success(_score(), record).report_status == "COMPLETE"


def test_unreviewed_content_blocks_strict_success_and_report_completion() -> None:
    record = unreviewed_content_review(
        _request(),
        method="content-review-policy@1",
        version="043-content-review@1",
    )
    assert record.content.execution_status == "not_performed"
    assert record.content.verdict is None
    assert record.evidence_supports_claim is None
    assert record.body_eligible is False
    gate = gate_strict_success(_score(), record)
    assert gate.strict_success is False
    assert gate.report_status == "INCOMPLETE"
    assert gate.scorecard is None


def test_missing_or_cross_tenant_content_read_cannot_be_adjudicated_supported() -> None:
    resolver = FakeContentResolver()
    resolver.records.clear()
    request = _request(resolver)
    assert request.input_complete is False
    record = _adjudicate(request)
    assert record.content.verdict == "undecidable"
    assert record.evidence_supports_claim is None
    assert record.body_eligible is False

    resolver = FakeContentResolver()
    key = ("tenant_a", "user_1", "obs_frame_12")
    resolver.records[key] = {**resolver.records[key], "tenant_id": "tenant_b"}
    request = _request(resolver)
    assert request.input_complete is False
    assert request.read_errors == ["evidence_not_found:obs_frame_12"]


def test_inaccessible_citation_cannot_be_hidden_by_supported_text_review() -> None:
    request = _request(accessible=False)
    assert request.input_complete is False
    record = _adjudicate(request)
    assert record.formal.verdict == "unsupported"
    assert record.content.verdict == "undecidable"
    assert record.body_eligible is False


def test_artifact_hash_mismatch_invalidates_the_actual_read() -> None:
    resolver = FakeContentResolver()
    key = ("tenant_a", "user_1", "obs_frame_12")
    resolver.records[key] = deepcopy(resolver.records[key])
    resolver.records[key]["artifact_sha256"] = "ff" * 32
    request = _request(resolver)
    assert request.input_complete is False
    assert request.read_errors == ["artifact_hash_mismatch:obs_frame_12"]


def test_no_verifier_ablation_keeps_formal_gate_but_disables_only_content_review() -> None:
    score = _score().model_copy(update={"evidence_supports_claim": True})
    record = unreviewed_content_review(
        _request(), method="no-verifier-ablation@1", version="043-content-review@1"
    )
    gate = gate_strict_success(
        score,
        record,
        content_required=False,
        independent_required=False,
    )
    assert gate.report_status == "COMPLETE"
    assert gate.strict_success is True
