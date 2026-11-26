# 平台 API v1 契约（冻结候选）

**Feature**: 003-platform-backend | **Date**: 2026-10-20 | **状态**: frozen（契约测试 `tests/contract/` 已通过）

本文件是 **003 的对外稳定面**。它不重复 [api.md](api.md) 的全部端点（那份继续是 web/`/api` 的完整真值），只规定：

- `/api/v1` 与 `/api` 的关系与版本化纪律；
- v1 冻结的字段/形状与兼容规则；
- 本计划新增的幂等、进度、用量、媒体 token、健康端点；
- 错误码与弃用策略。

## 0. 基址与版本

| 项 | 值 |
|---|---|
| 稳定对外基址 | `/api/v1` |
| Web 内部基址 | `/api`（等价别名，现有前端不变） |
| 版本响应头 | `X-Panoptes-Api-Version: 1` |
| OpenAPI | `/api/openapi.json`、`/api/docs` |
| 时间 | ISO-8601 带时区；视频内时刻为秒（float） |
| 请求标识 | 响应头 `X-Request-Id`；错误体同值 |

`/api/v1/...` 与 `/api/...` 由同一处理器服务；除路径外行为逐字节一致。**新集成方只应使用 `/api/v1`。**

## 1. 兼容与冻结规则

v1 内允许：
- 新增**可选**字段；
- 新增枚举值（客户端必须容忍未知值）；
- 新增端点；
- 新增错误码（客户端必须按 `error.code` 分支，不得按 `message` 文本分支）。

v1 内禁止：
- 删除/重命名字段；
- 修改字段类型/单位/时区口径；
- 把可选字段改为必填；
- 改变状态机语义或错误 HTTP 状态（除安全修复）。

破坏性变更：
- 发布 `/api/v2`；v1 至少保留 6 个月；
- v1 响应带 `Deprecation: true`、`Sunset: <RFC 7231 date>`、`Link: </api/v2/...>; rel="successor-version"`；
- 迁移说明写入本目录。

## 2. 认证与隔离

- 用户：`Authorization: Bearer <jwt>` 或同源 Cookie `panoptes_session`（HttpOnly）。
- 集成方：`Authorization: Bearer pk_…`（API Key）；完整值仅签发时展示一次。
- 浏览器状态变更：必须带 `X-Panoptes-Client: web`（CSRF 简单防护）。
- 所有资源按 `tenant_id + user_id` 过滤；跨用户/跨租户一律 **404**，与不存在不可区分。
- API Key 请求同样受用户级隔离、租户配额、租户/Key 双桶限流约束。

## 3. 幂等提交（新增）

适用于 `POST /api/v1/tasks` 与对话创建任务的入口（`POST /api/v1/conversations/{id}/messages` 且带 `video_id`）。

**请求头**

```http
Idempotency-Key: <opaque string, 1..128 chars>
```

**语义**

| 场景 | HTTP | 响应头 | 行为 |
|---|---|---|---|
| 首次提交 | 202 | `Idempotency-Replayed: false` | 创建任务并返回 |
| 同 Key、同请求哈希 | 200 | `Idempotency-Replayed: true` | 返回原任务，不新建、不计费 |
| 同 Key、不同请求哈希 | 409 | — | `idempotency_conflict` |
| 无 Key、10 分钟内同指纹 | 200 | `X-Panoptes-Deduplicated: true` | 返回已有任务 |
| Key 超长/空串 | 400 | — | `idempotency_key_invalid` |

- Key 作用域：`(tenant_id, user_id, key)`；保留 24 h。
- 请求指纹：`sha256(canonical JSON of video_id, mode, concern, pack, strictness, lang, model_profile_id)`。
- 指纹去重只匹配 `queued/running/succeeded`；失败/取消的任务允许重新提交。
- 显式重跑使用 `POST /api/v1/tasks/{id}/rerun`，不受指纹拦截。

## 4. 紧凑进度（新增）

```http
GET /api/v1/tasks/{id}/progress
```

