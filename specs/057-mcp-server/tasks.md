---
description: "Task list for 057 mcp-server implementation"
---

# Tasks: MCP 对外接口服务化（057-mcp-server）

**Input**: Design documents from `/specs/057-mcp-server/`
**Prerequisites**: [plan.md](plan.md)、[spec.md](spec.md)（6 US / 24 FR / 7 SC）、[research.md](research.md)（R1–R6 + U1–U5）、[data-model.md](data-model.md)（零新迁移）、[contracts/](contracts/)（mcp-tool schema + mcp-api + parity-matrix）、[quickstart.md](quickstart.md)
**Tests**: 包含——规格明确要求契约/互通/红队测试（SC-001–006）；沿仓库 pytest 分层与测试先行惯例。
**Organization**: 按用户故事分组，每故事可独立实现/测试/交付。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US6）；Setup/Foundational/Polish 无故事标签
- 每个任务含确切文件路径

## Path Conventions

单项目：`src/panoptes/`（后端，接口层 interfaces/）、`tests/`、`scripts/` 于仓库根。**宪法 X 纪律：不编辑冻结 mount_agent_api（platform/agent_api.py）与 agent 分发三模块（core/intent_rules/loop.dispatch）；新服务独立 mount_mcp_api。宪法 XII：MCP 工具薄包装既有服务缝，禁复制业务逻辑/第二执行循环。**

---

## Phase 1: Setup（共享基础设施）

**Purpose**: interop SDK 核实、工具双语键、架构守卫。

- [ ] T001 interop extra 核实/安装 + 服务缝盘点：uv sync --extra interop 确认 mcp 1.30.0/a2a-sdk 可用（U1，已锁定非新依赖）；盘点 core.handle_turn/search_tools/_submit_task_core/actions/investigation 复用缝 in pyproject.toml + uv.lock（核实）
- [ ] T002 [P] 工具描述/错误/资源标签双语键成对新增（STRINGS key:(zh,en) + 前端 registerDict）：agent_chat/investigate/upload_video/progress/确认/rug-pull/capability_unavailable/资源标签全集 in src/panoptes/i18n/strings.py + web/app/i18n.js
- [ ] T003 [P] 架构守卫单测：断言 mount_mcp_api 独立、不触碰冻结 mount_agent_api/分发三模块、MCP 工具薄包装无第二执行循环/复制逻辑、interfaces/ 在扫描权威外仍守约 in tests/unit/test_mcp_architecture_guard.py

---

## Phase 2: Foundational（阻塞前置）

**Purpose**: 官方 SDK 传输 + 独立挂载——所有 US 的前置。

**⚠️ CRITICAL**: 所有 US 须待本阶段完成。

- [ ] T004 [P] 传输契约测试（官方 mcp ClientSession）：initialize 协议协商/session id、Streamable-HTTP GET 流+POST、stdio、错误诚实 in tests/integration/test_mcp_interop.py（新文件）
- [ ] T005 官方 SDK 传输层：Streamable-HTTP（远程）+ stdio（本地），协议版本协商/session id（非写死 2024-11-05）；**多副本 session Redis 共享 store 实现（无 Redis 诚实声明单副本约束，与 056 US5 口径一致）** in src/panoptes/interfaces/mcp/transport.py（新文件；依赖 T001/T004）
- [ ] T006 独立 mount_mcp_api：仿 mount_investigations_api/regions_api 从 create_app 挂载，接收 principal_of/audit/lang_of/submit_task kwargs；**不编辑冻结 mount_agent_api** in src/panoptes/platform/mcp_api.py（新文件）+ src/panoptes/platform/app.py（create_app 调用，非冻结闭包；依赖 T005）

**Checkpoint**: 传输+独立挂载就绪——US1–US6 可开始。

---

## Phase 3: User Story 1 - MCP 传输与协议合规 + 独立挂载 (Priority: P1) 🎯 MVP

**Goal**: 官方 MCP 客户端经 Streamable-HTTP/stdio 完成 initialize→tools/list→tools/call→resources/read 全链路；协议方法补全；门控/allowlist 延续；旧路由 legacy 双轨；指纹/架构零改动。

