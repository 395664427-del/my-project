---
description: "Task list for 054 investigation-precision-speed-scale"
---

# Tasks: 054 勘查精准度、提速、零空转与 30 分钟+ 长视频可扩展性修复

**Input**: Design documents from `/specs/054-investigation-precision-speed-scale/`  
**Prerequisites**: [spec.md](spec.md), [plan.md](plan.md), [specs/_registry/README.md](../_registry/README.md), [Constitution v1.6.0](../../.specify/memory/constitution.md)

**Tests**: 本规格采用 **TDD 优先（红灯 → 实现 → 绿灯）**；每个用户故事先写对应失败单测，再改业务代码。

**Organization**: 任务按用户故事（US1–US5）分阶段组织，每个故事独立可测试、可增量交付；**严禁为 `input_tokens`/`output_tokens` 设置硬熔断上限，严禁修改 `core.py:handle_turn` 与 `loop/dispatch.py`**。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行执行（不同文件、无前置依赖）
- **[Story]**: 所属用户故事（`US1`–`US5`）
- 每条任务明确给出精确文件路径与验证点

---

## Phase 1: Setup & Baseline Verification（环境与基线核验）

**Purpose**: 确认当前工作区状态、既有三大门禁基线与零回归起点。

- [x] T001 核验基线门禁状态（不改代码）：运行 `.venv/bin/python scripts/dispatch_fingerprint.py --check`（确认 `dbc4c5f95a060fe5`）、`.venv/bin/python scripts/check_i18n.py`（确认 `missing=0`）、`.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE`，记录基线输出
- [x] T002 [P] 核验目标测试基线：运行 `.venv/bin/python -m pytest tests/unit/test_budget_rail_unification_053.py tests/unit/test_runtime_ergonomics_053.py tests/unit/session/test_stop_policy.py -q`，确认 053/052 既有测试全绿再开始修改

**Checkpoint**: 基线清晰，无脏门禁，可进入各用户故事实施。

---

## Phase 2: Foundational（共享护栏与不变量确认）

**Purpose**: 确立所有用户故事共享的红线不变量测试夹具。

- [x] T003 创建共享不变量与回归断言测试骨架 `tests/unit/test_invariants_054.py`，锁定两条不可违反红线：① `HarnessBudget()` 与 `AgentRuntime._prepare` 中 `max_input_tokens == 0`、`max_output_tokens == 0`；② `_session_contract` 产出的 `budget_limits.input_tokens is None`、`output_tokens is None`（FR-008）

**Checkpoint**: 无 token 硬上限红线已由自动化测试锁死，US1–US5 可按优先级推进。

---

## Phase 3: User Story 1 - 零空转收敛与无失忆工作记忆 (Priority: P1) 🎯 MVP

**Goal**: 彻底消灭预算触顶后的 29×–58× 空转死循环（D1）、修复 VWM 90 字套话截断与 `win=na` 引发的主循环失忆幻觉（D2）、根除 `partition=="inspected"` 假阴性 `[NEG]` 污染并同步 `WorkingSet.compression`（D3）。

**Independent Test**: 运行 `.venv/bin/python -m pytest tests/unit/test_spin_loop_and_vwm_054.py -q` 全绿。

### Tests for User Story 1 (TDD — 先写失败测试) ⚠️

- [x] T004 [P] [US1] 在 `tests/unit/test_spin_loop_and_vwm_054.py` 编写 4 组失败单测：
  1. `test_budget_exhausted_terminates_without_spin_loop`：模拟 `HarnessBudget(max_tool_calls=2)` 耗尽后模型持续尝试调非控制工具，断言额外 `budget_exceeded` 拒签轮次 `== 0` 且 1 步内触发无工具收尾/`force_finish`（FR-001）；
  2. `test_fold_tool_message_preserves_window_and_salient_facts`：输入含 80 字“① 视角与时钟…”开头、第 122 字含“黄衣外卖骑手”、`window=[42.0, 45.8]` 的真实工具返回 JSON，断言输出含 `win=42.0-45.8s` 且保留“外卖”关键词（FR-002）；
  3. `test_inspected_observations_do_not_pollute_negative_memory`：提交 10 条普通 `partition=="inspected"` 观察，断言 `pinned_negative_count == 0`；提交显式否定评估记录时才出现 `[NEG]`（FR-003）；
  4. `test_folding_syncs_workingset_compression_and_dedupes_events`：触发折叠后断言 `WorkingSet.compression.applied is True`、含 `dropped_counts`/`recovery_refs`，且同一 `working_set_revision` 连续触发不重复发 `context_budget_folded`（FR-004）

