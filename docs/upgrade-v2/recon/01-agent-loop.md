# 01 · Agent Loop Recon — Panoptes `src/panoptes/agent`

Scope: read-only inventory of the live agent loops, tools, bounds, and five-primitive coverage.
Method: source reading only (no tests run, no code changed). Every claim carries `file:line`.
Baseline: working tree as of 2026-11-09; `agent_runtime.py` 1408 lines, `core.py` 1369, `reasoning/controller.py` 1291.

---

## Executive summary — what is there vs. what the design space wants

1. **There are two real loops, not one.** `openjiuwen.ReActAgent` (model-driven, `harness/runtime.py:384`) and `ReasoningController` (code-driven, `reasoning/controller.py:177`). A third "loop" — deterministic A2 — has no loop at all: exactly one pass plus one optional focus pass (`core.py:237`).
2. **"Who decides the next action" flips depending on the entry point.** In chat/ReAct the model decides. In deep reasoning the *scheduler* decides: `locate.locate` is a fixed weighted scorer (`reasoning/locate.py:19-24, 250-315`), the model only picks tool+window for a ≤3-step plan (`plan_tools.py:17`, `agent_runtime.py:979`). Design space assumes one agent; here the "agent" is split by entry point.
3. **The five primitives are 2 of 5.** focus/zoom/dense is real (`eyes.py:119,143`); timestamp-bound answers are real (`eyes.py:341-370`, `trace_v2.py:100-110`); scan/overview exists but is *hard-capped to a 6–12 s window* (`eyes_tools.py:57-92, 188-190`); skim-as-candidate-windows does not exist as a callable action (`locate.py:250` is code-internal); segment/track/ReID is absent from the loop; fine→coarse ascent is absent (`revisit_reason` is a permanently `None` field, `locate.py:193`).
4. **The hardest cap is 3 evidence calls per chat turn**, hardcoded (`agent_runtime.py:277`). With 12 frames per call and a 6–12 s window clamp, a whole turn can cover at most ~36 s of video with ~36 frames — for *any* video length.
5. **The "overview" primitive cannot see the whole video.** `inspect_video_window(tool="scan", start_s=0, end_s=180)` is silently clamped by `clamp_window` to `max_window_s` (unknown/other 6 s, road/rail 8 s, indoor 12 s) and the clamp note is only a string in the payload (`agent_runtime.py:293-294`, `eyes_tools.py:184-197`).
6. **Anti-loop exists only in the code-driven loop.** `_seen_ranges`/`_novel_windows` (`controller.py:738-760`) prevent re-skimming; the ReAct loop has no window memory at all — the model can spend all 3 calls on the same interval.
7. **The state carried between steps in chat is a tool-call log, not a thought trace.** `_record` stores `{tool, latency_ms, ok, summary}` (`agent_runtime.py:105-113`); no reasoning text is captured or persisted.
8. **Deep reasoning carries far richer state** (segments, observations, claim, coverage, negative memory) but is bounded to 3 rounds (`reasoning/budget.py:22`) and 120 frames (`reasoning/budget.py:24`).
9. **Three "hard gates" from the design space: only one is hard.** Step budget is hard (`harness/budget.py:60-65`); frame budget exists only inside the reasoning controller (`reasoning/budget.py:24`), not in chat; the evidence gate (`reasoning/answer_gate.py:7-40`) runs *only* on the deep path — chat answers ship with a coverage sentence, not a gate.
10. **Frame budget in chat is implied, never declared.** 3 calls × 12 frames is an emergent product of two independent constants in two files (`agent_runtime.py:277`, `eyes.py:84`).
11. **No prompt caching anywhere** (zero hits for `cache_control|prompt_cache|cached_tokens` under `src/panoptes/`), and conversation history is embedded *inside* the system prompt (`agent_runtime.py:1164-1165, 1196-1197`).
12. **Chat ReAct gets `history=None`** (`platform/agent_api.py:610`) — every turn restarts with no memory of the previous turn.
13. **Two AGENTS.md claims do not match the code.** "A2 已从 021 的内联精看**换成调用工具**" (`AGENTS.md:270`) — the inline `eyes.run` block is still there (`core.py:360-419`) and it bypasses the scene clamp that the registered tool applies (`eyes_tools.py:160-197`). Separately, "`pose` 空壳" is true (`eyes.py:305-316`) yet `pose` is still offered to the planner prompt (`plan_tools.py:22`).
14. **Dead weight is small but real**: `reasoning/review.py` (544 lines) is imported by nothing; `harness/toolkit.py` is export-only; `agent_evidence_min` is never read.
15. **Bottom line:** the repo has the *parts* of the canonical design (five deterministic "eyes", a bounded loop, a coverage contract) but the *decision-making* is split across three engines with different caps, and the two primitives that make an agent recover from a wrong hypothesis — skim-as-candidates and fine→coarse ascent — are missing.

---

## 1. TOOL INVENTORY

### 1.1 Model-callable at runtime (chat / ReAct role `assistant`)

Registration gate legend: **A** = always, **V** = vision profile (`resolved.vision` + api_key), **E** = video attached to conversation and owned by user, **G** = `agent_general_tools`, **W** = web search/fetch switches.
All are wrapped by `ToolPolicy` (`harness/policy.py:122-202`): tenant+user required, `write=True` refused, budget charged *before* execution (`harness/policy.py:136-137`).

