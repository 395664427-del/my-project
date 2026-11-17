# Tasks: 有身份的勘查循环（勘查员 Agent 核心）

**Input**: Design documents from `/specs/032-analyst-agent-core/`

**Prerequisites**: [plan.md](./plan.md) · [spec.md](./spec.md) · [research.md](./research.md) · [data-model.md](./data-model.md) · [contracts/](./contracts/) · [quickstart.md](./quickstart.md)

**Tests**: 包含。理由不是 TDD 偏好，而是 `plan.md` 的 Testing 一节与宪法「质量门」明确要求三类新测试（不变量性质测试、失败分支注入、契约测试）；`quickstart.md` 的 10 个场景需要一个可执行锚点。

**Organization**: 按 spec 的 6 个用户故事分组，每个阶段是独立可测的增量。阶段 A（拆墙）不依赖任何新架构，可先单独上线。

**路径约定**: 单仓库，源码在 `src/panoptes/`，测试在 `tests/`。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US6）；Setup / Foundational / Polish 阶段不带
- 每个任务含确切文件路径

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 建立骨架、配置、事件类型与契约模型，不做业务逻辑。

- [X] T001 新增勘查相关配置项（`investigation_enabled`、`investigation_index_threshold_s=300`、`investigation_budget_profiles`、`projection_max_tokens`、`investigation_max_rounds_soft`）在 `src/panoptes/platform/config.py`
- [X] T002 注册 10 个新 run 事件类型到 `EVENT_TYPES`，并把新字段键登记进 `SAFE_PAYLOAD_KEYS`（否则会被静默过滤）在 `src/panoptes/agent/run_events.py`
- [X] T003 [P] 创建包骨架 `src/panoptes/agent/loop/__init__.py`、`src/panoptes/agent/roles/__init__.py`、`src/panoptes/agent/tools/__init__.py`、`src/panoptes/agent/jobs/__init__.py`、`src/panoptes/memory/__init__.py`
- [X] T004 [P] 契约加载与校验（**改用 jsonschema，不手抄 pydantic**：六份 schema 共 4000 行，手抄会产生第二套真相）在 `src/panoptes/agent/loop/schema.py`
- [X] T005 [P] 创建契约测试骨架：逐份加载 `contracts/*.json` 并用样例校验在 `tests/contract/test_investigation_schemas.py`
- [X] T006 [P] 创建 CLI 子命令骨架 `panoptes investigate` / `panoptes trace` 在 `src/panoptes/cli.py`
- [X] T007 [P] 在能力目录登记 investigation 能力（含 health 与降级原因）在 `src/panoptes/capabilities/registry.py`
- [X] T008 [P] 创建长视频测试夹具生成脚本（20 分钟 / 2 小时，ffmpeg 拼流）在 `scripts/make_long_video_fixture.sh`
- [X] T009 在 `src/panoptes/platform/migrations.py` 预留 V22 迁移常量与空迁移函数（保证迁移顺序稳定）

---

## Phase 2: Foundational（阻塞性前置）

**Purpose**: 拆墙 + 运行时内核。**任何用户故事都必须等这一阶段完成。**

**⚠️ CRITICAL**: 本阶段未完成前，US1–US6 无法开始。

### 2A · 拆墙（可独立上线，不依赖内核）

- [X] T010 实现 `Governor`（四维预算：tokens/wall/cpu/frames，含 `remaining()` 与 `can_afford()`）在 `src/panoptes/agent/loop/governor.py`（FR-014/044）
- [X] T011 用 Governor 替换 `agent_runtime.py:277` 的「3 次取证」硬上限，并在每次工具返回中带 `budget_left`（FR-013/046）
- [X] T012 让 `scan` 豁免场景窗口上限（`clamp_window` 对 scan 直通；`clamped_to_scene_window` 仍返回但不再截断）在 `src/panoptes/agent/eyes_tools.py`（FR-019）
- [X] T013 把帧数与 fps 参数化：`eyes.py` 的 `max_frames` 改为入参，`dense_frames` 按「时长 × fps」计算（FR-020）
- [X] T014 对话入口传会话历史（`agent_api.py:610` 的 `history=None` → `memory.compact_history`）在 `src/panoptes/platform/agent_api.py`
- [X] T015 把 `ToolSpec.boundary` 投影进线上工具描述（`agent_runtime.py:43` 只投影 `description`）在 `src/panoptes/agent/agent_runtime.py`（FR-005）
- [X] T016 清理零引用死代码：删 `hypotheses.py`/`reliability.py`；**`review.py` 保留**（`agent_api.py:27` 与 `tests/contract/test_reasoning_async_api.py` 在用，先前误判为死代码）
- [X] T017 修复死配置：`reasoning/budget.py:43` 读的 `agent_reasoning_frames_per_window` 在 `config.py` 中补齐（FR-020 相关）

