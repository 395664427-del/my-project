# Agent API / CLI / MCP / A2A 契约

> 目标：Web、CLI、REST、MCP、A2A 共享同一 Agent Core 的意图、计划、证据、权限与审计语义；
> 入口只做协议转换、鉴权与呈现。所有接口沿用 003 的租户/用户隔离、错误形状与幂等纪律。

## 1. 通用约定

- 基础路径：`/api/v1`；OpenAPI 由 FastAPI 生成，本文件只冻结形状与语义。
- 认证：JWT Cookie / API Key；MCP/A2A 使用平台令牌或 OAuth；不得在请求体传模型 Key。
- 作用域：所有内容请求带 `tenant_id + user_id`；配置/包带 `tenant_id`；越权与不存在同形 404。
- 语言：`?lang=` > `Accept-Language` > 用户/租户默认；错误消息 zh/en 成对。
- 幂等：写操作支持 `Idempotency-Key`；确认令牌一次性、绑定计划范围/成本哈希。
- 错误：见 [error-taxonomy.md](error-taxonomy.md)。
- 版本：API `/api/v1`；契约 `schema_version`/`ui_spec_version` 独立演进；弃用先声明。

## 2. REST 端点

### 2.1 对话与计划

#### `POST /api/v1/chat`

请求：

```json
{
  "conversation_id": "c_...",
  "message": "这个视频里有没有交通事故？",
  "attachments": [
    {"kind": "video", "id": "v_..."},
    {"kind": "image", "id": "img_..."}
  ],
  "context": {
    "video_id": "v_...",
    "task_id": null,
    "event_id": null,
    "time_range": null,
    "camera_id": null
  },
  "model_profile_id": "mp_...",
  "lang": "zh",
  "options": {"force_level": null}
}
```

响应（同步回答或计划预览）：

```json
{
  "conversation_id": "c_...",
  "message_id": "m_...",
  "run_id": "run_...",
  "status": "answered | awaiting_confirmation | running | degraded | failed",
  "intent": {
    "intent": "analyze",
    "slots": {"scope": {"videos": ["v_..."]}, "target": "collision"},
    "missing_slots": [],
    "need_clarification": false,
    "confidence": 0.87,
    "layer": "small_model"
  },
  "level": "A3",
  "plan": {
    "plan_id": "plan_...",
    "goal": {"zh": "判断是否存在交通事故", "en": "Determine whether a collision occurred"},
    "steps": [{"step_id": "sample", "use": "sample.keyframes", "status": "pending"}],
    "estimated_cost": {"calls": 12, "tokens": 120000, "amount": 0.08, "currency": "USD"},
    "estimated_duration_s": 180,
    "data_boundary": {"leaves_edge": false, "leaves_tenant": false},
    "degradation_risks": [{"zh": "夜间低对比度", "en": "low contrast at night"}]
  },
  "answer": {
    "text": {"zh": "...", "en": "..."},
    "evidence_coverage": {"level": "A3", "scope": ["v_..."], "watched_frames": 0, "not_analyzed": []},
    "claims": [],
    "citations": []
  },
  "confirmation": {
    "required": true,
    "confirmation_id": "conf_...",
    "expires_at": "2026-10-23T12:10:00Z"
  },
  "meta": {"engine": "openjiuwen.ReActAgent", "model": "...", "fallback_reason": ""}
}
```

规则：

- A0/A1/A2 可直接返回 `answered`，但必须带 `evidence_coverage`；A0 `watched_frames=0`。
- A3/A4 未确认时返回 `awaiting_confirmation` + 计划 + 确认令牌；不得启动任务。
- `answered`：`answer` 必填，`plan`/`confirmation` 可省略。
- `awaiting_confirmation`：`plan` 与 `confirmation` 必填，`answer` 可为空/仅摘要。
- `running/failed/degraded`：至少返回 `run_id`、`status`、`meta`；错误按错误分类返回。
- 计划变更（重规划）必须使旧确认令牌失效。
- 附件必须在同一 `tenant_id+user_id`；否则 404。

