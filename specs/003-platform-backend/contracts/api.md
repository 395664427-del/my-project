# 平台 API 契约 v1（冻结）

**Feature**: 003-platform-backend　**状态**: 冻结（前后端并行开发以此为准）　**更新**: 2026-10-20

本文件是 003 后端与 005 前台之间的**唯一接口真值**。前台不读文件、不推导任务事实；后端不返回未定义形状。
与 `spec.md` 的对应关系：US1 上传→任务→产物（FR-013…FR-029）、US2 租户隔离（FR-002/004/005）、
US3 API Key（FR-009…012）、US4 双语与语言协商（FR-032…035）、US5 受权媒体（FR-036…039）、
US6 一键起栈（FR-044/045）。**模型配置**（本仓新增能力，见 §7）对应 FR-045/046 的运营面。

> **007 增量（以 007 契约为准）**：用户级内容隔离、游客一次性令牌、多模型档案/多模态门禁、逐笔 token 台账新增端点见
> [`../../007-accounts-and-model-profiles/contracts/api.md`](../../007-accounts-and-model-profiles/contracts/api.md)。
> 007 将 §2/§6 的"租户隔离"收紧为"用户隔离"（同租户成员也互不可见），并把 §7 的单份配置改为多档案。
>
> **v1 稳定面（2026-10-20 收口）**：`/api/...` 是 web 别名；对外集成使用等价的 `/api/v1/...`（同一处理器，
> 响应带 `X-Panoptes-Api-Version: 1`）。版本化、冻结字段、幂等、紧凑进度、用量、媒体 token、健康端点见
> [`api-v1.md`](api-v1.md)。本文件继续是 `/api` 的完整端点真值，**不因 v1 别名改变**。

## 0. 通用约定

- **基址**：所有端点在站点根 `/api/...` 下。后端同时把 `web/` 作为静态站点挂在 `/web/`，`/` 302 → `/web/index.html`。
- **认证**：`Authorization: Bearer <jwt>`，或浏览器同源 Cookie `panoptes_session`（HttpOnly, SameSite=Lax, Path=/）。
  浏览器发起的**状态变更请求**（POST/PUT/PATCH/DELETE）必须带 `X-Panoptes-Client: web`（简单 CSRF 防护）。
- **API Key 认证**：`Authorization: Bearer pk_<...>`，与用户令牌适用同一套用户级内容隔离、配额与限流（007 起隔离单元从租户收紧到用户）。
- **语言协商**：`?lang=` > `Accept-Language` > 用户默认语言 > 租户默认语言 > 平台默认（`zh`）。
  响应体固定回带 `lang`（实际所用语言）；请求了不支持的语种时回落并明示（诚实降级）。
- **错误结构**（FR-042）：
  ```json
  {"error": {"code": "model_not_configured", "message": "……（已按 lang 本地化）", "request_id": "req_…", "lang": "zh"}}
  ```
  HTTP 状态：400 校验失败 / 401 未认证 / 403 越权 / 404 不存在（**与越权不可区分**，FR-005）/ 409 冲突 / 413 过大 / 422 语义错误 / 429 限流 / 500 内部。
- **时间**：一律 ISO-8601 带时区（绝对时刻）；视频内时刻用秒（float）。
- **任务事实**：`status` / `stages` / `layers` 由**服务端**推导（`panoptes/platform/artifacts.py`），前台只显示。
- **请求标识**：每个响应带 `X-Request-Id`；错误体里同值（FR-043）。

