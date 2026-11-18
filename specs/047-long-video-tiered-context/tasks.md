# Tasks: 通用长视频三源唯一时基、五级分层上下文与可进化底座（`047-long-video-tiered-context`）

**Input**: Design documents from `/specs/047-long-video-tiered-context/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/`, `quickstart.md`

**Organization**: Tasks are grouped by user story so each phase is independently implementable and verifiable. TDD tests are written first to confirm red-to-green transitions.

---

## Phase 1: Setup & Governance Guardrails

- [ ] T001 Register `047-long-video-tiered-context` schema contract validation fixture helpers in `tests/contract/test_047_contracts.py` covering `contracts/timebase-ingest.schema.json`, `contracts/tiered-context.schema.json`, and `contracts/learning-and-recompute.schema.json`
- [ ] T002 [P] Add bilingual zh/en error, provenance, eviction, invalidation, and learning-approval messages in `src/panoptes/i18n/strings.py` (parity checked by `scripts/check_i18n.py --check`)

---

## Phase 2: Foundational (Database Migration `V33` & Shared Contracts)

**⚠️ CRITICAL**: Must complete before User Stories 3–5 persistence layers run. (`V32` stays reserved for `045`.)

- [ ] T003 Add idempotent migration block `V33` (`long_video_spine_nodes`, `correction_invalidations`, `learning_candidates`, `scene_skill_bindings` + tenant+user indexes) with SQLite/PostgreSQL parity in `src/panoptes/platform/migrations.py`
- [ ] T004 [P] Add migration schema & tenant+user isolation unit tests for `V33` tables in `tests/unit/test_migrations_v33_long_video.py`

**Checkpoint**: `V33` schema & bilingual string keys ready; all US phases can run independently against their contracts.

---

## Phase 3: User Story 1 - 长视频无损归一化入库与三源唯一时基校准 (Priority: P1) 🎯 MVP

**Goal**: Eliminate the 2.94× container FPS / dual-duration mismatch across MPEG-PS, broken audio, and VFR streams, and enable seamless browser Range seeking + unified frame alignment.

**Independent Test**: Upload both an MPEG-PS stream with broken `mp2` audio disguised as `.mp4` and a VFR true MP4; verify lossless faststart normalization with explicit provenance, clean timeout error handling, and `< 0.1s` agreement across probe, frame extraction, and fixed pipelines.

### Tests for User Story 1

- [ ] T005 [P] [US1] Write contract & unit tests for tri-source PTS cross-check (`measured_packet_pts`, `vfr=true` when `abs(eff_fps-header_fps)/eff_fps > 0.02`, `TimeoutExpired` -> 422, gap discontinuities) in `tests/unit/test_tri_source_timebase.py`
- [ ] T006 [P] [US1] Write integration test for MPEG-PS & broken `mp2` stream-copy normalization (`source_container=mpeg-ps`, `audio_status=dropped_broken`, browser `video/mp4` streaming & exact `< 0.1s` probe vs CV alignment) in `tests/integration/test_ingest_normalization_and_probe.py`

### Implementation for User Story 1

- [ ] T007 [US1] Implement lossless container inspection, `ffmpeg -c:v copy -movflags +faststart` remuxing, and broken-audio `-an` fallback with provenance metadata in `src/panoptes/media/normalize.py`
- [ ] T008 [US1] Upgrade `probe()` & `_parse_fps()` in `src/panoptes/media/probe.py` to extract packet `pts_time`, run 3-source reconciliation (`pts_us` + `stream_duration_s` + `n_frames`), catch `subprocess.TimeoutExpired` into `VideoProbeError`, and instantiate `TimeBase.from_pts_us` for VFR streams
- [ ] T009 [US1] Persist measured `vfr_json`, `timebase_source`, and drift records into `V25 timebases` in `src/panoptes/catalog/timebase_stage.py`
- [ ] T010 [P] [US1] Remove `cv2.CAP_PROP_FPS` / `cv2.CAP_PROP_FRAME_COUNT` duration computation and consume unified `VideoProfile` / `TimeBase` in `src/panoptes/pipeline/stats_pipeline.py`
- [ ] T011 [P] [US1] Remove `cv2.CAP_PROP_FPS` / `cv2.CAP_PROP_FRAME_COUNT` duration computation and consume unified `VideoProfile` / `TimeBase` in `src/panoptes/pipeline/zone_pipeline.py`
- [ ] T012 [US1] Wire `normalize_media` and real MIME probing + provenance recording + timeout cleanup into `/api/videos/upload` and video streaming endpoints in `src/panoptes/platform/app.py` (depends on T007, T008)