| Tool | file:line (def / registration) | Args | Returns | Cost class | Measurement vs semantics | Scene-gated |
|---|---|---|---|---|---|---|
| `get_conversation_context` | `agent_runtime.py:631` / `:932` | – | page/task/video/event ids + last 5 tasks | zero-token local | platform fact | no |
| `get_task_status` | `:645` / `:933` | `task_id?` | status/stage/percent/stages/cost | zero-token local | platform fact | no |
| `get_task_events` | `:670` / `:934` | `task_id?` | ≤20 event cards incl. `frames`, `t_contact_est` (`:174-203`) | zero-token local | platform fact (carries measurement fields) | no |
| `get_task_report` | `:701` / `:935` | `task_id?` | report text, **truncated at 8000 chars** (`:727`) | zero-token local | semantics (report prose) | no |
| `list_my_videos` | `:732` / `:936` | `limit` (1–20) | video rows | zero-token local | platform fact | no |
| `list_my_tasks` | `:748` / `:937` | `limit` (1–20) | task rows | zero-token local | platform fact | no |
| `list_scenario_packs` | `:767` / `:938` | – | pack id/version/names/event_count | zero-token local | platform fact | no |
| `list_my_capabilities` | `:962` / `:967` | – | real allowlist + unavailable reasons | zero-token local | platform fact | no |
| `inspect_evidence_frame` | `:788` / `:941` (needs V) | `frame`, `question`, `task_id?` | VQA + OCR on one task frame; path-confined to `frames/` (`:811-831`) | vision call (openjiuwen Vision tool) | semantics (single-frame observation) | no |
| `detect_window` | `:397` / `:947` (needs E) | `start_s`, `end_s`, `video_id?` | YOLOX counts/boxes on **6** frames; ≤60 rows; `coverage.scope=window_only` | zero-token local | **measurement** (L1/P2 detector) | no |
| `measure_gap_window` | `:444` / `:948` (needs E) | `start_s`, `end_s`, `video_id?` | min pixel bbox gap on **8** frames, `method=bbox_gap_pixel_heuristic` | zero-token local | **measurement** | no |
| `read_frame_text` | `:564` / `:943` (needs V+E) | `t_s`, `video_id?` | OCR text of one frame, max_tokens 500 / 25 s (`:607-609`) | vision call | semantics (text) | no |
| `probe_scene` | `:497` / `:951` (needs V+E) | `video_id?` | scene domain + per-pack `fit`; cached in `videos.media_meta_json.scene_probe` | vision call (3 frames, `max_tokens=80`, `scene_guard.py:122`) | semantics (closed-set) | no (it *is* the scene source) |
| `inspect_video_window` | `:273` / `:950` (needs V+E) | `tool`, `start_s`, `end_s`, `question` | tool payload + `observation` from one vision call; `coverage.scope=window_only` (`eyes_tools.py:228-237`) | **tool-dependent**: `motion_map`/`posture` = zero-token (`agent_runtime.py:319-321`); `scan`/`zoom`/`dense_frames` = vision call (`:340-353`) | mixed: motion_map/posture = measurement; scan/zoom/dense = semantics | **yes** — `eyes_tools.scene_policy` + `clamp_window` (`:285-294`) |
| `get_current_time` | `:893` / `:953` (needs G) | `timezone?` | date/time/weekday | zero-token local | n/a | no |
| `calculate` | `:901` / `:954` (needs G) | `expression` | arithmetic result | zero-token local | n/a | no |
| `web_search` | `:910` / `:956` (needs W) | `query`, `max_results` | title/url/snippet | network, no model token | n/a (external, untrusted) | no |
| `web_fetch` | `:920` / `:958` (needs W) | `url`, `max_chars` | page text; SSRF/size caps | network, no model token | n/a | no |

Declared-but-never-registered for `assistant`: `run_recipe`, `propose_action`, `search_videos_by_{text,image,video}`, `search_task_artifacts`, `get_evidence`, `get_claims`, `list_capabilities`, `list_recipes`, `classify_intent`, `preview_plan`, `get_event_evidence`, `get_report_facts` (`harness/specs.py:288-484`; not in `ROLE_TOOLS["assistant"]`, `:538-558`). They exist as catalog rows only; `harness/registry.py:59-76` validates the catalog but nothing registers them for a role at runtime.

### 1.2 Model-callable in a *different* role (Opsis, P2 pipeline only, not chat)

| Tool | file:line | Returns | Cost | Registered when |
|---|---|---|---|---|
| `get_p2_evidence` | `pipeline/agent_stage.py:233` | P2 candidates + l0 + rule | zero-token local | P2 stage agent (`role="opsis"`, `:279`) |
| `get_l0_signals` | `:237` | L0 motion summary | zero-token local | same |
| `get_pack_policy` | `:244` | pack thresholds/event types | zero-token local | same |
| `get_budget_state` | `:248` | calls/tokens/degradation chain | zero-token local | same |

Bound: `max_tool_calls=6`, `max_iterations=settings.agent_max_iterations` (`agent_stage.py:271-276`).

### 1.3 Code-only helpers (not callable by the model)

| Helper | file:line | Role | Why it matters |
|---|---|---|---|
| `eyes.choose_tool(doubt)` | `eyes.py:57-70` | maps doubt→tool by fixed rules | the *only* place tool choice is deterministic |
| `eyes.run` / `TOOLS` | `eyes.py:319-338` | dispatch, exceptions→`unavailable` | used by A2 and controller |
| `tool_scan` / `tool_zoom` / `tool_dense_frames` / `tool_motion_map` / `tool_posture` / `tool_pose` | `eyes.py:84,119,143,166,221,305` | frame extraction + one heuristic | `pose` always unavailable (`:305-316`, `eyes_tools.py:95-97`) |
| `eyes_tools.resolve_tool` | `eyes_tools.py:138-157` | alias + allowlist | model cannot use a tool outside scene policy |
| `eyes_tools.clamp_window` | `eyes_tools.py:160-197` | min/max window + scene cap | silent truncation of scan |
| `eyes_tools.inspect_window` | `eyes_tools.py:267-294` | clamp→run→payload | the real "one evidence step" |
| `roi_focus.should_focus` | `roi_focus.py:51-54` | keyword gate (`刀/棍/箱/包裹/手机/放大…`) | decides whether A2 does a second look |
| `roi_focus.detect_motion_region` | `roi_focus.py:57-113` | per-interval peak diff blob | picks the ROI without a model |
| `roi_focus.extract_focus_frames` | `roi_focus.py:116-176` | crop + ≤2.5× upscale + stamp | the "zoom" implementation |
| `plan_tools.heuristic_plan` | `plan_tools.py:42-51` | fallback plan motion_map→scan/zoom→dense | the deterministic "think" |
| `core._a2_frame_plan` | `core.py:219-225` | 6–40 frames across duration | the only true whole-video sampler |
| `locate.locate` | `locate.py:250-315` | weighted candidate scorer | decides *where to look* in deep reasoning |
| `observe.observe_windows` | `observe.py:111-239` | frames per window + one vision call each | deep-path observation |
| `assess.assess` | `assess.py:42-137` | sufficiency per question type | the actual "enough?" judge |
| `coverage.build_coverage` | `coverage.py:99-132` | fine/index_only/unscanned invariants | the coverage contract |
| `harness.toolkit.build_skopos_tools` | `harness/toolkit.py:28-50` | 4 retrieval stubs returning `service_unavailable` | **never called** (export only) |

