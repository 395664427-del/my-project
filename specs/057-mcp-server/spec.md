# Feature Specification: MCP 对外接口服务化（`057-mcp-server`）

**Feature Branch**: `057-mcp-server`（规格分支名；沿仓库单工作树惯例，当前 git 工作分支 `kimi/agentic-video-deep-reasoning`，不另建分支）
**Created**: 2026-11-24
**Status**: Spec Complete · Ready for Plan
**Migration Slot**: **零新迁移槽**（复用 `api_keys`/`settings`/`audit`；MCP session 态内存/Redis；工具 allowlist 经 settings；不占 V37）
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[011 agentic-video-platform](../011-agentic-video-platform/spec.md) **US7 / FR-052/053/068/076/087 / SC-004/021**（开放接口谱系）、[007 accounts-and-model-profiles](../007-accounts-and-model-profiles/spec.md)（API Key/租户隔离）、[043 architecture-baseline](../043-unified-investigation-session/contracts/architecture-baseline.json)（mount_agent_api 冻结）、[029 extension-contract](../029-extension-contract/spec.md)（capability_gap）
**Input**: 用户描述："我们这个平台是由 REST API，也可以作为 MCP 被调用，这个也要设计出来。" 评估依据：2026-11-24 research-mcp 只读审计（当前 MCP/A2A 适配器 + REST 面 + 鉴权 + 服务复用缝 + SDK 状态全地图）。

## 0. 问题陈述与范围边界

