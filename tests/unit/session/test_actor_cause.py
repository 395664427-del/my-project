"""Actor-cause projection reuses T077 attribution and requires a real mechanism."""
from __future__ import annotations

import pytest

from panoptes.agent.session.actions import (
    ActorAttribution,
    ActorCandidate,
    Reason,
    actor_cause,
)
from panoptes.agent.session.contracts import LocalizedText
from panoptes.evidence.graph import Relation
from unit.session.test_action_instances import _action, _measurement
from unit.session.test_evidence_graph import mechanism_dict


def _reason() -> Reason:
    return Reason(
        code="ambiguous_visible_evidence",
        text=LocalizedText(zh="行为者仍有多个候选", en="Multiple actor candidates remain"),
        evidence_ids=("obs_actor",),
    )


def _mechanism(
    *,
    relation_type: str = "mechanism",
    actor: str = "ent_actor",
    track: str = "trk_A",
) -> Relation:
    raw = mechanism_dict()
    raw.update({
        "relation_id": f"rel_{relation_type}",
        "relation_type": relation_type,
        "subject": {"entity_id": actor, "tracklet_id": track},
        "object": {"entity_id": "ent_object", "tracklet_id": "trk_B"},
    })
    raw["time_order"]["subject_window"] = {
        **raw["time_order"]["subject_window"], "t_start": 0.0, "t_end": 2.0,
    }
    return Relation.model_validate(raw)


def _attributed_action():
    actor = ActorAttribution.identified("ent_actor", "trk_A", ("obs_actor",))
    return _action("seg_actor_cause", 0.0, 2.0, actor=actor)


def test_attributed_actor_without_mechanism_is_not_causal() -> None:
    action = _attributed_action()
    result = actor_cause(action)
    assert result.status == "unknown"
    assert result.actor_entity_id == "ent_actor"
    assert result.mechanism is None
    assert result.is_causal is False


def test_candidate_actor_stays_candidate_and_reuses_t077_attribution() -> None:
    attribution = ActorAttribution.from_candidates((
        ActorCandidate(entity_id="ent_A", tracklet_id="trk_A", evidence_ids=("obs_actor_a",)),
        ActorCandidate(entity_id="ent_B", tracklet_id="trk_A", evidence_ids=("obs_actor_b",)),
    ), unknown_reason=_reason())
    action = _action(
        "seg_candidate_actor",
        0.0,
        2.0,
        actor=attribution,
        measurement=_measurement(start=0.0, end=2.0, subject_entity="ent_A"),
    )
    result = actor_cause(action, _mechanism(actor="ent_A"))
    assert result.status == "candidates"
    assert result.actor_entity_id is None
    assert result.actor_candidate_ids == ("ent_A", "ent_B")
    assert result.actor_attribution is action.actor_attribution
    assert result.is_causal is False


def test_unknown_actor_cannot_be_reconstructed_from_mechanism_subject() -> None:
    action = _action("seg_unknown_actor", 0.0, 2.0)
    result = actor_cause(action, _mechanism())
    assert result.status == "unknown"
    assert result.actor_entity_id is None
    assert result.actor_attribution is action.actor_attribution
    assert result.is_causal is False


def test_appearance_or_reid_candidate_is_not_a_mechanism() -> None:
    action = _attributed_action()
    for relation_type in ("appearance_candidate", "temporal"):
        result = actor_cause(action, _mechanism(relation_type=relation_type))
        assert result.status == "unknown"
        assert result.mechanism is None
        assert result.is_causal is False


def test_actor_and_bound_mechanism_form_actor_cause_without_second_attribution() -> None:
    action = _attributed_action()
    mechanism = _mechanism()
    result = actor_cause(action, mechanism)
    assert result.status == "supported"
    assert result.is_causal is True
    assert result.actor_entity_id == "ent_actor"
    assert result.actor_attribution is action.actor_attribution
    assert result.mechanism == mechanism


def test_mechanism_for_another_actor_or_track_is_rejected() -> None:
    action = _attributed_action()
    with pytest.raises(ValueError, match="mechanism subject"):
        actor_cause(action, _mechanism(actor="ent_other"))
    with pytest.raises(ValueError, match="mechanism subject"):
        actor_cause(action, _mechanism(track="trk_other"))
