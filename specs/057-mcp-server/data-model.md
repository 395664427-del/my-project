# Data Model: 057 MCP 对外接口服务化（零新迁移）

**Date**: 2026-11-24 | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md)
**迁移**: **零新迁移槽**——复用 `api_keys`（鉴权）/`settings`（allowlist/scope）/`audit`（每调用审计）；MCP session 态内存/Redis；不占 V37。

## 1. 实体

| 实体 | 落位 | 性质 | 故事 |
|---|---|---|---|
| McpTool（工具声明） | interfaces/mcp/tools.py（代码态）+ settings allowlist | 声明式，version/sha256 治理 | US2 |
| McpSession（会话） | 内存/Redis（多副本） | 运行时态，非 DB | US1 |
| McpResource（资源） | 既有 videos/tasks/artifacts/evidence + 媒体 HMAC token | 复用既有表，URI 投影 | US4 |
| CapabilityParity（对等矩阵） | interfaces/parity.py（代码态） | 真实状态投影 | US4 |
| ConfirmationTicket（确认令牌） | 复用 actions.propose/verify（既有） | 不新建 | US2 |
| MCP 调用审计 | 既有 audit 表新 action `mcp_call` | 不建新表 | US3 |

## 2. McpTool 声明（contracts/mcp-tool.schema.json）

```
name / version / sha256（治理哈希）/ inputSchema（jsonschema）/ write（bool）
scope（read|write|admin）/ description{zh,en} / service_seam（映射的服务函数）
```
- 治理延续 server.py:36-96：allowlist（settings `mcp_tool_allowlist`）、可选 expected_hash 防 rug-pull（-32004）、jsonschema 入参校验。
- **工具→服务缝映射（单一事实源，宪法 XII）**：

| 工具 | 服务缝 | 写? |
|---|---|---|
| agent_chat | core.handle_turn（同一 InvestigationSession） | 否（观察）/计划确认走 actions |
| investigate | investigation.investigate | 否 |
| upload_video | 上传服务（app.py:753 同源） | 是（确认） |
| get_task_progress | progress（app.py:1523 同源） | 否 |
| search_videos | search_tools.search/search_payload | 否 |
| get_video/get_task/get_report/get_evidence/get_claims | repo.get_*/evidence_store（租户收窄） | 否 |
| get_capabilities/list_packs | capabilities registry/packs | 否 |
| start_analysis | actions.propose→_submit_task_core | 是（confirmation_required） |
| confirm_analysis | actions.verify→_submit_task_core | 是（一次性令牌） |

## 3. McpSession 状态机

```
initialize（协议协商）→ active（session id，tools/call/resources/read）→ closed
```
- Streamable-HTTP：session id（Mcp-Session-Id），GET 流 + POST 消息；协议版本协商（非写死）。
- stdio：无 session id，进程级。
- 多副本：session 态 Redis 共享或 sticky（与 056 US5 一致）；无 Redis 如实声明单副本约束。

## 4. McpResource URI

- `panoptes://video/{id}`（元数据）/ `panoptes://report/{task_id}` / `panoptes://evidence/{frame_ref}`
- resources/read 经短时 HMAC token（security.py:137-173 既有媒体 token 口径）；租户+用户收窄、同形 404；token 过期诚实拒绝。

## 5. settings 键 / audit action（无 DDL）

- settings：`mcp_tool_allowlist`（既有）、`mcp_tool_scopes`（新，per-tool scope SHOULD）、`mcp_enabled`（既有 env 引导）。
- audit：`mcp_call`（每调用，principal_of 既有审计扩展；tool/scope/result，**无密钥明文**）。

## 6. CapabilityParity 对等矩阵

核心操作 × {Web, CLI, API, MCP} 可用性/限制（parity.py 扩展）；**反映真实实现**（FR-053），未实现标不可用；agent_chat/investigate/upload/progress 加入矩阵。

## 7. 验收

- 零迁移：test_migrations_version_ledger 无新槽断言；复用表 schema 不变。
- 工具治理迁移语义零差异（红队回归保护：rug-pull/确认绕过/越权）。
- 对等矩阵真实状态单测（未实现项不得标可用）。