"""045 T040: Three-arm ablation harness integration test (`baseline_no_rails` vs `wing_b_rails_only` vs `wing_ab_full`, FR-015)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
from panoptes.agent.harness.runtime import WING_A_TOOLS, resolve_ablation_arm
from panoptes.agent.harness.specs import ROLE_TOOLS
from panoptes.agent.tools import detect as detect_tool
from panoptes.agent.tools.interaction import interact_attribute
from panoptes.agent.tools.refer import refer_window
from panoptes.agent.tools.reid import reid_compare
from panoptes.providers.open_referring import OpenReferringProvider
from panoptes.providers.open_reid import OpenReIDProvider

pytestmark = pytest.mark.integration


def _run_ablation_arm(arm: str) -> dict:
    resolved_arm = resolve_ablation_arm(arm)
    assistant_tools = [
        name
        for name in ROLE_TOOLS["assistant"]
        if not (resolved_arm in {"baseline_no_rails", "wing_b_rails_only"} and name in WING_A_TOOLS)
    ]
    emitter = RailTraceEmitter()
    has_wing_a = "refer_window" in assistant_tools and "reid_compare" in assistant_tools
    has_rails = resolved_arm in {"wing_b_rails_only", "wing_ab_full"}

    if has_wing_a:
        ref_provider = OpenReferringProvider(
            backend_fn=lambda req: [
                {
                    "candidate_id": "refc_001",
                    "track_id": "trk_vest_w1",
                    "t_s": 4.0,
                    "bbox_pixel_xywh": [100.0, 80.0, 60.0, 140.0],
                    "bbox_norm_xyxy": [0.1, 0.1, 0.2, 0.4],
                    "confidence": 0.91,
                    "matched_phrase": req["text_query"],
                }
            ]
        )
        ref_out = refer_window(
            [(4.0, "f1"), (5.0, "f2")],
            query="穿黄色反光背心推手推车的人",
            source_id="v_1",
            provider=ref_provider,
        )
        reid_provider = OpenReIDProvider(embed_fn=lambda _x: [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        reid_out = reid_compare(
            [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            [0.6, 0.8, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            subject_track_id="trk_vest_w1",
            object_track_id="trk_vest_w2",
            subject_source_id="v_1",
            object_source_id="v_1",
            subject_window={"t_start": 0.0, "t_end": 8.0},
            object_window={"t_start": 20.0, "t_end": 28.0},
            provider=reid_provider,
        )
    else:
        ref_out = detect_tool.summarize_detections(
            [{"t": 4.0, "label": "person", "bbox": [100.0, 80.0, 60.0, 140.0], "confidence": 0.8}],
            [{"track_id": "trk_1", "class_name": "person"}],
            target="穿黄色反光背心推手推车的人",
        )
        reid_out = {"available": False, "relation_type": None}

    if has_rails:
        ws = SimpleNamespace(
            revision=1,
            question_graph=SimpleNamespace(questions=[]),
            hypothesis_set=SimpleNamespace(hypotheses=[]),
            coverage_cube={"partitions": {"sampled": [], "inspected": [], "failed": []}},
        )
        planning = TaskPlanningRail(working_set_provider=lambda: ws, trace_emitter=emitter, lang="zh")
        planning.build_hint_packet()

    tracks = [
        {"track_id": "trk_a", "boxes": [{"t": 5.0, "bbox_xywh": [50.0, 50.0, 40.0, 80.0]}]},
        {"track_id": "trk_b", "boxes": [{"t": 5.0, "bbox_xywh": [70.0, 60.0, 40.0, 80.0]}]},
    ]
    int_out = interact_attribute(
        tracks,
        subject_track_id="trk_a",
        object_track_id="trk_b",
        predicate="contact",
    )

    return {
        "arm": resolved_arm,
        "wing_a_enabled": has_wing_a,
        "rails_enabled": has_rails,
        "open_referring_resolved": bool(ref_out.get("open_referring_resolved")),
        "reid_candidate_linked": bool(reid_out.get("available")) and reid_out.get("relation_type") == "appearance_candidate",
        "rail_event_count": len(emitter.events),
        "false_positive_2d_contact": bool(int_out.get("physical_contact_confirmed")),
    }


def test_045_three_arm_ablation_comparison() -> None:
    """FR-015: Compare `baseline_no_rails`, `wing_b_rails_only`, and `wing_ab_full`."""
    arm_baseline = _run_ablation_arm("baseline_no_rails")
    arm_wing_b = _run_ablation_arm("wing_b_rails_only")
    arm_full = _run_ablation_arm("wing_ab_full")

    assert arm_baseline["wing_a_enabled"] is False
    assert arm_baseline["rails_enabled"] is False
    assert arm_baseline["open_referring_resolved"] is False
    assert arm_baseline["reid_candidate_linked"] is False
    assert arm_baseline["rail_event_count"] == 0
    assert arm_baseline["false_positive_2d_contact"] is False

    assert arm_wing_b["wing_a_enabled"] is False
    assert arm_wing_b["rails_enabled"] is True
    assert arm_wing_b["open_referring_resolved"] is False
    assert arm_wing_b["rail_event_count"] == 1
    assert arm_wing_b["false_positive_2d_contact"] is False

    assert arm_full["wing_a_enabled"] is True
    assert arm_full["rails_enabled"] is True
    assert arm_full["open_referring_resolved"] is True
    assert arm_full["reid_candidate_linked"] is True
    assert arm_full["rail_event_count"] == 1
    assert arm_full["false_positive_2d_contact"] is False