### Implementation for User Story 1

- [x] T005 [P] [US1] 修改 `src/panoptes/agent/harness/policy.py`（`ToolPolicy.wrap._precheck`）与 `src/panoptes/agent/harness/rails/planning_rail.py`、`src/panoptes/agent/harness/rails/completion_rail.py`：预算耗尽置位后，在下一轮 `BEFORE_MODEL_CALL` 将 `ctx.inputs.tools` 收缩为仅控制工具或空并注入双语收尾提示；若仍触发第二次耗尽/空工具循环则立即 `ctx.force_finish` 移交 `_synthesize_partial_wrapup`（FR-001）
- [x] T006 [P] [US1] 修改 `src/panoptes/agent/harness/visual_working_memory.py`（`_fold_tool_message_text` + 新增 `_extract_salient_observation_snippet`）与 `src/panoptes/agent/effort.py`（`keep_recent_tool_messages` 调至 `medium:6 / high:8 / max:10`）：兼容 `[t0, t1]` 与 `{t_start, t_end}` 窗口提取消除 `win=na`；剥离首行模板套话并保留 ≤360 字含时间/实体/动作的核心事实（FR-002）
- [x] T007 [US1] 修改 `src/panoptes/agent/harness/visual_working_memory.py`（`sync_working_set` / `apply_to_context_window`）与 `src/panoptes/agent/session/runtime.py`：移除 `partition=="inspected"` 自动生成 `NegativeMemorySpan` 的逻辑，改为仅由真实否定评估生成 `[NEG]`；折叠时将 `compression` 声明写回 `_runtime_updates["compression"]` 并按 `(working_set_revision, folded_obs_ids)` 去重轨迹事件（FR-003, FR-004）
- [x] T008 [US1] 运行 `.venv/bin/python -m pytest tests/unit/test_spin_loop_and_vwm_054.py tests/unit/test_budget_rail_unification_053.py tests/unit/test_runtime_ergonomics_053.py -q` 验证 US1 全绿且 053 无回归

**Checkpoint**: US1 独立通过；预算空转清零、工作记忆不再失忆或误标 `[NEG]`。

---

## Phase 4: User Story 2 - 轻量化 `WorkingSet` 持久化与高清小目标感知 (Priority: P1) 🎯 MVP

**Goal**: 消除 `CoverageCube` 帧时间戳 3 倍冗余写入（压降 90%+ DB 体积与 52–93s Phase-B CPU 锁，D4）；修复 >45s `dense_frames`/`zoom` 静默丢 `detail="high"`（D5a）与 `zoom` 默认 `[0..1]` ROI 拒签 23/93 次（D5b）。

**Independent Test**: 运行 `.venv/bin/python -m pytest tests/unit/test_workingset_and_vision_054.py -q` 全绿。

### Tests for User Story 2 (TDD — 先写失败测试) ⚠️

