# Behavioral & Architectural Invariants: Feature 061

## 1. Tenant & Source Isolation (No Leakage)

- Calling any scoped visual tool (`refer_window`, `reid_compare`, `interact_attribute`, `segment_mask`, `read_frame_text`) with an unowned or non-existent `video_id` / `subject_video_id` / `object_video_id` MUST fail with identical shape (`ok=False, error="not_found", status=404`) and ZERO cross-video fallback to `videos[0]`.
- Coverage writes (`_note_tool_coverage`) and temp files (`ocr_{vid}_...jpg`) MUST strictly match the resolved owned video ID (`source_id`).

## 2. Candidate-Only ReID Invariant (Constitution VI & VIII)

- Cross-source tracklet crop extraction supports `(subject_video_id, subject_track_id/handle)` paired with `(object_video_id, object_track_id/handle)` without requiring LLM-generated float vectors, while ALWAYS preserving:
  - `candidate_only = True`
  - `identity_claim = False`
  - `calibrated = False`
  - `requires_human_review = True`
- Enhanced darkroom artifacts (`enhanced_visual_aid` / `neural_restored`) remain strictly rejected inside `reid_compare` and `segment_mask`.

## 3. Honest Multi-Source Coverage Gate (Constitution V)

- Multi-source coverage checks evaluate each authorized `(source_id, duration_s)` independently.
- Covering `100%` of source A MUST NOT mask `0%` inspected coverage of source B; `_live_completion_evaluator` returns `partial` with explicit `source_id`-tagged missing spans until covered or budget/budget exhaustion honestly triggers declared limitations.

## 4. Declarative Prompt & AST Architecture Rules

- `_system_prompt` MUST describe multi-source boundaries and extended tool capabilities declaratively without imperative sequential recipes combining >=3 core sequence tokens (`motion_map`, `scan`, `dense_frames`, `zoom`) + ordering phrases.
- Cross-turn dynamic context MUST travel in `[RuntimeDynamicContext]` trailing user messages on runtime execution paths (`HarnessRuntime` / `VisualWorkingMemoryProcessor`), preserving byte-identical `messages[0]` prefix hashes across consecutive turns on unchanged static instructions.
- Any edits to AST-fingerprinted symbols (`agent_runtime.py:_make_tools`, `_system_prompt`, `PanoptesAgentRuntime.run`) MUST yield `count_growth=[]`, `domain_boundary_findings=[]`, and `unexpected_findings=[]` before updating `specs/043-unified-investigation-session/contracts/architecture-baseline.json`.