## 1. 健康与登录态

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/health` | `{ok, platform:true, origin, version, tasks, capabilities:[], notes:[]}` |
| POST | `/api/auth/register` | `{username, password, display_name?, org?, invite_code?, lang?}` → 201 `{user, tenant, token, expires_at}` |
| POST | `/api/auth/login` | `{username, password}` → 200 `{user, tenant, token, expires_at}` |
| POST | `/api/auth/logout` | → `{ok:true}`（清 Cookie） |
| GET | `/api/auth/session` | → `{user, tenant, role, lang, capabilities:{admin, model_source, can_submit}}` |
| PATCH | `/api/auth/prefs` | `{lang}` → `{ok, lang}`（FR-033 用户默认语言） |

**注册语义**：不带 `invite_code` → 新建租户（注册人为该租户管理员 `tenant_admin`）；
带 `invite_code` → 加入该邀请码所属租户，角色 `member`。用户名全局唯一，长度 3–32，`[A-Za-z0-9_.-]`。
**角色**：`platform_admin`（跨租户运维，仅平台管理员）/ `tenant_admin` / `member`。

## 2. 视频资产（FR-013/014）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/videos` | `{videos:[{id, name, size_bytes, duration_s, fps, width, height, n_frames, created_at, task_count}]}` |
| POST | `/api/videos` | `multipart/form-data`：`file` 字段 → 201 `{video:{…同上…}, notes:[]}` |
| DELETE | `/api/videos/{id}` | → `{ok:true}`（同时失效其媒体地址，FR-039） |

时长/帧率/分辨率一律取 **ffprobe 实测**（不信容器时长）。不可解析 → 422 `video_unreadable`，
且**不登记为资产**（Edge Case「素材体检失败」）。单文件上限由 `PANOPTES_MAX_UPLOAD_MB` 控制（默认 512）。

## 3. 分析任务（FR-016…023）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/tasks` | `{video_id, concern?, pack?, strictness?, mode?, lang?}` → 202 `{task:{id, status, …}}`。**报告语言跟指令走**：`concern` 可判定为中/英文时以指令为准；无指令或无法判定才回退到 `lang`/界面语言。 |
| GET | `/api/tasks` | `{tasks:[摘要…], notes, generated_at}` —— **与预览数据面同形状** |
| GET | `/api/tasks/{id}` | 任务详情 —— **与预览数据面同形状**，另加 `platform:{…}` 块 |
| DELETE | `/api/tasks/{id}` | → `{ok, task_id, artifacts_removed, note_zh, note_en}`；删除历史记录与产物（见 §3.1） |
| POST | `/api/tasks/{id}/cancel` | → `{ok, status}`（排队中→已取消；运行中→请求中止，FR-019） |
| GET | `/api/tasks/{id}/artifact/{name}` | 产物下载：`report.md` / `report.html` / `events.json` / `player_package.json` / `video_annotated.mp4` / `contact_sheet.jpg` / `run_log.json` |
| GET | `/api/media/{task_id}` | 原始视频流（**支持 Range**，逐帧与跳时刻的硬前提） |
| GET | `/api/media/{task_id}/frames/{name}` | 证据帧 |

**`mode`**：`scan`（P0+L0，零 token、不需要模型凭证）/ `analyze`（全流程，需要模型凭证）。**未指定时**：模型已配置且通过多模态测试 → `analyze`；否则回落 `scan`（零 token）。显式请求 `analyze` 但模型不可用 → 422 `model_not_configured` / `model_not_verified`，不静默降级。
**`status`**：`queued` / `running` / `succeeded` / `failed` / `canceled`（生命周期，DB 真值）。

### 3.1 删除历史任务（FR-039）

- 仅任务所有者可删；跨租户/跨用户一律 404（与不存在不可区分）。
- `queued` / `running` → 409 `task_active`（`{task_status}`）：先取消，等终态后再删；禁止边跑边删。
- 删除后：`GET /api/tasks/{id}`、`/api/media/{id}`、`/api/tasks/{id}/artifact/*`、`/calls`、`/export/evidence`、`/rerun` 全部 404；列表不再返回该任务。
- 同步清理：进度 JSONL、任务运行目录（报告 / 证据帧 / 标注视频 / 台账）、`llm_calls`、`event_dispositions`、`report_appends`。
- **不删**原始视频（它属于资料库，可能被其它任务引用）与审计条目（追加式）；任务行保留 `deleted_at` 墓碑用于隔离/审计追溯。
- 对话轮次引用已删任务时，读取返回"任务记录已不存在"，不再展开管线/事件卡。
摘要里的 `status`（`completed|partial|l0_only|failed`）是**产物口径**，与之并列而非替代。

