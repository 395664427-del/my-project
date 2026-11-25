# Feature Specification: Multi-Source Tool Scoping, Context Fairness & KV-Cache Prefix Closure

**Feature Branch**: `kimi/agentic-video-deep-reasoning` (repository single-working-tree convention; see `specs/_registry/README.md`)  
**Created**: 2026-11-25  
**Status**: Active Development  
**Input**: Systematic codebase audit covering tool completeness, multi-video tool scoping, task-based agent planning, per-source completion gating, stratified context governance, cross-turn KV-Cache prefix preservation, and optional upload catalog pre-building.

---

## Clarifications

### Audit Decisions Settled Before Specification

1. **Scope**: Close P0 (multi-video correctness & per-source coverage closure), P1 (multi-source coordination boundaries, non-geometric subagent leasing, per-source fair working memory & assistant message condensation, gated upload catalog pre-building), and P2 (multi-video active tool visibility within single-video `<= 15` budget, cross-turn `[RuntimeDynamicContext]` split out of static `messages[0]`). **Excludes** new DB migrations (`V38` stays free), new `services/embed` sidecars, or full end-to-end live-gateway recall evaluation (which remains external/provisional).
2. **Compatibility**: Single-video callers, existing tool JSON Schemas (additive optional parameters only), existing `reid_compare` cross-source `appearances` and `candidate_only=True, identity_claim=False, requires_human_review=True` invariants, and direct `_system_prompt(scope, ...)` unit test signatures (`include_dynamic_context: bool = True` default) MUST remain backward-compatible.
3. **Catalog Auto-Build Gate**: Wiring upload trigger hooks MUST respect `PANOPTES_CATALOG_AUTO_BUILD` (default `False`) and `PANOPTES_RESUME_LEADER` via `schedule_catalog_autobuild`, run asynchronously/fail-safe without ever blocking or failing HTTP `POST /api/videos` uploads.

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Per-Video Target Scoping Across All Inspection & ReID Tools (Priority: P0)

When an investigation covers two or more videos (`video_ids=["v1", "v2", ...]`), the main ReAct agent can specify `video_id` on **`refer_window`**, **`reid_compare`** (single-video or cross-source `(subject_video_id, object_video_id)` / handle-resolved crops), **`interact_attribute`**, **`segment_mask`**, and **`read_frame_text`**, so every frame decode, crop, coverage record, temporary OCR image, and result payload resolves the requested owned video rather than silently reading or attributing `videos[0]`.

**Why this priority**: Currently these five tools ignore `video_id` and bind `eyes_video` (`video_ids[0]`), silently inspecting frames from video 1 and stamping coverage onto video 1 even when asked about video 2, and colliding on `ocr_{t:.2f}s.jpg`. Cross-source `reid_compare` via `subject_track_id`/`object_track_id` also fails across videos unless the LLM synthesizes raw float embeddings.

**Independent Test**: Construct two synthetic tenant-owned videos `v1` and `v2` (different durations and visual frames); invoke each of the 5 tools targeting `v2`, assert frames come from `v2`, coverage records record `source_id="v2"`, `read_frame_text` writes `v2`-namespaced temp path and returns `video_id="v2"`, and foreign `v_foreign` yields same-shape `not_found` (`404`-equivalent denial) without leaking existence. Also verify cross-source `reid_compare` with `(subject_video_id="v1", object_video_id="v2", subject_track_id="trk_a", object_track_id="trk_b")` via crop extraction & embedding while asserting `candidate_only=True, identity_claim=False`.

**Acceptance Scenarios**:

1. **Given** a multi-video scope with `v1` (20s) and `v2` (40s), **When** `refer_window`, `interact_attribute`, `segment_mask`, or `read_frame_text` is called with `video_id="v2"`, **Then** frame sampling, observation attribution, output `video_id`, and `WorkingSet.coverage_cube` records use `v2` only (`v1` stays untouched).
2. **Given** concurrent `read_frame_text` calls on `v1` and `v2` at `at_s=3.5`, **When** temporary OCR images are materialized under `var_dir/tmp_agent`, **Then** paths include video-specific + unique suffixes so files never overwrite each other.
3. **Given** cross-camera handles or `(subject_video_id="v1", object_video_id="v2")` in a multi-video scope, **When** `reid_compare` runs without raw `appearances` float arrays, **Then** track crops are extracted from each owned source respectively, compared with `candidate_only=True, identity_claim=False, requires_human_review=True`, and foreign sources are dropped via double narrowing.

