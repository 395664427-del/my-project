# Implementation Plan: MCP 对外接口服务化（`057-mcp-server`）

**Branch**: `057-mcp-server`（规格分支名；沿仓库单工作树惯例，当前 git 工作分支 `kimi/agentic-video-deep-reasoning`，不另建分支） | **Date**: 2026-11-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/057-mcp-server/spec.md`（6 US / 24 FR / 7 SC；推进 011 US7/FR-052/053/SC-021）

## Summary

把平台从"REST API + 最小 MCP JSON-RPC 子集"升级为"官方 MCP 客户端可正常调用的 MCP 服务器"，与 REST 能力对等。技术路线（全部复用既有服务缝，零第二执行循环）：

1. **传输与协议合规**（US1）：用已锁定官方 `mcp` SDK（1.30.0）起 Streamable-HTTP（远程）+ stdio（本地），协议协商/session id/resources-read/prompts-get/ping；现有工具治理（version/sha256/allowlist/expected_hash/schema/确认令牌）迁移复用（R1）。
2. **独立挂载**（US1，宪法 X）：新 `mount_mcp_api`（platform/mcp_api.py）从 create_app 挂载，仿 mount_investigations_api/regions_api；**不编辑冻结 mount_agent_api**，旧 /api/mcp 保留 legacy 双轨（R2）。
3. **工具覆盖与单一事实源**（US2，宪法 XII）：补 agent_chat（包 core.handle_turn 同一循环）/investigate/upload_video/get_task_progress；既有 8 读工具延续；写工具确认令牌；新 interfaces/mcp/tools.py（修 T105 漂移）；MCP 工具=REST 薄包装不复制逻辑（R3）。
4. **鉴权/隔离/限流**（US3）：复用 pk_ Bearer→tenant+user principal、双桶限流、每调用审计、同形 404；per-tool scope SHOULD；OAuth 2.1 后置如实声明（R4）。
5. **Resources/双语/对等**（US4）：视频/报告/证据帧 URI+短时 HMAC token；工具描述 zh/en 成对；parity 矩阵反映真实状态；capability_gap 接 029（R5）。
6. **异步/互通/红队**（US5）：长任务 respond-async/progress；官方 ClientSession 互通回归；红队 ≥20 类（SC-021）；取消失败留账（R6）。
7. **A2A 对齐/CLI**（US6，P3）：A2A card 与 MCP 对等；CLI panoptes mcp list-tools/call。

详细决策见 [research.md](research.md)（R1–R6 + U1–U5）；实体见 [data-model.md](data-model.md)（零新迁移）；契约见 [contracts/](contracts/)；验证见 [quickstart.md](quickstart.md)。

## Technical Context

**Language/Version**: Python 3.11+（引擎与后端）；前端零构建（工具描述双语经 i18n）

**Primary Dependencies**: FastAPI；**官方 mcp SDK（已锁定 mcp 1.30.0，interop extra，非新依赖）**；jsonschema（既有）；既有服务缝 core.handle_turn/search_tools/_submit_task_core/actions/investigation；a2a-sdk（已锁定，A2A 对齐）

**Storage**: **零新迁移槽**——复用 api_keys（鉴权）/settings（allowlist/per-tool scope）/audit（每调用审计）；MCP session 态内存/Redis（多副本共享或 sticky）；Resources 经既有媒体 HMAC token

**Testing**: pytest（tests/contract/test_mcp_tools.py 扩展、tests/security/test_mcp_redteam.py ≥20 类、tests/integration/test_mcp_interop.py 官方 ClientSession）；门禁 dispatch_fingerprint/check_session_architecture/check_i18n/check-secrets

**Target Platform**: Linux/macOS 服务器（远程 Streamable-HTTP）+ 本地 CLI（stdio）；Windows 经 WSL2（056 口径）；多副本 session 与 056 US5 一致

**Project Type**: web-service 接口层（src/panoptes/interfaces/mcp/ + platform/mcp_api.py）

**Performance Goals**: 长任务异步 progress（不同步阻塞数分钟）；限流继承双桶（key 60/min + tenant）；官方客户端全链路互通

**Constraints**: **不编辑冻结 mount_agent_api/agent 分发三模块**（宪法 X，独立 mount_mcp_api）；MCP 工具薄包装单一事实源（XII，禁第二循环/复制逻辑）；写操作确认令牌；租户隔离每调用同形 404；双语工具描述；凭证不落日志；不宣称未实现对等能力（FR-053）

**Scale/Scope**: ~14 工具（8 读 + agent_chat/investigate/upload_video/progress + start/confirm_analysis）；Resources 视频/报告/证据帧；红队 ≥20 类；6 US / 24 FR / 7 SC；预计新增/修改 ~6 模块 + 3 组测试 + CLI；零迁移

**Unknowns**: 无 NEEDS CLARIFICATION——接线点经 R1–R6 核实；U1–U5（interop 安装态/旧路由双轨/多副本 session/真实客户端联调/OAuth）任务时核实或 BLOCKED 诚实，不阻塞离线实现

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

依据 [Constitution v1.6.0](../../.specify/memory/constitution.md) 逐条评估：

| 原则 | 门禁要求 | 057 满足方式（FR/SC 证据） | 判定 |
|------|----------|---------------------------|------|
| I 证据链优先 | 结论附三元组 | agent_chat/get_evidence/get_claims 返回证据引用+可用性状态（FR-005/007）；Resources 证据帧短时 token（FR-014）；不产无证据结论 | PASS |
| II 免费信号先行 | L0 零 token 先于模型 | MCP 薄包装既有管线，L0 先行机制不变；MCP 层不引入模型调用 | PASS |
| III 测量/语义分层 | 判别式测量、通用语义 | 不新增模型路径/权重；MCP 包装既有分层管线 | PASS |
| IV 双语完备 | 可见字符串 zh/en 同批 | FR-015/024 工具描述/错误/资源标签成对；check_i18n missing=0（SC-004/006） | PASS |
| V 诚实降级 | 失败/未知留痕 | 禁用 capability_unavailable（FR-004）；capability_gap 接 029（FR-017）；对等矩阵未实现标不可用（FR-016）；错误 isError 诚实 | PASS |
| VI 对照组与回归纪律 | 回归举证 | 官方 SDK 互通回归（FR-019/SC-005）；红队 ≥20 类（FR-020/SC-021）；不宣称准确率 | PASS |
| VII 场景包边界 | 领域差异在包参数 | list_packs/Resources pack URI 延续；领域词汇留在包；MCP 层领域中立 | PASS |
| VIII 凭证纪律 | 密钥不落日志 | FR-013 API Key/确认令牌无明文；审计脱敏；密钥扫描 0（SC-003/006） | PASS |
| IX 不以阶段拒绝任务 | 统一入口 | agent_chat 包统一 core.handle_turn；effort 投影延续；MCP 不引入模式闸门 | PASS |
| X 唯一执行循环 | 循环零改动、新能力以工具进入 | **独立 mount_mcp_api 不编辑冻结 mount_agent_api/分发三模块**（FR-002）；agent_chat 包 core.handle_turn 同一循环（FR-005）；分发指纹不变（SC-006，--check 复核） | PASS |
| XI 记忆与时间线一等产物 | 指纹/接续 | MCP 包既有会话接续机制；Resources 证据指针带版本；不引入第二记忆 | PASS |
| XII 轨迹单一事实源 | 单一权威、取消失败留账 | **MCP 工具薄包装服务缝不复制逻辑**（FR-007）；取消/失败留账（FR-021）；041 Trace 唯一权威 | PASS |
| 附加·技术栈 | 不擅自替换栈 | Python/FastAPI/零构建不变；mcp SDK 已锁定 dep（非新栈）；接口层扩展 | PASS |
| 附加·性能成本 | 成本双记 | 长任务异步 progress（FR-018）；模型调用成本经既有账本（MCP 不复制）；限流继承 | PASS |
| 附加·评测契约 | 指标真实 | 对等矩阵真实状态（FR-016）；互通/红队真实跑；无同义反复指标 | PASS |
| Governance·注册表 | 编号先登记 | 057 已登记（2026-11-24）；**零新迁移槽**（复用 api_keys/settings/audit）；谱系 011 US7 | PASS |

**Gate 结论**: 全部 PASS，无违反项 → Complexity Tracking 为空。两处落地纪律（非违反）：
- **旧 /api/mcp 双轨**：默认保留 legacy（不编辑冻结 mount_agent_api）；如需迁移须 043 基线显式评审（reviewed_fingerprint_changes）。
- **工具治理迁移**：server.py 的 version/sha256/allowlist/expected_hash/确认令牌逻辑迁入 tools.py 时保持语义零差异（防 rug-pull/确认绕过红队覆盖）。

### Post-Design Constitution Re-check（Phase 1 设计完成后复评）

设计产物（research.md R1–R6 / data-model.md / contracts/ / quickstart.md）落定后复评，**16 项仍全 PASS**：
- **X 零改动可判定**：新 mount_mcp_api 在 platform/mcp_api.py（非冻结）；interfaces/mcp/* 在架构扫描权威外；agent_chat 包 core.handle_turn 不改循环；dispatch_fingerprint --check + check_session_architecture --check 为证据。
- **XII 单一事实源**：contracts/mcp-api.md 明确每工具→服务缝映射（search_tools/_submit_task_core/actions/core.handle_turn/investigation），禁复制逻辑。
- **VIII**：API Key/确认令牌脱敏； Resources 短时 token 不泄露密钥。
- **IV**：工具描述 STRINGS/registerDict 成对；check_i18n missing=0。
- **V/FR-053**：对等矩阵真实状态；禁用/缺口诚实。

**新增设计约束**：① 官方 SDK 传输与既有工具治理逻辑迁移须语义零差异（红队回归保护）；② 多副本 session Redis/sticky 与 056 US5 一致；③ OAuth 2.1 后置如实声明；④ interop extra 安装态任务时核实（U1）。

## Project Structure

### Documentation (this feature)

```text
specs/057-mcp-server/
├── spec.md              # 规格（6 US / 24 FR / 7 SC）
├── plan.md              # 本文件
├── research.md          # Phase 0：R1–R6 + U1–U5
├── data-model.md        # Phase 1：实体（零新迁移）
├── quickstart.md        # Phase 1：验证指引
├── contracts/           # Phase 1：工具清单 schema + MCP API 契约 + 对等矩阵
└── tasks.md             # Phase 2（$speckit-tasks 生成）
```

### Source Code (repository root)

```text
src/panoptes/
├── interfaces/
│   ├── mcp/
│   │   ├── server.py        # 修改：工具治理逻辑保留/迁移，传输层换官方 SDK
│   │   ├── tools.py         # 新增：工具声明（修 011 T105 漂移）+ agent_chat/investigate/upload_video/progress
│   │   └── transport.py     # 新增：Streamable-HTTP + stdio（官方 mcp SDK）
│   ├── parity.py            # 修改：对等矩阵扩 agent_chat/investigate/upload/progress 真实状态
│   ├── a2a/agent.py         # 修改：card 与 MCP 对等一致
│   └── cli/                 # 修改：panoptes mcp list-tools/call（stdio 自检）
├── platform/
│   ├── mcp_api.py           # 新增：mount_mcp_api（独立挂载，仿 mount_investigations_api）
│   ├── app.py               # 修改：create_app 调用 mount_mcp_api（非冻结闭包）
│   └── config.py            # 修改：mcp 传输/session 配置（复用 mcp_enabled/allowlist）
├── i18n/strings.py          # 修改：工具描述/错误/资源标签双语成对
web/app/i18n.js              # 修改：工具描述/对等矩阵展示双语键（T002）
tests/
├── contract/test_mcp_tools.py      # 扩展：新工具/确认/治理/对等
├── security/test_mcp_redteam.py    # 扩展：≥20 类（SC-021）
└── integration/test_mcp_interop.py # 新增：官方 ClientSession 全链路
```

**Structure Decision**: 沿仓库 interfaces/ 接口层布局（mcp/a2a/cli/parity 已在）。新 mount_mcp_api 独立于冻结 mount_agent_api（宪法 X）；工具声明集中 tools.py（修 T105 漂移）；传输 transport.py 用官方 SDK；MCP 工具薄包装既有服务缝（XII）；零新迁移（复用 api_keys/settings/audit）。

## Complexity Tracking

> 无宪法违反项，本表为空。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| （无） | — | — |