### 2B · 运行时内核

- [X] T018 [P] 实现 `InvestigationState`（字段严格对齐 `contracts/investigation-state.schema.json`）在 `src/panoptes/agent/loop/state.py`（FR-007）
- [X] T019 [P] 实现五个端口协议与 Null 实现（`CatalogPort`/`VisionPort`/`MeasurePort`/`MemoryPort`/`ModelPort`，Null 一律返回 `unavailable`）在 `src/panoptes/agent/loop/ports.py`
- [X] T020 [P] 实现六条不变量 `assert_invariants(state)`（覆盖平账 / 证据存在 / 预算对账 / 足迹完整 / 否证有据 / 答案不超覆盖）在 `src/panoptes/agent/loop/invariants.py`（FR-061）
- [X] T021 [P] 实现视图投影 `render(state) -> view`（优先级：结论 > 近因观测 > 覆盖摘要 > 足迹；超 `projection_max_tokens` 时压缩并置 `is_projection=true`）在 `src/panoptes/agent/loop/render.py`（FR-015）
- [X] T022 实现五转移纯函数 `decide` / `merge` / `check` / `answer` 的骨架（`execute` 单列到 T023）在 `src/panoptes/agent/loop/transitions.py`（FR-008/010）
- [X] T023 实现执行器 `execute(action, ports)`：端口调度、异常一律转 `Observation(degraded=…)`、返回 `budget_left` 与 `coverage_delta` 在 `src/panoptes/agent/loop/execute.py`
- [X] T024 实现首轮免费信号强制钩子（首轮注入零 token 动作并置 `free_signal_passed` 与 `free_signal_detail`）在 `src/panoptes/agent/loop/transitions.py`（FR-002 落法见 research R11）
- [X] T025 实现四态判定 `assess_four_state(state)`，复用 `reasoning/assess.py` 与 `reasoning/premise.py` 的语义在 `src/panoptes/agent/loop/stop.py`（FR-010）
- [X] T026 实现快照与回滚 `snapshot(state)` / `rollback(state, snapshot, retry=1)` 在 `src/panoptes/agent/loop/snapshot.py`（FR-061）
- [X] T027 实现 V22 迁移：新建 `investigations`/`investigation_jobs`/`investigation_states`/`investigation_steps`/`findings`/`entities`/`events`，扩展 `observations`/`negative_findings`/`memory_summaries` 在 `src/panoptes/platform/migrations.py`（纯加法）
- [X] T028 实现状态仓储（写 `investigation_states`，`investigation_steps` 只写投影、禁止回读进转移）在 `src/panoptes/agent/loop/store.py`
- [X] T029 [P] 契约测试：状态机转移与 `investigation-state.schema.json` 一致（含 `free_signal_passed` 必填、非法状态被拒）在 `tests/contract/test_investigation_state.py`
- [X] T030 [P] 性质测试：随机状态序列 1000 次，六条不变量恒成立在 `tests/unit/test_invariants.py`
- [X] T031 [P] 单测：五转移各分支（含前提不成立、冲突、预算触顶）在 `tests/unit/test_transitions.py`
- [X] T032 实现 `panoptes investigate --print-state`（每步一行 state 快照）在 `src/panoptes/cli.py`

**Checkpoint**: 内核可在全 Null 端口下跑通，六条不变量每步成立，五条失败分支均留痕。

---

## Phase 3: User Story 1 - 值班员：问一句话，拿到有依据的候选 + 没看的地方 (Priority: P1) 🎯 MVP

