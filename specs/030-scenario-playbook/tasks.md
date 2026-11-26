# Tasks: 030 场景 Playbook 与动态工作流（SOP 执行层）

**Input**: Design documents from `/specs/030-scenario-playbook/`

**Prerequisites**: [plan.md](./plan.md)（必需）、[spec.md](./spec.md)（US1–US7）、
[research.md](./research.md)、[data-model.md](./data-model.md)、[contracts/](./contracts/)、[quickstart.md](./quickstart.md)

**Tests**: 规格要求独立验证（SC-001/004/005/011/012）与既有测试门禁，故保留测试任务；
每个故事先写测试再实现，测试必须先失败。

**Organization**: 按 spec 的用户故事分组（US1–US7），每个故事可独立实现、独立验证。
**ID 策略**：T001–T106 为跨文档稳定标识（plan/data-model/playbook-api 有引用）；
本轮合并了 9 个重复任务（见附录 A），保留原编号不重排；**执行顺序以相位与依赖为准，不按 ID 排序**。

## Format: `[ID] [P?] [Story] Description`

- **[P]**：可并行（不同文件、无未完成依赖）
- **[Story]**：US1–US7（Setup/Foundational/Polish 不带）
- 每条任务都带**精确文件路径**与验收动作

## Path Conventions

单仓库：`src/panoptes/`、`scripts/`、`tests/`、`web/`、`specs/`、`docs/`。

## 实现进度（2026-11-04，`/speckit-implement` 后）

**已实现（55/97）**：
- **Setup + Foundational 全部**：T001–T016、T061/T062/T064/T065/T103/T104/T105/T106（V21 8 表、029 `playbook_ref`、store、API 骨架、agent-policy、run_events、迁移方言修复、import 门禁）。
- **US1 全部**：T017–T024（6 个真实 `skill.*` handler + 6 份内置 IR 拓扑执行 + 执行器 + 6/6 golden diff=0）。
- **US2 部分**：T025–T028 + T063/T067/T068（validate/lint、IR→双语文本、`GET .../text`、`POST .../validate`）；**T029 未完成**（“否定结论”尚无字段可判定）。
- **US3 部分**：T030/T032–T035 + T069（编译/Claim 上限/缓存/取消/checkpoint/dry-run）；**T031 部分**（`when` 二分支/取消/checkpoint 已做；有界循环/子流程/汇合因 IR 无字段未做）。
- **US6 部分**：T066/T067/T070/T072——读接口、前端 api.js/入口链接、真实 IR 画布与真实版本切换已接通（有 `/api/playbooks` 时显示「真实 IR」，失败回退示例数据）；T050 的读接口契约测试已有，trace 未接。

**未实现的关键面**：harness 的 Idempotency-Key / 高风险硬门（T077/T098 部分）、runs/trace/SSE（T101）、数据集评测（T081–T085）、前端 trace overlay（T073）、CLI（T102）、US5 合成（T041–T046/T100）、US7 版本发布（T086–T090）；前端写操作已接通（T074–T080/T099）。
**已知阻塞**：T029 需先定义“否定结论”字段；T031 需 IR schema 增量；T050 的 trace 字段依赖 T101。

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 目录、依赖、契约导出、评测记录骨架。

- [x] T001 [P] 建立目录骨架：`src/panoptes/scenario/playbooks/`、`src/panoptes/agent/playbook/`、`tests/unit/test_playbook_*.py`、`tests/contract/test_playbook_*.py`、`tests/integration/test_playbook_*.py`
- [x] T002 [P] 确认 `pyproject.toml` 无新增依赖（pydantic v2 / PyYAML 已有），把结论写回 `specs/030-scenario-playbook/plan.md` 的 Technical Context
- [x] T003 [P] 建立 `scripts/export_playbook_contracts.py`，复用 029 的「模型是源、schema 是产物」模式
- [x] T004 [P] 建立 `src/panoptes/scenario/playbooks/builtin/` 目录与 6 个 YAML 占位（traffic/road_debris/wrong_way/flow_stats/zone_intrusion/rail_intrusion）
- [x] T005 [P] 在 `tests/unit/test_playbook_imports.py` 增加 import 方向检查：`scenario/playbooks/` 与 `capabilities/nodes.py` 不得 import `agent/`（FR-045）
- [x] T006 [P] 建立 `docs/playbook/` 评测记录骨架：`golden-2026-11.md`、`synthesis-eval-2026-11.md`、`eval-template.md`（SOP lint / golden / agent 遵守率）

