# Specification Quality Checklist: Multi-Source Tool Scoping, Context Fairness & KV-Cache Prefix Closure

**Purpose**: Verify specification completeness, audit closure, constitution compliance, and implementability before coding begins.  
**Created**: 2026-11-25  
**Feature**: [spec.md](../spec.md)

## Spec Kit Completeness

- [x] Pre-registered `061-multisource-tool-context-closure` in `specs/_registry/README.md` before creating directory
- [x] `.specify/feature.json` updated to `specs/061-multisource-tool-context-closure`
- [x] Zero `[NEEDS CLARIFICATION]` markers remain
- [x] No new DB migration slot claimed (`V38` preserved untouched)
- [x] Every User Story has clear Priority (`P0`/`P1`/`P2`) and independent test definition
- [x] Functional Requirements (`FR-001`–`FR-012`) map 1:1 to verified root causes in code
- [x] Success Criteria (`SC-001`–`SC-009`) separate deterministic offline checks from `pending_real_gateway` (`SC-009`)

## Systematic Audit Closure Mapping

- [x] **Tool Scoping Leak**: `refer_window`, `reid_compare`, `interact_attribute`, `segment_mask`, `read_frame_text` bind explicit/inferred `video_id` instead of `eyes_video` (`FR-001`–`FR-003`)
- [x] **Cross-Source ReID Crop Support**: `reid_compare` supports cross-source tracklet crop extraction & embedding while enforcing `candidate_only=True`, `identity_claim=False`, `requires_human_review=True` (`FR-002`)
- [x] **Per-Source Completion & Duration Isolation**: `_merged_inspected_spans`, `_short_clip_uninspected_gaps`, `_long_clip_completion_gap`, `_live_completion_evaluator`, `scope.context["video_durations"]` isolate coverage per `source_id` (`FR-004`, `FR-005`)
- [x] **Subagent Lease Quota Starvation**: `investigate_source` passes non-geometric `shard_count` into `SubagentRail.create_lease` (`FR-006`)
- [x] **Multi-Source Context Fairness & Assistant Folding**: `VisualWorkingMemoryProcessor._pack_priority_memory` reserves per-`source_id` quota and `apply_to_context_window` condenses oversized stale `assistant` messages (`FR-008`)
- [x] **Upload Catalog Auto-Build Hook**: `POST /api/videos` wires `schedule_catalog_autobuild` strictly behind `PANOPTES_CATALOG_AUTO_BUILD` (`FR-009`)
- [x] **Cross-Turn KV-Cache Prefix Split**: Dynamic `prior_coverage`/`ctx_lines`/`history` move out of runtime `messages[0]` into `[RuntimeDynamicContext]` (`FR-010`)
- [x] **Single-Video Budget Cap & Architecture Hygiene**: Base single-video active tool count `<= 15`, declarative `_system_prompt` (`fixed_prompt_tool_sequence` clean), paired `zh`/`en` (`FR-007`, `FR-011`, `FR-012`)
