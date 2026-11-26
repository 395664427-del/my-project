# 03 · Memory & Eval Recon — Panoptes `src/panoptes` (agent memory + evaluation)

Scope: read-only inventory of what memory and evaluation actually exist today, to be diffed against the
reference design space (three structured tables, active compression, hierarchical expand-on-demand,
gist vs verbatim, efficiency/evidence/interference/self-correction metrics, amortised offline index).
Method: source reading only — no tests run, no source changed; the only write is this file.
Every claim carries `file:line`; "NOT FOUND" means a repo-wide grep found no implementation.
Baseline: working tree as of 2026-11-09. `agent/reasoning/controller.py` 1291 lines, `evidence/memory.py` 384,
`eval/deep_reasoning.py` 402, `eval/metrics.py` 205, `platform/migrations.py` 1558.

---

## Executive summary

1. **There is no memory *engine*; there is a memory *table set* plus a bag-of-words recall function.** `memory_summaries` / `negative_findings` / `temporal_segments` are real (V13, `platform/migrations.py:669-733`), but the only read path is `evidence/memory.py:349 recall()` — token overlap between the question and a stored Chinese/English summary, sorted by overlap then `created_at`.
2. **"Memory" is one whole-video string per run, not events.** `_write_memory` writes a single `semantic` row with `scope_time={0.0, duration}` and `evidence_ids = all observations` (`reasoning/controller.py:1076-1107`); nothing ever merges observations into structured events, and nothing dedups two runs on the same video.
3. **Append-only is the actual policy, and it collapses exactly as the design space predicts.** No table is ever compacted, merged, or expired (`retention.py:1-8` only soft-deletes tasks/videos/storage); `agent_run_events` is append-only by design (`run_events.py:1`); the only deletions are version rebuilds of `temporal_segments` (`retrieval/segment_repo.py:150`) and user-initiated task purge (`evidence/store.py:382`).
4. **Falsified hypotheses are never deleted, because they are never stored.** `Hypothesis` is a per-run dataclass (`reasoning/hypotheses.py:7-28`) that returns `refuted/plausible/unknown` to the answer; there is no hypothesis table. The closest artifact is `negative_findings`, which stores only a *premise refutation* and only when the whole video was fine-covered (`controller.py:1092-1097`, `compose.py:109`).
5. **Cross-run entity memory does not exist.** No entity/track/appearance table, no ReID, no `appearance_vector` column (`migrations.py` has no such name; `link.py:42 same_entity` is a chain edge label, "外观连续，不做身份确认"). A later question gets spans, not subjects.
6. **The hierarchy is a four-value enum with two values used.** `segment_repo.LEVELS = ("video","chapter","segment","window")` (`segment_repo.py:18`), but only `level=segment` (real segments) and `level=video` (scan-progress row, `segment_service.py:63-70`) are written; `chapter`/`window` have zero writers — so "expand a coarse layer / backtrack to a shallower layer" has no substrate.
7. **Offline index is thin but honest**: 2 fps frame-difference + 3D-histogram change points (`retrieval/segments.py:162-205`, `free_segment_v1`), 2–4 sample times per segment (interior points + near-end) at 480 px (`segment_service.py:83-124`), optional frame embeddings (`segment_service.py:156-217`). No shot detection, no ASR, no OCR index, no captions, no per-shot script, no entity index.
8. **Retrieval is genuinely model-free and is the cheapest memory that exists**: `POST /api/search` (lexical/RRF/CLIP cosine over `index_records`+`index_vectors`), `GET /api/videos/{id}/memory|segments`, `GET /api/agent/runs/{id}/trace`. Measured retrieval quality is weak and threshold-inseparable: R@1 0.75 (SigLIP-2 int8) / 0.65 (EmbeddingGemma-2), correct-pair mean 0.129 vs no-match max 0.124 (`specs/004-retrieval/validation-2026-10-23-eg2.md:51-66`).
9. **The eval harness measures five things and three of them are only wired on paper** — event recall / FP-per-minute / localization / type accuracy / measurement validity exist (`eval/metrics.py:24-205`), but "calls per minute / tokens per minute / end-to-end latency" are *declared in GT* (`eval/seed/gt_v2.yaml:114-121`) and never computed by any code path.
10. **Three of the five design-space metrics are NOT FOUND**: frame efficiency, evidence correctness, interference resistance; a fourth (self-correction rate) has a mechanism but no measurement; only tool-call count exists as a raw per-case number (`scripts/eval_evidence_loop.py:113`).
11. **Citation "correctness" is tautological in the deep-reasoning eval**: `citation_rate` counts `accessible` (`eval/deep_reasoning.py:114-118`), and `accessible` is hardcoded `True` at production (`reasoning/citations.py:17`, `reasoning/compose.py:44`, `controller.py:1034`). The real resolver (`evidence/store.py:284-300`) is called only from tests and the report path.
12. **The honest number on the table is a failure**: 5 seed clips, real gateway, 2026-10-20 → 0/5 event-level GT matched, 17–29 calls and 41.9k–67.7k input tokens per 30–48 s clip (`specs/002-agent-runtime/validation-2026-10-20.md:25-33`). Everything since then is window-level GT — the 4-case `gt.json` and the 23-case `gt_20.json` that supersets it — whose gold comes from the platform's own confirmed reports (`specs/025-unified-entry-eval/gt.json`, `note`).

---

## 1. STORAGE INVENTORY

### 1.1 Agent-run / memory tables (all keyed `tenant_id + user_id`)

