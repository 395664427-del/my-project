# Implementation Plan: Multi-Source Tool Scoping, Context Fairness & KV-Cache Prefix Closure

**Branch**: `kimi/agentic-video-deep-reasoning` | **Date**: 2026-11-25 | **Spec**: [spec.md](./spec.md)  
**Input**: Feature specification at `specs/061-multisource-tool-context-closure/spec.md`

---

## Summary

Close the audit-identified multi-video execution, completion gating, memory allocation, KV-cache prefix stability, and optional ingest auto-build gaps across five existing modules without adding any database migrations or rewriting the ReAct harness:
1. Resolve per-tool target `video_id` (and dual-source `reid_compare` crop resolution) across `refer_window`, `reid_compare`, `interact_attribute`, `segment_mask`, and `read_frame_text` (`agent_runtime.py` + `harness/specs.py`).
2. Partition coverage completion evaluation per `source_id` (`session/runtime.py`) and preserve all video durations via `scope.context["video_durations"]` & `SessionRuntimeAdapter(..., source_durations=...)`.
3. Eliminate `0.5` lease decay in `investigate_source` via `shard_count`, add declarative multi-source coordination hints in `_system_prompt`, add per-source memory fairness quotas + stale verbose assistant folding in `VisualWorkingMemoryProcessor`, and wire gated `schedule_catalog_autobuild` on video upload (`platform/app.py`).
4. Decouple cross-turn dynamic `[RuntimeDynamicContext]` out of `messages[0]` while keeping base single-video active tool count `<= 15`.

---

## Technical Context

**Language/Version**: Python 3.11+ (tested on local `.venv` Python 3.13/3.14)  
**Primary Dependencies**: OpenJiuwen ReAct harness, FastAPI (`platform/app.py`), OpenCV/NumPy/FFmpeg (`agent_runtime.py`, `catalog/`), Pydantic (`session/state.py`)  
**Storage**: Zero new schema migrations (`V38` stays free); reuses existing `videos`, `observations`, `agent_runs`, and in-memory/state objects.  
**Testing**: `pytest` unit + contract + integration suites; repository gates (`ruff check`, `scripts/check_i18n.py`, `scripts/dispatch_fingerprint.py`, `scripts/check_session_architecture.py`, `scripts/check-secrets.sh`).  
**Target Platform**: Linux / macOS local & container runtime.  
**Constraints**: Single-video active tool ceiling `<= 15`; AST baseline governance (`count_growth=[]`); bilingual `zh`/`en` parity; zero secret exposure; strict multi-tenant same-shape 404 isolation.

---

## Constitution Check (v1.6.0 — 16 Items)

| Principle / Gate | Status | Justification / Verification |
|---|---|---|
| I. Trace & Durably Stored Evidence | **PASS** | `read_frame_text` / tool coverage & `reid_compare` still record full evidence envelopes bound to real resolved `video_id`; temp files namespaced per video. |
| II. Single Runtime Authority | **PASS** | Reuses `PanoptesAgentRuntime` + `SessionRuntimeAdapter` + `HarnessRuntime` only; zero second agent loop. |
| III. Discriminative Measure, Generative Semantics | **PASS** | `reid_compare` & `segment_mask` remain discriminative metric/mask extractors and continue rejecting darkroom neural artifacts. |
| IV. Tenant & User Isolation | **PASS** | Every `video_id`, `subject_video_id`, `object_video_id` passes `repo.get_video(db, tenant_id, vid, user_id)` returning uniform `not_found` (`404`) with zero `videos[0]` fallback. |
| V. Honest Degradation & Unseen Disclosure | **PASS** | Per-source completion gates prevent covered `v1` from hiding uninspected `v2`; upload autobuild errors log without masking media status. |
| VI. No Fabricated Identity | **PASS** | Cross-source `reid_compare` crop mode preserves `candidate_only=True, identity_claim=False, calibrated=False, requires_human_review=True`. |
| VII. Scenario Pack Domain Neutrality | **PASS** | Zero scenario-specific domain nouns added to `agent_runtime.py`, `session/`, or `harness/`. |
| VIII. Bilingual UI & Error Parity | **PASS** | Every added error string, completion reason, and folding message ships with `zh` and `en` variants; verified by `scripts/check_i18n.py --check`. |
| IX. Explicit Intent Non-Blocking | **PASS** | Explicit `video_id` / multi-video scopes are executed transparently without false refusals; `_select_active_tool_names` respects single-video `<= 15` budget cleanly. |
| X. Decision Ownership Separation | **PASS** | Prompts remain declarative capability boundaries; gating lives purely in code (`session/runtime.py`, `SubagentRail`). |
| XI. First-Class Memory & Timeline | **PASS** | `VisualWorkingMemoryProcessor` tags `[PIN]`/`[NEG]`/`[BOOKMARK]` with `src=<id>`, prevents source starvation, and preserves observation IDs when folding stale prose. |
| XII. Single Source of Truth for Tracks | **PASS** | Cross-video handles resolve tracklets cleanly from stored tracks/keyframes; never invents synthetic track coordinates. |
| Spec Registry Single Entry | **PASS** | `061` registered in `specs/_registry/README.md` before directory creation; `.specify/feature.json` updated. |
| Zero Secret Leakage | **PASS** | No `.env` or keys touched; verified by `scripts/check-secrets.sh`. |
| AST Governance & Dispatch Freeze | **PASS** | Zero edits to `dispatch.py`; fingerprinted symbol edits audited below and explicitly reviewed after `count_growth=[]`. |
| Zero Unrequested Migrations | **PASS** | `V38` untouched; zero SQL schema changes. |