**Independent Test**: 官方 ClientSession 全链路通过；禁用诚实 capability_unavailable；dispatch_fingerprint 不变 + count_growth=0（quickstart §1）。

### Tests for User Story 1

- [ ] T007 [P] [US1] 协议契约测试：resources/read/prompts/get/ping/协议协商/错误码（-32601/-32004/-32000）/门控/allowlist in tests/contract/test_mcp_tools.py（扩展）

### Implementation for User Story 1

- [ ] T008 [US1] 协议方法补全：resources/read/prompts/get/ping/协议协商；既有工具治理逻辑（version/sha256/allowlist/expected_hash/schema）保留语义零差异 in src/panoptes/interfaces/mcp/server.py（依赖 T005/T006/T007）
- [ ] T009 [US1] 门控/allowlist/legacy 双轨：mcp_enabled（默认 False）/PANOPTES_MCP_TOOL_ALLOWLIST；旧 /api/mcp 保留 legacy（不编辑冻结 mount_agent_api，迁移须基线评审） in src/panoptes/platform/mcp_api.py + src/panoptes/platform/config.py（依赖 T006）
- [ ] T010 [US1] 独立挂载集成验证：官方客户端经新 mount_mcp_api 全链路 + 分发指纹/架构门禁零改动证据 in tests/integration/test_mcp_interop.py（依赖 T008/T009）

**Checkpoint**: US1 独立可用——官方 MCP 客户端可正常连接调用（MVP）。

---

## Phase 4: User Story 2 - 工具覆盖与单一事实源 (Priority: P1)

**Goal**: 补 agent_chat/investigate/upload_video/get_task_progress；既有 8 读 + 写工具延续；MCP 工具薄包装服务缝（单一事实源）；写操作确认令牌；工具治理迁移；Web/CLI/API/MCP 语义一致。

**Independent Test**: agent_chat 与 REST 同参数同权限语义一致；写工具 confirmation_required + 一次性令牌；expected_hash 不匹配 -32004（quickstart §2）。

### Tests for User Story 2

- [ ] T011 [P] [US2] 工具契约测试：agent_chat/investigate/upload_video/progress/确认令牌原子/rug-pull/服务缝映射/对等语义 in tests/contract/test_mcp_tools.py

### Implementation for User Story 2

- [ ] T012 [US2] tools.py 工具声明 + 治理迁移：name/version/sha256/inputSchema/write/scope/双语描述/service_seam（修 011 T105 漂移）；allowlist/expected_hash/jsonschema 治理语义零差异 in src/panoptes/interfaces/mcp/tools.py（新文件；依赖 T002/T011）
- [ ] T013 [US2] agent_chat 工具：包 core.handle_turn 同一 InvestigationSession 循环（禁第二循环）；effort/模型档案/视频附件参数 in src/panoptes/interfaces/mcp/tools.py（依赖 T012）
- [ ] T014 [US2] investigate/upload_video/get_task_progress 工具：包 investigation.investigate/上传服务/progress（单一事实源） in src/panoptes/interfaces/mcp/tools.py（依赖 T012）
- [ ] T015 [US2] 写工具确认流：start_analysis→actions.propose→confirmation_required；confirm_analysis→actions.verify（一次性原子）→_submit_task_core in src/panoptes/interfaces/mcp/tools.py（依赖 T012）
- [ ] T016 [US2] 工具集成测试：MCP vs REST 语义一致 + 确认令牌原子（二次失败）+ rug-pull 拒绝 + 服务缝无复制逻辑 in tests/integration/test_mcp_tools_e2e.py（新文件；依赖 T013-T015）

**Checkpoint**: US2 交付——MCP 工具覆盖 agent 主入口，单一事实源对等。

---

## Phase 5: User Story 3 - 鉴权、租户隔离与限流 (Priority: P1)

**Goal**: API Key Bearer→tenant+user principal；每调用双收窄同形 404；双桶限流继承；审计每调用；凭证脱敏；per-tool scope SHOULD；OAuth 后置声明。

