"""045 T038: Integration test for dynamic workflow backtracking & completion gating across 4 Rails (SC-004)."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.rails.completion_rail import TaskCompletionRail
from panoptes.agent.harness.rails.planning_rail import TaskPlanningRail
from panoptes.agent.harness.rails.skill_rail import SkillUseRail
from panoptes.agent.harness.rails.subagent_rail import SubagentRail
from panoptes.evidence.graph import EvidenceGraph

pytestmark = pytest.mark.integration


def test_dynamic_workflow_backtracks_on_falsification_and_blocks_until_verified() -> None:
    """SC-004 / FR-008 / FR-009 / FR-010 / FR-011:
    1. SkillUseRail mounts an advisory skill card and filters out unregistered tools.
    2. TaskPlanningRail detects a falsified hypothesis ('hyp_w1') and emits
       'hypothesis_falsified_ascend_or_backtrack' + 'coverage_gap_refinement' triggers.
    3. TaskCompletionRail intercepts premature termination via push_steering while q_turn_1 is open.
    4. SubagentRail slices parent budget and merges child findings into parent EvidenceGraph.
    5. Once q_turn_1 is satisfied and stop_evaluator returns 'answered', TaskCompletionRail allows stop.
    """
    now = datetime.now(UTC)
    emitter = RailTraceEmitter()

    ws_state = SimpleNamespace(
        revision=2,
        question_graph=SimpleNamespace(
            required_open_question_ids=("q_turn_1",),
            questions=[
                SimpleNamespace(
                    question_id="q_turn_1",
                    requirement="required",
                    status="investigating",
                    allowed_terminal_states=("satisfied", "falsified"),
                    text=SimpleNamespace(zh="黑色双肩包在何处交接？", en="Where was the black backpack handed over?"),
                    dependencies=(),
                )
            ],
        ),
        hypothesis_set=SimpleNamespace(
            hypotheses=[
                SimpleNamespace(
                    hypothesis_id="hyp_w1_east_door",
                    status="falsified",
                    statement=SimpleNamespace(zh="0-10s 东侧门口交接", en="Handed over at east door in 0-10s"),
                ),
                SimpleNamespace(
                    hypothesis_id="hyp_w2_corridor",
                    status="undetermined",
                    statement=SimpleNamespace(zh="30-45s 走廊入口交接", en="Handed over at corridor in 30-45s"),
                ),
            ]
        ),
        coverage_cube={
            "partitions": {
                "sampled": [{"source_id": "v_cam1", "t_start": 0.0, "t_end": 10.0}],
                "inspected": [],
                "failed": [{"source_id": "v_cam2", "t_start": 30.0, "t_end": 45.0}],
            }
        },
    )

    # 1. SkillUseRail mounts advisory skill
    skill_rail = SkillUseRail(
        registered_tools=("inspect_video_window", "refer_window", "reid_compare"),
        trace_emitter=emitter,
        lang="zh",
    )
    skill_inj = skill_rail.mount_skill_card(
        {
            "skill_name": "handover_backtrack_audit",
            "skill_version": "1.0.0",
            "pack_id": "generic",
            "tools": ["refer_window", "reid_compare", "unregistered_write_tool"],
        },
        working_set_revision=ws_state.revision,
    )
    assert skill_inj["allowed_registered_tools"] == ["refer_window", "reid_compare"]

    # 2. TaskPlanningRail projects dynamic backtrack hints
    planning_rail = TaskPlanningRail(
        working_set_provider=lambda: ws_state,
        trace_emitter=emitter,
        lang="zh",
    )
    hint_pkt = planning_rail.build_hint_packet()
    triggers = {d["trigger_code"] for d in hint_pkt["suggested_graph_deltas"]}
    assert "hypothesis_falsified_ascend_or_backtrack" in triggers
    assert "coverage_gap_refinement" in triggers

    # 3. TaskCompletionRail blocks premature stop while q_turn_1 is open
    stop_status = {"status": "unknown", "code": "required_questions_open"}
    completion_rail = TaskCompletionRail(
        working_set_provider=lambda: ws_state,
        stop_evaluator=lambda: SimpleNamespace(
            status=stop_status["status"],
            reasons=(
                [
                    SimpleNamespace(
                        code=stop_status["code"],
                        text=SimpleNamespace(zh="必需子问题未闭合", en="Required subquestions open"),
                        evidence_ids=("q_turn_1",),
                    )
                ]
                if stop_status["status"] != "answered"
                else []
            ),
        ),
        budget_remaining_fn=lambda: True,
        no_progress_fn=lambda: False,
        trace_emitter=emitter,
        lang="zh",
    )
    steered: list[str] = []
    ctx = SimpleNamespace(
        ai_message=SimpleNamespace(tool_calls=[]),
        push_steering=lambda msg: steered.append(msg),
    )
    asyncio.run(completion_rail.after_model_call(ctx))
    assert len(steered) == 1
    assert completion_rail.last_directive["blocked_stop"] is True

    # 4. SubagentRail explores v_cam2 within parent budget
    subagent_rail = SubagentRail(
        parent_investigation_id="inv_dyn_1",
        parent_run_id="run_dyn_1",
        tenant_id="tenant_a",
        user_id="user_a",
        authorized_source_ids=("v_cam1", "v_cam2"),
        trace_emitter=emitter,
    )
    lease = subagent_rail.create_lease(
        requested_source_ids=["v_cam2"],
        parent_remaining_budget={"max_model_calls": 4, "max_wall_s": 40.0},
        objective_zh="核查 30-45s 走廊入口背包交接",
        objective_en="Check 30-45s corridor backpack handover",
    )
    parent_graph = EvidenceGraph(
        evidence_graph_id="evg_dyn_1",
        investigation_id="inv_dyn_1",
        tenant_id="tenant_a",
        user_id="user_a",
        revision=1,
        as_of=now,
        status="active",
        policy_version="session.policy@1",
    )
    merge_res = subagent_rail.execute_and_merge(
        lease,
        parent_graph=parent_graph,
        subagent_runner=lambda _l: {"evidence_graph": None, "failed_ranges": [], "cost_entries": []},
        working_set_revision=3,
    )
    assert merge_res["failed_ranges"] == []

    # 5. Once q_turn_1 is satisfied, TaskCompletionRail allows stop
    ws_state.revision = 4
    ws_state.question_graph = SimpleNamespace(required_open_question_ids=(), questions=[])
    stop_status["status"] = "answered"
    asyncio.run(completion_rail.after_model_call(ctx))
    assert len(steered) == 1  # No new steering pushed
    assert completion_rail.last_directive["blocked_stop"] is False
    assert len(emitter.events) >= 4