---

## 2. WHO DECIDES

### 2.1 (a) Deterministic A2 observe — *no model decides anything*

Entry: `handle_turn` level `A2`, not deep, not ReAct → `_vision_observations` (`core.py:1242`).

| Decision | Decided by | Cite |
|---|---|---|
| Which frames | `_a2_frame_plan(duration)` → interval `clamp(d/24, 0.5, 5.0)`, n 6–40 | `core.py:219-225` |
| Whether to look closer | `roi_focus.should_focus(question)` keyword list | `core.py:365`, `roi_focus.py:22-25` |
| Where to look closer | `roi_focus.detect_motion_region` (largest per-interval diff blob) | `core.py:371`, `roi_focus.py:79-99` |
| Which eye tool | `eyes.choose_tool(Doubt(kind=…))` — `small_object`→zoom else motion_map | `core.py:375-387`, `eyes.py:57-70` |
| Stop | after 2 calls (`HarnessBudget(max_tool_calls=2)`) | `core.py:237, 239, 393` |

Loop shape: exactly one pass + at most one focus pass; no loop construct. Bounded by the 2-call budget and 140 s wall (`core.py:237`).

### 2.2 (b) Unified ReAct loop (spec 024/025/028) — *the model decides*

Call chain (all verified):

```
POST /api/agent/chat                       platform/agent_api.py:232
  → observe_agent closure                  platform/agent_api.py:588-610   (history=None at :610)
  → answer_with_fallback                   agent/agent_runtime.py:1382
  → PanoptesAgentRuntime.run               agent/agent_runtime.py:1236
      _make_tools(...)                     agent/agent_runtime.py:206
      _evidence_plan_hint (pre-plan)       agent/agent_runtime.py:979
      HarnessBudget(6 iters, 12 calls)     agent/agent_runtime.py:1284-1288
  → HarnessRuntime.run                     agent/harness/runtime.py:412
      _build_agent → ReActAgent            agent/harness/runtime.py:318-397
      configure_max_iterations(...)        agent/harness/runtime.py:373
      Runner.run_agent(coro)               agent/harness/runtime.py:399-409
```

The choice of next tool is made by `openjiuwen`'s `ReActAgent` policy model. Nothing in Panoptes constrains *which* tool, only *how many* (`budget.before_tool`, `harness/budget.py:60-65`) and *how long* (`harness/runtime.py:471`).

Pre-loop "think" is a *suggestion*, not a decision: `_evidence_plan_hint` makes one text call (≤12 s, ≤220 tokens, `agent_runtime.py:1024, 1032`), falls back to `plan_tools.heuristic_plan` on any failure (`:1038-1039`), and is rendered into the prompt with "You may deviate" (`:1056-1062`). It is skipped entirely when the question names seconds (`:991-992`).

Bounds on the loop: SDK iterations 6 (`runtime.py:373`), tool calls 12 (`agent_runtime.py:1286`), wall `max(40,130)` s when eyes tools exist (`:1282`), evidence calls 3 (`:277`).

### 2.3 (c) Deep reasoning controller (spec 012/026) — *the scheduler decides, the model advises*

Entry: `_deep_reasoning` (`core.py:532`) → `ReasoningController.run` (`controller.py:153`).

| Decision | Decided by | Cite |
|---|---|---|
| Which windows this round | `locate_mod.locate(...)` fixed weights `0.45 semantic + 0.25 event_hit + 0.20 motion + 0.10 prior`, then dedup/top_k | `controller.py:187-191`, `locate.py:19-24, 132-154` |
| How many candidates | `_candidate_pool_size()` = `windows_per_round × rounds`, capped by `max_vision_calls` | `controller.py:726-736` |
| Which of them are new | `_novel_windows` vs `_seen_ranges` | `controller.py:744-760` |
| Tool + window per round | `_call_plan_tools` → model JSON (≤3 steps, whitelist, clamp); fallback heuristic | `controller.py:664-680`, `adapters.py:130-149`, `plan_tools.py:54-97` |
| Frames per window | `plan_budget_degradation` (reduce fps → merge windows → skip verification) | `budget.py:143-221` |
| Enough? | `assess.assess(plan, slots, coverage, …)` per question type T2–T6 | `assess.py:42-137` |
| Stop | `assessment.sufficient` / cost cap / oscillation / low_gain / wall | `controller.py:426-454` |

Loop: `for round_index in range(self.budget.rounds)` (`controller.py:177`), 3 rounds (4 if duration > 900 s, `budget.py:30, 54-59`).

**Verdict:** the canonical "one agent decides" model exists only in path (b). Path (c) is a *scheduler with a model advisor*; path (a) has no agent at all.

---

## 3. HARD LIMITS

### 3.1 Chat / ReAct