- [x] T009 [P] [US2] 在 `tests/unit/test_workingset_and_vision_054.py` 编写 4 组失败单测：
  1. `test_coverage_cube_compact_serialization_and_legacy_compat`：提交 50 条各 32 帧的观测至 `WorkingSet`，断言序列化 `len(state_json) < 300_000` 字节、50 次提交总耗时 `< 3.0s`，且无 3 倍重复 `timestamps`；同时验证可无损反序列化旧版含完整 `estimation_reason` 字典的历史快照（FR-005）；
  2. `test_dense_frames_gt12_preserves_high_detail`：mock `LLMClient.call_vision`，验证 `dense_frames(max_frames=24)` 对 `>45s` 视频不以 `detail=None` 发送，而是通过 `detail="high"`（或 `<=12` 帧高清分片并发合并）调用且单批载荷 `<= 7 MB`（FR-006）；
  3. `test_zoom_infers_normalized_roi_when_space_omitted`：用 `roi={"x": 0.3, "y": 0.05, "w": 0.55, "h": 0.35}`（不传 `coordinate_space`）在 `704×576` 视频调用 `_resolve_roi`/`tool_zoom`，断言正确裁切像素并标注 `inferred=True`（FR-007）；
  4. `test_zoom_strict_rejection_and_error_passthrough`：显式传 `coordinate_space="pixel_xywh"` + `[0.3, 0.05, 0.55, 0.35]`、越界或 `>=92%` 全画幅时仍抛精确 `RoiError`，且 `_tool_response` 顶层 `error.code` 直接透出 `roi_*` 而非笼统 `tool_unavailable`（FR-007）

### Implementation for User Story 2

- [x] T010 [P] [US2] 修改 `src/panoptes/agent/loop/runtime.py`（非指纹辅助）与 `src/panoptes/agent/session/state.py` / `src/panoptes/agent/session/runtime.py`：在 `CoverageCube` 落盘视图中剔除 `source_observations` 内重复的两份 `timestamps` 副本，收紧 `records[].timestamps` 中重复双语 `estimation_reason` 为紧凑表示，并保留完整回读兼容层（FR-005）
- [x] T011 [P] [US2] 修改 `src/panoptes/llm/client.py`（L80 `call_vision`）与 `src/panoptes/agent/agent_runtime.py`（`inspect_video_window` 视觉调用辅助函数）：对 `zoom` 显式透传 `detail="high"`；对 `dense_frames` 抽帧 `> 12` 帧时自动按 `<= 12` 帧分批并发 `detail="high"` 推理并按时序拼接观察正文，单批严守 `<= 7 MB` 载荷保护（FR-006）
- [x] T012 [P] [US2] 修改 `src/panoptes/agent/eyes.py`（`_resolve_roi`）与 `src/panoptes/agent/agent_runtime.py` / `src/panoptes/agent/session/runtime.py`：区分显式 vs 省略 `coordinate_space`，省略且四值在 `[0, 1]` 时自动推断 `normalized` 并写回元数据；错误分支在 `_tool_response["error"]` 透出具体 `roi_*` 原因码与双语修正指引（FR-007）
- [x] T013 [US2] 运行 `.venv/bin/python -m pytest tests/unit/test_workingset_and_vision_054.py tests/unit/session/ -q` 验证 US2 全绿且既有 session 契约无回归

**Checkpoint**: US2 独立通过；30m `WorkingSet` 序列化提速 95%+，灵活小目标高清与 `zoom` 一次命中。

---

## Phase 5: User Story 3 - 前缀 KV Cache 稳定化、`ToolMessage` 去重与账本精准继承 (Priority: P1) 🎯 MVP

**Goal**: 冻结 `messages[0]` 静态前缀保 KV Cache、按场景裁剪 43 全量工具、移除每条 `ToolMessage` 重复 `dossier_view`、收紧重入注入、修 `consumed/used` 跨轮错位与 `unknown_balance` 误杀重入（D6）。

**Independent Test**: 运行 `.venv/bin/python -m pytest tests/unit/test_kv_cache_and_budget_054.py -q` 全绿。

### Tests for User Story 3 (TDD — 先写失败测试) ⚠️

