# Validation Report: `046-dossier-reducer-closure`

- **Date**: 2026-11-18
- **Branch**: `kimi/agentic-video-deep-reasoning` (code/SpecKit reviewed & prepared for commit)
- **Status**: **47/48 verified (`T001–T032, T034–T048`)**; **`T033` `pending_real_gateway`** (honestly blocked on host gateway/profile availability)

---

## 1. Delivered Scope & Real Defects Resolved

1. **US1–US2 · 在线工具带、覆盖投影与案卷身份** (`agent_runtime.py`, `core.py`, `harness/specs.py`, `session/runtime.py`, `rails/planning_rail.py`):
   - `refer_window`、`reid_compare`（附真实视频裁片抽帧而非 `(None, None)`）、`interact_attribute`、`segment_mask` 与 `tenant_id + user_id` 隔离的只读检索/语音/证据/Claim 查询工具正式注册进 `ROLE_TOOLS["assistant"]` 与 `_make_tools`。
   - 修复 `core._reply_from_runtime` → `_a2_answer_from_react` 从权威 `WorkingSet.coverage_cube` 投影用户侧 `watched_frames`、`observed_windows`、`unseen` 与 `not_fine`。
   - 修复 `_infer_session_claim_types`、`_session_contract`（换视频更新 `scope.source_ids` 并剥离过期一次性交付）、`_session_graph`（禁止覆写 `QuestionNode.text`、区分父子追问 vs 归档旧根）、`SessionRuntimeAdapter` 严格 `unknown_question_id` / `unknown_hypothesis_id` 拒答与有界 `dossier_view`。
2. **US3 · 确定性 Reducer、`043 T186` EntityRegistry 接线与句柄闭环** (`session/reducer.py`, `session/handles.py`, `session/runtime.py`, `agent_runtime.py`):
   - `WorkingSetReducer` + `EntityRegistry` 正式并入 `SessionRuntimeAdapter` / `reducer` 热路径，实现 `detection_count` / `unique_tracklet_count` / `candidate_entity_count` / `unique_entity_count` 四口径分离（`check_session_architecture.py --wiring-only`: **8/8 critical wired**，关闭 `043 T186`）。
   - 修复 `agent_runtime.py` `measure_gap_window` 在持久 `scope.visual_trackers` 跨窗口复用后的 `frame_index_offset` 对齐缺陷（防止连续调用 `detect_window` → `measure_gap_window` 时因全局 `frame_index` 递增超出 `len(frames)` 而丢弃所有目标框）。
3. **US4 · 环内 `propose_claim`、去偏复核、记忆门槛与 `042` 锚点跑者** (`session/object_tools.py`, `session/graph_builder.py`, `core.py`, `scripts/eval_anchor.py`):
   - 模型在环内通过零模型工具 `propose_claim` 提交绑定已接受 `obs_*` / `mea_*` 的受控命题；取消 `review_turn_evidence_graph` 预设 `semantic_correct=True`；`core._remember_evidence_unit` 默认落 `pending_review`，仅全头命题通过四层核验后晋升 `approved`。
   - 实现 `scripts/eval_anchor.py` 统一经 `core.handle_turn` → `InvestigationSession` 驱动 MINERVA 4 臂对照；离线/夹具验证见 [`tests/integration/test_eval_anchor_runner.py`](../../tests/integration/test_eval_anchor_runner.py) 与 [`specs/042-eval-external-anchor/validation.md`](../042-eval-external-anchor/validation.md)。
4. **US5 · 多机位 `SubagentRail` 并入主链与 Trace 增量消费** (`core.py`, `session/runtime.py`, `agent_runtime.py`, `run_events.py`):
   - 拆除 `core.handle_turn` 对 `len(videos) > 1` 的 legacy `observe_agent` 旁路，`SessionTurnResult` 增加 `multi_reply`，多源协同经 `investigate_source` + `SubagentRail` + 同租户 404 隔离执行。
   - `ToolObservationHook` 改为 `last_seq` 增量消费，修复 `run_events.read_trace` 跨越 1,000 行上限的分页迭代（`tests/unit/session/test_incremental_trace_scaling.py`）。