**Goal**: 开放式问题（"有没有值得看的事"）驱动一次完整勘查，输出 ≤3 条候选 + 时间戳证据 + 未覆盖区间。

**Independent Test**: 用 20 分钟未标注视频，只问一句开放式问题；检查 ≤3 条候选、每条有证据指针、列出未覆盖区间，且无"未发现异常"（除非覆盖完整）。

### Tests for User Story 1

- [X] T033 [P] [US1] 契约测试：`answer.schema.json` 行为门禁（空证据被拒、`no_anomaly` 遇非空 unknown 被拒、`gaps` 必须等于 unknown ∪ failed）在 `tests/contract/test_answer_schema.py`
- [X] T034 [P] [US1] 集成测试：quickstart S1（开放问题勘查）与 S4（证据闸门）在 `tests/integration/test_open_exploration.py`

### Implementation for User Story 1

- [X] T035 [P] [US1] `catalog` 原语（降级版：复用 `temporal_segments` 生成镜头级摘要；不可用时返回 `未建档` 而非空列表）在 `src/panoptes/agent/tools/catalog.py`（FR-017）
- [X] T036 [P] [US1] `skim` 原语：把 `reasoning/locate.py` 的候选打分暴露为工具，返回**候选时间窗口 + 分数 + 理由**在 `src/panoptes/agent/tools/skim.py`（FR-018）
- [X] T037 [P] [US1] `scan` 原语：全片稀疏抽样，显式不受窗口上限约束在 `src/panoptes/agent/tools/scan.py`（FR-019）
- [X] T038 [P] [US1] `focus` 原语：接受 fps 或帧数，成本按「时长 × fps」表达在 `src/panoptes/agent/tools/focus.py`（FR-020）
- [X] T039 [US1] 原语注册表：12 值封闭枚举、角色 → 可用子集、未注册原语返回 `tool_not_allowed` 在 `src/panoptes/agent/tools/registry.py`（FR-016）
- [X] T040 [US1] `answer` 原语与证据闸门：证据为空拒绝、`gaps` 由覆盖导出、三态校验在 `src/panoptes/agent/tools/answer.py`（FR-028/029/039）
- [X] T041 [US1] 覆盖**六分区**与平账更新（`inspected`/`measured`/`sampled`/`indexed`/`failed`/`unknown`，每次 merge 后恒等）在 `src/panoptes/agent/loop/coverage.py`（FR-038/039/040；六分区见 `revisions/2026-11-10-coverage-six-partitions.md`）
- [X] T042 [US1] 勘查受理与估算端点 `POST /api/investigations`、`POST /api/investigations/estimate` 在 `src/panoptes/platform/investigations_api.py`（api.md §1/§2）
- [X] T043 [US1] 状态快照与取答案端点 `GET /api/investigations/{id}`、`GET /{id}/answer` 在 `src/panoptes/platform/investigations_api.py`（api.md §3/§5）
- [ ] T044 [US1] 路由接入：`core.handle_turn` 的开放问题分支改走 `loop`（保留 `reason_code=agent_explore`）在 `src/panoptes/agent/core.py` — **未做**：会动 A0–A4 现有分支，风险大于本轮收益；当前产品入口是 `/api/investigations`
- [X] T045 [US1] 双语状态文案（角色名、拒绝原因、缺口说明、`kind=failed` 的原因码）在 `src/panoptes/i18n/strings.py`（FR-064）
- [X] T046 [US1] 无目录时的时长分流（≤阈值直接勘查并声明"未建档"；>阈值先建档且进度可见、可中途改选）在 `src/panoptes/agent/loop/bootstrap.py`（FR-069/070）
- [X] T047 [US1] 集成测试：quickstart S2（分流）与 S3（覆盖平账，含正控）在 `tests/integration/test_coverage_and_gate.py`

**Checkpoint**: US1 可独立演示——一句开放问题产出带证据与缺口的答案。

---

## Phase 4: User Story 2 - 质控复核员：每条结论都能被独立复核，否掉的不能发文 (Priority: P1)

**Goal**: 复核员只读证据、不看推理链，三态输出；不支持的结论被打回而非免责发布。