---

## Phase 2: Foundational（阻塞全部用户故事）

**Purpose**: IR、节点、V21 全表、store、API 骨架、角色/事件/契约；完成前任何故事不得开始。

**⚠️ CRITICAL**: 本相位完成前，US1–US7 不得进入实现。

### IR 与节点（已实现）

- [x] T007 `src/panoptes/scenario/playbooks/schema.py`：实现 `PackFlow@1`（`flow_id/version/pack_id/display_name/description/applicable_scenes/inputs/outputs/evidence_contract/budgets/nodes/monitoring/provenance/claim_ceiling`），`extra="forbid"`
- [x] T008 [P] `src/panoptes/scenario/playbooks/schema.py`：实现 `SceneSpec` / `IOSpec` / `EvidenceContract` / `Budget` / `ContextPolicy` / `ModelPolicy` / `FailurePolicy` / `Monitoring` / `Provenance`
- [x] T009 `src/panoptes/scenario/playbooks/schema.py`：跨字段校验——`claim_ceiling=confirmed` 需精看覆盖 + `measurement` 证据 + measurement 节点；`needs` 必须有 rationale；终端节点必须有 evidence_contract；DAG 无环
- [x] T010 [P] `src/panoptes/scenario/playbooks/schema.py`：`semantic_hash()`（排除布局/创建时间；键排序；中文稳定）
- [x] T011 `src/panoptes/capabilities/nodes.py`：`NodeDescriptor` / `PortSpec` / 注册表（type/version/group/inputs/outputs/params_schema/cost_tier/l_tier/deterministic/failure_semantics/health）
- [x] T012 [P] `src/panoptes/capabilities/nodes.py`：注册 16 个节点（`video.input` / `time.scope` / `l0.motion` / `detect.objects` / `measure.gap` / `agent.inspect_window` / 6 个 `skill.*` / `evidence.bind` / `claim.emit` / `report.compose` / `human.confirm`），缺 handler 标 `unavailable`
- [x] T015 [P] `scripts/export_playbook_contracts.py`：导出 `specs/030-scenario-playbook/contracts/packflow.schema.json` 与 `node-descriptor.schema.json`
- [x] T016 [P] 契约测试：`tests/contract/test_playbook_schema.py`、`tests/unit/test_node_registry.py`、`tests/unit/test_playbook_hash.py`

### 029 增量与 V21（未实现）

