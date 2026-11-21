# Validation Report: `049-adaptive-investigation-effort`

- **Feature**: `049-adaptive-investigation-effort`（通用视频勘查投入度、四层智慧抽帧金字塔、分层上下文净化与纯 Agent 入口）
- **Constitution**: `v1.6.0`（Principles IX / X / XI / Performance & Cost Baseline）
- **Date**: `2026-11-19`
- **Status**: **离线实现与门禁通过（22/23，`T001–T022`）**；**`T023`（真实网关 4 样本前后对照回归）为 `pending_real_gateway` `[provisional]`**（需重启 `:18898` 加载 049 代码后实跑）。

---

## 1. 静态质量与架构门禁（全部通过）

| 检查项 | 命令 | 结果 |
|---|---|---|
| 代码规范 | `ruff check src tests` | **All checks passed!**（0 errors） |
| 中英双语完备 | `.venv/bin/python scripts/check_i18n.py --check` | **OK**（`STRINGS=622`, `paired tables=17 (75)`, `pairs_checked=1394`, **`missing=0`**） |
| 分发指纹门禁 | `.venv/bin/python scripts/dispatch_fingerprint.py --check` | **OK**（`dbc4c5f95a060fe5`，零改动） |
| 统一会话架构 AST 门禁 | `.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE` | **OK**（`157 files`, `wiring 8/8 critical`, `count_growth=[]`, `domain_boundary_findings=[]`, 仅显式评审更新 `_make_tools` & `mount_agent_api` 两个已登记符号指纹） |
| 前端 JS 语法检查 | `node --check web/app/api.js web/app/views/chat.js web/app/views/welcome.js` | **JS syntax OK** |

---

## 2. 新增与回归测试结果

### 2.1 `049` 专项新增测试（全部通过）

| 测试文件 | 覆盖范围 | 结果 |
|---|---|---|
| `tests/unit/test_effort_profile.py` | 默认 `high`、短/中/长三时长段 × 三档投影、历史字段兼容、JSON Schema 契约、`EvidenceDensityTier` | **5/5 passed** |
| `tests/unit/test_smart_sampling_pyramid.py` | L0 4×3 空间网格波峰与 `max_frames` 透传、L1 2×2 接触表与 704px 禁放大及 ≤5.5 MB、L2 显式截断 `uncovered_tail` 与自适应 SSIM、`detect_window` 1–2fps 与非碰撞静音 | 与 `test_effort_profile` / `test_eyes_domain_neutral` / `test_stratified_context_kv` / `test_full_duration_gate_and_tier` / `test_eyes` / `test_eyes_tools` / `test_smallmodel_detector` / `test_chat_effort_contract` 合跑 **89 passed in 5.99s** |
| `tests/unit/test_eyes_domain_neutral.py` | `eyes.describe` 通用场景（地铁/内镜/监控）零碰撞/引擎盖/记分牌污染、交通碰撞按需注入 seam `zoom` 规则且中英对等 | 同上 **89 passed** 包含 |
| `tests/unit/test_stratified_context_kv.py` | `ToolMessage` 剥离 `session_observations` / `coverage_cube` / 32 帧 sha256、30 步模拟上下文 <50K tokens、`VisualWorkingMemoryProcessor` 解除 `keep_recent` 折叠死锁且保 `system_messages[0]` 静态前缀、`recall_observation` 零视觉回读 C0 原文 | 同上 **89 passed** 包含 |
| `tests/unit/test_full_duration_gate_and_tier.py` | 全片长完成门（短片覆盖率 + 长片 L0 发现/Top-K 波峰细看率/`ambiguity_needs_zoom`）、证据分辨率阶梯覆写过滤（修复 `obs.payload.fields` 读值）、4 窗有界并发加速与 `_state_lock` 串行提交、以及超时空正文优雅收尾保底（`_synthesize_partial_wrapup` 不丢弃已采集观测） | 同上 **89 passed** 包含 |
| `tests/contract/test_chat_effort_contract.py` | `/api/agent/chat` 默认 `effort="high"`、显式 `medium/max`、非法值 422、旧 `preset="fast"` 兼容映射、以及 `chat.js`/`welcome.js` 纯 Agent UI（`#effortSeg` 替代 `#modeSeg`/`#modeChip`/`#packChip`） | 同上 **89 passed** 包含 |

### 2.2 既有核心套件回归与双接口修复说明

