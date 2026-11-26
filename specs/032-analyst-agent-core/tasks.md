# Tasks: 有身份的勘查循环（勘查员 Agent 核心）

**Input**: Design documents from `/specs/032-analyst-agent-core/`

**Prerequisites**: [plan.md](./plan.md) · [spec.md](./spec.md) · [research.md](./research.md) · [data-model.md](./data-model.md) · [contracts/](./contracts/) · [quickstart.md](./quickstart.md)

**Tests**: 包含。理由不是 TDD 偏好，而是 `plan.md` 的 Testing 一节与宪法「质量门」明确要求三类新测试（不变量性质测试、失败分支注入、契约测试）；`quickstart.md` 的 10 个场景需要一个可执行锚点。

**Organization**: 按 spec 的 6 个用户故事分组，每个阶段是独立可测的增量。阶段 A（拆墙）不依赖任何新架构，可先单独上线。

> **2026-11-18 `046 T041` 退役与吸收清账（同步 2026-11-17 `/speckit-analyze`）**：032 共 106 项，现明确区分为 **47 项已完成 `[X]`**（含 `T068` 由 `046 T031` 闭合）、**49 项 `[~]` 已由 `043`/`046` 吸收/退役**（不得重造第二循环）及 **10 项仍开放 `[ ]`**（`T058/T065/T067/T073/T078/T090/T093/T094/T095/T099`）。按 Const **v1.4.0** 与 **043 统一调查会话**，以下旧路径已被 **043 吸收取代（标记为 `[SUPERSEDED / ABSORBED by 043]`）**，不再回到 `agent/loop/service.py::run_once`、`loop/store.py`、`loop/governor.py`、`loop/stop.py` 或 `tools/answer.py`、`tools/review.py` 重造第二执行循环/平行台账；仍然独立开放的能力（如基于真测量引擎的 `gap_scan.v1`、`memory` 长期跨会话召回、长片压测等）见各任务注释，具体执行统一归口至 [043 tasks.md](../043-unified-investigation-session/tasks.md) 与 [045 spec.md](../045-dynamic-visual-harness/spec.md)。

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
- [~] T044 [US1] `[SUPERSEDED by 043 T170 / Const v1.4.0]` 路由接入：`core.handle_turn` 的开放问题分支已改走统一会话 `InvestigationSession` + `SessionRuntimeAdapter`（不再接入已退役的 `agent/loop/service.py::run_once`）
- [X] T045 [US1] 双语状态文案（角色名、拒绝原因、缺口说明、`kind=failed` 的原因码）在 `src/panoptes/i18n/strings.py`（FR-064）
- [X] T046 [US1] 无目录时的时长分流（≤阈值直接勘查并声明"未建档"；>阈值先建档且进度可见、可中途改选）在 `src/panoptes/agent/loop/bootstrap.py`（FR-069/070）
- [X] T047 [US1] 集成测试：quickstart S2（分流）与 S3（覆盖平账，含正控）在 `tests/integration/test_coverage_and_gate.py`

**Checkpoint**: US1 可独立演示——一句开放问题产出带证据与缺口的答案。

---

## Phase 4: User Story 2 - 质控复核员：每条结论都能被独立复核，否掉的不能发文 (Priority: P1)

**Goal**: 复核员只读证据、不看推理链，三态输出；不支持的结论被打回而非免责发布。

> **[ABSORBED by 033 / 043 T104–T115 & T172]**：本阶段 `T048–T057` 已转移并实装在 `043` 统一会话的四层独立复核通道（`src/panoptes/agent/session/verify.py`、`review_adjudication.py`、`graph_builder.py`、`roles/verifier.py`、`loop/verifier_judge.py`）；`tools/review.py`、`tools/answer.py`、`loop/store.py` 不再单独闭环。

**Independent Test**: 构造 10 条结论（5 条证据不足），检查不足者全部未进正文且给出"缺什么"。

### Tests for User Story 2

- [~] T048 [P] [US2] `[ABSORBED by 043 T104–T115 & T172]` 契约测试：`review.args` 不能携带推理链、confirmed 进正文必须有 `supported`（现由 `tests/unit/session/test_verification.py` / `tests/unit/session/test_review_adjudication.py` 承接）
- [~] T049 [P] [US2] `[ABSORBED by 043 T172]` 集成测试：quickstart S6（三态与隔离复核，现由 `tests/integration/test_session_typed_coverage_gap.py` 承接）

### Implementation for User Story 2