**Independent Test**: A 的 key 访问 B 资源同形 404；超桶 429；无效/吊销统一 401；日志无 key 明文（quickstart §3）。

### Tests for User Story 3

- [ ] T017 [P] [US3] 鉴权契约测试：跨租户/跨用户同形 404、双桶限流 429、无效/吊销统一 401、审计 mcp_call、凭证脱敏 in tests/contract/test_mcp_tools.py

### Implementation for User Story 3

- [ ] T018 [US3] 鉴权/隔离/限流接线：principal_of Bearer pk_→tenant+user；双桶 key:{id}+tenant:{id}；audit mcp_call 每调用；同形 404 in src/panoptes/platform/mcp_api.py（依赖 T006/T017）
- [ ] T019 [US3] per-tool scope + 凭证脱敏：settings mcp_tool_scopes（SHOULD）；API Key/确认令牌日志/响应无明文（宪法 VIII） in src/panoptes/platform/mcp_api.py + src/panoptes/platform/config.py（依赖 T018）

**Checkpoint**: US3 交付——对外接口安全底线（隔离/限流/审计/脱敏）。

---

## Phase 6: User Story 4 - Resources、双语与能力对等矩阵 (Priority: P2)

**Goal**: 视频/报告/证据帧 Resources + 短时 HMAC token；工具描述双语；对等矩阵反映真实状态；capability_gap 接 029。

**Independent Test**: resources/read 短时 token 取真实内容（租户隔离）；工具描述 missing=0；对等矩阵未实现标 unavailable（quickstart §4）。

### Tests for User Story 4

- [ ] T020 [P] [US4] Resources/对等/双语契约测试：resources/read 租户隔离/token 过期、对等矩阵真实状态断言、双语成对 in tests/contract/test_mcp_tools.py

### Implementation for User Story 4

- [ ] T021 [US4] Resources 暴露 + resources/read：panoptes://video/report/evidence URI + 短时 HMAC token（既有媒体 token 口径）；租户收窄同形 404 in src/panoptes/interfaces/mcp/server.py + tools.py（依赖 T008/T020）
- [ ] T022 [US4] 对等矩阵扩展：agent_chat/investigate/upload/progress 真实状态；未实现标 unavailable（FR-053，单测断言与真实注册一致） in src/panoptes/interfaces/parity.py（依赖 T013/T014）
- [ ] T023 [US4] capability_gap 接 029 + 双语校验：降级带 engine/原因；**029 T062 未实现时诚实标 unavailable（blocked-by 029 T062，不假装已接）**；工具描述/错误/资源标签 zh/en（check_i18n missing=0） in src/panoptes/interfaces/mcp/server.py + src/panoptes/i18n/strings.py（依赖 T002/T021）

**Checkpoint**: US4 交付——Resources/双语/对等矩阵真实可用。

---

## Phase 7: User Story 5 - 长任务异步、官方 SDK 互通与红队 (Priority: P2)

**Goal**: 长任务异步/progress；官方 ClientSession 互通回归；红队 ≥20 类（SC-021）；取消/失败留账。

**Independent Test**: 长 analysis 异步受理 progress 可查；官方互通全链路通过；红队 ≥20 类拦截（quickstart §5）。

### Tests for User Story 5

- [ ] T024 [P] [US5] 红队 ≥20 类：越权/跨租户/注入/rug-pull/确认绕过/限流/资源穿越/协议异常等（SC-021，当前 5 扩充） in tests/security/test_mcp_redteam.py（扩展）

### Implementation for User Story 5

- [ ] T025 [US5] 长任务异步/progress：respond-async 202 范式或 MCP progress 通知；取消/失败留账（041 Trace，宪法 XII） in src/panoptes/interfaces/mcp/tools.py + server.py（依赖 T013）
- [ ] T026 [US5] 官方 SDK 互通回归完善：initialize→tools/list→tools/call→resources/read 全链路 + 多副本 session（Redis/sticky，U3） in tests/integration/test_mcp_interop.py（依赖 T010）
- [ ] T027 [US5] 红队修复闭环：≥20 类拦截或诚实拒绝（治理/隔离/确认/限流加固） in src/panoptes/interfaces/mcp/server.py + src/panoptes/platform/mcp_api.py（依赖 T024）