5. **US6 · 本地 SigLIP2 ReID E2E、`043 T177` 统计门槛与零改核跨领域验证**:
   - 新增真实 `.mp4` 帧裁片 ONNX SigLIP2 (`var/models/siglip2-base-patch16-224/onnx/vision_model_int8.onnx`, `calibrated=False`) 端到端集成测试，并修复 [`src/panoptes/agent/tools/reid.py`](../../src/panoptes/agent/tools/reid.py) `"below_threshold"` 违反 `wing-a-primitives.schema.json` enum 的 schema 缺陷（改为 `"rejected"`）。
   - 关闭 `043 T177`：实现精确单侧 95% Clopper-Pearson 上界门控（[`src/panoptes/eval/investigation/statistics.py`](../../src/panoptes/eval/investigation/statistics.py)，threshold `0.05` 未下调：`n=30, k=0 -> ~9.50%` 仅 `provisional`，`n=60, k=0 -> ~4.87% <= 5%` 可正式达标），重冻 `thresholds-v2.json`（`heldout_results_seen: false`），并建立 20 槽位诚实 `status="blocked"` / `gold_origin="human_raw_media"` 的 `pilot-20` 登记表。
   - 新建两个非交通域（`sports_teaching_form` 与 `venue_safety_corridor`）的 `ScenarioPack + SkillCard` 经 `core.handle_turn` → `InvestigationSession` → 四层复核全流程验证零内核改动（`tests/integration/test_cross_domain_skill_pack_zero_core_change.py`）。
6. **Phase 10 (`T045–T047`) · Live 运行时错误透明与前端工作台接线**:
   - [`src/panoptes/agent/core.py`](../../src/panoptes/agent/core.py) (`_default_runner`) 不再把 `context["session_runtime_error"]`（如 `model_url_blocked` / `no_model` / `sdk_unavailable`）覆写为泛化 `capability_gap`，而如实输出原因码及 `PANOPTES_MODEL_URL_ALLOWED_HOSTS` 修复说明（保持 `ok=False` 与 fail-closed 契约）。
   - [`src/panoptes/platform/agent_api.py`](../../src/panoptes/platform/agent_api.py) 在 `/api/agent/chat` 返回与持久化消息载荷中补充顶层 `investigation_id`、`session_run_id` 与只读有界 `dossier_summary`，并修复 `GET /api/agent/runs/{run_id}/trace` 对 `plan.session_trace_id` 的 041 只读事件投影。
   - [`web/app/session.js`](../../web/app/session.js) 补齐 `budget.limits` 读取与 `working_set`（`question_graph` / `hypothesis_set` / `entity_graph`）摘要；[`web/app/views/chat.js`](../../web/app/views/chat.js)（`案卷工作台 / Session dossier` 抽屉 + 摘要条）与 [`web/app/views/investigations.js`](../../web/app/views/investigations.js)（并行列出 `/api/investigation-sessions`）正式接入只读 `createSessionWorkbench`，[`web/chat.html`](../../web/chat.html) 与 [`web/investigations.html`](../../web/investigations.html) 同步更新缓存版本 `?v=20261118a`。

7. **线上 500 缺陷：`QuestionGraph.delivery_ids` 与 `DeliveryState` 不同步（2026-11-18）**:
   - **现象**：`POST /api/agent/chat` 第二轮追问直接 `500`。真实报错（响应体 `detail`）：
     `ValidationError: QuestionGraph.delivery_ids 必须解析到 DeliveryState`
     （`session/state.py` 的 WorkingSet 校验；平台中间件把未捕获异常统一转成
     `internal_error` 500 且**不记 traceback**，所以服务端日志里看不到堆栈——这是本次定位耗时的主因）。
   - **根因**：上一轮的问题节点会带着旧的 `delivery_ids` 继承到下一轮（`core._session_graph`
     的追问/归档分支保留 `prev_questions` 原样），而账本 `core._turn_deliveries` 把
     "本轮不再要求的一次性交付"移出账本（`_session_contract` 的注释即
     *one-off deliverable requests are strictly per-turn*）。两边口径不一致 → 图引用解析不到账本项。
     线上复现的会话是 `inv_1621b0330f3bdbd9ace53141`（第 1 轮问"统计本片段内：传球多少次…"
     命中"片段"→ 产生 `del_67905ad3cc2d`；第 2 轮"对，我需要你全片分析"不要求任何交付物）。
   - **修法**（[`src/panoptes/agent/core.py`](../../src/panoptes/agent/core.py)）：新增
     `core._surviving_delivery_ids()` 作为**唯一口径**——"本轮仍成立的交付 id" =
     本轮 TaskContract 要求的交付 ∪ 上一轮**已交付**（delivered）的交付；
     `_session_graph`（继承节点裁剪引用）与 `_turn_deliveries`（账本保留项）同时改用它，
     图与账本从此同步裁剪。已交付的交付 id 继续成立（产物是既成事实）。
   - **回归**：[`tests/integration/test_session_delivery_reference_regression.py`](../../tests/integration/test_session_delivery_reference_regression.py)
     两个用例走真实 `InvestigationSession.create/turn` + 生产版图/账本构建器；
     **先红后绿**已留证：临时回退修复后第 1 个用例报出与线上完全同一句
     `QuestionGraph.delivery_ids 必须解析到 DeliveryState` 与同一 id `del_67905ad3cc2d`。
   - **诚实边界**：本修复只解决"引用与账本不同步导致 500"，**不改变**交付语义——
     本轮不再要求的一次性交付仍然不跨轮结转（沿用既有单测
     `tests/unit/session/test_dossier_identity_and_view.py` 的 "delivery must NOT stick" 断言）。