| Table / artifact | Key columns | Written by | Read by | Retention / compaction | Structured or free text |
|---|---|---|---|---|---|
| `agent_runs` | id, task_id, conversation_id, role, engine_path, model, model_tier, prompt_version, pack, status, failure_reason, usage_json, started_at/ended_at | `platform/repo.py:1575` (import from engine JSONL); `agent/harness/runlog.py:92` | `repo.list_agent_runs` (`repo.py:1625`), `/api/agent/runs` (`agent_api.py:1035`) | none (no GC touches it) | structured + `usage_json` blob |
| `agent_steps` | run_id, seq, kind, name, stage, status, latency_ms, cost_tokens, cost_kind, summary, error, payload_json | `repo.py:1599`; `harness/runlog.py:115` | run detail / reasoning workbench; `run_record` does not read it | **rewritten**: `DELETE FROM agent_steps WHERE run_id` then re-insert on re-import (`repo.py:1572`) | summary ≤500 chars free text; payload JSON |
| `agent_decisions` | run_id, seq, stage, subject, decision, reason, triggers_json, from_tier, to_tier, evidence_json | `repo.py:1613`; `harness/runlog.py:133` | run detail | rewritten with steps (`repo.py:1573`) | structured + free-text reason |
| `agent_run_records` | run_id, task_id, conversation_id, status, `record_json` (intent/plan/steps/versions/evidence_ids/claim_ids/cost/degradations/replay) | `run_record.py:146` insert, `:176` patch | `run_record.get:244`, `latest_for_task:258`, `list_runs:272`, `/api/agent/runs/{id}` (`agent_api.py:1053`) | none; mutable (patch) but answer snapshots are immutable | structured JSON, whitelisted keys (`run_record.py:20-25`) |
| `agent_run_events` | run_id, seq, type, round_index, payload_json | `run_events.py:84` (`append`) | `run_events.list_events:101`, SSE/JSON `/api/agent/runs/{id}/events` (`agent_api.py:1064`) | **append-only, never compacted**; payload whitelist (`run_events.py:35-53`) + per-key 12 000 char cap (`:62`) | structured events, free-text payload values |
| `observations` | run_id, task_id, video_id, t_start/t_end, modality, content_json, method_json, confidence_json, evidence_ref_json, region_json | `evidence/store.py:49` | `list_observations:106` (by video/time, **across runs**), `memory.observations_as_records:288`, `/api/videos/{id}/memory?kind=episodic` (`agent_api.py:2193`) | deleted only by task purge (`store.py:382` ← `repo.py:707`) | `content.summary` free text (`evidence/models.py:89-96`) |
| `claims` / `claim_evidence` | statement_zh/en, subject_type/id, predicate, value_json, state (unverified/suspected/refuted…), confidence_json, citations_json, high_risk | `store.py:202` / `:219` | `get_claim`, report/claim APIs, `agent_api.py:1053` run detail | none; new claims supersede via `supersedes_claim_id` (`controller.py:1044-1046`) | structured + free-text statement |
| `temporal_segments` | segment_id, parent_id, level, t_start/t_end, method, version, change_score, keyframe_count, attributes_json | `segment_repo.create_segments:111`; progress row `segment_service.py:56/63`; keyframe count `segment_service.py:327` | `list_segments:162`, `index_status:204`, locate adapter, `/api/videos/{id}/segments` (`agent_api.py:2171`) | deleted on rebuild (`segment_service.py:284`) / `delete_version` (`segment_repo.py:150`) | structured geometry + `attributes` JSON |
| `memory_summaries` | kind (working\|semantic), t_start/t_end, content_zh, content_en (both `length > 0`, `migrations.py:704`), evidence_ids_json, method_json, version | `memory.write_summary:131` ← `controller._write_memory` (`controller.py:1076`) and `adapters.record` (`adapters.py:227`) | `list_summaries:175`, `recall:359`, `/api/videos/{id}/memory` (`agent_api.py:2207-2209`) | **none — append-only, one row per run** | **free text** (answer text ≤1500 chars, `controller.py:1084-1085`) |
| `negative_findings` | subject, t_start/t_end, method, coverage_json, index_version, reason | `memory.write_negative:157` ← `controller.py:1107`, `adapters.py:225` | `list_negative_findings:233`, `recall:362`, `controller._load_memory:589`, `/memory?kind=negative` | **none**; staleness computed at read (`memory.py:364`, `agent_api.py:2222`) | free text (`subject`=zh, `reason`=en) + coverage JSON |
| `recipe_runs` / `recipe_steps` | recipe_id/version, pack_id, status, budget_json, degradations_json, observation_ids_json | `agent/recipes/runtime.py:347` / `:363` | **no reader found in `src/`** (write-only) | none | structured, `output_summary` free text |
| `reasoning_answer_snapshots` | run_id, answer_version, answer_json, trace_json, source_snapshot_id | `reasoning/execution.py:243` | `execution.latest_snapshot:251`, `/runs/{id}/answers/{v}` (`agent_api.py:1142`) | immutable, never pruned | structured JSON |
| `reasoning_corrections` | source_answer_version, target_run_id, correction_json, status | `execution.py:526/576` | `agent_api.py:1181` corrections | none | structured |
| `reasoning_reports` / `evidence_artifacts` / `reasoning_feedback` | report_json, artifact object_key, rating/comment | `review.py:125` / `:237,:312` / `:412` | report/artifact/feedback APIs (`agent_api.py:1289,1233,1300`) | none | structured + free text comment |
| `messages.payload_json.agent` **(working memory)** | slots{video_ids,time_range,pack,question_type,deep_reasoning}, hard/soft_constraints, reasoning{scanned_ranges, last_run_id, last_claim_id, refuted_premises} | `platform/agent_api.py:636-637` → `memory.state_payload:65` | `memory.prior_state:45` (scans last 20 assistant rows, `memory.py:49-53`) → `core.py:861-864` | per-message copy; no compaction (history read capped at 20 rows) | structured slots + free-text ranges |
| `llm_calls` | task_id, seq, stage, model, window_start/end, fps, frames, tokens, latency_s, ok, error, raw_json | `platform/repo.py:1517` | cost/usage views, `tasks` rollups | retention via task soft-delete only | structured |
| `events.json` (per task, **not a table**) | event_id, type, t_start/t_end, entities[], evidence{measurement, frames, model_quotes}, state, confidence | `pipeline/orchestrator.py:942` (hazard: `hazard_pipeline.py:583`) | `get_task_events` (`agent_runtime.py:670`), player package, `index_records` copy | lives in task `run_dir`; dies with task storage | structured JSON (the only real "event schema" today) |

### 1.2 Index / retrieval / projection tables

| Table | Key columns | Written by | Read by | Retention | Type |
|---|---|---|---|---|---|
| `index_records` | source_id, content_type (event/frame/report_chunk/summary/clip…), t_start/t_end, text_norm, snippets, thumb_key, `segment_id` (V13 col, `migrations.py:735-737`), attributes_json | `retrieval/repo.py:166/172` ← `indexer.index_task:368`, `indexer.index_library_video:510`, `segment_service._embed_keyframes:156-217` | `retrieval/search.py` (all modes) | tombstoned on re-index (`repo.tombstone_stale_for_video`), segment records deleted on rebuild (`segment_service.py:127-143`) | mixed: timestamps structured, text free |
| `index_vectors` | record_id, profile_id, `vector_json` (**JSON text, not pgvector**), norm | `retrieval/repo.py:197` | cosine in `search.py` | deleted with records | structured floats as text |
| `index_generations` / `embedding_profiles` | generation_no, profile fingerprint, dimension | `repo.ensure_generation` / `ensure_profile` | search/capabilities | append, no GC | structured |
| `index_outbox` | tenant, user, task_id, video_id, kind, status, attempts, payload_json | outbox writers (`indexer.py:458-500`) | `indexer.process_outbox:717` | processed rows persist | structured |
| `search_audit` | modality, query_len, filters_json, hits, took_ms, degraded | `retrieval/repo.write_search_audit` ← `search.py:912` | ops/observability | none | structured |
| `space_projections` | profile_id, generation_id, algo (`pca64_tsne2_v1`\|`pca2_v1`), point_count, payload_json | `retrieval/space.py:195` ← `scripts/build_space_projection.py` | `GET /api/index/space` (`app.py:2190`) | manual rebuild when stale | structured, display-only |

**Structured-vs-free-text verdict.** Only four things are genuinely structured and queryable by field: segment
geometry, observation intervals, event JSON on disk, and index record metadata. Everything the design space
calls memory content — "what happened", "what we concluded", "why we rejected X" — is a localized free-text
string in `memory_summaries.content_*`, `negative_findings.reason`, `agent_steps.summary`,
`observations.content.summary`, or `events.json.rationale`.

---

## 2. THE MEMORY MODEL AS IT ACTUALLY IS

```
                       ┌──────────────────────── process (one turn / one run) ───────────────────────┐
 (a) between two       │ ReasoningController: self.observations[], _seen_ranges[], _negatives[],     │
     tool calls        │ _count_result, _last_windows, cost_ledger                                  │
     in one run        │  controller.py:119-152 (init) · DB mirror: observations + run_events       │
                       └────────────────────────────────────────────────────────────────────────────┘
 (b) between two       messages.payload_json["agent"]  ── prior_state() ──> context["prior_scanned"]
     turns in one      (+ recent history if the caller passes it; chat ReAct passes history=None)
     conversation      memory.py:45-94 · agent_api.py:636 · core.py:861-864
                       └─ survives only: slots, scanned_ranges, last_claim_id, refuted_premises
 (c) between two       memory_summaries (whole-video answer text)  ┐
     tasks on the same negative_findings (premise refutation)      ├─ _load_memory → controller.py:581-606
     video             observations (per-run, video-scoped)        │   negatives re-validated by index version
                       temporal_segments (the index itself)        ┘   memory never becomes evidence
 (d) between two       nothing. every table carries tenant_id + user_id; identical 404 cross-user
     different users   (security tests) · no global/entity layer anywhere
```

### (a) Inside one run — process memory, no persistence contract

Two tool calls in one reasoning run share the controller instance: `self.observations`
(`controller.py:128`), `_observation_ids` (dedup, `:129`), `_seen_ranges` (window anti-revisit, `:135`),
`_negatives` (`:120`), `_count_result` (`:150`). The database mirror is `observations` (persisted per batch,
`observe.persist`, `observe.py:259`) and `agent_run_events` (one row per step type, `run_events.py:10-23`).
There is no read-back: if the process dies mid-run, the next round does not reload these.

### (b) Between turns — one small dict rewritten each turn