**Independent Test**: 构造 10 条结论（5 条证据不足），检查不足者全部未进正文且给出"缺什么"。

### Tests for User Story 2

- [ ] T048 [P] [US2] 契约测试：`review.args` 不能携带推理链、confirmed 进正文必须有 `supported` 在 `tests/contract/test_verify_isolation.py`
- [ ] T049 [P] [US2] 集成测试：quickstart S6（三态与两次未过降级）在 `tests/integration/test_verifier.py`

### Implementation for User Story 2

- [ ] T050 [P] [US2] 角色五元组目录（investigator / verifier / examiner）在 `src/panoptes/agent/roles/catalog.py`（FR-001/003）
- [ ] T051 [P] [US2] 复核员六段式提示在 `src/panoptes/agent/roles/prompts/verifier.py`（FR-004）
- [ ] T052 [P] [US2] 勘查员六段式提示在 `src/panoptes/agent/roles/prompts/investigator.py`（FR-004）
- [ ] T053 [US2] 六段式渲染器：稳定前缀（角色 + 环境模板 + 工具箱）与动态段分离，供缓存使用在 `src/panoptes/agent/roles/render.py`（FR-004/005）
- [ ] T054 [US2] `review` 原语：独立上下文、只传结论与证据、返回三态 + 原话在 `src/panoptes/agent/tools/review.py`（FR-027/049/050）
- [ ] T055 [US2] 把复核闸门前移到 `answer`：正文 `confirmed` 必须有 `supported` 在 `src/panoptes/agent/tools/answer.py`（FR-050）
- [ ] T056 [US2] 两次复核不过降级为"疑似"并写入局限（FR-051）在 `src/panoptes/agent/tools/answer.py`
- [ ] T057 [US2] 角色标识与提示版本落库（`investigations` 与 `run_record`）（FR-006）在 `src/panoptes/agent/loop/store.py`

**Checkpoint**: US1 + US2 同时可用——能勘查，也能证明结论站得住。

---

## Phase 5: User Story 3 - 值班员追问：不用重新看片，查账就能答 (Priority: P2)

**Goal**: 追问从账本与实体记忆回答，边际视觉调用显著下降。

**Independent Test**: 对同一视频连问三题，第二三题的视觉调用数显著低于第一题，且答案引用前序证据。

### Tests for User Story 3

- [ ] T058 [P] [US3] 集成测试：quickstart 追问场景（第二次勘查零视觉调用）在 `tests/integration/test_followup_reuse.py`
- [ ] T059 [P] [US3] 单测：压缩后 token 下降 ≥50% 且结论不丢在 `tests/unit/test_memory_compress.py`

### Implementation for User Story 3

- [ ] T060 [P] [US3] `events` 仓储与读写（晋升产物）在 `src/panoptes/memory/events.py`（FR-030）
- [ ] T061 [P] [US3] `entities` 仓储（含轨迹与外观特征）在 `src/panoptes/memory/entities.py`（FR-030）
- [ ] T062 [P] [US3] 扩展 `observations`：补 `thought`/`action`/`superseded_by`（只存引用，不存提示词原文）在 `src/panoptes/memory/observations.py`
- [ ] T063 [US3] 晋升与撤回：仅"已确认 + 证据完整 + 版本齐备"可晋升；撤回传播到检索与报告在 `src/panoptes/memory/promote.py`（FR-034/035）
- [ ] T064 [US3] 记忆压缩：合并已确认观测、折叠结论、保留否证在 `src/panoptes/memory/compress.py`（FR-033）
- [ ] T065 [US3] 向量召回：用现有 `retrieval/embeddings` 替换词重叠打分在 `src/panoptes/memory/recall.py`（FR-037）
- [ ] T066 [US3] 跨轮状态持久化（已看窗口 / 已确认结论 / 否证 / 待回看 / 未覆盖）在 `src/panoptes/agent/loop/store.py`（FR-036）
- [ ] T067 [US3] `track` 原语：接 `perception/mot.py`，返回轨迹与身份一致性；能力缺失时返回 `unavailable` 在 `src/panoptes/agent/tools/track.py`（FR-021）
- [ ] T068 [US3] `measure` 原语换真引擎：调用 `perception/engine.analyze_candidates` 的窄范围入口，删除 `bbox_gap` 假实现（FR-022）
- [ ] T069 [US3] 撤回后检索与报告不再命中（在检索命中处校验 `events.status`）

