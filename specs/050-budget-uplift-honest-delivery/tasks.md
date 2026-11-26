# Tasks: 勘查预算翻倍与诚实交付（`050-budget-uplift-honest-delivery`）

**Input**: [`spec.md`](./spec.md)、[`plan.md`](./plan.md)
**Branch**: `050-budget-uplift-honest-delivery`
**Prerequisites**: Constitution v1.6.0 已生效；050 已在 `specs/_registry/README.md` 登记；零 DB 迁移槽。
**性质**: 补录任务清单（2026-11-20 实现先于文档，按用户要求依 Spec Kit 规则补录；T001–T012 为既成实现回溯勾选）。

---

## Phase 1: US1 — 预算翻倍（P1）

- [x] **T001** [US1] 修订 [`src/panoptes/agent/effort.py`](../../src/panoptes/agent/effort.py) `_BUDGET_TABLE`：三档 × 三时长 9 格 (调用, 迭代, 墙钟) 整体翻倍（FR-001；medium 20/20/240、32/28/480、40/32/600；high 36/28/480、64/48/960、96/64/1440；max 56/40/840、112/72/1800、176/96/3000）。
- [x] **T002** [US1] 修订 [`src/panoptes/platform/config.py`](../../src/panoptes/platform/config.py)：`agent_max_iterations` 10→20、`agent_timeout_s` 40→80、`agent_max_turn_timeout_s` 600→3600（须覆盖 max/long 3000s 与 30min 时长伸缩 2340s）、`agent_max_tool_calls` 12→24、`agent_max_evidence_calls` 24→48、`agent_evidence_calls_per_minute` 16→32、`agent_evidence_calls_floor` 8→16、`agent_evidence_calls_cap` 24→48（FR-002）。
- [x] **T003** [US1] 修订 [`src/panoptes/agent/session/service.py`](../../src/panoptes/agent/session/service.py) `reentry_wall_budget_s` 185→370s（FR-003；`max_reentries` 保持 1）。
- [x] **T004** [US1] 修订 [`src/panoptes/agent/harness/budget.py`](../../src/panoptes/agent/harness/budget.py) `HarnessBudget` 默认 max_iterations 6→12、max_tool_calls 12→24、timeout_s 40→80（FR-002 外围；视频轮仍由 EffortProfile 覆盖）。

## Phase 2: US2 — 触顶诚实收尾（P2）

- [x] **T005** [US2] 修复 [`src/panoptes/agent/harness/runtime.py`](../../src/panoptes/agent/harness/runtime.py) `HarnessRuntime.run`：识别 SDK 迭代触顶（"max iterations"/"maximum iterations" 双措辞 + `result_type=="error"`），优先抢救 last_content/last_reasoning，否则抛 `BudgetExceeded("iterations"/"incomplete")`；错误串不再作为答案进入 claim/独立复核管线（FR-004）。
- [x] **T006** [US2] 修订 [`src/panoptes/agent/session/runtime.py`](../../src/panoptes/agent/session/runtime.py) `_synthesize_partial_wrapup` 提示词（zh/en 对等）：强制 ① 核心结论 ② 时间/逻辑叙述 ③ 汇总表（单元格纯文本）④ 已知局限；禁内部 ID、禁落单星号（FR-005）。
- [x] **T007** [US2] 同文件：汇总调用超时 45→90s、max_tokens 4096→8192、失败重试一次（共 2 次）、每次失败写 warning 日志含原因（不再 `except: pass` 静默）（FR-006）。
- [x] **T008** [US2] 同文件新增 `_normalize_obs_markdown`（折叠 ≤3 行无空行跨行粗体对 + 清除落单 `**`）与 `_clip_obs_excerpt`（句/行边界截断 + 省略号）；兜底配额 20k/900→60k/3000（每条下限 480）；兜底头部双语说明摘录有界、全文仍在证据记录（FR-007）。

## Phase 3: US3 — 前端 markdown 残留（P3）

- [x] **T009** [US3] 修订 [`web/app/cards.js`](../../web/app/cards.js)：`_renderInlineMd` 末尾清除落单 `**`；新增 `_collapseMultilineBold` 并接入 `answerCard` 与 `formatAnswerMarkdown`（FR-008）。
- [x] **T010** [US3] 修订 [`web/app/ui.js`](../../web/app/ui.js) `mdToHtml`：入口折叠跨行粗体对；`inline` 增加单星号斜体配对 + 落单 `**` 清除（FR-008）。
- [x] **T011** [US3] 修订 [`web/app/evidence.js`](../../web/app/evidence.js)：证据项/结论项纯文本展示位剥离 `**`/`==`/反引号；同步 10 处 import 缓存版本 → `?v=20261120a`（drawer/a2ui/reasoning-workbench/events/analysis/report/chat）（FR-008）。

## Phase 4: 治理与门禁

