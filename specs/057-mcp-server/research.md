# Phase 0 Research: 057 MCP 对外接口服务化

**Date**: 2026-11-24 | **Plan**: [plan.md](plan.md) | **Spec**: [spec.md](spec.md)
**方法**: research-mcp 只读审计（当前适配器/REST 面/鉴权/服务缝/SDK 全地图），静态检查未运行服务。⚠ = 需任务时核实项。

---

## R1 当前适配器与传输（US1 / FR-001–004）

**Decision**: 用已锁定官方 `mcp` SDK（1.30.0）起 **Streamable HTTP（远程）+ stdio（本地）** 服务端，支持协议协商/session id/GET 流；现有 stdlib JSON-RPC（[interfaces/mcp/server.py](../../src/panoptes/interfaces/mcp/server.py)）的工具治理逻辑（version/sha256/allowlist/expected_hash/schema/确认令牌）**迁移复用**，传输层换 SDK。

**Rationale**: 当前仅 stateless `POST /api/mcp`（[agent_api.py:3303-3328](../../src/panoptes/platform/agent_api.py#L3303)），`initialize` 写死 `protocolVersion "2024-11-05"`（server.py:22）不协商，无 session/stdio/SSE（grep interfaces/ 零命中）→ 官方 ClientSession 连不上。dispatch（server.py:207-274）已实现 initialize/tools/list/tools/call/resources/list/prompts/list，缺 resources/read/prompts/get/ping/completion/logging/progress/batch（catch-all -32601）。`mcp_enabled` 默认 False（config.py:296），禁用→503 -32000 capability_unavailable；`principal_of` 在门控前（:3305）→未鉴权先 401。allowlist `PANOPTES_MCP_TOOL_ALLOWLIST`（config.py:297-299）。

**Alternatives considered**: 纯 stdlib 升级传输（拒绝：官方客户端互通需 SDK 传输实现，自造 SSE/session 成本高且易不合规）；保留 stateless POST 仅补工具（拒绝：官方客户端仍连不上）。

## R2 独立挂载与冻结纪律（US1 / FR-002，宪法 X）

**Decision**: 新 **`mount_mcp_api`** 于 `platform/mcp_api.py`，从 `create_app`（app.py）调用，仿 `mount_investigations_api`（[app.py:3451](../../src/panoptes/platform/app.py#L3451)）/`mount_regions_api`（:3460）模式，接收 `principal_of/audit/lang_of/submit_task` kwargs（同 mount_agent_api 签名 agent_api.py:1171-1184）。**不编辑冻结 mount_agent_api**；旧 `/api/mcp` 保留 legacy（双轨）或迁移须显式 043 基线评审。

**Rationale**: mount_agent_api 在 043 架构基线 AST 指纹内（[architecture-baseline.json:930](../043-unified-investigation-session/contracts/architecture-baseline.json)）；056 plan 已立"不编辑 agent_api.py"纪律。regions_api.py:838-842 展示 router.routes 扁平化挂载先例。分发冻结仅 agent.core/intent_rules/loop.dispatch（033 baseline）——interfaces/ 与 platform/mcp_api.py 在外。

**Alternatives considered**: 在 mount_agent_api 内扩展（拒绝：触冻结符号需基线评审，违背零改动纪律）；替换旧路由（拒绝：未评审破坏既有契约）。

## R3 工具覆盖与单一事实源（US2 / FR-005–009，宪法 XII）

**Decision**: 补 `agent_chat`（包 [core.handle_turn](../../src/panoptes/agent/core.py#L3360)，同一 InvestigationSession 循环）、`investigate`（包 investigation.investigate，agent_api.py:3028-3041）、`upload_video`（包上传服务）、`get_task_progress`（包 progress）；既有 8 读工具延续；写工具延续 actions.propose/verify 确认令牌。新 `interfaces/mcp/tools.py`（修 011 T105 命名漂移——tasks 指 tools.py 但工具实际在 server.py）。

**Rationale**: 服务缝干净且已被复用：search_tools.search/search_payload（[search_tools.py:27,165](../../src/panoptes/agent/search_tools.py#L27)，REST 与 MCP search_videos 共享）、_submit_task_core（[app.py:1253-1258](../../src/panoptes/platform/app.py#L1253)，REST/chat/superpod/MCP 共享）、actions.propose/verify/mark_executed（[actions.py:3-4](../../src/panoptes/platform/actions.py)）。**MCP 当前无 chat 工具**=最大缺口（A2A 已直调 core.handle_turn，a2a/agent.py:127-132）。工具治理已在 server.py:36-96（version/sha256/allowlist/expected_hash -32004/jsonschema）。

**Alternatives considered**: MCP 独立实现业务逻辑（拒绝：违 XII 单一事实源、FR-076 对等）；第二执行循环（拒绝：违 X）。

## R4 鉴权/隔离/限流（US3 / FR-010–013）

**Decision**: 复用 API Key Bearer（pk_）路径——[app.py:377-407](../../src/panoptes/platform/app.py#L377)：is_api_key→find_api_key（sha256）→Principal(via=api_key, tenant+user)；双桶限流 key:{id}+tenant:{id}（principal_of:459-470）；审计每调用（:453-457）。Bearer 写无需 CSRF 头（:425-427 仅 cookie）→ MCP/A2A 已走此路。per-tool scope SHOULD（settings）；OAuth 2.1 后置（契约 agent-api.md:188 承诺未实现）。

**Rationale**: api_keys 带 tenant_id+user_id（db.py:56-57）→ principal 天然租户+用户收窄；吊销/缺失统一 401（:389-395）；rate_limit_per_min（migrations.py:110）。凭证不落日志（VIII）。

**Alternatives considered**: OAuth 2.1 v1（拒绝：工作量大，API Key 已够用，后置如实声明）；cookie 会话（拒绝：MCP 客户端非浏览器，Bearer 更适配）。

## R5 Resources/双语/对等（US4 / FR-014–017）

**Decision**: Resources 暴露视频元数据/报告/证据帧 URI + 短时 HMAC token（复用既有媒体 token，security.py:137-173）；resources/read 真实读取（租户隔离）；工具描述/错误/资源标签 zh/en 成对（i18n STRINGS + registerDict）；parity.py 对等矩阵扩 agent_chat/investigate/upload/progress 真实状态；capability_gap 接 029。

**Rationale**: 当前 resources/list 仅 pack URI（server.py:255-262），契约承诺视频/报告/证据帧（contracts/agent-api.md:193）未实现；工具描述全英文（server.py:53-85）违 IV；parity.py:43-49 仅 7 操作+confirm；get_capabilities 返回 live registry（server.py:172-178）但 029 capability_gap T062 仍开放。

**Alternatives considered**: 资源用预签名 URL（拒绝：既有媒体 token 口径一致，不引第二机制）；对等矩阵写文档（拒绝：FR-053 要求反映真实实现）。

## R6 异步/互通/红队/SDK（US5/US6 / FR-018–023）

**Decision**: 长任务异步复用 chat `Prefer: respond-async` 202 范式（agent_api.py:1226）或 MCP progress 通知；官方 mcp ClientSession 互通回归（tests/integration/test_mcp_interop.py）；红队扩 ≥20 类（tests/security/test_mcp_redteam.py 当前 5）；A2A card 与 MCP 对齐；CLI `panoptes mcp list-tools/call`（interfaces/cli/）。

**Rationale**: confirm_analysis/A2A message/send 同步可达数分钟无 progress；SDK 已锁定（[pyproject.toml:56-61](../../pyproject.toml#L56) interop extra：mcp>=1.2/a2a-sdk>=0.2.5；uv.lock mcp 1.30.0/fastmcp via a2a-sdk）但 src 零导入；011 validation:132 自认无官方互通；SC-021 ≥20 红队类（spec.md:397）当前 5；CLI mcp 命令仅"目标命令"（011 quickstart:167-171，CLI 无 mcp）。⚠ interop extra 在当前 venv 安装态未核实（任务时 uv sync --extra interop）。

**Alternatives considered**: 自造互通测试客户端（拒绝：官方 SDK 互通才有举证力）；红队维持 5 类（拒绝：不达 SC-021）。

---

## 未决项（任务时核实，不阻塞离线实现）

| # | 项 | 处置 |
|---|---|---|
| U1 | interop extra（mcp/a2a-sdk）当前 venv 安装态 | 任务时 uv sync --extra interop；缺则装（已锁定非新依赖） |
| U2 | 旧 /api/mcp 双轨 vs 迁移 | 默认保留 legacy 双轨；迁移须 043 基线显式评审 |
| U3 | 多副本 MCP session 共享 | Redis 共享或 sticky（与 056 US5 一致）；无 Redis 如实声明 |
| U4 | 真实外部 MCP 客户端联调 | 官方 SDK 可离线测；真实客户端缺环境 BLOCKED 诚实 |
| U5 | OAuth 2.1 | 后置，如实声明未实现（API Key v1） |