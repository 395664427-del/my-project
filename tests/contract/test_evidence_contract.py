"""011 契约：证据绑定、测量优先、confirmed 门槛与引用。"""

from __future__ import annotations

import pytest

from fixtures.agent import event, observation
from panoptes.evidence.binder import build_event_claim
from panoptes.evidence.models import EvidenceRuleError
from panoptes.models.event import Event

pytestmark = pytest.mark.contract


def _observations(event_id: str = "ev1"):
    return [
        observation(obs_id="obs_f1", source_type="frame", source_id="v1:1",
                    capability_id="video.frame.evidence",
                    frame_path="frames/f1.jpg", start_s=1.0, end_s=1.0),
        observation(obs_id="obs_f2", source_type="frame", source_id="v1:2",
                    capability_id="video.frame.evidence",
                    frame_path="frames/f2.jpg", start_s=2.0, end_s=2.0),
        observation(obs_id="obs_m1", source_type="task", source_id=event_id,
                    capability_id="cv.measure.l4", modality="structured",
                    frame_path="", start_s=1.0, end_s=2.0),
        observation(obs_id="obs_q1", source_type="model", source_id=event_id,
                    capability_id="vlm.gateway.frame_qa", modality="text",
                    frame_path="", start_s=1.0, end_s=2.0),
    ]


def test_confirmed_claim_binds_two_independent_observations() -> None:
    claim, limitations = build_event_claim(
        event(state="confirmed"), _observations(), claim_id="claim_ev1",
        tenant_id="t1", user_id="u1", pack_id="traffic", min_evidence=2)
    assert claim.state == "confirmed"
    assert len(claim.evidence_ids) == 4
    assert claim.citations
    assert claim.review is not None and claim.review.required is True
    assert not any("低于" in item for item in limitations)


def test_single_observation_downgrades_confirmed_to_suspected() -> None:
    claim, limitations = build_event_claim(
        event(state="confirmed"), [_observations()[0]], claim_id="claim_ev2",
        tenant_id="t1", user_id="u1", pack_id="traffic", min_evidence=2)
    assert claim.state == "suspected"
    assert any("独立证据" in item for item in limitations)


def test_measurement_negative_conflicts_with_model_quote() -> None:
    from panoptes.models.evidence import Evidence, Measurement

    base = event(state="confirmed")
    normal = Measurement(method="gap_scan", verdict="normal", confidence=0.8)
    # 旧产物/适配器输入可能绕过 Event 的严格门禁；binder 必须再做一次冲突判定。
    conflicting = base.model_copy(update={
        "evidence": Evidence(frames=base.evidence.frames, measurement=normal,
                             model_quotes=base.evidence.model_quotes),
    })
    claim, limitations = build_event_claim(
        conflicting, _observations(), claim_id="claim_ev3",
        tenant_id="t1", user_id="u1", pack_id="traffic", min_evidence=2)
    assert claim.state == "suspected"
    assert any("冲突" in item for item in limitations)


def test_measured_claim_must_not_drop_citation() -> None:
    claim, _ = build_event_claim(
        event(state="confirmed"), _observations(), claim_id="claim_ev4",
        tenant_id="t1", user_id="u1", pack_id="traffic", min_evidence=2)
    claim.citations = []
    with pytest.raises(EvidenceRuleError) as exc:
        claim.validate_publishable(high_risk=True)
    assert exc.value.code == "confirmed_requires_citation"