| # | Bound | Value | Cite | Changeable by | Class |
|---|---|---|---|---|---|
| 1 | Model iterations | 6 | `harness/runtime.py:373`; `agent_runtime.py:1285` | `PANOPTES_AGENT_MAX_ITERATIONS` (`platform/config.py:198`) | configurable |
| 2 | Tool calls per run | 12 | `harness/budget.py:28, 60-65`; `agent_runtime.py:1286` | `PANOPTES_AGENT_MAX_TOOL_CALLS` (`config.py:220`) | configurable |
| 3 | Wall clock | `max(agent_timeout_s, 130)` when eyes tools registered; else 40 | `agent_runtime.py:1282` | `PANOPTES_AGENT_TIMEOUT_S` raises base, **floor 130 wins** | partially |
| 4 | Evidence calls per turn | **3** | `agent_runtime.py:277` | none | **hardcoded** |
| 5 | Frames per evidence call | 12 | `eyes.py:84, 119, 143` (`max_frames: int = 12`) | none (call sites pass nothing) | **hardcoded** |
| 6 | Scene window cap | 6 / 8 / 8 / 12 s (other, rail, road, indoor) | `eyes_tools.py:57-92`; enforced `:188-190` | none | **hardcoded** |
| 7 | `detect_window` frames | 6 | `agent_runtime.py:407` | none | hardcoded |
| 8 | `measure_gap_window` frames | 8 | `agent_runtime.py:457` | none | hardcoded |
| 9 | Detection rows returned | 60 | `agent_runtime.py:421` | none | hardcoded |
| 10 | Report text cap | 8000 chars | `agent_runtime.py:727` | none | hardcoded |
| 11 | Vision output tokens | 700 (`inspect`), 500 (`ocr`), 1600 (A2), 900 (A2 focus) | `agent_runtime.py:341`, `:609`; `core.py:347, 400` | none | hardcoded |
| 12 | Vision timeouts | 40 s / 25 s / 60 s / 90 s | `agent_runtime.py:329-341`, `:604-609`; `core.py:343, 400` | none | hardcoded |
| 13 | Concurrency | 2 | `harness/runtime.py:152` | `PANOPTES_AGENT_CONCURRENCY` (`config.py:202`) | configurable |
| 14 | History window | 8 msgs / 6000 chars | `harness/context.py:16-17` | none (constants) | hardcoded |
| 15 | Pre-plan call | 12 s / 220 tokens / ≤3 steps | `agent_runtime.py:1024, 1032`; `plan_tools.py:17` | `PANOPTES_AGENT_REACT_PLAN` disables only (`config.py:210`) | partially |
| 16 | Input-token cap | none (0 = disabled) | `harness/budget.py:29, 74` | – | **absent** |

### 3.2 Deterministic A2

| # | Bound | Value | Cite | Class |
|---|---|---|---|---|
| 17 | Frames per A2 | 6 min / 40 max | `core.py:215-216, 219-225` | hardcoded |
| 18 | A2 vision calls | 2 | `core.py:237` | hardcoded |
| 19 | Focus rounds | 1, ≤12 frames, ≤2.5× | `roi_focus.py:7, 123-126` | hardcoded |

### 3.3 Deep reasoning (all `budget.py` cites below are `reasoning/budget.py`)

| # | Bound | Value | Cite | Changeable by | Class |
|---|---|---|---|---|---|
| 20 | Rounds | 3 (4 if >900 s) | `budget.py:22, 30, 54-59` | `PANOPTES_AGENT_REASONING_ROUNDS`, `..._LONG_VIDEO_ROUNDS` (`config.py:286, 306`) | configurable |
| 21 | Windows per round | 3 | `budget.py:23` | `PANOPTES_AGENT_REASONING_WINDOWS_PER_ROUND` (`config.py:289`) | configurable |
| 22 | Total frames | 120 | `budget.py:24` | `PANOPTES_AGENT_REASONING_MAX_FRAMES` (`config.py:294`) | configurable |
| 23 | Frames per window | 10 | `budget.py:25` | **read from `agent_reasoning_frames_per_window` which does not exist in `config.py`** → constant 10 | **de-facto hardcoded** |
| 24 | Vision calls | 12 | `budget.py:26` | `..._MAX_VISION_CALLS` (`config.py:297`) | configurable |
| 25 | Input tokens | 80 000 | `budget.py:27` | `..._MAX_INPUT_TOKENS` (`config.py:300`) | configurable |
| 26 | Wall clock | 300 s | `budget.py:28` | `..._WALL_S` (`config.py:303`) | configurable |
| 27 | Evidence tool rounds | 3 (`len(tool_notes) < 3`), min 2 for narrative/T2/T5/T8 | `controller.py:268, 383` | none | hardcoded |
| 28 | Segments loaded | 2000 (repo hard cap 5000) | `controller.py:348-349`; `retrieval/segment_repo.py:176` | none | hardcoded |
| 29 | Memory recall / negatives / prompt | 8 / 20 / 4 | `controller.py:585, 590, 611` | none | hardcoded |
| 30 | Plan call | ≤3 steps / 400 tokens / 30 s | `plan_tools.py:17`; `adapters.py:143` | none | hardcoded |

### 3.4 Constitutional (not tunable by design)

| Principle | What it forces on the loop | Cite |
|---|---|---|
| I Evidence-bound | any event needs frames + measurement + quotes | `.specify/memory/constitution.md:8` |
| II Free signals first | L0 must run first and cover 100 % duration | `constitution.md:20-29` |
| III Measurement vs semantics | detectors may not conclude; VLM may not measure | `constitution.md:31-48` |
| V Honest degradation | failure ≠ "nothing found" | `constitution.md:62` |
| IX No stage gating | explicit deeper request must execute | `constitution.md:105-115` |

### 3.5 Direct blockers if the product decision becomes "don't cap the agent"

1. `agent_runtime.py:277` (3 evidence calls) — a single `if`, no setting.
2. `eyes_tools.py:188-190` (scene window clamp) — makes whole-video overview impossible.
3. `agent_runtime.py:1282` (130 s floor) + `harness/runtime.py:373` (6 iterations).
4. `eyes.py:84` (12 frames/call) — a 60 s window gets 12 frames = 0.2 fps.
5. `budget.py:22-28` (3 rounds / 120 frames / 12 calls) for the deep path.
6. `locate.py:19-24` (fixed weights) — window choice never reaches the model.
7. No `ascend` op anywhere — wrong localization is unrecoverable regardless of budget.