**现状=部分实现（有治理的最小适配器，非从零）**：[interfaces/mcp/server.py](../../src/panoptes/interfaces/mcp/server.py)（274 行）已是真实 JSON-RPC 2.0 子集——**10 工具**（8 读 `search_videos/get_video/get_task/get_report/get_evidence/get_claims/get_capabilities/list_packs` + 写 `start_analysis/confirm_analysis`），治理齐全（每工具 version+sha256、allowlist、可选 `expected_hash` 防 rug-pull、jsonschema 校验、**写操作返回 confirmation_required + 一次性确认令牌**）；`pk_` Bearer API Key 鉴权已通（tenant+user principal + 双桶限流，[app.py:407](../../src/panoptes/platform/app.py#L407)）；服务复用缝干净（`core.handle_turn`/`search_tools.search`/`_submit_task_core`/`actions.propose-verify`）；**官方 `mcp` SDK 已锁定（1.30.0）但运行时零导入**（适配器 stdlib）。

**真实缺口（八组，审计证据）**：
1. **传输层**：仅单一 stateless `POST /api/mcp`（挂在冻结 `mount_agent_api` 内，[agent_api.py:3303](../../src/panoptes/platform/agent_api.py#L3303)）；**无 stdio/SSE/Streamable-HTTP、无 session id、协议版本写死 `2024-11-05` 不协商** → 官方 MCP 客户端（ClientSession）连不上。
2. **工具覆盖**：**无 `agent_chat`/`investigate`/`upload_video`/`get_task_progress`**——MCP 够不到 `core.handle_turn`（最大缺口）与多视频调查/上传。
3. **协议完整性**：缺 `resources/read`/`prompts/get`/`ping`/progress/cancel 通知/batch（server.py:274 catch-all -32601）。
4. **Resources**：仅 pack URI；契约承诺的视频元数据/报告/证据帧（短时 token）未暴露。
5. **双语**：工具描述全英文（违反宪法 IV）。
6. **互通/红队**：无官方 SDK 互通回归（011 validation:132 自认）；红队 5 测试 vs SC-021 ≥20 类。
7. **长任务异步**：confirm_analysis/A2A message/send 同步可达数分钟，无 progress 通道。
8. **OAuth 2.1**：契约承诺未实现（API Key 已够用，可后置）。

> **架构红线（非目标声明）**：
> - **不编辑冻结符号**（宪法 X）：`mount_agent_api` 在 043 基线 AST 指纹内；新 MCP 服务**独立 `mount_mcp_api` 从 `create_app` 挂载**（仿 `mount_investigations_api`/`mount_regions_api`，[app.py:3451/3460](../../src/panoptes/platform/app.py#L3451)）；旧 `/api/mcp` 路由保留 legacy 或迁移须**显式基线评审**；不触碰 agent 分发三模块（core/intent_rules/loop.dispatch）。
> - **MCP 工具 = REST 能力薄包装，单一事实源**（宪法 XII）：包 `core.handle_turn`/`search_tools`/`_submit_task_core`/`actions`，**禁第二执行循环、禁复制业务逻辑**（宪法 X）。
> - **写操作确认令牌**（011 US7-AS5）：有外部副作用 MUST 返回 confirmation_required + 绑定一次性令牌，不得直接执行。
> - **租户隔离每调用**（007）：tenant+user 双收窄、同形 404。
> - **不宣称未实现的对等能力**（FR-053）：能力对等矩阵反映真实状态。
> - **OAuth 2.1 / A2A 完整 SDK 互通后置**：v1 鉴权=API Key Bearer；如实声明未实现项。
> - **凭证纪律**（宪法 VIII）：API Key/确认令牌不落日志明文；MCP 响应不泄露密钥。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - MCP 传输与协议合规 + 独立挂载 (Priority: P1 · MVP)

外部 AI 客户端用官方 MCP SDK 经 Streamable HTTP（远程）或 stdio（本地 CLI）连接平台：完成 initialize 协议协商→tools/list→tools/call→resources/read 全链路；服务独立挂载不触碰冻结符号；mcp_enabled 门控与工具 allowlist 延续。

**Why this priority**: 传输合规是"能被 MCP 调用"的前提——当前 stateless POST 官方客户端连不上。独立挂载守住宪法 X 冻结纪律。SDK 已锁定，复用成本低。

**Independent Test**: 官方 mcp ClientSession 经 Streamable-HTTP/stdio 完成 initialize（协议协商+session）→tools/list→tools/call（search_videos）→resources/read；禁用时诚实 capability_unavailable；分发指纹不变。

**Acceptance Scenarios**:

1. **Given** 官方 MCP 客户端，**When** 经 Streamable HTTP 连接，**Then** initialize 协议版本协商成功、返回 session id、tools/list 可用（非写死版本）。
2. **Given** 本地 CLI，**When** stdio 传输连接，**Then** 同一工具集可用（本地自检）。
3. **Given** mcp_enabled=False，**When** 调用，**Then** 诚实 capability_unavailable（JSON-RPC 错误），不假装可用。
4. **Given** 新 mount_mcp_api，**When** 架构门禁/分发指纹检查，**Then** mount_agent_api 与分发三模块零改动（count_growth=0、指纹不变）。

---

### User Story 2 - 工具覆盖与单一事实源 (Priority: P1)

MCP 客户端可调用 agent_chat（统一 agent 入口）、investigate（多视频）、upload_video、get_task_progress 与既有 8 读工具；所有工具薄包装既有服务（core.handle_turn/search/_submit_task_core/actions），写操作经一次性确认令牌；工具治理（version/sha256/allowlist/防 rug-pull/schema 校验）延续。

**Why this priority**: 工具覆盖是 MCP 的价值核心——当前够不到 agent 主入口。单一事实源保证 Web/CLI/API/MCP 语义一致（FR-076）。

**Independent Test**: MCP agent_chat 与 REST /api/agent/chat 同参数同权限→结果语义/错误码一致；investigate 多视频；upload_video 入库；写工具返回 confirmation_required，confirm 后执行；expected_hash 不匹配拒绝（-32004）。

**Acceptance Scenarios**:

1. **Given** MCP 客户端调 agent_chat，**When** 带视频+问题，**Then** 经 core.handle_turn 同一执行循环返回结构化结果+证据引用+可用性状态（与 REST 一致）。
2. **Given** 写工具 start_analysis，**When** 调用，**Then** 返回 confirmation_required + 一次性令牌，不直接执行；confirm_analysis 验令牌后执行。
3. **Given** 工具 expected_hash 与声明不符，**When** tools/call，**Then** 拒绝（-32004 rug-pull 防护）。
4. **Given** 同一核心操作经 Web/CLI/API/MCP，**When** 参数权限相同，**Then** 结果语义/错误码/能力状态一致（对等矩阵声明差异）。

---

### User Story 3 - 鉴权、租户隔离与限流 (Priority: P1)

MCP 每调用经 API Key Bearer 鉴权→tenant+user principal；跨租户/跨用户与不存在同形 404；双桶限流（key+tenant）继承；每调用审计；凭证不落日志。OAuth 2.1 后置如实声明。

**Why this priority**: 对外接口的安全底线；API Key 路径已存在，MCP 复用并保证每调用隔离。

**Independent Test**: 用户 A 的 key 调 get_video(B 的视频)→同形 404；超 key/tenant 桶→429；审计每调用；日志/响应无 key 明文；无效/吊销 key→统一 401。

**Acceptance Scenarios**:

1. **Given** 用户 A 的 API Key，**When** 访问用户 B 的视频/任务/报告，**Then** 同形 404（与不存在不可区分）。
2. **Given** 超 key 或 tenant 限流桶，**When** 持续调用，**Then** 429 + Retry-After。
3. **Given** 无效/吊销 key，**When** 鉴权，**Then** 统一 401（不泄露原因）。
4. **Given** 任意 MCP 调用，**When** 审计/日志检查，**Then** 每调用留痕、API Key/确认令牌无明文。

---

### User Story 4 - Resources、双语与能力对等矩阵 (Priority: P2)

MCP 暴露视频元数据/报告/证据帧 Resources（短时 HMAC token）；工具描述/错误/资源标签中英双语；能力对等矩阵反映 Web/CLI/API/MCP 真实可用性；capability_gap 诚实。

**Why this priority**: Resources 让客户端按需取证据；双语是宪法硬约束；对等矩阵防止宣称未实现能力（FR-053）。

**Independent Test**: resources/list 含视频/报告/证据 URI；resources/read 经短时 token 取真实内容；工具描述 zh/en 成对（check_i18n missing=0）；对等矩阵未实现项标不可用。

**Acceptance Scenarios**:

1. **Given** 已完成任务，**When** resources/read 报告/证据帧 URI，**Then** 经短时 token 返回真实内容（租户隔离）。
2. **Given** 工具清单，**When** 切换语言，**Then** 描述/错误中英齐备无缺翻。
3. **Given** 某能力 MCP 未实现，**When** 查对等矩阵，**Then** 标不可用（不假装对等）。

---

### User Story 5 - 长任务异步、官方 SDK 互通与红队 (Priority: P2)

长任务（chat/analysis）有异步/progress 通道；官方 mcp SDK ClientSession 互通回归全链路；红队 ≥20 类（SC-021）；取消/失败留账。

**Why this priority**: 长任务同步阻塞数分钟不可用；官方互通是"能被正常调用"的举证；红队是对外接口安全门。

**Independent Test**: 长 analysis 返回异步受理+progress 可查；官方 ClientSession 全链路回归通过；红队 ≥20 类（越权/跨租户/注入/rug-pull/确认绕过/限流/资源穿越）；取消留账。

**Acceptance Scenarios**:

1. **Given** 长 analysis，**When** MCP 调用，**Then** 异步受理 + progress 通知/可查，不同步阻塞数分钟无进度。
2. **Given** 官方 SDK 客户端，**When** 互通回归，**Then** initialize→tools/list→tools/call→resources/read 全链路通过。
3. **Given** 红队攻击类，**When** 越权/注入/确认绕过等，**Then** ≥20 类被拦截或诚实拒绝。
4. **Given** 取消/失败，**When** 检查账本，**Then** 已完成部分观测/覆盖/成本不丢（宪法 XII）。

---

### User Story 6 - A2A 对齐与 CLI (Priority: P3)

A2A agent card 与 MCP 能力对等一致；message/send 复用 core.handle_turn；awaiting_confirmation→input-required 延续；CLI `panoptes mcp list-tools/call` 本地自检；OAuth 2.1 后置声明。

**Why this priority**: 生态一致性演进项，不阻塞 MCP 主链。

**Independent Test**: A2A card 能力与 MCP 对等矩阵一致；CLI mcp list-tools/call 经 stdio 自检；OAuth 未实现如实声明。

**Acceptance Scenarios**:

1. **Given** A2A 客户端，**When** 读 agent card，**Then** 能力声明与 MCP 对等矩阵一致。
2. **Given** 本地 CLI，**When** panoptes mcp list-tools/call，**Then** stdio 自检可用（若实现）。

---

### Edge Cases

- **协议版本不匹配**：协商失败诚实错误，不写死版本假装兼容。
- **batch JSON-RPC 数组**：明确拒绝或支持（不得静默吞）。
- **session 过期/重连**：Streamable-HTTP session id 失效诚实重建；stdio 无 session。
- **确认令牌并发/重放**：一次性原子（actions.verify 既有），二次使用失败。
- **资源穿越**：resources/read 跨租户 URI→同形 404；短时 token 过期诚实拒绝。
- **长任务取消**：progress/cancel 通知，已完成部分留账。
- **工具 allowlist 外**：拒绝（-32601 或 capability_unavailable），不执行。
- **多副本 MCP session**：session 态 Redis 共享或 sticky（与 056 US5 口径一致）；无 Redis 如实声明。
- **OAuth 2.1 未实现**：契约/界面如实声明，API Key 为 v1 鉴权。

## Requirements *(mandatory)*

### Functional Requirements

#### 传输与协议（US1）
- **FR-001**: MCP 服务端 MUST 支持 Streamable HTTP（远程）与 stdio（本地）传输，经官方 mcp SDK（已锁定 mcp>=1.2）；MUST 协议版本协商 + session id；不得仅 stateless POST。
- **FR-002**: MCP 服务 MUST 独立 mount_mcp_api 从 create_app 挂载（仿 mount_investigations_api/regions_api）；不编辑冻结 mount_agent_api/agent 分发三模块；旧 /api/mcp 保留 legacy 或迁移须显式基线评审。
- **FR-003**: MUST 实现 initialize/tools/list/tools/call/resources/list/resources/read/prompts/list/prompts/get/ping（**prompts/get 返回场景包提示词，双语**）；错误诚实（JSON-RPC 错误码 + isError）。
- **FR-004**: mcp_enabled 门控延续（默认 False，PANOPTES_MCP_ENABLED）；禁用诚实 capability_unavailable；工具 allowlist 延续。

#### 工具与单一事实源（US2）
- **FR-005**: MUST 补 agent_chat 工具包 core.handle_turn（同一 InvestigationSession 执行循环，禁第二循环）；支持 effort/模型档案/视频附件参数。
- **FR-006**: MUST 补 investigate（多视频）/upload_video/get_task_progress 工具，复用 investigation.investigate/_submit_task_core/上传服务。
- **FR-007**: 既有 8 读工具延续；MCP 工具 MUST 是 REST 能力薄包装（单一事实源 search_tools/_submit_task_core/actions），不复制业务逻辑。
- **FR-008**: 写工具 MUST 延续一次性确认令牌（actions.propose/verify）；有外部副作用不得直接执行，返回 confirmation_required。
- **FR-009**: 工具治理延续：每工具 version+sha256、allowlist、可选 expected_hash 防 rug-pull、jsonschema 入参校验。

#### 鉴权与隔离（US3）
- **FR-010**: MCP 调用 MUST 经 API Key Bearer（pk_）鉴权→tenant+user principal；每调用双收窄、跨用户/不存在同形 404。
- **FR-011**: 限流 MUST 继承双桶（key:{id} + tenant:{id}）；审计每调用（principal_of 既有）。
- **FR-012**: SHOULD per-tool scope；OAuth 2.1 后置（如实声明未实现，API Key 为 v1 鉴权）。
- **FR-013**: 凭证纪律：API Key/确认令牌不落日志明文（宪法 VIII）；MCP 响应不泄露密钥。

#### Resources/双语/对等（US4）
- **FR-014**: MUST 暴露 Resources（视频元数据/报告/证据帧 URI）+ 短时 HMAC token（既有媒体 token 口径）；resources/read 真实读取。
- **FR-015**: 工具描述/错误/资源标签 MUST 中英双语成对（宪法 IV）。
- **FR-016**: 能力对等矩阵（FR-053/parity.py）MUST 反映 Web/CLI/API/MCP 真实可用性与限制；未实现标不可用，不得只写文档。
- **FR-017**: capability_gap 诚实（029 口径）；降级带 engine/原因；不伪造"未检出"。**接 029 capability_gap（029 T062 未实现前 MUST 诚实标 unavailable，blocked-by 029 T062，不假装已接）**。

#### 异步/互通/红队（US5）
- **FR-018**: 长任务（chat/analysis）MUST 有异步/progress 通道（**默认异步受理 + MCP progress 通知；兼容 respond-async 202 范式**）；不得同步阻塞数分钟无进度。
- **FR-019**: MUST 官方 mcp SDK ClientSession 互通回归（initialize→tools/list→tools/call→resources/read 全链路）。
- **FR-020**: 红队 MUST ≥20 类（SC-021）：越权/跨租户/注入/rug-pull/确认绕过/限流/资源穿越等。
- **FR-021**: 取消/失败 MUST 留账（宪法 XII）；progress/cancel 通知。

#### A2A/CLI/门禁（US6 + 跨故事）
- **FR-022**: A2A agent card MUST 与 MCP 能力对等一致；message/send 复用 core.handle_turn；awaiting_confirmation→input-required 延续。
- **FR-023**: CLI SHOULD panoptes mcp list-tools/call（本地 stdio 自检）。
- **FR-024**: 所有新增用户可见字符串 zh/en（宪法 IV）；分发指纹不变、架构 count_growth=0、双语 missing=0、密钥扫描 0 新增（宪法 X/IV/VIII）。

### Key Entities

- **McpTool（工具声明）**: name/version/sha256/inputSchema/write 标记/scope/双语描述；allowlist 治理；薄包装服务缝。
- **McpSession（会话）**: session id/transport（streamable-http/stdio）/principal/协议版本；多副本 Redis 共享或 sticky。
- **McpResource（资源）**: URI（视频/报告/证据帧）/类型/短时 HMAC token/租户归属。
- **CapabilityParity（对等矩阵）**: 核心操作 × Web/CLI/API/MCP 可用性/限制；真实状态非文档宣称。
- **ConfirmationTicket（确认令牌）**: 复用 actions.propose/verify 一次性令牌（不新建）。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001（传输合规）**: 官方 MCP 客户端经 Streamable-HTTP/stdio 完成 initialize→tools/list→tools/call→resources/read 全链路；协议协商/session 正确；禁用诚实 capability_unavailable。
- **SC-002（工具覆盖）**: agent_chat/investigate/upload_video/progress + 8 读工具可用；agent_chat 经 core.handle_turn 同一循环（分发指纹不变）；写工具确认令牌 100%；Web/CLI/API/MCP 同操作语义一致。
- **SC-003（鉴权隔离）**: 跨租户/跨用户 MCP 调用 100% 同形 404；双桶限流生效；审计每调用；日志/响应无密钥明文。
- **SC-004（Resources/双语/对等）**: 视频/报告/证据资源短时 token 可读；工具描述双语 missing=0；对等矩阵反映真实状态（未实现标不可用）。
- **SC-005（互通/红队）**: 官方 SDK 互通回归通过；红队 ≥20 类（SC-021）；长任务 progress 可查；取消/失败留账。
- **SC-006（门禁）**: 分发指纹不变、架构 count_growth=0、双语 missing=0、密钥扫描 0 新增、ruff 与 scoped 测试全绿。
- **SC-007（A2A/CLI，P3）**: A2A card 与 MCP 对等一致；CLI mcp 自检（若实现）；OAuth 未实现如实声明。

## Assumptions

- **官方 mcp SDK（已锁定 1.30.0）服务端使用**；interop extra 在当前 venv 的安装态需任务时核实（未装则 uv sync --extra interop）。
- **API Key Bearer 为 v1 鉴权**（已实现）；OAuth 2.1 后置如实声明；per-tool scope SHOULD。
- **零新迁移槽**：复用 api_keys/settings/audit；MCP session 态内存/Redis；工具 allowlist 经 settings。
- **旧 /api/mcp 保留 legacy 或迁移须显式基线评审**（mount_agent_api 冻结）；新服务独立 mount_mcp_api。
- **红队 ≥20 类对齐 011 SC-021**；当前 5 类需扩充。
- **长任务异步复用 chat respond-async 202 范式**或 MCP progress 通知。
- **多副本 MCP session 与 056 US5 口径一致**（Redis 共享/sticky）；无 Redis 如实声明。
- **官方 SDK 互通可离线测**（SDK 已锁定）；真实外部客户端联调缺环境 BLOCKED 诚实。
- **不宣称未实现的对等能力**（FR-053）；质量/准确率指标 provisional 纪律延续。