- [x] **T012** [P] 架构 baseline 显式评审更新 [`specs/043-*/contracts/architecture-baseline.json`](../043-unified-investigation-session/contracts/architecture-baseline.json)：`HarnessRuntime.run` b7347186→5f877418 + 评审条目（日期/理由/before/after）；WORKTREE 门禁通过、count_growth=0、domain_boundary_findings=0（FR-009）。

## Phase 5: 后续（未完成，如实留空）

- [ ] **T013** [US1] 真实网关复测（SC-006）：变更后重跑 162s 走廊视频同一提示词（high 与 max 各一次），核对观察数 ≥12、结论先行、无半句截断；再跑一段 ≥30min 视频验证全片覆盖与墙钟伸缩。**未跑前不得宣称质量提升。**
- [ ] **T014** [US1] 并行取证评审（2026-11-20 审计修正）：会话路径 049 FR-016 两阶段并行**已启用**（`session/runtime.py:2213-2289`，上午 run 实测单轮 5 scan 并发）；plain ReAct 路径仍串行。遗留问题转为 T018 成本竞态与模型多调用行为引导；SQLite 线程亲和需复核（Phase A 工作线程使用 scope.db 未报错，连接策略待确认）。
- [ ] **T015** [US2] 043 BudgetLedger 记账补全主循环模型调用与墙钟（消除 `budget_balance_unknown`；实测 ledger 204s/250s vs 实际 436s/638s，上午暴力 run 199s vs 331s；model_calls/tokens 维度 used=None）。
- [ ] **T016** [US3] 前端浏览器回归：真实聊天页/报告页/工作台核对跨行粗体与落单标记渲染（本轮仅离线函数级核对 + 缓存版本更新，未开浏览器验证）。
- [ ] **T017** [P] 既有失败对账（非本变更归因，留待归属会话）：`test_repository_baseline…`（HEAD vs 未提交工作树，提交后自愈）、`test_v31…registry_allocation`（registry 已声明 V34，测试仍断言 V32，047/049 会话遗留）、`test_reasoning_async_api…`（report payload 新增 evidence_frames/hud_tracks 未更新契约 schema，他会话遗留）、provider `memory_limit`（DSH 沙箱禁 `/bin/ps`，正常终端应通过）。

## Phase 6: 2026-11-20 上午降级审计新增（只读审计产出，见 validation §5；均未实现）

- [ ] **T018** [P0] 修并行成本记账竞态：`scope.cost_entries` 按 invocation 隔离（线程局部/invocation_id 键控），Phase B `_take_cost_entries` 只取本调用条目；消除 unknown 回退条污染 ledger → `budget_balance_unknown` → 补证重入被锁死（validation §5.2；stop.py:862-869 / service.py:1533 / agent_runtime.py:353-356,460-469）。附：invocation started/ended 应覆盖 Phase A 实际执行段。
- [ ] **T019** [P0] trace 安全限值与高密度证据兼容：detections 等测量数组超 256 条（实测 304/614）触发 `unsafe_trace_payload` 使视觉/检测工具中途失效（地铁 run 47% 时长未细看）。方案：入 trace 前摘要/分页（保留全量到证据存储）或按类型放宽数组上限；secrets 检查仍 fail-closed；拒绝 details 必须落日志（当前审计盲区）（validation §5.3；run_events.py:287）。
- [ ] **T020** [P1] 交付契约履行：把结构化提示词的 Table 1/2 解析为具体 delivery items，答案表格经真实校验后置 delivered；无法履行的通用 "List" 不得作为 required 占位（当前任何含 "table" 的提示词必触发 required_delivery_incomplete）（validation §5.4；core.py:1500-1525）。
- [ ] **T021** [P1] 问题图与终态协议：结构化任务分解为子问题；工具 schema/提示词暴露合法终态枚举（satisfied/falsified/undeterminable…）与双语 reason 要求（实测模型用 "answered" 被拒 ×2、缺中文 reason ×1）；单条命题被拒不应使整个问题永久 open（validation §5.4；runtime.py:3331-3360）。
- [ ] **T022** [P1] 部分可信交付状态：已验证子集与未验证/被拒子集分离呈现，停止状态区分 "partial_verified" 与 "unknown"；一条拒绝不得清空 body 并放大为 5–6 个降级码（validation §5.4/5.7）。
- [ ] **T023** [P1] 证据图落库（宪法 XII）：会话路径接 `EvidenceGraphStore.save_graph`，claim/四层复核记录入 `investigation_evidence_edges`/`investigation_findings`（当前三 investigation 均 0 行，复核原文进程后不可审计）（validation §5.6；core.py:3095-3100）。
- [ ] **T024** [P2] 折叠与综合质量消融：最终综合应读全量观察存储而非折叠指针（暴力 run 折叠 148k→10k tokens 后 20s 即出答案，答案与已采证据矛盾）；量化折叠→矛盾率因果（当前仅相关，未证实）；减少空转（zoom 缺 ROI、同窗重复 track、非法终态尝试）（validation §5.5）。

---

**进度**: 12/24 勾选（T001–T012 既成实现回溯；T013–T017 开放；T018–T024 为 2026-11-20 上午降级审计新增，均未实现）。