**Checkpoint**: US5 交付——异步可用 + 官方互通举证 + 红队安全门。

---

## Phase 8: User Story 6 - A2A 对齐与 CLI (Priority: P3)

**Goal**: A2A card 与 MCP 对等一致；CLI panoptes mcp list-tools/call；OAuth 后置如实声明。

**Independent Test**: A2A card 能力与对等矩阵一致；CLI stdio 自检；OAuth 未实现声明（quickstart §6）。

- [ ] T028 [P] [US6] A2A card 对齐：能力声明与 MCP 对等矩阵一致；message/send→core.handle_turn；awaiting_confirmation→input-required 延续 in src/panoptes/interfaces/a2a/agent.py
- [ ] T029 [P] [US6] CLI mcp 子命令：panoptes mcp list-tools/call（stdio 本地自检） in src/panoptes/interfaces/cli/
- [ ] T030 [US6] OAuth 2.1 后置声明：契约/界面如实声明未实现（API Key v1 鉴权） in specs/057-mcp-server/contracts/mcp-api.md + docs/agentic-video-platform/deployment.md

---

## Phase 9: Polish & Cross-Cutting Concerns

- [ ] T031 [P] 全门禁跑：ruff check src tests / pytest tests/unit tests/contract tests/security -q / dispatch_fingerprint.py --check（dbc4c5f9 不变）/ check_session_architecture.py --check --tree WORKTREE（count_growth=0）/ check_i18n.py --check（missing=0）/ check-secrets.sh（0 新增） in scripts/
- [ ] T032 [P] 文档更新：AGENTS.md 057 真实状态节（部分实现→服务化、BLOCKED/provisional 纪律）+ docs/architecture.md MCP 接口数据流 + 011 validation 官方互通状态更新 in AGENTS.md + docs/architecture.md + specs/011-agentic-video-platform/validation.md
- [ ] T033 注册表状态更新：057 实现状态 + 变更日志（011 US7 谱系推进、零迁移） in specs/_registry/README.md
- [ ] T034 quickstart 全场景验证跑（§0–§7）+ validation.md 收口（逐 US 证据、U1–U5 核实/BLOCKED 诚实、对等矩阵真实状态、不宣称准确率） in specs/057-mcp-server/quickstart.md + specs/057-mcp-server/validation.md

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖立即开始（T001 SDK 核实；T002/T003 [P]）。
- **Foundational (Phase 2)**: 依赖 Setup（T005←T001/T004；T006←T005）。**阻塞所有 US**。
- **US1 (Phase 3, P1·MVP)**: 依赖 Foundational；T008←T005/T006/T007；T010←T008/T009。
- **US2 (Phase 4, P1)**: 依赖 Foundational + T002；T012←T002/T011；T013/T014/T015←T012（tools.py 同文件串行）；T016←T013-T015。
- **US3 (Phase 5, P1)**: 依赖 Foundational（T006）；T018←T006/T017；T019←T018。**与 US1/US2 并行**（mcp_api.py 面与 US1 T009 同文件协调）。
- **US4 (Phase 6, P2)**: 依赖 US1（T008）+ US2（T013/T014）；T021←T008；T022←T013/T014；T023←T002/T021。
- **US5 (Phase 7, P2)**: 依赖 US2（T013）+ US1（T010）；T025←T013；T026←T010；T027←T024。
- **US6 (Phase 8, P3)**: 依赖 US4（对等矩阵）；独立演进。
- **Polish (Phase 9)**: 依赖所有目标故事完成。

### User Story Dependencies（独立可测性）

