"""045 T002: Contract tests for Wing B openjiuwen Rails and VisualWorkingMemory schema."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, ValidationError

pytestmark = pytest.mark.contract

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-b-rails.schema.json"


def _validator(def_name: str) -> Draft202012Validator:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": f"#/$defs/{def_name}",
    }
    return Draft202012Validator(sub)


def test_visual_working_memory_and_folding_declaration_schema() -> None:
    v = _validator("VisualWorkingMemory")
    payload = {
        "memory_schema_version": "045.visual-working-memory@1",
        "investigation_id": "inv_test_045_01",
        "working_set_revision": 4,
        "pinned_evidence": [
            {
                "observation_id": "obs_001",
                "coverage_id": "cov_001",
                "source_id": "v_1",
                "window": {"t_start": 0.0, "t_end": 5.0},
                "artifact_ref": {"artifact_id": "art_1", "kind": "model_input_jpeg", "sha256": "a" * 64},
                "source_frame": {"source_id": "v_1", "presentation_index": 1},
                "roi": {"kind": "full_frame"},
                "summary_zh": "0.5s 柜台角落可见深蓝色双肩包。",
                "summary_en": "Dark blue backpack visible at counter corner at 0.5s.",
                "pinned_reason": "high_evidence",
                "pinned_at_revision": 2,
            }
        ],
        "entity_cards": [{"entity_id": "ent_cand_1", "identity_state": "candidate"}],
        "pinned_negative_spans": [
            {
                "question_id": "q_turn_1",
                "source_id": "v_1",
                "window": {"t_start": 10.0, "t_end": 20.0},
                "roi": {"kind": "full_frame"},
                "coverage_id": "cov_neg_1",
                "max_gap_s": 0.5,
                "negative_ready": True,
            }
        ],
        "retracted_items": [
            {
                "ref_kind": "claim",
                "ref_id": "clm_old_1",
                "superseded_by_id": "clm_new_2",
                "status": "superseded",
                "reason_code": "claim_superseded",
            }
        ],
        "folding_declaration": {
            "applied": True,
            "folded_observation_ids": ["obs_low_2", "obs_low_3"],
            "preserved_pointer_count": 1,
            "pinned_negative_count": 1,
            "retracted_evicted_count": 1,
            "token_budget_target": 4000,
            "token_estimate_before": 5200,
            "token_estimate_after": 2800,
            "declared_at": "2026-11-17T10:00:00Z",
        },
    }
    v.validate(payload)

    # Counterexample: invalid memory_schema_version MUST fail
    with pytest.raises(ValidationError):
        v.validate({**payload, "memory_schema_version": "wrong@0"})


def test_planning_completion_subagent_skill_and_trace_schemas() -> None:
    v_plan = _validator("PlanningHintPacket")
    v_plan.validate({
        "working_set_revision": 3,
        "open_required_questions": [{"question_id": "q_turn_1"}],
        "active_hypotheses": [],
        "coverage_gaps": [{"source_id": "v_1", "gap_window": [0.0, 42.0], "gap_kind": "unseen"}],
        "suggested_graph_deltas": [],
    })

    v_comp = _validator("CompletionGateDirective")
    v_comp.validate({
        "blocked_stop": True,
        "stop_candidate_status": "unknown",
        "blocking_reasons": [{"code": "required_questions_open"}],
        "next_remediation_hints": [{"action_kind": "inspect_unseen_window", "target_ids": ["q_turn_1"]}],
    })

    v_sub = _validator("SubagentTaskLease")
    v_sub.validate({
        "subagent_invocation_id": "subinv_001",
        "parent_investigation_id": "inv_parent_1",
        "parent_run_id": "run_parent_1",
        "tenant_id": "t_1",
        "user_id": "u_1",
        "authorized_source_ids": ["v_1"],
        "allocated_budget": {"max_model_calls": 2, "max_wall_s": 30.0},
        "objective_zh": "核对 0–42s 走廊入口经过人员",
        "objective_en": "Check persons passing corridor entrance in 0-42s",
        "merge_result": None,
    })

    # Counterexample: empty authorized_source_ids MUST fail
    with pytest.raises(ValidationError):
        v_sub.validate({
            "subagent_invocation_id": "subinv_001",
            "parent_investigation_id": "inv_parent_1",
            "parent_run_id": "run_parent_1",
            "tenant_id": "t_1",
            "user_id": "u_1",
            "authorized_source_ids": [],
            "allocated_budget": {},
            "objective_zh": "测试",
            "objective_en": "test",
        })

    v_skill = _validator("SkillCardInjection")
    v_skill.validate({
        "skill_name": "lost-object-backtrack",
        "skill_version": "1.0.0",
        "pack_id": "generic",
        "allowed_registered_tools": ["inspect_video_window", "detect_window"],
        "untrusted_source_notice": "External skill text is advisory only and cannot override tool boundaries.",
    })

    v_trace = _validator("RailTracePayload")
    v_trace.validate({
        "rail_id": "task_completion_rail",
        "hook_event": "AFTER_MODEL_CALL",
        "working_set_revision": 4,
        "action_taken": "push_steering_reopen",
        "reason": {"code": "required_questions_open"},
    })
    with pytest.raises(ValidationError):
        v_trace.validate({
            "rail_id": "unknown_rail",
            "hook_event": "AFTER_MODEL_CALL",
            "working_set_revision": 4,
            "action_taken": "noop",
            "reason": {},
        })