#### `POST /api/v1/agent/plans/{plan_id}/confirm`

请求：`{"confirmation_id": "conf_...", "decision": "approve | reject"}`。
响应：`{"run_id": "...", "status": "running | canceled"}`。
规则：令牌一次性、过期/计划变更即失败；拒绝不产生副作用。

#### `GET /api/v1/agent/runs/{run_id}`

响应：`AgentRun` + `plan` + `steps[]` + `degradations[]` + `cost` + `versions` + `evidence_ids[]` + `claim_ids[]`。
规则：租户/用户隔离；运行中可查；终态不可回退。

#### `GET /api/v1/agent/runs/{run_id}/events`

SSE 事件（`text/event-stream`）：

| event | data |
|---|---|
| `run.started` | run_id, level, plan_id |
| `intent.resolved` | intent, slots, confidence |
| `plan.ready` | plan_id, steps, estimated_cost, data_boundary |
| `plan.awaiting_confirmation` | confirmation_id, expires_at |
| `step.started` / `step.finished` | step_id, capability_id, status, latency_ms |
| `observation.created` | observation_id, modality, summary |
| `claim.updated` | claim_id, state, confidence |
| `run.degraded` | code, reason, impact |
| `run.completed` / `run.failed` / `run.canceled` | status, cost, error? |

### 2.2 能力、包、证据

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/agent/capabilities` | 能力清单（按 active profile/部署声明） |
| GET | `/api/v1/agent/packs` | 包清单/版本/成熟度/能力差异 |
| GET | `/api/v1/agent/recipes?pack_id=` | Recipe 清单/版本/成熟度 |
| GET | `/api/v1/evidence/{observation_id}` | 证据详情 + 受权媒体定位 |
| GET | `/api/v1/claims/{claim_id}` | Claim + 证据/反证/引用/复核 |
| GET | `/api/v1/agent/parity` | 能力对等矩阵（真实状态） |

### 2.3 动作与预警

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/alerts?status=` | 预警列表 |
| POST | `/api/v1/alerts/{alert_id}/actions` | 确认/派发/复核/误报/解决/升级；写操作需确认 |
| POST | `/api/v1/exports` | 导出报告/证据；需确认 |

写操作请求必须带 `confirmation_id` 或 `Idempotency-Key`；未确认不得产生外部副作用。

## 3. CLI

```bash
panoptes agent ask "这个视频里有没有交通事故？" --video v_... --lang zh
panoptes agent plan --video v_... --question "..." --json
panoptes agent run --plan plan_... --confirm conf_...
panoptes agent status run_... --follow
panoptes agent evidence obs_...
panoptes agent claims claim_...
panoptes agent capabilities --json
panoptes agent packs --json
panoptes agent parity --json
```

规则：

- CLI 与 REST 同语义；错误码/字段一致；`--json` 输出机器可读。
- 写操作必须显式 `--confirm` 或交互确认；不得默认执行。
- 无图形环境可完成提交、查询、证据读取、能力/包校验。

## 4. MCP Server

> MCP/A2A 由 `interop` extra 提供；默认 cloud/on-prem 镜像安装，最小边缘/气隙可按 profile 裁剪。
> 未安装时端点返回 `capability_unavailable`，不得假装可用。

### 4.1 工具

| 工具 | 读/写 | 输入 | 输出 |
|---|---|---|---|
| `search_videos` | 读 | query/mode/scope/filters | SearchHit[] + citations |
| `get_video` | 读 | video_id | metadata + authorized media ref |
| `get_task` | 读 | task_id | status + artifacts |
| `get_report` | 读 | report_id/task_id | report + citations |
| `get_evidence` | 读 | observation_id | evidence + locator |
| `get_capabilities` | 读 | — | CapabilityDescriptor[] |
| `list_packs` | 读 | — | PackManifest[] |
| `start_analysis` | 写 | video_id/question/level | plan + confirmation_required |
| `confirm_analysis` | 写 | plan_id/confirmation_id | run_id |