---

## 4. FIVE ACTIONS COVERAGE

| Canonical action | Status | Where | Evidence / gap |
|---|---|---|---|
| **overview / scan** (coarse whole-video) | **partial** | `eyes.tool_scan` (`eyes.py:84-116`), ≤12 frames; `_uniform_windows` (`controller.py:682-694`); `_a2_frame_plan` (`core.py:219`) | In chat the window is clamped to 6–12 s (`eyes_tools.py:188-190`), so `scan` never sees the whole video. True whole-video only in A2 deterministic (≤40 frames) and, for narrative questions ≤600 s with no index, in deep round 0 (`controller.py:199-203`). |
| **skim(start,end,query) → candidate WINDOWS** | **absent as an action** | closest: `locate.locate` (`locate.py:250-315`) returns `windows` with scores, but it is a code-internal deterministic scorer, takes `question` (not a model query), and is never exposed as a tool | No tool signature returns windows. `scan` returns frames only (`eyes.py:113-116`). ReAct `inspect_video_window` returns one window's observation (`agent_runtime.py:304-353`). |
| **focus / zoom / dense** | **implemented** | `eyes.tool_zoom` (`eyes.py:119-140`, crop+≤2.5×), `eyes.tool_dense_frames` (`eyes.py:143-163`, 4–12 fps), `eyes.tool_motion_map` (`:166-204`, zero-token), `roi_focus` (`roi_focus.py`) | Real, but capped at 12 frames (`eyes.py:84`) so "dense" over 3 s is 4 fps max; over 12 s it is 1 fps. |
| **segment / track / ReID** (identity across shots) | **absent from the loop** | offline only: `perception/stitch.py`, `link.py:42` (`same_entity` = appearance continuity), `controller._record_deterministic_measurements` reads dwell tracks from DB (`controller.py:1128-1191`) | No tracker runs inside either loop; `observe.py` observations carry `call_id`, not `track_id` (`observe.py:206-219`). `identity_ambiguous=False` is hardcoded (`controller.py:375`). |
| **revisit / backtrack / ascend** (fine→coarse) | **absent** | only anti-repeat: `_novel_windows` (`controller.py:744-750`), `prior_scanned` increment (`:698-711`); `revisit_reason` always `None` (`locate.py:193`, `trace_v2.py:24`) | No branch widens the window after a fine look fails. `assess` can only say "not sufficient"; the next round pulls *new* candidates from the same scorer, never a parent level. |
| **answer bound to timestamps** | **implemented** | `eyes.describe/meta_line` (`eyes.py:341-370`), `evidence_payload.timestamps` (`eyes_tools.py:226`), `TimeAssertion` (`trace_v2.py:100-110`), coverage statement (`composer.py:38-80`) | Solid: every observation carries absolute seconds; answers must state the window. |

**Event catalog of the whole video with timestamps: NOT FOUND.** Closest artifacts are `temporal_segments` (`retrieval/segment_repo.py:162-182`; `free_segment_v1` change-score segmentation, no semantic labels) and the A3 pipeline's `events` table (task-scoped, not agent-built). No code builds a labelled, timestamped inventory of "what happens across the video" that the loop can consult.

---

## 5. STATE & MEMORY IN THE LOOP

| What | Shape | Persisted where | Cite |
|---|---|---|---|
| ReAct per-step trace | list of `{tool, latency_ms, ok, summary[:200]}` | `_Scope.trace` → `HarnessResult.tool_trace`; DB via `DbRunLog.step` | `agent_runtime.py:105-113, 1316`; `harness/runtime.py:332-351`; `harness/runlog.py:105-143` |
| ReAct "thought" text | **not captured** | – | only model output + final answer survive (`harness/runtime.py:473`) |
| ReAct tool trace in reply | capped at 12 entries | in-memory `Reply.meta()` | `assistant.py:59` (`self.tool_trace[:12]`) |
| Run record | `agent_runs` / `agent_steps` / `agent_decisions` | DB, tenant+user scoped | `harness/runlog.py:92, 115, 133` |
| Cross-turn memory | slots + `reasoning.{scanned_ranges, question_type, last_run_id, last_claim_id, refuted_premises}` | assistant message `payload.agent` | `agent/memory.py:45-94` |
| Deep controller rounds | `RoundTrace` (candidates, frames, vision calls, observation ids, slot fill, latency) | `ReasoningState.rounds`; `agent_run_records.plan.reasoning` | `controller.py:410-420`; `run_record.py:80-83` |
| Deep trace v2 | rounds / locate / observe / link / assess / coverage / citations / time_assertions | `answer["reasoning_trace"]` → run record | `reasoning/trace_v2.py:31-131` |
| Long-term per-video memory | `memory_summaries` (recall ≤8), `negative_findings` (≤20, index-version checked), `temporal_segments`, `claims` | DB | `controller.py:581-606`; `adapters.py:207-234` |
| Frame evidence | `observations` table + `frames/` files | DB + disk | `observe.py:259-275`; `core.py:421-445` |

**Compression / rewrite?**
- Only in `ContextWindow.select`: keeps last 8 messages, truncates text to fill 6000 chars (`harness/context.py:48-62`).
- `memory.compact_history`: 16 messages × 1500 chars (`memory.py:97-105`), used by the legacy chat path (`conversations.py:867`).
- `run_record._safe_reasoning`: whitelist of 26 keys, drops prompts/raw tool text (`run_record.py:18-25`).
- **No summarization of the agent's own trace**, no rolling summary of what was seen, no "state of the investigation" object.