- [x] T013 [P] `src/panoptes/packs/contract.py`：`PackManifestV2` 增可选 `playbook_ref: str = ""` / `agent_policy_ref: str = ""`；`kind=workflow|hybrid` 且 `playbook_ref=""` → 校验失败；`src/panoptes/packs/loader.py` 解析 `builtin:<pack_id>` 与包内相对路径（拒绝 `..`/绝对路径/符号链接逃逸）；重新导出 `specs/029-extension-contract/contracts/pack-manifest*.json`
- [x] T014 `src/panoptes/platform/migrations.py`：V21 基础——`playbook_versions` 表 + `recipe_runs` 增列 `flow_id/flow_version/ir_hash/claim_ceiling/deviations_json` + 索引
- [x] T061 `src/panoptes/platform/migrations.py`：扩展 T014——新增 `playbook_live`、`playbook_harness_jobs`、`playbook_datasets`、`playbook_dataset_samples`、`playbook_eval_runs`、`playbook_eval_samples`、`playbook_audit` + 索引/唯一约束 + `recipe_runs` 增列 `face/eval_run_id`；SQLite + Postgres 两套 DDL（键名用 `postgresql`）
- [x] T062 `src/panoptes/agent/playbook/store.py`：版本读写、live 指针、审计写入、乐观锁（`semantic_hash`）；只做持久化，不含业务规则
- [x] T064 `src/panoptes/platform/playbooks_api.py`：路由骨架 + `mount_playbooks_api(app)` + 鉴权/租户/嵌套错误信封/分页/幂等 helper（复用 `principal_of` / `api_error` / `lang_response` / `audit`），在 `src/panoptes/platform/app.py` 注册
- [x] T065 [P] `tests/contract/test_playbook_api.py`：路由注册、双语错误、跨租户同形 404、分页、错误码映射
- [x] T103 `src/panoptes/platform/migrations.py`：修 V20 表键 `"postgres"` → `db.dialect` 的 `"postgresql"`（当前 PG 会 KeyError），V21 同键；补 `tests/unit/test_migrations_dialect.py`
- [x] T104 `src/panoptes/agent/run_events.py`：扩 `EVENT_TYPES`（`node.started/node.finished/node.degraded/deviation/flow.finished/plan.*/eval.*/claim.ceiling_rejected`）与 `SAFE_PAYLOAD_KEYS`；补 `tests/contract/test_run_events_playbook.py`，避免 `/events` 500 或静默丢字段
- [x] T105 [P] `src/panoptes/agent/policy.py`：`PlaybookAgentPolicy` pydantic 模型；`scripts/export_playbook_contracts.py` 导出 `contracts/agent-policy.schema.json`；契约测试（模型是源）
- [x] T106 [P] `specs/030-scenario-playbook/spec.md` Clarifications：补差异裁定——`edges` 由 `needs` 派生、`FailurePolicy.condition` 与 flow 级 `model_policy` 为 P2 增量、错误信封嵌套、`canceled` 单 l、`group_kind` 列名

**Checkpoint**: IR + 节点 + V21 + store + API 骨架 + 契约测试就绪，可开始 US1–US7。

---

## Phase 3: User Story 1 - 6 个内置包变成可执行 Playbook（P1）🎯 MVP

**Goal**: 6 个包全部以 `skill.*` 不透明节点接入；同一视频/参数，输出与现管线一致。

**Independent Test**: 6 段 golden 视频分别走现管线与 Playbook，事件/台账/报告逐字段 diff 为 0（SC-001）。

### Tests for User Story 1 ⚠️

- [x] T023 [P] [US1] `tests/integration/test_playbook_golden.py`：6 段 golden 视频逐字段 diff（事件/台账/报告），先写测试并确认失败

### Implementation for User Story 1

- [x] T017 [US1] `src/panoptes/capabilities/node_adapters.py`：6 个 `skill.*` 节点 → 现有 `src/panoptes/scenario/packs/` 管线适配（输入/输出/成本/失败映射）
- [x] T018 [P] [US1] `src/panoptes/scenario/playbooks/builtin/traffic.yaml`：输入 → `skill.traffic` → 证据 → 报告；`claim_ceiling=confirmed`（测量路径）
- [x] T019 [P] [US1] `src/panoptes/scenario/playbooks/builtin/road_debris.yaml` / `wrong_way.yaml`：快速链路两份最小 Playbook
- [x] T020 [P] [US1] `src/panoptes/scenario/playbooks/builtin/flow_stats.yaml` / `zone_intrusion.yaml` / `rail_intrusion.yaml`：统计/监测三份最小 Playbook
- [x] T021 [US1] `src/panoptes/scenario/playbooks/loader.py`：内置/包内 `playbook.yaml` 解析（`playbook_ref` 相对路径；拒绝 `..`/绝对路径/符号链接逃逸）
- [x] T022 [US1] `src/panoptes/agent/playbook/execute.py`：最小执行器（单节点 + 证据 + 报告）跑通 6 个包；缺 handler 按 `on_failure` 处置，不静默成功
- [x] T024 [US1] 真跑 6 段 golden，回填实测输出与差异说明到 `docs/playbook/golden-2026-11.md`

**Checkpoint**: 6 个包可由 Playbook 执行，SC-001 diff=0；在此之前不得说「6 个包已打开」。

---

## Phase 4: User Story 2 - SOP 五问成为可校验契约（P1）

**Goal**: 场景/步骤/顺序理由/验收/失败处置/监控，缺一项不能发布；文本由 IR 生成。

