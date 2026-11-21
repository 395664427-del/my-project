# Tasks: 通用视频勘查投入度、智慧抽帧与主动取证引擎（`049-adaptive-investigation-effort`）

**Input**: [`spec.md`](./spec.md)、[`plan.md`](./plan.md)、[`research.md`](./research.md)、[`contracts/effort-profile.schema.json`](./contracts/effort-profile.schema.json)  
**Branch**: `049-adaptive-investigation-effort`（基于 `kimi/agentic-video-deep-reasoning`）  
**Prerequisites**: Constitution v1.6.0 已生效，`049` 已在 `specs/_registry/README.md` 登记，零 DB 迁移槽。

---

## Phase 1: Foundational Core — 显性投入度与证据分辨率契约（US1 前置）

- [x] **T001** [US1] 新增 [`src/panoptes/agent/effort.py`](../../src/panoptes/agent/effort.py)：实现规范枚举 `EffortLevel = Literal["medium", "high", "max"]`（默认 `"high"`）、`resolve_effort(effort, preset, budget_tier, mode, reasoning)` 兼容映射、不可变 `EffortProfile` 与纯函数 `project_effort_profile(effort, duration_s, settings=None)`（完整落盘短/中/长三时长段 × 三档预算、采样地板、并发数、完成门与复核参数，严格满足 `FR-001`–`FR-004`）。
- [x] **T002** [US5] 在 [`src/panoptes/agent/effort.py`](../../src/panoptes/agent/effort.py) 中实现 `EvidenceDensityTier`（`l1_coarse < l2_dense < l3_zoom <= l4_measure`）、`classify_evidence_tier(tool, fps, max_gap_s, partition)` 以及 `supersedes_lower_density(higher_obs, lower_obs)` 纯函数判定（`FR-018`）。
- [x] **T003** [P] [US1] 新增单测 [`tests/unit/test_effort_profile.py`](../../tests/unit/test_effort_profile.py)：验证默认值 `"high"`、短/中/长三档投影解除 20 轮/24 次硬顶、历史字段兼容映射、JSON Schema 契约对齐及 `EvidenceDensityTier` 排序与覆写判定。

---

## Phase 2: US2 — 四层智慧抽帧金字塔（L0 雷达 + L1 接触表 + L2 无盲洞精看 + 高密检测）

- [x] **T004** [US2] 升级 [`src/panoptes/agent/eyes.py`](../../src/panoptes/agent/eyes.py) 中的 `tool_motion_map`（L0 空间网格免费发现雷达）：统一接收 `points`/`max_frames`，按 `(duration_s, effort)` 自适应步长（120–2400 点，快速缩略灰度计算），实现 `4×3` 空间网格帧差 + 切变检测 + 确定性脉冲聚类，输出排序 `candidate_windows`（含 `t_start`, `t_end`, `peak_t`, `peak_score`, `hot_grid_cells`, `hotspot_roi`）与静态基线区间（`FR-005`）。
- [x] **T005** [US2] 升级 [`src/panoptes/agent/eyes.py`](../../src/panoptes/agent/eyes.py) 中的 `tool_scan`（L1 2×2 接触表粗扫 + 禁放大低清源）：① 单帧缩放宽严格取 `min(target_w, src_w)`，消除 704→800px 33% Token 浪费；② 支持 `layout="contact_sheet"`（长区间自动启用），将 4 帧带清晰绝对秒数与格号水印拼成 1 张 ≤960px 2×2 网格图，单次覆盖 48–96 个变化加权/均匀时间点且总字节载荷严格 ≤5.5 MB；③ 元数据显式标注 `layout="contact_sheet"`、`sheet_count`、`timepoint_count` 与“仅定位不得单独定性”声明（`FR-006`）。
- [x] **T006** [US2] 升级 [`src/panoptes/agent/eyes_tools.py`](../../src/panoptes/agent/eyes_tools.py) 中的 `clamp_window` 与 `run_tool` 及 [`src/panoptes/agent/eyes.py`](../../src/panoptes/agent/eyes.py) 中的 `tool_dense_frames`：① 单窗时长上限随 `effort` 放宽（`medium: 24s / high: 32s / max: 45s`），帧上限 ≤45、载荷 ≤5.5 MB；② `tool_dense_frames` 支持自适应 SSIM 静帧压缩（保留首尾帧 + 最大间隙上限，动作变化段优先保留帧）；③ 钳制发生时显式返回 `truncated=True`, `requested_window`, `actual_window`, `uncovered_tail`（`FR-007`）。
- [x] **T007** [US2] 升级 [`src/panoptes/agent/tools/detect.py`](../../src/panoptes/agent/tools/detect.py) 与 [`src/panoptes/agent/agent_runtime.py`](../../src/panoptes/agent/agent_runtime.py) 的 `detect_window` 采样路径：解除 `max(2, min(8, count))` 硬锁，按 `effort` 与窗长采样 `1.0–2.0 fps`（上限 60 帧，零 Token 本地 CPU）；`analyze_track_pairs` 碰撞交汇提示仅在道路交通/碰撞排查上下文时注入（`FR-008`）。
- [x] **T008** [P] [US2] 新增单测 [`tests/unit/test_smart_sampling_pyramid.py`](../../tests/unit/test_smart_sampling_pyramid.py)：覆盖 L0 4×3 空间网格波峰提取与 `max_frames` 透传、L1 2×2 接触表拼接与 704px 不放大断言及载荷 ≤5.5 MB、L2 显式截断 `uncovered_tail` 与自适应 SSIM、以及 `detect_window` 高密帧数与非碰撞静音。

