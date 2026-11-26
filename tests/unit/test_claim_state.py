"""011 单元：Claim 状态机、独立证据门槛与引用解析。"""

from __future__ import annotations

import pytest

from fixtures.agent import claim, observation
from panoptes.evidence import store
from panoptes.evidence.models import Citation, EvidenceRuleError, assert_transition, can_transition
from panoptes.evidence.store import independent_evidence_count
from panoptes.platform.db import Database

pytestmark = pytest.mark.unit


def test_state_machine_allows_only_whitelisted_transitions() -> None:
    assert can_transition("unverified", "suspected")
    assert can_transition("suspected", "confirmed")
    assert can_transition("confirmed", "refuted")
    assert not can_transition("refuted", "confirmed")
    with pytest.raises(EvidenceRuleError):
        assert_transition("refuted", "confirmed")


def test_independent_evidence_deduplicates_same_source_and_method() -> None:
    o1 = observation(obs_id="obs_1", source_id="frame:1")
    o2 = observation(obs_id="obs_2", source_id="frame:1")
    o3 = observation(obs_id="obs_3", source_id="frame:2")
    payloads = [o.model_dump(mode="json") for o in (o1, o2, o3)]
    assert independent_evidence_count(payloads) == 2


def test_claim_store_and_transition(tmp_path) -> None:
    db = Database(tmp_path / "claims.db")
    tenant_id, user_id = "t1", "u1"
    obs1 = observation(obs_id="obs_aaaaaaaaaaaaaaaa", tenant_id=tenant_id, user_id=user_id,
                       source_id="frame:1")
    obs2 = observation(obs_id="obs_bbbbbbbbbbbbbbbb", tenant_id=tenant_id, user_id=user_id,
                       source_id="frame:2", capability_id="cv.measure.l4",
                       modality="structured")
    store.create_observation(db, obs1)
    store.create_observation(db, obs2)
    citations = [
        Citation(citation_id="cit_1", observation_id=obs1.observation_id, accessible=True),
        Citation(citation_id="cit_2", observation_id=obs2.observation_id, accessible=True),
    ]
    item = claim(state="suspected", evidence_ids=[obs1.observation_id],
                 citations=citations[:1])
    stored = store.create_claim(db, item, min_evidence=2)
    assert stored["state"] == "suspected"
    assert store.get_claim(db, tenant_id, user_id, item.claim_id)["evidence_ids"] == [obs1.observation_id]

    confirmed = store.update_claim_state(db, tenant_id, user_id, item.claim_id, "confirmed")
    assert confirmed["state"] == "confirmed"
    with pytest.raises(EvidenceRuleError):
        store.update_claim_state(db, tenant_id, user_id, item.claim_id, "suspected")


def test_confirmed_requires_two_independent_evidence_or_exception() -> None:
    citation = Citation(citation_id="cit_1", observation_id="obs_aaaaaaaaaaaaaaaa", accessible=True)
    one = claim(state="confirmed", evidence_ids=["obs_aaaaaaaaaaaaaaaa"], citations=[citation])
    with pytest.raises(EvidenceRuleError) as exc:
        one.validate_publishable()
    assert exc.value.code == "confirmed_requires_two_evidence"
    with pytest.raises(EvidenceRuleError) as exc:
        one.validate_publishable(allow_single_evidence=True, single_evidence_reason="")
    assert exc.value.code == "single_evidence_reason_missing"
    one.validate_publishable(allow_single_evidence=True,
                             single_evidence_reason="只有一个水尺读数")


def test_citation_resolution_rejects_cross_tenant(tmp_path) -> None:
    db = Database(tmp_path / "citations.db")
    obs = observation(obs_id="obs_aaaaaaaaaaaaaaaa", tenant_id="t1", user_id="u1")
    store.create_observation(db, obs)
    citation = Citation(citation_id="cit_1", observation_id=obs.observation_id)
    resolved = store.validate_citations(db, "t1", "u1", [citation])
    assert resolved[0].accessible is True
    with pytest.raises(EvidenceRuleError) as exc:
        store.validate_citations(db, "t2", "u2", [citation])
    assert exc.value.code == "citation_unresolvable"