- [x] T014 [P] [US3] 在 `tests/unit/test_kv_cache_and_budget_054.py` 编写 5 组失败单测：
  1. `test_system_prefix_hash_immutable_across_react_iterations`：模拟 5 轮带新观测与规划更新的 `on_get_context_window`，断言 `messages[0].content` SHA-256 跨 5 轮 100% 相同，动态工作记忆与规划提示出现在尾部独立块中（FR-009）；
  2. `test_single_video_tool_scoping_trims_irrelevant_tools`：绑定单视频常规问题时注册工具数 `<= 16` 且 wire 描述总字数较全量 `19,656` 字下降 `>= 55%`；问题含“搜库/联网/任务状态”时对应工具按需放行（FR-010，宪法 IX）；
  3. `test_tool_response_omits_repeated_dossier_view`：验证成功 `_tool_response` 不含 `"dossier_view"`，且 `build_dossier_view` 不对同一提问重复输出相同 `text_zh`/`text_en` 双份长文（FR-011）；
  4. `test_reentry_injects_compact_index_not_full_prose`：重入 `reentry=1` 首步上下文增量有界且保留全部已覆盖区间指针与 `recall_observation` 索引（FR-012）；
  5. `test_multiturn_budget_inherits_used_and_unknown_unbounded_does_not_block_reentry`：构造第 1 轮 `limits["model_calls"]["used"] == 12`、`wall_s.used == 85.0`，断言第 2 轮 `_session_contract` 准确叠加；构造 `input_tokens.used = None`（`limit = None`）而 `model_calls`/`wall_s` 余量充足时，断言 `StopPolicy` 允许继续重入且 `input_tokens.used` 保持 `None`（FR-008, FR-013）

### Implementation for User Story 3

- [x] T015 [US3] 修改 `src/panoptes/agent/harness/rails/planning_rail.py`、`src/panoptes/agent/harness/visual_working_memory.py` 与 `src/panoptes/agent/harness/runtime.py`（最小接线）：保持 `messages[0]` 静态不可变，将动态规划缺口与 `[VisualWorkingMemory]`（含单点最新精简案卷状态）作为尾部动态上下文块注入，避免每轮击穿服务端前缀 KV Cache（FR-009）
- [x] T016 [P] [US3] 在 `src/panoptes/agent/agent_runtime.py` 新增 `_select_active_tool_names(scope, tools)` 并在工具装配入口接入：视频调查轮次默认保留核心视觉/检测/测量/Wing A/状态/回忆/计算工具，按提问与 `task_id` 动态放行任务/检索/联网工具（FR-010）
- [x] T017 [P] [US3] 修改 `src/panoptes/agent/session/runtime.py`（`_tool_response`、`build_dossier_view`、`run` 重入初始化）：从成功 `_tool_response` 移除重复 `dossier_view`；`build_dossier_view` 去双语重复提问；`reentry > 0` 改为注入轻量覆盖索引表 + 复核退回缺口，不倾倒历史长文本（FR-011, FR-012）
- [x] T018 [P] [US3] 修改 `src/panoptes/agent/core.py`（非指纹 `_session_contract`）与 `src/panoptes/agent/session/stop.py`（`StopPolicy`）：修正 `mc_info.get("used")` / `wall_info.get("used")` 跨轮继承；仅在 `limit is not None` 的受限维度未知时判 `unknown_balance=True`，无限额维度 `None` 不锁死重入（FR-008, FR-013）
- [x] T019 [US3] 运行 `.venv/bin/python -m pytest tests/unit/test_kv_cache_and_budget_054.py tests/unit/test_invariants_054.py tests/unit/session/test_stop_policy.py -q` 验证 US3 全绿

**Checkpoint**: US1+US2+US3（完整 P1 MVP）均已独立验证通过；空转、失忆、序列化锁、KV 失活与画质降清全部闭环。

---

## Phase 6: User Story 4 - 并发化四层裁判、防帧饥饿与诚实不确定保护 (Priority: P2)

**Goal**: 把 51–142s 串行裁判压成并发 1 轮延迟、消除 15–19 观测均分 24 帧盲审、保护“看不清/模糊”诚实局限声明不被单模型 `not_independent` 误罚重入、并将裁判成本闭环入账 `BudgetLedger`（D7）。

