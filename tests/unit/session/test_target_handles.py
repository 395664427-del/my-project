"""046 US3 (T018): Lightweight target handle resolution, cross-source guard & xywh/xyxy expansion."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
import asyncio
import json

import cv2
import numpy as np
import pytest

from panoptes.agent import agent_runtime
from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
)
from panoptes.agent.session.handles import HandleResolutionError, resolve_target_handle
from panoptes.agent.session.state import (
    CountSemantics,
    Entity,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    Tracklet,
    TrackletPoint,
    WorkingSet,
)


def _ws_with_handles() -> WorkingSet:
    now = datetime.now(UTC)
    node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text={"zh": "查看目标", "en": "Inspect target"},
        requirement="required",
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description={"zh": "证据", "en": "Evidence"},
                evidence_policy_ref="043.claim-policy@1",
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=("scene_attribute",),
            observation_kinds=("visual",),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(code="test", text={"zh": "测试", "en": "test"}),
            min_independent_sources=1,
        ),
        status="investigating",
    )
    trk_px = Tracklet(
        tracklet_id="trk_px",
        entity_id="ent_px",
        video_id="vid_1",
        points=(
            TrackletPoint(t=1.0, bbox=(20.0, 30.0, 80.0, 110.0), coordinate_space="pixel_xyxy"),
            TrackletPoint(t=3.0, bbox=(40.0, 35.0, 100.0, 115.0), coordinate_space="pixel_xyxy"),
        ),
        observation_ids=("obs_1",),
        status="active",
    )
    trk_norm = Tracklet(
        tracklet_id="trk_norm",
        entity_id=None,
        video_id="vid_1",
        points=(
            TrackletPoint(t=2.0, bbox=(0.25, 0.5, 0.75, 1.0), coordinate_space="normalized_xyxy"),
        ),
        observation_ids=("obs_2",),
        status="active",
    )
    ent_px = Entity(
        entity_id="ent_px",
        video_id="vid_1",
        cls="person",
        anonymous_label={"zh": "对象A", "en": "Entity A"},
        first_t=1.0,
        last_t=3.0,
        tracklet_ids=("trk_px",),
        continuity="continuous",
        evidence_ids=("obs_1",),
    )
    return WorkingSet(
        working_set_id="wrk_h1",
        investigation_id="inv_h1",
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(trace_id="trc_h", run_id="run_h", last_event_id="evt_h1", last_seq=1),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_h", revision=1),
        question_graph=QuestionGraph(
            question_graph_id="qg_h",
            investigation_id="inv_h1",
            revision=1,
            as_of=now,
            root_question_ids=("q_turn_1",),
            questions=(node,),
            status="open",
        ),
        entity_graph=EntityGraph(
            entity_graph_id="eg_h",
            investigation_id="inv_h1",
            revision=1,
            as_of=now,
            status="active",
            entities=(ent_px,),
            tracklets=(trk_px, trk_norm),
            count_semantics=CountSemantics(
                detection_count=3,
                unique_tracklet_count=2,
                candidate_entity_count=2,
                dedupe_policy="p",
                fragmentation_policy="f",
            ),
        ),
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_h",
            investigation_id="inv_h1",
            revision=1,
            as_of=now,
            status="open",
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_h", revision=1),
        coverage_cube={"coverage_cube_id": "cc_h", "investigation_id": "inv_h1", "revision": 1},
        budget_ledger={"revision": 1, "status": "active", "stopped_by_budget": False},
        delivery_state={
            "delivery_state_id": "ds_h",
            "investigation_id": "inv_h1",
            "revision": 1,
            "as_of": now,
            "contract_revision": 1,
            "items": [],
            "status": "pending",
        },
        source_joint_state={},
        fingerprints=(
            Fingerprint(
                source_id="vid_1",
                content_hash="a" * 64,
                timebase_version="v1",
                index_version="idx",
                criteria_version="crit",
                model_profile_id="prof",
                tool_versions={"scan": "1.0"},
                prompt_version="p1",
            ),
        ),
        status="current",
    )


def test_resolve_target_handle_supports_tracklet_entity_source_guard_and_xyxy_expansion() -> None:
    ws = _ws_with_handles()

    # Resolve by tracklet_id at t_s=1.1 -> picks t=1.0 point!
    r1 = resolve_target_handle(ws, "trk_px", expected_source_id="vid_1", t_s=1.1)
    assert r1["bbox_xyxy"] == [20.0, 30.0, 80.0, 110.0]
    assert r1["bbox_xywh"] == [20.0, 30.0, 60.0, 80.0]
    assert r1["tracklet_id"] == "trk_px"
    assert r1["source_id"] == "vid_1"

    # Resolve by entity_id -> picks linked tracklet's latest point (t=3.0).
    r2 = resolve_target_handle(ws, "ent_px", expected_source_id="vid_1")
    assert r2["t_s"] == 3.0
    assert r2["bbox_xyxy"] == [40.0, 35.0, 100.0, 115.0]
    assert r2["tracklet_id"] == "trk_px"

    # Normalized handle expands cleanly when frame_width & frame_height provided.
    r_norm = resolve_target_handle(
        ws, "trk_norm", expected_source_id="vid_1", frame_width=200, frame_height=100,
    )
    assert r_norm["bbox_xyxy"] == [50.0, 50.0, 150.0, 100.0]
    assert r_norm["bbox_xywh"] == [50.0, 50.0, 100.0, 50.0]
    assert r_norm["coordinate_space"] == "pixel_xyxy"

    # Cross-source mismatch must fail explicitly.
    with pytest.raises(HandleResolutionError, match="handle_source_mismatch"):
        resolve_target_handle(ws, "trk_px", expected_source_id="vid_other")

    # Unknown handle must fail explicitly naming valid IDs.
    with pytest.raises(HandleResolutionError, match="unknown_target_handle") as exc_info:
        resolve_target_handle(ws, "trk_missing")
    assert "trk_px" in str(exc_info.value)


def test_runtime_tools_expand_target_handle_into_zoom_and_mask_and_reject_bad_handle(
    tmp_path: Path, monkeypatch,
) -> None:
    path = tmp_path / "sample.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10.0, (320, 180))
    for _ in range(40):
        img = np.full((180, 320, 3), 30, dtype=np.uint8)
        img[35:115, 40:100] = (50, 210, 60)
        writer.write(img)
    writer.release()

    video = {"id": "vid_1", "rel_path": path.name, "duration_s": 4.0, "width": 320, "height": 180}
    monkeypatch.setattr(agent_runtime.repo, "get_video", lambda *a, **k: dict(video))
    from panoptes.agent import scene_guard

    monkeypatch.setattr(scene_guard, "cached", lambda *a, **k: {"domain": "road_traffic"})

    ws = _ws_with_handles()
    settings = SimpleNamespace(var_dir=str(tmp_path), agent_timeout_s=30, retrieval_enabled=True)
    scope = agent_runtime._Scope(
        db=object(),
        settings=settings,
        tenant_id="t1",
        user_id="u1",
        lang="zh",
        context={"video_ids": ["vid_1"]},
        conversation_id="conv_handles",
        session_context=lambda: {"working_set": ws, "observation_ids": [], "investigation_id": ws.investigation_id},
    )
    resolved = SimpleNamespace(
        api_key="test-key",
        base_url="http://127.0.0.1:9/v1",
        source="",
        fast_model="vision-model",
        strong_model="vision-model",
        vision=True,
    )
    captured_zoom_rois: list = []
    from panoptes.agent import eyes_tools

    orig_inspect = eyes_tools.inspect_window

    def _spy_inspect(*args, **kwargs):
        captured_zoom_rois.append(kwargs.get("roi"))
        return {"error": "tool_unavailable", "reason_code": "tool_unavailable"}, SimpleNamespace(ok=False, timestamps=[])

    monkeypatch.setattr(eyes_tools, "inspect_window", _spy_inspect)
    tools = agent_runtime._make_tools(scope, "run_handles", resolved=resolved, model="vision-model")

    # Zoom by target_handle without passing explicit roi expands trk_px bbox cleanly.
    asyncio.run(
        tools["inspect_video_window"].invoke({
            "tool": "zoom", "start_s": 2.5, "end_s": 3.5, "target_handle": "trk_px",
        }),
    )
    assert captured_zoom_rois
    assert captured_zoom_rois[0]["bbox"] == [40.0, 35.0, 100.0, 115.0]

    # Invalid handle fails explicitly with unknown_target_handle.
    bad_zoom = json.loads(asyncio.run(
        tools["inspect_video_window"].invoke({
            "tool": "zoom", "start_s": 0.0, "end_s": 2.0, "target_handle": "trk_nonexistent",
        }),
    ))
    assert bad_zoom["error"] == "unknown_target_handle"
    monkeypatch.setattr(eyes_tools, "inspect_window", orig_inspect)
