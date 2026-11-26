"""043 T049/T081: evidence-bound hypotheses and honest alternative search."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from panoptes.agent.session.hypothesis_tools import (
    AlternativeSearch,
    HypothesisReopen,
    HypothesisSetUpdate,
    update_hypotheses,
)
from panoptes.agent.session.state import (
    Hypothesis,
    HypothesisAction,
    HypothesisSet,
    HypothesisUnknown,
    NegativeMemoryRef,
    UnapprovedMemoryError,
)
from panoptes.agent.session.contracts import LocalizedText

pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def _text(zh: str = "文本", en: str = "Text") -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _unknown() -> HypothesisUnknown:
    return HypothesisUnknown(code="process_unseen", text=_text("过程仍未知", "The process remains unknown"))


def _action() -> HypothesisAction:
    return HypothesisAction(
        action_id="act_review",
        capability_id="video.review",
        arguments={"window": [0, 2]},
        expected_evidence_gain=_text("取得能区分解释的证据", "Obtain evidence that distinguishes the explanations"),
        why=_text("检验当前假设", "Test the current hypothesis"),
    )


def _hypothesis(
    hypothesis_id: str,
    *,
    status: str = "active",
    support: tuple[str, ...] = (),
    counter: tuple[str, ...] = (),
    alternatives: tuple[str, ...] = (),
) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=hypothesis_id,
        question_id="q_root",
        statement=_text(hypothesis_id, hypothesis_id),
        status=status,
        support_evidence_ids=support,
        counter_evidence_ids=counter,
        unknowns=(_unknown(),) if status == "undetermined" else (),
        alternative_hypothesis_ids=alternatives,
        next_actions=(_action(),) if status in {"active", "undetermined"} else (),
        created_at=NOW,
        updated_at=NOW,
    )


def _identified_search() -> AlternativeSearch:
    return AlternativeSearch(
        status="identified",
        query="competing explanations supported by the evidence",
        evidence_ids=("obs_alt_search",),
    )


def test_supported_and_falsified_require_real_evidence_references() -> None:
    for status in ("supported", "falsified"):
        with pytest.raises(ValidationError, match="support|支持|反证|falsified"):
            _hypothesis("hyp_no_evidence", status=status)

    supported = update_hypotheses(None, HypothesisSetUpdate(
        investigation_id="inv_test",
        hypotheses=(
            _hypothesis("hyp_primary", status="supported", support=("obs_1",), alternatives=("hyp_alt",)),
            _hypothesis("hyp_alt", status="falsified", counter=("obs_2",), alternatives=("hyp_primary",)),
        ),
        alternative_search=_identified_search(),
        settle=True,
    ), as_of=NOW, hypothesis_set_id="hs_test_r1")
    assert supported.revision == 1
    assert supported.status == "settled"
    assert supported.hypotheses[0].support_evidence_ids == ("obs_1",)
    assert supported.hypotheses[1].counter_evidence_ids == ("obs_2",)


def test_open_reopen_and_alternative_links_append_revisions() -> None:
    initial = update_hypotheses(None, HypothesisSetUpdate(
        investigation_id="inv_test",
        hypotheses=(
            _hypothesis("hyp_primary", status="supported", support=("obs_1",), alternatives=("hyp_alt",)),
            _hypothesis("hyp_alt", status="falsified", counter=("obs_2",), alternatives=("hyp_primary",)),
        ),
        alternative_search=_identified_search(),
        settle=True,
    ), as_of=NOW)
    reopened = update_hypotheses(initial, HypothesisSetUpdate(
        investigation_id="inv_test",
        reopens=(HypothesisReopen(hypothesis_id="hyp_primary", evidence_ids=("obs_withdrawn",)),),
        alternative_search=_identified_search(),
    ), as_of=NOW)
    assert reopened.status == "open"
    assert reopened.revision == initial.revision + 1
    assert reopened.supersedes_set_id == initial.hypothesis_set_id
    assert reopened.hypotheses[0].status == "active"
    assert "obs_withdrawn" in reopened.hypotheses[0].counter_evidence_ids
    assert initial.hypotheses[0].status == "supported"


def test_no_second_explanation_is_explicit_unknown_not_an_invented_hypothesis() -> None:
    updated = update_hypotheses(None, HypothesisSetUpdate(
        investigation_id="inv_test",
        hypotheses=(_hypothesis("hyp_only", status="undetermined"),),
        alternative_search=AlternativeSearch(
            status="none_identified",
            query="search for an evidence-backed second explanation",
            evidence_ids=(),
            unknowns=(_unknown(),),
            next_actions=(_action(),),
        ),
    ), as_of=NOW)
    assert updated.status == "open"
    assert len(updated.hypotheses) == 1
    assert updated.alternative_search is not None
    assert updated.alternative_search.status == "none_identified"
    assert updated.alternative_search.unknowns
    assert updated.alternative_search.next_actions
    assert updated.hypotheses[0].status == "undetermined"

    with pytest.raises(ValueError, match="unknown|未知|evidence|证据"):
        update_hypotheses(None, HypothesisSetUpdate(
            investigation_id="inv_test",
            hypotheses=(_hypothesis("hyp_only", status="undetermined"),),
            alternative_search=AlternativeSearch(
                status="none_identified", query="second explanation", evidence_ids=(), unknowns=(),
            ),
        ), as_of=NOW)


def test_missing_alternative_search_cannot_silently_settle() -> None:
    with pytest.raises(ValueError, match="alternative|替代"):
        update_hypotheses(None, HypothesisSetUpdate(
            investigation_id="inv_test",
            hypotheses=(_hypothesis("hyp_only", status="supported", support=("obs_1",)),),
            settle=True,
        ), as_of=NOW)


def test_alternative_explanation_requires_evidence_not_just_a_statement() -> None:
    with pytest.raises(ValueError, match="alternative|替代|evidence|证据"):
        update_hypotheses(None, HypothesisSetUpdate(
            investigation_id="inv_test",
            hypotheses=(
                _hypothesis(
                    "hyp_primary", support=("obs_1",), alternatives=("hyp_unsupported_alt",),
                ),
                _hypothesis("hyp_unsupported_alt", alternatives=("hyp_primary",)),
            ),
            alternative_search=_identified_search(),
        ), as_of=NOW)


def test_none_identified_still_needs_a_falsifiable_next_action() -> None:
    with pytest.raises(ValueError, match="action|动作"):
        update_hypotheses(None, HypothesisSetUpdate(
            investigation_id="inv_test",
            hypotheses=(),
            alternative_search=AlternativeSearch(
                status="none_identified",
                query="second explanation",
                unknowns=(_unknown(),),
                next_actions=(),
            ),
        ), as_of=NOW)


def test_unapproved_or_withdrawn_negative_memory_cannot_support_or_falsify() -> None:
    for memory in (
        NegativeMemoryRef(unit_id="eu_pending", approval_status="pending_review", acceptance_policy_ref="policy@1"),
        NegativeMemoryRef(unit_id="eu_withdrawn", approval_status="approved", acceptance_policy_ref="policy@1", withdrawn=True),
    ):
        with pytest.raises(UnapprovedMemoryError):
            update_hypotheses(None, HypothesisSetUpdate(
                investigation_id="inv_test",
                hypotheses=(
                    _hypothesis("hyp_primary", status="supported", support=(memory.unit_id,), alternatives=("hyp_alt",)),
                    _hypothesis("hyp_alt", status="falsified", counter=("obs_2",), alternatives=("hyp_primary",)),
                ),
                alternative_search=_identified_search(),
                negative_memories=(memory,),
            ), as_of=NOW)

    approved = NegativeMemoryRef(
        unit_id="eu_approved", approval_status="approved", acceptance_policy_ref="policy@1",
    )
    accepted = update_hypotheses(None, HypothesisSetUpdate(
        investigation_id="inv_test",
        hypotheses=(
            _hypothesis("hyp_primary", status="supported", support=("eu_approved",), alternatives=("hyp_alt",)),
            _hypothesis("hyp_alt", status="falsified", counter=("obs_2",), alternatives=("hyp_primary",)),
        ),
        alternative_search=_identified_search(),
        negative_memories=(approved,),
    ), as_of=NOW)
    assert accepted.hypotheses[0].support_evidence_ids == ("eu_approved",)