---

## 2. Verification Ledger (Observed Post-Edit Results)

| Check / Command | Observed Result | Scope & Honest Notes |
|---|---|---|
| `ruff check src tests` | **Exit 0 (`All checks passed!`)** | Full codebase + tests after last code edit |
| `./scripts/check-secrets.sh` | **Exit 0 (`0 命中`)** | Repo secret scanner |
| `.venv/bin/python scripts/check_i18n.py --check` | **Exit 0 (`STRINGS=579`, `pairs_checked=1308`, `missing=0`)** | Backend i18n pair parity |
| `.venv/bin/python scripts/dispatch_fingerprint.py --check` | **Exit 0 (`OK dispatch baseline dbc4c5f95a060fe5`)** | Reviewed removal of `len(videos)>1` bypass, `_default_runner` runtime error forwarding, and helper extraction keeping `handle_turn` `ifs=20 <= 20` |
| `.venv/bin/python scripts/check_session_status.py --check` | **Exit 0 (`156/187 tasks complete`)** | `043` ledger synced |
| `.venv/bin/python scripts/check_session_traceability.py --check` | **Exit 0 (`ok: true`, `fr_count=91`, `sc_count=27`, `task_count=187`)** | `043` FR/SC/Task traceability |
| `.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE` | **Exit 0 (`157 files`, `wiring 8/8 critical`, `no unreviewed growth`)** | Working-tree combined fingerprint `0521313dd7086f8a73b430d3e906b22b6c44b564b20534c18fc577655201072a` |
| `node --check` (`session.js`, `views/chat.js`, `views/investigations.js`) | **Exit 0** | ES module syntax check via `/usr/local/bin/node` |
| `.venv/bin/python web/tools/check_session_workbench.py --skip-browser` | **Exit 0 (`node.ok=true`, `components=7`, `statuses=6`, `apiCalls=6`)** | Browser skipped (`--skip-browser`) |
| `.venv/bin/python scripts/check_benchmark_isolation.py` | **Exit 0 (`ok: true`, `files_scanned=17`)** | Zero benchmark leakage into production paths |
| `.venv/bin/pytest -v tests/contract/test_046_live_frontend_wiring.py tests/contract/test_046_dossier_contracts.py` | **Exit 0 (`6 passed in 3.23s`)** | Direct contract proof for `046` schemas + `T045–T047` |
| Targeted `046` + `session` + contract/regression/integration suite (`--deselect ...test_repository_baseline_is_real_and_default_gate_passes`) | **Exit 0 (0 failures, 7 pre-existing skips)** | Skips: `test_anchor_boundary.py:76` `[1]` + `test_five_question_loop.py` pre-043 legacy static-plan skips `[6]`. Covered `tests/unit/session`, `tests/contract/session`, `test_harness_specs.py`, `test_anchor_boundary.py`, `test_046_*`, API contracts (`dossier/session/chat/routing_v2/wing_a/wing_b/evidence_units/trace_event`), `test_session_cutover.py`, `tests/integration/session`, and 14 integration suites (`ffmpeg` in `PATH`) |
| `.venv/bin/pytest -q tests/unit/session/test_check_session_architecture.py` | **21 passed, 1 expected failure (`HEAD` vs `WORKTREE`)** | `test_repository_baseline_is_real_and_default_gate_passes` compares `architecture-baseline.json` against committed `HEAD` (`507ac70d...`) while `046` changes remain uncommitted in `WORKTREE` (`47bafc6e...`) |
| `.venv/bin/python web/tools/smoke.py` | **Exit 1 (environment missing binary)** | Playwright `chrome-headless-shell-mac-arm64` not installed locally (`.../ms-playwright/chromium_headless_shell-1248/...`) |
| `.venv/bin/pytest -q tests/integration/test_session_delivery_reference_regression.py` | **Exit 0 (`2 passed`)** | 线上 500 回归：真实 `InvestigationSession.create/turn` + 生产版图/账本构建器；先红后绿已留证（回退修复即复现同一 id `del_67905ad3cc2d`） |
| 线上重放（`POST /api/agent/chat`，同一会话 `c_3c00193d40dea30f` 的第 2 轮追问） | **修复前 `500` → 修复后 `201`（28.4s，`routing.engine=panoptes.InvestigationSession`）** | 服务重启后同一请求体复现：`http=500` + `detail=ValidationError: QuestionGraph.delivery_ids 必须解析到 DeliveryState` → 修复后正常返回 |