**Independent Test**: 构造缺 `rationale` 的步骤、缺 `acceptance` 的终端、缺 `on_failure` 的模型调用，三次发布均被拒绝并定位到节点/字段。

### Tests for User Story 2 ⚠️

- [x] T028 [P] [US2] `tests/unit/test_playbook_lint.py`：缺 `rationale` / `acceptance` / `on_failure` / `monitoring` 各一例
- [ ] T029 [P] [US2] `tests/contract/test_playbook_validate.py`：端口类型不兼容、confirmed 无精看覆盖、否定无负发现

### Implementation for User Story 2

- [x] T025 [US2] `src/panoptes/agent/playbook/validate.py`：schema/graph/bindings/ports/capabilities/evidence/budget 六段校验
- [x] T026 [US2] `src/panoptes/agent/playbook/lint.py`：7 条 SOP lint（场景负面条件/顺序理由/验收/失败处置/confirmed 覆盖/monitoring/provenance）
- [x] T027 [US2] `src/panoptes/agent/playbook/errors.py`：结构化错误（`code/severity/node_id/port/field/zh/en/fix`）与 `publishable()`
- [x] T063 [P] [US2] `src/panoptes/agent/playbook/text.py`：IR → 双语 SOP 文本（场景/步骤/理由/验收/失败/监控），不得手写第二份逻辑
- [x] T068 [US2] `src/panoptes/platform/playbooks_api.py`：`POST /api/playbooks/{flow_id}/validate` 返回 issues + `publishable`；内置 flow 只读（403 `builtin_readonly`）

**Checkpoint**: 五问可被机器检查；发布门禁成立（SC-002/003）。

---

## Phase 5: User Story 3 - 同一 IR 三种执行、Claim 上限（P1）

**Goal**: `pipeline` / `workflow` / `agent` 三种物化；`confirmed` 只能来自测量/确定性路径。

**Independent Test**: 同一 IR 三种物化语义哈希一致；agent 面越级 `confirmed` 被拒；测量/语义冲突并列保留。

### Tests for User Story 3 ⚠️

- [x] T034 [P] [US3] `tests/unit/test_playbook_compile.py`：拓扑/并行/环/悬空边/预算
- [x] T035 [P] [US3] `tests/integration/test_playbook_claim_ceiling.py`：agent 面 confirmed 拒绝；pipeline 测量可 confirmed；冲突并列

### Implementation for User Story 3

- [x] T030 [US3] `src/panoptes/agent/playbook/compile.py`：IR → `ExecutionPlan`（拓扑/分层/并行/预算/缓存键）
- [x] T032 [US3] `src/panoptes/agent/playbook/execute.py`：`claim.emit` 强制 `claim_ceiling`；越级拒绝并记事件
- [ ] T031 [US3] `src/panoptes/agent/playbook/execute.py`：分支/枚举分支/有界循环/checkpoint/取消/失败三态（禁止无界循环/递归）
- [x] T033 [US3] `src/panoptes/agent/playbook/execute.py`：确定性节点内容寻址缓存；模型节点标 `non_deterministic` + 模型/prompt/seed
- [x] T069 [US3] `src/panoptes/agent/playbook/execute.py` + `src/panoptes/platform/playbooks_api.py`：dry-run（零 token）返回计划层级/预算/估算 + `POST /api/playbooks/{flow_id}/dry-run`

**Checkpoint**: 三种物化可跑，Claim 上限被运行时强制（SC-011）。

---

## Phase 6: User Story 4 - Agent 按 Playbook 规划/执行/监控（P2）

**Goal**: 计划受 IR 约束；plan vs actual、偏离、覆盖、预算、有界重规划可回放。

**Independent Test**: 42.58s 路口 + 19.29s 铁路两段；trace 含 `plan_recorded`、逐节点、`plan_executed`、未看区间；预算不超。

### Tests for User Story 4 ⚠️

- [ ] T040 [P] [US4] `tests/integration/test_playbook_agent_trace.py`：两段视频（回放或真实网关），断言计划/实际/未看区间/预算/偏离事件

### Implementation for User Story 4

