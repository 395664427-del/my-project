"""Versioned timeline extensions preserve the legacy six-state contract."""
from __future__ import annotations

import pytest

from panoptes.agent.loop.timeline import (
    TIMELINE_STATES,
    EntityTimeline,
    IdSwitchError,
    TimelineError,
)


def _timeline(entity: str = "ent_a", start: float = 0.0, track: str = "trk_a") -> EntityTimeline:
    timeline = EntityTimeline(entity, track_ids=(track,))
    timeline.add("appearing", t=start, confidence=0.9, evidence=("obs_appear",), track_id=track)
    timeline.add("visible", t=start + 1.0, confidence=0.9, evidence=("obs_visible",))
    return timeline


def test_legacy_six_state_shape_remains_compatible() -> None:
    timeline = _timeline()
    assert TIMELINE_STATES == (
        "appearing", "visible", "occluded", "offscreen", "reappeared", "lost",
    )
    assert set(timeline.to_dict()) == {
        "entity_id", "track_ids", "current_state", "confidence", "span", "transitions", "merges",
    }
    assert set(timeline.to_dict()["transitions"][0]) == {
        "state", "t", "evidence", "confidence", "base_confidence", "source",
        "cross_shot", "note_zh", "note_en",
    }


def test_add_assigns_monotonic_ordinal_revision_and_versioned_projection() -> None:
    timeline = _timeline()
    timeline.add("occluded", t=2.0, confidence=0.8, evidence=("obs_occluded",), source="inferred")
    assert timeline.revision == 3
    assert [item.ordinal for item in timeline.transitions] == [1, 2, 3]
    assert [item.revision for item in timeline.transitions] == [1, 2, 3]
    assert timeline.ordinal_map() == [
        {"ordinal": 1, "state": "appearing", "t": 0.0, "revision": 1},
        {"ordinal": 2, "state": "visible", "t": 1.0, "revision": 2},
        {"ordinal": 3, "state": "occluded", "t": 2.0, "revision": 3},
    ]
    versioned = timeline.to_versioned_dict()
    assert versioned["revision"] == 3
    assert versioned["ordinal_map"] == timeline.ordinal_map()
    assert versioned["transitions"][2]["ordinal"] == 3
    assert versioned["transitions"][2]["revision"] == 3


def test_merge_is_one_revision_and_reassigns_continuation_ordinals() -> None:
    left = _timeline()
    right = _timeline(start=5.0, track="trk_b")
    left.merge(right, rule="explicit continuity review", merge_score=0.7, evidence=("obs_bridge",))
    assert left.revision == 3
    assert [item.ordinal for item in left.transitions] == [1, 2, 3, 4]
    assert [item.revision for item in left.transitions] == [1, 2, 3, 3]
    assert [item.state for item in left.transitions] == [
        "appearing", "visible", "reappeared", "visible",
    ]
    assert left.to_dict()["transitions"][2].get("ordinal") is None  # legacy projection unchanged


def test_id_switch_merge_is_rejected_before_mutation() -> None:
    left = _timeline()
    right = _timeline(start=5.0, track="trk_after_switch")
    before = left.to_versioned_dict()
    with pytest.raises(IdSwitchError, match="ID switch"):
        left.merge(
            right,
            rule="tracker switched identity",
            merge_score=0.9,
            evidence=("obs_switch",),
            id_switch=True,
        )
    assert left.to_versioned_dict() == before


def test_unknown_and_inferred_states_cannot_emit_strong_negative() -> None:
    timeline = _timeline()
    unknown = timeline.state_at(0.5)  # no continuous-coverage declaration
    assert unknown.status == "unknown"
    assert unknown.state is None
    assert unknown.strong_negative is False
    with pytest.raises(TimelineError, match="unknown|Unknown"):
        unknown.as_strong_negative()

    timeline.add("lost", t=2.0, confidence=0.8, evidence=("obs_lost",), source="inferred")
    inferred = timeline.state_at(2.0)
    assert inferred.status == "known"
    assert inferred.source == "inferred"
    with pytest.raises(TimelineError, match="strong negative"):
        inferred.as_strong_negative()


def test_directly_observed_lost_can_support_only_a_scoped_visibility_negative() -> None:
    timeline = _timeline()
    timeline.add("lost", t=2.0, confidence=0.9, evidence=("obs_visible_loss",))
    fact = timeline.state_at(2.0)
    negative = fact.as_strong_negative()
    assert negative["claim"] == "not_observed_visible"
    assert negative["evidence"] == ["obs_visible_loss"]
    assert negative["ordinal"] == 3
    assert negative["revision"] == 3
    assert "not evidence of absence" in negative["note_en"]
