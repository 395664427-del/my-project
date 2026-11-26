"""045 T026: Unit & counterexample tests for VisualWorkingMemoryProcessor."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-b-rails.schema.json"


def _validate_memory_schema(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/VisualWorkingMemory",
    }
    Draft202012Validator(sub).validate(payload)


def test_long_horizon_15_step_folding_preserves_pointers_and_exempts_negatives() -> None:
    """SC-005 / FR-012: 15+ steps trigger folding, preserve ArtifactRef/SourceFrameLocator
    pointers, and exempt negative coverage spans.
    """
    emitter = RailTraceEmitter()
    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_long_horizon_15",
        token_budget_target=400,
        max_unfolded_observations=4,
        trace_emitter=emitter,
    )

    for step in range(15):
        obs_id = f"obs_step_{step:02d}"
        proc.record_observation(
            observation_id=obs_id,
            coverage_id=f"cov_step_{step:02d}",
            source_id="v_1",
            window={"t_start": float(step * 4), "t_end": float((step + 1) * 4)},
            artifact_ref={
                "artifact_id": f"art_step_{step:02d}",
                "kind": "model_input_jpeg",
                "sha256": f"{step:064x}",
            },
            source_frame={"source_id": "v_1", "presentation_index": step * 100},
            summary_zh=f"第 {step} 段窗口观察摘要",
            summary_en=f"Step {step} window observation summary",
            detail_text=("这是一段较长的逐帧详细描述文本，用于模拟长程勘查中的高 Token 消耗。" * 6),
            working_set_revision=step + 1,
            pin=(step in {0, 7, 14}),
        )

    ws = SimpleNamespace(
        revision=16,
        invalidations=[],
        hypothesis_set=SimpleNamespace(hypotheses=[]),
        entity_graph={"entities": [{"entity_id": "ent_cand_1", "identity_state": "candidate"}]},
        coverage_cube={
            "negative_assessments": [
                {
                    "assessment_id": "cov_neg_10_20",
                    "question_id": "q_turn_1",
                    "source_id": "v_1",
                    "window": {"t_start": 10.0, "t_end": 20.0},
                    "roi": {"kind": "full_frame"},
                    "max_gap_s": 0.4,
                    "negative_ready": True,
                }
            ],
            "records": [],
        },
    )

    out = proc.on_get_context_window(working_set=ws, lang="zh")
    mem = out["memory"]
    decl = out["folding_declaration"]
    _validate_memory_schema(mem)

    assert decl["applied"] is True
    assert len(decl["folded_observation_ids"]) == 13  # 15 - 2 recent kept unfolded
    assert decl["preserved_pointer_count"] == 3  # steps 0, 7, 14 pinned
    assert decl["pinned_negative_count"] == 1
    assert decl["token_estimate_after"] < decl["token_estimate_before"]

    # Every pinned card retains its ArtifactRef and SourceFrameLocator
    pinned_ids = [c["observation_id"] for c in mem["pinned_evidence"]]
    assert pinned_ids == ["obs_step_00", "obs_step_07", "obs_step_14"]
    for card in mem["pinned_evidence"]:
        assert card["artifact_ref"]["artifact_id"].startswith("art_step_")
        assert "presentation_index" in card["source_frame"]

    # Strong negative span is present in rendered context
    assert "cov_neg_10_20" in out["rendered_context"]
    assert any(ev["action_taken"] == "fold_observations_preserve_pointers" for ev in emitter.events)


def test_retracted_and_superseded_claims_are_evicted_immediately() -> None:
    """FR-012 / SC-005 Counterexample: retracted or superseded Claims/Hypotheses
    must have zero residual presence in the next turn's active context window.
    """
    emitter = RailTraceEmitter()
    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_retract_test",
        token_budget_target=2000,
        trace_emitter=emitter,
    )

    proc.record_observation(
        observation_id="obs_wrong_prior",
        source_id="v_1",
        window={"t_start": 0.0, "t_end": 5.0},
        artifact_ref={"artifact_id": "art_wrong", "kind": "model_input_jpeg", "sha256": "1" * 64},
        source_frame={"source_id": "v_1", "presentation_index": 10},
        summary_zh="红衣人员拿走了双肩包（后续被证伪）",
        summary_en="Person in red took the backpack (later falsified)",
        detail_text="红衣人员拿走了双肩包（错误先验断言）",
        linked_claim_ids=("clm_wrong_1",),
        working_set_revision=2,
        pin=True,
    )
    proc.record_observation(
        observation_id="obs_valid_keep",
        source_id="v_1",
        window={"t_start": 5.0, "t_end": 10.0},
        artifact_ref={"artifact_id": "art_valid", "kind": "model_input_jpeg", "sha256": "2" * 64},
        source_frame={"source_id": "v_1", "presentation_index": 50},
        summary_zh="蓝衣人员在 6.5s 提起双肩包",
        summary_en="Person in blue picked up the backpack at 6.5s",
        detail_text="蓝衣人员在 6.5s 提起双肩包（有效证据）",
        linked_claim_ids=("clm_valid_2",),
        working_set_revision=3,
        pin=True,
    )

    # Simulate EvidenceGraph where clm_wrong_1 is superseded by clm_valid_2
    eg = SimpleNamespace(
        claims=[
            SimpleNamespace(claim_id="clm_wrong_1", lifecycle_state="withdrawn", supersedes=[]),
            SimpleNamespace(claim_id="clm_valid_2", lifecycle_state="active", supersedes=["clm_wrong_1"]),
        ]
    )
    ws = SimpleNamespace(
        revision=4,
        invalidations=[SimpleNamespace(affected_refs=("clm_wrong_1",), reason_code="falsified_by_zoom")],
        hypothesis_set=SimpleNamespace(
            hypotheses=[SimpleNamespace(hypothesis_id="hyp_red_actor", status="falsified")]
        ),
        entity_graph={"entities": []},
        coverage_cube={"negative_assessments": [], "records": []},
    )

    out = proc.on_get_context_window(working_set=ws, evidence_graph=eg, lang="zh")
    mem = out["memory"]
    _validate_memory_schema(mem)

    # Retracted observation bound to clm_wrong_1 MUST be evicted from pinned_evidence & rendered_context
    assert [c["observation_id"] for c in mem["pinned_evidence"]] == ["obs_valid_keep"]
    assert "obs_wrong_prior" not in out["rendered_context"]
    assert "错误先验断言" not in out["rendered_context"]
    assert "obs_valid_keep" in out["rendered_context"]

    retracted_ids = {r["ref_id"] for r in mem["retracted_items"]}
    assert "clm_wrong_1" in retracted_ids
    assert "hyp_red_actor" in retracted_ids
    assert any(ev["action_taken"] == "evict_retracted_assertions" for ev in emitter.events)