```json
{
  "task_id": "task_…",
  "status": "queued|running|succeeded|failed|canceled",
  "stage": "P2",
  "stages": {"P0": "done", "P1": "done", "P2": "running", "P3": "pending", "...": "..."},
  "stage_details": {"P0": {"state": "done", "duration_s": 1.2, "note": ""}, "...": {}},
  "events": [
    {"stage": "P1", "state": "done", "ts": 1760000000.0, "duration_s": 12.3,
     "note": "3 个窗口", "facts": {"windows": 3, "candidates": 1, "spikes": 7}},
    {"stage": "budget", "state": "decision", "ts": 1760000012.4,
     "note": "阶段前预算检查", "decision": {"phase": "checkpoint", "action": "degrade",
     "step": "reduce_fps"}, "facts": {"calls": 8, "call_budget": 10}}
  ],
  "usage": {"calls": 8, "cached": 1, "input_tokens": 12000, "output_tokens": 800,
            "source": "ledger"},
  "stage_usage": {"P1": {"calls": 6, "cached": 1, "input_tokens": 9000, "output_tokens": 600}},
  "percent": 42,
  "queue_position": 0,
  "updated_at": "2026-10-20T12:34:56+07:00",
  "note": "",
  "eta": null,
  "retry_after_s": 2
}
```

规则：
- `stages` 只含引擎已上报的阶段；未上报的不编造。
- `stage_details` / `events` / `usage` / `stage_usage` 是加法字段：`events` 原样保留引擎写入
  的阶段事实、`facts`（产出计数）与 `decision`（预算降档等），供「执行过程」时间线渲染；
  不包含提示词、密钥或用户原文。
- `usage` 在运行中从引擎逐笔台账实时汇总；读不到时退回任务计数器并标明 `source`。
- `percent` 由阶段完成度与窗口进度推导；无法推导时为 `null`。
- `eta` **恒为 null**：平台没有可信的剩余时间模型，不展示伪造 ETA。
- `queued/running` 响应带 `Retry-After: 2`；终态不带。
- 跨用户/跨租户 404。

## 5. 用量查询（新增）

```http
GET /api/v1/usage?from=<ISO8601>&to=<ISO8601>
```

```json
{
  "from": "2026-10-01T00:00:00+07:00",
  "to": "2026-10-20T23:59:59+07:00",
  "scope": {"tenant_id": "t_…", "user_id": "u_…"},
  "tasks": {"total": 12, "succeeded": 10, "failed": 1, "canceled": 1},
  "video_seconds": 640.5,
  "calls": {"total": 320, "cached": 40, "failed": 6},
  "tokens": {"input": 1200000, "output": 80000},
  "latency_s": {"avg": 3.2, "p95": 8.1},
  "quota": {"call_quota": 5000, "calls_used": 3200, "remaining": 1800},
  "generated_at": "2026-10-20T12:35:00+07:00",
  "lang": "zh"
}
```

- 默认范围：最近 7 天；最大 90 天；非法范围 400。
- 普通用户只能查自己；`platform_admin` 可带 `?tenant_id=` 查租户汇总。
- 数字以 `llm_calls` 逐笔台账为准；`tenants.calls_used` 为快速计数器，二者不一致时以台账为准并在 `notes` 说明。
- 无数据时返回 0 与 `null`（p95 无样本为 null），不编造。

## 6. 媒体访问与签名 token（新增）

对象桶不公开；媒体统一经平台授权。

### 6.1 会话访问（web）

```http
GET /api/media/{task_id}
GET /api/media/{task_id}/frames/{name}
GET /api/media/{task_id}/artifact/{name}   # video_annotated.mp4 / contact_sheet.jpg
```

支持单段 `Range`：200 / 206 / 416；`Accept-Ranges: bytes`；`Cache-Control: private, max-age=0, no-store`。未认证/跨用户/跨租户/任务已删一律 404。

### 6.2 短时 token（集成方/无 Cookie）

```http
POST /api/v1/tasks/{id}/media-token
{"kind": "original|annotated|contact_sheet|frame", "name": "f_0003_10s.jpg"}
```

```json
{
  "url": "/api/media/task_…/frames/f_0003_10s.jpg?token=…",
  "kind": "frame",
  "expires_at": "2026-10-20T12:45:00+07:00",
  "ttl_s": 600
}
```

规则：
- Token = HMAC-SHA256(`var/media.key`, `tenant_id|user_id|task_id|kind|name|exp`)；密钥独立于 `jwt.key`/`secret.key`。
- 默认 TTL 600 s，最大 3600 s；过期/篡改/跨租户 404 `media_token_invalid`（不区分原因）。
- `name` 仅允许白名单产物，拒绝路径分隔符、`..`、隐藏文件。
- token 只授予**单个对象、单个用途**；不能换取其他任务/其他产物。
- 删除任务/视频后，未过期 token 也立即失效（每次请求仍查归属与删除状态）。