---

## Phase 3: US4 — 通用视觉眼睛去污染与按需领域注入

- [x] **T009** [US4] 重构 [`src/panoptes/agent/eyes.py`](../../src/panoptes/agent/eyes.py) 中的 `describe(evidence, lang, *, domain_hint="")`：拆分为简洁的**领域中立核心视觉提示词**（≤250 字，含绝对时间戳、时钟/切镜核对、状态合并、像素不清自报 `needs_zoom`）与按需注入的**道路交通/行车记录仪碰撞核验卡**（中英双语严格对等，保留 `stream.mp4` 同深度零间隙 seam `zoom` 规则），彻底移除无条件硬编码的引擎盖/车速/碰撞/记分牌污染（`FR-013`、`FR-014`）。
- [x] **T010** [US4] 同步清理 [`src/panoptes/agent/agent_runtime.py`](../../src/panoptes/agent/agent_runtime.py) 中 `inspect_video_window` 末尾无条件拼接的体育记分牌提示，以及 `_prepare()` 中对非交通视频无条件注入的交通碰撞/本车引擎盖指令（中英双语同步，仅当场景探测或用户提示词命中交通/碰撞时按需附加）（`FR-013`、`FR-014`）。
- [x] **T011** [P] [US4] 新增单测 [`tests/unit/test_eyes_domain_neutral.py`](../../tests/unit/test_eyes_domain_neutral.py) 并复跑既有 [`tests/unit/test_eyes.py`](../../tests/unit/test_eyes.py)：断言地铁/内镜/通用监控零污染词、道路交通碰撞样本保留完整 seam `zoom` 规则且中英双语对等。

---

## Phase 4: US3 — C0–C4 分层上下文、ToolMessage 载荷净化与 Prefix KV Cache 友好改造