- [~] T050 [P] [US2] `[SUPERSEDED by 033 / 043]` 角色五元组目录（已收敛至 `session/verify.py` + `roles/verifier.py` + `roles/pixel_review.py` + `roles/artifact_review.py`）
- [~] T051 [P] [US2] `[ABSORBED by roles/verifier.py + 043]` 复核员提示（已实装于 `agent/roles/verifier.py` `v-verifier@1.1.0` 分面复核包）
- [~] T052 [P] [US2] `[ABSORBED by 043]` 勘查员提示与工具目录由 `agent/session/runtime.py` + `agent/harness/specs.py` 承担
- [~] T053 [US2] `[ABSORBED by harness / roles]` 六段式渲染器由 `verifier.render_prompt` + harness 组装替代
- [~] T054 [US2] `[SUPERSEDED by 043 T172]` `review` 原语（`tools/registry.py` 已将旧 `review` 标 `degraded`，每轮由 `adjudicate_candidate` 强制执行四层复核）
- [~] T055 [US2] `[SUPERSEDED by 043 T171/T172]` 正文门禁前移已由 `EvidenceGraph.add_claim` + `StopPolicy` 承担
- [~] T056 [US2] `[ABSORBED by 043 T108/T172]` 未通过复核保持 `body_eligible=False` 并重开子问题（`StopPolicy` + `verify.py`）
- [~] T057 [US2] `[SUPERSEDED by 041 / 043 V30]` 角色标识与提示版本改记入 `041 TraceEvent` 与 `VerificationRecord`（不再写 legacy `loop/store.py`）

**Checkpoint**: US1 + US2 同时可用——能勘查，也能证明结论站得住。

---

## Phase 5: User Story 3 - 值班员追问：不用重新看片，查账就能答 (Priority: P2)

**Goal**: 追问从账本与实体记忆回答，边际视觉调用显著下降。

**Independent Test**: 对同一视频连问三题，第二三题的视觉调用数显著低于第一题，且答案引用前序证据。

### Tests for User Story 3

> **[PARTIALLY ABSORBED by 043 WorkingSet / V30]**：记忆/实体/撤回主链不得再建第二份平行台账（Const XII），跨轮状态已收口到 `agent/session/`（V30）与 `agent/session/incremental.py`（T174）；仅实体跨轮继承（043 T186/T093）与 `gap_scan.v1` 真引擎替换仍开放。

- [ ] T058 [P] [US3] 集成测试：quickstart 追问场景（第二次勘查零视觉调用）在 `tests/integration/test_followup_reuse.py`（与 `043 T091–T103` / `test_session_reuse.py` 协同）
- [~] T059 [P] [US3] `[ABSORBED by 043 WorkingSet compression / 045 ContextEngine]` 单测：压缩后 token 下降 ≥50% 且结论不丢在 `tests/unit/test_memory_compress.py`

### Implementation for User Story 3

- [~] T060 [P] [US3] `[SUPERSEDED by 043 Claim/EvidenceGraph]` `events` 仓储与读写（以 `WorkingSet` / `EvidenceGraph` 为唯一真值，不建平行 `memory/events.py` 台账）
- [~] T061 [P] [US3] `[SUPERSEDED by 043 T186 / EntityGraph]` `entities` 仓储归并进 `WorkingSet.EntityGraph`（V30），不在 `memory/entities.py` 另立实体台账
- [~] T062 [P] [US3] `[ABSORBED by 041 TraceEvent + 043 Observation]` 扩展 `observations` 只保留与 `EvidenceGraph` 对齐的只读引用
- [~] T063 [US3] `[ABSORBED by 043 T091/T102/T174]` 晋升与撤回由 `EvidenceGraph` 修订链与 `catalog/incremental` 负责
- [~] T064 [US3] `[ABSORBED by 043 Compression + 045 ContextEngine]` 记忆压缩转由 `WorkingSet.compression` 与 `045` Visual Working Memory 执行
- [ ] T065 [US3] 向量召回：用现有 `retrieval/embeddings`（`omni_v1`）替换词重叠打分在 `src/panoptes/memory/recall.py`（FR-037；需保持 043 复用政策过滤）
- [~] T066 [US3] `[SUPERSEDED by 043 WorkingSet + V30]` 跨轮状态持久化已收口到 `agent/session/store.py`（不再写入 legacy `agent/loop/store.py`）
- [ ] T067 [US3] `track` 原语：接 `perception/mot.py` 与 `045` 开放词汇指称/外观 ReID，返回真实几何轨迹与身份候选在 `src/panoptes/agent/tools/track.py`（FR-021；闭集 COCO-80 解锁已先在 `tools/detect.py` 落地）
- [X] T068 [US3] `measure` 原语换真引擎：调用 `gap_scan.v1` / `perception/engine.analyze_candidates` 窄范围测量替换 `bbox_gap` 像素启发式在 `src/panoptes/agent/agent_runtime.py`（FR-022）（**046 T031 已收口完成**：在线 `measure_gap_window` 已统一走 `gap_scan.v1`）
- [~] T069 [US3] `[ABSORBED by 043 T102/T149]` 撤回后检索与报告不再命中由 `WorkingSet` 修订与 `EvidenceUnit` / `session` 撤回传播承接