`memory.prior_state` (`memory.py:45`) reads up to 20 assistant messages and returns the first with a
`payload.agent` (`memory.py:49-62`). What it returns is fixed by `prior_from_payload:18-42`:
`video_ids, task_id, time_range, camera_id, site_id, pack, question_type, deep_reasoning, scanned_ranges,
last_run_id, last_claim_id, refuted_premises, hard_constraints, soft_constraints`. It is written back by
`memory.state_payload` (`memory.py:65`) from `agent_api.py:636-637`.

`core.handle_turn` projects exactly three of those into the turn context (`core.py:861-864`) and
`_run_deep` passes them to the controller (`core.py:568-579`). So the only cross-turn "memory" that
influences analysis is *which intervals were already looked at* plus a claim id and refuted premises.
Chat history is not part of it: the `/api/agent/chat` ReAct path calls the runtime with `history=None`
(`agent_api.py:610`), and `memory.compact_history` (`memory.py:97`, 16 msgs × 1500 chars) **is never called**
(no call sites in `src/`) — the sibling recon found the same (`harness/context.py:48-62` only truncates).

### (c) Between tasks on the same video — the three tables, gated by index version

`ReasoningController.run` calls `self._load_memory()` after reading `index_status` (`controller.py:158-164`):

- `memory.recall(video_id, question, limit=8)` (`controller.py:583-585`) → `EvidenceMemoryAdapter.recall`
  (`adapters.py:215`) → `memory.recall` (`memory.py:349`), which unions
  `observations_as_records` (all runs of that video, `memory.py:288-293`) + `list_summaries`
  + `list_negative_findings` (with `stale` flag, `memory.py:361-366`), then scores by
  **word overlap with the question** and returns the top N (`memory.py:367-377`).
- `self.memory.negative_findings(video_id, limit=20)` (`controller.py:586-589`) is then re-filtered by
  exact `coverage.index_version == current` (`controller.py:593-600`), and covered windows are dropped from
  the next round's candidate list (`_drop_negative_windows`, `controller.py:634-660`).
- Only two consumers exist: `_memory_note()` builds the "已经看过/有记忆的窗口" string
  (`controller.py:608-624`) which is injected into the **tool-plan prompt only**
  (`controller.py:674` → `plan_tools`/vision adapter), and the negative-window drop above.
  Memory never enters the interpreter prompt and never becomes a citation: `_memory_note` is the
  only consumer, and the convention is stated in the response of `/api/videos/{id}/memory`
  (`agent_api.py:2225-2229`: "摘要不可作为证据").

So: yes, there is a **cheap cross-run episodic store** (observations by `video_id`, no model call) and a
**cheap event catalog** in two forms — `index_records` rows of `content_type=event` (searchable) and
per-task `events.json` (readable via the `get_task_events` tool, `agent_runtime.py:670`). But:

- There is **no entity memory**: no `entity`/`track`/`appearance` table, no `appearance_vector`, no ReID.
  Event `entities[]` (`models/event.py:105`) are per-event blobs inside `events.json`; the chain edge
  `same_entity` is explicitly appearance-continuity only, "不做身份确认" (`reasoning/link.py:5-6,42`).
- There is **no event merge across runs**: two analyses of the same video produce two event sets with
  unrelated `event_id`s, two observation sets, and two whole-video summaries. `_write_memory` never reads
  prior events; the only cross-run influence is *window suppression*.
- Recall is **lexical only** — `memory.recall` never touches `index_vectors`. Two questions worded
  differently ("那辆出租车" vs "苏F R23P2") recall the same rows only if characters overlap.

### (d) Between two users — nothing, by construction

Every query in `evidence/memory.py`, `evidence/store.py`, `retrieval/segment_repo.py`, `retrieval/search.py`
binds `tenant_id` + `user_id` (`memory.py:178-179, 237-238`; `segment_repo.py:5-6` docstring). There is no
shared entity index and no global catalogue, so "two different users" share nothing — including the same
video file if re-uploaded (new `video_id`, new index, new memories).

---

## 3. COMPRESSION & FORGETTING

**Nothing is compressed.** Repo-wide, the only transforms applied to history are *truncation* and
*whitelisting*:

| Mechanism | Where | What it actually does |
|---|---|---|
| Event payload whitelist + 12 000-char cap | `run_events.py:35-64` | drops unknown keys, truncates an oversized value — not summarisation |
| Run-record key whitelist | `run_record.py:20-25` | drops prompt/tool raw text |
| Interpreter prompt caps | `interpreter.py:146-156` | first 48 observations × 800 chars; coverage JSON 2 000 chars |
| Answer evidence-join | `compose.py:21-33` | ≤6 unique observation summaries × 500 chars |
| Recall limits | `controller.py:584,589` | 8 summaries, 20 negatives |
| Chat history window | `harness/context.py:18-19,48-62` | 8 messages / 6 000 chars, tail-truncated per message |
| `memory.compact_history` | `memory.py:97-105` | defined, 16 × 1500 chars — **zero call sites** |

**Asking the design-space question directly:**

| Expected behaviour | Status | Evidence |
|---|---|---|
| Every N steps, merge confirmed observations into events | **NOT FOUND** | no merge function; `events` only exist as pipeline output (`orchestrator.py:942`) or per-task observations; `_write_memory` writes one opaque string per run (`controller.py:1076-1107`) |
| Delete falsified hypotheses | **NOT FOUND** | no hypothesis store at all; `hypotheses.rank_hypotheses` is per-run and pure (`hypotheses.py:16-28`); `compose`/trace keep `refuted` only as an answer state |
| Semantic compaction of the trace | **NOT FOUND** | `agent_run_events` and `agent_steps` are only ever inserted (and `agent_steps` deleted+reinserted on import, `repo.py:1572`) |
| Expire / fold old memory rows | **NOT FOUND** | `retention.py:1-8` soft-deletes tasks/videos/storage only; no `DELETE FROM memory_summaries` / `negative_findings` anywhere |
| Record a *negative* result so it isn't re-derived | **partial** | `negative_findings` exists but is gated on premise refutation + full fine coverage (`controller.py:1092-1097`, `compose.py:109`), so it only ever stores "the presupposition is false", not "I looked at 3–7 s and saw nothing" |

**What actually prevents context blowup today** is a hard budget plus caps, not memory discipline:

1. `ReasoningBudget` (`reasoning/budget.py:22-32`): 3 rounds, 3 windows/round, 120 frames, 10 frames/window,
   12 vision calls, 80 000 input tokens, 300 s wall; 4 rounds if `duration > 900 s` (`budget.py:69-74`).
2. Interpreter/compose truncation above (so the prompt grows with *rounds*, which are capped, not with video length).
3. Window de-duplication: `_seen_ranges` with >0.5 s overlap counts as seen (`controller.py:738-760`), and
   `locate` drops overlapping candidates and repeated `dedup_key` (`locate.py:147-154, 205-207`).
4. Negative-window suppression (`controller.py:634-660`) — the one place memory changes behaviour.
5. Evidence gate downgrades unsupported negation at publish time (`answer_gate.py:15-27`).

The costs of the absence are observable: because memory is a whole-video answer string, the *only* thing a
follow-up can reuse is "this interval was already scanned" (`_memory_note`), so a new question about a
different subject re-watches from scratch. The 026 validation admits memory reuse was 8 summary rows and
**zero** real negative findings (`specs/026-scene-executable-plan/validation.md:57-61`).

---

## 4. OFFLINE INDEX

### 4.1 What is precomputed per video