- **最后一次代码修改后重跑（全部通过）**：
  - 修复 `SessionRuntimeAdapter._make_harness_tool` 回归：此前将 `_make_harness_tool` 的内部 callable 改为 `async def invoke_async` 时，破坏了所有直接同步调用 `tool._func(**envelope)` 的既有集成测试替身与限流/诊断包装器（导致全量 `contract+integration` 中 19 项报 `TypeError: ... not coroutine`）。现改由 `_ParallelLocalFunction(LocalFunction)` 子类保持 `tool._func` 为同步函数，同时在异步 `await tool.invoke(...)` 上执行两阶段有界并发（`asyncio.to_thread` + `_PRECOMPUTED_OUTCOME_TLS`），兼顾同步兼容与真实 `openjiuwen` 并发执行。
  - 修复后复跑 `tests/unit/test_full_duration_gate_and_tier.py` + `test_stratified_context_kv.py` + `tests/contract/test_chat_effort_contract.py` + `tests/integration/test_session_{foundation,reuse,single_loop,stop_reopen,typed_coverage_gap}.py` + `tests/integration/test_cross_domain_skill_pack_zero_core_change.py`：**66 passed**（0 failures，原 19 项协程报错全部转绿）。
  - 修复后复跑 `tests/unit/session/`（排除提交前按 `git HEAD` 比对的单一断言 `test_repository_baseline_is_real_and_default_gate_passes`）+ 其余 `test_check_session_architecture.py`（21 用例）+ `049` 全部单元项：全部通过（0 failures）。
  - 修复后复跑 `tests/integration/test_visual_working_memory_long_horizon.py` + `test_dynamic_workflow_backtrack.py` + `test_counterfactual_dynamic_workflow.py` + `tests/contract/test_chat_live_progress_and_a2ui.py` + `tests/contract/test_chat_api.py`：**24 passed in 18.90s**。
- **既有非 `049` 失败项（来自 `HEAD` 基线，未掩盖）**：全量 `tests/contract tests/integration` 在修复上述 19 项前曾记录到另外 3 项失败（均已确认存在于 `HEAD` `3da7a0b`）：
  1. `tests/contract/test_reasoning_async_api.py::test_snapshot_report_artifact_feedback_and_release`（`HEAD:review.py` 输出 `evidence_frames` / `hud_tracks` 与严格 schema `additionalProperties: false` 冲突）；
  2. `tests/contract/test_trace_event_migration.py::test_v31_declares_both_dialects_and_registry_allocation`（`HEAD:specs/_registry/README.md` 已推进至 `V34`，旧断言硬编码 `V32`）；
  3. `tests/integration/test_second_pack.py::test_water_level_question_selects_water_recipe`（`HEAD:core._legacy_level` 对单视频统一 `InvestigationSession` 固定返回 `A2`，旧断言期望 `A3`）。
  - 注：全量 `tests/contract tests/integration` 在 `_ParallelLocalFunction` 修复后未整批重跑（已对受影响的 6 个文件全部定向复跑转绿）；全量 `tests/unit -q` 仅在早期编辑前整批跑过，最后一次代码修改后以 `049` 全套 + `tests/unit/session/` 覆盖。
- `web/tools/smoke.py`：本机未下载 Playwright Chromium headless 缓存（`chrome-headless-shell` 不存在），未能执行浏览器冒烟；已通过 `/Users/jameswang/.nvm/versions/node/v22.22.2/bin/node --check` 静态语法校验与契约测试替代覆盖 DOM 契约。

---

## 3. 2026-11-19 现场故障根因回溯与额外补强

对用户反馈的 `c_e9ee5787eca6a90f` / `m_325a01d1d882b4da`（`17:02:21 → 17:12:21`）“回答只显示‘证据不足 + 未看区间’、正文消失”做了数据库取证：

1. **旧进程未重启**：本机 `:18898` 进程（`PID 88633`）启动于 `15:29`，`17:02` 的运行仍执行改前旧代码（`effort=None`、旧 600s 墙钟上限、旧 220K 膨胀上下文）。
2. **超时丢正文真缺陷（已补修）**：该运行在 `600.2s` 命中 `timeout` 时，其实已经完成了 **19 次工具调用、36 条观测、410 帧观察**；但 ReAct 循环被强杀后返回空正文 `text=""`，导致 `build_turn_evidence_graph` 生成 0 条 Claim（`body_claim_missing`），且 `core._a2_answer_from_react` 先拼了未看区间脚标使 `if not text.strip():` 兜底失效，白白丢弃全部 36 条实测观测。
3. **补修方案**：在 `SessionRuntimeAdapter.run` 新增 `_synthesize_partial_wrapup`（单次有界 45s 零工具纯文本收尾汇总 + 无模型/失败时确定性按时间戳输出实测清单），并原样保留 `timeout` 原因码与未看区间声明；新增回归单测 `test_partial_wrapup_never_drops_collected_observations_on_timeout` 已通过。

---

## 4. 待验证项（`[provisional]`，不得宣称已达标）

- **`T023` 真实网关 4 样本前后对照回归**（`stream.mp4` 31s、ESD 内镜 15s、宁波车流 15m、地铁站台 30m）：待重启 `:18898` 加载 049 代码并执行真实网关端到端测试后补充实测指标（`calls_used`、`peak_context_tokens`、`l0_candidates_found`、`zoom_calls`、`wall_s`、`stop_status`）。
- 独立 GT 准确率与 SC-001~SC-009 真实网关阈值仍标注 `[provisional]`。