**Checkpoint**: User Story 1 completes SC-001 (`videoTest` 22 MPEG-PS + VFR files playable and aligned within `< 0.1s`).

---

## Phase 4: User Story 2 - 分片冷建档固化缓存与多轮问题增量复用 (Priority: P1) 🎯 MVP

**Goal**: Wire resumable 300s+overlap chunked BUILD (`LongVideoCatalog` + `stitch_stage`) into the live platform root, materialize L1 artifacts keyed by the 7-item fingerprint, enable multi-question incremental reuse, and close `001:T101` + `043:T117–T118` + unified capability limits without silent reroutes.

**Independent Test**: Run 30-min chunked BUILD, interrupt mid-way, resume with zero recomputation of completed chunks, then ask 3 distinct open-ended questions reusing L1 artifacts cleanly (`indexed` blocked from satisfying negative semantic claims).

### Tests for User Story 2

- [ ] T013 [P] [US2] Write integration test verifying `app.py` `long_video_catalog_factory` default wiring, chunked BUILD interrupt/resume zero-recompute, and boundary `stitch_stage` continuity uncertainty flags in `tests/integration/test_long_video_catalog_platform_wiring.py`
- [ ] T014 [P] [US2] Write unit tests verifying capability catalog consistent `max_duration_min` + chunk strategy declaration (`001:T101`) and removal of silent `indoor_public -> zone_intrusion` fallback in `tests/unit/test_long_video_capabilities_and_no_silent_reroute.py`

### Implementation for User Story 2

- [ ] T015 [US2] Implement production `long_video_catalog_factory` wiring chunked L1 artifact persistence (`300s + 10s overlap` with `stitch_stage.py` cross-chunk tracklet continuity & `measured_decode` origin) in `src/panoptes/catalog/long_video.py` and `src/panoptes/media/long_video.py`
- [ ] T016 [US2] Inject `long_video_catalog_factory` into `mount_investigations_api(...)` inside `create_app()` in `src/panoptes/platform/app.py` and surface BUILD/QUERY progress
- [ ] T017 [P] [US2] Close `001:T101` chunked strategy & honest max-analyzable duration declaration in `src/panoptes/pipeline/p0_profile.py` and `src/panoptes/platform/capabilities_api.py`
- [ ] T018 [P] [US2] Remove silent `indoor_public` full-frame monitoring fallback in `src/panoptes/scenario/packs/_reroutes.py` and enforce explicit `capability_gap` response in `src/panoptes/platform/agent_api.py`
- [ ] T019 [US2] Wire incremental L1 artifact & fingerprint-matched observation reuse into `SessionRuntimeAdapter` / `SessionCatalog` while preserving `indexed != semantic` gate (`FR-007`) in `src/panoptes/agent/session/runtime.py` and `src/panoptes/agent/agent_runtime.py`

**Checkpoint**: User Story 2 completes SC-002 & SC-003 (resumable L1 cold-build + zero-redecode multi-question reuse).

---

## Phase 5: User Story 3 - 五级分层上下文引擎与定量唯一权威 (Priority: P1) 🎯 MVP

**Goal**: Implement L0–L4 tiered context assembly (`MacroSpineNode` generation `< 3K tokens`, L1 ledger quantitative authority lock, L4 image payload eviction on subsequent turns, right/left censoring tags, and multi-source `SubagentRail` L2 aggregation) with zero `handle_turn` dispatch growth.

**Independent Test**: Run 5 consecutive cross-window turns on a 30+ min video: verify compacted `l2_spine` under token ceiling, turn 5 payload contains zero stale multi-frame images from turns 1–4 (only pointers), and numeric answers match L1 ledger outputs verbatim including `left_censored`/`right_censored` counts.

### Tests for User Story 3