**Independent Test**: 运行 `.venv/bin/python -m pytest tests/unit/test_parallel_verifier_054.py -q` 全绿。

### Tests for User Story 4 (TDD — 先写失败测试) ⚠️

- [x] T020 [P] [US4] 在 `tests/unit/test_parallel_verifier_054.py` 编写 4 组失败单测：
  1. `test_review_turn_evidence_graph_runs_concurrently_with_deterministic_order`：用每次 sleep 0.3s 的 mock `judge` 评审 6 条命题，断言总耗时 `< 0.75s` 且产出 `claims`/`citations`/`verifications` 顺序与串行完全一致，单条抛异常不影响其余 5 条（FR-014）；
  2. `test_claim_binding_caps_topk_observations_to_prevent_frame_starvation`：16 条观测 + 1 条 `t=93-96s` 命题，断言绑定 `evidence_ids` `<= 4` 且优先选高密度时间重叠观测，`_readable_content` 给每条关键观测分配 `>= 6` 帧（FR-015）；
  3. `test_honest_blur_limitation_not_penalized_as_strong_negative_reopen`：单模型下包含 `**看不清的部分**：t=50–56s 画面模糊无法确认` 的陈述不被 `not_independent` 触发 `hyp_reopen_q_turn_1`，而强否定句“全片未出现任何行人”仍保留 `negative` 严格规则（FR-016）；
  4. `test_verifier_costs_committed_to_budget_ledger_and_proof`：执行 `_adjudicate_evidence_graph` 后断言 `WorkingSet.budget_ledger.entries` 包含 `session.verifier_judge` 真实条目（`model_calls`/`input_tokens`/`output_tokens`/`wall_s`），且 `review_cost_proof()` 归因列表非空（FR-017）

### Implementation for User Story 4

- [x] T021 [P] [US4] 修改 `src/panoptes/agent/session/graph_builder.py`（`review_turn_evidence_graph`）与 `src/panoptes/agent/loop/verifier_judge.py`：引入线程安全用量收集锁与 `ThreadPoolExecutor(max_workers=min(4, len(initial_heads)))` 并发评审，按原索引确定性归并；改造命题→观测匹配按时间重叠 + 分辨率权重 + 关键词精选 Top-4 观测，并在 `_readable_content` 中优先高密观测帧配额（FR-014, FR-015）
- [x] T022 [P] [US4] 修改 `src/panoptes/agent/session/graph_builder.py` 与 `src/panoptes/agent/core.py`（非指纹命题类型辅助函数）：识别明确表达画面模糊/远距/遮挡无法确认的诚实局限声明，归入单模型自审可豁免独立背书类别，不与强否定主张混同（FR-016）
- [x] T023 [US4] 新增 `src/panoptes/agent/session/verifier_accounting.py`（或复用 `main_loop_accounting.py` 模式）并接入 `src/panoptes/agent/session/runtime.py`（`_adjudicate_evidence_graph` 与 `review_cost_proof`）：将 `verifier_judge.cost_entries(judge)` 经 041 synthetic invocation-finished 写入统一 `BudgetLedger` 并传入真实 `ReviewCostAttribution`（FR-017）
- [x] T024 [US4] 运行 `.venv/bin/python -m pytest tests/unit/test_parallel_verifier_054.py tests/unit/session/test_evidence_synthesis_051.py -q` 验证 US4 全绿

**Checkpoint**: US4 独立通过；裁判提速 ≥60%、消除 1 帧盲审与误罚重入、复核成本完全透明入账。

---

## Phase 7: User Story 5 - 30–60 分钟+ 长视频全片发现不漏检与高速解码 (Priority: P3)

**Goal**: 破除 600s 分桶天花板、全局 Top-8 峰截断、随机 `cap.set` 慢解码与 `coarse_filtered_ok` 60s 假满足，并在单一循环内接入只读并发分片粗筛地图工具（D8）。

**Independent Test**: 运行 `.venv/bin/python -m pytest tests/unit/test_long_video_scale_054.py -q` 全绿。

