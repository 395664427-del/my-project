"""T055：时间线/台账契约——枚举/字段与代码一致，且文件自哈希可校验。"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path

from panoptes.agent.loop import ledger as lg
from panoptes.agent.loop import timeline as tl

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / "specs" / "033-agent-capability-system" / "contracts" / "timeline-ledger.json"


def _load() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def test_contract_hash_matches_payload() -> None:
    doc = _load()
    canonical = json.dumps(doc["payload"], sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"))
    assert hashlib.sha256(canonical.encode("utf-8")).hexdigest() == doc["sha256"]


def test_enums_match_code() -> None:
    enums = _load()["payload"]["enums"]
    assert tuple(enums["timeline_states"]) == tl.TIMELINE_STATES
    assert tuple(enums["sources"]) == tl.SOURCES
    assert tuple(enums["measurement_validities"]) == lg.MEASUREMENT_VALIDITIES
    assert tuple(enums["holder_kinds"]) == lg.HOLDER_KINDS
    assert set(enums["inferred_only_states"]) == set(tl.INFERRED_ONLY)


def test_object_fields_match_dataclasses() -> None:
    objects = _load()["payload"]["objects"]
    expected = {
        "Transition": [f.name for f in dataclasses.fields(tl.Transition)],
        "MergeRecord": [f.name for f in dataclasses.fields(tl.MergeRecord)],
        "Measurement": [f.name for f in dataclasses.fields(lg.Measurement)],
        "Holding": [f.name for f in dataclasses.fields(lg.Holding)],
        "Handover": [f.name for f in dataclasses.fields(lg.Handover)],
        "Instance": [f.name for f in dataclasses.fields(lg.Instance)],
    }
    for name, fields in expected.items():
        assert objects[name]["fields"] == fields, name


def test_constraints_match_code() -> None:
    constraints = _load()["payload"]["constraints"]
    assert constraints["count_requires_measurement"] is True
    assert constraints["duration_uncertainty_s"] == lg.DURATION_UNCERTAINTY_S
    assert set(constraints["inferred_required_for"]) == set(tl.INFERRED_ONLY)