**Checkpoint**: 同一素材的第二个问题明显更便宜。

---

## Phase 6: User Story 4 - 平台运营：知道花了多少、为什么加钱 (Priority: P2)

**Goal**: 预算是可见、可解释、可扩张的软治理，不是静默硬墙。

> **[ABSORBED by 043 T013 / T100 / T101]**：唯一预算账本已收口到 `agent/session/budget.py` + `WorkingSet.budget_ledger` + `session/budget_review.py`（`loop/governor.py` 非生产唯一预算权威）。

**Independent Test**: 一次含扩张的勘查结束后，轨迹每步有余额，每次扩张有理由与增量。

### Tests for User Story 4

- [~] T070 [P] [US4] `[ABSORBED by 043 budget tests]` 集成测试：quickstart S8（现由 `tests/unit/session/test_session_budget_review.py` 承接）
- [~] T071 [P] [US4] `[ABSORBED by 043 budget schema]` 契约测试：`unlimited` 缺 `ack_estimate` 被拒（归口 043 budget ledger schema）

### Implementation for User Story 4

- [~] T072 [US4] `[SUPERSEDED by 043 budget.py]` 三档预设按时长推导默认预算在 `src/panoptes/agent/loop/governor.py`
- [ ] T073 [US4] 估算端点返回预估消耗与租户剩余额度在 `src/panoptes/platform/investigations_api.py`（api.md §1；现需对齐 043 `WorkingSet.budget_ledger`）
- [~] T074 [US4] `[ABSORBED by 043 budget_review.py]` 80% 阈值扩张决策由 `session/budget_review.py` 承接
- [~] T075 [US4] `[SUPERSEDED by 043 budget.py]` "不限"知情确认归口至 `041 TraceEvent` 与 `WorkingSet.budget_ledger`
- [~] T076 [US4] `[ABSORBED by 043 budget.py]` 租户配额与宪法预算断路器接线归口至 `agent/session/budget.py`
- [~] T077 [US4] `[ABSORBED by 041 / SSE]` 进度事件携带预算信息在 `041 TraceEvent` 与 `/api/investigation-sessions/{id}/events`
- [ ] T078 [US4] 前端预算条与扩张理由展示（最小 DOM，不改协议）在 `web/app/reasoning-workbench.js`
- [~] T079 [US4] `[ABSORBED by 043 T155]` 双语扩张理由与预算文案在 `src/panoptes/i18n/strings.py`

**Checkpoint**: 任何一次勘查都能回答"花了多少、为什么"。

---

## Phase 7: User Story 5 - 值班员：它自己发现看错了，改回来 (Priority: P3)

**Goal**: 早期定位错误可通过"回粗"纠正，并在答案中留下改判记录。

**Independent Test**: 注入错误初始定位，检查是否在两次以内回退并修正。

### Tests for User Story 5

- [~] T080 `[ABSORBED by 043]` [P] [US5] 集成测试：quickstart S7（回粗自我纠正）与 S5（反空转）在 `tests/integration/test_ascend_and_loops.py`（**043 承接，032 不再单独关闭**：由 [043 T046/T058](../043-unified-investigation-session/tasks.md) 的停止重开与证据增益反例重验）
- [~] T081 [P] [US5] `[ABSORBED by 043 T058/T065]` 单测：足迹判定在 `tests/unit/test_visited.py`（已由 `agent/session/progress.py` 重复动作检测承接）

### Implementation for User Story 5

- [~] T082 [P] [US5] `[ABSORBED by 045 / WorkingSet]` `ascend` 回粗控制转移至 `045` dynamic workflow Rail 与唯一 `SessionRuntimeAdapter`（不再在 `loop/ascend.py` 另建状态机）
- [~] T083 [P] [US5] `[ABSORBED by inspect_video_window / 043]` `revisit` 受覆盖/进展门约束于统一工具集，不保留独立 `tools/revisit.py`
- [~] T084 [US5] `[ABSORBED by 043 T058 / progress.py]` 足迹与反空转由 `agent/session/progress.py` 与 `041 Trace` 承担
- [~] T085 `[ABSORBED by 043]` [US5] 边际收益检测（连续两次无新增证据 → 回粗或收尾）在 `src/panoptes/agent/loop/stop.py`（FR-012；**043 承接**：由 [043 T058](../043-unified-investigation-session/tasks.md) 统一实现动作证据增益与无进展恢复，旧 `_should_stop` 不作为生产停止门）
- [~] T086 [US5] `[ABSORBED by 043 Claim.correction]` 改判记录归口 `EvidenceGraph` Revision & `Claim.correction`（不再由 `tools/answer.py` 书写）
- [~] T087 `[ABSORBED by 043]` [US5] 覆盖增量在回粗后正确回填（父窗口由 `indexed` 升为 `inspected`）在 `src/panoptes/agent/loop/coverage.py`（**043 承接并重验**：由 [043 T069–T071 + T174](../043-unified-investigation-session/tasks.md) 以实际帧点/ROI/模态/问题/有效性、失败回滚与政策级过滤替代旧秒数覆盖；`043` 测绿后旧路径不再启用）