**详情额外块**（平台自有，预览数据面没有）：
```json
"platform": {
  "status": "running", "mode": "analyze", "created_at": "…", "started_at": "…", "ended_at": null,
  "error": "", "exit_code": null, "owner": "jamespang", "tenant": "…",
  "progress": {"stage": "P2", "stages": {"P0":"done","P1":"done","P2":"running"}, "note": "",
               "events": [{"stage": "P1", "state": "done", "ts": 1760000000.0,
                           "duration_s": 12.3, "facts": {"windows": 3, "candidates": 1}}],
               "stage_started": {"P1": 1759999980.0}, "stage_ended": {"P1": 1760000000.0}},
  "usage": {"calls": 8, "cached": 1, "input_tokens": 12000, "output_tokens": 800, "source": "ledger"},
  "stage_usage": {"P1": {"calls": 6, "cached": 1, "input_tokens": 9000, "output_tokens": 600}},
  "model": {"source": "user|system|local", "fast": "deepseek-v4.1-flash", "strong": "glm-5.3-flash", "label": "火山方舟"}
}
```
**失败语义**：任务失败必须带可读原因（FR-020），且**不得**伪装成"未检出事件"（宪法 V）。
进程重启后被中断的运行中任务 → `failed` + `error=restart_interrupted` 原因（FR-022）。

## 4. 租户隔离与配额

- 一切读写按认证主体的 `tenant_id` 过滤；跨租户访问返回 **404 `not_found`**（与不存在不可区分，FR-005/SC-001）。
- 配额：`tenant.call_quota`（0 = 不限）。耗尽时提交返回 429 `quota_exceeded`，**不产生任何模型调用**（FR-006/SC-007）。
- 限流：每租户/每 Key 的令牌桶；超限 429 `rate_limited` + `Retry-After` 头（FR-007）。

## 5. API Key（FR-009…012）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/keys` | `{keys:[{id, label, prefix, created_at, last_used_at, revoked_at, calls}]}` |
| POST | `/api/keys` | `{label?}` → 201 `{key:"pk_…", api_key:{id, label, prefix}}` —— **完整值仅此一次** |
| DELETE | `/api/keys/{id}` | → `{ok:true}`（吊销，立即失效） |

存储只保留 `sha256(key)` 与展示用 `prefix`（前 8 位）；吊销与使用均写审计。

## 6. 数据面（沿用预览形状，租户过滤）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/packs` | 场景包一览（与 `web/server.py` 同形状） |
| GET | `/api/observability` | 双速通道时延（同形状 + 权威 `channel`/`model` 字段） |

## 7. 模型配置（本次新增的核心运营面）

**设计目标**：管理员配一次系统默认，其他用户零配置可用；用户想用自己的模型时，填一屏即可。

### 7.1 服务商预设（`GET /api/model/presets`）

```json
{"presets": [{
   "id": "huoshan", "label_zh": "火山方舟（火山云）", "label_en": "Volcano Ark",
   "kind": "openai", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
   "needs_api_key": true,
   "models": [{"id": "deepseek-v4.1-flash", "label_zh": "DeepSeek V4.1 Flash（快）",
               "label_en": "DeepSeek V4.1 Flash (fast)", "vision": true, "tier": "fast"},
              {"id": "glm-5.3-flash", "label_zh": "GLM 5.3 Flash（强）",
               "label_en": "GLM 5.3 Flash (strong)", "vision": true, "tier": "strong"}],
   "notes_zh": "…", "notes_en": "…"}],
 "allow_user_config": true, "allow_system_models": true, "configured": false}
```

内置预设：`huoshan`（火山方舟，含 `deepseek-v4.1-flash` 快 / `glm-5.3-flash` 强）、
`huoshan-gateway`（本部署的火山云专属网关，base_url 为
`https://st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com/v1`）、
`kimi-code`（Kimi Code CLI 托管后端，`kimi-for-coding` 等）、`deepseek`、`zhipu`、
`dashscope`、`custom`（自定义 OpenAI 兼容，base_url 由用户填）。预设只提供**默认值**，均可覆盖。

