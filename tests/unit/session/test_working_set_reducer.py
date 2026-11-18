"""046 US3 (T017): Deterministic WorkingSetReducer & EntityRegistry count separation."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import jsonschema
import pytest

from panoptes.agent.session.contracts import (
    AcceptanceCriterion,
    BudgetUsage,
    ClaimPolicy,
    EvidencePolicy,
    Goal,
    LocalizedText,
    QuestionGraph,
    QuestionNode,
    Reason,
    RequiredEvidence,
    Scope,
    TaskContract,
)
from panoptes.agent.session.reducer import reduce_observations_to_entity_graph
from panoptes.agent.session.runtime import ToolObservationHook
from panoptes.agent.session.state import (
    CountSemantics,
    EntityGraph,
    EvidenceGraphRef,
    Fingerprint,
    HypothesisSet,
    TaskContractRef,
    TraceRef,
    WorkingSet,
)
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.invocation import ExecutionOutcome, PlanRequest, ToolDescriptor, ToolInvocationWrapper
from panoptes.platform.db import Database

REPO = Path(__file__).resolve().parents[3]
REDUCER_SCHEMA = json.loads(
    (REPO / "specs/046-dossier-reducer-closure/contracts/reducer-and-handles.schema.json").read_text(encoding="utf-8"),
)


def _sample_working_set(inv_id: str = "inv_red_046") -> WorkingSet:
    now = datetime.now(UTC)
    node = QuestionNode(
        question_id="q_turn_1",
        parent_id=None,
        text={"zh": "有几个人？", "en": "How many people?"},
        requirement="required",
        acceptance_criteria=(
            AcceptanceCriterion(
                criterion_id="c_1",
                kind="evidence",
                description={"zh": "需要证据", "en": "Need evidence"},
                evidence_policy_ref="043.claim-policy@1",
            ),
        ),
        required_evidence=RequiredEvidence(
            claim_types=("unique_entity_count",),
            observation_kinds=("visual", "tool_output"),
            measurement_requirement="not_applicable",
            measurement_not_applicable_reason=Reason(
                code="test",
                text={"zh": "测试", "en": "test"},
            ),
            min_independent_sources=1,
        ),
        status="investigating",
    )
    qg = QuestionGraph(
        question_graph_id="qg_red_r1",
        investigation_id=inv_id,
        revision=1,
        as_of=now,
        root_question_ids=("q_turn_1",),
        questions=(node,),
        status="open",
    )
    eg = EntityGraph(
        entity_graph_id="eg_red_r1",
        investigation_id=inv_id,
        revision=1,
        as_of=now,
        status="active",
        count_semantics=CountSemantics(
            detection_count=None,
            unique_tracklet_count=None,
            candidate_entity_count=None,
            dedupe_policy="tracklets_not_entities.v1",
            fragmentation_policy="breaks_not_merged.v1",
        ),
    )
    return WorkingSet(
        working_set_id="wrk_red_1",
        investigation_id=inv_id,
        tenant_id="t1",
        user_id="u1",
        revision=1,
        parent_revision=0,
        as_of=now,
        created_at=now,
        trace_cursor=TraceRef.after_planned(
            trace_id="trc_red_1",
            run_id="run_red_1",
            last_event_id="evt_red_1",
            last_seq=1,
        ),
        task_contract_ref=TaskContractRef(task_contract_id="tsc_red_r1", revision=1),
        question_graph=qg,
        entity_graph=eg,
        hypothesis_set=HypothesisSet(
            hypothesis_set_id="hs_red_1",
            investigation_id=inv_id,
            revision=1,
            as_of=now,
            status="open",
        ),
        evidence_graph_ref=EvidenceGraphRef(graph_id="evg_1", revision=1),
        coverage_cube={"coverage_cube_id": "cc_red", "investigation_id": inv_id, "revision": 1},
        budget_ledger={"revision": 1, "status": "active", "stopped_by_budget": False},
        delivery_state={
            "delivery_state_id": "ds_red_1",
            "investigation_id": inv_id,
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
                index_version="idx1",
                criteria_version="crit1",
                model_profile_id="prof1",
                tool_versions={"detect": "1.0"},
                prompt_version="p1",
            ),
        ),
        status="current",
    )


def test_reducer_separates_detections_tracklets_and_unique_entities_and_converts_xywh() -> None:
    ws = _sample_working_set()
    observations = [
        {
            "evidence": {"kind": "observation", "id": "obs_det_1"},
            "observation_type": "detection",
            "source_id": "vid_1",
            "typed_payload": {
                "tracks": [
                    {
                        "track_id": "trk_a",
                        "class_name": "person",
                        "boxes": [
                            {"t": 1.0, "x1": 10.0, "y1": 20.0, "x2": 50.0, "y2": 100.0},
                            {"t": 2.0, "x1": 14.0, "y1": 22.0, "x2": 54.0, "y2": 102.0},
                            {"t": 3.0, "x1": 18.0, "y1": 24.0, "x2": 58.0, "y2": 104.0},
                        ],
                    },
                    {
                        "track_id": "trk_b",
                        "class_name": "person",
                        "boxes": [
                            {"t": 1.0, "x1": 120.0, "y1": 30.0, "x2": 170.0, "y2": 120.0},
                            {"t": 2.0, "x1": 122.0, "y1": 32.0, "x2": 172.0, "y2": 122.0},
                            {"t": 3.0, "x1": 124.0, "y1": 34.0, "x2": 174.0, "y2": 124.0},
                        ],
                    },
                ],
                # No boxless entity must ever be emitted even if raw detections include zero-area/boxless rows.
                "detections": [
                    {"t": 1.0, "label": "person", "bbox": [10.0, 20.0, 40.0, 80.0], "track_id": "trk_a"},
                    {"t": 2.0, "label": "person", "bbox": [14.0, 22.0, 40.0, 80.0], "track_id": "trk_a"},
                    {"t": 3.0, "label": "person", "bbox": [18.0, 24.0, 40.0, 80.0], "track_id": "trk_a"},
                    {"t": 1.0, "label": "person", "bbox": [120.0, 30.0, 50.0, 90.0], "track_id": "trk_b"},
                    {"t": 2.0, "label": "person", "bbox": [122.0, 32.0, 50.0, 90.0], "track_id": "trk_b"},
                    {"t": 3.0, "label": "person", "bbox": [124.0, 34.0, 50.0, 90.0], "track_id": "trk_b"},
                ],
            },
        },
        {
            "evidence": {"kind": "observation", "id": "obs_ref_1"},
            "observation_type": "detection",
            "source_id": "vid_1",
            "payload": {
                "fields": {
                    "candidates": [
                        {
                            "track_id": "trk_ref_bag",
                            "t_s": 4.5,
                            "bbox_pixel_xywh": [200.0, 150.0, 35.0, 45.0],
                            "matched_phrase": "black backpack",
                        },
                    ],
                },
            },
        },
    ]

    graph, delta = reduce_observations_to_entity_graph(ws, observations)
    jsonschema.validate(delta, copy.deepcopy(REDUCER_SCHEMA))

    # 6 frame detections + 1 refer candidate = 7 detections, 3 unique tracklets, 0 auto-promoted unique entities.
    assert graph.count_semantics.detection_count == 7
    assert graph.count_semantics.unique_tracklet_count == 3
    assert graph.count_semantics.candidate_entity_count == 3
    assert delta["count_semantics"]["unique_entity_count"] is None
    assert len(graph.entities) == 0

    by_tid = {t.tracklet_id: t for t in graph.tracklets}
    assert set(by_tid) == {"trk_a", "trk_b", "trk_ref_bag"}
    # Check deterministic xywh -> xyxy conversion on refer candidate: [200, 150, 35, 45] -> [200, 150, 235, 195].
    assert by_tid["trk_ref_bag"].points[0].bbox == (200.0, 150.0, 235.0, 195.0)
    assert by_tid["trk_ref_bag"].points[0].coordinate_space == "pixel_xyxy"
    for h in delta["handles"]:
        x1, y1, x2, y2 = h["bbox_xyxy"]
        assert x2 > x1 and y2 > y1


def test_tool_observation_hook_automatically_reduces_entity_graph(tmp_path: Path) -> None:
    db = Database(tmp_path / "hook_reducer.db")
    ws = _sample_working_set()
    ledger = BudgetLedger(
        "inv_red_046",
        limits={
            "model_calls": 10, "input_tokens": 5000, "output_tokens": 1000,
            "cpu_s": 50, "wall_s": 50, "decoded_frames": 500, "storage_bytes": 100000,
        },
    )

    def _detect_handler(_args):
        return ExecutionOutcome(
            observations=({
                "evidence": {"kind": "observation", "id": "obs_hook_det_1"},
                "observation_type": "detection",
                "source_id": "vid_1",
                "content_hash": "sha256:" + "a" * 64,
                "validity": "valid",
                "semantic_status": "not_applicable",
                "artifact_refs": [{"kind": "artifact", "id": "art_hook_1"}],
                "typed_payload": {
                    "tracks": [{
                        "track_id": "trk_10",
                        "class_name": "person",
                        "boxes": [{"t": 2.0, "x1": 30.0, "y1": 40.0, "x2": 90.0, "y2": 140.0}],
                    }],
                },
            },),
            coverage_delta=(),
            cost_entries=(),
            result={"ok": True},
        )

    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="t1",
        user_id="u1",
        trace_id="trc_red_1",
        run_id="run_red_hook",
        turn_id="turn_1",
        investigation_id="inv_red_046",
        tools=[
            ToolDescriptor(
                capability_id="detect_window",
                capability_version="1.0.0",
                provider_id="test",
                provider_version="1.0",
                input_schema={"type": "object"},
                handler=_detect_handler,
                permission="read",
            ),
        ],
        ledger=ledger,
        config_hash="cfg_red",
        revision_provider=lambda: ws.revision,
    )
    cov_intent = {
        "question_id": "q_turn_1",
        "partition": "sampled",
        "window": {"t_start": 1.0, "t_end": 3.0, "timebase_id": "tb_1", "timebase_version": "v1"},
        "roi": {
            "kind": "full_frame",
            "coordinate_space": "not_applicable",
            "bbox": None,
            "polygon": None,
            "frame_width": 1280,
            "frame_height": 720,
            "srid": None,
            "target_entity_ids": [],
            "target_tracklet_ids": [],
        },
        "modality": "visual",
        "max_gap_target_s": 1.0,
        "semantic_required": True,
        "measurement_required": False,
    }
    bootstrap = wrapper.plan(PlanRequest(
        working_set_revision=1,
        question_id="q_turn_1",
        capability_id="detect_window",
        arguments={"start_s": 0.0, "end_s": 1.0},
        why={"zh": "初始化游标", "en": "Bootstrap cursor"},
        expected_evidence_gain={"zh": "游标", "en": "Cursor"},
        gap_kind="entity",
        estimated_usage={
            "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
            "cpu_s": 0, "wall_s": 0, "decoded_frames": 0, "storage_bytes": 0,
            "unknown_dimensions": [],
        },
        coverage_intent=cov_intent,
        idempotency_key="red_hook_bootstrap",
    ))
    ws = ws.model_copy(update={
        "trace_cursor": TraceRef.after_planned(
            trace_id="trc_red_1",
            run_id="run_red_hook",
            last_event_id=bootstrap["trace_ref"]["last_event_id"],
            last_seq=bootstrap["trace_ref"]["last_seq"],
        ),
    })
    hook = ToolObservationHook(invocations=wrapper, working_set=ws)
    planned = wrapper.plan_react(PlanRequest(
        working_set_revision=ws.revision,
        question_id="q_turn_1",
        capability_id="detect_window",
        arguments={"start_s": 1.0, "end_s": 3.0},
        why={"zh": "检测", "en": "detect"},
        expected_evidence_gain={"zh": "建轨", "en": "tracklets"},
        gap_kind="entity",
        estimated_usage={
            "model_calls": 0, "input_tokens": 0, "output_tokens": 0,
            "cpu_s": 0, "wall_s": 0, "decoded_frames": 0, "storage_bytes": 0,
            "unknown_dimensions": [],
        },
        coverage_intent=cov_intent,
        idempotency_key="red_hook_1",
    ))
    wrapper.execute(planned["invocation_id"], current_working_set_revision=ws.revision, gap_kind="entity")
    merge = hook.observe(planned["invocation_id"])
    assert merge.merged is True
    assert hook.working_set.revision == ws.revision + 1
    assert [t.tracklet_id for t in hook.working_set.entity_graph.tracklets] == ["trk_10"]
    assert hook.working_set.entity_graph.count_semantics.unique_tracklet_count == 1