## 7. 健康与就绪（新增）

```http
GET /api/health/live
GET /api/health/ready
```

`live`：进程存活，200：
```json
{"ok": true, "platform": true, "version": "0.1.0", "uptime_s": 123.4}
```

`ready`：DB、对象存储、worker 心跳均就绪才 200；否则 503：
```json
{
  "ok": false,
  "checks": {
    "db": {"ok": true},
    "storage": {"ok": false, "error": "storage_unavailable"},
    "worker": {"ok": false, "last_heartbeat_at": "2026-10-20T12:30:00+07:00", "stale": true}
  },
  "notes": ["worker heartbeat older than 30s"]
}
```

- `worker` 心跳超过 30 s 视为 stale；单进程开发模式（embedded worker）由 API 自己写心跳。
- ready 不返回任何凭证、桶名以外的内部路径或堆栈。
- 现有 `/api/health` 保留，字段向后兼容；新部署应使用 live/ready。

## 8. 错误码（v1 新增，双语）

统一形状（沿用 [api.md](api.md) §0）：

```json
{"error": {"code": "…", "message": "…（按 lang）", "request_id": "req_…", "lang": "zh"}}
```

| code | HTTP | 说明 |
|---|---|---|
| `idempotency_conflict` | 409 | 同 Key 不同请求 |
| `idempotency_key_invalid` | 400 | Key 为空/超长 |
| `rate_limited` | 429 | 租户/Key 桶超限；带 `Retry-After` |
| `quota_exceeded` | 429 | 租户调用额度耗尽；零模型调用 |
| `storage_unavailable` | 503 | 对象存储不可用 |
| `storage_object_missing` | 404 | DB 有记录但对象缺失（不泄露路径） |
| `media_token_invalid` | 404 | 过期/篡改/跨租户/用途不符 |
| `task_active` | 409 | 运行中/排队中任务不可删除 |
| `lease_expired` | 500 | 任务租约过期且超过重试上限（任务 `error` 字段同码） |
| `retention_expired` | 404 | 任务/产物已过保留期并清理 |
| `worker_unavailable` | 503 | 无可用 worker 心跳 |

所有新增 code 必须同批补齐 `messages.py` 的 zh/en；缺翻即回归。

## 9. 冻结形状清单

以下形状在 v1 内冻结；字段级 JSON Schema 落在 `tests/contract/`，由契约测试执行：

1. **Task 摘要/详情**：沿用 [api.md](api.md) §3，含 `platform.progress` 与 `platform.model`。
2. **Event**：沿用 [api.md](api.md) §9.2 的 `event` 卡；三元组/`suspected`/`reportable`/`disposition` 不得改名。
3. **Error**：§8 形状。
4. **Progress**：§4。
5. **Usage**：§5。
6. **MediaToken**：§6.2。
7. **Artifact 清单**：`report.md` / `report.html` / `report.zh.md` / `report.en.md` / `report.zh.html` / `report.en.html` / `events.json` / `player_package.json` / `video_annotated.mp4` / `contact_sheet.jpg` / `run_log.json`。双语言报告由 001 P6 同源渲染（不重跑分析）；`report.md/html` 仍等于请求语言版本。
8. **Health**：§7。

冻结不等于“永不扩展”：只允许 §1 的加法。

## 10. 与现有契约的关系

- [api.md](api.md) 仍是 web/`/api` 的完整端点真值（认证、视频、任务、Key、模型配置、会话、事件、场景包）。
- 本文件是它的**版本化外壳**：新增 v1 路径、幂等、进度、用量、媒体 token、健康；不改变既有字段。
- 007 契约（用户级隔离、模型档案、逐笔台账）继续优先于 003 的租户级旧措辞。

## 11. 明确不在 v1

- 客户自带模型 URL/Key、请求级临时凭证（008 的外部 API）。
- SSE / webhook 推送（M3 只轮询）。
- PDF 报告。
- API Key 的 scope/细粒度权限（M3 只区分用户/管理员）。
- 计费/结算/发票。
- 多 API 副本共享限流（需要 Redis；M3 单副本）。