### 7.2 有效配置（`GET /api/model/config`）

```json
{"source": "user|system|local|none",
 "effective": {"preset":"huoshan","label":"火山方舟（火山云）","base_url":"…","kind":"openai",
               "api_key_hint":"••••1234","models":["deepseek-v4.1-flash","glm-5.3-flash"],
               "fast_model":"deepseek-v4.1-flash","strong_model":"glm-5.3-flash","vision":true},
 "user": {…仅掩码…} | null, "system": {…仅掩码…} | null,
 "hints": ["…为什么落到这个来源…"]}
```

**解析优先级**（后端唯一实现，前台只显示 `source`）：
1. 用户自有配置（`source=user`）→ 2. 系统默认（`source=system`）→ 3. 本机 CLI 网关（`source=local`，仅当
`PANOPTES_ALLOW_LOCAL_GATEWAY=1`，即引擎现有的 `llm/credentials.py` 单点）→ 4. `none`（未配置，
提交 `mode=analyze` 的任务会被拒：422 `model_not_configured`，并给出跳转链接）。

### 7.3 写入与自测

| 方法 | 路径 | 说明 |
|---|---|---|
| PUT | `/api/model/config` | `{preset, base_url?, api_key?, kind?, models?, fast_model, strong_model}`；`api_key` 省略 = 沿用已存值 |
| DELETE | `/api/model/config` | 清空用户自有配置（回落系统默认） |
| POST | `/api/model/test` | `{preset?, base_url?, api_key?, model}` → `{ok, latency_ms, model, reply, error_code?, error?}`（真实 1 次极小调用） |
| GET | `/api/model/available` | `?preset=&base_url=&api_key=` → `{ok, models:[…], supported, note}`（尽力拉 `/models`，不支持则明示） |

### 7.4 管理员（`role=platform_admin`）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/admin/model` | `{system:{…掩码…}, local:{available, base_url, source, note}, allow_user_config, allow_system_models}` |
| PUT | `/api/admin/model` | 写系统默认（形状同 PUT `/api/model/config`） |
| POST | `/api/admin/model/import-local` | 读本机 Kimi Code CLI 网关（经 `llm/credentials.py` 单点）并加密入库 → `{ok, config:{…掩码…}}` |
| POST | `/api/admin/model/test` | 同 `/api/model/test`，作用于系统配置 |
| GET | `/api/admin/users` | `{users:[{id, username, display_name, role, enabled, tenant_id, tenant_name, lang, created_at, model_source, task_count}]}` |
| POST | `/api/admin/users` | `{username, password, display_name?, role?, tenant_id?}` → 201 `{user}` |
| PATCH | `/api/admin/users/{id}` | `{enabled?, role?, password?, display_name?, lang?}` → `{user}` |
| GET | `/api/admin/tenants` | `{tenants:[{id, name, created_at, user_count, task_count, call_quota, calls_used}]}` |
| PATCH | `/api/admin/tenants/{id}` | `{name?, call_quota?, default_lang?}` |
| GET | `/api/admin/audit` | `?limit=&action=` → `{entries:[{ts, actor, tenant, action, target, result, detail, request_id}]}` |
| GET/PATCH | `/api/admin/settings` | `{allow_user_config, allow_system_models, allow_local_gateway, default_lang, max_upload_mb, task_concurrency}` |

### 7.5 凭证纪律（宪法 Principle VIII 的显式边界）

- 平台网关凭证**只经环境变量注入**（`PANOPTES_GATEWAY_BASE_URL/API_KEY`），不落库、不进镜像、不进日志。
- 用户/系统自配的 API Key 需要跨重启保留，故**加密入库**：Fernet（密钥文件 `var/secret.key`，权限 0600，`.gitignore` 覆盖）。
  这类密钥**永不出现在任何响应/日志/产物**中；读接口只回掩码（`••••` + 后 4 位）；错误信息经 `redact()` 脱敏。
  这是对 FR-045 的有界扩展，已在 `docs/` 与 spec 澄清项中登记。
