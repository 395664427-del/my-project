# Contract: MCP 服务器 API（057）

**Spec**: FR-001–024 | **Research**: R1–R6 | **Data Model**: [data-model.md](../data-model.md)
谱系 011 US7/FR-052/053/076；宪法 X（独立挂载）/XII（单一事实源）/IV（双语）/VIII（凭证）。

## 1. 传输与挂载（FR-001/002）

- **Streamable HTTP**（远程）：官方 mcp SDK；`POST /mcp`（消息）+ `GET /mcp`（SSE 流）+ `Mcp-Session-Id`；协议版本协商（initialize 返回协商版本，非写死 2024-11-05）。
- **stdio**（本地 CLI）：官方 SDK stdio transport；无 session id。
- **独立 mount_mcp_api**（platform/mcp_api.py）从 create_app 挂载，接收 principal_of/audit/lang_of/submit_task kwargs；**不编辑冻结 mount_agent_api**；旧 `/api/mcp` 保留 legacy 双轨（迁移须 043 基线评审）。
- 门控：`mcp_enabled`（默认 False）；禁用→JSON-RPC -32000 capability_unavailable（鉴权先行）。

## 2. 协议方法（FR-003）

| 方法 | 行为 |
|---|---|
| initialize | 协议协商 + capabilities（tools/resources/prompts）+ session |
| notifications/initialized | 204 |
| tools/list | 工具清单（双语描述 + 治理哈希） |
| tools/call | allowlist + expected_hash 防 rug-pull + jsonschema 校验 + 服务缝调用；写→confirmation_required |
| resources/list | 视频/报告/证据帧/pack URI |
| resources/read | 短时 HMAC token 真实读取（租户收窄） |
| prompts/list / prompts/get | 场景包提示词（双语） |
| ping | 健康 |
| progress/cancel 通知 | 长任务进度/取消（FR-018/021） |

错误诚实：JSON-RPC 错误码（-32601 方法不存在/-32004 rug-pull/-32000 能力不可用）+ tools/call isError:true。

## 3. 工具集与服务缝（FR-005–009，单一事实源）

见 [data-model.md §2](../data-model.md) 映射表。新增 agent_chat（core.handle_turn）/investigate/upload_video/get_task_progress；既有 8 读 + start/confirm_analysis 延续。**写操作确认流**：
```
start_analysis → actions.propose → {confirmation_required, token}
confirm_analysis(token) → actions.verify（一次性原子）→ _submit_task_core → 执行
```

## 4. 鉴权/隔离/限流（FR-010–013）

- `Authorization: Bearer pk_…` → find_api_key（sha256）→ Principal(tenant+user, via=api_key)；无效/吊销统一 401。
- 每调用 tenant+user 双收窄、跨用户/不存在同形 404。
- 双桶限流 key:{id}（默认 60/min）+ tenant:{id}→429+Retry-After；审计 mcp_call 每调用（无密钥明文）。
- per-tool scope（SHOULD，settings）；OAuth 2.1 后置如实声明。

## 5. Resources（FR-014）

`panoptes://video/{id}` / `panoptes://report/{task_id}` / `panoptes://evidence/{frame_ref}`；resources/read 经短时 HMAC token（既有媒体 token）；租户隔离 + token 过期诚实拒绝。

## 6. 双语/对等/诚实（FR-015–017）

- 工具描述/错误/资源标签 zh/en 成对（check_i18n missing=0）。
- 能力对等矩阵（[parity-matrix.md](parity-matrix.md)）反映 Web/CLI/API/MCP 真实状态；未实现标不可用。
- capability_gap 接 029；降级带 engine/原因；不伪造"未检出"。

## 7. 异步/互通/红队（FR-018–021）

- 长任务：respond-async 202 范式或 MCP progress 通知；取消/失败留账（041 Trace）。
- 官方 mcp ClientSession 互通回归（tests/integration/test_mcp_interop.py）：initialize→tools/list→tools/call→resources/read 全链路。
- 红队 ≥20 类（SC-021，tests/security/test_mcp_redteam.py）：越权/跨租户/注入/rug-pull/确认绕过/限流/资源穿越/协议异常等。

## 8. A2A/CLI（FR-022/023）

- A2A agent card 与 MCP 对等一致；message/send→core.handle_turn；awaiting_confirmation→input-required。
- CLI `panoptes mcp list-tools/call`（stdio 自检）。