### Tests for User Story 5 (TDD — 先写失败测试) ⚠️

- [x] T025 [P] [US5] 在 `tests/unit/test_long_video_scale_054.py` 编写 5 组失败单测：
  1. `test_effort_long_30m_bucket_and_unified_wall_budget`：验证 `duration_bucket_for(1800.0) == "long_30m"`、`duration_bucket_for(3600.0) == "long_30m"`，且 `_session_contract` 与 `AgentRuntime._prepare` 在 1800s 视频上的墙钟预算一致（FR-018）；
  2. `test_stratified_l0_detects_late_sparse_burst_in_30m_signal`：构造 1800s 合成信号（0–300s 强周期背景波动，1450s 存在中等局部突发），断言 `_cluster_l0_candidates` 必检出 1450s 区间，不被前段噪声挤出 Top-K（FR-019）；
  3. `test_contact_sheet_sequential_decode_matches_timestamps`：在合成/样本视频验证顺序抽帧路径产出的接触表张数、时间戳与尺寸符合预期且无退化（FR-020）；
  4. `test_long_clip_prompt_no_contradiction_and_completion_gate_strict`：验证 1800s 视频 `_system_prompt` 不再出现“切 5–6 个 12–16s 窗”的短片指令；且仅有 1 条 `max_gap_s=25s` 粗扫 + 单一局部块 `60s` 细看时 `coarse_filtered_ok` 返回 `False`（FR-021）；
  5. `test_scan_video_segments_tool_registered_and_audited_in_single_loop`：验证分片并发粗筛只读工具已在 `TOOL_SPECS` 与 `ROLE_TOOLS["assistant"]` 声明、产出结构化分段事件地图、经过 041 Trace + `BudgetLedger` 记账，且不改 `handle_turn`/`dispatch_fingerprint`（FR-022）

### Implementation for User Story 5

- [x] T026 [P] [US5] 修改 `src/panoptes/agent/effort.py`、`src/panoptes/agent/core.py`（非指纹 `_session_contract`）与 `src/panoptes/agent/agent_runtime.py`（墙钟计算辅助）：新增 `long_30m`（`>=1800s`）时长分桶、预算表与并发度 `max_parallel_windows=6`，统一双处墙钟口径（FR-018）
- [x] T027 [P] [US5] 修改 `src/panoptes/agent/eyes.py`（`tool_motion_map`、`_cluster_l0_candidates`、`_build_contact_sheets`）：`span > 300s` 启用分时段局部中位数/MAD 阈值与每段保底候选；放开 L0 采样上限至 `prof.l0_max_points`；接触表抽帧优先使用顺序 `cap.grab()` 或高效定点抽取替代高频随机 `cap.set`（FR-019, FR-020）
- [x] T028 [P] [US5] 修改 `src/panoptes/agent/agent_runtime.py`（`_system_prompt` 短片规则按 `<120s` 门控）与 `src/panoptes/agent/session/runtime.py`（收紧长片 `coarse_filtered_ok` 对超稀疏 `max_gap_s` 与单簇细看的假满足判断）（FR-021）
- [x] T029 [US5] 在 `src/panoptes/agent/harness/specs.py` 与 `src/panoptes/agent/agent_runtime.py` 注册只读分片并发粗筛工具 `scan_video_segments`（复用 `superpod` 分片并发原语与 `temporal_segments` 若已存在），通过单一 `SessionRuntimeAdapter` 执行并接入 041 Trace 与 `BudgetLedger`（FR-022）
- [x] T030 [US5] 运行 `.venv/bin/python -m pytest tests/unit/test_long_video_scale_054.py -q` 验证 US5 全绿

**Checkpoint**: US5 独立通过；30–60 分钟+ 长视频发现不漏后段、解码高速、全片地图可在单一循环内并发获取。

---

## Phase 8: Polish, Architecture Gates & Real-Gateway Validation（收口、门禁与实测对账）

**Purpose**: 跑全量门禁、完成必要的 `043` baseline 显式评审、执行真实网关对照回归并落盘 `validation.md`。