---

## AST-Fingerprinted Symbol Surface Declaration

According to `specs/043-unified-investigation-session/contracts/architecture-baseline.json`, edits in `src/panoptes/agent/agent_runtime.py` touch the following AST-hashed symbols:
- `agent_runtime.py:_make_tools` (P0 tool target scoping + cross-source ReID crop + `investigate_source` `shard_count`)
- `agent_runtime.py:_system_prompt` (P1 declarative multi-source coordination card + P2 `include_dynamic_context` flag)
- `agent_runtime.py:PanoptesAgentRuntime.run` (if forwarding `prepared.dynamic_context` cleanly to `HarnessRequest`)

*(Unchanged frozen symbols: `agent/loop/dispatch.py` — hash `dbc4c5f95a060fe5` stays untouched; `run_events.py:append` untouched; `core.py` untouched unless needed.)*

Before completion, we will run `.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE --json`, assert `count_growth=[]`, `domain_boundary_findings=[]`, and `unexpected_findings=[]`, review each modified symbol hash in `architecture-baseline.json`, and re-run `--check` to exit `0`.

---

## Project Structure & Target Files

```text
specs/061-multisource-tool-context-closure/
├── spec.md, research.md, data-model.md, plan.md, quickstart.md, tasks.md
├── checklists/requirements.md
├── contracts/
│   ├── multisource-context.schema.json
│   └── closure-invariants.md
└── validation.md                          # Created during verification closure

src/panoptes/
├── agent/
│   ├── agent_runtime.py                   # P0 tools + duration map + shard_count + P1 prompt + P2 prefix split + scoping
│   ├── harness/
│   │   ├── specs.py                       # Optional video_id / subject_video_id / object_video_id tool spec clarity
│   │   ├── runtime.py                     # Forward dynamic_context cleanly to trailing context tail
│   │   └── visual_working_memory.py       # Per-source fair packing + src tags + stale verbose assistant folding + dynamic ctx support
│   └── session/
│       └── runtime.py                     # Per-source coverage spans, short/long gap evaluators, _source_durations
└── platform/
    └── app.py                             # Gated async schedule_catalog_autobuild after upload staging

tests/
├── unit/test_multisource_tool_context_061.py
└── integration/test_multisource_closure_061.py
```

---

## Execution Phases

- **Wave 1 (Setup & Spec Kit Validation)**: Verify prerequisites, JSON schemas, and existing impacted tests (`test_eyes_tools.py`, `test_kv_cache_and_budget_054.py`, `test_full_duration_gate_and_tier.py`, `test_memory_recall_tool.py`).
- **Wave 2 (P0 — Tool Scoping & Per-Source Coverage)**: Fix the 5 leaked tools + cross-source ReID crop path, preserve `video_durations`, implement per-source coverage & evaluator partitioning.
- **Wave 3 (P1 — Leases, Prompt Boundaries, VWM Fairness, Upload Autobuild)**: Non-geometric `shard_count`, declarative multi-video coordination cards, VWM per-source quota & stale assistant condensation, upload hook.
- **Wave 4 (P2 — Cross-Turn KV Prefix & Tool Visibility)**: Move dynamic blocks into `[RuntimeDynamicContext]` on runtime runs while preserving static prefix SHA-256 and `<= 15` single-video cap.
- **Wave 5 (Tests & Closure)**: Comprehensive unit + integration tests, full regression & 4 repository governance gates, reviewed baseline update, `validation.md`, and registry status update.
