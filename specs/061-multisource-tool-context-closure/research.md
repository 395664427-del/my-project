# Research & Root-Cause Evidence: Feature 061

## R1. Multi-Video Tool Scoping Leaks (`src/panoptes/agent/agent_runtime.py`)

Inspected `_make_tools` (`L4090-4725`):
- `refer_window` (`L4092-4134`), `interact_attribute` (`L4409-4471`), `segment_mask` (`L4475-4524`), and `read_frame_text` (`L4651-4720`) take no `video_id` parameter (or ignore multi-video scopes) and resolve frames, output `video_id`, and `_note_tool_coverage` strictly against `eyes_video` (`video_ids[0]`).
- `read_frame_text` writes `out_dir / f"ocr_{at:.2f}s.jpg"` (`L4651`), causing overwrite races when inspecting multiple videos at the same timestamp.
- `_extract_track_crops` (`L4136-4163`) and `reid_compare` (`L4209-4405`) bind `eyes_video` both for crop decoding and `resolve_target_handle(..., expected_source_id=str(eyes_video.get("id") or ""))`, blocking cross-camera handle pairs (`subject_video_id="v1"`, `object_video_id="v2"`) unless the model invents or scrapes raw embedding float arrays into `appearances`.
- **Decision**: Introduce helper `_resolve_target_video(video_id: str | None = None)` inside `_make_tools` (and update optional params `video_id` / `subject_video_id` / `object_video_id` + `TOOL_SPECS` in `harness/specs.py` where declared) with tenant+user ownership check via `repo.get_video`; update `_extract_track_crops` to accept explicit `target_video` per side; let `reid_compare` infer `subject_video_id`/`object_video_id` from handle lookup (`expected_source_id=None` bounded against `authorized_source_ids`) and enforce same-shape `not_found` for foreign sources. Keep single-video zero-arg defaults 100% compatible.

## R2. Multi-Video Coverage Pooling & Duration Clobbering (`agent_runtime.py` & `session/runtime.py`)

Inspected `agent_runtime.py:2382-2395` & `session/runtime.py:1189-1437`, `3468-3514`:
- `agent_runtime.py` stores only `scope.context["video_duration_s"] = float(eyes_video.get("duration_s") or 0.0)`, discarding durations of `video_ids[1:]` in `scope.context` and passing only scalar `video_duration_s` to `SessionRuntimeAdapter`.
- `_merged_inspected_spans`, `_short_clip_uninspected_gaps`, and `_long_clip_completion_gap` merge `CoverageCube.records` across ALL sources onto `[0, total]` without grouping by `source_id`. Consequence: covering `[0, 20s]` of `v1` silently satisfies `[0, 20s]` of untouched `v2`!
- **Decision**: Populate `scope.context["video_durations"] = {vid: duration_s}` for all owned videos in `agent_runtime.py`; accept optional `source_durations: Mapping[str, float] | None = None` on `SessionRuntimeAdapter.__init__`, `_short_clip_uninspected_gaps`, `_long_clip_completion_gap`, and `_merged_inspected_spans(working_set, total, source_id=...)`. When multiple sources exist (via `source_durations` or distinct `WorkingSet.fingerprints`), evaluate each source independently and emit explicit per-source gap codes/descriptions (e.g. `[v2: 0.0-25.0s]`). Preserve exact signature & return format for single-source callers.

## R3. Subagent Quota Starvation in `investigate_source` (`agent_runtime.py:6192` vs `harness/rails/subagent_rail.py:71-185`)

- `SubagentRail.allocate_shard_leases` (`subagent_rail.py:185`) already supports fair linear leasing via `shard_count=total` (`frac = 1 / shard_count`), whereas `create_lease` (`subagent_rail.py:71`) falls back to `0.5` when `shard_count=None`.
- `investigate_source` (`agent_runtime.py:6192`) omits `shard_count`, starving sources 3+ under parent ledger depletion.
- **Decision**: Compute active multi-source denominator `shard_count = max(len(getattr(rail, "authorized_source_ids", ())), len(set(ctx_video_ids)), 1)` (when `>= 2`, use remaining unstarted or total authorized source count bounded `>= 2`) and pass `shard_count=shard_count` to `rail.create_lease(...)`.

## R4. VWM Per-Source Fairness & Assistant Turn Folding (`harness/visual_working_memory.py`)