- 任务执行时凭证以**环境变量传给引擎子进程**，子进程结束即消失；产物目录里不写任何凭证。

### 7.6 凭证保全（多用户的硬要求：加密保存 + 不丢失 + 说得清）

**每个用户的配置各自加密保存**，接口与页面都用同一组字段把这件事说清楚：

```json
"vault": {
  "encrypted": true, "scheme": "Fernet(AES-128-CBC+HMAC)", "scope": "per-user",
  "key_file": "var/secret.key", "key_fingerprint": "ae5a55bd",
  "saved_at": "2026-10-20T04:11:02+07:00", "saved_by": "jamespang", "owner": "jamespang",
  "readable": true,                 // false = 已存密钥无法解密（要重填）
  "readable_reason": "",            // "" | key_file_missing | key_file_changed（给用户看的原因，别猜）
  "restore_supported": true,
  "history": [{"id":"mch_ab12","saved_at":"...","label":"火山方舟（火山云）",
               "fast_model":"…","strong_model":"…","has_key":true,"api_key_hint":"••••1234",
               "is_current":false, "models":[…]}]
}
```

- `saved_by` = **最后保存者**（管理员代改时就是管理员），`owner` = 配置属主，两者可能不同；
- `is_current` = 内容与当前生效配置一致（恢复旧版本后那一条仍在历史里且标记为当前，因为平台不删用户数据）。
```

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/model/config/restore` | `{history_id}` → 把某历史版本恢复为当前配置（密文原样回写，平台不解密、不新增明文） |
| POST | `/api/admin/vault/backup` | `{note?}` → 立刻做一次 `platform.db` + `secret.key` 的一致性快照 |
| GET | `/api/admin/model` | 另含 `vault`（见下） |

管理员侧的 `vault`（`vault.vault_status()`）：
```json
{"encrypted": true, "scheme": "Fernet(AES-128-CBC+HMAC)", "scope": "user",
 "key_file": "var/secret.key", "key_fingerprint": "ae5a55bd",
 "backups": [{"name":"20261019T211344Z","created_at":"…","files":["platform.db","secret.key"],
              "key_fingerprint":"ae5a55bd","key_included":true,"size_bytes":143404,"note":"…"}],
 "backup_count": 1,
 "unreadable": [{"scope":"user","is_system":false,"owner":"alice","label":"火山方舟","saved_at":"…"}],
 "unreadable_users": ["alice"],
 "history_count": 3, "history_keep": 10}
```

- `unreadable[].is_system` 为真时 `owner` 是**空串**：**接口不带任何语言的文案**，
  「（系统默认配置）」这类标签由前端按当前语言出（否则英文界面要么露中文、要么被迫做字符串匹配）。
- `history_keep` 是每作用域保留的历史版本上限，页面不必写死数字。
- 备份**不自动清理**（删备份不可逆，交给运维）；`key_included=false` 是危险态
  （只还原它会让已存密钥全部无法解密），界面必须红色警示。

**保护边界（必须与页面文案一致，不得夸大）**
- 加密保存防的是"数据库/备份被单独拿走就能直接使用密钥"；
- 它**不**防"能读到本机 `var/secret.key` 的人"——平台必须能解密它才能去调模型；
- **密钥分离**：会话签名用 `var/jwt.key`，凭证加密用 `var/secret.key`。两者分开，轮换凭证密钥不会把所有人踢下线；
- **备份必须成对**：`platform.db` + `secret.key` 一起还原；只还原库会让所有已存密钥无法解密（`doctor` 与备份 manifest 都会写明）；
- **误改可撤销**：每次实质变更会把上一版（密文）存进历史（每作用域保留 10 份），可一键恢复；
- 历史接口**不回密文**（只回掩码与元数据）；审计与日志同样不含密钥。

## 8. 前后端接线（`web/app/api.js`）

前台三个模式，同形状同渲染路径：

