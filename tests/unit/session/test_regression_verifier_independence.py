"""T114 regression: access is not content support; repetition is not independence.

Offline mechanism regressions only.  No quality score is computed or published.
"""
from __future__ import annotations

import pytest

from panoptes.agent.session.independence import classify_independence
from panoptes.agent.session.verify import (
    ReviewerIdentity,
    apply_verification_to_citation,
)
from unit.session.test_independent_review import (
    _evidence,
    _hash,
    _model_reviewer,
    _producer,
)
from unit.session.test_review_falsification import _judge_aspect
from unit.session.test_verification import (
    _case,
    _codes,
    _graph_citation,
    _verify,
)

pytestmark = pytest.mark.unit


def _reviewer(model: str, context: str, prompt: str = "prompt-reviewer@2") -> ReviewerIdentity:
    return ReviewerIdentity(
        kind="model",
        reviewer_id=f"review-{model}-{context}",
        provider_id="provider-review",
        model_id=model,
        prompt_id=prompt,
        context_hash=context,
        method_id="vlm.review@2",
        sensor_id="camera-1",
        basis="different_model",
    )


@pytest.mark.parametrize(
    ("model", "context", "expected_reason"),
    [
        ("model-a", "context-a", "same_model_same_context"),
        ("model-a", "context-new", "same_model"),
        ("model-b", "context-a", "same_context"),
    ],
)
def test_same_model_or_context_regression_blocks_body_and_new_independence_api(
    model: str, context: str, expected_reason: str
) -> None:
    case = _case()
    result = _verify(case, reviewer=_reviewer(model, context))

    assert result.record["formal"]["verdict"] == "supported"
    assert result.record["content"]["verdict"] == "supported"
    assert result.record["reasoning"]["verdict"] == "supported"
    assert result.record["independent"]["verdict"] == "unsupported"
    assert result.record["independent"]["independence"]["status"] == "not_independent"
    assert result.body_eligible is False
    assert "not_independent" in _codes(result)

    provenance = _producer(
        actor="review-run",
        provider="provider-review",
        model=model,
        prompt="prompt-reviewer@2",
        context=context,
        method="vlm.review@2",
        sensor="camera-a",
    )
    reviewer = _evidence("evd_review", provenance=provenance)
    independent = classify_independence(_evidence(), reviewer)
    assert independent.status == "not_independent"
    assert independent.reason_code == expected_reason
    assert independent.candidate_provenance is not None
    assert independent.candidate_provenance.prompt_hash == _hash("prompt-reviewer@2")
    assert independent.candidate_provenance.context_hash == _hash(context)


def test_accessible_citation_with_contradicting_pixels_is_rejected() -> None:
    case = _case()
    result = _verify(
        case,
        judge=_judge_aspect("process", "content", "unsupported", require_pixels=True),
    )

    citation = apply_verification_to_citation(_graph_citation(), result)

    assert result.evaluation.citations_accessible is True
    assert result.record["formal"]["verdict"] == "supported"
    assert result.record["content"]["verdict"] == "unsupported"
    assert result.record["independent"]["verdict"] == "supported"
    assert result.body_eligible is False
    assert "content_unsupported" in _codes(result)
    assert all(item.access_state == "accessible" for item in citation.locators)
    assert citation.content_support == "unsupported"
    assert result.verification_id in citation.verification_ids


def test_accessible_citation_with_wrong_entity_is_formally_rejected() -> None:
    case = _case()
    case["resolver"].records[("tenant", "user", "obs_process_1")]["content"]["actor_entity_id"] = (
        "ent_wrong_actor"
    )

    result = _verify(case)
    citation = apply_verification_to_citation(_graph_citation(), result)

    assert result.evaluation.citations_accessible is True
    assert result.record["formal"]["verdict"] == "unsupported"
    assert result.body_eligible is False
    assert "actor_mismatch" in _codes(result)
    assert citation.content_support == "unsupported"
    assert all(item.access_state == "accessible" for item in citation.locators)


def test_supported_repeat_text_cannot_supply_its_own_independent_evidence() -> None:
    original = _evidence()
    same_answer = _model_reviewer(
        provider="provider-a",
        model="model-a",
        prompt="prompt-a",
        context="context-a",
        method="vlm.observe@1",
    )

    reused = classify_independence(original, same_answer)
    derivative = classify_independence(
        original,
        _model_reviewer(derived_outputs=("evd_original",)),
    )

    assert reused.reason_code == "same_model_same_context"
    assert derivative.reason_code == "tested_output_derivative"
    assert not reused.independent and not derivative.independent


def test_content_support_and_independence_remain_separate_regression_layers() -> None:
    case = _case()
    result = _verify(case, reviewer=_reviewer("model-a", "context-a"))
    citation = apply_verification_to_citation(_graph_citation(), result)

    # Actual pixels may support the Claim while the reviewer is non-independent.
    # Neither fact may be collapsed into a single generic "verification passed".
    assert citation.content_support == "supported"
    assert result.record["independent"]["verdict"] == "unsupported"
    assert result.body_eligible is False
    assert result.evaluation.evidence_supports_claim is None
