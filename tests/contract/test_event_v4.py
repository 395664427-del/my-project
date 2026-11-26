"""011 契约：Event v3 ↔ v4 兼容（data-model §10 / contracts/event-v4.md）。"""

from __future__ import annotations

import pytest

from fixtures.agent import event
from panoptes.models.event import Event
from panoptes.models.event_v4 import EventV4Error, to_v3, to_v4

pytestmark = pytest.mark.contract


def test_v3_to_v4_builds_observations_and_claim() -> None:
    v4 = to_v4(event(state="confirmed"), tenant_id="t1", user_id="u1")
    assert v4["schema_version"] == "4.0"
    assert v4["event_type_id"] == "collision"
    assert v4["primitive"] == "contact"
    assert v4["state"] == "confirmed"
    # 2 frames + 1 measurement + 1 model quote
    assert len(v4["observations"]) == 4
    assert len(v4["claim"]["evidence_ids"]) == 4
    assert v4["claim"]["state"] == "confirmed"
    assert v4["name"]["zh"] and v4["name"]["en"]


def test_v4_to_v3_roundtrip_keeps_core_fields() -> None:
    original = event(state="confirmed")
    v4 = to_v4(original, tenant_id="t1", user_id="u1")
    back = to_v3(v4)
    assert isinstance(back, Event)
    assert back.event_id == original.event_id
    assert back.type.value == original.type.value
    assert back.name_zh == original.name_zh
    assert back.evidence.frames
    assert back.evidence.measurement is not None


def test_v4_custom_event_cannot_be_forced_to_v3() -> None:
    v4 = {
        "schema_version": "4.0", "event_id": "ev_water", "video_id": "v1",
        "pack_id": "water_level", "event_type_id": "water_level_exceeded",
        "primitive": "threshold_cross", "state": "suspected",
        "name": {"zh": "水位超限", "en": "Water level exceeded"},
        "time": {"start_s": 0, "end_s": 2, "timezone": "UTC", "alignment": "unknown"},
        "observations": [], "measurements": [], "claim": {"state": "suspected"},
    }
    with pytest.raises(EventV4Error) as exc:
        to_v3(v4)
    assert exc.value.code == "not_v3_compatible"


def test_confirmed_without_two_observations_downgrades_to_suspected() -> None:
    raw = event(state="confirmed").model_dump(mode="json")
    raw["evidence"]["frames"] = ["frames/only.jpg"]
    raw["evidence"]["model_quotes"] = []
    raw["evidence"]["measurement"] = None
    v4 = to_v4(raw, tenant_id="t1", user_id="u1")
    assert len(v4["observations"]) == 1
    assert v4["claim"]["state"] == "suspected"
