# Data Model & Runtime Interface Extension: Feature 061

**DB Migrations**: Zero new migrations (`V38` stays free; zero schema alterations to SQLite/PostgreSQL).

---

## 1. Per-Video Target Resolution Contract (`agent_runtime.py`)

Additive optional fields across the five multi-video leaked tools (preserving legacy schemas with `additionalProperties: False` compatibility by explicitly listing `video_id` / `subject_video_id` / `object_video_id` in `TOOL_SPECS` and `@tool` parameter dicts):

| Tool | Legacy Anchor | 061 Resolution Rule |
|---|---|---|
| `refer_window` | `eyes_video` (`videos[0]`) | Optional `video_id`: resolved with tenant+user ownership check via `repo.get_video`; falls back to primary `eyes_video` only when omitted. Sampling & `_note_tool_coverage` target resolved `target_video`. |
| `interact_attribute` | `eyes_video` (`videos[0]`) | Optional `video_id`: resolves owned video, annotates `source_id=vid`, attributes `_note_tool_coverage` & frames to resolved video. |
| `segment_mask` | `eyes_video` (`videos[0]`) | Optional `video_id`: `_sample_video_frames(..., video=target_video)`, attributes `video_id` and `_note_tool_coverage` to resolved video. |
| `read_frame_text` | `eyes_video` + `ocr_{at:.2f}s.jpg` | Optional `video_id`: temp path `ocr_{vid}_{at:.2f}s_{uid8}.jpg`, output JSON `video_id=vid`, `_note_tool_coverage(scope, target_video, ...)`. |
| `reid_compare` | Single `eyes_video` + `expected_source_id=vid` | Supports: (1) `appearances` cross-source array (unchanged + double narrowing); (2) `subject_video_id` & `object_video_id` (or handle-inferred `source_id` validated against tenant+user ownership + authorized scope); each side crops its own resolved `target_video`. Still enforces `candidate_only=True`, `identity_claim=False`, `calibrated=False`, `requires_human_review=True`, and darkroom role rejection. |

---

## 2. SourceDurationMap & Per-Source Coverage Evaluation

### `scope.context` & `SessionRuntimeAdapter` Projection

- `scope.context["video_durations"]: dict[str, float]` mapping `{owned_video_id: duration_s}` for all authorized attached videos (`video_id` + `video_ids`).
- `scope.context["video_duration_s"]: float`: retains single video duration when `len == 1`; for `len > 1`, preserves positive representative duration while completion gating inspects per-source durations via `video_durations` / `WorkingSet.fingerprints`.
- `SessionRuntimeAdapter(..., source_durations: Mapping[str, float] | None = None)`: stores sanitized `{sid: max(0.0, float(dur))}` map; fallback derives `(fp.source_id, fp.duration_s)` from `WorkingSet.fingerprints` plus `self._video_duration_s` if single-source.

### Pure Coverage Evaluators (`src/panoptes/agent/session/runtime.py`)

- `_merged_inspected_spans(working_set, total, *, source_id: str | None = None)`
  - When `source_id` is supplied, filters committed non-superseded records to `rec_sid == source_id` (or empty `rec_sid` only when working set is single-source).
- `_short_clip_uninspected_gaps(working_set, duration_s, *, min_coverage_ratio=0.70, max_short_duration_s=60.0, source_durations=None)`
  - Single-source: returns identical `list[tuple[float, float]]` (zero breakage to unit tests).
  - Multi-source: checks each `(sid, sid_dur)` where `5.0 <= sid_dur <= max_short_duration_s` independently; aggregates uncovered intervals (and optionally returns `per_source_shortfall` metadata in `_live_completion_evaluator`).
- `_long_clip_completion_gap(working_set, duration_s, ..., source_durations=None)`
  - When multiple sources are tracked, verifies every source independently so covering `v1` does not excuse `0%` coarse/fine coverage on `v2`, returning a specific `source_id`-attributed gap payload.

---

## 3. Subagent Quota Allocation & Working Memory Fairness

### `investigate_source` (`agent_runtime.py`)
- Computes `authorized = getattr(rail, "authorized_source_ids", ())` and derives `shard_count = max(len(authorized), len(unique_video_ids), 1)`.
- Passes `shard_count=shard_count` into `rail.create_lease(...)` so `SubagentRail` allocates `floor(parent_limit / shard_count)` (`1/N` share) instead of geometric `0.5` decay.

### `VisualWorkingMemoryProcessor` (`harness/visual_working_memory.py`)
- Rendered priority tags preserve `source_id`:
  - `[BOOKMARK <id> <source_id> <t0>-<t1>s prio=<p> ...]`
  - `[PIN <obs_id> src=<source_id> frame=<idx> art=<art_id>] ...` (omits `src=` only when empty)
  - `[NEG <cov_id> src=<source_id> <t0>-<t1>s ready=<bool>]`
- `_extract_source_id_from_memory_line(line: str) -> str` parses `src=<sid>` or `[BOOKMARK <id> <sid> ...]`.
- `_pack_priority_memory(rendered_text, max_chars)`:
  1. Separates `[OPEN BOOKMARKS]` / priority lines (`BOOKMARK`, `NEG`, `PIN`, `FOLDED`, `raw`).
  2. When multiple distinct `source_id`s are present, allocates a fair round-robin minimum quota (`>= 1` highest-priority card per source when character budget allows) BEFORE filling spare budget globally, preventing late sources from starving earlier sources.
- `apply_to_context_window`:
  - When `tokens_before > token_budget_target` remains true *after* folding old `tool` messages, condenses stale intermediate `assistant` messages (strictly excluding the latest 2 turns and any `[RuntimeDynamicContext]`/`UserMessage` queries) using bounded digest `[FOLDED_ASSISTANT len=...] ...` so long chain-of-thought/interleaved summaries do not overflow context.

---

## 4. Static Prefix & `[RuntimeDynamicContext]` Split

- `_system_prompt(scope, lang, history, *, eyes_available: bool = False, include_dynamic_context: bool = True) -> str`
  - Static block (`include_dynamic_context=False`): platform role, numbered rules `1..15`, skill/incident/effort/clip-strategy cards (deterministic for fixed video set & effort).
  - Dynamic tail helper `_dynamic_runtime_context_block(scope, lang, history) -> str`:
    - When `prior_coverage`, `ctx_lines`, or non-empty `history` exist, emits `[RuntimeDynamicContext]\n...` block.
- Delivery:
  - `PanoptesAgentRuntime._prepare` passes `include_dynamic_context=False` and sets `prepared.dynamic_context`.
  - Both `PanoptesAgentRuntime.run` (via `HarnessRequest.dynamic_context` handled in `HarnessRuntime._build_agent` + `VisualWorkingMemoryProcessor`) and `SessionRuntimeAdapter.run` inject `dynamic_context` as `[RuntimeDynamicContext]` in the trailing user message rather than `messages[0]`, keeping `sha256(messages[0])` identical across Turn 1..Turn K.