- [x] **T012** [US3] 新增工具载荷净化辅助与只读回溯工具：在 [`src/panoptes/agent/agent_runtime.py`](../../src/panoptes/agent/agent_runtime.py) 与 [`src/panoptes/agent/session/runtime.py`](../../src/panoptes/agent/session/runtime.py) 中将完整审计信封（`session_observations`、`coverage_cube`、帧 sha256 列表）经旁路交由会话状态与 041 Trace 落盘，返回给主循环 LLM 的 `ToolMessage` 剥离上述膨胀字段仅保留紧凑观测与覆盖增量摘要；同时新增只读零视觉工具 `recall_observation(observation_id)` 回读 C0 原文（`FR-010`、`FR-012`）。
- [x] **T013** [US3] 重构 [`src/panoptes/agent/harness/visual_working_memory.py`](../../src/panoptes/agent/harness/visual_working_memory.py) 实现 C0–C4 分层与静态前缀保 KV 缓存：① 默认 `token_budget_target=40000`、`keep_recent_tool_messages=5`；② 只要 `tokens_before > token_budget_target` 立即触发旧工具消息动态折叠（最低保 1–2 条原文，彻底解决旧 `keep_recent=24` 死锁），向上归约进 C2 滚动事实卡并保 `obs_id` 指针；③ 保持 `context_window.system_messages[0]` 静态前缀不可变并缓存未变动的 `[VisualWorkingMemory]` 块，保护服务端 Prefix KV Cache（`FR-011`）。
- [x] **T014** [P] [US3] 新增单测 [`tests/unit/test_stratified_context_kv.py`](../../tests/unit/test_stratified_context_kv.py)：验证 30 步工具调用下 `ToolMessage` 无 `coverage_cube` 嵌套、峰值上下文 ≤50K tokens、`system_messages[0]` 跨步恒定不变（KV Cache 友好）、`FoldingDeclaration` 正常记录、以及 `recall_observation` 零视觉回读成功。

---

## Phase 5: US5 — 全片长防早退完成门、有界并发多窗、超时收尾保底与证据分辨率裁决阶梯

- [x] **T015** [US5] 升级 [`src/panoptes/agent/session/runtime.py`](../../src/panoptes/agent/session/runtime.py) 与 [`src/panoptes/agent/harness/rails/completion_rail.py`](../../src/panoptes/agent/harness/rails/completion_rail.py)：① 移除 `_short_clip_uninspected_gaps` 的 45s 短片限制并新增 `_long_clip_completion_gap` 实现全片长完成门（短片查连续细看覆盖率，中长片查 L0 发现是否执行 + Top-K 候选峰精看率 + 粗细冲突/模糊目标 `zoom` 缺口）；② `max_steering_interceptions` 挂钩 `EffortProfile`（`1 / 3 / 5`），steering 消息直接给出未看候选峰区间与热点 ROI；③ 保留 `NoProgressSignal` 释放保护防死循环（`FR-015`）。
- [x] **T016** [US5] 在 [`src/panoptes/agent/session/runtime.py`](../../src/panoptes/agent/session/runtime.py) 与 [`src/panoptes/agent/harness/policy.py`](../../src/panoptes/agent/harness/policy.py) 接入异步保形策略包装与有界并发只读工具执行（`asyncio.Semaphore(effort_profile.max_parallel_windows)` + `asyncio.to_thread` + 会话级 `threading.RLock` 串行提交 Phase B 041 Trace/WorkingSet）；同时按 `EffortProfile` 投影解除 `agent_runtime._prepare` 中的 `min(20)` 迭代硬顶并透传 `effort` 至 `SessionRuntimeAdapter`；**额外补齐超时/触顶优雅收尾汇总（`_synthesize_partial_wrapup`）**，避免长视频中途超时丢弃已采集观测沦为空白“证据不足”（`FR-003`、`FR-016`、`FR-017`）。
- [x] **T017** [US5] 在 [`src/panoptes/agent/session/graph_builder.py`](../../src/panoptes/agent/session/graph_builder.py) 与 [`src/panoptes/agent/loop/verifier_judge.py`](../../src/panoptes/agent/loop/verifier_judge.py) 落地证据分辨率裁决阶梯（高密度细看/zoom 自动覆写同窗粗扫，复核提示词与裁决器不再拿 30–40s 稀疏粗扫否决 1fps+ 细看）（`FR-018`、`FR-019`）。
- [x] **T018** [P] [US5] 新增单测 [`tests/unit/test_full_duration_gate_and_tier.py`](../../tests/unit/test_full_duration_gate_and_tier.py)：验证 15m/30m 视频低覆盖+余量充足时完成门 100% 拦截并给出 L0 候选窗、4 窗并发执行线程安全与墙钟加速、粗细冲突下高密度覆写过滤、以及超时空正文时已采观测优雅收尾不丢失。