```
Setup ─▶ Foundational ─┬─▶ US1 (P1·MVP) ─┬─▶ US4 (P2) ─▶ US6 (P3) ─┐
                       ├─▶ US2 (P1) ─────┼─▶ US5 (P2) ─────────────┼─▶ Polish
                       └─▶ US3 (P1) ─────┘                         ┘
```
- US1 独立（传输合规 MVP）；US2/US3 与 US1 并行（tools.py vs mcp_api.py，同文件面协调）；US4 需 US1+US2；US5 需 US2+US1；US6 需 US4。

### Within Each User Story

- 测试先写并 FAIL → 传输/挂载 → 工具声明 → 服务缝包装 → 端点 → 集成。
- **同文件串行**：tools.py（T012→T013→T014→T015→T025）；server.py（T008→T021→T023→T027）；mcp_api.py（T006→T009→T018→T019→T027）。

### Parallel Opportunities

- Setup T002/T003 [P]；Foundational T004 [P]。
- US1 T007 [P]；US2 T011 [P]；US3 T017 [P]；US4 T020 [P]；US5 T024 [P]；US6 T028/T029 [P]。
- 跨故事：US1/US2/US3 可并行（不同开发者，tools.py/server.py/mcp_api.py 同文件面按 §Within 协调）。

---

## Parallel Example: User Story 2

```bash
# 测试先行：
Task: "T011 工具契约 tests/contract/test_mcp_tools.py"
# 工具声明串行链：T012 tools.py 声明 → T013 agent_chat → T014 investigate/upload/progress → T015 确认流
# 集成：T016 MCP vs REST 语义一致
```

---

## Implementation Strategy

### MVP First（US1，P1）

1. Phase 1 Setup（T001 SDK 核实 + T002/T003）
2. Phase 2 Foundational（T004–T006 传输+独立挂载）
3. Phase 3 US1（协议合规）→ **STOP & VALIDATE**（quickstart §1，官方客户端全链路）
4. MVP 交付：官方 MCP 客户端可正常连接调用。

### Incremental Delivery

1. Setup + Foundational → 传输/挂载就绪
2. US1 → 官方客户端全链路 → 交付（MVP）
3. US2 → 工具覆盖 agent 主入口 → 交付（单一事实源对等）
4. US3 → 鉴权隔离限流 → 交付（安全底线）
5. US4 → Resources/双语/对等 → 交付
6. US5 → 异步/互通/红队 → 交付（SC-021 ≥20）
7. US6 → A2A/CLI → 演进
8. 每增量不破坏前序；不宣称未实现对等能力。

### Parallel Team Strategy

- 团队共同 Setup + Foundational。
- 开发者 A：US1（传输/协议，server.py）；开发者 B：US2（工具，tools.py）；开发者 C：US3（鉴权，mcp_api.py）。
- 同文件面协调；汇合 US4/US5 → Polish 全门禁。

---

## Notes

- [P] = 不同文件、无未完成依赖；同文件串行（tools.py/server.py/mcp_api.py 见 §Within）。
- [Story] 标签映射 spec.md US1–US6；**24 FR 全覆盖**（FR-001–004→US1+Foundational；005–009→US2；010–013→US3；014–017→US4；018–021→US5；022–023→US6；024→Setup T002+Polish T031+各任务双语）。
- **7 SC 映射**：SC-001→T010；SC-002→T016；SC-003→T017/T018；SC-004→T020/T022/T023；SC-005→T024/T026/T027；SC-006→T031；SC-007→T028/T029/T030。
- 每故事独立可完成/测试；测试先 FAIL 再实现；每任务或逻辑组后提交（scoped add，禁 -A）。
- **宪法红线**：零冻结符号编辑（不触碰 mount_agent_api/core/intent_rules/loop.dispatch）；MCP 工具薄包装单一事实源（禁第二循环/复制逻辑）；写操作确认令牌；租户隔离每调用；双语同批；凭证不落日志；不宣称未实现对等能力。
- **核实/BLOCKED**：U1 interop 安装态任务时核实；U4 真实外部客户端联调缺环境 BLOCKED 诚实（官方 SDK 可离线测）；U5 OAuth 后置如实声明。
- 在任何 checkpoint 停下独立验证故事。