---

## 3. Live `localhost:18898` Diagnosis & Pending Real-Gateway Items

- **`T033` (`pending_real_gateway`)**: Host `var/panoptes.db` has `model_profiles == 0`, so the live 12-item MINERVA 4-arm benchmark in `scripts/eval_anchor.py` has not been executed yet (`SC-007` remains `[provisional]`).
- **`localhost:18898` live reproduction (`var/platform.db`, `tennis.mp4`)**:
  - Live server `PID 74751` (`python -m panoptes.platform serve --host 127.0.0.1 --port 18898`, started `2026-11-18 10:29:08`) routed `POST /api/agent/chat` through `panoptes.InvestigationSession` (`inv_525e2cd2807c073b7e0179b7`, `working_set` rev `7`, `trc_4e8f6000a83e24503034e942`).
  - Its configured default gateway hostname (`st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com`) resolves via local DNS/proxy to reserved fake-IP `198.18.81.127` (`198.18.0.0/15`), which `modelconfig.validate_endpoint()` blocked (`model_url_blocked`) because `PID 74751` ran without `PANOPTES_MODEL_URL_ALLOWED_HOSTS`.
  - Verification with `PANOPTES_MODEL_URL_ALLOWED_HOSTS=st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com` confirmed `try_build_session_turn_runner` assembles cleanly with all **43 tools** (`err=''`, `runner=True`).
- **Remaining unverified at quality/benchmark level**:
  - Real LLM gateway live multi-turn quality/latency benchmarks and MINERVA 12 items (`T033` / `SC-007`),
  - Real `60`-example human-annotated evaluation for `043 SC-009` (`pilot-20` slots remain `status="blocked"`),
  - Legacy `web/tools/smoke.py` browser screenshot batch (`chrome-headless-shell` not installed; live Chrome CDP verification ran on `welcome.js` → `chat.js` with `basketball.mp4` and `tennis.mp4` separately).

---

## 4. Post-T048 通用推理、实时思考可视化与提交前 SpecKit 复核闭环 (2026-11-18)

- **通用多步推理与前后端实时反馈**:
  - [`src/panoptes/platform/chat_progress.py`](../../src/panoptes/platform/chat_progress.py) + [`src/panoptes/platform/agent_api.py`](../../src/panoptes/platform/agent_api.py): 为 `auto` / `analysis` / `deep` 绑定视频的首轮与追问统一支持 `Prefer: respond-async` / `respond_async=true` 立即返回 `202`，后台经 `SessionRuntimeAdapter` / `ChatProgressRecorder` 实时推送脱敏步骤并落盘 `thinking_steps`。
  - [`web/app/views/welcome.js`](../../web/app/views/welcome.js) / [`web/app/views/chat.js`](../../web/app/views/chat.js) / [`web/app/cards.js`](../../web/app/cards.js) / [`web/app/a2ui.js`](../../web/app/a2ui.js) / [`web/app/answer.css`](../../web/app/answer.css): 保持原有色板不变，实现首屏上传即跳转实时对话流、可折叠运行中/持久化思考过程、清晰任务栏，以及 A2UI 结构化 `list` / `bullet_list` / `metrics` / `key_values` 卡片与 `no-cache` 静态资源更新；在本地 Chrome 对 `basketball.mp4` 与 `tennis.mp4` 完成上传→`202`→实时步骤→完成展示实跑（`tennis.mp4` 端到端跳转 `16.19s`，控制台零报错）。