- [ ] T036 [US4] `src/panoptes/agent/playbook/agent_binding.py`：IR → 计划骨架（场景/步骤/工具白名单/窗口/调用上限/claim_ceiling）
- [ ] T037 [US4] `src/panoptes/agent/playbook/trace.py`：`plan_recorded / node.* / plan_executed / plan_revised / deviation / flow.finished`，接入 `src/panoptes/agent/run_events.py`
- [ ] T038 [US4] `src/panoptes/agent/playbook/agent_binding.py`：bounded deviation（只允许窗口/工具/顺序）；新增节点/工具拒绝并记事件；replan ≤ 上限
- [ ] T039 [US4] 接入 `src/panoptes/agent/core.py` / `src/panoptes/agent/agent_runtime.py`：有 Playbook 时走绑定，无 Playbook 走既有路径
- [ ] T101 [US4] `src/panoptes/platform/playbooks_api.py`：`POST .../runs`（提交时 pin `(flow_id, version, semantic_hash)`）+ `GET .../runs` + `GET .../runs/{run_id}` + `GET .../runs/{run_id}/events`（仅显式 `Accept: text/event-stream` 走 SSE，其余 JSON 快照）+ `POST .../runs/{run_id}/cancel`

**Checkpoint**: Agent 不再自由发挥；trace 可回放（SC-004/005）。

---

## Phase 7: User Story 5 - 文本/文档/视频造 workflow + harness 编辑（P2）

**Goal**: 合成草稿受节点白名单约束，不自动发布；一句话改 IR 先预览、再应用。

**Independent Test**: 20 条描述 ≥80% 通过，编造节点 0；示例视频候选在留出视频 dry-run；
「把报告改成需要人工确认」产出 `rename + set checkpoint`，非法补丁整批拒绝、`If-Match` 冲突 409。

### Tests for User Story 5 ⚠️

- [ ] T045 [P] [US5] `tests/unit/test_playbook_synthesis.py`：编造节点=0、能力缺口、留出视频 dry-run、视频候选不自动发布
- [x] T080 [P] [US5] `tests/unit/test_playbook_harness.py` + `tests/contract/test_playbook_harness_api.py`：非法补丁 422 不落库、If-Match 409、取消无版本、重复 apply 幂等、编造节点拒绝

### Implementation for User Story 5

- [ ] T041 [US5] `src/panoptes/agent/playbook/synthesis.py`：文本/文档 → 草稿 IR（节点白名单、参数默认值、`capability_gap`）
- [ ] T042 [US5] `src/panoptes/agent/playbook/synthesis.py`：示例视频 → 候选 IR（场景探针 + 能力发现 + 候选步骤/ROI/阈值；仅内部入口；留出视频 dry-run）
- [ ] T043 [US5] `src/panoptes/agent/playbook/synthesis.py`：现有包 + 新描述 → 变体（只改参数/阈值/负条件）+ 基准 diff
- [x] T074 [US5] `src/panoptes/agent/playbook/patch.py`：`rename/set/add/remove/reorder` 五类补丁 + 字段白名单 + 语义 diff + 原子校验（参考 `src/panoptes/agent/recipes/patch.py`）
- [x] T075 [US5] `src/panoptes/agent/playbook/harness.py`：作业状态机 + 阶段 `read_ir → generate_patch → validate → dry_run → diff → proposed_version`；失败/取消/超时
- [x] T076 [US5] `src/panoptes/platform/playbooks_api.py`：`POST .../harness/instructions`、`GET .../harness/jobs/{job_id}`、`POST .../apply`、`POST .../cancel`
- [ ] T077 [US5] `src/panoptes/platform/playbooks_api.py`：高风险参数确认 + `playbook_audit` + `Idempotency-Key` + `If-Match` 乐观锁（409 返回当前哈希）
- [ ] T098 [US5] `src/panoptes/platform/playbooks_api.py`：`POST /api/playbooks`（创建草稿）+ `PUT .../draft`（保存草稿，`If-Match`、`Idempotency-Key`、内置只读）
- [x] T099 [US5] `src/panoptes/platform/playbooks_api.py`：`GET .../diff?from=&to=`（节点/字段/证据/预算的语义 diff）
- [ ] T100 [US5] `src/panoptes/platform/playbooks_api.py`：`POST .../synthesize`（`mode=video` 仅 admin）+ `POST .../variants`（零 token、capability_gap、不自动发布）
- [x] T078 [US5] `web/app/views/playbook.js`（未拆 composer.js）：输入坞接真实作业——发送/轮询（1s→3s 退避）/取消/重试/阶段行；不阻塞切版本
- [x] T079 [US5] `web/app/views/playbook.js`（未拆 panels.js）：「修改」tab——补丁 + 语义 diff + 风险标记 + 确认应用 + 应用后复校验
- [ ] T044 [US5] `docs/playbook/review-gate.md` + `src/panoptes/agent/playbook/publish.py`：人审 + dry-run + shadow + 发布门禁；高风险参数确认记录（`playbook_audit`）
- [ ] T046 [US5] 20 条真实描述评测：`docs/playbook/synthesis-eval-2026-11.md`（通过率/修复次数/缺口）

