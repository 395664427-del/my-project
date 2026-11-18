# Tasks: 车站站台精细客流分析场景包（`048-station-passenger-analytics`）

**Input**: Design documents from `/specs/048-station-passenger-analytics/`  
**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/station-analytics.schema.json`, `quickstart.md` (plus `047` L0–L4 & causal-recompute runtime)

**Organization**: Organized by user story; all domain rules stay declarative inside `scenario/` and domain-agnostic measurement math stays cleanly separated in `perception/` / `smallmodel/`.

---

## Phase 1: Setup & Scenario Schema

- [ ] T001 Extend scenario schema models (`TransferZoneSpec`, `StationAnalyticsSpec`, `demographics_enabled=False`) without adding core loop branches in `src/panoptes/scenario/schema.py`
- [ ] T002 [P] Add schema & contract validation harness for `contracts/station-analytics.schema.json` in `tests/contract/test_048_station_analytics_contracts.py`
- [ ] T003 [P] Add complete bilingual zh/en keys (`STATION_*` headers, censoring notes, uncalibrated notices, privacy opt-out status, stranded attributions) in `src/panoptes/i18n/strings.py`

---

## Phase 2: Foundational (Declarative Pack & Domain Registry)

**⚠️ CRITICAL**: Must settle ScenarioPack contract before wiring pipelines or SkillCards.

- [ ] T004 Create declarative `station_passenger` pack (704×576 resolution scaling, `cross_min_dwell_s=0.3`, `wait_min_dwell_s=5.0`, seated-pedestrian adaptation, person-only filter excluding `car` misclassifications) in `src/panoptes/scenario/packs/station_passenger.py`
- [ ] T005 [P] Register station domain descriptors & mode routing cleanly inside `src/panoptes/scenario/packs/_domains.py` and `src/panoptes/scenario/packs/_task_modes.py` (preserving zero `DOMAIN_TERMS` growth in core loop modules)

**Checkpoint**: ScenarioPack validates cleanly through existing loader & `scripts/check_pack_entrypoints.py`.

---

## Phase 3: User Story 1 - 屏蔽门波次切分与 A/B 双区上/下车人数统计 (Priority: P1) 🎯 MVP

**Goal**: Deliver resolution-adaptive A/B zone transfer state machine + cyclic train-door wave segmentation to accurately count boarding (`A→B`), alighting (`B→A`), and post-closure leftover counts.

**Independent Test**: Run `test_zone_transfer_and_waves.py` over synthetic + sampled `704×576` crossing sequences (`0.4s` rapid crossings, dual doors, uncalibrated preset fallback).

### Tests for User Story 1

- [ ] T006 [P] [US1] Write unit tests for adaptive coordinate scaling (`704×576` vs `1280×720`), `0.3s` rapid door transitions, wave boundaries, and uncalibrated honesty gate in `tests/unit/test_zone_transfer_and_waves.py`
- [ ] T007 [P] [US1] Write integration test running `stats_pipeline` with `station_passenger` pack over calibrated vs uncalibrated station fixtures in `tests/integration/test_station_passenger_pack_pipeline.py`

### Implementation for User Story 1

- [ ] T008 [US1] Implement generic resolution-adaptive A↔B directional transfer & cyclic wave segmenter in `src/panoptes/perception/zone_transfer.py`
- [ ] T009 [US1] Wire `signals/train_presence` proposals + `train_verdict.py` bounded checks to confirm door wave bounds (`confirmed` / `rejected` / `unreviewed`) in `src/panoptes/pipeline/stats_pipeline.py` (driven purely by `pack.station` spec)
- [ ] T010 [US1] Persist wave breakdowns as `DoorWaveEpisode` `MacroSpineNode` rows via `047` `src/panoptes/catalog/spine.py`

**Checkpoint**: US1 independently delivers wave-segmented boarding and alighting counts (SC-001 foundation).

---

## Phase 4: User Story 2 - 截尾感知的乘客等待时长分布统计 (Priority: P1) 🎯 MVP

**Goal**: Compute wait-duration distribution (`mean`, `median`, `p90`, `max`) strictly separating complete observations from `left_censored`, `right_censored`, `both_censored`, and `tracking_interrupted` tails across `047` stitched 300s chunks while ensuring zero seated-person-as-car miscounts.

**Independent Test**: Run `test_dwell_censoring_stats.py` verifying stitched cross-chunk waits, boundary-present left/right censored isolation, and zero seated-car classifications.

### Tests for User Story 2

- [ ] T011 [P] [US2] Write unit tests for `complete` vs `left_censored` / `right_censored` / `tracking_interrupted` wait calculations and stitched tracklet continuity in `tests/unit/test_dwell_censoring_stats.py`

### Implementation for User Story 2

- [ ] T012 [US2] Implement censoring-aware wait duration distributor using `047` unified `TimeBase` and `stitch_stage` continuity metadata in `src/panoptes/perception/dwell_censoring.py`
- [ ] T013 [US2] Integrate seated-pedestrian low-res tolerance & wait distributor hooks (controlled strictly by ScenarioPack flags) in `src/panoptes/pipeline/stats_pipeline.py`

**Checkpoint**: US2 closes SC-002 (censoring separation & zero seated-person vehicle errors).

---

## Phase 5: User Story 3 - 轨道级三态男女人数分布统计与隐私门控 (Priority: P1)

**Goal**: Provide opt-in privacy-gated, non-biometric tracklet-level 3-state demographic aggregation (`male` / `female` / `undeterminable`) with strict pixel-height and margin abstention rules and graceful degradation when ONNX attribute weights are absent.

**Independent Test**: Run `test_track_attribute_voting_and_privacy.py` confirming 0 gender predictions when `demographics_enabled=False`, exactly 1 vote per confirmed tracklet when enabled, and 100% `undeterminable` for `< min_height_px` blurry crops or absent weights.

### Tests for User Story 3

- [ ] T014 [P] [US3] Write unit tests for `demographics_enabled=False` opt-out, single-vote-per-tracklet deduplication, small/occluded crop abstention -> `undeterminable`, and missing-weights fallback in `tests/unit/test_track_attribute_voting_and_privacy.py`

### Implementation for User Story 3

- [ ] T015 [US3] Register non-biometric attribute smallmodel license allowlist & availability validator in `src/panoptes/perception/manifest.py`
- [ ] T016 [US3] Implement offline deterministic attribute ONNX inference adapter (`model_unavailable` fallback without crashing) in `src/panoptes/smallmodel/attributes.py`
- [ ] T017 [US3] Implement top-$K$ sharp foreground crop selector and tracklet-level weighted 3-state voter (`male / female / undeterminable`) in `src/panoptes/perception/track_attribute.py`
- [ ] T018 [US3] Wire privacy-gated tracklet attribute ledger attachment (active only when `demographics_enabled=True`) inside `src/panoptes/pipeline/stats_pipeline.py`

**Checkpoint**: US3 delivers SC-003 (privacy-gated, tracklet-deduplicated 3-state distribution).

---

## Phase 6: User Story 4 - 任意开放追问、被动滞留四证据归因与纠错/相似机位复用 (Priority: P2)

**Goal**: Package station investigation playbooks & 4-evidence stranded-cause attribution as declarative `SkillCard` assets consumed by `047` L0–L4 context & `SkillUseRail`, and hook A/B zone / ignore-mask updates directly into `047` `rule_only_from_l1` zero-redecode recomputation.

**Independent Test**: Replay zone polygon edit without re-decoding media + ask stranded-attribution & open follow-up questions in `InvestigationSession` with zero core dispatch AST changes.

### Tests for User Story 4

- [ ] T019 [P] [US4] Write integration test verifying `station_passenger.yaml` `SkillCard` injection via `SkillUseRail`, stranded-wave L4 lookup, `rule_only_from_l1` A/B zone recomputation, and zero core branch growth in `tests/integration/test_station_skillcard_and_recompute.py`

### Implementation for User Story 4

- [ ] T020 [US4] Author declarative `station_passenger` playbook & `SkillCard` guidance (covering L2 wave triage -> L4 stranded 4-evidence check, reflection false-positive avoidance, and open follow-up workflows) in `src/panoptes/scenario/playbooks/builtin/station_passenger.yaml`
- [ ] T021 [US4] Connect station zone/threshold edits & reflection `ignore_masks` directly to `047` `rule_only_from_l1` re-evaluator and `SceneSkillBinding` candidate export in `src/panoptes/perception/zone_transfer.py` and `src/panoptes/scenario/packs/station_passenger.py`

**Checkpoint**: US4 closes SC-004 (declarative zero-core-change integration & instant zone/rule recompute).

---

## Phase 7: User Story 5 - 双语统计报告、AR HUD 计数器与独立人类 GT 验收门禁 (Priority: P3)

**Goal**: Render complete bilingual reports (wave table, wait quantiles + censored list, 3-state table, limitations), update AR HUD with live A/B zone overlays & cumulative counters, and provide an independent human GT evaluation script honoring `[provisional]` status until double-annotated.

**Independent Test**: Generate end-to-end report + HUD output, assert ledger-to-report exact equality, run i18n parity check, and verify evaluation harness outputs clean `provisional` tags when human GT is absent.

### Tests for User Story 5

- [ ] T022 [P] [US5] Write unit & contract tests verifying ledger-to-report numerical consistency, HUD counter/privacy-mask rendering, and evaluator schema correctness in `tests/unit/test_station_report_and_hud.py`

### Implementation for User Story 5

- [ ] T023 [US5] Implement bilingual station report sections (wave breakdown, wait censoring table, 3-state demographics, stranded attributions, limitations) in `src/panoptes/pipeline/stats_pipeline.py` and `src/panoptes/i18n/strings.py`
- [ ] T024 [US5] Extend HUD renderer to draw resolution-scaled A/B polygons, door-wave banner, cumulative boarded/alighted counters, and privacy-respecting track labels in `src/panoptes/pipeline/render_stats_video.py`
- [ ] T025 [US5] Implement independent human-GT evaluator (MAE/MAPE for counts & wait quantiles, 3-state confusion metrics, wave boundary error, mandatory `provisional` marker) in `src/panoptes/eval/station_passenger.py` and `scripts/eval_station_passenger.py`

**Checkpoint**: US5 closes SC-005 & establishes independent GT evaluation gate.

---

## Phase 8: Polish & Cross-Feature Verification

- [ ] T026 [P] Define human dual-annotation GT template schema over sampled clips from `/Users/jameswang/Desktop/videoTest` (`status: blocked` until annotated; zero self-generated gold) in `specs/048-station-passenger-analytics/eval-gt-template.yaml`
- [ ] T027 Run full compliance & architecture suite (`ruff check src tests`, `check_session_architecture.py`, `dispatch_fingerprint.py --check`, `check_pack_entrypoints.py`, `check_i18n.py`, `check_claims.py`, `./scripts/check-secrets.sh`) and prepare `specs/048-station-passenger-analytics/validation.md`

---

## Dependencies & Traceability Matrix

### Execution Dependencies
1. **External Prerequisite**: Requires `047-long-video-tiered-context` Phase 3 (`US1` TimeBase) & Phase 4–6 (`LongVideoCatalog` + `spine` + `rule_only_from_l1`) for live 30-min end-to-end runs (`US1–US3` pure math operators in `perception/` can be developed & unit-tested immediately after `048` Phase 1–2).
2. **Within `048`**: Phase 1–2 (`T001–T005`) -> US1 (`T006–T010`), US2 (`T011–T013`), US3 (`T014–T018`) -> US4 (`T019–T021`) -> US5 (`T022–T025`) -> Phase 8.

### Requirement Coverage

| Requirement / SC | Mapped Tasks | Verification |
|---|---|---|
| FR-001, FR-002 | T001, T004, T005, T008 | `test_zone_transfer_and_waves.py`, `check_session_architecture.py` |
| FR-003, FR-004 | T006–T010 | `test_zone_transfer_and_waves.py`, `test_station_passenger_pack_pipeline.py` |
| FR-005, FR-006, FR-007 | T011–T013 | `test_dwell_censoring_stats.py` |
| FR-008, FR-009 | T014–T018 | `test_track_attribute_voting_and_privacy.py` |
| FR-010, FR-011 | T019–T021 | `test_station_skillcard_and_recompute.py` |
| FR-012, SC-001–SC-005 | T022–T027 | `test_station_report_and_hud.py`, `eval_station_passenger.py`, compliance gates |
