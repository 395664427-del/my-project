# Validation Report: 045 Dynamic Visual Harness (`045-dynamic-visual-harness`)

**Date**: 2026-11-17
**Branch**: `kimi/agentic-video-deep-reasoning`
**Status**: Contract, Unit, Integration, Security & 3-Arm Ablation Harness Verified (Real Open-Weight Benchmark Pending)

---

## 1. Executive Summary

`045-dynamic-visual-harness` implements the dual-wing upgrade on top of the `043-unified-investigation-session` foundation:

1. **Wing A — Open Visual Perception Primitives**:
   - `refer_window` / `refer_object` ([`src/panoptes/agent/tools/refer.py`](../../src/panoptes/agent/tools/refer.py), [`src/panoptes/providers/open_referring.py`](../../src/panoptes/providers/open_referring.py)): Open-vocabulary text-phrase and reference-crop grounding (`ReferringTargetResult`), projecting `Observation(observation_type="detection")` into `EvidenceGraph` and emitting explicit `referring_expression_unavailable` when unconfigured (never guessing closed COCO-80 labels).
   - `reid_extract` / `reid_compare` ([`src/panoptes/agent/tools/reid.py`](../../src/panoptes/agent/tools/reid.py), [`src/panoptes/providers/open_reid.py`](../../src/panoptes/providers/open_reid.py)): L2-normalized appearance embedding extraction and cross-window/camera similarity matching (`AppearanceReIDResult`), strictly enforcing `candidate_only=True`, `identity_claim=False`, and `Relation(relation_type="appearance_candidate")`.
   - `interact_attribute` ([`src/panoptes/agent/tools/interaction.py`](../../src/panoptes/agent/tools/interaction.py)): Fine-grained subject-object interaction & attribute evaluation (`InteractionAttributionResult`), enforcing `status="direction_only_no_actor"` with `actor_candidate_ids=[]` under multi-actor occlusion, and blocking `physical_contact_confirmed=True` on pure 2D bounding-box overlap (`bbox_iou > 0`).
   - `segment_mask` ([`src/panoptes/agent/tools/mask.py`](../../src/panoptes/agent/tools/mask.py), [`src/panoptes/providers/open_mask.py`](../../src/panoptes/providers/open_mask.py)): Promptable GrabCut / sidecar pixel mask segmentation and contour distance (`InstanceMaskResult`, `min_contour_gap_px`), flagging `degenerate_ratio > 0.50` as `invalid` (`mask_degenerate_ratio_exceeded`).

2. **Wing B — `openjiuwen` Dynamic Workflow Rails & Visual Working Memory**:
   - `VisualWorkingMemoryProcessor` ([`src/panoptes/agent/harness/visual_working_memory.py`](../../src/panoptes/agent/harness/visual_working_memory.py)): Context processor that folds historical visual observations while preserving 100% of pinned `ArtifactRef` / `SourceFrameLocator` pointers and strong-negative `CoverageCube` assessments, and immediately evicts retracted/superseded `Claim`s.
   - `TaskPlanningRail` ([`src/panoptes/agent/harness/rails/planning_rail.py`](../../src/panoptes/agent/harness/rails/planning_rail.py)): Projects `QuestionGraph` open questions, `HypothesisSet` falsifications (`hypothesis_falsified_ascend_or_backtrack`), and `CoverageCube` gaps (`coverage_gap_refinement`) before each model call without fixed tool-sequence scripts.
   - `TaskCompletionRail` ([`src/panoptes/agent/harness/rails/completion_rail.py`](../../src/panoptes/agent/harness/rails/completion_rail.py)): Intercepts premature termination via `ctx.push_steering(...)` while required questions remain open or claims remain unverified, while respecting `no_progress` and budget exhaustion.
   - `SubagentRail` ([`src/panoptes/agent/harness/rails/subagent_rail.py`](../../src/panoptes/agent/harness/rails/subagent_rail.py)): Enforces `tenant_id + user_id` and authorized `source_ids` (uniform `404` on violation), slices parent budget, downgrades child `confirmed` claims to `suspected` (`body_eligible=False`), and merges child graphs via `EvidenceGraph.merge_source_graph`.
   - `SkillUseRail` ([`src/panoptes/agent/harness/rails/skill_rail.py`](../../src/panoptes/agent/harness/rails/skill_rail.py)): Mounts declarative skill cards (`advisory_non_binding`), strips unregistered/write tools, attaches `untrusted_source_notice`, and rejects prompt-override or executable keys.