**Checkpoint**: 「造 workflow」可用但受控；一句话改流程可审（SC-006/007）。

---

## Phase 8: User Story 6 - 运行可视化与审计（P2）

**Goal**: 作者/值班/审计三视图共享同一 trace；页面不再使用演示数据。

**Independent Test**: 跑一次 Playbook，三视图定位同一 `node_id`；Claim 可点到帧/测量/原话；未看区间可见。

### Tests for User Story 6 ⚠️

- [ ] T050 [P] [US6] `tests/contract/test_playbook_api.py`：读接口双语、租户隔离、trace 字段、错误码（与 T065 共用同一文件，按测试类分段）

### Implementation for User Story 6

- [x] T066 [US6] `src/panoptes/platform/playbooks_api.py`：`GET /api/playbooks`、`GET /api/playbooks/packs`、`GET /api/playbooks/node-types`
- [x] T067 [US6] `src/panoptes/platform/playbooks_api.py`：`GET /api/playbooks/{flow_id}`、`GET .../versions`、`GET .../versions/{version}`、`GET .../text?lang=zh|en`（含 ETag）
- [ ] T047 [US6] `web/flow.html` + `web/app/views/flow.js`：泛化为 Playbook 图 + 文本双视图 + SOP 五问面板（复用 023 的分层 SVG）
- [ ] T048 [US6] `web/app/views/playbook.js` + `web/app/playbook.css`：节点状态/成本/覆盖/降级/trace overlay
- [x] T070 [P] [US6] `web/app/views/playbook/api.js`：统一 fetch/嵌套错误信封/`Accept-Language`/超时/AbortController；探测失败显式「示例数据」；补入口链接（`web/app/shell.js` 或 `web/app/views/packs.js`）与 `web/tools/smoke.py` 的 `PAGES` + `pb` 前缀
- [ ] T071 [US6] `web/app/views/playbook/` 拆模块：`state.js` / `graph.js` / `panels.js` / `demo.js`；真实 IR → 画布/节点卡/检查器；按 `needs` 分层、≥6 层竖排、≤60 节点
- [x] T072 [US6] `web/app/views/playbook/`：真实版本列表与切换（live 指针）；只影响查看；运行中提示 pin
- [ ] T073 [US6] `web/app/views/playbook/`：只读 trace overlay——节点状态/成本/覆盖/降级；未看区间可见；Claim 跳证据帧（复用 `/api/media/*`、`/api/tasks/*/artifact/*`）
- [ ] T102 [P] [US6] `src/panoptes/cli.py`：`panoptes playbook list|show|validate|dry-run|run|publish|rollback`；`--json`；`validate` 不可发布时退出码非 0；与 HTTP 共用 service

**Checkpoint**: 处理逻辑「看得见」；页面脱离演示数据（SC-004）。

---

## Phase 9: User Story 7 - 版本、发布、回滚、影子（P3）

**Goal**: 版本不可变；发布门禁；回滚只影响新任务；影子只记差异；数据集评测可复跑。

**Independent Test**: 发布→运行→回滚→新任务走旧版本、运行中任务不变；影子差异可追溯到节点；无 GT 显式「未标注/未验证」。