- **代码评审与宪法/SpecKit 门禁修复**:
  - **独立性门修复**（[`src/panoptes/agent/session/runtime.py`](../../src/panoptes/agent/session/runtime.py)）：纠正 `fast_model == strong_model` 时误标 `different_method` 的越权放行，恢复严格 `same_model_same_context` 与 `body_eligible=False`（`test_same_model_or_missing_pixels_keeps_claim_unpromoted_and_blocks_answered` 恢复通过）。
  - **显式预算扩展审批**（[`src/panoptes/agent/session/service.py`](../../src/panoptes/agent/session/service.py), [`src/panoptes/agent/core.py`](../../src/panoptes/agent/core.py)）：移除 `_turn_start_snapshot` 中无审批静默扩大 `ledger._limits` 的逻辑（恢复 `test_overspend_turn_is_blocked_before_provider` `429 budget_exceeded`），改为对话追问显式传入 `user` 审批凭证走 `ledger.expand`。
  - **分发与架构基线收紧**（`core.py`, `tests/unit/test_dispatch_branch_growth.py`, `dispatch-baseline.json`, `architecture-baseline.json`）：将 `_default_runner_unavailable_reply` 与 `_merge_captured_turn_reply` 抽离为顶层私有辅助函数并修复 `F821`，使 `core.handle_turn` 的 AST `if` 计数从 `21` 降至 `20`（单元测试棘轮同步收紧 `21 → 20`），更新基线指纹至 `dbc4c5f95a060fe5` / `0521313d...`。
  - **交付词与静态门禁对齐**: `deliverables.py` 补充 `"给我一个片段"` 等显式剪辑表达（避免 `"统计本片段内…"` 误触发 `clip`）并同步集成回归用例；`eyes.py` 保留 `"禁止推断区域外"` 约束；`eval/benchmark/runner.py` 假键替换为短占位符通过 `test_no_secrets.py`；`scripts/check_pack_entrypoints.py` 改用整词边界匹配消除 `audio.py` `PackageNotFoundError` 误报；同步前端 `chat.js` / `welcome.js` 对 `api.js?v=20261118d` 的模块缓存版本。
- **提交前实跑验证结果（最终代码修改后）**:
  - `ruff check src tests`、`node --check`、`./scripts/check-secrets.sh`、`check_i18n.py --check`、`check_claims.py --check --paths web`、`check_no_ladder.py`、`dispatch_fingerprint.py --check`、`check_session_architecture.py --check --tree WORKTREE`、`check_session_status.py --check`、`check_session_traceability.py --check`、`check_benchmark_isolation.py`、`check_benchmark_traceability.py --check`、`check_pack_entrypoints.py`、`check-prerequisites.sh --json`、`web/tools/check_session_workbench.py --skip-browser`：全部 **Exit 0**。
  - `tests/unit`（deselect 提交前 `HEAD` vs `WORKTREE` 单条 `test_repository_baseline_is_real_and_default_gate_passes`，提交后复跑该测试文件验证通过）：**Exit 0**。
  - `tests/contract` + `tests/security` + `tests/regression` + `tests/property` + `tests/falsification` + `tests/e2e`：**Exit 0（0 failures）**。
  - 离线模式核心集成套件（`test_session*.py`, `test_multi*.py`, `test_eval*.py`, `test_flow*.py`, `test_zone*.py`, `test_reasoning*.py`, `test_platform_api.py`, `test_counterfactual_dynamic_workflow.py`, `test_cross_domain_skill_pack_zero_core_change.py`, `test_045_ablation_harness.py`, `test_dynamic_workflow_backtrack.py`, `test_local_siglip2_reid_e2e.py`, `tests/integration/benchmark`）：**Exit 0（0 failures, 2 pre-existing skips）**。