| 模式 | 触发 | 行为 |
|---|---|---|
| `api` | `/api/health` 返回 `platform:true` | 真实后端：登录态、上传、任务、模型配置全部可用 |
| `dev` | `/api/health` 返回 `ok:true`（预览数据面 `web/server.py`） | 只读预览，页面照常渲染，写操作提示不可用 |
| `demo` | 探测失败 | 静态样例（`web/demo/*.json`），页面上明确标注 |

`api.js` 新增导出（视图只用这些，不直接用 `fetch`）：`restoreModelConfig`、`adminBackupVault`、
`login/logout/register/session/updatePrefs`、`listVideos/uploadVideo/deleteVideo`、
`submitTask/cancelTask/getTaskMeta`、`listKeys/createKey/revokeKey`、
`getModelPresets/getModelConfig/saveModelConfig/clearModelConfig/testModel/listAvailableModels`、
`adminGetModel/adminSaveModel/adminImportLocal/adminTestModel`、
`adminListUsers/adminCreateUser/adminUpdateUser/adminListTenants/adminUpdateTenant/adminGetSettings/adminSaveSettings/adminAudit`、
以及既有的 `listTasks/getTask/listPacks/getObservability/mediaUrl/framesBase/banner/statusLabel`。

## 9. 对话式主控台与事件闭环（005 S2–S8）

> 本节是 005 原型落地时**新增**的后端契约。原则与 §0 一致：所有资源查询把 `tenant_id` 写进 SQL；
> 会话还额外按 `user_id` 收窄（个人工作台，同租户同事之间也不可见）；跨租户/跨用户一律 404。

### 9.1 会话与消息

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/conversations` | 当前用户的会话列表（`today/yesterday` 分组由前端做） |
| POST | `/api/conversations` | 新建会话；`{"title":"…"}` 可空 |
| GET | `/api/conversations/{id}` | 会话 + **已展开**的消息序列（含产出卡） |
| PATCH | `/api/conversations/{id}` | `{"title"?, "archived"?}` |
| DELETE | `/api/conversations/{id}` | → `{ok, conversation_id}`；删除会话及全部消息（任务保留在历史记录，不级联删除） |
| POST | `/api/conversations/{id}/messages` | 发一条用户消息；带 `video_id` 时**同时创建任务** |
| POST | `/api/conversations/{id}/messages/{mid}/answer` | 回答追问卡（处置 / 导出 / 上传引导） |
| GET | `/api/agent/status` | 运行时自检：`runtime`（openjiuwen.ReActAgent / unavailable）、`mode`、`sdk_version`、`roles`（角色→工具规格与实现状态）、`runs_by_role`（仅当前 tenant+user）、runs/ok/failed、最近失败；不返回密钥或用户数据 |

会话列表项：

```json
{"id":"c_…","title":"检查有没有追尾碰撞","created_at":"…","updated_at":"…",
 "task_id":"task_…","task_status":"running","preview":"…"}
```

发消息请求：

```json
{"text":"检查有没有追尾碰撞","video_id":"v_…（可空）",
 "mode":"scan|analyze","pack":"traffic","strictness":"normal",
 "model_profile_id":"mp_…（可空；带视频时用于分析，不带视频时用于自由对话）",
 "context":{"task_id":"task_…（可空）","event_id":"evt_…（可空）"}}