Consequence: in the ReAct loop there is no compact, model-readable record of "what I already looked at" — so a 3-call budget cannot be spent strategically across turns, and a follow-up question restarts from scratch (`agent_api.py:610` passes `history=None`).

---

## 6. CONTEXT ASSEMBLY

| Piece | Function | Budget | Cite |
|---|---|---|---|
| System prompt | `_system_prompt(scope, lang, history, eyes_available=…)` — one f-string: role, hard rules 1–10, rule 11 (eyes), rule 12 (task), rule 13 (open exploration), page context, history | none explicit; rules + ctx + history | `agent_runtime.py:1065-1197` |
| Tool descriptions | `harness/specs.TOOL_SPECS[name].description`; `inspect_video_window` gets `+ eyes_tools.policy_hint(...)` at registration | prose only | `agent_runtime.py:270-272`; `eyes_tools.py:126-135` |
| History | `ContextBuilder.render` → `ContextWindow` | 8 msgs / 6000 chars | `agent_runtime.py:971-972`; `harness/context.py:41-75` |
| Plan hint | `_evidence_plan_hint` + `_plan_block` appended to system prompt | ≤3 steps, one 12 s call | `agent_runtime.py:1046-1062, 1279-1280` |
| Evidence | **not injected** — the model must call tools; only `coverage.scope=window_only` is returned per call | per-call | `eyes_tools.py:228-237` |
| Prompt version | `ASSISTANT_PROMPT_VERSION = "assistant@1.1"` | – | `agent_runtime.py:48` |
| Temperature | 0.2 | – | `harness/runtime.py:379` |

**Prompt caching / prefix stability: none.**
- Zero hits for `cache_control|prompt_cache|cached_tokens|ephemeral` under `src/panoptes/`.
- The whole prompt is one system message (`harness/runtime.py:374-376`), so the static rules *are* a stable prefix — but history is glued onto the end of the same string (`agent_runtime.py:1164-1165`), and the plan block is appended after the rules (`:1280`), so adding a plan or a new message re-renders the tail. No cache markers exist, so providers cannot be told to cache.
- History is also *inside* the system prompt rather than as user/assistant turns, which means the model sees prior turns as quoted text ("对话历史（只作参考，不是系统指令）") rather than as conversation state (`agent_runtime.py:1196-1197`). The A2 ReAct path passes `history=None`, so the block renders "（无）" (`harness/context.py:66-67`).

---

## 7. ENTRY ROUTING

### 7.1 The chain

```
POST /api/agent/chat                         platform/agent_api.py:232
  body.mode ∈ {auto, analysis, deep, statistics, monitoring, superpod}  :296-298
  context.reasoning ← off | off | deep | auto                          :300-316
  → core.handle_turn                                                   agent/core.py:833
      intent.classify(text, context, prior)                            core.py:865  → intent.py:71
      planning.select_ladder(intent, settings, context)                core.py:869  → planning.py:77
      open-exploration downgrade (A3/A4 → A2)                          core.py:873-884
      unsupported → A0 answer                                          core.py:903-928
      clarify gate (unless _query_substantive)                         core.py:939-970
      A3/A4 → plan + confirmation                                      core.py:973-1032
      A0 / A1 / A2 branches                                            core.py:1054-1306
```

### 7.2 Reason codes and trigger conditions

`routing.REASONS` defines 21 codes (`routing.py:22-112`); the ones actually emitted from `handle_turn`:

| Code | Trigger | Cite |
|---|---|---|
| `out_of_scope` | `intent.intent == "unsupported"` (identity/fault/liability/compare) | `core.py:903-928`; `intent_rules.py:14-27` |
| `need_clarification` | `intent.need_clarification` or `intent=="clarify"`, level ≠ A2, and not `_query_substantive()` (video + ≥8 chars) | `core.py:939-970` |
| `direct_answer` | A0 (metadata / general / capability questions) | `routing.py:200-201` |
| `retrieve` / `read_report` | A1: `intent=="search"`, or has `task_id` | `planning.py:115-119`; `routing.py:192-193` |
| `forced_fast` | `mode=analysis` (`context.reasoning="off"`) | `routing.py:133-134` |
| `forced_deep` | `mode=deep` (`context.reasoning="deep"`) | `routing.py:135-136` |
| `deep_disabled_by_setting` | `PANOPTES_AGENT_DEEP_REASONING=false` | `routing.py:137-138`; `config.py:283` |
| `vision_unavailable` | resolved profile lacks vision or model | `routing.py:139-140`; `core.py:468` |
| `prompt_requests_depth` | `intent.slots.deep_reasoning` | `routing.py:141-142` |
| `index_missing` | A2 with no ready `temporal_segments` | `routing.py:143-144`; `core.py:1144-1151` |
| `question_type_needs_sequence` | `question_type ∈ T2..T7` **and** index ready | `routing.py:18, 145-146` |
| `single_pass_sufficient` | fallback of `deep_decision` | `routing.py:147` |
| `agent_explore` | open question (`_EVENT_TERMS` × `_OPEN_PATTERNS`) + single video + auto + observe_agent present, A3/A4 downgraded | `core.py:660-692, 873-884, 1156-1160` |
| `explicit_window` | `_explicit_seconds(text)` hits (`第N秒`, `M:SS`) + single video + auto + vision | `core.py:641-643, 1161-1167`; `query_time.py:16-30` |
| `look_requested` | `_LOOK_QUESTION_RE` hits (`放大|逐帧|倒回|看清|细看|接触|碰撞瞬间|zoom|frame-by-frame`) | `core.py:629-633, 1168-1172` |
| `event_level_task` | A3: `intent=analyze` + event terms, or open exploration not downgraded | `planning.py:77+`; `routing.py:194-199` |
| `write_action` | `intent=="act"` at A3/A4 | `routing.py:195-196` |
| `multi_video` | A4 (`video_ids` ≥ 2) | `routing.py:197-198` |

### 7.3 Which phrasings fall to the deterministic path (no agentic exploration)