### Tests for User Story 7 ⚠️

- [ ] T090 [P] [US7] `tests/integration/test_playbook_publish.py`：发布/回滚/影子/pin/审计/越权 403
- [ ] T085 [P] [US7] `tests/integration/test_playbook_eval.py`：可重跑、指标口径、无 GT 不显示通过、版本对比可追溯

### Implementation for User Story 7

- [ ] T086 [US7] `src/panoptes/agent/playbook/publish.py`：版本不可变、live 指针、成熟度门禁（无 GT 只能 draft/shadow）、reviewer 评审
- [ ] T087 [US7] `src/panoptes/platform/playbooks_api.py`：`POST .../versions/{version}/publish|rollback|shadow` + 权限 + 审计
- [ ] T088 [US7] `src/panoptes/platform/playbooks_api.py` + `src/panoptes/agent/playbook/store.py`：任务提交 pin `(flow_id, version, semantic_hash)`，与既有任务提交共用 pin 逻辑
- [ ] T089 [US7] `src/panoptes/agent/playbook/execute.py`：影子执行与现管线并行、只记 diff、不影响输出；`shadow_cost` 单列
- [ ] T081 [US7] `src/panoptes/agent/playbook/eval.py`：数据集/样本读取、批量运行、指标、逐样本结果；无 GT 只算覆盖/成本/时延
- [ ] T082 [US7] `src/panoptes/platform/playbooks_api.py`：`GET /api/playbooks/datasets`、`POST .../evals`、`GET .../evals/{id}`、`GET .../evals/{id}/samples/{sid}`
- [ ] T083 [US7] `web/app/views/playbook/`：数据集抽屉 + 指标卡 + 逐样本表 + 样本→trace 下钻
- [ ] T084 [US7] `web/app/views/playbook/`：版本对比（同数据集/同阈值/同样本集）+ 逐样本 diff；`gt_status=missing` 显式「未标注/未验证」

**Checkpoint**: 可安全改阈值/节点；评测可复跑（SC-012）。

---

## Phase 10: Polish & Cross-Cutting Concerns

**Purpose**: 全量验证、文档收口、迁移/安全复查、流程图校验。

- [ ] T056 [P] `ruff check src/ tests/` 清零（配置见 `pyproject.toml`）
- [ ] T057 [P] `pytest tests/unit -q` 全绿（既有 `test_player_package` schema 漂移除外，需在结果中注明）
- [ ] T058 `pytest tests/integration tests/contract -q` 全绿
- [ ] T059 [P] `python web/tools/smoke.py` 通过（含 `web/playbook.html`；需先 `playwright install chromium`）
- [ ] T060 更新 `AGENTS.md` / `docs/architecture.md` / `specs/README.md`：030 状态、已实现/未实现、如何验证
- [ ] T094 [P] `docs/playbook/golden-2026-11.md` + `docs/playbook/synthesis-eval-2026-11.md` + `docs/playbook/eval-*.md`：真实数据与未验证声明
- [ ] T095 [P] 更新 `docs/playbook/README.md`：链接 plan/research/data-model/flows；记录 30 端点与 13 张图
- [ ] T096 `ruff check src tests` + `pytest tests/unit -q` + `pytest tests/integration tests/contract -q` + `python web/tools/smoke.py`
- [ ] T097 [P] 13 张流程图与 `design/flows.html` 校验：mmdc 全成功、SVG 含中文、离线可开；`design/flows.md` 记录验证命令与结果

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1）**：无依赖，可立即开始
- **Foundational（Phase 2）**：依赖 Setup；**阻塞所有用户故事**
- **US1/US2/US3（P1）**：Foundational 完成后可并行；US1 是 MVP
- **US4（P2）**：依赖 US3（编译/执行）与 US1（真实输出）
- **US5（P2）**：依赖 US2（lint）与 US3（校验/dry-run）
- **US6（P2）**：依赖 US1/US3（trace）与 US2/US3 的读接口
- **US7（P3）**：依赖 US3（Claim/pin）与 US6（版本视图）
- **Polish**：依赖所有目标故事完成

### User Story Dependencies