**Checkpoint**: 同一素材的第二个问题明显更便宜。

---

## Phase 6: User Story 4 - 平台运营：知道花了多少、为什么加钱 (Priority: P2)

**Goal**: 预算是可见、可解释、可扩张的软治理，不是静默硬墙。

**Independent Test**: 一次含扩张的勘查结束后，轨迹每步有余额，每次扩张有理由与增量。

### Tests for User Story 4

- [ ] T070 [P] [US4] 集成测试：quickstart S8（80% 二选一、扩张留痕、不限需 ack）在 `tests/integration/test_budget_governance.py`
- [ ] T071 [P] [US4] 契约测试：`unlimited` 缺 `ack_estimate` 被拒在 `tests/contract/test_budget_schema.py`

### Implementation for User Story 4

- [ ] T072 [US4] 三档预设（快 / 标准 / 彻底）按时长推导默认预算在 `src/panoptes/agent/loop/governor.py`（FR-045）
- [ ] T073 [US4] 估算端点返回预估消耗与租户剩余额度在 `src/panoptes/platform/investigations_api.py`（api.md §1）
- [ ] T074 [US4] 80% 阈值二选一：`answer.args.decision ∈ {finish_with_gaps, request_extension}`，扩张带 `why_zh/why_en` 与增量（FR-046/047）
- [ ] T075 [US4] "不限"知情确认流程（`ack_estimate` 落库并进轨迹）（FR-045）在 `src/panoptes/agent/loop/governor.py`
- [ ] T076 [US4] 租户配额与宪法预算断路器接线（触顶降级写入局限章节）在 `src/panoptes/agent/loop/governor.py`（FR-048）
- [ ] T077 [US4] 进度事件携带 `budget_used` 与 `budget_total` 在 `src/panoptes/agent/jobs/progress.py`（FR-054）
- [ ] T078 [US4] 前端预算条与扩张理由展示（最小 DOM，不改协议）在 `web/app/reasoning-workbench.js`
- [ ] T079 [US4] 双语扩张理由与预算文案（FR-064）在 `src/panoptes/i18n/strings.py`

**Checkpoint**: 任何一次勘查都能回答"花了多少、为什么"。

---

## Phase 7: User Story 5 - 值班员：它自己发现看错了，改回来 (Priority: P3)

**Goal**: 早期定位错误可通过"回粗"纠正，并在答案中留下改判记录。

**Independent Test**: 注入错误初始定位，检查是否在两次以内回退并修正。

### Tests for User Story 5

- [ ] T080 [P] [US5] 集成测试：quickstart S7（回粗自我纠正）与 S5（反空转）在 `tests/integration/test_ascend_and_loops.py`（**043 承接，032 不再单独关闭**：由 [043 T046/T058](../043-unified-investigation-session/tasks.md) 的停止重开与证据增益反例重验）
- [ ] T081 [P] [US5] 单测：足迹判定（同原语 + 重叠 >50% 视为重复；`purpose=verify` 放行）在 `tests/unit/test_visited.py`

### Implementation for User Story 5

- [ ] T082 [P] [US5] `ascend` 原语：回到父窗口 / 更粗粒度，记录回退原因在 `src/panoptes/agent/loop/ascend.py`（FR-026）
- [ ] T083 [P] [US5] `revisit` 原语：回到某时刻，受足迹约束，`purpose` 必填在 `src/panoptes/agent/tools/revisit.py`（FR-025）
- [ ] T084 [US5] 足迹与反空转：重复请求在 `decide` 阶段拒绝并留痕在 `src/panoptes/agent/loop/visited.py`（FR-013）
- [ ] T085 [US5] 边际收益检测（连续两次无新增证据 → 回粗或收尾）在 `src/panoptes/agent/loop/stop.py`（FR-012；**043 承接**：由 [043 T058](../043-unified-investigation-session/tasks.md) 统一实现动作证据增益与无进展恢复，旧 `_should_stop` 不作为生产停止门）
- [ ] T086 [US5] 改判记录 `corrections[]`（推翻什么、依据什么）在 `src/panoptes/agent/tools/answer.py`（FR-072 可报告性）
- [ ] T087 [US5] 覆盖增量在回粗后正确回填（父窗口由 `indexed` 升为 `inspected`）在 `src/panoptes/agent/loop/coverage.py`（**043 承接并重验**：由 [043 T069–T071](../043-unified-investigation-session/tasks.md) 以实际帧点/ROI/模态/问题/有效性和失败回滚替代仅按窗口秒数升级；未通过前保持未关闭）

