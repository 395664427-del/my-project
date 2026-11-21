"""051 follow-up: content-review evidence reads survive int ``frames`` counts.

Real tool results carry ``frames`` as a decoded-frame COUNT (int).  The review
resolver used to iterate it (``for item in (extra.get("frames") or ())``), raising
TypeError that ``build_content_review_input`` swallowed into ``evidence_not_found``
→ ``input_complete=False`` → every claim unreviewed → ``body_claim_missing``.
These tests pin the type-robust read contract (counts are not frame payloads).
"""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from panoptes.agent.session.graph_builder import (
    _TurnScopedEvidenceResolver,
    observation_from_envelope,
)
from panoptes.evidence.graph import EvidenceGraph

pytestmark = pytest.mark.unit

TENANT = "tenant_demo"
USER = "user_demo"
INV = "inv_demo_review_read"
OBS_ID = "obs_review_read_001"
HASH = "a" * 64


def _envelope() -> dict:
    return {
        "evidence": {"kind": "observation", "id": OBS_ID, "content_hash": f"sha256:{HASH}"},
        "observation_type": "visual",
        "source_id": "v_demo",
        "content_hash": f"sha256:{HASH}",
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {
            "observation_id": OBS_ID,
            "window": {"t_start": 0.0, "t_end": 60.0,
                       "timebase_id": "tb_demo", "timebase_version": "decoded-v1"},
            "timestamps": [{"t": float(i), "frame_no": i, "observation_id": OBS_ID}
                           for i in range(4)],
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
            "method": {"capability_id": "inspect_video_window", "capability_version": "1.0.0",
                       "provider_id": "builtin.test", "provider_version": "1.0.0",
                       "parameters_hash": "demo_params_hash_001"},
            "observation": "窗口内多人候车，门态开启。",
        },
        "artifact_refs": [{"artifact_id": "art_demo_001", "kind": "frame_jpeg", "sha256": HASH}],
    }


def _resolver(raw_payloads: dict) -> _TurnScopedEvidenceResolver:
    obs = observation_from_envelope(
        _envelope(), investigation_id=INV, tenant_id=TENANT, user_id=USER)
    assert obs is not None
    graph = EvidenceGraph(
        evidence_graph_id=f"evg_{INV.removeprefix('inv_')}",
        investigation_id=INV, tenant_id=TENANT, user_id=USER,
        revision=1, as_of=datetime.now(UTC), status="building",
        policy_version="test",
    )
    graph.add_observation(obs)
    return _TurnScopedEvidenceResolver(
        tenant_id=TENANT, user_id=USER, graph=graph, raw_payloads=raw_payloads)


def test_frames_int_count_does_not_crash_and_read_succeeds() -> None:
    resolver = _resolver({OBS_ID: {
        "tool": "inspect_video_window", "frames": 16,
        "observation": "窗口内多人候车，门态开启。",
    }})
    record = resolver.read_evidence(tenant_id=TENANT, user_id=USER, evidence_id=OBS_ID)
    assert record is not None
    assert record["evidence_id"] == OBS_ID
    assert record["content"]["observation"] == "窗口内多人候车，门态开启。"
    # An int count is not a frame payload: never echoed as frames.
    assert "frames" not in record["content"]


def test_frames_list_still_carries_frame_payloads() -> None:
    frames = ["data:image/jpeg;base64,AAAA", "data:image/jpeg;base64,BBBB"]
    resolver = _resolver({OBS_ID: {"tool": "inspect_video_window", "frames": frames}})
    record = resolver.read_evidence(tenant_id=TENANT, user_id=USER, evidence_id=OBS_ID)
    assert record is not None
    assert record["content"]["frames"] == frames


def test_source_frames_int_count_does_not_crash() -> None:
    resolver = _resolver({OBS_ID: {
        "tool": "inspect_video_window", "source_frames": 12, "text": "工具证据摘要",
    }})
    record = resolver.read_evidence(tenant_id=TENANT, user_id=USER, evidence_id=OBS_ID)
    assert record is not None
    assert record["content"]["text"] == "工具证据摘要"
    assert "source_frames" not in record["content"]


def test_owner_scoping_unchanged() -> None:
    resolver = _resolver({OBS_ID: {"frames": 16, "observation": "x"}})
    assert resolver.read_evidence(tenant_id=TENANT, user_id="other", evidence_id=OBS_ID) is None
    assert resolver.read_evidence(tenant_id="other", user_id=USER, evidence_id=OBS_ID) is None