---

### User Story 2 - Per-Source Completion Gate & Honest Duration Isolation (Priority: P0)

In a multi-video investigation, inspecting `[0, 20s]` of `v1` (20s) does NOT satisfy coverage completeness for an uninspected `v2` (30s), and binding `[v1 (15s), v2 (45s)]` into `scope.context` never overwrites the total or individual video durations solely with `videos[0]`.

**Why this priority**: `_merged_inspected_spans`, `_short_clip_uninspected_gaps`, and `_long_clip_completion_gap` currently pool records from all videos against a single scalar `self._video_duration_s`, letting `v1` inspection hide zero-coverage `v2` and triggering premature `answered` exit.

**Independent Test**: Build a `WorkingSet` with `fingerprints` for `v1` (20s) and `v2` (25s), full `inspected` coverage only on `v1`, zero coverage on `v2`; invoke `_short_clip_uninspected_gaps`, `_long_clip_completion_gap`, and `SessionRuntimeAdapter._live_completion_evaluator`; verify per-source gap attribution flags `v2` `(0.0, 25.0)` while single-source calls remain byte-identical in behavior.

**Acceptance Scenarios**:

1. **Given** a 2-video session where `v1` (20s) is 100% inspected and `v2` (25s) has 0% coverage, **When** the completion evaluator checks visual gaps, **Then** it returns `partial` identifying `v2`'s uninspected interval `(0.0, 25.0)` with explicit source attribution.
2. **Given** `scope.context` with `video_ids=["v1", "v2"]`, **When** `agent_runtime` resolves video metadata, **Then** `scope.context["video_durations"]` records `{id: duration_s}` for every owned source without falsely pinning global duration expectations solely to `videos[0]`, and `SessionRuntimeAdapter` propagates `source_durations`.
3. **Given** single-video tests calling `_short_clip_uninspected_gaps(ws, duration_s, ...)` or `_long_clip_completion_gap(ws, duration_s, ...)`, **When** records come from a single source (or empty `source_id`), **Then** return types and values remain 100% backward-compatible.

---

### User Story 3 - Multi-Source Lease Fairness, Declarative Coordination & Working-Memory Quotas (Priority: P1)

When handling multiple videos or long-running ReAct reasoning, (a) `investigate_source` allocates child budgets via non-geometric `shard_count` instead of `0.5` halving; (b) `_system_prompt` exposes declarative multi-source and auxiliary tool boundaries without fixed-order scripts; and (c) `VisualWorkingMemoryProcessor` guarantees fair per-`source_id` priority memory preservation so later sources cannot crowd out earlier sources, while gently condensing stale verbose `assistant` messages when the active token budget overflows.

**Why this priority**: In multi-camera sessions, 50% lease halving starves sources `3+`; unconstrained global `_pack_priority_memory` drops all camera-1 pins once camera-2..4 run; and unconstrained assistant monologue can consume context window budget while older tool messages are already folded.

**Independent Test**:
1. Invoke `investigate_source` across 3 authorized sources and verify `create_lease` receives `shard_count=3`, awarding ~1/3 remaining budget per source rather than `0.5^k` decay.
2. Call `VisualWorkingMemoryProcessor._pack_priority_memory` with tight `max_chars` containing `[PIN]`/`[NEG]`/`[BOOKMARK]` items from `v1`, `v2`, `v3` heavily weighted toward `v3`, and assert `v1` retains reserved fair quota items.
3. Call `VisualWorkingMemoryProcessor.apply_to_context_window` with oversized stale `assistant` messages and verify older assistant reasoning is condensed under tight `token_budget_target` while the most recent turns stay verbatim.

**Acceptance Scenarios**:

1. **Given** a 3-source session and budget=12 calls, **When** `investigate_source` leases `v1`, **Then** `shard_count=3` yields `floor(12/3)=4` calls (not `6` -> `3` -> `1`).
2. **Given** `v1`, `v2`, `v3` memory entries exceeding `max_chars`, **When** `_pack_priority_memory` packs lines, **Then** every represented `source_id` preserves at least a fair floor of priority items (`[BOOKMARK]` / `[NEG]` / `[PIN]`) before remaining slots fill recency/priority order.
3. **Given** a multi-turn context window overflowing `token_budget_target` due to long intermediate `assistant` reasoning prose, **When** `apply_to_context_window` runs, **Then** stale intermediate `assistant` messages beyond the recent protection window are cleanly condensed while preserving recent turns and all ID pointers.

---

### User Story 4 - Upload-Time Catalog Pre-Build Hook & Honest Readiness (Priority: P1)

Uploading a video triggers the gated asynchronous `schedule_catalog_autobuild` hook (`PANOPTES_CATALOG_AUTO_BUILD`, honoring leader lock & `PANOPTES_RESUME_LEADER`) without blocking or failing `POST /api/videos`, and leaves disabled mode zero-overhead.

**Why this priority**: `schedule_catalog_autobuild` exists and is unit-tested in `catalog/long_video.py`, yet has zero production call sites in `platform/app.py`, leaving `segment_context` / `catalog` dependent on on-demand cold start unless triggered on ingest.

**Independent Test**: Monkeypatch `catalog.long_video.schedule_catalog_autobuild` during `POST /api/videos` with `PANOPTES_CATALOG_AUTO_BUILD=false` and `true`; assert HTTP 201 always succeeds, disabled does no work, enabled invokes async background build with tenant/user/video metadata and tolerates builder exceptions gracefully.

**Acceptance Scenarios**:

1. **Given** `PANOPTES_CATALOG_AUTO_BUILD=false` (default), **When** a user uploads a video via `POST /api/videos`, **Then** upload succeeds (201) with zero unexpected background build work.
2. **Given** `PANOPTES_CATALOG_AUTO_BUILD=true` on the leader replica, **When** a video finishes ingest staging, **Then** `schedule_catalog_autobuild(..., run_async=True)` runs asynchronously in background without delaying HTTP response or surfacing build failure as upload failure.

---

### User Story 5 - Cross-Turn KV-Cache Static Prefix & Multi-Video Tool Visibility (Priority: P2)

Runtime executions keep `messages[0]` (`system_prompt`) immutable across conversation turns by projecting dynamic per-turn runtime blocks (`prior_coverage`, current `page/task/video` `ctx_lines`, conversation `history`) into the trailing `[RuntimeDynamicContext]` user tail block, while `_select_active_tool_names` exposes auxiliary multi-video / coordinate / mask tools accurately on matching prompts without ever exceeding 15 base active tools on plain single-video turns.

**Why this priority**: Keeping `history`, `ctx_lines`, and `coverage_block` inside `system_prompt` (`messages[0]`) invalidates vendor KV prefix caches on every follow-up turn. Moving dynamic blocks into `[RuntimeDynamicContext]` at the tail restores cross-turn KV-Cache hit efficiency.

**Independent Test**: Run `PanoptesAgentRuntime._prepare` across Turn 1 (no history, empty coverage) and Turn 2 (with history and prior coverage) on the same video; verify `prepared_t1.system_prompt == prepared_t2.system_prompt` (`sha256` identical) while `prepared_t2.dynamic_context` carries `[RuntimeDynamicContext]` containing the updated coverage and history, and verify single-video active tool count stays `<= 15`.

**Acceptance Scenarios**:

1. **Given** two consecutive turns on the same attached video(s) with different `history` and `prior_coverage`, **When** runtime constructs `HarnessRequest`, **Then** `system_prompt` (`messages[0]`) SHA-256 hash is 100% identical across turns, and `[RuntimeDynamicContext]` holds dynamic state in the trailing context window.
2. **Given** direct unit calls to `_system_prompt(scope, lang, history, eyes_available=...)` without overriding `include_dynamic_context`, **When** existing tests run, **Then** backward compatibility (`include_dynamic_context=True`) preserves legacy assertions.
3. **Given** a plain single-video query vs. a multi-video comparison query, **When** `_select_active_tool_names` filters tools, **Then** plain single-video stays strictly `<= 15` base tools while multi-video enables `investigate_source`, `reid_compare`, and `memory_recall`.

---

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `refer_window`, `interact_attribute`, `segment_mask`, `read_frame_text`, and `reid_compare` (in `src/panoptes/agent/agent_runtime.py`) MUST accept optional source identifier parameters (`video_id`, and on `reid_compare` additionally `subject_video_id` and `object_video_id`), enforce tenant+user ownership via `repo.get_video`, reject foreign/missing sources with same-shape `not_found`, and bind all frame decoding, output `video_id`, and `_note_tool_coverage(...)` calls exclusively to the resolved target video(s).
- **FR-002**: `_extract_track_crops` and `reid_compare` MUST support cross-video handle/tracklet crop comparison using per-source resolved videos (`(subject_video_id or vid)` and `(object_video_id or vid)` or source inferred from `target_handle` resolution without locking `expected_source_id` to `eyes_video` in multi-video scopes), preserving `candidate_only=True`, `identity_claim=False`, `calibrated=False`, `requires_human_review=True`, and darkroom `EnhancedEvidenceRole` rejection gates.
- **FR-003**: `read_frame_text` MUST materialize temporary OCR frame images under unique per-video paths (`ocr_{vid}_{at:.2f}s_{uid}.jpg`) so concurrent multi-video reads never collide, and emit resolved `video_id` in both response payload and coverage record.
- **FR-004**: `_prepare` and scope assembly in `agent_runtime.py` MUST populate `scope.context["video_durations"] = {vid: duration_s, ...}` for every accessible attached video, avoid silently equating aggregate multi-video durations with `videos[0]`, and propagate `source_durations` to `SessionRuntimeAdapter`.
- **FR-005**: `_merged_inspected_spans`, `_short_clip_uninspected_gaps`, `_long_clip_completion_gap`, and `SessionRuntimeAdapter._live_completion_evaluator` (`src/panoptes/agent/session/runtime.py`) MUST partition `WorkingSet.coverage_cube["records"]` by `source_id` and compare each known source against its own duration (`source_durations.get(sid)` or `fingerprint.duration_s`), failing closed (`partial`) whenever any authorized source remains uninspected while keeping single-source signatures and return formats unchanged.
- **FR-006**: `investigate_source` (`agent_runtime.py`) MUST calculate `shard_count = max(1, len(authorized_sources))` (using at least 2 when multi-source scope is active or counting remaining uninvestigated authorized sources) and pass `shard_count` into `SubagentRail.create_lease(...)` so sibling sub-investigations receive linear `1/N` quota allocation instead of geometric `0.5^k` starvation.
- **FR-007**: `_system_prompt` (`agent_runtime.py`) MUST include concise, declarative multi-source coordination and extended primitive boundary hints (strictly passing `scripts/check_session_architecture.py` `fixed_prompt_tool_sequence` and zero-domain-leak rules).
- **FR-008**: `VisualWorkingMemoryProcessor` (`src/panoptes/agent/harness/visual_working_memory.py`) MUST annotate rendered `[PIN]` and `[NEG]` lines with canonical `source_id` metadata (`src=<source_id>`) when known, enforce per-`source_id` fair minimum reservation inside `_pack_priority_memory` before filling spare character budget, and fold/condense older oversized `assistant` messages beyond recent protection window in `apply_to_context_window` when `tokens_before > token_budget_target`.
- **FR-009**: `POST /api/videos` (`src/panoptes/platform/app.py`) MUST invoke `catalog.long_video.schedule_catalog_autobuild(..., run_async=True)` after local staging succeeds, guarded strictly by `settings.catalog_auto_build` and `settings.resume_leader` and catching all errors into server logs so HTTP `201` upload responses are never blocked or aborted.
- **FR-010**: `_system_prompt` MUST support `include_dynamic_context: bool = True` plus helper `_dynamic_runtime_context_block(scope, lang, history)`; runtime execution paths (`PanoptesAgentRuntime._prepare`, `PanoptesAgentRuntime.run`, `SessionRuntimeAdapter.run`, `HarnessRuntime._build_agent`) MUST keep cross-turn dynamic blocks (`coverage_block`, changing `ctx_lines`, conversation `history`) out of `messages[0]` and deliver them inside trailing `[RuntimeDynamicContext]` user context (preserving exact `messages[0]` SHA-256 invariance across turns).
- **FR-011**: `_select_active_tool_names` (`agent_runtime.py`) MUST preserve single-video active base tool count strictly `<= 15`, while exposing multi-source coordination (`investigate_source`, `reid_compare`, `memory_recall`) when multiple sources are bound and expanding multi-source regex/descriptor discovery cleanly.
- **FR-012**: All new user-visible strings (error messages, completion gap summaries, memory folding reasons) MUST include paired `zh`/`en` entries passing `scripts/check_i18n.py --check`.