**Checkpoint**: 系统能承认并修正自己的判断。

---

## Phase 8: User Story 6 - 值班员：关掉页面再回来，勘查还在 (Priority: P3)

**Goal**: 勘查是作业，可断连、可续跑、不重复计费、幂等。

**Independent Test**: 断连后完成；重启后续跑；重复提交只产出一份结论。

### Tests for User Story 6

- [ ] T088 [P] [US6] 集成测试：quickstart S9（断连 / 重启 / 幂等）在 `tests/integration/test_job_recovery.py`
- [ ] T089 [P] [US6] 集成测试：quickstart S10（不变量违反 → 回滚一次 → 仍失败则终止不出结论）在 `tests/integration/test_invariant_rollback.py`

### Implementation for User Story 6

- [ ] T090 [P] [US6] 作业仓储与状态机（`investigation_jobs`）在 `src/panoptes/agent/jobs/runner.py`（FR-053）
- [ ] T091 [P] [US6] 进度事件与订阅端 `GET /api/investigations/{id}/events`（**仅显式 `Accept: text/event-stream` 才开流**）在 `src/panoptes/agent/jobs/progress.py`（FR-054）
- [ ] T092 [US6] 快照续跑：从最后一致状态恢复，已完成外部调用复用（FR-055）在 `src/panoptes/agent/jobs/runner.py`
- [ ] T093 [US6] 幂等键接线（复用 `platform/idempotency.py`），重复提交返回既有作业（FR-056）
- [ ] T094 [US6] 取消与重试端点 `POST /{id}/cancel`、`POST /{id}/retry`（api.md §8/§9）
- [ ] T095 [US6] 服务重启恢复：worker 启动时重放未完成作业（FR-055/057）在 `src/panoptes/platform/worker.py`
- [ ] T096 [US6] 失败保留已完成观测与覆盖，不整份丢弃（FR-057）在 `src/panoptes/agent/jobs/runner.py`

**Checkpoint**: 六条用户故事全部可用。

---

## Phase 9: Polish & Cross-Cutting

**Purpose**: 回归、可证伪闸门、判断力阶梯、文档收口。

- [ ] T097 [P] 回归比对脚本：同素材同配置比对事件数 / 测量值 / 类型（**不得用时延**）在 `scripts/compare_p06_regression.py`（SC-012、FR-065）
- [ ] T098 [P] Kill 检查点执行脚本与记录模板（10 段盲测 + 评审人排除实现者）在 `scripts/kill_check.py`（plan.md 硬门）
- [ ] T099 [P] 判断力阶梯 L1：跨通道冲突队列（测量 vs 视觉 vs OCR 不一致样本自动入队）在 `scripts/collect_conflicts.py`
- [ ] T100 [P] 判断力阶梯 L2：`negative_findings` 扩为"已看过且确认无事件"，进目录供后续少看在 `src/panoptes/memory/events.py`
- [ ] T101 [P] i18n 完整性测试：所有面向用户状态文案 zh/en 齐备（缺失即失败）在 `tests/unit/test_i18n_investigation.py`
- [ ] T102 删除旧路径：`core.py` 内联 A2 精看分支（`core.py:360-419`），统一走 `inspect_window`（修 AGENTS.md:270 的漂移）
- [ ] T103 性能压测：2 小时视频单次勘查（记录墙钟 / token / 帧数，写入 validation）在 `scripts/bench_investigation.py`
- [ ] T104 更新 `AGENTS.md`、`docs/architecture.md`、能力目录与边界文档（禁止宣称"全链路 agent"）
- [ ] T105 跑 `quickstart.md` 十个场景并归档结果到 `specs/032-analyst-agent-core/validation.md`
- [ ] T106 全量质量门：`ruff check src tests` + `pytest tests/unit tests/contract tests/integration`