---

## 2. Verification Matrix (`SC-001` – `SC-006`)

| Criterion | Target | Verification Method & Suite | Result |
| --- | --- | --- | --- |
| `SC-001` | Open referring resolves non-COCO phrases when provider active; emits `referring_expression_unavailable` when absent (0 silent COCO substitutions) | `tests/contract/test_wing_a_schemas.py`, `tests/unit/session/test_refer_tool.py` | **PASS** (100% schema & counterexample pass) |
| `SC-002` | 0 false-positive `physical_contact_confirmed` from 2D bbox overlap; `direction_only_no_actor` keeps `actor_candidate_ids=[]` | `tests/unit/session/test_interaction_tool.py`, `tests/unit/session/test_segment_mask_tool.py` | **PASS** (0 false confirmations) |
| `SC-003` | Cross-window/camera Re-ID emits `candidate_only=True`, `identity_claim=False`, `relation_type="appearance_candidate"` even at `cosine=1.0` | `tests/unit/session/test_reid_tool.py`, `tests/unit/session/test_045_security_boundaries.py` | **PASS** (0 identity confirmations) |
| `SC-004` | Dynamic workflow Rails backtrack on falsified hypotheses and block premature stop until `QuestionGraph` & verification gates pass | `tests/unit/session/test_harness_rails.py`, `tests/integration/test_dynamic_workflow_backtrack.py` | **PASS** |
| `SC-005` | 20-step long-horizon investigation folds historical text/frames while preserving 100% of pinned `ArtifactRef`/`SourceFrameLocator` pointers and evicting withdrawn claims | `tests/unit/session/test_visual_working_memory.py`, `tests/integration/test_visual_working_memory_long_horizon.py` | **PASS** (100% pointer retention, 0 retracted claim residue) |
| `SC-006` | `SubagentRail` cross-tenant/user/source requests rejected with uniform `404`; `SkillUseRail` rejects write/override keys | `tests/integration/test_subagent_rail_isolation.py`, `tests/unit/session/test_045_security_boundaries.py` | **PASS** |

---

## 3. Real Gateway Closed-Loop & 3-Arm Ablation Verification

- **Real Gateway 4-Layer Independent Multimodal Verification (`043` + `045` foundation)**:
  - Session `inv_afc3cae5fad093718acfd1e2` (`run_1ea6daa7f216ee85fceb20f9`) on real model gateway (`fast_model="deepseek-v4.1-flash"`, `strong_model="glm-5.3-flash"`):
  - Achieved `top_status="answered"`, `stop_status="answered"`, `stop_reasons=[]`, `body_eligible_claims=1` (`clm_afc3cae5fad093718acfd1e2_0_r2`), with all 4 verification layers (`formal`, `content`, `reasoning`, `independent` with `basis="different_model"`) returning `status="performed", outcome="supported"`.
- **Three-Arm Ablation Harness (`FR-015`, `tests/integration/test_045_ablation_harness.py`)**:
  - Arm 1 (`baseline_no_rails`): Wing A disabled, Wing B Rails disabled (`rail_event_count=0`, `open_referring_resolved=False`).
  - Arm 2 (`wing_b_rails_only`): Wing B Rails active (`rail_event_count>0`), Wing A open perception disabled.
  - Arm 3 (`wing_ab_full`): Both Wing A open perception (`open_referring_resolved=True`, `reid_candidate_linked=True`) and Wing B Rails active, with `false_positive_2d_contact=False` across all arms.

---

## 4. Honest Boundaries & Unverified Items (Constitution Principle V)

- **Open-Vocabulary / SAM2 Local Weights**: `OpenReferringProvider` and `OpenReIDProvider` default to `available=False` (`referring_expression_unavailable` / `reid_provider_unavailable`) when open-world weights or sidecars are not mounted on the host. `OpenMaskProvider` uses deterministic local GrabCut/foreground segmentation (`grabcut.v1`) by default and flags `degenerate_ratio > 0.50` as `invalid`.
- **Benchmark Recall/Precision**: The contract, unit, integration, and 3-arm ablation suites verify structural contracts, state-machine invariants, and deterministic/mocked providers. They do **not** constitute real-world open-vocabulary detection recall or Re-ID accuracy claims on an annotated video benchmark.