```

- `video_id` 非空：创建任务（与 `POST /api/tasks` 同一套校验：模型配置、配额、场景包；`mode` 缺省规则也一致），
  返回 `{"conversation":…, "messages":[用户消息, 展开的 assistant 消息…], "task_id":"…"}`；
  首条消息自动成为会话标题。
- `video_id` 为空：**不创建任务**。
  - **确定性动作不经过模型**：`context.task_id` + "导出/export" → `export` 卡；+ "复核/误报/review"
    → `ask` 卡（处置选项，带 `event_id`：上下文给了就用，只有一个事件时用那个）；问结果/总结/报告
    → 任务摘要 + 管线卡 + 候选事件表。
  - **自由提问/进度/事件/报告**交给 openjiuwen `ReActAgent`（`model_profile_id` 缺省 = 用户默认档案
    → 系统默认档案）：agent 自行调用平台只读工具（`get_task_status` / `get_task_events` /
    `get_task_report` / `list_my_videos` / `list_my_tasks` / `list_scenario_packs`），把工具观测交回
    模型后作答。`payload.chat = {engine, model, source, input_tokens, output_tokens, latency_ms,
    tool_trace, fallback_reason}`；`engine = "openjiuwen.ReActAgent"` 时 `tool_trace` 是真实的
    工具名/耗时/结果摘要，界面据此展示 Agent 轨迹。
  - 进度/结果类问题有**工具守卫**：agent 必须实际调用 `get_task_status` / `get_task_events`，
    否则回退确定性的管线卡/事件表（数字只来自任务产物）。
  - SDK 不可用/运行失败/超时 → 回退单次模型回答，`engine = "chat.completion"` 且
    `fallback_reason` 如实标注；没有可用模型 → `chat_no_model` 文案。都不会创建任务，也不会
    把回退冒充成 agent 成功。
  - 没有上下文且文本含分析意图（视频对象 + 动作，如"分析这段监控视频"）→ 回答后再附 `ask` 卡
    （上传视频 / 从资料库选择）；纯问候/闲聊不弹该卡。

`GET /api/conversations/{id}` 的 `messages` 是**读取时展开**的：

| `kind` | 说明 |
|---|---|
| `attachment` / `text` | 用户消息；`payload.attachments[]` 含视频名/时长/大小 |
| `turn-ack` | 一次分析回合的确认语 + `payload.cards[]` 中的 `pipeline` 卡 |
| `turn-result` | 完成/失败结果语 + `report` 卡（报告产物真实存在时，每个回合一张）+ `event` 卡（每事件一张）+ `table` 卡（候选事件对比） |
| `reply` | 无任务的回复：确定性动作（ask / export / 摘要）或模型自由回答（`payload.chat` 标注模型与用量） |

消息文本同时给出 `payload.i18n = {zh,en}`（读取时按请求语言生成 `text`，但界面切语言仍能取到另一版）。

### 9.2 产出卡形状（前端只渲染，不计算）

```json
// pipeline
{"type":"pipeline","task_id":"…","status":"queued|running|succeeded|failed|canceled",
 "stages":[{"key":"P0","state":"done","duration_s":0.9,"parallel":false,"note":""}, …7 项],
 "percent":42,"stage":"P3","queue_position":0,
 "cost":{"calls":12,"input_tokens":34000,"output_tokens":2100,"calls_budget":30},
 "model":{"source":"system","label":"系统默认"},"text_lang":"zh","href":"analysis.html?id=…",
 "report_ready":true,"report_langs":["zh","en"],"report_lang":"zh",
 "report_href":"report.html?id=…","workbench_href":"analysis.html?id=…"}

// report（分析完成后直接打开报告；扫描/运行中/报告缺失时不发）
{"type":"report","task_id":"…","mode":"analyze","report_langs":["zh","en"],"report_lang":"zh",
 "href":"report.html?id=…","workbench_href":"analysis.html?id=…",
 "export_href":"/api/tasks/…/export/evidence"}

// event
{"type":"event","task_id":"…","event_id":"evt_001","name_zh":"碰撞","name_en":"Collision",
 "severity":"high","label":"event","window":"00:03.10–00:05.40","confidence":0.9,
 "state":"suspected","text_lang":"zh","rationale":"模型原话…",
 "guidance_zh":"…","guidance_en":"…","limitations":["…"],
 "entities":[{"role":"目标1","desc":"白色轿车"}],
 "frames":["frames/f_0003_10s.jpg"],
 "measurement":{"method":"template_match","verdict":"collision","gap_px_end":12.5,"confidence":0.9},
 "evidence_complete":true,"suspected":true,"reportable":true,"non_reportable":false,
 "action":{"zh":"建议人工复核","en":"Human review recommended","done":false},
 "disposition":{"action":"review"},"href":"analysis.html?id=…&event=evt_001"}