| Artifact | Function / version | Sampling | Cost | Stored |
|---|---|---|---|---|
| Media probe (duration/fps/w/h) | `media/probe.py:probe` at upload (`platform/app.py:767-772`); `build_index` consumes `video["duration_s"]` | once per upload | ms | `videos` row |
| Change-point segmentation | `retrieval/segments.py:162 frame_change_scores` + `:106 segment_scores`, version `free_segment_v1` (`segments.py:23`) | **2 fps**, 160 px wide, grayscale absdiff 0.6 + 3D-hist Bhattacharyya 0.4 (`segments.py:203`) | measured 0.017 s/2 s, 0.036 s/10 s, 0.124 s/60 s, **0.558 s/300 s** (`specs/012-video-deep-reasoning/performance.md:12-19`) | `temporal_segments` (`level=segment`, `change_score`, `keyframe_count`) |
| Long-scan chunking / resume | `segment_service.build_index:220-355` | chunks of **300 s** (`segments.py:29`), progress row `level=video,method=scan_progress` (`segment_service.py:56-70`) | linear in duration; 45–60 min **not measured** (`performance.md:24`) | `temporal_segments` progress row |
| Segment keyframes | `segment_service.keyframe_times:83` + `extract_keyframes:98` | 2–4 per segment: `count` interior points (`change_score` ≥0.18→3, ≥0.06→2, else 1) **plus** `end-0.05`; **480 px JPEG**, `max_frames=3` caps only the interior points | one sequential decode pass | `var/library/<tenant>/<user>/<video>/frames/seg_keyframe_*.jpg` |
| Segment frame embeddings | `segment_service._embed_keyframes:156-217` | one vector per kept keyframe | encoder-dependent; skipped entirely when no image encoder (`_embedder:146-153`) → `semantic_indexed=0`, note `temporal_index_only_encoder_unavailable` (`:353`) | `index_records` (`source_id=segment:<seg>:<i>`, `segment_id` set) + `index_vectors` |
| Arbitrary-library frame index (for retrieval) | `indexer.index_library_video:510` + `retrieval/frames.py:26 sample_fps` | **max 300 frames, cap 1 fps**, 320 px JPEG (`frames.py:20-22`), timestamp = frame centre `(n-0.5)/fps` | one decode + N embeddings | `index_records` (`source_id=frame:<video>:<i>`) + `index_vectors` |
| Task-artifact index | `indexer.records_from_package:353`, `_event_record:114`, `_report_records:275`, `_frame_records_from_events:194` | events + report chunks + evidence frames per finished task | zero model calls | `index_records` (event/report_chunk/frame) |
| 2-D projection | `retrieval/space.py:195`, script `scripts/build_space_projection.py` | offline PCA64→t-SNE2 (`pca64_tsne2_v1`) or PCA2 fallback | one pass over vectors | `space_projections` |
| Scene probe | `agent/scene_guard.py`, cached in `videos.media_meta_json.scene_probe` | 2–3 frames, **one model call, cached per video** | 1 VLM call | `videos.media_meta_json` |
| Event/timeline catalog | per-task `events.json` (`orchestrator.py:942`) | full pipeline P0–P6 | expensive, per task | task `run_dir` |

Zero-model-call cost of the whole index path is the strongest property here: `panoptes superpod run`'s coarse
L0 pass reports `cost 0.0 exact` with `fine_pct=100` on a 60 s clip
(`specs/016-video-agent-superpod/validation.md:39-40`), and segment indexing is CPU-only
(`segments.py` imports `cv2` only).

### 4.2 What the reference design expects vs. what exists

| Reference element | Status | Evidence |
|---|---|---|
| Shot detection | **NOT FOUND** | no shot/scene-boundary detector; `free_segment_v1` is a frame-difference change-point segmenter with a 2 s minimum (`segments.py:80-121`), and its own docstring says "段的边界不是语义，只是变化点" (`segments.py:3-5`) |
| Keyframes | **partial** | sampling-based (uniform inside segment) not representativeness-based; 2–4 sample times per segment at 480 px (`segment_service.py:83-95`) |
| ASR | **NOT FOUND** | only a capability entry that declares itself not integrated: `capabilities/registry.py:305-309` `asr.whisper.local` "语音转写（未接入）"; `embeddings.py:377` "audio tower not loaded"; retrieval rejects audio queries (`search.py:128-133`), `capabilities.py:20-34` audio all-unavailable |
| OCR | **on-demand only, not indexed** | `read_frame_text` tool does a single-frame VLM OCR call (25 s cap), no persistence into `index_records`; documented instability (`specs/027-p2-readonly-tools/validation.md:51-52,69`) |
| Captioning (frame or shot) | **NOT FOUND** | no caption field anywhere; `index_records.title/snippet` for frames are the **video name** (`indexer.py:580-584`, `segment_service.py:189-193`) and `text_norm` is `""` for frames (same lines) — so frame vectors are pure image embeddings with no text to fuse |
| Per-shot script / description | **NOT FOUND** | no table, no field, no producer |
| Entity memory (object/ReID/appearance vector) | **NOT FOUND** | §2(c); no such columns in `migrations.py` or `db.py` |
| Temporal segment index | **exists** | `temporal_segments` + `free_segment_v1` + `/api/videos/{id}/segments` + `POST /api/videos/{id}/segment-index` |
| Hierarchical layers (coarse cheap / fine expensive, expand on demand) | **declared, not built** | `LEVELS` has 4 values (`segment_repo.py:18`), only `segment`/`video` used; `children`/`parent_id` never populated by the builder (`segment_service.py:292-298` passes no `parent_id`); `locate` filters `level="segment"` only (`locate.py:231-241`) |
| Vector index | **CLIP-cosine over JSON blobs, no ANN** | `index_vectors.vector_json` TEXT (`migrations.py:328-335`), cosine computed in Python; no pgvector/faiss |
| Native video embedding | **NOT FOUND** | declared unavailable in the video search layer (`search.py:889-892` `native_video_encoder_not_loaded`) |

---

## 5. RETRIEVAL SURFACE

Everything below answers **without a model call** (embeddings are computed locally; lexical is pure Python).

| Surface | Route / entry | Backing | Notes |
|---|---|---|---|
| Text search | `POST /api/search` (`app.py:2163`) → `service.search` (`retrieval/service.py:38`) → `search.search` (`search.py:773`) | `index_records` + `index_vectors` | modes: `lexical_v1` (`text.score_document:95`), `clip_cosine_v1` (`search.py:470-497`), `rrf_fused_v2` (RRF k=60, `search.py:44,709`), `lexical_label_v1` (`search.py:646`) |
| Image / video query | same route, `modality=image` or `video` | frame vectors | video query = uniform frame sampling with `query_truncation` block (`search.py:893-906`); native video layer `unavailable` (`:889-892`) |
| Clip merging | `_merge_adjacent_clips` (`search.py:505-565`) | hits | same-video gap ≤**1.0 s** merges (`:501`), min duration **1.0 s** (`:502`), merged hits carry `merged_count` + `merged_windows` |
| Video-level grouping | `_video_groups` (`search.py:568`) | clip hits | ≤12 groups |
| Space view / query | `GET /api/index/space` (`app.py:2190`), `POST /api/search/space` (`app.py:2202`) | `space_projections` | display-only; `status=stale` after reindex/encoder change |
| Capabilities | `GET /api/search/capabilities` (`app.py:2228`) → `retrieval/capabilities.py:37` | embedder probe | declares per-modality x per-content-type `ok` / `unavailable` (`capabilities.py:20-34`) |
| Index status | `GET /api/index/status?task_id=` (`app.py:2269`) → `service.index_status:25` | `index_records`, `index_outbox` | task-scoped, not video-scoped |
| Segment listing | `GET /api/videos/{id}/segments` (`agent_api.py:2171`) | `temporal_segments` | includes `index_status` block |
| Segment index build | `POST /api/videos/{id}/segment-index` (`agent_api.py:2256`) | `segment_service.build_index` | 202 while building (`:2266-2273`), audited (`:2288`) |
| Memory listing | `GET /api/videos/{id}/memory?kind=working` (+ `semantic` / `episodic` / `negative`) (`agent_api.py:2193`) | `memory_summaries`, `observations`, `negative_findings` | returns `note`: "摘要不可作为证据；可引用的只有指向的 observation_id" (`:2225-2229`) |
| Run trace | `GET /api/agent/runs/{id}/trace?version=&include_rounds=` (`agent_api.py:2231`) | `reasoning_answer_snapshots` → `agent_run_records.plan.reasoning` | v2 trace or 409 `contract_version_unsupported` |
| Run events | `GET /api/agent/runs/{id}/events` (`agent_api.py:1064`) | `agent_run_events` | SSE only with explicit `Accept: text/event-stream`, else JSON snapshot |

