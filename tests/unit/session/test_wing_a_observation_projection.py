"""045 T007: Unit tests for Wing A perception EvidenceGraph Observation/Relation/Measurement projection."""
from __future__ import annotations

from datetime import UTC, datetime

from panoptes.agent.tools.interaction import interact_attribute, project_interaction_evidence
from panoptes.agent.tools.mask import project_mask_evidence, segment_mask
from panoptes.agent.tools.refer import project_referring_observation, refer_window
from panoptes.agent.tools.reid import project_reid_evidence, reid_compare
from panoptes.evidence.graph import EvidenceGraph
from panoptes.providers.open_mask import OpenMaskProvider
from panoptes.providers.open_referring import OpenReferringProvider
from panoptes.providers.open_reid import OpenReIDProvider


def _make_graph() -> EvidenceGraph:
    return EvidenceGraph(
        evidence_graph_id="evg_wing_a_proj",
        investigation_id="inv_wing_a_proj",
        tenant_id="tenant_a",
        user_id="user_a",
        revision=1,
        as_of=datetime.now(UTC),
        status="active",
        policy_version="session.policy@1",
    )


def test_wing_a_tools_project_valid_evidence_graph_records() -> None:
    """FR-001/002/003/004: All 4 Wing A primitives project valid Observation, Relation, and Measurement nodes."""
    graph = _make_graph()

    # 1. refer_window -> Observation(observation_type="detection")
    ref_provider = OpenReferringProvider(
        backend_fn=lambda req: [
            {
                "candidate_id": "refc_001",
                "track_id": "trk_ref_1",
                "t_s": 1.0,
                "bbox_pixel_xywh": [10.0, 20.0, 40.0, 80.0],
                "bbox_norm_xyxy": [0.05, 0.1, 0.15, 0.3],
                "confidence": 0.85,
                "matched_phrase": req["text_query"],
            }
        ],
    )
    ref_res = refer_window(
        [(1.0, "frame1"), (2.0, "frame2")],
        query="black backpack near pillar",
        source_id="v_1",
        provider=ref_provider,
    )
    ref_obs = project_referring_observation(
        ref_res,
        investigation_id=graph.investigation_id,
        tenant_id=graph.tenant_id,
        user_id=graph.user_id,
        source_id="v_1",
    )
    graph.add_observation(ref_obs)
    assert ref_obs.observation_type == "detection"
    assert ref_obs.validity.state == "valid"

    # 2. reid_compare -> Observation(observation_type="tracking") + Relation(relation_type="appearance_candidate")
    reid_provider = OpenReIDProvider(embed_fn=lambda _item: [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    reid_res = reid_compare(
        [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        subject_track_id="trk_w1_1",
        object_track_id="trk_w2_5",
        subject_source_id="v_1",
        object_source_id="v_1",
        provider=reid_provider,
    )
    reid_obs, reid_rel = project_reid_evidence(
        reid_res,
        investigation_id=graph.investigation_id,
        tenant_id=graph.tenant_id,
        user_id=graph.user_id,
        source_id="v_1",
    )
    graph.add_observation(reid_obs)
    assert reid_rel is not None
    graph.add_relation(reid_rel)
    assert reid_rel.relation_type == "appearance_candidate"

    # 3. interact_attribute -> Observation + Measurement + Relation
    tracks = [
        {"track_id": "trk_a", "boxes": [{"t": 2.0, "bbox_xywh": [10.0, 10.0, 30.0, 30.0]}]},
        {"track_id": "trk_b", "boxes": [{"t": 2.0, "bbox_xywh": [25.0, 10.0, 30.0, 30.0]}]},
    ]
    int_res = interact_attribute(
        tracks,
        subject_track_id="trk_a",
        object_track_id="trk_b",
        predicate="contact",
        window={"t_start": 1.5, "t_end": 2.5},
    )
    int_obs, int_mea, int_rel = project_interaction_evidence(
        int_res,
        investigation_id=graph.investigation_id,
        tenant_id=graph.tenant_id,
        user_id=graph.user_id,
        source_id="v_1",
    )
    graph.add_observation(int_obs)
    graph.add_measurement(int_mea)
    assert int_rel is not None
    graph.add_relation(int_rel)
    assert int_res["physical_contact_confirmed"] is False

    # 4. segment_mask -> Observation + Measurement(quantity="gap", unit="px")
    import cv2
    import numpy as np

    rng = np.random.default_rng(11)
    mask_frame = rng.integers(25, 45, size=(160, 240, 3), dtype=np.uint8)
    cv2.ellipse(mask_frame, (45, 50), (14, 18), 0, 0, 360, (220, 200, 70), -1)
    cv2.ellipse(mask_frame, (125, 50), (14, 18), 0, 0, 360, (60, 120, 230), -1)
    mask_provider = OpenMaskProvider(enabled=True)
    mask_res = segment_mask(
        mask_frame,
        timestamp_s=2.0,
        prompts=[
            {"prompt_id": "p1", "track_id": "trk_a", "value": [20.0, 20.0, 50.0, 60.0]},
            {"prompt_id": "p2", "track_id": "trk_b", "value": [100.0, 20.0, 50.0, 60.0]},
        ],
        provider=mask_provider,
    )
    mask_obs, mask_mea = project_mask_evidence(
        mask_res,
        investigation_id=graph.investigation_id,
        tenant_id=graph.tenant_id,
        user_id=graph.user_id,
        source_id="v_1",
        subject_track_id="trk_a",
        object_track_id="trk_b",
    )
    graph.add_observation(mask_obs)
    graph.add_measurement(mask_mea)
    assert mask_mea.validity == "valid"
    assert mask_mea.values[0].value > 0.0