---

## Dependencies & Execution Order

### 阶段依赖

- **Setup (T001–T009)**: 无依赖，可立即开始
- **Foundational (T010–T032)**: 依赖 Setup；**阻塞全部用户故事**
  - 其中 **2A 拆墙（T010–T017）** 不依赖内核，可先独立上线
  - **2B 内核（T018–T032）** 依赖 2A
- **US1 (P1)**: 依赖 Foundational
- **US2 (P1)**: 依赖 Foundational；与 US1 可并行（不同文件），但 T055 需 US1 的 `answer` 存在
- **US3 (P2)**: 依赖 US1（需要账本）；T068 独立
- **US4 (P2)**: 依赖 Foundational；T077 依赖 US6 的进度事件骨架
- **US5 (P3)**: 依赖 US1（需要覆盖与足迹）
- **US6 (P3)**: 依赖 Foundational；T091 与 US4 的 T077 共享进度事件
- **Polish**: 依赖所有已交付故事；T097/T098 依赖 US1

### 用户故事内部顺序

- 测试（T033/T034 等）先写并确认失败
- 模型 / 原语 → 服务 → 端点 → 集成
- 单故事未通过 Checkpoint 不进入下一优先级

### 并行机会

- Setup 阶段：T003–T008 全部可并行（不同文件）
- Foundational 2B：T018–T021 可并行（state/ports/invariants/render 互不依赖）
- US1：T035–T038 四个原语可并行
- US2：T050–T052 三个角色文件可并行
- US3：T060–T062 三张表可并行
- Polish：T097–T101 可并行

---

## Parallel Example: User Story 1

```bash
# 四个原语互不依赖，可同时开工：
Task: "catalog 原语（降级版）in src/panoptes/agent/tools/catalog.py"
Task: "skim 原语（候选窗口）in src/panoptes/agent/tools/skim.py"
Task: "overview 原语（全片）in src/panoptes/agent/tools/overview.py"
Task: "focus 原语（fps 参数化）in src/panoptes/agent/tools/focus.py"

# 原语就绪后再做注册表与闸门：
Task: "原语注册表 in src/panoptes/agent/tools/registry.py"（依赖上面四个）
Task: "answer 闸门 in src/panoptes/agent/tools/answer.py"（依赖 T041 覆盖）
```

---

## Implementation Strategy

### 第一步：只上拆墙（1 周，零架构风险）

T010–T017。纯放宽 + 修配置 + 删死代码，可单独发布并立即改善对话质量；有 feature flag，可秒回滚。

### 第二步：MVP（Foundational + US1，约 3 周）

内核对齐全 Null 端口仍可运行；US1 把它接到真实入口，产出"一句问题 → 带证据与缺口的答案"。
**此时就应做第一次 Kill 抽样**（不必等 10 段，先跑 3 段看方向）。

### 第三步：可信（US2 + US3，约 3 周）

复核让结论可被第三方接受；记忆让追问变便宜。这两条是"能进客户流程"的门槛。

### 第四步：可用（US4 + US5 + US6，约 3 周）

成本可见、能自我纠正、能断线续跑。此时才谈"像人一样认真"的演示。

### 第五步：收口与闸门（Polish，1 周）

回归零差异 + Kill 检查点 10 段 + 判断力阶梯 L1/L2 上线。**Kill <6/10 则停止扩张。**

---

## Notes

- [P] 表示不同文件、无未完成依赖
- 每个 Checkpoint 必须验证后才进入下一阶段
- 单次提交按任务或逻辑组切分；提示词/模型/参数变更必须附对比表（宪法 VI）
- 任何会改变既有 P0–P6 行为的改动一律拒绝合入（FR-065/SC-012）
- 不要用端到端时延做回归判据：同一视频冷跑/缓存差 26 倍
