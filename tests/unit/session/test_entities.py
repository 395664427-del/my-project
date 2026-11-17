"""Object-level entity tools: candidate continuity is not unique identity.

Synthetic records exercise bookkeeping only; they do not establish ReID quality.
"""
from __future__ import annotations

import pytest

from panoptes.agent.session.entity_tools import (
    CrossTrackMergeError,
    EntityRegistry,
    IdSwitchMergeError,
)


def _registry(*tracklet_ids: str) -> EntityRegistry:
    registry = EntityRegistry()
    for tracklet_id in tracklet_ids:
        registry.register_tracklet(tracklet_id, evidence_ids=(f"obs_{tracklet_id}",))
    return registry


def test_duplicate_detections_are_not_duplicate_objects() -> None:
    registry = _registry("trk_a")
    for index in range(3):
        registry.register_detection(
            detection_id=f"det_{index}",
            tracklet_id="trk_a",
            evidence_id=f"obs_det_{index}",
            t=float(index),
        )

    counts = registry.counts()
    assert counts.detection_count == 3
    assert counts.unique_tracklet_count == 1
    assert counts.candidate_entity_count == 1
    assert counts.unique_entity_count is None

    entity = registry.confirm_unique(
        "trk_a", entity_id="ent_a", evidence_ids=("obs_manual_dedupe",),
    )
    assert entity.entity_id == "ent_a"
    assert entity.tracklet_ids == ("trk_a",)
    assert registry.counts().unique_entity_count == 1
    assert registry.counts().candidate_entity_count == 1  # raw candidate channel remains separate


def test_exact_duplicate_ingest_is_idempotent_but_conflict_is_rejected() -> None:
    registry = _registry("trk_a")
    registry.register_detection("det_0", tracklet_id="trk_a", evidence_id="obs_0", t=0.0)
    registry.register_detection("det_0", tracklet_id="trk_a", evidence_id="obs_0", t=0.0)
    assert registry.counts().detection_count == 1
    with pytest.raises(ValueError, match="conflicting duplicate detection"):
        registry.register_detection("det_0", tracklet_id="trk_a", evidence_id="obs_other", t=0.0)


def test_cross_track_reid_stays_a_candidate_and_cannot_merge() -> None:
    registry = _registry("trk_a", "trk_b")
    candidate = registry.propose_continuity(
        "trk_a", "trk_b", method="reid", evidence_ids=("obs_reid",), score=0.91,
    )
    assert candidate.status == "candidate"
    assert candidate.method == "reid"
    assert registry.counts().candidate_entity_count == 2
    assert registry.counts().unique_entity_count is None
    before = registry.revision
    with pytest.raises(CrossTrackMergeError):
        registry.merge_tracklets("trk_a", "trk_b", evidence_ids=("obs_reid",))
    assert registry.revision == before


def test_id_switch_refuses_merge_without_changing_registry() -> None:
    registry = _registry("trk_before", "trk_after")
    before = registry.to_dict()
    with pytest.raises(IdSwitchMergeError, match="ID switch"):
        registry.merge_tracklets(
            "trk_before", "trk_after", evidence_ids=("obs_switch",), id_switch=True,
        )
    assert registry.to_dict() == before


def test_id_switch_track_cannot_be_promoted_to_unique_entity() -> None:
    registry = EntityRegistry()
    registry.register_tracklet(
        "trk_switch", evidence_ids=("obs_track",), status="id_switch",
    )
    with pytest.raises(IdSwitchMergeError):
        registry.confirm_unique(
            "trk_switch", entity_id="ent_switch", evidence_ids=("obs_dedupe",),
        )
    assert registry.counts().unique_entity_count is None


def test_unique_entity_requires_explicit_dedupe_evidence() -> None:
    registry = _registry("trk_a")
    with pytest.raises(ValueError, match="evidence"):
        registry.confirm_unique("trk_a", entity_id="ent_a", evidence_ids=())
    assert registry.counts().unique_entity_count is None