// table
{"type":"table","task_id":"…","title_zh":"候选事件对比","title_en":"Candidate events",
 "columns":[{"key":"name","label_zh":"事件","label_en":"Event","align":"left","sort":"text"}, …],
 "rows":[{"event_id":"evt_001","name_zh":"碰撞","name_en":"Collision","window":"…",
          "severity":"high","confidence":0.9,"action_zh":"建议人工复核","action_en":"…",
          "href":"analysis.html?id=…"}],
 "sample":false,"text_lang":"zh"}

// ask
{"type":"ask","task_id":"…","event_id":"evt_001（处置类才有）",
 "question_zh":"要登记哪种处置结论？","question_en":"…",
 "options":[{"id":"review","label_zh":"建议人工复核","label_en":"…"}, …]}

// export
{"type":"export","task_id":"…","href":"/api/tasks/{id}/export/evidence"}
```

### 9.3 事件、处置、报告追加、证据导出

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/events` | 当前租户跨任务事件（最多 80 个任务）；每条带 `task_id/task_created_at/video_name/task_mode` 与处置状态 |
| POST | `/api/tasks/{task_id}/events/{event_id}/disposition` | `{"action":"review|false_positive|reviewed","note":"…"}`；写审计，不改原始分析 |
| POST | `/api/tasks/{task_id}/report/append` | `{"kind":"table","title":"…","payload":{columns,rows}}`；**幂等**（同内容重复并入返回已有记录） |
| GET | `/api/tasks/{task_id}/export/evidence` | `application/zip`：`player_package.json / report.md / events.json / run_log.json / video_annotated.mp4 / contact_sheet.jpg / frames/*`（不存在的产物不打包） |
| POST | `/api/tasks/{task_id}/rerun` | 按原视频/场景包/模式重新提交；返回 202 + 新任务 |

`GET /api/tasks/{id}` 的详情新增两个平台字段（引擎产物里没有）：

```json
{"dispositions":[{"event_id":"evt_001","action":"review","note":"…","actor":"jamespang","updated_at":"…"}],
 "report_additions":[{"id":"ra_…","kind":"table","title":"候选事件对比","payload":{…},"created_by":"…"}]}
```

### 9.4 场景包启停（租户级）

`GET /api/packs` 每个包新增：

```json
{"event_types":[{"id":"collision","name_zh":"碰撞","name_en":"Collision",
                 "severity":"high","guidance_zh":"…","guidance_en":"…","enabled":true}, …],
 "enabled_types":["collision","near_miss"],"has_override":true,
 "override_meta":{"updated_at":"…","updated_by":"jamespang"},
 "params":[{"key":"focus_fps","value":13,"unit":"","editable":false,"source":"engine threshold"}, …]}
```

响应级：`{"packs":[…],"can_write":true,"audit":[{"ts":"…","actor":"…","detail":"enabled_types=…"}],"notes":[…]}`。

| 方法 | 路径 | 说明 |
|---|---|---|
| PATCH | `/api/packs/{pack}` | `{"enabled_types":["collision", …]}`；仅 `tenant_admin` / `platform_admin` |

校验：空列表、未知事件类型一律 400（**不静默忽略**——用户会以为已经关掉）。
生效方式：任务执行器把租户配置写成 `pack_overrides.json`，经 `panoptes.cli --pack-overrides` 注入；
引擎 `scenario.loader.apply_overrides()` 返回**新对象**（不改引擎常量，同进程可服务多个租户）。
启停只影响**新提交**任务；进行中的任务保持提交时的配置。

### 9.5 语言协商（FR-048 修正）

`?lang=` > 用户设置 > 租户默认 > `Accept-Language` > 平台默认。
浏览器语言是**最后的回落**：中文部署里英文系统的浏览器第一次进入不应把界面抢成英文。
前端切换语言时把偏好写回账户（`PATCH /api/auth/prefs`），同名用户下次进入仍是所选语言。
