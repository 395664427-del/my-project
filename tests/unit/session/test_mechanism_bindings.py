"""043 T068: mechanism promotion needs typed bindings, never global measurements."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.agent.reasoning import link
from panoptes.evidence.graph import EvidenceError, Measurement, Observation, Relation
from unit.session.test_evidence_graph import (
    empty_graph,
    graph_with_measurement,
    measurement_dict,
    mechanism_dict,
    observation_dict,
)


def test_mechanism_missing_any_required_binding_fails_closed() -> None:
    mutations = []
    for field, value in (
        ("subject", None),
        ("object", None),
        ("predicate", "related_to"),
        ("mechanism_evidence_ids", []),
        ("alternative_search", None),
    ):
        raw = mechanism_dict()
        raw[field] = value
        mutations.append(raw)
    raw = mechanism_dict()
    raw["time_order"]["order"] = "unknown"
    mutations.append(raw)

    for raw in mutations:
        with pytest.raises(ValidationError):
            Relation.model_validate(raw)


def test_unrelated_measurement_cannot_bind_subject_object_or_window() -> None:
    relation = Relation.model_validate(mechanism_dict())
    graph = graph_with_measurement()
    graph.add_measurement(Measurement.model_validate(
        measurement_dict("mea_other", entity_id="ent_other", tracklet_id="trk_other")
    ))
    with pytest.raises(EvidenceError, match="mechanism_evidence_target_mismatch"):
        graph.add_relation(relation.model_copy(update={"mechanism_evidence_ids": ["mea_other"]}))

    no_measurement = empty_graph()
    no_measurement.add_observation(Observation.model_validate(observation_dict()))
    with pytest.raises(EvidenceError, match="unknown_evidence_id"):
        no_measurement.add_relation(relation)


def test_legacy_link_is_offline_temporal_replay_without_global_measurement_backfill() -> None:
    raw_nodes = [
        {"t_s": 1.0, "label_zh": "主体运动", "label_en": "subject moves", "kind": "observed", "evidence_ids": ["obs_a"]},
        {"t_s": 2.0, "label_zh": "客体运动", "label_en": "object moves", "kind": "observed", "evidence_ids": ["obs_b"]},
    ]
    for chain in (
        link.build_chain(raw_nodes, measurement_available=True),
        link.build_chain(raw_nodes, measurement_available=False, corroboration_groups={"obs_a": "one", "obs_b": "two"}),
    ):
        assert link.OFFLINE_REPLAY_ONLY is True
        assert chain.mechanism_observed is False
        assert [edge.relation for edge in chain.edges] == ["before"]
        assert not any(edge.relation == "triggers" for edge in chain.edges)