The ReAct branch requires **all** of: `observe_agent` non-None (runtime not `off`, `agent_api.py:585`), `vision_ok`, exactly 1 video, `context.reasoning == "auto"`, not a metadata/general question, **and** one of {open exploration, look regex, follow-up T2/T3/T5/T7 with `prior_scanned`} (`core.py:695-713`).

Therefore these do **not** get agentic exploration:

| Phrasing | Why | Cite |
|---|---|---|
| "这个视频里有几个人 / 有多少辆车" | count question; matches `intent=observe` but no look keyword and no event term → no ReAct; deterministic A2 with ≤40 frames | `core.py:629-633, 660-670`; `intent_rules.py:42-48` |
| "分析一下这段视频" (vague) | `intent=analyze` but no `_EVENT_TERMS` → not open exploration, not event-level | `core.py:646-652, 768-774` |
| Any question in `mode=analysis` | `context.reasoning="off"` → `_should_react_observe` false → deterministic A2 or A1 | `agent_api.py:303-305`; `core.py:700-701` |
| Any question in `mode=deep` | `reasoning="deep"` → ReAct disabled; goes to `ReasoningController` | `core.py:700-701`; `core.py:1182` |
| Two or more videos attached | `video_count != 1` | `core.py:698-699` |
| No vision profile | `vision_ok` false → single deterministic pass that says "no frames viewed" | `core.py:698, 1259-1281` |
| "这个视频拍摄时间/分辨率" | metadata question short-circuits to A0 | `core.py:702-703`; `planning.is_metadata_question` |
| Product/UI questions ("AR HUD 在哪") | `product_ui_question` short-circuit in intent | `intent.py:87-97` |

Note the inversion: **`mode=deep` never uses the ReAct loop, and `mode=auto` + look keyword is the only way into it.** The "unified" ReAct loop (spec 024) is therefore a narrow A2 sub-branch, not the main path.

---

## 8. DEAD CODE / DUPLICATION

### 8.1 Live loops (4) and their reachability

| Engine | Reached from `/api/agent/chat`? | Call chain | Cite |
|---|---|---|---|
| `openjiuwen.ReActAgent` (harness) | **yes**, A2 look/open-explore branch only | `agent_api.py:588` → `answer_with_fallback` → `PanoptesAgentRuntime.run` → `HarnessRuntime.run` → `Runner.run_agent` | `agent_api.py:604`, `agent_runtime.py:1236`, `harness/runtime.py:412` |
| `ReasoningController` | **yes**, A2 deep branch | `agent_api.py:613` → `handle_turn` → `_deep_reasoning` → `controller.run` | `core.py:532, 1184`; `controller.py:153` |
| Deterministic A2 (no loop) | **yes**, default A2 | `core.py:1242` → `_vision_observations` | `core.py:229` |
| `assistant.answer` single call | **yes**, fallback | `answer_with_fallback` → `assistant.answer` | `agent_runtime.py:1401-1404` |
| Opsis P2 agent | **no** (pipeline only) | `pipeline/agent_stage.decide_p2` | `agent_stage.py:168, 298` |

Second chat entry (also live): `POST /api/conversations/{conv_id}/messages` (`platform/app.py:1981`) → for video-less chat → `conversations.reply_without_task` (`app.py:2043-2059`) → `answer_with_fallback` **with history** (`conversations.py:867, 885`). So the same ReAct runtime is invoked from two routes with different `history` values.

### 8.2 Not reachable / never executed

| Item | Evidence |
|---|---|
| `agent/reasoning/review.py` (544 lines, immutable reports/feedback) | zero imports under `src/` (`grep -rn "reasoning.review\|import review"` → none); not referenced by `cli.py` |
| `agent/reasoning/hypotheses.py`, `reliability.py` | zero imports under `src/` |
| `harness/toolkit.build_skopos_tools` | exported at `harness/__init__.py:17`, never called; the four functions only return `service_unavailable` (`harness/toolkit.py:14-25`) |
| `TOOL_SPECS` entries `run_recipe`, `propose_action`, `search_videos_by_*`, `search_task_artifacts`, `get_evidence`, `get_claims`, `list_recipes`, `classify_intent`, `preview_plan`, `get_event_evidence`, `get_report_facts` | declared (`harness/specs.py:288-484`), assigned to `skopos`/`aletheia`/`noesis` role tables (`:561-568`) whose roles are `assembly_only` (`:511-534`), and no code registers them |
| `settings.agent_evidence_min` | defined at `platform/config.py:246`, **never read anywhere** |

### 8.3 Duplication

| Duplicate | Detail |
|---|---|
| Two evidence pipelines | A2 inline focus block (`core.py:360-419`, calls `eyes.run` directly) vs `eyes_tools.inspect_window` (`eyes_tools.py:267`) — same primitives, two implementations, two different clamp behaviors (inline uses `roi_focus.FocusRegion`, no scene clamp). This contradicts `AGENTS.md:270` ("A2 已…换成调用工具"). |
| Two scene probes | `core._scene_domain` (`core.py:500-513`) and the `probe_scene` tool (`agent_runtime.py:497-559`) both call `scene_guard.cached/probe` and write the same cache. |
| Two run-record systems | `agent/run_record.py` (`agent_run_records`) vs `agent/harness/runlog.py` (`agent_runs`/`agent_steps`/`agent_decisions`). Chat writes to the latter (`agent_runtime.py:1304`), `handle_turn` writes to the former (`core.py:1335`). |
| Two "plan" concepts | `planning.plan_for` A3 plan (`core.py:974`) vs `plan_tools.ToolPlan` evidence plan (`plan_tools.py:30`) vs `harness/toolkit` recipe plan — three different `plan` shapes in one conversation payload. |
| Two frame samplers | `media.frames.extract` used by `eyes` and `adapters.extract` with different fps caps (`eyes.py:108, 155`; `adapters.py:90`), plus `_sample_video_frames` in `agent_runtime.py:356` (a third, cv2-only). |

---

## TOP 10 BOTTLENECKS