**Documented latency / first-hit characteristics.** The response envelope carries per-space `took_ms`
(`search.py:853-884`) and every query writes `search_audit.took_ms` (`search.py:909-914`,
`migrations.py:351-360`), but **no p95 SLA is documented for `/api/search`**. What *is* documented is the
score distribution, which is the real "first hit" problem:

- SigLIP-2 int8, 3 837 frames / 291 videos: **R@1 0.75, R@5 0.85** (zh 0.70 / en 0.80); correct-pair top
  score mean **0.129** vs no-match max **0.124** — i.e. a correct hit and a spurious hit are numerically
  indistinguishable (`validation-2026-10-23-eg2.md:51-56`).
- EmbeddingGemma-2, 4 630 frames / 330 videos: **R@1 0.65, R@5 0.85**; correct-pair mean **0.599** vs
  no-match max **0.647** — an absolute threshold cannot separate them (`:52-64`).
- Caveat on the eval itself: n=20 labelled queries, "差 2 条查询就是 0.10" (`:66`), and the 024 re-run states
  thresholds are still initial values with no SC-016 labelled query set (`AGENTS.md`, 004 bullet).
- Non-search latency is documented per element: segment index build 0.017–0.558 s for 2–300 s clips
  (`specs/012-video-deep-reasoning/performance.md:12-19`); deep Q&A orchestration with stub ports 0.17–0.19 s/题 (`performance.md:30-38`);
  A0 turn p50 6.51 ms / p95 7.14 ms, A3 plan p50 1.11 ms / p95 3.65 ms
  (`specs/012-video-deep-reasoning/baseline.md:32-37`).

---

## 6. EVAL HARNESS AS IT ACTUALLY IS

### 6.1 Metric-by-metric

| Metric the design space wants | Implemented? | file:line | GT source | Last measured value + date |
|---|---|---|---|---|
| Event recall | **yes** (window ±1.0 s, type-agnostic match) | `eval/metrics.py:42-46` (`event_recall`), matching `_case_metric:175-196` | `eval/seed/gt_v2.yaml`, `gt_v3.yaml` via `eval/bench/traffic_quality_v1/manifest.yaml` | **0/5 event-level GT matched** (5 seed clips, real gateway) — 2026-10-20, `specs/002-agent-runtime/validation-2026-10-20.md:25-33`; benchmark harness itself only ever run on **fixture-derived** predictions (TP=2, 30/60 hard negatives), 2026-10-21, `specs/008-traffic-accident-quality/validation-benchmark.md:5-7`; the pure-negative clip *was* correctly 0 events (`specs/002-agent-runtime/validation-2026-10-20.md:32-33`) |
| False events per minute (precision proxy) | **yes** | `metrics.py:48-51`; hard-negative rule `:166-173` | gt_v2/v3 hard negatives | not measured on real runs — "真实 60 段独立语料评测未执行" (`specs/008-traffic-accident-quality/validation-benchmark.md:15-16`) |
| Temporal localization error | **two implementations, no measured value** | (i) `localization_hit_rate` ≤1.0 s: `metrics.py:53-55,180-183`; (ii) `deep_reasoning.temporal_error` (nearest event centre): `deep_reasoning.py:87-100` | gt_v2/v3 event windows; dr_v1 `reference_evidence` | **NONE**. `dr_v1` has 60 cases but only **4** carry an event reference (`eval/dr_v1.yaml`, `reference_evidence.kind=event`); the runner has only ever run `dry_run` → all five metrics marked `"unverified"` (`deep_reasoning.py:147-153`) |
| Type accuracy | **yes** | `metrics.py:57-59`, `:192-193`, `_type_group:200-205` | gt_v2 two-level labels | none (fixture only); the one real run produced 4 "险情/疑似" where GT says collision, i.e. type-wrong by construction (`specs/002-agent-runtime/validation-2026-10-20.md:27-31`) |
| Cost — calls per minute | **NO** (declared only) | GT declares `calls_per_minute` (`gt_v2.yaml:119`); no code computes it (`grep calls_per_minute` → only the run-config budget knobs `max_calls_per_minute` / `max_input_tokens_per_minute` (`config.py:77-78`)) | gt_v2 metrics list | raw per-clip counts exist: **17–29 calls / 30–48 s clip** (2026-10-20) → derived **≈34–40 calls/min** |
| Cost — tokens per minute | **NO** (declared only) | same; raw sums only in `deep_reasoning._score_case:297-298` and `tasks.input_tokens` | gt_v2 metrics list | raw **41 934–67 709 input tokens / clip** (2026-10-20) → derived **≈75k–104k input tokens/min** |
| End-to-end latency | **partial** (per-case only, no aggregate) | `deep_reasoning.py:282,300` captures `latency_s`; `_aggregate:304-331` **does not** aggregate it; `scripts/eval_evidence_loop.py:84,123` records `elapsed_s` per case | none | A2 deterministic 12.8 s; ReAct A2 32.3 s; task-bound 50.0–56.0 s (2026-11-01, `specs/025-unified-entry-eval/validation.md:23-50`); gt_20 23 cases 26.8–67.4 s, ≈15 min total (2026-11-01, `specs/027-p2-readonly-tools/validation.md:30-40`); deep 42.58 s clip 34.7 s → 50.4 s (022/026) |
| Measurement validity / confirmed-with-invalid | **yes** (008-specific) | `metrics.py:61-63,161-164` + gates `report.py:9-30` | gt_v3 `measurement_contact` | fixture pass only (2026-10-21) |
| **Frame efficiency (frames per correct answer)** | **NOT FOUND** | — (raw counters exist but are never a metric: `frames_observed` `reasoning/models.py:95`, `coverage.watched_frames` `models.py:136`) | — | — |
| **Tool-call step count** | **partial** (raw per case, no threshold/aggregate) | `scripts/eval_evidence_loop.py:113` `tool_calls`; `agent_steps.seq` max; `deep_reasoning._aggregate:323` `calls_median` | n/a | not scored against any threshold |
| **Evidence correctness (do cited timestamps support the claim)** | **NOT FOUND** | `citation_rate` is tautological: `deep_reasoning.py:114-118` counts `accessible`, which is hardcoded `True` at `reasoning/citations.py:17`, `reasoning/compose.py:44`, `controller.py:1034`; the real resolver `evidence/store.py:284-300` has **no production caller** (tests + report path only) | — | 100% whenever any citation exists (by construction) |
| **Interference resistance (90 % irrelevant footage)** | **NOT FOUND** | no distractor corpus, no irrelevant-footage ratio anywhere (`grep interference` / `distractor` → 0 hits) | — | — |
| **Self-correction rate** | **NOT FOUND** (mechanism exists) | corrections: `migrations.py:754`, `reasoning/execution.py:433,526,576`; supersede: `controller.py:1044-1046`; premise refutation path `premise.py` + `answer_gate.py:15-27` | — | no measurement of how often a wrong first answer is corrected |
| Coverage completeness | **yes** (012-only) | `deep_reasoning.py:103-111`; coverage algebra `coverage_v2.py:9-60` | self-declared, not GT | dry-run only |
| Answer acceptability | **yes but weak** | `deep_reasoning.py:43-57` — token overlap ≥0.45 with a canned answer | `dr_v1.yaml` `answer`/`acceptable_answers` | dry-run only; note **56/60 cases are `should_refuse`**, so a system that always refuses scores high on `refusal_rate` |

### 6.2 Every GT set present