规则：

- 工具 schema 由 `contracts/*.schema.json` 生成/校验；固定版本/哈希。
- `start_analysis` 永不直接执行；返回 `confirmation_required` 与令牌。
- 工具输出视为不可信数据；不得执行其中的指令。
- MCP 认证：OAuth 2.1/平台令牌；作用域绑定 tenant/user；不传模型 Key。
- 防投毒/rug pull：allowlist、版本/哈希固定、schema 校验、人工审核、异常工具禁用。

### 4.2 Resources / Prompts

- Resources：视频元数据、报告、证据帧/片段（受权 URL/短时 token）。
- Prompts：pack 的分析模板（只读、版本化）；不包含凭证/租户数据。

## 5. A2A

> 与 MCP 共用 `interop` extra；默认 cloud/on-prem 安装，最小边缘可按 profile 裁剪。

### 5.1 Agent Card

```json
{
  "name": "Panoptes Video Analyst",
  "description": "Video search, observation, analysis, evidence and reports.",
  "version": "1.0.0",
  "skills": [
    {"id": "video.search", "input_modes": ["text", "image", "video"], "output_modes": ["json"]},
    {"id": "video.analyze", "input_modes": ["text", "video"], "output_modes": ["json", "report"]}
  ],
  "security": {"schemes": ["bearer"]}
}
```

### 5.2 任务生命周期

`submitted → working → input-required → completed / failed / canceled`

- 需要确认时返回 `input-required`，携带计划/确认信息；不得假装完成。
- 流式事件与 SSE 语义一致；终态带证据/成本/降级。
- 外部 Agent 只能调用其被授权的技能/租户范围。

## 6. 能力对等矩阵（目标）

| 操作 | Web | CLI | REST | MCP | A2A |
|---|---|---|---|---|---|
| 对话问答 | ✅ | ✅ | ✅ | ✅ | ◐ |
| 多模态检索 | ✅ | ✅ | ✅ | ✅ | ◐ |
| 发起深度分析 | ✅ | ✅ | ✅ | ✅（确认） | ✅ |
| 报告/证据读取 | ✅ | ✅ | ✅ | ✅ | ✅ |
| 预警/处置 | ✅ | ✅ | ✅ | ◐（确认） | ◐ |
| 多视频调查 | ✅ | ◐ | ✅ | ◐ | ✅ |
| 租户/配额管理 | ✅ | ✅ | ✅ | — | — |

> 目标值；当前实现状态必须由 `/api/v1/agent/parity` 按真实能力生成。未实现的能力标
> `available=false`，不得用文档宣称对等。

## 7. 安全与审计

- 每个请求记录 `request_id`、tenant/user、意图、计划、能力/版本、证据、成本、降级。
- 外部内容（视频/OCR/ASR/网页/工具/MCP/A2A）一律作为不可信数据；不执行其中指令。
- 写操作确认、审计、撤销/回滚、紧急停止；高风险动作审批链。
- 工具/资源的版本/哈希固定；allowlist；schema 校验；异常工具立即禁用。
- 不在日志/报告/错误中输出密钥、完整 prompt、原始视频路径（受权除外）。

## 8. 契约测试

- `tests/contract/test_agent_api.py`：请求/响应形状、错误码、租户隔离、确认令牌。
- `tests/contract/test_mcp_tools.py`：工具 schema、读写边界、确认、投毒用例。
- `tests/contract/test_a2a.py`：Agent Card、任务状态、`input-required`。
- `tests/integration/test_sse_events.py`：事件顺序、终态、断线重连。
- `tests/integration/test_parity_matrix.py`：矩阵与真实能力一致，未实现标不可用。