Inspected `visual_working_memory.py:571-890`:
- `[PIN ...]` (`L572`) and `[NEG ...]` (`L577`) omit canonical `src=<source_id>` tags even though `PinnedEvidenceCard.source_id` and `NegativeSpan.source_id` exist.
- `_pack_priority_memory(rendered_mem, max_chars)` (`L666-726`) linearly iterates bookmarks → negs → raw → folded → pins with zero per-source reservation: once `v2`/`v3` add many pins/bookmarks, `v1` items get evicted under `max_chars`.
- `apply_to_context_window` (`L759-813`) only folds `role == "tool"` messages; verbose multi-step `assistant` intermediate prose or planning outputs are never condensed under `tokens_before > token_budget_target`.
- **Decision**: Embed `src={source_id}` (when non-empty) on `[PIN ...]` / `[NEG ...]`; extract source IDs in `_pack_priority_memory` (handling `[BOOKMARK <id> <src> ...]`, `[PIN ... src=<src> ...]`, `[NEG ... src=<src> ...]`) and perform round-robin per-source minimum reservation across priority tiers before filling spare budget; add bounded condensation of stale intermediate `assistant` prose (beyond the latest 2 turns) when `over_token_budget` persists after tool folding.

## R5. Upload Catalog Auto-Build Trigger (`platform/app.py` & `catalog/long_video.py`)

- `catalog/long_video.py:997` defines `schedule_catalog_autobuild(video_id=..., settings=..., build_runner=..., run_async=...)` honoring `PANOPTES_CATALOG_AUTO_BUILD` and `PANOPTES_RESUME_LEADER` + leader lock.
- `app.py:987-1008` runs `spawn_video_recount(...)` after `repo.set_video_path`, never scheduling `catalog` pre-build.
- **Decision**: Call `schedule_catalog_autobuild(..., run_async=True)` right after `spawn_video_recount` inside `app.py`, wrapped cleanly in `try/except` with logging so disabled config is a cheap no-op and ingest never fails if optional indexing errors.

## R6. Cross-Turn KV-Cache Prefix Split (`agent_runtime.py` & `harness/runtime.py`)

Inspected `agent_runtime.py:6648-6690`, `harness/runtime.py:477-517`, `visual_working_memory.py:964-972`:
- `_system_prompt` appends `{coverage_block}`, `{ctx_lines}`, and `{_history_block(history, lang)}` inside `messages[0]`, changing `sha256(messages[0])` on every follow-up turn.
- `visual_working_memory._is_dynamic_tail_message` ALREADY recognizes `"[RuntimeDynamicContext]"` (`L971`) as a dynamic trailing `UserMessage`.
- **Decision**: Add `include_dynamic_context: bool = True` to `_system_prompt` (default preserving legacy unit tests that call `_system_prompt(...)` directly), add `_dynamic_runtime_context_block(scope, lang, history)` returning `""` or `[RuntimeDynamicContext]\n...`, set `include_dynamic_context=False` in `_prepare(...)` storing `prepared.dynamic_context`, and deliver `dynamic_context` cleanly at the tail (`VisualWorkingMemoryProcessor` / `SessionRuntimeAdapter` / `HarnessRequest` tail hook when running via `HarnessRuntime`). Verify both `PanoptesAgentRuntime._prepare` Turn 1 vs Turn 2 identical prefix hash and `test_kv_cache_and_budget_054.py` compatibility.

## R7. AST Gate & Security Compliance (`scripts/check_session_architecture.py`)

- Fingerprinted symbols in `architecture-baseline.json` touched by `061`: `agent_runtime.py:_make_tools`, `agent_runtime.py:_system_prompt`, `agent_runtime.py:PanoptesAgentRuntime.run` (and possibly `_note_tool_coverage` if extracted cleanly into a helper instead of mutating). `session/runtime.py` & `visual_working_memory.py` are not AST-hashed symbols, though `check_session_architecture.py` still scans `session/` & `harness/` for `shape_execution_branch`, `intent_execution_branch`, `domain_boundary_findings`, `fixed_prompt_tool_sequence`, and `wiring_baseline`.
- **Guardrail**: Keep prompt rules purely declarative (zero sequential recipe wording across `motion_map`/`scan`/`dense_frames`/`zoom`), zero domain nouns in runtime/session code, zero `count_growth`, and explicitly review/update only verified touched symbol hashes in `specs/043-unified-investigation-session/contracts/architecture-baseline.json` after confirming `count_growth == []`.