Ranked by how much each blocks *"an agent with a role that analyzes video as earnestly as a human, with no artificial caps"*. "Minimal change" means the smallest code edit that removes the block, not a redesign.

| # | Bottleneck | file:line | Why it blocks | Minimal change |
|---|---|---|---|---|
| 1 | **3 evidence calls per turn, hardcoded** | `agent_runtime.py:277` | A human watching a 3-minute video does not stop after three looks. This single `if` makes every other budget irrelevant — 3 × 12 frames = 36 frames for any duration. | Replace `eyes_calls >= 3` with a budget object (`max_evidence_calls`, `max_evidence_frames`) read from settings; return the remaining budget in every payload so the model can plan. |
| 2 | **Scene window clamp 6–12 s** | `eyes_tools.py:188-190` (policies `:57-92`) | Makes the canonical *overview/scan* physically impossible: `scan(0, 180)` becomes `scan(0, 6)`. The agent literally cannot look at the whole video in the loop. | Exempt `scan` from `max_window_s` (scan is a sampler, not a look), keep the cap for `zoom`/`dense_frames`; surface `clamped_to_scene_window` to the model as a first-class field (already computed at `:186-190`). |
| 3 | **No fine→coarse ascent** | absent; `revisit_reason` always `None` (`locate.py:193`), only `_novel_windows` (`controller.py:744`) | The known failure mode from the literature: an early wrong localization is unrecoverable. `assess` can say "insufficient" but the next round asks the same scorer for more windows, never a parent interval. | Add one operation `ascend(parent_window)` in the controller: when `assess.reason in ("coverage_insufficient","no_event_boundary","chain_incomplete")` and no new evidence group appeared, widen to the parent segment (or `_uniform_windows`) and set `revisit_reason="ascend"`. Field already exists in the trace. |
| 4 | **Window choice never reaches the model** | `locate.py:19-24, 250-315`; `controller.py:187-191` | The agent cannot decide *where* to look in the deep path — a fixed linear scorer does. "Who decides" is answered by `WEIGHTS`, not by the role. | Expose `locate` results as a read-only tool (`list_candidates(start,end)`) and let the controller accept a model-chosen `candidate_id` in the plan steps (schema already allows `t0/t1` per step, `plan_tools.py:21-22`). |
| 5 | **Run bounds: 6 iterations / 12 tool calls / 130 s** | `harness/runtime.py:373`; `agent_runtime.py:1282, 1286` | Caps the loop at six model turns and two minutes — a human "earnest" pass over 3 minutes of video is longer than that. | Make `max_iterations`/`max_tool_calls`/`timeout` a per-request budget (the class already supports it, `harness/budget.py:25-31`) and let the entry point set it from the user's request; remove the `max(base,130)` floor in favour of an explicit `agent_media_timeout_s`. |
| 6 | **12 frames per evidence call** | `eyes.py:84, 119, 143` | An "earnest" look at a 3 s contact at 12 frames is 4 fps; at a 12 s window it is 1 fps — below the `reasoning/assess.py:73-81` self-imposed 1 fps threshold for second-level claims. | Parameterise `max_frames` through `inspect_video_window` (arg with default), let `dense_frames` trade window length for fps explicitly, and record `fps` in the payload (already recorded at `eyes.py:161`). |
| 7 | **Chat turn has no history** | `platform/agent_api.py:610` (`history=None`) | Every turn restarts blind: the agent cannot build on "I already looked at 4–8 s". Directly contradicts the "earnest analyst" role and makes 3-call budgeting irrational. | Pass `memory.compact_history(conversation_history(...))` into `answer_with_fallback` — the legacy route already does exactly this (`conversations.py:867`). |
| 8 | **No entity tracking / ReID in the loop** | absent; `observe.py:206-219` has no `track_id`; `identity_ambiguous=False` hardcoded (`controller.py:375`) | Without identity across shots the agent cannot answer "the same person/car", which is where human video analysis spends most of its time. | Attach the existing `MultiObjectTracker` (`perception/mot.py:148`) to `LLMVisionAdapter.extract`, put `track_ids` into `Observation.attributes`, and feed them to `link.build_chain` (which already models `same_entity`, `link.py:42`). |
| 9 | **Evidence gate exists only on the deep path** | `reasoning/answer_gate.py:7-40` vs `core.py:733-761` | Chat answers are published with a coverage sentence and no gate; `_a2_answer_from_react` never sets `evidence_status`. The design space's third hard gate is missing exactly where most answers come from. | Call `answer_gate.apply_answer_gate` in `_a2_answer_from_react` with `evidence_sufficient=bool(windows)`, `negation_eligible=False` unless the window set covers the claim. |
| 10 | **No trace compression / no reusable investigation state** | `harness/context.py:48-62` only truncates; `run_record.py:18-25` whitelists | The loop cannot carry "what I have established so far" across turns or rounds, so longer budgets would just produce more disconnected looks rather than a progressing investigation. | Add a per-conversation `investigation_state` (observed windows + findings + open questions) written by the controller and the ReAct loop, injected as a short structured block; reuse `memory.state_payload` (`memory.py:65`) as the carrier. |

### Runner-up blockers (would be #11–#14)

| Bottleneck | file:line | Note |
|---|---|---|
| `frames_per_window` reads a setting that does not exist | `budget.py:43` vs `platform/config.py:286-307` | Dead knob: always 10; operators cannot tune it. |
| Anti-loop rule only in the controller | `controller.py:738-760` vs `agent_runtime.py:273` | ReAct can burn all 3 calls on one interval; no `seen_windows` state. |
| `pose` is a shell, `posture` is bbox geometry | `eyes.py:305-316`; `eyes_tools.py:95-107` | Any "is the person lying down" question is answered by aspect ratio only. |
| `get_task_report` truncates at 8000 chars | `agent_runtime.py:727` | Long bilingual reports (13k+ chars per AGENTS.md) cannot be fully read by the agent. |