- [x] T031 运行静态与契约门禁：
  - `.venv/bin/python -m pytest tests/unit tests/contract -q`
  - `.venv/bin/python scripts/dispatch_fingerprint.py --check`（必须维持 `dbc4c5f95a060fe5` 零变化）
  - `.venv/bin/python scripts/check_i18n.py`（必须 `missing=0`）
  - `.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE`
- [x] T032 若 T031 报告 `043 architecture-baseline.json` 中 `agent_runtime.py` 或 `harness/runtime.py` 受指纹符号有合法变化（且 `unexpected_findings == []`、`count_growth == 0`），按 `043` 规程在 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 登记 `reviewed_fingerprint_changes` 评审记录并重跑 `check_session_architecture.py --check --tree WORKTREE` 至全绿
- [x] T033 按 `specs/054-investigation-precision-speed-scale/quickstart.md` §3 重启测试服务加载新代码，对 2026-11-22 灵活样片（篮球观众席/公路外卖骑手/地铁大件行李/行车记录仪）+ 1 段 30 分钟（`1799.9s`）长片执行真实网关前后对照实跑（严守宪法 VI：无独立 GT 标 `provisional`）
- [x] T034 编写 `specs/054-investigation-precision-speed-scale/validation.md`，如实记录所有单测数、三大门禁输出、真实网关前后指标对比表（墙钟、主循环输入 token、裁判耗时、WorkingSet 体积、zoom 失败率、空转轮数、30m 覆盖区间）与已知边界
- [x] T035 更新 `specs/_registry/README.md` 中 `054` 状态行与变更日志；检查 `git status` 确保不含 `.env`/`var/*.key`/敏感文件（严禁 `git add -A`）

---

## Dependencies & Execution Order

### Phase Dependencies
- **Phase 1 (Setup) → Phase 2 (Foundational)**: 必先完成基线确认与无 token 上限不变量锁定。
- **Phase 3 (US1) / Phase 4 (US2) / Phase 5 (US3)**：三者均为 **P1 MVP**，建议按 **US1 → US2 → US3** 顺序落地（US1 与 US3 共同触及 `visual_working_memory.py` 与 `planning_rail.py`，串行避免合并冲突；US2 的 `eyes.py` / `llm/client.py` / `CoverageCube` 可与 US1 并行）。
- **Phase 6 (US4)**：可在 US2/US3 后独立执行（触及 `graph_builder.py`、`verifier_judge.py`、`session/runtime.py`）。
- **Phase 7 (US5)**：依赖 US2（`eyes.py`）与 US3（`_session_contract`、工具白名单），建议在 P1 稳定后执行。
- **Phase 8 (Gates & Validation)**：在所有目标用户故事完成后统一跑全量门禁、baseline 评审与真实网关对照实跑。

### FR / SC Traceability Matrix

| Story | 覆盖缺陷 | 对应 FR | 对应 SC | 核心测试文件 |
|---|---|---|---|---|
| Foundational | 红线守卫 | FR-008 | SC-005 | `tests/unit/test_invariants_054.py` |
| US1 (P1) | D1, D2, D3 | FR-001 – FR-004 | SC-001, SC-002 | `tests/unit/test_spin_loop_and_vwm_054.py` |
| US2 (P1) | D4, D5 | FR-005 – FR-007 | SC-003, SC-004 | `tests/unit/test_workingset_and_vision_054.py` |
| US3 (P1) | D6 | FR-008 – FR-013 | SC-005, SC-006 | `tests/unit/test_kv_cache_and_budget_054.py` |
| US4 (P2) | D7 | FR-014 – FR-017 | SC-006, SC-007 | `tests/unit/test_parallel_verifier_054.py` |
| US5 (P3) | D8 | FR-018 – FR-022 | SC-008 | `tests/unit/test_long_video_scale_054.py` |
| Polish | 全链路门禁 | — | SC-009, SC-010 | 全量 `unit/contract` + 真实网关 `validation.md` |
