# Validation Report: 045 Dynamic Visual Harness (`045-dynamic-visual-harness`)

**Date**: 2026-11-17
**Branch**: `kimi/agentic-video-deep-reasoning`
**Status**: Code, Unit, Contract & Live Local-HTTP `openjiuwen.ReActAgent` Mechanism Verified (Real Cloud Model Comparative Ablation & Independent Annotated GT Evaluation Pending)

---

## 1. Executive Summary

`045-dynamic-visual-harness` implements the dual-wing upgrade on top of `043-unified-investigation-session`:

1. **Wing A — Open Visual Perception Primitives**:
   - `refer_window` / `refer_object` ([`src/panoptes/agent/tools/refer.py`](../../src/panoptes/agent/tools/refer.py), [`src/panoptes/providers/open_referring.py`](../../src/panoptes/providers/open_referring.py)): Open-vocabulary text-phrase and reference-crop grounding (`ReferringTargetResult`), failing closed with `referring_expression_unavailable` (`available=False`) when no external detector sidecar is configured (never guessing closed COCO-80 labels).
   - `reid_extract` / `reid_compare` ([`src/panoptes/agent/tools/reid.py`](../../src/panoptes/agent/tools/reid.py), [`src/panoptes/providers/open_reid.py`](../../src/panoptes/providers/open_reid.py)): L2-normalized crop appearance embedding extraction with optional CPU `Siglip2OnnxEmbedder` (`calibrated=False`, rejects non-image payloads) while defaulting fail-closed (`reid_provider_unavailable`) when unconfigured; strictly enforces `candidate_only=True`, `identity_claim=False`, and `Relation(relation_type="appearance_candidate")`.
   - `interact_attribute` ([`src/panoptes/agent/tools/interaction.py`](../../src/panoptes/agent/tools/interaction.py)): Fine-grained subject-object interaction & attribute evaluation (`InteractionAttributionResult`), enforcing `status="direction_only_no_actor"` with `actor_candidate_ids=[]` under multi-actor occlusion, computing direction reversals strictly per continuous track (`counting.py`), and blocking `physical_contact_confirmed=True` on pure 2D bounding-box overlap (`bbox_iou > 0`).
   - `segment_mask` ([`src/panoptes/agent/tools/mask.py`](../../src/panoptes/agent/tools/mask.py), [`src/panoptes/providers/open_mask.py`](../../src/panoptes/providers/open_mask.py)): Runs genuine pixel `cv2.grabCut` + contour polygon distance (`min_contour_gap_px`) on real images; when segmentation fails or uniform/missing image input falls back to a bounding box (`bbox_proxy.v1`), it explicitly flags `is_bbox_proxy=True`, `validity="invalid"`, and `invalid_reason_code="bbox_proxy_not_pixel_mask"`, and flags `degenerate_ratio > 0.50` as `invalid` (`mask_degenerate_ratio_exceeded`).

2. **Wing B — Live `openjiuwen` Dynamic Workflow Rails, ContextEngine Memory & Closed-Loop Verification**:
   - `VisualWorkingMemoryContextProcessor` & `VisualWorkingMemoryProcessor` ([`src/panoptes/agent/harness/visual_working_memory.py`](../../src/panoptes/agent/harness/visual_working_memory.py)): Registered with `openjiuwen.core.context_engine.ContextEngine` and wired into `HarnessRuntime` so live `ContextWindow` objects actually fold older `ToolMessage` payloads into `[FOLDED_TOOL]` (retaining `tool_call_id` + `ArtifactRef`/`SourceFrameLocator` pointers), inject `[VisualWorkingMemory]` pinned state, and redact retracted terms immediately.
   - Live `TaskPlanningRail`, `TaskCompletionRail`, `SkillUseRail`, and `SubagentRail` ([`src/panoptes/agent/harness/rails/`](../../src/panoptes/agent/harness/rails/)): Registered into `openjiuwen.ReActAgent` inside `HarnessRuntime._build_agent`; `RailTraceEmitter` writes `panoptes.trace_event@1` (`revised`) rows into SQLite `agent_run_events` **only after** verifying actual `PromptBuilder` mutation, `ctx.push_steering(...)` delivery (`has_pending_steering()`), or live `ContextWindow` mutation (no pre/post fabricated telemetry).
   - Closed-Loop Verification & Entry Wiring ([`src/panoptes/agent/session/graph_builder.py`](../../src/panoptes/agent/session/graph_builder.py), [`src/panoptes/agent/session/runtime.py`](../../src/panoptes/agent/session/runtime.py), [`src/panoptes/agent/session/service.py`](../../src/panoptes/agent/session/service.py), [`src/panoptes/agent/core.py`](../../src/panoptes/agent/core.py), [`src/panoptes/agent/cli.py`](../../src/panoptes/agent/cli.py)):
     - CLI `agent ask|plan` and HTTP `/api/agent/chat` both route video turns to `SessionRuntimeAdapter` via `agent_runtime.try_build_session_turn_runner`.
     - Answers are decomposed into proposition-level `Claim`/`Citation`/verification records scoped to matching observation windows (`build_turn_evidence_graph`); `q_turn_1` stays open unless ALL propositions pass four-layer review without reopens.
     - Verification policy (`043.claim-policy@1`, `independent_verification_required=True` default) is aligned across `core.py`, `graph_builder.py`, and `review_adjudication.py`, and explicit contract overrides (`independent_required=False`) are honored.
     - Verification rejections (`content_unsupported` / `reasoning_unsupported`, etc.) feed structured `[VERIFICATION_REOPEN]` directives back into the **same** `InvestigationSession` and `ReActAgent` (`SessionTurnContext.reopen_feedback`) rather than blindly re-running or accepting unverified claims.
     - `reconcile_verified_answer_body` guarantees failed/unreviewed propositions (`body_eligible=False`) are never presented inside verified body prose.

