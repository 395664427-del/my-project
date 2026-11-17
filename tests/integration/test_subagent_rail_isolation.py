"""045 T032: Integration tests for SubagentRail tenant/budget isolation and merge_source_graph."""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.rails.subagent_rail import SubagentRail, SubagentScopeError
from panoptes.evidence.graph import (
    CitationFrameRef,
    Claim,
    ClaimPolicy,
    Citation,
    CitationLocator,
    EvidenceGraph,
    EvidenceRef,
    LocalizedText,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ObservedInstant,
    Reason,
    ROI,
    Scope,
    Window,
)

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-b-rails.schema.json"


def _validate_lease(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/SubagentTaskLease",
    }
    Draft202012Validator(sub).validate(payload)


def _sample_child_graph(*, inv_id: str, tenant_id: str, user_id: str, source_id: str) -> EvidenceGraph:
    now = datetime.now(UTC)
    win = Window(t_start=30.0, t_end=45.0, timebase_id="tb_1", timebase_version="v1")
    roi = ROI(kind="full_frame", coordinate_space="not_applicable")
    obs = Observation(
        observation_id="obs_child_corridor_1",
        investigation_id=inv_id,
        tenant_id=tenant_id,
        user_id=user_id,
        tool_invocation_id="call_child_1",
        source_id=source_id,
        timebase_id="tb_1",
        window=win,
        timestamps=[ObservedInstant(t=32.0, frame_no=64, observation_id="obs_child_corridor_1", source_frame=None)],
        roi=roi,
        modality="visual",
        observation_type="visual",
        method=MethodRef(
            capability_id="inspect_video_window",
            capability_version="1.0.0",
            provider_id="panoptes.session",
            provider_version="1.0.0",
            parameters_hash="sha256:" + "1" * 64,
        ),
        payload=ObservationPayload(
            summary=Reason(
                code="visual_observation",
                text=LocalizedText(zh="走廊入口 32s 有一名灰衣人员经过", en="Person in grey passed corridor at 32s"),
            ),
            quotes=[],
            fields={"tool": "inspect_video_window"},
        ),
        raw_artifact_refs=[],
        content_hash="a" * 64,
        validity=ObservationValidity(state="valid", reason_code=None),
        semantic_status="succeeded",
        created_at=now,
    )
    graph = EvidenceGraph(
        evidence_graph_id=f"evg_{inv_id.removeprefix('inv_')}",
        investigation_id=inv_id,
        tenant_id=tenant_id,
        user_id=user_id,
        revision=1,
        as_of=now,
        status="active",
        policy_version="session.policy@1",
    )
    graph.add_observation(obs)
    cit = Citation(
        citation_id="cit_child_1",
        claim_id="clm_child_1",
        evidence_refs=[EvidenceRef(kind="observation", id=obs.observation_id)],
        locators=[
            CitationLocator(
                source_id=source_id,
                window=win,
                frame_refs=[CitationFrameRef(t=32.0, frame_no=64, source_frame=None)],
                roi=roi,
                artifact_ref=None,
                access_state="accessible",
            )
        ],
        content_support="supported",
        verification_ids=["ver_child_1"],
    )
    graph.add_citation(cit)
    graph.verifications.append({"verification_id": "ver_child_1", "claim_id": "clm_child_1"})
    claim = Claim(
        claim_id="clm_child_1",
        claim_key="clk_corridor_pass",
        revision=1,
        supersedes=[],
        as_of=now,
        recorded_at=now,
        statement=LocalizedText(zh="32s 灰衣人员经过走廊", en="Grey-clothed person passed corridor at 32s"),
        claim_type="scene_attribute",
        status="confirmed",  # SubagentRail MUST downgrade this to suspected & body_eligible=False
        lifecycle_state="active",
        scope=Scope(source_ids=[source_id], windows=[win], rois=[roi]),
        question_ids=["q_turn_1"],
        evidence_ids=[obs.observation_id],
        citation_ids=["cit_child_1"],
        evidence_policy=ClaimPolicy(
            claim_type="scene_attribute",
            policy_ref="policy.scene_attribute@1",
            measurement_requirement="optional",
            measurement_not_applicable_reason=None,
            negative_assessment_ref=None,
            triplet_required=False,
        ),
        verification_ids=["ver_child_1"],
        alternative_hypothesis_ids=[],
        conflicts=[],
        body_eligible=False,
        correction=None,
    )
    graph.add_claim(claim)
    return graph


