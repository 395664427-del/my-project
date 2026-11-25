# Tasks: Multi-Source Tool Scoping, Context Fairness & KV-Cache Prefix Closure

**Input**: Design documents from `/specs/061-multisource-tool-context-closure/`  
**Prerequisites**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/](./contracts/)

**Organization**: Organized by Phase & User Story (`US1`–`US5`) with test tasks preceding implementation fixes where feasible. Zero new DB migrations (`V38` stays free).

---

## Phase 1: Setup & Pre-Flight Validation

- [x] **T001** Validate Spec 061 prerequisites & JSON Schema (`check-prerequisites.sh --json --require-spec --include-tasks`, schema parse check)
- [x] **T002** Baseline check on impacted existing test files (`tests/unit/test_eyes_tools.py`, `tests/unit/test_kv_cache_and_budget_054.py`, `tests/unit/test_full_duration_gate_and_tier.py`, `tests/contract/test_memory_recall_tool.py`)

---

## Phase 2: US1 (P0) — Per-Video Tool Scoping & Cross-Source ReID Crop Support

**Goal**: Eliminate first-video hardcoding across `refer_window`, `reid_compare`, `interact_attribute`, `segment_mask`, and `read_frame_text`; prevent OCR temp-file races; enable cross-source ReID crop comparisons without violating `candidate_only=True`.

- [x] **T003** [P] [US1] Author multi-video scoping & cross-source ReID tests in `tests/unit/test_multisource_tool_context_061.py` covering `video_id="v2"`, `v_foreign` same-shape 404, concurrent `read_frame_text` temp path isolation, and cross-video `(subject_video_id, object_video_id)` / handle ReID
- [x] **T004** [US1] Update `TOOL_SPECS` parameter guidance & schema documentation in `src/panoptes/agent/harness/specs.py` for `refer_window`, `reid_compare`, `interact_attribute`, `segment_mask`, `read_frame_text`
- [x] **T005** [US1] Add tenant-checked `_resolve_target_video` helper in `src/panoptes/agent/agent_runtime.py` (`_make_tools`) and fix `refer_window`, `interact_attribute`, `segment_mask`, and `read_frame_text` (per-video sampling, `video_id` payload attribution, `_note_tool_coverage`, unique `ocr_{vid}_{at:.2f}s_{uid}.jpg`)
- [x] **T006** [US1] Refactor `_extract_track_crops` and `reid_compare` in `src/panoptes/agent/agent_runtime.py` to support optional `video_id` / `subject_video_id` / `object_video_id` and cross-source handle resolution while keeping `appearances` compatibility and `candidate_only=True, identity_claim=False, calibrated=False, requires_human_review=True`

---

## Phase 3: US2 (P0) — Per-Source Completion Gate & Honest Duration Isolation

**Goal**: Partition coverage tracking & completion evaluation cleanly per `source_id` and preserve multi-video `video_durations` across `agent_runtime.py` and `session/runtime.py`.

- [x] **T007** [P] [US2] Add unit & integration test cases in `tests/unit/test_multisource_tool_context_061.py` and `tests/integration/test_multisource_closure_061.py` verifying that covering `v1` 100% still flags untouched `v2` `(0.0, dur_v2)` as `partial`
- [x] **T008** [US2] Populate `scope.context["video_durations"] = {vid: duration_s}` for all accessible sources in `src/panoptes/agent/agent_runtime.py` and wire `source_durations` into `SessionRuntimeAdapter`
- [x] **T009** [US2] Update `_merged_inspected_spans`, `_short_clip_uninspected_gaps`, `_long_clip_completion_gap`, and `SessionRuntimeAdapter._live_completion_evaluator` in `src/panoptes/agent/session/runtime.py` for per-`source_id` evaluation with full single-source backward compatibility

---

## Phase 4: US3 (P1) — Non-Geometric Leases, Declarative Prompt Boundaries & VWM Fairness

**Goal**: Prevent `0.5^k` subagent quota starvation, add declarative multi-source coordination hints, guarantee per-`source_id` fair memory packing, and fold oversized stale `assistant` messages under overflow.