**Checkpoint**: 系统能承认并修正自己的判断。

---

## Phase 8: User Story 6 - 值班员：关掉页面再回来，勘查还在 (Priority: P3)

**Goal**: 勘查是作业，可断连、可续跑、不重复计费、幂等。

**Independent Test**: 断连后完成；重启后续跑；重复提交只产出一份结论。

### Tests for User Story 6

> **[PARTIALLY ABSORBED by 043 T019/T060/T162/T170 & 041 Trace]**：后台作业组合根已接 `SessionRuntimeAdapter`（043 T170）；事件流由 `agent_api.py` + `041 TraceEvent` 承担；断连恢复/不变量回滚演练由 `043 T162` 接管。

- [~] T088 [P] [US6] `[ABSORBED by 043 T162]` 集成测试：quickstart S9（断连 / 重启 / 幂等）
- [~] T089 [P] [US6] `[ABSORBED by 043 T019/T162]` 集成测试：quickstart S10（不变量违反与 CAS 回滚）

### Implementation for User Story 6

- [ ] T090 [P] [US6] 作业仓储与状态机（`investigation_jobs`）在 `src/panoptes/agent/jobs/runner.py`（FR-053；已接入 043 `T170` 组合根）
- [~] T091 [P] [US6] `[ABSORBED by 041 / agent_api.py]` 进度事件与 SSE 流已收口为 `GET /api/agent/runs/{id}/events` / `/api/investigation-sessions/{id}/events`（仅显式 `Accept: text/event-stream` 开流）
- [~] T092 [US6] `[ABSORBED by 043 V30 + service.rebuild]` 快照续跑由 `InvestigationSession.rebuild` + V30 承担
- [ ] T093 [US6] 幂等键接线（复用 `platform/idempotency.py` / `041` 幂等约束），重复提交返回既有作业/会话（FR-056）
- [ ] T094 [US6] 取消与重试端点 `POST /{id}/cancel`、`POST /{id}/retry`
- [ ] T095 [US6] 服务重启恢复：worker 启动时重放未完成作业（FR-055/057）在 `src/panoptes/platform/worker.py`
- [~] T096 [US6] `[ABSORBED by 043 V30]` 失败保留已完成观测与覆盖已由 `WorkingSet` / `TraceEvent` 原子投影承接

**Checkpoint**: 六条用户故事全部可用。

---

## Phase 9: Polish & Cross-Cutting

**Purpose**: 回归、可证伪闸门、判断力阶梯、文档收口。

- [~] T097 [P] `[ABSORBED by 043 T157/T179]` 回归比对脚本迁移至 `scripts/run_parity_real_run.py` 与 `eval/investigation/`
- [~] T098 [P] `[ABSORBED by 043 US1 + T043/T159]` Kill / 独立人工盲测门迁移至 043 80+54 独立 GT 协议
- [ ] T099 [P] 判断力阶梯 L1：跨通道冲突队列（测量 vs 视觉 vs OCR 不一致样本自动入队）在 `scripts/collect_conflicts.py`
- [~] T100 [P] `[ABSORBED by 043 CoverageCube.assess_negative]` 强否定发现已迁入 `CoverageCube.assess_negative` + `WorkingSet`
- [~] T101 [P] `[ABSORBED by 043 T155]` i18n 完整性测试收口到 `scripts/check_i18n.py --check`
- [~] T102 `[SUPERSEDED by 043 T170]` 旧内联 A2 分支及 legacy `_default_runner` 已随统一组合根降级/退役
- [~] T103 `[ABSORBED by 043 T115-T137/T160]` 长视频性能压测迁移至 `043` US6 真实长视频门禁（10×30–60min）
- [~] T104 `[ABSORBED by 043 T164]` 更新 `AGENTS.md`、`docs/architecture.md` 与能力边界文档归口 043 Phase 12
- [~] T105 `[ABSORBED by 043 validation.md]` 验证归档迁移至 `specs/043-unified-investigation-session/validation.md`
- [~] T106 `[ABSORBED by 043 T153/T154/T163]` 全量离线/集成质量门归口 043 Phase 12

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