### Key Entities

- **SourceDurationMap**: Mapping `{source_id: duration_s}` projected from attached accessible video rows and `WorkingSet.fingerprints`, carried through `scope.context["video_durations"]` and `SessionRuntimeAdapter._source_durations`.
- **PerSourceGapReport**: Per-source coverage gap evaluation emitted when multi-source completion checks run, identifying `source_id`, uninspected `(t_start, t_end)` intervals, and bilingual shortfall descriptions.
- **RuntimeDynamicContextBlock**: Trailing `UserMessage` section prefixed with `[RuntimeDynamicContext]` carrying cross-turn mutable `prior_coverage`, current `ctx_lines`, and bounded conversation history outside immutable `messages[0]`.

---

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In multi-video tenant isolation tests covering `refer_window`, `reid_compare`, `interact_attribute`, `segment_mask`, and `read_frame_text`, **100%** (5/5) resolve the requested owned `video_id`, isolate coverage `source_id`, avoid temp filename collisions, and return same-shape `not_found` for unowned videos.
- **SC-002**: Cross-source `reid_compare` succeeds on owned `(v1, v2)` tracklet crops without raw float arrays while maintaining **100%** adherence to `candidate_only=True`, `identity_claim=False`, `requires_human_review=True`.
- **SC-003**: Multi-video completion evaluation flags uninspected intervals on every untouched source even when `v1` is 100% covered (**100%** detection on offline fixture matrix).
- **SC-004**: `investigate_source` across `N >= 3` authorized sources distributes child budgets monotonically/linearly via `shard_count >= N` rather than `0.5^k` decay (3rd child retains `>= floor(B/N)` calls instead of `< 15%`).
- **SC-005**: Under constrained memory packing (`max_chars` < total memory cards), multi-source `[PIN]`/`[NEG]`/`[BOOKMARK]` packing retains at least 1 high-priority item per represented source instead of allowing one verbose source to evict earlier sources (**100%** multi-source retention).
- **SC-006**: Cross-turn `_prepare` produces identical `sha256(system_prompt)` across Turn 1 and Turn 2 on identical video scope while still delivering dynamic `prior_coverage` and `history` via `[RuntimeDynamicContext]`.
- **SC-007**: `PANOPTES_CATALOG_AUTO_BUILD=false` adds zero background build invocations on upload, and `=true` invokes `schedule_catalog_autobuild(..., run_async=True)` cleanly with HTTP 201 preserved even if background builder fails.
- **SC-008**: Single-video base active tool count stays strictly `<= 15`, and all four repository gates (`ruff`, `check_i18n`, `dispatch_fingerprint`, `check_session_architecture --check --tree WORKTREE` with `count_growth=[]`) pass.
- **SC-009** *(provisional / external pending)*: Real-gateway multi-camera video E2E quality & KV prefix cache latency savings remain marked `pending_real_gateway` until run against live vendor gateways and multi-camera test footage.
