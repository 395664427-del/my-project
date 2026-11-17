"""045 T010: Unit tests for `refer_window` / `refer_object` open referring grounding and capability gap."""
from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from panoptes.agent.tools.refer import refer_object, refer_window
from panoptes.providers.open_referring import OpenReferringProvider

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-a-primitives.schema.json"


def _validate(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/ReferringTargetResult",
    }
    core_keys = set(schema["$defs"]["ReferringTargetResult"]["properties"].keys())
    cand_keys = set(schema["$defs"]["ReferringCandidate"]["properties"].keys())
    filtered = {k: v for k, v in payload.items() if k in core_keys}
    filtered["candidates"] = [
        {ck: cv for ck, cv in c.items() if ck in cand_keys}
        for c in payload.get("candidates", ())
    ]
    Draft202012Validator(sub).validate(filtered)


def test_refer_window_grounds_open_expression_and_enforces_entity_boundary() -> None:
    """FR-001 / SC-001: Open referring grounds natural-language expressions with open_referring_resolved=True
    and identity_claim_prohibited=True.
    """
    provider = OpenReferringProvider(
        backend_fn=lambda req: [
            {
                "candidate_id": f"refc_{idx:03d}",
                "track_id": "trk_yellow_vest_1",
                "t_s": float(t),
                "source_frame_ref": {"source_id": "v_station", "presentation_index": idx},
                "bbox_pixel_xywh": [120.0, 80.0, 64.0, 140.0],
                "bbox_norm_xyxy": [0.1, 0.1, 0.2, 0.4],
                "confidence": 0.89,
                "matched_phrase": req["text_query"],
            }
            for idx, (t, _f) in enumerate(req["frames"])
        ],
    )
    res = refer_window(
        [(10.0, "f1"), (11.0, "f2"), (12.0, "f3")],
        query="穿反光背心推小推车的人",
        source_id="v_station",
        provider=provider,
    )
    _validate(res)
    assert res["available"] is True
    assert res["status"] == "matched"
    assert res["open_referring_resolved"] is True
    assert res["detection_count"] == 3
    assert res["unique_track_count"] == 1
    assert res["candidate_entity_count"] == 1
    assert res["entity_count"] is None
    for cand in res["candidates"]:
        assert cand["open_referring_resolved"] is True
        assert cand["identity_claim_prohibited"] is True


def test_refer_object_unavailable_provider_emits_explicit_capability_gap() -> None:
    """FR-005 / SC-001: When OpenReferringProvider is unavailable, returns referring_expression_unavailable
    and never guesses a closed-class COCO label.
    """
    provider = OpenReferringProvider(backend_fn=None)
    res = refer_object(
        [(2.0, "f1")],
        query="掉在铁轨旁边的黑色双肩包",
        source_id="v_rail",
        provider=provider,
    )
    _validate(res)
    assert res["available"] is False
    assert res["status"] == "capability_gap"
    assert res["error"] == "referring_expression_unavailable"
    assert res["capability_gap"]["code"] == "referring_expression_unavailable"
    assert res["candidates"] == []
    assert res["detection_count"] is None
    assert res["entity_count"] is None