- **US1（P1）**：可独立验证——6 个包 golden diff
- **US2（P1）**：可独立验证——缺字段 IR 被拒
- **US3（P1）**：可独立验证——三面哈希一致 / 越级拒绝
- **US4（P2）**：依赖 US1/US3；验证 trace 可回放
- **US5（P2）**：依赖 US2/US3；验证编造节点 0 / 补丁可审
- **US6（P2）**：依赖 US1/US3；验证三视图同 `node_id`
- **US7（P3）**：依赖 US3/US6；验证发布→回滚→pin

### Within Each User Story

- 测试先写并失败 → 模型/服务 → 端点 → 前端 → 集成
- 同文件任务串行（`playbooks_api.py`、`execute.py`、`playbook.js`），不同文件可并行
- 故事完成并通过 Checkpoint 后再进入下一优先级

---

## Parallel Example: User Story 1

```bash
# 测试先行（应失败）
pytest tests/integration/test_playbook_golden.py -q

# 并行：6 份 YAML 与 adapter（不同文件）
# T018 traffic.yaml / T019 road_debris+wrong_way / T020 flow_stats+zone+rail
# T017 node_adapters.py
```

## Parallel Example: User Story 2 / US3

```bash
# US2 测试并行
pytest tests/unit/test_playbook_lint.py tests/contract/test_playbook_validate.py -q

# US3 编译/Claim 测试并行
pytest tests/unit/test_playbook_compile.py tests/integration/test_playbook_claim_ceiling.py -q
```

## Parallel Example: US5 harness

```bash
# 不同文件并行：patch.py / harness.py / 前端 composer.js
# T074 patch.py · T075 harness.py · T078 composer.js
# 同文件 playbooks_api.py（T076/T077/T098/T099/T100）必须串行
```

---

## Implementation Strategy

### MVP First（US1）

1. Phase 1 Setup
2. Phase 2 Foundational（**阻塞**）
3. Phase 3 US1：真实 `skill.*` handler + 6 段 golden
4. **STOP & VALIDATE**：SC-001 diff=0
5. 未过 T023/T024，不得宣称「6 个包已打开」

### Incremental Delivery

1. Setup + Foundational → 地基
2. US1 → MVP（6 包可执行）
3. US2 + US3 → 可校验、三物化
4. US4 → agent 受控
5. US5 → 造 workflow + harness
6. US6 → 可视化/审计
7. US7 → 发布/回滚/影子/评测
8. Polish → 全量验证与文档

### Parallel Team Strategy

1. 全员完成 Setup + Foundational
2. 之后：A=US1，B=US2，C=US3
3. P1 完成后：D=US4，E=US5，F=US6；US7 最后
4. 同一文件（`playbooks_api.py` / `execute.py`）按端点/函数分段，避免并发写冲突

---

## 附录 A：合并/废弃的重复任务

| 原 ID | 处置 | 合并到 |
|---|---|---|
| T049 | 与 T066/T067/T101 重复（读接口散落三处） | T066/T067/T101 |
| T051 | 与 T086 重复（版本/发布） | T086 |
| T052 | 与 T087/T076 重复（端点） | T087 |
| T053 | 与 T088 重复（pin） | T088 |
| T054 | 与 T089 重复（影子） | T089 |
| T055 | 与 T090 重复（发布测试） | T090 |
| T091–T093 | 与 T041–T043 重复（合成三模式） | T041–T043 |

> T050 保留，作为 US6 的读接口契约测试（与 T065 共用 `tests/contract/test_playbook_api.py`）。
> 合计合并 9 个重复任务（T049、T051–T055、T091–T093），总任务数 **97**。

---

## 总览

| 相位 | 任务数 | 可并行 |
|---|---|---|
| Setup | 6 | 6 |
| Foundational | 18 | 9 |
| US1（P1，MVP） | 8 | 4 |
| US2（P1） | 7 | 3 |
| US3（P1） | 7 | 2 |
| US4（P2） | 6 | 1 |
| US5（P2） | 16 | 2 |
| US6（P2） | 10 | 3 |
| US7（P3） | 10 | 2 |
| Polish | 9 | 6 |
| **合计** | **97** | **38** |