---

## Phase 6: US1 & US6 — API 接通、纯 Agent 聊天界面简化与双语完备

- [x] **T019** [US1] 更新 [`src/panoptes/platform/agent_api.py`](../../src/panoptes/platform/agent_api.py)：`/api/agent/chat` 正式受理顶层 `effort`（`medium / high / max`，默认 `high`，非法值 422）与旧 `mode / preset / budget_tier` 向后兼容映射，把规范 `effort` 写入请求上下文、幂等哈希、异步受理与返回元数据（`FR-001`、`FR-004`）。
- [x] **T020** [US1] 更新 [`web/app/views/chat.js`](../../web/app/views/chat.js)、[`web/app/views/welcome.js`](../../web/app/views/welcome.js)、[`web/app/api.js`](../../web/app/api.js)、[`web/chat.html`](../../web/chat.html)、[`web/index.html`](../../web/index.html)：移除 6 个旧模式按钮（`自动判档 / 视频分析 / 深度推理 / 交通流统计 / 区域监测 / 并行分析`）与底部场景包按钮（`#packChip`），替换为简洁双语三档 **Effort 选择器**（`#effortSeg`，默认 **`High`**，支持 `Medium / High / Max` 切换并持久化 `localStorage("panoptes.effort")`，发送 `effort` 给 `/api/agent/chat`）（`FR-020`、`FR-021`、`FR-022`）。
- [x] **T021** [US6] 同步更新 [`web/tools/check_reasoning_workbench.py`](../../web/tools/check_reasoning_workbench.py) 引用 `#effortSeg`，新增契约测试 [`tests/contract/test_chat_effort_contract.py`](../../tests/contract/test_chat_effort_contract.py)，确保双语键通过 `scripts/check_i18n.py --check` 且前端 JS 通过 `node --check`。

---

## Phase 7: Cross-Verification, Architecture Gates & Real-Gateway Validation（US6）

- [x] **T022** [US6] 执行离线全套质量与架构门禁：`ruff check src tests`（All checks passed）、`scripts/check_i18n.py --check`（missing=0）、`scripts/dispatch_fingerprint.py --check`（OK, 未改动）、`scripts/check_session_architecture.py --check --tree WORKTREE`（OK, `count_growth=[]`, `domain_boundary_findings=[]`, 显式评审更新 `_make_tools` & `mount_agent_api` 指纹）、全量 `pytest tests/unit -q` 与 `pytest tests/contract tests/integration -q`（结果详记 `validation.md`）。
- [ ] **T023** [US6] 真实模型网关前后对照验证（`pending_real_gateway`）：重启本地服务（加载 049 代码）后，对 `stream.mp4`（31s）、ESD 内镜（15s）、宁波车流（15m）、地铁站台（30m）以默认 `effort="high"` 执行真实端到端回归，记录 `calls_used`、`peak_context_tokens`、`l0_candidates_found`、`zoom_calls`、`wall_s`、`stop_status` 写入 [`specs/049-adaptive-investigation-effort/validation.md`](./validation.md)（标注 `[provisional]`）。

---

## FR / SC Traceability Matrix

| FR / SC | 对应任务 |
|---|---|
| FR-001, FR-002, FR-003, FR-004 | T001, T003, T016, T019 |
| FR-005, FR-006, FR-007, FR-008, FR-009 | T004, T005, T006, T007, T008 |
| FR-010, FR-011, FR-012 | T012, T013, T014 |
| FR-013, FR-014 | T009, T010, T011 |
| FR-015, FR-016, FR-017, FR-018, FR-019 | T002, T015, T016, T017, T018 |
| FR-020, FR-021, FR-022 | T020, T021 |
| SC-001 ~ SC-009 | T003, T008, T011, T014, T018, T022, T023 |