def test_subagent_rail_enforces_tenant_source_budget_isolation_and_unconfirmed_merge() -> None:
    """FR-010 / SC-004 / SC-006: SubagentRail enforces tenant/user/source scope,
    slices parent budget, and downgrades merged child claims to suspected / body_eligible=False.
    """
    emitter = RailTraceEmitter()
    rail = SubagentRail(
        parent_investigation_id="inv_parent_main",
        parent_run_id="run_parent_main",
        tenant_id="tenant_a",
        user_id="user_a",
        authorized_source_ids=("v_cam1", "v_cam2"),
        trace_emitter=emitter,
    )

    # Counterexample 1: Cross-tenant or cross-user request raises SubagentScopeError (404)
    with pytest.raises(SubagentScopeError) as exc_tenant:
        rail.create_lease(
            requested_source_ids=["v_cam1"],
            parent_remaining_budget={"max_model_calls": 6, "max_wall_s": 60.0},
            objective_zh="越权测试",
            objective_en="Cross-tenant test",
            requested_tenant_id="tenant_other",
        )
    assert exc_tenant.value.status == 404

    # Counterexample 2: Unauthorized video source_id raises SubagentScopeError (404)
    with pytest.raises(SubagentScopeError) as exc_src:
        rail.create_lease(
            requested_source_ids=["v_unauthorized_cam9"],
            parent_remaining_budget={"max_model_calls": 6, "max_wall_s": 60.0},
            objective_zh="未授权镜头",
            objective_en="Unauthorized camera",
        )
    assert exc_src.value.status == 404

    # Valid lease creation slices parent budget
    lease = rail.create_lease(
        requested_source_ids=["v_cam2"],
        parent_remaining_budget={"max_model_calls": 6, "max_wall_s": 60.0},
        objective_zh="核查 2 号镜头 30-45s 走廊入口",
        objective_en="Check cam2 corridor entrance 30-45s",
        budget_fraction=0.5,
    )
    _validate_lease(lease)
    assert lease["allocated_budget"]["max_model_calls"] == 3
    assert lease["allocated_budget"]["max_wall_s"] == 30.0

    now = datetime.now(UTC)
    parent_graph = EvidenceGraph(
        evidence_graph_id="evg_parent_main",
        investigation_id="inv_parent_main",
        tenant_id="tenant_a",
        user_id="user_a",
        revision=1,
        as_of=now,
        status="active",
        policy_version="session.policy@1",
    )

    def _run_child(_lease: dict) -> SimpleNamespace:
        child = _sample_child_graph(
            inv_id="inv_child_branch",
            tenant_id="tenant_a",
            user_id="user_a",
            source_id="v_cam2",
        )
        return SimpleNamespace(
            evidence_graph=child,
            failed_ranges=[{"source_id": "v_cam2", "t_start": 40.0, "t_end": 45.0, "reason": "timeout"}],
            cost_entries=[{"entry_id": "cost_child_1", "kind": "direct_model"}],
        )

    summary = rail.execute_and_merge(
        lease,
        parent_graph=parent_graph,
        subagent_runner=_run_child,
        working_set_revision=2,
    )
    assert "obs_child_corridor_1" in summary["merged_observation_ids"]
    assert "clm_child_1" in summary["merged_claim_ids"]
    assert len(summary["failed_ranges"]) == 1
    assert len(parent_graph.claims) == 1
    merged_claim = parent_graph.claims[0]
    assert merged_claim.status == "suspected"
    assert merged_claim.body_eligible is False