- [ ] T020 [P] [US3] Write unit tests for `MacroSpineNode` compression determinism, token cap, censoring state separation (`left_censored`/`right_censored`), and L4 image-history eviction in `tests/unit/session/test_five_tier_context_eviction.py`
- [ ] T021 [P] [US3] Write multi-turn & multi-camera `SubagentRail` isolation integration test ensuring L1 quantitative authority cannot be overridden by L2/L3 summaries in `tests/integration/test_tiered_context_authority_and_multisource.py`

### Implementation for User Story 3

- [ ] T022 [US3] Implement deterministic L1-to-L2 `MacroSpineNode` aggregator (time buckets + activity waves + censoring counts + quality flags + V33 persistence) in `src/panoptes/catalog/spine.py`
- [ ] T023 [US3] Implement five-tier context builder and L4 visual-history eviction pass (evicting resolved `EvidenceGraph` images into `VisualContextEvictionRecord` + `041` trace event) in `src/panoptes/agent/context_tiers.py`
- [ ] T024 [US3] Register read-only L1 ledger & L2 spine query tools into `SessionRuntimeAdapter` / `agent_runtime.py` without touching `core.handle_turn` AST dispatch fingerprint (`dbc4c5f95a060fe5`), and integrate L4 eviction into `src/panoptes/agent/session/runtime.py`
- [ ] T025 [US3] Extend multi-source parent coordination to consume per-source L2 summaries cleanly via `src/panoptes/agent/harness/rails/subagent_rail.py`

**Checkpoint**: User Story 3 completes SC-004 (bounded L2 spine + zero stale L4 images + L1 numerical authority).

---

## Phase 6: User Story 4 - 用户纠错因果撤回与局部重算 (Priority: P2)

**Goal**: Let users reject claims/observations or tweak geometry/rule parameters and execute minimal causal recomputation — zero re-decode & zero re-detection when underlying media/detector fingerprints match — producing versioned report diffs.

**Independent Test**: Submit (a) a single-observation semantic rejection -> partial window recheck only, and (b) a zone/threshold edit -> `rule_only_from_l1` recomputation in `< 10s` with `0` video re-decodes and versioned audit diff.

### Tests for User Story 4

- [ ] T026 [P] [US4] Write unit tests for `CausalInvalidation` routing (`rule_only_from_l1` vs `partial_window_recheck`), withdrawal propagation, and diff summary invariants in `tests/unit/session/test_causal_invalidation_and_recompute.py`
- [ ] T027 [P] [US4] Write contract & API test for feedback submission + zero-redecode rule recomputation endpoint in `tests/contract/test_feedback_recompute_api.py`

### Implementation for User Story 4

- [ ] T028 [US4] Implement causal invalidation classifier, `correction_invalidations` V33 repository, and zero-redecode L1 rule-state-machine re-evaluator in `src/panoptes/agent/reasoning/review.py` and `src/panoptes/evidence/store.py`
- [ ] T029 [US4] Propagate invalidations to `long_video_spine_nodes` and `WorkingSet` revision increments in `src/panoptes/catalog/spine.py` and `src/panoptes/agent/session/service.py`
- [ ] T030 [US4] Expose `POST /api/agent/runs/{run_id}/recompute` and `POST /api/investigation-sessions/{id}/correct` with tenant+user 404 isolation and revision diff payloads in `src/panoptes/platform/agent_api.py` and `src/panoptes/platform/investigations_api.py`

**Checkpoint**: User Story 4 completes SC-005 (fast zero-redecode causal feedback recompute with full withdrawal audit).

---

## Phase 7: User Story 5 - 持久化自总结经验与相似场景视角进化 (Priority: P2)

**Goal**: Persist post-turn & correction self-summaries into `V33 learning_candidates`, extract anonymized background visual signatures (`SceneVisualSignature`), retrieve active human-approved `SkillCard` guidance for visually similar cameras via `SkillUseRail`, and support one-click disable/rollback.

**Independent Test**: Trigger post-correction reflection to create a `pending_review` candidate; verify zero behavioral impact on a matching second video before approval; approve & activate candidate -> verify second video loads advisory card in trace + fingerprint; disable candidate -> verify baseline restoration.

### Tests for User Story 5