| GT | Size | What it labels | Independent of the system? | file |
|---|---|---|---|---|
| `gt_v2` | 5 videos, **5 event-level labels** (1+1+1+2+0), 1 `near_miss` (18.0–18.5 s), 1 pure-negative video, per-video `artifacts_warning`, revision history for jilin | collision vs near-miss, ±1.0 s hit rule; declares 7 metrics incl. `calls_per_minute`, `tokens_per_minute`, `end_to_end_latency_s` | **yes** (from AIVIDEOTEST `CRASH_GT`, "2026-10-19 审计版") | `eval/seed/gt_v2.yaml:17-121` |
| `gt_v3` | same 5 videos, **4 events**, **2 hard negatives** (van reclassified, highway pure negative), adds `scene_type/camera_mode/visibility/measurement_contact/parties` | machine-readable schema for `eval/bench`; documents the van GT **conflict** in `notes` | yes (derived from gt_v2 + spec 008 adjudication) | `eval/seed/gt_v3.yaml:1-87` |
| `traffic_quality_v1` manifest | **60 case entries derived from the same 5 clips** (12 each), 30 hard negatives | maps `case_id` → `gt_ref` + strata; explicitly "replace before production gating" | **no** — same videos re-bucketed | `eval/bench/traffic_quality_v1/manifest.yaml` |
| `gt.json` (025) | **4 cases**, 2 videos (jilin 42.58 s, rail 19.29 s) | *window-level*: `gold_seconds` + `tolerance_s=2.0`; 3 `mode=window`, 1 `mode=event`; schema `evidence-loop-gt@1` | **no** — `source` cites the platform's own task report ("evt_001 t_contact_est=4.333s… confirmed") | `specs/025-unified-entry-eval/gt.json` |
| `gt_20.json` (025, used by 027) | **23 cases** over **8 distinct `video_id`s** (jilin ×7, four clips ×3, one ×2, two ×1); the `video` field is free text and labels the same 19.29 s rail clip twice | same window-level schema `evidence-loop-gt@2`; note: "gold 来自平台已确认报告/事件，不是独立人工标注" | **no** | `specs/025-unified-entry-eval/gt_20.json` |
| `dr_v1` | **60 cases** = 5 videos × 12, question types T6 15 / T4 10 / T5 10 / T1 10 / T2 6 / T8 5 / T3 4 (**no T7**), **56 `should_refuse=true`**, 4 with event reference evidence, `status: draft` | intended answer acceptability + temporal error + refusal correctness | partly (T2 times from gt_v3; rest are "correct behaviour = say you cannot determine") | `eval/dr_v1.yaml` |
| `sp_v1` (016) | 6 videos + 4 rasters **registered only**; `cases: []`, `recall_at_k: null` | nothing labelled; structure skeleton | no | `eval/sp_v1.yaml`; stated at `specs/016/validation.md:163-164` |
| `gt_debris` / `gt_wrongway` (001 fast path) | 1 event each (debris 3.5–7.0 s; wrong_way 10.5–13.0 s + negative candidates 0–4.9 s) | single-scenario regression, human-eye approximate | yes (author-annotated, "不是 SC-001 的 gt_v2") | `eval/hazard/gt_debris.yaml`, `gt_wrongway.yaml` |
| `gt.schema.json` (006) | schema only, **no data** | validates the shape a future GT must have | n/a | `specs/006-eval-and-scenario-packs/contracts/gt.schema.json` |
| `gt_v2_migration.json` | 8 packages / 7 events roundtrip audit | **not** recall/precision ("不评价模型召回/误报") | n/a | `eval/gt_v2_migration.json` |

Note one bookkeeping inconsistency worth fixing before quotes get reused:
`specs/012-video-deep-reasoning/baseline.md:15` says "`gt_v2` 事件级 GT **4**", while
`eval/seed/gt_v2.yaml` contains **5** collision labels (jilin has two, `gt_v2.yaml:75-87`) and the 002
validation table lists 5. Any recall denominator quoted from baseline.md is off by one.

**Missing GT entirely**: flow_stats (T033 "GT v1 人工标注" not done), zone/rail intrusion (`gt_ref` empty),
superpod satellite target recall, ASR/OCR ground truth, entity/ReID trials, irrelevant-footage corpus.

### 6.3 spec 006 — the regression harness it specified

`specs/006-eval-and-scenario-packs/spec.md:7` still reads `Status: Draft … 等待实现`. What it demands versus what
exists:

| 006 requirement | Status | Evidence |
|---|---|---|
| Two-level labels computed separately (collision vs near-miss, confusion direction shown) | **partial** | `metrics._type_group:200-205` groups them and `type_accuracy:57-59` averages, but no per-direction confusion matrix is emitted |
| One-click **baseline vs candidate comparison table** with attribution (prompt/model/pipeline/GT fingerprint) | **NOT FOUND** | `eval/fingerprint.py:21 build` + `eval/report.py:32 render` produce a *single* run's metrics; `eval/bench.py:40 run` takes one manifest and one `predictions_dir`. `eval/gt_compare.py:2-9` is an Event v3↔v4 / pack-coverage equality check that says outright "不是'模型召回没有下降'" |
| GT revision governance (new version + revision history + auto-triggered regression) | **partial** | revision history is hand-written YAML comments (`eval/seed/gt_v2.yaml:91-95`); no code enforces a new version or triggers a regression |
| Hard-negative and stratification gates | **yes** | `report.gate_failures:9-30` (case count, recall floor, `confirmed_with_invalid_measurement`, `hard_negative_confirmed`) |
| Six declared metrics incl. cost & latency | **no** | see §6.1 — cost/min and e2e latency are declared in `gt_v2.yaml:114-121` and never computed |

So the "one action produces a diff table" capability that AGENTS.md's PR rule depends on does not exist; today a
reviewer must run `panoptes eval bench` twice by hand and diff `metrics.json` themselves.

---

## 7. VALIDATION HONESTY

### 7.1 spec 012 — deep reasoning

Claims: status "初版代码与部分 fixture 已交付… **真实有效性与生产发布仍未验证**"
(`specs/012-video-deep-reasoning/validation.md:4`). SC-005 citations are "fixture 级通过" (`:56`),
SC-006 causal order "fixture 级通过… 真实顺序正确率未测" (`:57`).

Unverified lines (verbatim):

> `SC-001 答案可接受率 ≥80% | **未验证** | dr_v1 60 题为草稿，只有 T2 有 gt_v3 时刻；无 10 段 5–15 分钟视频，未跑真实模型。` (`:52`)

> `SC-002 时序中位误差 ≤2s | **未验证** | … 真实时序精度未测。` (`:53`)

> `SC-009 ≤25 调用/80K token | **未验证** | … 完整真实调用/金额未测。` (`:60`)

> `SC-010 消融 | **未验证** | eval deep --no-loop/--no-memory/--no-l0 已实现；未跑同模型同预算真实消融。` (`:61`)

> `SC-013 gt_v2 不劣化 | **未验证** | 未跑真实网关回归；见 regression-gt_v2.md。` (`:64`)

> `1. **真实网关模型评测未跑**：未在真实付费大模型网关上批量运行 eval/dr_v1.yaml 题集（T190–T193、T204，SC-001–SC-012/030–044/047–050），端到端算法准确率、时序定位误差、原因假设召回率仍保持“**未验证**”。` (`:246`)

> `5. **不可将工程骨架与主旅程跑通夸大为算法精度达标** … 算法真实指标必须等待后续真实网关与评测集跑出后方可声明。` (`:250`)

Also relevant: SC-021/022/023/024/025 are marked **"未通过（缺陷已复现）"** — anchor drift (95–96 s →
55–65 s window), duplicate observation without new evidence, timestamps taken from the interpretation model
while coverage is hardcoded to 1 fps, T6 state split across answer/Claim/negative memory/sufficiency, and
4 real calls recorded as 3 (`:72-76`). Those defects are in the very memory/trace machinery this recon covers.

### 7.2 spec 016 — superpod

Header: `> **结论（不可夸大）**：**未验证（not release-ready）**。` (`specs/016-video-agent-superpod/validation.md:5`)

Unverified lines (verbatim):

> `3. **真实召回/时序误差**：eval/sp_v1.yaml 只有结构与 6+4 条登记，没有标注；recall_at_k 与 time_error_s 全部为 null。真实卫星图也没有目标级 GT；YOLOX 的 407 个目标不能当召回。` (`:163-164`)