- [x] **T010** [P] [US3] Add tests in `tests/unit/test_multisource_tool_context_061.py` for: (a) 3-source `investigate_source` `shard_count >= 3`; (b) VWM per-source minimum reservation under tight `max_chars`; (c) stale `assistant` condensation under `token_budget_target` overflow
- [x] **T011** [US3] Update `investigate_source` in `src/panoptes/agent/agent_runtime.py` to pass non-geometric `shard_count` into `SubagentRail.create_lease`
- [x] **T012** [US3] Add declarative multi-source & extended tool coordination boundaries in `_system_prompt` (`src/panoptes/agent/agent_runtime.py`), strictly respecting `fixed_prompt_tool_sequence` AST rules (`check_session_architecture.py`)
- [x] **T013** [US3] Add `src=<source_id>` tags on `[PIN]`/`[NEG]` blocks, per-source fair round-robin quota packing in `_pack_priority_memory`, and bounded stale `assistant` condensation in `apply_to_context_window` (`src/panoptes/agent/harness/visual_working_memory.py`)

---

## Phase 5: US4 (P1) — Gated Upload Catalog Pre-Build Hook

**Goal**: Invoke `schedule_catalog_autobuild` safely on upload when `PANOPTES_CATALOG_AUTO_BUILD=true` without blocking or failing `POST /api/videos`.

- [x] **T014** [P] [US4] Add integration tests in `tests/integration/test_multisource_closure_061.py` verifying disabled no-op, enabled async scheduling, and exception-resilient HTTP 201 upload behavior
- [x] **T015** [US4] Wire fail-safe asynchronous `schedule_catalog_autobuild` invocation after local upload staging in `src/panoptes/platform/app.py`

---

## Phase 6: US5 (P2) — Cross-Turn KV-Cache Prefix Split & Tool Visibility

**Goal**: Separate cross-turn mutable `[RuntimeDynamicContext]` from static `messages[0]` on runtime paths while preserving backward compatibility for standalone `_system_prompt` calls and keeping single-video `<= 15` base cap.

- [x] **T016** [P] [US5] Add KV-Cache Turn 1 vs Turn 2 prefix invariance test and multi-video vs single-video active tool count (`<= 15`) tests in `tests/unit/test_multisource_tool_context_061.py`
- [x] **T017** [US5] Implement `include_dynamic_context: bool = True` + `_dynamic_runtime_context_block` in `src/panoptes/agent/agent_runtime.py`; route `dynamic_context` through `HarnessRequest` / `HarnessRuntime` / `VisualWorkingMemoryProcessor` / `SessionRuntimeAdapter` into trailing `[RuntimeDynamicContext]` user context (`src/panoptes/agent/agent_runtime.py`, `src/panoptes/agent/harness/runtime.py`, `src/panoptes/agent/harness/visual_working_memory.py`, `src/panoptes/agent/session/runtime.py`)
- [x] **T018** [US5] Refine `_select_active_tool_names` (`src/panoptes/agent/agent_runtime.py`) multi-video awareness while asserting single-video base tool count `<= 15`

---

## Phase 7: Polish, Repository Gates & Spec Closure

- [x] **T019** [P] Run targeted `061` + impacted suites (`test_multisource_tool_context_061.py`, `test_multisource_closure_061.py`, `test_eyes_tools.py`, `test_inspection_primitives_059.py`, `test_kv_cache_and_budget_054.py`, `test_full_duration_gate_and_tier.py`, `test_memory_recall_tool.py`)
- [x] **T020** Run full `tests/unit tests/contract` suite and `ruff check src tests`
- [x] **T021** Run repository hard gates (`check_i18n.py --check`, `dispatch_fingerprint.py --check`, `check-secrets.sh`, `check_session_architecture.py --check --tree WORKTREE --json`); confirm `count_growth=[]` & zero unexpected findings, review AST symbol hash updates in `specs/043-unified-investigation-session/contracts/architecture-baseline.json`, and re-run `--check --tree WORKTREE` to exit `0`
- [x] **T022** Archive verified outcomes & honest `pending_real_gateway` disclosures in `specs/061-multisource-tool-context-closure/validation.md`, tick completed items in `tasks.md`, and update `specs/_registry/README.md`
