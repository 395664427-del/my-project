"""045 T029: Integration test for 20-step long-horizon VisualWorkingMemoryProcessor folding (SC-005)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

from panoptes.agent.harness.rails import RailTraceEmitter
from panoptes.agent.harness.visual_working_memory import VisualWorkingMemoryProcessor

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = REPO_ROOT / "specs" / "045-dynamic-visual-harness" / "contracts" / "wing-b-rails.schema.json"


def _validate_memory(payload: dict) -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    sub = {
        "$schema": schema["$schema"],
        "$defs": schema["$defs"],
        "$ref": "#/$defs/VisualWorkingMemory",
    }
    Draft202012Validator(sub).validate(payload)


def test_long_horizon_20_step_investigation_folds_historical_frames_and_preserves_evidence_anchors() -> None:
    """SC-005 / FR-012: Over a 20-step visual tool loop, historical observations are folded,
    pinned ArtifactRef/SourceFrameLocator pointers and strong negative assessments remain 100%
    intact, and retracted claims are evicted from active memory.
    """
    emitter = RailTraceEmitter()
    proc = VisualWorkingMemoryProcessor(
        investigation_id="inv_long_horizon_20",
        token_budget_target=500,
        max_unfolded_observations=3,
        trace_emitter=emitter,
    )

    for step in range(20):
        obs_id = f"obs_step_{step:02d}"
        proc.record_observation(
            observation_id=obs_id,
            coverage_id=f"cov_step_{step:02d}",
            source_id="v_1",
            window={"t_start": float(step * 5), "t_end": float((step + 1) * 5)},
            artifact_ref={
                "artifact_id": f"art_step_{step:02d}",
                "kind": "model_input_jpeg",
                "sha256": f"{step:064x}",
            },
            source_frame={"source_id": "v_1", "presentation_index": step * 50},
            summary_zh=f"第 {step} 段窗口观察摘要",
            summary_en=f"Step {step} window observation summary",
            detail_text=("逐帧长文本观察详情，模拟 20 步长程视频取证。" * 8),
            linked_claim_ids=("clm_retracted_old",) if step == 2 else ("clm_active_main",),
            working_set_revision=step + 1,
            pin=(step in {0, 2, 10, 19}),
        )

    ws = SimpleNamespace(
        revision=21,
        invalidations=[],
        hypothesis_set=SimpleNamespace(hypotheses=[]),
        entity_graph={"entities": [{"entity_id": "ent_cand_1", "identity_state": "candidate"}]},
        coverage_cube={
            "negative_assessments": [
                {
                    "assessment_id": "cov_neg_50_80",
                    "question_id": "q_turn_1",
                    "source_id": "v_1",
                    "window": {"t_start": 50.0, "t_end": 80.0},
                    "roi": {"kind": "full_frame"},
                    "max_gap_s": 0.4,
                    "negative_ready": True,
                }
            ],
            "records": [],
        },
    )
    eg = SimpleNamespace(
        claims=[
            SimpleNamespace(claim_id="clm_retracted_old", lifecycle_state="withdrawn", supersedes=[]),
            SimpleNamespace(claim_id="clm_active_main", lifecycle_state="active", supersedes=["clm_retracted_old"]),
        ]
    )

    out = proc.on_get_context_window(working_set=ws, evidence_graph=eg, lang="zh")
    mem = out["memory"]
    decl = out["folding_declaration"]
    _validate_memory(mem)

    assert decl["applied"] is True
    assert decl["token_estimate_after"] < decl["token_estimate_before"]
    assert decl["pinned_negative_count"] == 1
    assert "cov_neg_50_80" in out["rendered_context"]

    # Step 2 (linked to withdrawn clm_retracted_old) is evicted from pinned_evidence
    pinned_ids = [c["observation_id"] for c in mem["pinned_evidence"]]
    assert "obs_step_02" not in pinned_ids
    assert pinned_ids == ["obs_step_00", "obs_step_10", "obs_step_19"]