> `4. **gt_v2 回归**：本轮未跑；任何 worker/提示词/模型/参数变更在合并前必须补对比表（FR-062）。` (`:165`)

> `5. **消融**：scripts/superpod_ablate.py 已提供四组对照，但未在真实模型下跑；因此 **不能** 声明"并行/协调器/批处理带来质量提升"。` (`:166-167`)

> `**判定**：**未验证**。016 可以作为内部能力在 PANOPTES_SUPERPOD=1 下试用；**不得**对外宣称"已实现 agentic 视频分析""比串行更快/更准"或给出任何准确率/加速比数字。` (`:206-207`)

### 7.3 spec 025 — unified entry / evidence loop

Claims: 4-case GT at 100 % window/answer recall, 35.8–56.0 s (`specs/025-unified-entry-eval/validation.md:47-50`),
and the 23-case set at 23/23 after one retry (`specs/027-p2-readonly-tools/validation.md:30-40`).

Unverified lines (verbatim):

> `1. **事件级 GT 不是独立人工标注**：road_event_4_17 的 gold 来自平台自己已确认的报告（evt_001 4.333s / evt_002 17.5s）。它能测"有没有引用已确认测量"，**不能** 证明"独立事件定性准确率"。真正的事件级 GT 仍需人工标注语料。` (`:88-90`)

> `3. **GT 只有 4 个案例、2 段视频**，且都是"指名窗口"或"已有报告"；开放式发现（不给秒数、问"哪里出事了"）还没进 GT。` (`:93-94`)

> `7. **慢**：任务上下文 + 多工具时 50–75s；普通 A2 仍是 12.8s。演示时点名窗口更稳。` (`:101`)

Note the GT is **window-level only**: `gt.json`'s own note says
"窗口级 GT：检验取证环有没有看对时刻；不把它当成事件定性的准确率。事件级 GT 仍需人工标注语料。"
(`specs/025-unified-entry-eval/gt.json`, `note`). The 23/23 headline is therefore a *looked-at-the-right-second*
score, not a correctness score — and in `rail_17` the only failure was a gateway `Connection error`
degraded to deterministic, which was then counted as a rerun pass.

### 7.4 spec 031 — adjudication contract

Claims: SC-005 passes with 12.8× margin (`specs/031-adjudication-contract/validation.md:24`), regression
1 711 cases / 3 failed / 7 skipped (`:40`).

Unverified lines (verbatim):

> `- **不宣称降误报**：没有"列车在场"的 GT 标注集。` (`:48`)

> `- 判据冲突、预算耗尽等路径只有构造用例，没有真实网关样本。` (`:49`)

> `- 历史版本读取（Verdict.from_dict）只有单测，未在真实报告中回放验证。` (`:50`)

### 7.5 What we must stop claiming (feeds the report's "claims to retire" section)

| Claim we should retire | Why |
|---|---|
| "记忆/复用让同类问题更快" | only a fake-memory unit test + 8 summary rows, zero real negative findings (`specs/026-scene-executable-plan/validation.md:57-61,76`) |
| "深推理有事件级准确率/时序误差" | `dr_v1` never run with `--allow-cost`; all five metrics `"unverified"` (`eval/deep_reasoning.py:147-153`, `specs/012-video-deep-reasoning/validation.md:52-53,246`) |
| "引用可解析率 100 %" | tautological (`accessible=True` hardcoded; resolver has no production caller) |
| "23/23 命中 = 评测通过" | window-level GT, gold = own reports, one pass was a degraded fallback (`specs/025-unified-entry-eval/validation.md:88-94`, `specs/027-p2-readonly-tools/validation.md:30-40`) |
| "60 题/60 段基准" | 60 entries are re-bucketed 5 clips; `specs/008-traffic-accident-quality/validation-benchmark.md:15-16` says so explicitly |
| "agentic 视频分析已实现" | 016 §6 verdict 未验证 (`specs/016-video-agent-superpod/validation.md:206-207`) |
| "gt_v2 回归保持不劣化" | never run for 012/016 (`specs/012-video-deep-reasoning/validation.md:64`, `specs/016-video-agent-superpod/validation.md:165`) |

---

## 8. GAPS TABLE

Legend — **Current state**: `absent` / `declared-only` / `partial` / `present-but-unmeasured`.