- [ ] T031 [P] [US5] Write unit tests for `SceneVisualSignature` extraction, cosine similarity matching, `pending_review` fail-closed isolation, and executable-key rejection in `tests/unit/test_scene_signature_and_learning_queue.py`
- [ ] T032 [P] [US5] Write end-to-end integration test covering self-summary creation -> admin approval/activation -> similar camera `SkillUseRail` injection -> one-click disable rollback in `tests/integration/test_learning_approval_and_scene_evolution.py`

### Implementation for User Story 5

- [ ] T033 [US5] Implement anonymized median/low-motion background signature generator and similarity retriever in `src/panoptes/catalog/scene_signature.py`
- [ ] T034 [US5] Upgrade `src/panoptes/agent/loop/learning.py` with V33 `learning_candidates` & `scene_skill_bindings` durable SQL store (preserving existing audit invariants and tenant+user+scope boundaries)
- [ ] T035 [US5] Add bounded post-correction & post-turn reflection summarizer generating declarative `skill_card_draft` / `criterion_suggestion` items (`pending_review` only) in `src/panoptes/agent/session/runtime.py`
- [ ] T036 [US5] Query `active` `scene_skill_bindings` matching current video signature into `SkillUseRail` (recording version in 7-item fingerprint and `041` trace) in `src/panoptes/agent/agent_runtime.py` and `src/panoptes/agent/harness/rails/skill_rail.py`
- [ ] T037 [US5] Add admin review/approve/activate/disable API endpoints + lightweight review UI drawer controls in `src/panoptes/platform/app.py` and `web/app/views/` (plus bilingual keys)

**Checkpoint**: User Story 5 completes SC-006 (human-gated, reversible, traceable cross-camera evolution).

---

## Phase 8: Polish, Real-Media Validation & Regression Gates

- [ ] T038 [P] Add real-media verification script on `videoTest` (22 MPEG-PS + `130_4K` 15min; producing honest BUILD vs QUERY ledger report without GT accuracy claims) in `scripts/bench_long_video_047.py`
- [ ] T039 Run full architecture & compliance regression suite (`ruff check src tests`, `node --check`, `check-secrets.sh`, `check_i18n.py`, `check_claims.py`, `dispatch_fingerprint.py --check`, `check_session_architecture.py`, `tests/unit`, `tests/contract`, `tests/integration`) and publish `specs/047-long-video-tiered-context/validation.md`

---

## Dependencies & Traceability Matrix

### Execution Dependencies
1. **Phase 1–2 (`T001–T004`)** block persistent storage in Phases 5–7 (`T022`, `T028`, `T034`).
2. **US1 (`T005–T012`)** -> **US2 (`T013–T019`)** -> **US3 (`T020–T025`)** establish the sequential L0 -> L1 -> L2-L4 runtime stack (`P1` MVP).
3. **US4 (`T026–T030`)** and **US5 (`T031–T037`)** both depend on `V33` + US2 L1 artifacts and can proceed in parallel once US2 completes.

### Requirement Coverage

| Requirement / SC | Mapped Tasks | Verification |
|---|---|---|
| FR-001, FR-002 | T005, T006, T007, T012 | `test_ingest_normalization_and_probe.py` |
| FR-003, FR-004 (闭合 032 `FR-058/FR-059/FR-060`) | T005, T008, T009, T010, T011 | `test_tri_source_timebase.py` |
| FR-005, FR-006, FR-007, FR-008 | T013–T019 | `test_long_video_catalog_platform_wiring.py`, `test_long_video_capabilities_and_no_silent_reroute.py` |
| FR-009, FR-010, FR-011, FR-012, FR-013 | T020–T025 | `test_five_tier_context_eviction.py`, `test_tiered_context_authority_and_multisource.py` |
| FR-014, FR-015, FR-016 | T026–T030 | `test_causal_invalidation_and_recompute.py`, `test_feedback_recompute_api.py` |
| FR-017, FR-018, FR-019, FR-020 | T031–T037 | `test_scene_signature_and_learning_queue.py`, `test_learning_approval_and_scene_evolution.py` |
| FR-021, SC-001–SC-007 | T001–T039 | `quickstart.md` + `bench_long_video_047.py` + architecture gates |
