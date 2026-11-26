# Specification Quality Checklist: 视频深度侦查原语、分层视觉记忆与数学调度引擎（`059-video-inspection-primitives`）

**Purpose**: Validate specification completeness, constitution alignment, and architectural gate compliance before planning & implementation
**Created**: 2026-11-25
**Feature**: [spec.md](../spec.md)

## Content Quality

- [X] Focused on user/operator/investigator value and measurable platform behaviors
- [X] Mandatory sections completed without `[NEEDS CLARIFICATION]` placeholders
- [X] Clear scope boundary excluding out-of-scope domains (`live` 017, facial bio/ReID DB, second execution loop, `*Planner`/`*Writer`)

## Requirement Completeness

- [X] No `[NEEDS CLARIFICATION]` markers remain
- [X] All 28 Functional Requirements (`FR-001`..`FR-028`) are testable and unambiguous
- [X] All 9 Success Criteria (`SC-001`..`SC-009`) are measurable and avoid fabricated precision claims (unmeasured GT metrics marked `provisional`)
- [X] All acceptance scenarios (US1–US6) and Edge Cases cover failure, VFR, static objects, audio 3-state, SD slicing, reverse order verifier safety, and cross-tenant 404 semantics
- [X] Dependencies on upstream specs (`058`, `056`, `055`, `054`, `049`, `047`, `043`, `033`, `057`) and registry (`specs/_registry/README.md`) explicitly bound

## Constitution & Architecture Red-Team Closure (16 Audit Items)

- [X] `check_session_architecture.py` `fixed_prompt_tool_sequence` respected (FR-006 forbids ordered "先…再…" SOP in `_system_prompt`)
- [X] Zero new `*Planner` / `*Writer` / second execution loop (FR-018 projects EIG/matroid read-only into `TaskPlanningRail`)
- [X] Single-video active tool count capped **<= 15** (`revisit_moment` merged into `inspect_video_window(bookmark_id=...)`; `mount/unmount_segment` merged & conditional) (FR-002)
- [X] `WorkingSet.bookmarks` backward-compatible default `= ()` under `extra="forbid"`, `mark_moment` isolated outside `_PARALLEL_READ_TOOLS` (FR-010)
- [X] `verify.py` compatibility ensured for `order="reverse"` (canonical forward frame payload) & `darkroom` (`raw_frames` anchor) (FR-005, FR-023)
- [X] `classify_evidence_tier` demotes `neural_visual_aid` so neural SR cannot supersede `l2_dense` / `l3_zoom` or feed measurement/mask/ReID (FR-023)
- [X] Bookmark re-inspection passes `purpose="verify"` through `M-3/M-03a` gate & isolates `frame-cache@2` keys (FR-005, FR-011)
- [X] `056` `pts_us` `TimeBase` & `SourceFrameLocator` wired across step decoding, reverse order, dynamic zoom, and darkroom (FR-003)
- [X] Audio 3-state & acoustic spikes + long-horizon static structural diff + CSRT/optical-flow no-detector fallback + SD slicing ban + unknown-clock `alpha=0` + OSD mapping covered (FR-008, FR-013, FR-016)
- [X] Dual-backend ANN (SQLite FAISS / PG `pgvector`) + `056` distributed lock for `catalog BUILD` + `054 FR-008` zero cumulative token hard cap covered (FR-014, FR-015, FR-016)
- [X] Constitution III facial restoration/biometric ban, `_record_local_work` + CPU/timeout guards, SPRT correlation discount + `CoverageCube` floor, MAP subpixel parallax gate, withdrawal belief-entropy reset covered (FR-019, FR-020, FR-021, FR-022)
- [X] `run_events.EVENT_TYPES`, i18n zh/en parity, `reasoning-workbench.js` badges, `029/057` parity, and `PANOPTES_*` feature flags covered (FR-024..FR-028)

## Notes

- **仓库惯例口径**：遵循 `056`/`057` SDD 口径——引用仓库文件/模块/环境变量（如 `WorkingSet`、`verify.py`、`classify_evidence_tier`、`TimeBase`、`pgvector`、`check_session_architecture.py`）用于精确锚定现有冻结契约与门禁约束，不替代高层可验证行为断言。
- **结果**：全部质检项通过，可进入 [plan.md](plan.md) 与 [tasks.md](tasks.md) 交付阶段。