---

## 2. Mechanism & Contract Verification Matrix (Offline & Local-HTTP `ReActAgent`)

> All items below are **mechanism, contract, isolation, and local HTTP `openjiuwen.ReActAgent` loop tests** — not real-world cloud-model accuracy or annotated GT benchmarks.

| Criterion | Mechanism Verified | Suite | Result |
| --- | --- | --- | --- |
| `SC-001` | Open referring fails closed (`referring_expression_unavailable`) when unconfigured; accepts provider schema without COCO substitution | `tests/contract/test_wing_a_schemas.py`, `tests/unit/session/test_refer_tool.py` | **PASS (Mechanism)** |
| `SC-002` | Genuine `cv2.grabCut` pixel masks on textured frames; `bbox_proxy.v1` flagged `invalid` (`bbox_proxy_not_pixel_mask`); per-track reversals; no false 2D contact | `tests/unit/session/test_interaction_tool.py`, `tests/unit/session/test_segment_mask_tool.py`, `tests/unit/test_count_instances.py` | **PASS (Mechanism)** |
| `SC-003` | Re-ID defaults fail-closed; optional SigLIP2 ONNX returns `calibrated=False`, `candidate_only=True`, `identity_claim=False` even at `cosine=1.0` | `tests/unit/session/test_reid_tool.py`, `tests/unit/session/test_045_security_boundaries.py` | **PASS (Mechanism)** |
| `SC-004` | Live HTTP `openjiuwen.ReActAgent` executes prompt injection (`PromptBuilder`), `[STEERING]` reopen (`TaskCompletionRail`), targeted `[VERIFICATION_REOPEN]` re-observation, and body-vs-Claim reconciliation | `tests/unit/session/test_harness_rails.py`, `tests/integration/test_dynamic_workflow_backtrack.py`, `tests/unit/session/test_proposition_verification_body.py`, `tests/integration/test_session_verification_reopen_e2e.py` | **PASS (Local-HTTP Loop)** |
| `SC-005` | Live `VisualWorkingMemoryContextProcessor` folds older `ToolMessage`s (`[FOLDED_TOOL]`), retains 100% of pinned artifact pointers in `ContextWindow`, and evicts retracted claims | `tests/unit/session/test_visual_working_memory.py`, `tests/integration/test_visual_working_memory_long_horizon.py`, `tests/integration/test_dynamic_workflow_backtrack.py` | **PASS (Mechanism)** |
| `SC-006` | `SubagentRail` cross-tenant/user/source requests rejected with uniform `404`; `SkillUseRail` rejects write/override keys | `tests/integration/test_subagent_rail_isolation.py`, `tests/unit/session/test_045_security_boundaries.py` | **PASS (Mechanism)** |

---

## 3. Three-Arm Mechanism Comparison Harness (Local HTTP Server — Not Real Gateway Ablation)

- `tests/integration/test_045_ablation_harness.py` executes `HarnessRuntime` (`openjiuwen.ReActAgent`) against an in-process mock OpenAI HTTP endpoint and SQLite `041` trace store across the three arms (`baseline_no_rails`, `wing_b_rails_only`, `wing_ab_full`):
  - `baseline_no_rails`: 0 `rail_trace` rows emitted into `041`, Wing A open perception disabled.
  - `wing_b_rails_only`: real HTTP prompt mutation + live `ContextWindow` folding + `[STEERING]` reopen (`rail_trace` persisted only after verified `openjiuwen` mutations), Wing A disabled.
  - `wing_ab_full`: Wing A open perception + live Wing B Rails/Memory active simultaneously.
- Because `test_045_ablation_harness.py` uses deterministic HTTP responses, it **proves control-plane / context-plane wiring only** and does **not** measure real-model accuracy or token/cost Pareto trade-offs.

---

## 4. Honest Boundaries & Pending Real-Model Evidence (Constitution Principle V)

- **Workspace Gateway / Media State**: Inspection of `var/panoptes.db` in this workspace confirmed `model_profiles=[]`, `model_configs=[]`, and `videos=[]` (no configured model gateway profile or acceptance media is present in this environment).
- **Historical Claim Demotion**: Any unpersisted single-session gateway note cited before raw trajectory/media hash/git version/all-attempt persistence is **not** acceptance proof and cannot ground SC pass rates.
- **Pending Acceptance Work**:
  1. Real-model closed-loop & backtrack runs on an annotated multi-proposition/backtrack evaluation set (recording full `041` raw trajectories, SHA-256 media hashes, git revision, producer/reviewer model IDs, and ALL attempts including failures).
  2. Real-model 3-arm comparative ablation (`baseline_no_rails` vs `wing_b_rails_only` vs `wing_ab_full`) reporting task accuracy, temporal error, verification rejection/re-evidence recovery rate, and token/latency cost side by side.
  3. External open-vocabulary detector sidecar (`OpenReferringProvider`), calibrated appearance Re-ID weights (`OpenReIDProvider`), and SAM2 weights (`OpenMaskProvider`) remain unmounted in the default environment (`available=False` / fail-closed).