| Memory / eval element | Current state | Smallest concrete change (file to touch) |
|---|---|---|
| Structured `events` table (id, start, end, subjects, action, place, confidence, evidence_frames) | `absent` (events are per-task `events.json` + `index_records`) | add `events` + `event_evidence` tables in `platform/migrations.py` (V22); write from `pipeline/orchestrator.py:942` and from `controller._write_claim` |
| Structured `entities` table (entity_id, name, first_frame, track[(t,bbox)], appearance_vector) | `absent` | new table + a tracker→entity adapter at `perception/mot.py` output; store `track[]` JSON and a vector column in `index_vectors`-style table |
| Structured `observations` (step, thought, action, observation, timestamp) | `partial` — `observations` exist but `thought`/`action` are not columns | add `thought`, `action`, `step` columns to `observations` (`migrations.py:431`) and populate in `reasoning/observe.py:111-240` + `agent_steps` join |
| Active compression (merge confirmed observations → events every N steps) | `absent` | new `evidence/memory.py` function `compress(video_id, window)` called right after `assess_mod.assess` in `controller.py:370` (one compression per round) |
| Delete / tombstone falsified hypotheses | `absent` | add `hypotheses` table + `status` transitions; call from `controller._write_memory` (`controller.py:1076`) |
| Hierarchical layers (coarse cheap → fine expensive, expand on demand) | `declared-only` (`LEVELS` at `segment_repo.py:18`, only 2 used, `parent_id` never set) | populate `parent_id` + `level=chapter` in `segment_service.build_index:292-298`; add `expand(segment_id)` in `reasoning/locate.py:231-250` |
| Backtrack to a shallower layer instead of re-watching | `absent` (`revisit_reason` is always `None`, `trace_v2.py:24`) | on `assess` "insufficient with no new evidence group", widen to parent segment in `controller._windows_for_round:694-736` |
| Gist vs verbatim split (re-query fine layer for exact words) | `absent` — summaries are lossy strings and are explicitly non-citable (`memory.py:221`) | add `verbatim_ref` (observation_ids + frame range) to `memory_summaries` and a `GET /api/videos/{id}/memory/{id}/verbatim` that returns raw observation summaries |
| Cross-run entity/event catalog a later question can query cheaply | `partial` (observations + `index_records(event)` queryable, but not merged) | add `event_key` (video_id + normalized type + rounded t_start) to `index_records` and dedupe on upsert in `retrieval/repo.py:160-180` |
| Memory row compaction / expiry | `absent` (`retention.py` never touches memory) | extend `platform/retention.py` with `compact_memory(tenant, video, keep_last_n)`; wire to `repo.purge_task_content:707` so deleted tasks do not leave dangling `evidence_ids` |
| `memory.compact_history` wired | `absent` (defined `memory.py:97`, zero callers) | call it in `platform/agent_api.py:610` instead of `history=None` |
| Shot detection | `absent` (change-point only, `segments.py:3-5`) | either add a real shot detector in `retrieval/segments.py:162` behind a version bump, or rename the field to stop implying shots |
| ASR / audio index | `absent` (`capabilities/registry.py:305-309` says 未接入) | add `index_records(content_type=audio_chunk)` producer + embedder profile; capability flag already exists |
| OCR index | `absent` (on-demand tool only, `agent_runtime.py:626`) | persist `read_frame_text` output as `index_records(content_type=ocr)` in the same tool |
| Frame / shot caption text | `absent` (frame records carry the video name as title, `indexer.py:580-584`) | add a caption pass writing `snippet_zh/en` for `content_type=frame`; then lexical and visual channels can actually fuse |
| Frame efficiency metric (frames per correct answer) | `absent` | add `frames` to `eval/deep_reasoning._score_case:287` (already in trace as `frames_observed`, `models.py:95`) and divide by `acceptable` |
| Evidence-correctness metric (does the cited timestamp support the claim) | `absent`; `citation_rate` tautological | make `citation_rate` call `evidence/store.validate_citations:295` instead of reading `accessible` (`deep_reasoning.py:114`) |
| Interference-resistance metric (90 % irrelevant footage) | `absent` | build a distractor corpus + `eval/deep_reasoning.py` case flag `irrelevant_ratio`; score recall vs ratio |
| Self-correction rate | `absent` (mechanism exists: `execution.create_correction:433`) | join `reasoning_corrections` → `reasoning_answer_snapshots` (both exist) and report corrections per 100 answers in `eval/feedback.py:16` |
| Cost per minute (calls/tokens) | `declared-only` | add `calls_per_minute` / `tokens_per_minute` to `eval/metrics.SceneMetric:24` using `llm_calls` sums per task |
| End-to-end latency p50/p95 | `partial` (per-case only) | aggregate `latency_s` in `eval/deep_reasoning._aggregate:304` and emit p50/p95 |
| Real GT for deep reasoning | `partial` (60 draft cases, 4 with times, 56 refusals) | label ≥30 cases with answers+times in `eval/dr_v1.yaml`; drop `draft` tag |
| Independent event GT (not the platform's own report) | `absent` | annotate `specs/025-unified-entry-eval/gt_20.json` cases by a human, recording `source: human` |
| `gt_v2` "4 events" vs actual 5 | `wrong` | fix `specs/012-video-deep-reasoning/baseline.md:15` |
| `recipe_runs` has no reader | `present-but-unused` | either expose it in run detail (`agent_api.py:1053`) or stop writing it (`recipes/runtime.py:347`) |
| `agent_steps` re-import deletes rows | `partial` (breaks append-only assumption) | make import upsert-by-`(run_id, seq)` instead of `DELETE` at `repo.py:1572` |

---

## TOP 10 MEMORY/EVAL GAPS RANKED BY LEVERAGE

Ranked by how much each blocks "human-like memory + measurable quality". "Minimal change" is the smallest
edit that removes the block, not a redesign.

| # | Gap | file:line | Why it blocks | Minimal change |
|---|---|---|---|---|
| 1 | **Memory is one opaque whole-video string per run, written at the end** | `controller.py:1076-1107` → `memory.write_summary:131` | Nothing a follow-up asks can ever be answered from memory: the row has no subjects, no events, no per-interval claims, and it is explicitly non-citable (`memory.py:221`). This is the root of "no human-like memory". | Write memory **per confirmed event/slot**, not per answer: in `_write_memory`, iterate `answer["claims"]`/`slots` and emit `kind=semantic` rows with their real `scope_time` + `evidence_ids`; keep the whole-video row only as `kind=working`. |
| 2 | **No structured events/entities tables — the design space's three tables are one table plus a free string** | `migrations.py:670-737` (only `temporal_segments`/`memory_summaries`/`negative_findings`) | Without `events(id,start,end,subjects,action,place,confidence,evidence_frames)` and `entities(...)`, "the same car again", "what happened at 4.3 s", and entity-level interference tests are all unrepresentable. | Add `events`, `event_evidence`, `entities` in a V22 migration; populate from `events.json` at index time (`retrieval/indexer.py:114`) — the data already exists in the artifact, it just has no schema. |
| 3 | **No compression step, so append-only memory grows and never merges** | no writer beyond `write_summary:131`; `retention.py` never touches memory | The documented collapse mode ("semantic thrashing") is unaddressed: 8 runs = 8 whole-video strings, all recalled together (`controller.py:584`, limit 8) and scored by word overlap. | Add `evidence/memory.compress(video_id)`: group `observations` by overlapping window + label, upsert one `memory_summaries` row per group with merged `evidence_ids`, mark superseded rows `status='folded'`; call it at the end of each round. |
| 4 | **Evidence correctness is never checked; the metric that looks like it is tautological** | `deep_reasoning.py:114-118` vs `citations.py:17`, `compose.py:44`, `controller.py:1034`; real check unused at `store.py:284-300` | A citation that points at a frame which does not support the sentence is the single most damaging failure mode for a forensic product, and today it is invisible. | One line: make `citation_rate` resolve each citation via `evidence.store.validate_citations` and additionally assert `t_citation ∈ [t_start,t_end]` of the cited observation; report mismatch count separately. |
| 5 | **Frame efficiency / tool steps / interference are not metrics at all** | `metrics.py` (no such fields); `scripts/eval_evidence_loop.py:113` only counts | The whole point of the reference metrics is to trade accuracy against cost and noise. Today a change can double frames and calls with no visible signal — and the GT file *claims* to measure cost (`gt_v2.yaml:114-121`) while no code does. | Extend `SceneMetric`/`_score_case` with `frames`, `calls`, `tokens`, `steps`, `e2e_s`, then divide by TP; add `irrelevant_ratio` to `dr_v1.yaml` cases and a synthetic-distractor corpus. |
| 6 | **Falsified hypotheses are not stored, so they cannot be deleted (or counted)** | `hypotheses.py:7-28` (per-run, pure); no table | The reference behaviour "delete falsified hypotheses" is structurally impossible, and "self-correction rate" has no numerator. | Persist `hypotheses` rows with `status`, flip to `refuted`, and let `_load_memory` read refuted ones to *avoid re-deriving*; that single table also yields the self-correction metric. |
| 7 | **Hierarchy is a 4-value enum with 2 values used and `parent_id` never written** | `segment_repo.py:18`; `segment_service.py:292-298` | "Coarse layer cheap, fine layer expensive, expand on demand" and "backtrack to a shallower layer" both need a parent tree; today expansion would have to invent one at query time. | Set `parent_id` when creating segments (chapter = chunk of `max_s*4`, or reuse the 300 s scan chunk as `chapter`), and add `locate.expand(parent_id)`. |
| 8 | **The only real measured recall number is a failure, and nothing has re-run it** | `specs/002-agent-runtime/validation-2026-10-20.md:25-33` (0/5) | Every quality claim downstream is unanchored: the repo's last true end-to-end event-level measurement is zero hits. Any roadmap without a re-run is speculative. | Re-run those exact 5 clips through the current path with `panoptes eval bench --allow-cost` and attach `metrics.json`; the harness already exists (`eval/bench.py:40`). |
| 9 | **Recall is bag-of-words over a bilingual summary string** | `memory.py:331-377` | Memory retrieval quality is strictly worse than the vector index that already exists, and it cannot match paraphrases or cross-language follow-ups. It is also the *only* thing `_load_memory` uses besides negatives. | Replace `_tokens` scoring with a cosine over the existing embedder (`retrieval/embeddings.get_embedder`) applied to `memory_summaries.content_*`; store the vector in `index_vectors` with `content_type='summary'`. |
| 10 | **Deep-reasoning GT is 60 draft cases of which 56 expect "cannot determine"** | `eval/dr_v1.yaml` (`should_refuse: 56`); `deep_reasoning.py:43-68` | The eval is passable by refusing: `refusal_correct` returns True whenever `should_refuse` is false (`:65-68`), and `acceptable()` is a 0.45 token overlap against the refusal phrase. This cannot detect the quality improvements we are about to build. | Label ≥30 cases with real answers + times (drop `draft`), and make `acceptable` require the time window when `reference_evidence` exists; report refusal-only and answered-only scores separately. |

### Runner-up gaps (would be #11–#14)

| Gap | file:line | Note |
|---|---|---|
| `memory.compact_history` defined, never called | `memory.py:97` | chat ReAct runs with `history=None` (`agent_api.py:610`) |
| `negative_findings` only ever stores premise refutation | `controller.py:1092-1097`, `compose.py:109` | so it can never suppress "I already looked here and saw nothing" — the one thing that would actually save frames |
| Deleted tasks leave memory rows with dangling `evidence_ids` | `repo.py:707` → `store.py:382` (no memory cleanup) | `memory_summaries.evidence_ids_json` can point at vanished observations |
| `agent_steps` is delete+reinsert on import | `repo.py:1572` | contradicts the "append-only, recoverable" story the run surface tells |
