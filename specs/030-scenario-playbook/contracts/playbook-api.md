# HTTP 契约 · `/api/playbooks`（Playbook Studio 后端）

**Feature**: `030-scenario-playbook` · **Date**: 2026-11-04 · **端点总数**: **30**
**配套**: [data-model.md](../data-model.md)（IR / V21 / 状态机 / trace / 不变量）

> ## 状态声明（先读这一段）
>
> **本文件描述的全部 30 个端点，当前都未实现。**
> `src/panoptes/platform/app.py` 与 `agent_api.py` 里不存在 `/api/playbooks` 前缀的任何路由；
> 现有最近邻是 023 的 `/api/recipes/*`（5 个）与 029 的 `/api/capabilities/*`（2 个）。
> 每一项都用「未实现（本 plan）」标记；**不得**在实现前把本文当既有接口引用。
>
> 所有 `plan`/`未实现` 标记的字段、错误码、表，落地时都要回填 `tasks.md` 与契约测试。

---

## 1. 通用约定

### 1.1 前缀与内容协商

- 统一前缀 `/api/playbooks`，无版本号段（沿用平台既有习惯）。
- 请求与响应默认 `application/json; charset=utf-8`。
- `GET /text` 是唯一返回非 JSON 的读端点（`text/plain`），但当
  `Accept: application/json` 时回 JSON 包装（§5.4）。

### 1.2 认证（沿用 003 的三条通道，不新增）

| 通道 | 请求头 | 写操作要求 |
|---|---|---|
| Web 会话 Cookie | `Cookie: panoptes_session=<jwt>`（`config.py::cookie_name`） | **必须**带 `X-Panoptes-Client: web`（`app.py::CSRF_HEADER`），否则 403 |
| Bearer Token | `Authorization: Bearer <jwt>` | — |
| API Key | `Authorization: Bearer <api_key>` | 走 Key 桶 + 租户桶双限流 |

- 未认证 → `401 {"error":{"code":"unauthenticated",…}}`。
- 身份**只能**来自登录态：请求体里出现 `tenant_id` / `user_id` → `422 tenant_in_body`（既有错误码）。

### 1.3 Playbook 角色模型（FR-037）

平台当前真实角色词表是 `users.role ∈ {platform_admin, tenant_admin, member}`（`db.py:46`）。
Playbook 的四个业务角色**从平台角色投影**，不新增第二套用户体系：

| Playbook 角色 | 谁 | 能做什么 |
|---|---|---|
| `operator` | 任意已认证租户用户（`member`/`tenant_admin`/`platform_admin`） | 读 IR/版本/文本/图、发起运行、取消**自己**的运行、读数据集与评测 |
| `author` | `tenant_admin` + 计划新增的租户级 `playbook:author` 授权（`member` 默认无） | 创建草稿、保存草稿、校验、dry-run、合成（文本/文档）、变体、发起 harness 作业、设影子 |
| `reviewer` | `tenant_admin`（本租户）/ `platform_admin`（跨租户） | 发布、评审记录、把 `maturity` 提升到 `assisted/auto` |
| `admin` | `platform_admin` **仅** | 内置 IR 写入、跨租户治理、回滚任意租户、`maturity` 降级、版本 purge、示例视频合成（内部作者化助手） |

> **与 plan §10 的映射**：plan 的端点表用 `any` 表示「任意已认证用户」= 本文的 `operator`；
> plan 的四角色定义（§B14）与本节一致。两处差别已按 plan 对齐：
> `validate` → `operator`（只读校验）、`shadow` → `reviewer`、`evals` → `reviewer`。

- 角色不足 → `403 {"error":{"code":"forbidden","details":{"required_role":"reviewer"}}}`。
- **不**用 403 表达「对象不存在」：跨租户与不存在一律同形 404（§1.4）。
- 角色检查函数（计划）：`platform/playbook_roles.py::role_of(principal, flow_id) -> Literal["operator","author","reviewer","admin"]`。

### 1.4 租户规则与 404 同形

| 对象 | 作用域 | 查询条件（必须同时满足） |
|---|---|---|
| 内置 IR（`tenant_id=''`） | 全局只读 | 任何租户可读，**任何租户不可写**（写 → 403 `builtin_readonly`） |
| 租户 IR / 版本 / 发布指针 | 配置级 | `tenant_id = p.tenant_id` |
| harness 作业 | 内容级 | `tenant_id = p.tenant_id AND user_id = p.user_id` |
| 运行（`recipe_runs`） | 内容级 | `tenant_id = p.tenant_id AND user_id = p.user_id` |
| 数据集 / 样本 | 配置级 | `tenant_id = p.tenant_id`（样本引用的 `video_id` 必须同租户） |
| 评测 | 内容级 | `tenant_id = p.tenant_id AND user_id = p.user_id` |

**同形 404 规则**：以下三种情况返回**完全相同**的响应体与状态码，不得透露差异：

1. `flow_id` 不存在；
2. `flow_id` 属于其它租户；
3. `flow_id` 存在但当前角色无权读（读权限按角色投影，不按对象存在性）。

```json
{"error":{"code":"not_found","message":"资源不存在。","request_id":"req_01J…","lang":"zh","detail":"flow_id"}}
```

### 1.5 错误信封（**实测形态，不是扁平结构**）

既有实现 `app.py::_error_response`（第 3261–3277 行）输出**嵌套**信封。本契约按实测写：

```json
{
  "error": {
    "code": "playbook_stale_draft",
    "message": "草稿已被他人修改，请重新读取后再保存。",
    "request_id": "req_01JABCDEF",
    "lang": "zh",
    "detail": "semantic_hash",
    "detail_zh": "草稿已被他人修改，请重新读取后再保存。",
    "detail_en": "The draft changed since you read it; reload before saving.",
    "details": {
      "your_semantic_hash": "a1b2…",
      "current_semantic_hash": "c3d4…"
    }
  }
}
```

| 字段 | 必有 | 来源 |
|---|---|---|
| `code` | 是 | `ApiError.code` |
| `message` | 是 | `messages.t_error(code, lang, **details)`；**新码必须补 `messages.ERRORS`**，否则界面显示裸码 |
| `request_id` | 是 | `X-Request-Id` |
| `lang` | 是 | 协商后的语言 |
| `detail` | 否 | 单个字段名/短因由（≤400 字符，脱敏） |
| `detail_zh` / `detail_en` | 否 | 双语说明（≤600 字符，脱敏） |
| `details` | 否 | 结构化细节（`retry_after`/`detail*` 之外的键才进这里） |

> 任务书里写的扁平 `{code, detail_zh, detail_en, details}` 与实现不符（见 data-model §9 C-10）。
> 若前端要扁平，**在客户端适配**，不要改服务端信封——改它会把 003 全部错误响应一起破坏。

**响应头**：所有错误带 `X-Request-Id`；429 额外带 `Retry-After`（秒）。

### 1.6 状态码语义（本前缀内统一）

| HTTP | 语义 | 典型 code |
|---|---|---|
| `200` | 读成功 / 幂等重放 | — |
| `201` | 新建了资源（草稿、版本、作业、运行、评测） | — |
| `202` | 已受理、异步执行（harness 作业、运行、取消、评测） | — |
| `400` | **查询参数/路径参数**不合法 | `validation_failed`、`invalid_cursor` |
| `401` | 未认证 | `unauthenticated` |
| `403` | 已认证但角色不足 / 内置只读 | `forbidden`、`admin_only`、`builtin_readonly` |
| `404` | 不存在 **或** 跨租户（同形） | `not_found` |
| `409` | 状态/并发冲突（乐观锁、重复发布、作业过期、门禁未过） | `playbook_stale_draft`、`precondition_required`、`idempotency_conflict`、`invalid_state_transition`、`publish_gate_failed`、`high_risk_confirmation_required` |
| `422` | 请求体语义不合法（IR 不合法、绑定错、参数越界、缺翻译） | `invalid_input`、`invalid_patch`、`model_not_configured`、`capability_gap`、`insufficient_gt` |
| `429` | 限流 | `rate_limited`（带 `Retry-After`） |
| `500` / `503` | 内部 / 依赖不可用 | `internal_error`、`model_error`、`db_unavailable` |

**为什么 428 不用**：缺 `If-Match` 时用 `409 precondition_required`，把状态码集合收敛到
400/403/404/409/422/429 六类，便于前端一处处理（任务书也只要这六类）。

### 1.7 幂等（`Idempotency-Key`）

- 适用端点（**必须**支持）：`POST /api/playbooks`、`PUT …/draft`、`POST …/runs`、`POST …/evals`、
  `POST …/harness/instructions`、`POST …/harness/jobs/{id}/apply`、`POST …/versions/{v}/publish`、
  `POST …/versions/{v}/rollback`、`POST …/versions/{v}/shadow`。
- Key 约束：1–128 字符，`platform/idempotency.py::key_problem` 校验；非法 → `422 idempotency_key_invalid`。
- 同 Key 同请求体 → 返回首次结果 + `"idempotent_replay": true`（`200`，不重复产生副作用）。
- 同 Key 不同请求体 → `409 idempotency_conflict`。
- 请求体指纹 = `sha256(canonical_json({path, method, flow_id, body}))`，与 003 一致。

### 1.8 乐观锁与缓存头

| 头 | 出现位置 | 含义 |
|---|---|---|
| `ETag: "<semantic_hash>"` | `GET /{flow_id}`、`GET /versions/{v}`、`PUT /draft` 成功响应 | 草稿/版本的语义哈希，**带引号** |
| `If-Match: "<semantic_hash>"` | `PUT /draft`、`POST …/publish`、`POST …/harness/jobs/{id}/apply`、`POST …/rollback`、`POST …/shadow` | 必填（除 publish 可省，见 §8.4）；缺失 → `409 precondition_required`，不匹配 → `409 playbook_stale_draft` |
| `If-None-Match: "<semantic_hash>"` | `GET /{flow_id}` | 命中 → `304`（前端轮询用） |
| `X-Playbook-Semantic-Hash` | 所有返回 IR 的响应 | 不带引号的哈希，方便脚本读 |
| `X-Playbook-Status` / `X-Playbook-Maturity` | 同上 | 版本生命周期状态 |
| `X-Playbook-Confirm` | 写 `PUT /draft`、`…/apply`、`…/publish` | 高风险确认；与 body `confirm_high_risk` 等价（§7.0.7），逐路径 token 为可选加强 |
| `Idempotency-Key` | 写端点 | §1.7 |

**布局与语义分离**：只移动画布位置 → `layout_hash` 变、`semantic_hash` 不变 → **不产生新版本**。

### 1.9 分页、过滤、排序

- `limit`：默认 20，范围 1–100；越界 → `400 validation_failed`。
- `cursor`：不透明字符串（服务端编码 `(last_sort_key, id)`）；非法 → `400 invalid_cursor`。
- 列表响应统一：`{"items": [...], "next_cursor": null, "lang": "zh"}`。
- `sort`：仅列表端点支持，取值见各端点；不支持的值 → `400 validation_failed`。
- 所有时间字段为 ISO 8601 带时区（`now_iso()` 风格，如 `2026-11-04T11:52:03+08:00`）。

### 1.10 语言协商与双语

- 语言解析沿用 `negotiate_lang(query.lang, Accept-Language, user.lang, tenant.default_lang, policy)`。
- **每个 JSON 响应都带 `lang`**（`lang_response` 的既有行为），前端据它决定用 `zh`/`en` 文案。
- `LocalizedText` 字段（`display_name`/`description`/`rationale`/`acceptance`/`label`/`known_limits`）
  **同时返回 zh 与 en**，不按 `lang` 裁剪——作者要看两种语言，裁剪会藏住缺翻。
- 错误必须带 `detail_zh` + `detail_en`；只有一种语言视为缺陷。

### 1.11 限流（429）

| 桶 | 现有实现 | Playbook 前缀的额外要求（计划） |
|---|---|---|
| 会话桶 | `300/min`，`burst=60`；GET 只读豁免清单见 `app.py::principal_of` | `GET /runs/{id}/events`（SSE）与 `GET /{flow_id}` 加入读豁免，避免轮询/事件流打出 429 |
| Key 桶 + 租户桶 | 双桶检查 | — |
| 重活桶（新增） | — | `harness/instructions`、`synthesize`、`dry-run`、`runs`、`evals`：`30/min`/用户，`burst=5`；超限 `429 rate_limited` + `Retry-After` |

### 1.12 路由声明顺序（**实现陷阱，必须先记**）

`/api/playbooks/packs`、`/api/playbooks/node-types`、`/api/playbooks/datasets` 是**字面量段**，
必须声明在 `/api/playbooks/{flow_id}` **之前**；FastAPI 按注册顺序匹配，否则
`GET /api/playbooks/packs` 会被 `{flow_id}` 吃掉并返回 404 `not_found`（且排障困难）。
契约测试必须覆盖这三条。

目标模块（plan §Structure）：`platform/playbooks_api.py`，由 `mount_playbooks_api(app)` 在
`create_app` 内挂载一次——与 `agent_api.mount_agent_api` 同形，复用
`principal_of` / `api_error` / `lang_response` / `audit` 四个注入函数，不另建鉴权。

### 1.13 未实现标注

本文所有端点在 §3 总表与各小节标题都标 **「未实现（本 plan）」**。
`plan.md` 的端点总数口径与本文件一致：**30**（含 `POST /api/playbooks`）。

---

## 2. 资源标识

| 标识 | 形态 | 生成方 | 校验 |
|---|---|---|---|
| `flow_id` | `<pack>.<name>`，如 `traffic.collision`；`^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$` | 服务端（`POST /api/playbooks` 缺省时）或作者 | `400 validation_failed`（路径参数） |
| `version` | `\d+\.\d+\.\d+` | 作者/服务端 | 必须递增，否则 `409 version_not_increasing` |
| `semantic_hash` | 64 位 hex（sha256） | `PackFlow.semantic_hash()` | — |
| `layout_hash` | 64 位 hex | 服务端 | — |
| `run_id` | `run_<...>` | 服务端 | 内容级归属 |
| `job_id` | `hjb_<...>` | 服务端 | 内容级归属 |
| `eval_id` | `pbe_<...>` | 服务端 | 内容级归属 |
| `dataset_id` | `pbd_<...>` | 服务端 | 租户级 |
| `sample_id` | `pbs_<...>` / `pes_<...>` | 服务端 | 数据集样本 / 评测样本结果 |

**两种 IR 视图**（每个读端点都要明确返回哪一种）：

| 视图 | 含义 | 谁可以看到 |
|---|---|---|
| `draft` | 最新草稿（可能未发布；内置包等同 `published` 快照） | 租户内已认证用户 |
| `published` | `playbook_live.published_version` 指向的版本 | 同上 |
| `version` | 显式 `version` 参数指定的版本 | 同上 |

---

## 3. 端点总表（30）

| # | 方法 | 路径 | 角色 | 同步性 | 状态 |
|---|---|---|---|---|---|
| 4.1 | GET | `/api/playbooks` | operator | 同步 | 未实现（本 plan） |
| 4.2 | GET | `/api/playbooks/packs` | operator | 同步 | 未实现（本 plan） |
| 4.3 | GET | `/api/playbooks/node-types` | operator | 同步 | 未实现（本 plan） |
| 4.4 | POST | `/api/playbooks` | author | 同步 | 未实现（本 plan） |
| 4.5 | GET | `/api/playbooks/{flow_id}` | operator | 同步 | 未实现（本 plan） |
| 5.1 | PUT | `/api/playbooks/{flow_id}/draft` | author | 同步 | 未实现（本 plan） |
| 5.2 | POST | `/api/playbooks/{flow_id}/validate` | operator | 同步 | 未实现（本 plan） |
| 5.3 | POST | `/api/playbooks/{flow_id}/dry-run` | author | 同步（零 token） | 未实现（本 plan） |
| 5.4 | GET | `/api/playbooks/{flow_id}/text` | operator | 同步 | 未实现（本 plan） |
| 6.1 | POST | `/api/playbooks/{flow_id}/synthesize` | author（`mode=video` 仅 admin） | 同步（**调用模型**） | 未实现（本 plan） |
| 6.2 | POST | `/api/playbooks/{flow_id}/variants` | author | 同步（零 token） | 未实现（本 plan） |
| 7.1 | POST | `/api/playbooks/{flow_id}/harness/instructions` | author | **异步 202** | 未实现（本 plan） |
| 7.2 | GET | `/api/playbooks/{flow_id}/harness/jobs/{job_id}` | author（本人） | 同步 | 未实现（本 plan） |
| 7.3 | POST | `/api/playbooks/{flow_id}/harness/jobs/{job_id}/apply` | author | 同步 | 未实现（本 plan） |
| 7.4 | POST | `/api/playbooks/{flow_id}/harness/jobs/{job_id}/cancel` | author（本人） | 同步 | 未实现（本 plan） |
| 8.1 | GET | `/api/playbooks/{flow_id}/versions` | operator | 同步 | 未实现（本 plan） |
| 8.2 | GET | `/api/playbooks/{flow_id}/versions/{version}` | operator | 同步 | 未实现（本 plan） |
| 8.3 | GET | `/api/playbooks/{flow_id}/diff` | operator | 同步 | 未实现（本 plan） |
| 8.4 | POST | `/api/playbooks/{flow_id}/versions/{version}/publish` | reviewer | 同步 | 未实现（本 plan） |
| 8.5 | POST | `/api/playbooks/{flow_id}/versions/{version}/rollback` | admin | 同步 | 未实现（本 plan） |
| 8.6 | POST | `/api/playbooks/{flow_id}/versions/{version}/shadow` | reviewer | 同步 | 未实现（本 plan） |
| 9.1 | POST | `/api/playbooks/{flow_id}/runs` | operator | **异步 202** | 未实现（本 plan） |
| 9.2 | GET | `/api/playbooks/{flow_id}/runs` | operator | 同步 | 未实现（本 plan） |
| 9.3 | GET | `/api/playbooks/{flow_id}/runs/{run_id}` | operator（本人） | 同步 | 未实现（本 plan） |
| 9.4 | GET | `/api/playbooks/{flow_id}/runs/{run_id}/events` | operator（本人） | SSE / 快照 | 未实现（本 plan） |
| 9.5 | POST | `/api/playbooks/{flow_id}/runs/{run_id}/cancel` | operator（本人） | 异步 202 | 未实现（本 plan） |
| 10.1 | GET | `/api/playbooks/datasets` | operator | 同步 | 未实现（本 plan） |
| 10.2 | POST | `/api/playbooks/{flow_id}/evals` | reviewer | **异步 202** | 未实现（本 plan） |
| 10.3 | GET | `/api/playbooks/{flow_id}/evals/{eval_id}` | operator（本人） | 同步 | 未实现（本 plan） |
| 10.4 | GET | `/api/playbooks/{flow_id}/evals/{eval_id}/samples/{sample_id}` | operator（本人） | 同步 | 未实现（本 plan） |

---

## 4. 目录与读取

### 4.1 `GET /api/playbooks` — 列出 Playbook

**未实现（本 plan）**

- **角色**：`operator`（只读）
- **租户**：内置 IR（`tenant_id=''`）+ 本租户 IR；**不**跨租户。别的租户的 flow 不出现在列表里（不是返回但标不可见）。
- **请求头**：`Authorization` 或 Cookie；`Accept-Language` 可选。
- **查询参数**：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `pack_id` | str | — | 按包过滤，必须命中 029 `pack_installations` 或内置包 |
| `status` | enum | — | `draft\|shadow\|published\|rolled_back\|archived`，非法 → 400 |
| `maturity` | enum | — | `draft\|shadow\|assisted\|auto` |
| `q` | str | — | 对 `flow_id` + `display_name.zh/en` 做包含匹配（≤64 字符） |
| `include_builtin` | bool | `true` | `false` 时只列本租户 |
| `include_archived` | bool | `false` | — |
| `sort` | enum | `updated` | `updated\|flow_id\|status` |
| `limit` / `cursor` | — | 20 | §1.9 |

- **请求体**：无
- **成功 `200`**：

```json
{
  "items": [
    {
      "flow_id": "traffic.collision",
      "pack_id": "traffic",
      "pack_version": "",
      "display_name": {"zh": "交通事故分析", "en": "Traffic collision analysis"},
      "description_zh": "对道路视频做碰撞候选、测量收口与双语报告。",
      "description_en": "Collision candidates, measurement closure and a bilingual report.",
      "source": "builtin",
      "latest_version": "1.0.0",
      "published_version": "",
      "shadow_version": "",
      "status": "draft",
      "maturity": "draft",
      "claim_ceiling": "confirmed",
      "node_count": 6,
      "semantic_hash": "9f2c…",
      "has_gt": false,
      "face_available": ["pipeline", "workflow", "agent"],
      "last_eval": {"eval_id": "", "status": "", "accuracy": null, "unverified": true},
      "updated_at": "2026-11-04T11:52:03+08:00",
      "persisted": false
    }
  ],
  "next_cursor": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `status`/`maturity`/`sort` 非法，`limit` 越界 |
| 400 | `invalid_cursor` | cursor 无法解码 |
| 403 | `forbidden` | 账号被停用（正常不会到这一步，鉴权已拦） |
| 404 | `not_found` | **不适用**（集合端点） |
| 409 | — | 不适用 |
| 422 | `invalid_input` | `q` 超长 |
| 429 | `rate_limited` | 会话桶 |

- **示例**：

```bash
curl -s "$BASE/api/playbooks?pack_id=traffic&include_builtin=true&limit=20" \
  -H "Authorization: Bearer $TOKEN"
```

**`persisted` 字段的诚实性**：V21 落地前（或某内置包还没有 `playbook_versions` 行），
`persisted=false`、`published_version=""`；这不是「没有版本历史」，而是「未持久化」——前端必须分开显示。

---

### 4.2 `GET /api/playbooks/packs` — 可承载 Playbook 的包

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：029 `packs.loader.list_installed(tenant_id=…)` + 内置包清单；外部包只看本租户已安装的。
- **请求头**：同 §1.2。
- **查询参数**：`kind`（`execution\|workflow\|hybrid`）、`include_deprecated`（默认 `true`）、
  `has_playbook`（`true\|false`）、`limit`/`cursor`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "items": [
    {
      "pack_id": "traffic",
      "version": "1.0.0",
      "kind": "execution",
      "analysis_mode": "analyze",
      "maturity": "shadow",
      "source": "builtin",
      "deprecated": false,
      "warnings": [],
      "playbook_ref": "",
      "agent_policy_ref": "",
      "has_playbook": true,
      "playbook_flow_id": "traffic.collision",
      "playbook_source": "builtin"
    },
    {
      "pack_id": "acme.leftturn",
      "version": "0.3.0",
      "kind": "workflow",
      "analysis_mode": "",
      "maturity": "draft",
      "source": "external",
      "deprecated": false,
      "warnings": ["requires_platform_undeclared"],
      "playbook_ref": "playbook.yaml",
      "agent_policy_ref": "",
      "has_playbook": true,
      "playbook_flow_id": "acme.leftturn",
      "playbook_source": "pack"
    }
  ],
  "next_cursor": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `kind`/`has_playbook` 非法 |
| 403 | `forbidden` | — |
| 404 | `not_found` | **不适用** |
| 409 | — | 不适用 |
| 422 | `invalid_input` | — |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/packs?kind=workflow&has_playbook=true" -H "Authorization: Bearer $TOKEN"
```

> **`playbook_ref` / `agent_policy_ref` 是计划字段**（029 `PackManifestV2` 当前没有，
> data-model §9 C-01）。在 029 契约补齐前，本端点必须返回 `""` 且 `has_playbook` 由
> 「内置包有 YAML / 包目录里有 `playbook.yaml`」判定，不得假装读过 manifest 字段。

---

### 4.3 `GET /api/playbooks/node-types` — 节点目录（调色板）

**未实现（本 plan）**

- **角色**：`operator`（节点目录是文档，不是机密）
- **租户**：全局（注册表是进程级）；`health` 是**本进程**观测值，跨副本可能不同——响应必须带 `observed_at`。
- **请求头**：同 §1.2。
- **查询参数**：`group`（`input\|free_signal\|perception\|measurement\|semantics\|skill\|evidence\|output\|human\|agent`）、
  `l_tier`、`cost_tier`、`health`、`q`、`limit`/`cursor`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "registry_version": "nodes@1",
  "observed_at": "2026-11-04T11:52:03+08:00",
  "groups": ["input", "free_signal", "perception", "measurement", "skill", "evidence", "output", "human", "agent"],
  "items": [
    {
      "type": "skill.traffic",
      "version": "1.0.0",
      "display_name": {"zh": "交通碰撞技能", "en": "Traffic collision skill"},
      "group": "skill",
      "inputs": {
        "video": {"type": "VideoRef", "required": true, "description": "视频引用（id/时长/时基）"},
        "window": {"type": "TimeWindow", "required": false, "description": "时间窗口"}
      },
      "outputs": {
        "events": {"type": "EventSet", "required": true, "description": "事件/台账集合"},
        "coverage": {"type": "Coverage", "required": true, "description": "覆盖记录"},
        "report": {"type": "Report", "required": true, "description": "双语报告"}
      },
      "params_schema": {},
      "cost_tier": "compute",
      "l_tier": "L1",
      "deterministic": true,
      "failure_semantics": ["unavailable", "timeout", "budget_exceeded"],
      "evidence_behavior": "emits_measurement",
      "health": "unknown",
      "handler_registered": false
    }
  ],
  "next_cursor": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `group`/`l_tier`/`cost_tier`/`health` 非法 |
| 403/404/409 | — | 不适用 |
| 422 | `invalid_input` | — |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/node-types?group=skill" -H "Authorization: Bearer $TOKEN"
```

> **`handler_registered` 必须如实**：`capabilities/node_adapters._HANDLERS` 当前为空，
> 6 个 `skill.*` 节点全部是 `false`。`health="unknown"` 不等于可用。

---

### 4.4 `POST /api/playbooks` — 创建草稿 Playbook

**未实现（本 plan）**

- **角色**：`author`
- **租户**：写入 `tenant_id = p.tenant_id`；`pack_id` 必须是本租户已安装的包或内置包；
  `flow_id` 在**本租户命名空间**内唯一（内置 flow 不可被租户覆盖，复用 → 409）。
- **请求头**：`Authorization`/Cookie + `X-Panoptes-Client: web`（Cookie 写）；`Idempotency-Key`（建议）。
- **查询参数**：`lang`（仅影响 `message`/`lang` 字段，不影响存储）。
- **请求体**：

```json
{
  "pack_id": "traffic",
  "flow_id": "traffic.collision_copy",
  "display_name": {"zh": "路口碰撞（副本）", "en": "Intersection collision (copy)"},
  "description": {"zh": "基于 traffic 包的租户副本，先改阈值再上影子。",
                  "en": "Tenant copy of the traffic pack; tune thresholds before shadow."},
  "from_template": "builtin:traffic",
  "claim_ceiling": "suspected",
  "version": "0.1.0"
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `pack_id` | 是 | 3–32 位小写；必须是已安装/内置包 |
| `flow_id` | 否 | 缺省 = `<pack_id>.<slug>`（slug 由 `display_name.en` 派生，冲突加 `_2`）；给了就必须合法且本租户未占用 |
| `display_name` | 是 | `{zh,en}` 均非空（FR-038） |
| `description` | 是 | 同上 |
| `from_template` | 否 | `blank`（默认）\| `builtin:<pack_id>` \| `pack`（读包内 `playbook.yaml`） |
| `claim_ceiling` | 否 | 默认 `suspected`；`confirmed` 时模板必须已含 measurement 节点，否则 422 |
| `version` | 否 | 默认 `0.1.0`；必须 `\d+\.\d+\.\d+` |

- **成功 `201`**（`Location: /api/playbooks/{flow_id}`）：

```json
{
  "flow_id": "traffic.collision_copy",
  "version": "0.1.0",
  "status": "draft",
  "maturity": "draft",
  "semantic_hash": "3c9a…",
  "layout_hash": "",
  "created_at": "2026-11-04T11:52:03+08:00",
  "playbook": {
    "ir": {"schema_version": "packflow@1", "flow_id": "traffic.collision_copy", "version": "0.1.0", "…": "…"},
    "issues": [],
    "publishable": false
  },
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `pack_id` 格式非法 |
| 403 | `forbidden` | 非 author；或该包属于别的租户 |
| 404 | `not_found` | `pack_id` 未安装/不存在（**不区分**「别人的包」与「没有这个包」） |
| 409 | `playbook_exists` | 本租户已有同 `flow_id`；`details.existing_version` |
| 409 | `idempotency_conflict` | 同 Key 不同体 |
| 422 | `invalid_input` | `display_name`/`description` 缺一种语言；`version` 非法；`claim_ceiling=confirmed` 但模板无 measurement 节点 |
| 422 | `capability_gap` | `from_template=builtin:*` 但该包没有 playbook 且节点无法映射；`details.gaps[]` |
| 429 | `rate_limited` | 重活桶/会话桶 |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks" -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -H "Idempotency-Key: create-traffic-copy-1" \
  -d '{"pack_id":"traffic","display_name":{"zh":"路口碰撞（副本）","en":"Intersection collision (copy)"},
       "description":{"zh":"租户副本","en":"Tenant copy"},"from_template":"builtin:traffic"}'
```

**不做什么**：不自动发布、不自动跑评测、不改仓库文件（FR-031/FR-032）。

---

### 4.5 `GET /api/playbooks/{flow_id}` — 读取一份 Playbook

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：内置（`tenant_id=''`）或本租户；跨租户 → 404 同形（§1.4）。
- **请求头**：`If-None-Match`（可选，命中回 304）；`Accept-Language`。
- **查询参数**：`version`（指定版本）、`view`（`draft`(默认) \| `published` \| `version`）、
  `include_graph`（默认 `true`）、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "pack_id": "traffic",
  "source": "builtin",
  "view": "published",
  "version": "1.0.0",
  "status": "published",
  "maturity": "shadow",
  "semantic_hash": "9f2c…",
  "layout_hash": "71aa…",
  "claim_ceiling": "confirmed",
  "persisted": false,
  "pinned_hint": {"flow_id": "traffic.collision", "version": "1.0.0", "ir_hash": "9f2c…"},
  "ir": {
    "schema_version": "packflow@1",
    "flow_id": "traffic.collision",
    "version": "1.0.0",
    "pack_id": "traffic",
    "display_name": {"zh": "交通事故分析", "en": "Traffic collision analysis"},
    "claim_ceiling": "confirmed",
    "nodes": [
      {"id": "input", "type": "video.input", "operator": "tool", "layer": "free",
       "needs": [], "inputs": {}, "params": {}, "checkpoint": false, "when": null},
      {"id": "skill", "type": "skill.traffic", "operator": "tool", "layer": "measurement",
       "needs": ["scope"], "inputs": {"video": "$scope.video"}, "params": {},
       "rationale": {"zh": "用确定性管线做检测/跟踪/测量；测量是 confirmed 的唯一来源",
                     "en": "Run the deterministic pipeline; measurement is the only source of confirmed claims"},
       "acceptance": {"zh": "每个事件/台账项有帧区间，并给出覆盖范围",
                      "en": "Every event/ledger item has a frame range and coverage"},
       "on_failure": {"action": "degrade", "max_retries": 0, "fallback": "mark suspected",
                      "report_to": "report", "label": null},
       "model": {"tier": "none", "deterministic": true,
                 "context": {"frames": 12, "metadata": true, "memory": false, "retrieval_top_k": 0},
                 "tool_allowlist": [], "max_calls": 1, "max_frames": 12}}
    ],
    "monitoring": {"progress": ["node.started"], "coverage": ["duration_ratio"],
                   "conflicts": ["measurement_vs_model"], "stop_conditions": ["budget_exceeded"]},
    "provenance": {"source": "builtin", "confidence": "medium", "gt_ref": "", "known_limits": []}
  },
  "graph": {
    "nodes": [
      {"id": "input", "use": "video.input", "label": "视频输入", "when": "", "checkpoint": false,
       "on_failure": "", "on_failure_label": "", "depth": 0}
    ],
    "edges": [{"from": "scope", "to": "skill", "label": ""}],
    "meta": {"node_count": 6, "edge_count": 5, "max_depth": 5, "overridden": false}
  },
  "versions": {"latest": "1.0.0", "published": "", "shadow": ""},
  "lang": "zh"
}
```

**响应头**：`ETag: "9f2c…"`、`X-Playbook-Semantic-Hash: 9f2c…`、`X-Playbook-Status: published`。

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `view` 非法、`version` 格式非法 |
| 403 | `builtin_readonly` | **读不会**出现；写端点才有 |
| 404 | `not_found` | flow 不存在 / 跨租户 / 指定版本不存在（`detail` 区分 `flow_id`、`version`，但**不**透露对象是否存在） |
| 409 | — | 不适用 |
| 422 | `invalid_input` | `view=version` 但没给 `version` |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -i "$BASE/api/playbooks/traffic.collision?view=published" -H "Authorization: Bearer $TOKEN"
```

**`graph` 的形状**直接复用 023 `agent/recipes/graph.py::to_graph` 的字段
（`id/use/label/when/checkpoint/on_failure/on_failure_label/depth`），前端画布不改渲染器。

---

## 5. 编辑与校验

### 5.1 `PUT /api/playbooks/{flow_id}/draft` — 保存草稿

**未实现（本 plan）**

- **角色**：`author`（内置 flow → 403 `builtin_readonly`；要改请先 `POST /api/playbooks` 建租户副本）
- **租户**：只写本租户行；跨租户 404。
- **请求头**：
  - `If-Match: "<semantic_hash>"` **必填**（乐观锁）；
  - `X-Panoptes-Client: web`（Cookie 写）；
  - `Idempotency-Key`（建议）；
  - `confirm_high_risk: true`（body）或 `X-Playbook-Confirm: 1`（改动命中高风险参数时必填，§7.0.7）。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "ir": { "schema_version": "packflow@1", "flow_id": "traffic.collision_copy", "…": "完整 IR" },
  "version": "0.1.1",
  "changelog": {"zh": "把确认阈值从 index_only 提到 fine", "en": "Raise min coverage to fine"},
  "ui": {"nodes": {"skill": {"x": 320, "y": 180}}}
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `ir` | 是 | 完整 IR（不是 patch）。`flow_id` 必须与路径一致；`version` 必须等于 body.`version` |
| `version` | 是 | 新版本号，必须 **严格大于** 当前最大值 |
| `changelog` | 是 | `{zh,en}` 均非空（发布门禁会再查一次） |
| `ui` | 否 | 画布坐标；只影响 `layout_hash` |
| `confirm_high_risk` | 视改动 | 命中 §7.0.7 的高风险参数时必须 `true`；响应 `high_risk[]` 列出命中的路径 |

- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision_copy",
  "version": "0.1.1",
  "status": "draft",
  "semantic_hash": "b71e…",
  "layout_hash": "5d02…",
  "version_created": true,
  "issues": [],
  "publishable": true,
  "high_risk": [],
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | 路径 `flow_id` 非法 |
| 403 | `forbidden` / `builtin_readonly` | 非 author；内置 flow |
| 404 | `not_found` | flow 不存在/跨租户 |
| 409 | `precondition_required` | 缺 `If-Match` |
| 409 | `playbook_stale_draft` | `If-Match` 不匹配（`details.current_semantic_hash`） |
| 409 | `version_not_increasing` | 新版本号 ≤ 当前最大值 |
| 422 | `high_risk_confirmation_required` | 命中 §7.0.7 的高风险参数但未 `confirm_high_risk` |
| 422 | `invalid_input` | IR 不合法（pydantic/`validate_dag`），`details.issues[]` 带 §2.12 的 `Issue` |
| 422 | `invalid_patch` | `flow_id` 与路径不一致 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X PUT "$BASE/api/playbooks/traffic.collision_copy/draft" \
  -H "Authorization: Bearer $TOKEN" -H 'If-Match: "3c9a…"' \
  -H "Content-Type: application/json" -d @draft.json
```

> **不产生版本的情况**：只有 `ui` 变化（`semantic_hash` 不变）→ `200` + `version_created:false`，
> 版本号不变，只更新 `ui_json`/`layout_hash`（spec Edge Cases「只移动节点位置：不产生新语义版本」）。

---

### 5.2 `POST /api/playbooks/{flow_id}/validate` — 校验

**未实现（本 plan）**

- **角色**：`operator`（只读校验：任何已认证用户，与 plan §10 #7 的 `any` 对齐；校验不写任何状态）
- **租户**：本租户或内置（内置只读校验允许）。
- **请求头**：`If-Match`（可选：校验指定哈希的草稿，用于「我改完但没保存先看对不对」）。
- **查询参数**：`view`（`draft`(默认)\|`published`）、`include_lint`（默认 `true`）。
- **请求体**（可选）：

```json
{"ir": {"…": "临时 IR，不落库"}}
```

空 body = 校验当前草稿。
- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "version": "1.0.0",
  "semantic_hash": "9f2c…",
  "publishable": true,
  "counters": {"errors": 0, "warnings": 2},
  "issues": [
    {"code": "scene_examples_missing", "severity": "warning", "node_id": "", "port": "",
     "zh": "场景没有示例问法，技能匹配会变弱",
     "en": "Scene has no example questions; skill matching will be weaker",
     "fix_hint": ""}
  ],
  "lint": [
    {"code": "stop_conditions_missing", "severity": "warning", "node_id": "",
     "zh": "Playbook 没有声明停止条件", "en": "Playbook declares no stop conditions", "fix_hint": ""}
  ],
  "bilingual": {"ok": false, "missing": ["nodes[claim].acceptance.en"]},
  "capabilities": {"unknown_nodes": [], "unavailable_nodes": [], "handler_missing": ["skill.traffic"]},
  "high_risk": [],
  "confirmations": [],
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `view` 非法 |
| 403 | `forbidden` | 账号停用/无租户（正常由鉴权先拦） |
| 404 | `not_found` | flow 不存在/跨租户 |
| 409 | `playbook_stale_draft` | 给的 `If-Match` 与当前不符 |
| 422 | `invalid_input` | body 里的临时 IR 无法解析（`details.issues[]`） |
| 429 | `rate_limited` | 校验重活桶 |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/validate" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{}'
```

> `issues` 直接复用 `agent/playbook/errors.py::Issue.as_dict()` 的 7 个键
> （`code/severity/zh/en/node_id/port/fix_hint`），不另造形状。
> `capabilities.handler_missing` 是**新增的必要诚实字段**：当前 6 个 `skill.*` 都没有 handler。

---

### 5.3 `POST /api/playbooks/{flow_id}/dry-run` — 零 token 预演

**未实现（本 plan）**

- **角色**：`author`
- **租户**：本租户或内置；`video_id` 必须属于本租户（`videos.tenant_id`）。
- **请求头**：`If-Match`（可选）、`Idempotency-Key`（可选，无副作用其实不需要）。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "version": "0.1.1",
  "video_id": "v_12b77175b49fe537",
  "time_range": {"start_s": 0, "end_s": 19.29},
  "inputs": {"video": "v_12b77175b49fe537"},
  "face": "pipeline"
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `version` | 否 | 默认最新草稿 |
| `video_id` | 否 | 不给就只做结构预演（`structure_only=true`） |
| `time_range` | 否 | 默认全片 |
| `inputs` | 否 | 覆盖流程输入绑定 |
| `face` | 否 | 默认 `pipeline` |

- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "version": "0.1.1",
  "face": "pipeline",
  "structure_only": false,
  "plan": {
    "order": ["input", "scope", "skill", "evidence", "claim", "report"],
    "levels": [["input"], ["scope"], ["skill"], ["evidence"], ["claim"], ["report"]],
    "ir_hash": "b71e…"
  },
  "estimated": {"cost_usd": 0.0, "wall_s": 240.0, "frames": 200, "calls": 0},
  "budget_check": {"ok": true, "over": []},
  "cache": {"hits": [], "misses": ["skill"]},
  "blocked": [
    {"node_id": "skill", "code": "handler_missing",
     "zh": "该节点还没有执行 handler，预演不会调用真实管线",
     "en": "No handler is registered for this node; dry-run will not call the real pipeline"}
  ],
  "warnings": [],
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `face` 非法、`time_range` 逆序 |
| 403 | `forbidden` | 非 author |
| 404 | `not_found` | flow/version/video 不存在或跨租户（`video` 与 `flow` 同形） |
| 409 | `precondition_required` / `playbook_stale_draft` | 给了 `If-Match` 且不符 |
| 422 | `invalid_input` | `end_s` 超出视频时长；未通过 `validate`（先校验再预演） |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/dry-run" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"video_id":"v_12b77175b49fe537","face":"pipeline"}'
```

**零 token 是硬约束**：dry-run 不得调用模型（`model.tier≠none` 的节点只做结构检查，标 `skipped_by_dry_run`）。
`estimated.cost_usd` 只按 `cost_tier` 与历史均值估算，响应必须带 `"estimated": true` 的语义说明
（放在 `estimated` 对象旁：本文约定 `estimated` 内所有数值都是**估算**，不得当报价）。

---

### 5.4 `GET /api/playbooks/{flow_id}/text` — 由 IR 生成的 SOP 文本

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：内置或本租户；跨租户 404。
- **请求头**：`Accept: text/plain`（默认）或 `application/json`。
- **查询参数**：`version`、`view`、`section`（`all`(默认)\|`scene`\|`steps`\|`evidence`\|`failure`\|`monitoring`）。
- **请求体**：无
- **成功 `200 text/plain; charset=utf-8`**（节选）：

```text
# 交通事故分析（traffic.collision@1.0.0）

## 什么场景
道路交通事故视频（road_traffic）；机位：fixed/handheld；昼夜：day/night/any。
不适用：非道路场景或无法建立轨迹时不适用。
示例问法：有没有发生碰撞？

## 怎么做（按依赖顺序）
1. input（video.input / tool / free）
   为什么先做：先确定视频输入与时长，后续步骤才能定窗口。
   做完的标准：视频可解码且时长已知。
2. scope（time.scope）…
3. skill（skill.traffic / measurement）…
   …

## 结论上限与证据
结论上限：confirmed。
必需证据：frame、measurement、model_quote；覆盖下限：fine；精看覆盖：必须。
否定结论的负发现：required。

## 出问题怎么办
- skill：失败 → degrade（fallback: mark suspected；上报：report）
- claim：失败 → stop（上报：report）

## 监控与停机
进度：node.started、node.finished。覆盖：duration_ratio、fine_ratio。
冲突：measurement_vs_model。停机：budget_exceeded。

## 已知局限
- 单段视频定性结果，不构成召回率/准确率结论
```

- **JSON 形态**（`Accept: application/json`）：

```json
{
  "flow_id": "traffic.collision",
  "version": "1.0.0",
  "section": "all",
  "generated_from": {"semantic_hash": "9f2c…", "generator": "playbook-text@1"},
  "text": "# 交通事故分析（traffic.collision@1.0.0）\n\n…",
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `section` 非法 |
| 403/404/409 | 见 §1.4 | — |
| 422 | `not_acceptable` | `Accept` 既不是 text/plain 也不是 json（可退化到 text/plain，见下） |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/text?section=steps" \
  -H "Authorization: Bearer $TOKEN" -H "Accept: text/plain"
```

> **文本必须由 IR 生成**（FR-013）：`generator: playbook-text@1` 落进响应，任何手写第二份 SOP
> 的行为都视为违约。`Accept` 无法满足时**退化到 `text/plain`**（不是 422）——文本是最低可用形态。

---

## 6. 合成（"造 workflow"）

### 6.1 `POST /api/playbooks/{flow_id}/synthesize` — 文本/文档/示例视频 → 草稿 IR

**未实现（本 plan）**

- **角色**：`author`（`mode=text|document`）；**`mode=video` 仅 `admin`**（内部作者化助手，FR-029/MUST NOT 暴露租户级）
- **租户**：不落库（只返回草稿）；`mode=video` 时 `video_ids` 必须本租户可见。
- **请求头**：`Content-Type: application/json`；`Idempotency-Key`（建议，模型调用有成本）。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "mode": "text",
  "text": "先做 2fps 全片扫描，再对行人建轨；横穿只有 1–5 秒，所以最小停留降到 1 秒；最后出双语巡检记录。",
  "document": null,
  "video_ids": [],
  "target_pack": "rail_intrusion",
  "goal": "铁路轨道侵入巡检",
  "claim_ceiling": "suspected",
  "model_profile_id": ""
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `mode` | 是 | `text` \| `document` \| `video` |
| `text` | `mode=text` 必填 | ≤ 8000 字符；**不可信输入**（提示注入不影响规则） |
| `document` | `mode=document` 必填 | `{filename, media_type, content_base64}` ≤ 200KB；只支持 text/markdown/plain |
| `video_ids` | `mode=video` 必填 | 1–5 个；仅内部 |
| `target_pack` | 否 | 默认从场景推断；必须是已安装/内置包 |
| `goal` | 否 | ≤ 200 字符 |
| `claim_ceiling` | 否 | 默认 `suspected`；合成结果**不得**自动 `confirmed` |
| `model_profile_id` | 否 | 未配置模型 → 422 `model_not_configured` |

- **成功 `200`**：

```json
{
  "mode": "text",
  "draft_ir": {"schema_version": "packflow@1", "flow_id": "rail_intrusion.watch_draft", "version": "0.1.0", "…": "…"},
  "semantic_hash": "aa01…",
  "nodes_mapped": [
    {"step_index": 0, "node_id": "scan", "type": "skill.rail_intrusion", "confidence": "medium",
     "rationale_zh": "免费信号先覆盖 100% 时长", "rationale_en": "Free signal covers 100% of duration first"}
  ],
  "unmapped_steps": [
    {"step_index": 3, "text": "把巡检结果推到企业微信",
     "reason_zh": "节点注册表没有通知类节点；平台不执行任意 HTTP",
     "reason_en": "No notification node exists; arbitrary HTTP is out of scope"}
  ],
  "capability_gaps": [
    {"code": "capability_gap", "need": "notification.push",
     "alternatives_zh": "改用 report.compose 生成报告，由人工转发",
     "alternatives_en": "Use report.compose and forward the report manually"}
  ],
  "validation": {"publishable": false, "issues": [
    {"code": "rationale_missing", "severity": "error", "node_id": "scan",
     "zh": "节点 scan 有依赖但没有说明为什么在这个依赖之后执行",
     "en": "Node scan has dependencies but no rationale", "fix_hint": "补 rationale"}
  ]},
  "dry_run": {"structure_only": true, "estimated": {"cost_usd": 0.0, "wall_s": 180.0, "frames": 0, "calls": 0}},
  "held_out": {"required": false, "ok": true, "note_zh": "文本合成无留出视频，需作者在视频上 dry-run",
               "note_en": "Text synthesis has no held-out video; dry-run on a clip is required"},
  "model": {"model_name": "…", "prompt_version": "playbook-synthesis@1", "tokens_in": 900, "tokens_out": 420, "cost_usd": 0.0012},
  "unverified": true,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `mode` 非法 |
| 403 | `forbidden` | 非 author；`mode=video` 非 admin（`details.required_role="admin"`） |
| 404 | `not_found` | `target_pack`/`video_ids` 不存在或跨租户 |
| 409 | — | 不适用（无状态写入） |
| 422 | `model_not_configured` | 没有可用模型档案 |
| 422 | `capability_gap` | **全部**步骤都无法映射（一个节点都没生成） |
| 422 | `invalid_input` | `text`/`document` 缺失或超长；`video_ids` 数量越界 |
| 429 | `rate_limited` | 重活桶（模型调用） |
| 503 | `model_error` | 网关失败（不得把失败当成「生成成功但为空」） |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/rail_intrusion.watch/synthesize" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"mode":"text","text":"先 2fps 全片扫描，再对行人建轨，最小停留 1 秒，最后出双语巡检记录。","target_pack":"rail_intrusion"}'
```

**硬边界（FR-031/FR-032）**：不落库、不发布、不执行任意代码/HTTP；
`unmapped_steps` 必须逐条给具体原因，**不得**发明节点；
`mode=video` 结果必须标 `"candidate": true` 且需要留出视频 dry-run（`held_out.required`）。

---

### 6.2 `POST /api/playbooks/{flow_id}/variants` — 现有 Playbook + 新描述 → 变体

**未实现（本 plan）**

- **角色**：`author`
- **租户**：读本租户/内置；返回变体**不落库**。
- **请求头**：`If-Match`（可选，绑定基准版本）、`Idempotency-Key`（可选）。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "base_version": "1.0.0",
  "description": "夜间场景把采样提到 3fps，最小停留降到 0.8 秒",
  "overrides": [
    {"path": "nodes[skill].params.fps", "value": 3},
    {"path": "nodes[skill].params.min_dwell_s", "value": 0.8},
    {"path": "applicable_scenes.negatives", "value": [{"zh": "无夜间红外时不适用", "en": "Not applicable without night IR"}]}
  ]
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `base_version` | 否 | 默认 `playbook_live.published_version`，没有则最新草稿 |
| `description` | 是 | ≤ 500 字符（人类可读，不进 IR） |
| `overrides` | 是 | 1–16 条；`path` 必须是**参数/阈值/负条件**路径白名单 |

**允许的 `path` 家族**（其余一律 422 `unsupported_variant`）：
`nodes[<id>].params.*`、`applicable_scenes.negatives`、`applicable_scenes.example_questions`、
`budgets.*`（收紧方向）、`monitoring.*`、`evidence_contract.negative_findings`。
**不允许**：改 `nodes[].type` / `needs` / 增删节点 / 改 `claim_ceiling`（那是结构性或高风险改动，
要走 harness 或 `PUT /draft`）。

- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "base": {"version": "1.0.0", "semantic_hash": "9f2c…"},
  "variant_ir": {"schema_version": "packflow@1", "flow_id": "traffic.collision", "version": "1.0.0", "…": "…"},
  "variant_semantic_hash": "cd77…",
  "diff": {
    "nodes": {"added": [], "removed": [], "reordered": [],
              "changed": [{"node_id": "skill", "fields": [
                {"path": "params.fps", "before": 2, "after": 3},
                {"path": "params.min_dwell_s", "before": 1.0, "after": 0.8}]}]},
    "flow": [{"path": "applicable_scenes.negatives", "before": [], "after": [{"zh": "…", "en": "…"}]}],
    "high_risk": ["nodes[skill].params.fps", "nodes[skill].params.min_dwell_s"]
  },
  "validation": {"publishable": true, "issues": []},
  "high_risk": ["nodes[skill].params.fps", "nodes[skill].params.min_dwell_s"],
  "confirmations": [
    {"path": "nodes[skill].params.fps", "before": 2, "after": 3, "token": "cfm_…"},
    {"path": "nodes[skill].params.min_dwell_s", "before": 1.0, "after": 0.8, "token": "cfm_…"}
  ],
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | — |
| 403 | `forbidden` | 非 author |
| 404 | `not_found` | flow/base_version 不存在或跨租户 |
| 409 | `playbook_stale_draft` | `If-Match` 不符 |
| 422 | `unsupported_variant` | `path` 不在白名单（改类型/依赖/增删节点） |
| 422 | `invalid_input` | `overrides` 空/超 16；`value` 类型不符（如 `fps` 非数字） |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/variants" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"base_version":"1.0.0","description":"夜间更密的采样",
       "overrides":[{"path":"nodes[skill].params.fps","value":3}]}'
```

> 变体**不产生版本**：要留下变体，作者拿 `variant_ir` 走 `PUT /draft`（并带 `confirmations[].token`）。
> 这是有意的两步：变体是「看差异」，保存是「承诺」。

---

## 7. harness（一句话改 IR + 后台作业）

### 7.0 补丁协议（指令信封 / ops / 阶段 / diff / 版本 / CAS）

> 前端输入坞（design §3.9/§3.10）对接的就是这一节。**不执行任意代码**（SC-009）。

#### 7.0.1 指令信封

`POST …/harness/instructions` 的请求体（字段名与 plan §12 对齐：`instruction` / `base_semantic_hash` / `scope`）：

```json
{
  "instruction": "把最后的报告步骤改成需要人工确认，并把标题改成出报告",
  "base_version": "1.0.1",
  "base_semantic_hash": "b71e…",
  "scope": "flow",
  "model_profile_id": "",
  "max_ops": 8,
  "auto_dry_run": true
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `instruction` | 是 | 1–800 字符；**不可信输入**，只作提示词素材，不改变权限/规则 |
| `base_version` | 否 | 默认最新草稿；必须是**当前最新**，否则作业 `failed`（`base_outdated`） |
| `base_semantic_hash` | 否 | 给了就必须等于该版本哈希（防"看着旧稿说新话"） |
| `scope` | 否 | `flow`（默认）\| `node:<id>`：把补丁限制在子树，越界 op 直接拒绝 |
| `model_profile_id` | 否 | 不填用租户默认档案 |
| `max_ops` | 否 | 1–16，默认 8 |
| `auto_dry_run` | 否 | 默认 `true`：`succeeded` 前必须过零 token 预演 |

> 早期草案用 `text` 作字段名；**已统一为 `instruction`**（与 `playbook_harness_jobs.instruction`
> 列、plan §12 一致）。为兼容前端草稿，服务端可把 `text` 当 `instruction` 的别名接受，
> 但响应只回 `instruction`。

#### 7.0.2 作业信封（`GET …/harness/jobs/{job_id}` 的 `job`）

```json
{
  "job_id": "hjb_01J…",
  "flow_id": "traffic.collision",
  "base_version": "1.0.1",
  "base_semantic_hash": "b71e…",
  "instruction": "把最后的报告步骤改成需要人工确认，并把标题改成出报告",
  "scope": "flow",
  "status": "running",
  "stage": "dry_run",
  "steps": [
    {"name": "read_ir", "status": "succeeded", "latency_ms": 4},
    {"name": "generate_patch", "status": "succeeded", "latency_ms": 1820},
    {"name": "validate", "status": "succeeded", "latency_ms": 36},
    {"name": "dry_run", "status": "running", "latency_ms": 0},
    {"name": "diff", "status": "pending", "latency_ms": 0}
  ],
  "summary": {"zh": "给 report 加人工确认，并改标题为出报告",
              "en": "Add a human checkpoint to report and rename it"},
  "model": {"model_name": "…", "prompt_version": "playbook-harness@1",
            "tokens_in": 1180, "tokens_out": 210, "cost_usd": 0.0009},
  "proposed_version": "1.0.2",
  "applied_version": "",
  "applied_at": null,
  "created_at": "2026-11-04T11:55:00+08:00",
  "expires_at": "2026-11-05T11:55:00+08:00"
}
```

`steps[]` 的 5 个阶段名与 plan §12 逐字一致：`read_ir / generate_patch / validate / dry_run / diff`；
`status ∈ pending|running|succeeded|failed|skipped`，`stage` 是「当前进行到哪一步」的游标。

#### 7.0.3 补丁操作（5 种，与 023 同名同类，语义指向 Playbook）

| op | 参数 | 允许改什么 | 拒绝条件（整体失败） |
|---|---|---|---|
| `rename` | `node_id`, `label: {zh,en}` | 只改 `PlaybookNode.label`（展示名） | 节点不存在；`label` 缺一种语言 |
| `set` | `node_id`, `field`, `value` | 白名单字段（见下） | 字段不在白名单；`field` 是 `id`/`type`/`needs`（结构性） |
| `add` | `node: {id,type,label,needs,inputs,params,...}` | 新增一个节点 | `type` 不在注册表；`id` 重复；`needs` 指向不存在；形成环 |
| `remove` | `node_id` | 删**叶子**节点（无下游依赖） | 有下游依赖；删 `claim.emit` / `report.compose` 终端节点 |
| `reorder` | `order: [node_id...]` | **只改展示顺序/画布坐标**，不改 DAG 语义 | 集合与现有节点集不等（必须不重不漏）；试图借此改依赖 |

**`set` 的字段白名单**（其余 → `422 invalid_patch` + `details.allowed_fields`）：

```
checkpoint            bool
when                  str | null
order                 "hard" | "soft"
layer                 "free" | "measurement" | "semantics"
operator              "tool" | "model" | "agent" | "human"
params.<existing_key> 标量 | 数组 | 对象（≤4KB，键必须已存在）
model.tier            "none" | "fast" | "strong"
model.max_calls       0..12
model.max_frames      0..64
model.tool_allowlist  string[]
acceptance            {zh,en}
rationale             {zh,en}
on_failure.action     retry|degrade|stop|ask_user|replan
on_failure.fallback   str
on_failure.report_to  str
```

**五个硬约束**

1. 补丁**只作用于 IR 数据**：不生成/执行 Python、不发 HTTP、不读写仓库文件（FR-031 / SC-009）。
2. `params.<key>` **不得新增键**（禁止 harness 偷偷塞影子参数）；`≤4KB`，超限拒绝。
3. 结构性变更（改 `type`/`needs`、加分支、加子流程）**不用 `set`**；用 `add`+`remove` 组合，
   且必须产出**新版本号**（不是 patch-on-patch）。
4. 所有 op 在**内存副本**上按顺序应用；任一 op 失败 → **整体失败，绝不半应用**（与 023 一致）。
5. op 数上限 16（`max_ops` ≤ 8 默认；服务端硬上限 16），超限 `422 invalid_patch`。

#### 7.0.4 五阶段（`stage` / `steps[]`，与 plan §12 逐字一致）

| 阶段 | 做什么 | 失败 → |
|---|---|---|
| `read_ir` | 读 `ir_json`；校验 `base_version` / `base_semantic_hash` | `failed` + `stale_base`（映射 409 `playbook_stale_draft`） |
| `generate_patch` | 模型只输出 JSON `{ops, summary}`；不接触文件系统/网络（除模型调用本身） | `failed` + `model_error` / `invalid_patch` |
| `validate` | `apply_ops_in_memory(candidate)`；任何 op 非法 → 整体拒绝；再跑 `validate_flow` + `sop_lint` + 双语/高风险扫描 | `failed` + `invalid_patch`（`detail_zh` 给第几个 op）/ `validation_failed` |
| `dry_run` | `compile_flow` + 成本/预算估算 + 节点 health 检查（零 token） | `failed` + `budget_exceeded` / `capability_gap` |
| `diff` | 生成语义 diff + `high_risk[]`，算 `proposed_version` | `failed` + `internal_error` |

`succeeded` 只表示「补丁可应用」，**不表示已应用、不表示已发布**。
`status` 只有 `queued/running/succeeded/failed/canceled/expired/applied` 七个值；
细粒度进度看 `stage` 与 `steps[]`，不要把 5 个阶段名塞进 `status`。

#### 7.0.5 diff 形态（`diff_json`，与 `GET /diff` 同构）

```json
{
  "base": {"version": "1.0.1", "semantic_hash": "b71e…"},
  "candidate": {"semantic_hash": "e4d1…"},
  "nodes": {
    "added": [],
    "removed": [],
    "reordered": [],
    "changed": [
      {"node_id": "report", "fields": [
        {"path": "label", "before": null, "after": {"zh": "出报告", "en": "Compose report"}},
        {"path": "checkpoint", "before": false, "after": true}
      ]}
    ]
  },
  "flow": [],
  "high_risk": ["nodes[report].checkpoint"]
}
```

#### 7.0.6 版本产出（apply 时）

- 作者给 `version`（必须 **严格大于** 当前最大版本），服务端校验；冲突 → `409 version_not_increasing`。
  不给时用作业里已算好的 `proposed_version`（两者不一致 → `409 version_mismatch`）。
- 写一行 `playbook_versions`：`status='draft'`、`based_on_version=base_version`、
  `ir_json=candidate`、`semantic_hash`、`layout_hash`、`changelog`。
- `playbook_audit(action='harness_applied', before_hash=base_semantic_hash, after_hash=new_hash,
  before_json={checkpoint:false}, after_json={checkpoint:true}, detail_json={job_id, ops, high_risk})`。
- 作业 `status='applied'`、`applied_version=<新版本>`（`proposed_version` 保留，便于对照）。
- **不自动发布**（FR-032）；发布仍要 `POST …/publish` 且过门禁。

#### 7.0.7 应用时的乐观锁与高风险确认

| 检查 | 失败 |
|---|---|
| `If-Match` 必须等于 `job.base_semantic_hash` **且** 等于当前最新草稿哈希 | 缺失 `409 precondition_required`；不符 `409 playbook_stale_draft`（`details.current_semantic_hash`） |
| `job.base_version` 必须等于当前最新草稿版本 | `409 job_not_applicable`（`details.current_version`） |
| `job.status` 必须是 `succeeded`（或已是同一版本的 `applied`，见下） | `409 job_not_applicable`（`details.status`） |
| `expires_at` 未过期 | `409 job_expired` |
| `diff.high_risk` 非空 → body 必须 `confirm_high_risk: true` | `422 high_risk_confirmation_required` + `details.confirmations[]`（逐路径 before/after） |
| 新版本号递增（或等于 `proposed_version`） | `409 version_not_increasing` / `409 version_mismatch` |

**高风险确认 = 布尔 + 审计**（对齐 plan §12 的 `confirm_high_risk`）：

- 预览（`GET …/jobs/{id}`）返回 `confirmations[]`：`[{path, before, after}]`，让前端把
  「会改什么」显式摊开；这就是"确认的门票"。
- `apply` 必须显式 `confirm_high_risk: true`；服务端校验 `confirmations[]` 与**当前 diff**
  逐路径一致（作业行里存着 diff，防前端伪造）。
- 通过后写 `playbook_audit(action='high_risk_confirmed')`：`before_json/after_json` 存值，
  `before_hash/after_hash` 存语义哈希，`detail_json` 存 `{paths, actor, at, reason}`。
- 更细粒度的逐路径 token（`X-Playbook-Confirm`）是**可选加强**，不是 v1 必需；
  若要上，token 必须绑定 `(tenant, flow, base_semantic_hash, path)` 且 TTL ≤ 10 min。

**重复 apply = 幂等重放**（对齐 plan §12「重复 apply 返回同一版本」）：

| 情况 | 行为 |
|---|---|
| 同 job、同 `version`、body 与首次一致 | `200` + 同一版本 + `"idempotent_replay": true`（**不**新建版本） |
| 同 job、但 `version` 与 `applied_version` 不同 | `409 job_already_applied`（这是新语义，危险，必须显式新建版本） |
| 不同 job、同目标版本号 | `409 version_not_increasing` |

> 早期草案把「重复 apply 一律 409」；按 plan §12 改为**同版本幂等、异版本拒绝**。
> 这样前端重试（网络抖动）不会产生第二个版本，而"想再改一版"必须走新作业。

---

### 7.1 `POST /api/playbooks/{flow_id}/harness/instructions` — 发起"一句话改 IR"

**未实现（本 plan）**

- **角色**：`author`
- **租户**：作业按**内容级**归属（`tenant_id + user_id`）；别人看不到你的作业。
- **请求头**：`Content-Type: application/json`、`Idempotency-Key`（建议；每次会调模型）、
  `X-Panoptes-Client: web`（Cookie 写）。
- **查询参数**：`lang`。
- **请求体**：见 §7.0.1。
- **成功 `202`**：

```json
{
  "job": {
    "job_id": "hjb_01JABC",
    "flow_id": "traffic.collision",
    "base_version": "1.0.1",
    "base_semantic_hash": "b71e…",
    "instruction": "把最后的报告步骤改成需要人工确认",
    "scope": "flow",
    "status": "queued",
    "stage": "queued",
    "steps": [
      {"name": "read_ir", "status": "pending", "latency_ms": 0},
      {"name": "generate_patch", "status": "pending", "latency_ms": 0},
      {"name": "validate", "status": "pending", "latency_ms": 0},
      {"name": "dry_run", "status": "pending", "latency_ms": 0},
      {"name": "diff", "status": "pending", "latency_ms": 0}
    ],
    "proposed_version": "",
    "applied_version": "",
    "created_at": "2026-11-04T11:55:00+08:00",
    "expires_at": "2026-11-05T11:55:00+08:00"
  },
  "poll_after_ms": 800,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | 路径 `flow_id` 非法 |
| 403 | `forbidden` | 非 author |
| 404 | `not_found` | flow/base_version 不存在或跨租户 |
| 409 | `playbook_stale_draft` | `base_version` 不是最新（`details.current_version`） |
| 409 | `job_in_flight` | 同一用户同一 flow 已有未终态作业（防重复烧钱） |
| 409 | `idempotency_conflict` | 同 Key 不同体 |
| 422 | `model_not_configured` | 无模型档案 |
| 422 | `invalid_input` | `text` 空/超长、`max_ops` 越界 |
| 429 | `rate_limited` | 重活桶（模型调用） |
| 503 | `model_error` | 网关失败（异步阶段也可能写进 job） |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/harness/instructions" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Idempotency-Key: hb-20261104-1" \
  -d '{"instruction":"把最后的报告步骤改成需要人工确认，并把标题改成出报告"}'
```

**为什么是 202**：模型调用 + 校验 + 预演总耗时秒级到十几秒；前端输入坞不能阻塞（design §3.9）。
轮询用 `poll_after_ms`，不要写死 200ms。

---

### 7.2 `GET /api/playbooks/{flow_id}/harness/jobs/{job_id}` — 作业状态/补丁/diff

**未实现（本 plan）**

- **角色**：`author` 且是**发起人**（`user_id` 匹配）；他人 → 404 同形（不是 403）
- **租户**：内容级（`tenant_id + user_id`）
- **请求头**：`If-None-Match`（可选，可按 `job.updated_hash` 做 304，计划）
- **查询参数**：`include_ops`（默认 `true`）、`include_diff`（默认 `true`）、
  `include_validation`（默认 `true`）、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "job": {"job_id": "hjb_01JABC", "status": "succeeded", "stage": "done",
          "steps": [
            {"name": "read_ir", "status": "succeeded", "latency_ms": 4},
            {"name": "generate_patch", "status": "succeeded", "latency_ms": 1820},
            {"name": "validate", "status": "succeeded", "latency_ms": 36},
            {"name": "dry_run", "status": "succeeded", "latency_ms": 12},
            {"name": "diff", "status": "succeeded", "latency_ms": 9}
          ],
          "proposed_version": "1.0.2", "applied_version": "", "…": "其余见 §7.0.2"},
  "ops": [
    {"op": "rename", "node_id": "report", "label": {"zh": "出报告", "en": "Compose report"}},
    {"op": "set", "node_id": "report", "field": "checkpoint", "value": true}
  ],
  "diff": {"…": "见 §7.0.5"},
  "validation": {"publishable": true, "issues": []},
  "dry_run": {"structure_only": true, "estimated": {"cost_usd": 0.0, "wall_s": 240.0, "frames": 200, "calls": 0}},
  "confirmations": [
    {"path": "nodes[report].checkpoint", "before": false, "after": true}
  ],
  "can_apply": true,
  "apply_blockers": [],
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | 查询参数非法 |
| 403 | — | **不用 403**（他人作业走 404 同形） |
| 404 | `not_found` | 作业不存在 / 别人的作业 / flow 不匹配 |
| 409 | — | 不适用（只读） |
| 422 | `invalid_input` | — |
| 429 | `rate_limited` | 轮询别打爆：会话桶已含读豁免（计划把本端点加进去） |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/harness/jobs/hjb_01JABC" \
  -H "Authorization: Bearer $TOKEN"
```

`can_apply=false` 时 `apply_blockers[]` 必须逐条给原因
（`expired` / `already_applied` / `stale_base` / `high_risk_unconfirmed` / `invalid_status`）。

---

### 7.3 `POST /api/playbooks/{flow_id}/harness/jobs/{job_id}/apply` — 应用补丁并产出新版本

**未实现（本 plan）**

- **角色**：`author`（发起人）
- **租户**：内容级 + 写本租户 `playbook_versions`
- **请求头**：
  - `If-Match: "<job.base_semantic_hash>"` **必填**；
  - `confirm_high_risk: true`（body）或 `X-Playbook-Confirm: 1`（`diff.high_risk` 非空时必填，§7.0.7）；
  - `Idempotency-Key`（可选；重复 apply 是 409，不是重放）；
  - `X-Panoptes-Client: web`（Cookie 写）。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "version": "1.0.2",
  "changelog": {"zh": "给报告加人工确认并改标题", "en": "Add a human checkpoint to report and rename it"},
  "confirm_high_risk": true,
  "confirmations": [{"path": "nodes[report].checkpoint"}],
  "review_note": ""
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `version` | 否 | 不给就用作业的 `proposed_version`；给了必须等于它或严格大于当前最大值 |
| `changelog` | 是 | `{zh,en}` 均非空 |
| `confirm_high_risk` | 视 `diff.high_risk` | `diff.high_risk` 非空时必须 `true`，否则 422 |
| `confirmations` | 否 | `[{path}]`（仅回显预览里的路径，用于服务端逐路径比对，防伪造） |
| `review_note` | 否 | ≤ 500 字符 |

- **成功 `200`**（`Location: /api/playbooks/{flow_id}/versions/{version}`；创建版本用 200 而非 201，
  因为 apply 是**幂等**动作——重试必须返回同一结果）：

```json
{
  "flow_id": "traffic.collision",
  "version": "1.0.2",
  "status": "draft",
  "semantic_hash": "e4d1…",
  "layout_hash": "",
  "based_on_version": "1.0.1",
  "job_id": "hjb_01JABC",
  "job_status": "applied",
  "proposed_version": "1.0.2",
  "applied_version": "1.0.2",
  "idempotent_replay": false,
  "diff": {"…": "同 §7.0.5"},
  "issues": [],
  "publishable": true,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `version` 格式非法 |
| 403 | `forbidden` | 非 author/非发起人 |
| 404 | `not_found` | 作业/flow 不存在或跨租户 |
| 409 | `precondition_required` | 缺 `If-Match` |
| 409 | `playbook_stale_draft` | `If-Match` 不符（`details.current_semantic_hash`） |
| 409 | `job_not_applicable` | 作业未 `succeeded` / `base_version` 过期 |
| 409 | `job_expired` | 超过 `expires_at` |
| 409 | `job_already_applied` | 已应用过，且请求的 `version` 与 `applied_version` **不同** |
| 409 | `version_not_increasing` | 版本号不递增 |
| 409 | `version_mismatch` | 给的 `version` 与作业 `proposed_version` 不一致 |
| 422 | `high_risk_confirmation_required` | `diff.high_risk` 非空但未 `confirm_high_risk: true`（`details.confirmations[]`） |
| 422 | `invalid_input` | `changelog` 缺一种语言 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/harness/jobs/hjb_01JABC/apply" \
  -H "Authorization: Bearer $TOKEN" -H 'If-Match: "b71e…"' \
  -H "X-Playbook-Confirm: 1" -H "Content-Type: application/json" \
  -d '{"version":"1.0.2","confirm_high_risk":true,
       "changelog":{"zh":"给报告加人工确认","en":"Add a human checkpoint to report"}}'
```

---

### 7.4 `POST /api/playbooks/{flow_id}/harness/jobs/{job_id}/cancel` — 取消作业

**未实现（本 plan）**

- **角色**：`author`（发起人）
- **租户**：内容级
- **请求头**：`Idempotency-Key`（建议）、`X-Panoptes-Client: web`（Cookie 写）。
- **查询参数**：`lang`。
- **请求体**：

```json
{"reason": "指令写错了，重发一条"}
```

- **成功 `202`**：

```json
{
  "job": {"job_id": "hjb_01JABC", "status": "canceled", "stage": "generate_patch",
          "cancel_reason": "指令写错了，重发一条", "…": "…"},
  "canceled_at": "2026-11-04T11:58:10+08:00",
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | — |
| 403 | `forbidden` | 非发起人 |
| 404 | `not_found` | 作业不存在/跨租户 |
| 409 | `job_not_cancellable` | 已 `applied` / `expired` / `failed` |
| 422 | `invalid_input` | `reason` 超长（>200 字符） |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/harness/jobs/hjb_01JABC/cancel" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"reason":"指令写错了"}'
```

**取消语义**：只停止「还没开始的阶段」；已经在途的模型调用计费保留（与 FR-020 一致），
`job.cost_usd` 保留实际花费，不得清零。

---

## 8. 版本与发布

### 8.1 `GET /api/playbooks/{flow_id}/versions` — 版本列表

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：内置版本（`tenant_id=''`）+ 本租户版本；跨租户 404。
- **请求头**：`Authorization`/Cookie
- **查询参数**：`status`、`maturity`、`sort`（`created_desc`(默认)\|`version_desc`）、`limit`/`cursor`、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "live": {"published_version": "1.0.1", "shadow_version": "", "previous_version": "1.0.0"},
  "items": [
    {
      "version": "1.0.1",
      "status": "published",
      "maturity": "shadow",
      "semantic_hash": "b71e…",
      "layout_hash": "…",
      "claim_ceiling": "confirmed",
      "based_on_version": "1.0.0",
      "changelog": {"zh": "夜间采样提到 3fps", "en": "Raise night sampling to 3fps"},
      "review": {"reviewer": "admin", "decision": "approved",
                 "comment": "等评测补充", "at": "2026-11-04T10:20:00+08:00"},
      "eval": {"eval_id": "pbe_01J…", "status": "succeeded", "unverified": true, "accuracy": null},
      "is_published": true,
      "is_shadow": false,
      "created_by": "alice",
      "created_at": "2026-11-04T09:00:00+08:00",
      "published_at": "2026-11-04T10:30:00+08:00",
      "archived_at": null
    }
  ],
  "next_cursor": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `status`/`maturity`/`sort` 非法 |
| 403 | — | 不适用（读端点，无写门禁；角色投影已覆盖到 operator） |
| 404 | `not_found` | flow 不存在/跨租户 |
| 409 | — | 不适用（只读，无状态迁移） |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/versions?status=published" \
  -H "Authorization: Bearer $TOKEN"
```

---

### 8.2 `GET /api/playbooks/{flow_id}/versions/{version}` — 版本详情

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：内置或本租户
- **请求头**：`If-None-Match`（可选，命中 304）
- **查询参数**：`include_ir`（默认 `true`）、`include_graph`（默认 `false`）、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "version": "1.0.1",
  "status": "published",
  "maturity": "shadow",
  "semantic_hash": "b71e…",
  "layout_hash": "…",
  "claim_ceiling": "confirmed",
  "based_on_version": "1.0.0",
  "changelog": {"zh": "夜间采样提到 3fps", "en": "Raise night sampling to 3fps"},
  "review": {"reviewer": "admin", "decision": "approved", "comment": "", "at": "…"},
  "eval": {"eval_id": "pbe_01J…", "status": "succeeded", "unverified": true, "metrics": {}},
  "ir": {"schema_version": "packflow@1", "…": "完整 IR（快照，不可变）"},
  "graph": null,
  "immutable": true,
  "created_by": "alice",
  "created_at": "2026-11-04T09:00:00+08:00",
  "published_at": "2026-11-04T10:30:00+08:00",
  "archived_at": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `version` 格式非法 |
| 403 | — | 不适用（读端点） |
| 404 | `not_found` | flow/version 不存在或跨租户 |
| 409 | — | 不适用 |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/versions/1.0.1" -H "Authorization: Bearer $TOKEN"
```

---

### 8.3 `GET /api/playbooks/{flow_id}/diff` — 语义 diff

**未实现（本 plan）**

- **角色**：`operator`（只读）
- **租户**：内置版本 vs 本租户版本都允许；**不**跨租户 diff（→ 404）
- **请求头**：`Authorization`/Cookie
- **查询参数**：

| 参数 | 默认 | 说明 |
|---|---|---|
| `from` | `published`（无发布则最新草稿的上一版） | 版本号或 `published`/`draft` |
| `to` | `draft` | 版本号或 `draft` |
| `include_ir` | `false` | 是否附 before/after IR 片段 |
| `lang` | — | — |

- **请求体**：无
- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "from": {"version": "1.0.0", "semantic_hash": "9f2c…", "status": "published"},
  "to": {"version": "1.0.1", "semantic_hash": "b71e…", "status": "draft"},
  "semantic_changed": true,
  "layout_only": false,
  "diff": {
    "nodes": {
      "added": [],
      "removed": [],
      "reordered": [],
      "changed": [
        {"node_id": "skill", "fields": [
          {"path": "params.fps", "before": 2, "after": 3}
        ]}
      ]
    },
    "flow": [],
    "high_risk": ["nodes[skill].params.fps"]
  },
  "summary": {"added": 0, "removed": 0, "changed": 1, "high_risk": 1},
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `from`/`to` 不合法、指向同一版本（`from==to` → 400，没意义） |
| 403 | — | 不适用（读端点） |
| 404 | `not_found` | flow/任一版本不存在或跨租户 |
| 409 | — | 不适用 |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/diff?from=published&to=draft" \
  -H "Authorization: Bearer $TOKEN"
```

**`layout_only=true`** 表示只有画布位置变化（`semantic_changed=false`）：前端必须显示
「仅布局变化，未产生新语义版本」，不得提示「有改动待发布」。

---

### 8.4 `POST /api/playbooks/{flow_id}/versions/{version}/publish` — 发布

**未实现（本 plan）**

- **角色**：`reviewer`（`tenant_admin` 本租户 / `platform_admin`）
- **租户**：只能发布本租户版本；内置版本不可发布（也无需发布）
- **请求头**：
  - `If-Match`（可选：不给我按当前 `semantic_hash` 做；给了必须匹配）；
  - `confirm_high_risk: true`（body）或 `X-Playbook-Confirm: 1`（`details.confirmations` 非空时必填，§7.0.7）；
  - `Idempotency-Key`；
  - `X-Panoptes-Client: web`。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "maturity": "shadow",
  "changelog": {"zh": "夜间采样 3fps，等评测补齐后再提 assisted",
                "en": "Night sampling at 3fps; stay in shadow until evals are in"},
  "eval_id": "",
  "review_comment": "已看 diff，风险可接受",
  "confirmations": [],
  "unverified_ack": true
}
```

| 字段 | 必填 | 约束 |
|---|---|---|
| `maturity` | 否 | 默认 `shadow`；`assisted`/`auto` 需评测绑定（§5.2 + data-model §5.2） |
| `changelog` | 是 | `{zh,en}` 非空 |
| `eval_id` | 条件 | `maturity ∈ {assisted, auto}` 时必填，且该 eval 必须 `succeeded`、`unverified=0` |
| `review_comment` | 否 | ≤ 500 字符；写 `review_json` |
| `confirmations` | 视门禁 | `{path, token}` |
| `unverified_ack` | 条件 | 没有 GT/评测时**必须** `true`，否则 409 `publish_gate_failed`（不允许悄悄发布） |

- **成功 `201`**：

```json
{
  "flow_id": "traffic.collision",
  "version": "1.0.1",
  "status": "published",
  "maturity": "shadow",
  "semantic_hash": "b71e…",
  "published_at": "2026-11-04T12:01:00+08:00",
  "published_by": "admin",
  "previous_version": "1.0.0",
  "live": {"published_version": "1.0.1", "previous_version": "1.0.0", "shadow_version": ""},
  "gates": {
    "validate": {"ok": true, "errors": 0},
    "dry_run": {"ok": true},
    "bilingual": {"ok": true, "missing": []},
    "eval_bound": false,
    "unverified": true,
    "high_risk_confirmed": true
  },
  "audit_id": "pba_01J…",
  "already_published": false,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `maturity` 非法 |
| 403 | `forbidden` | 非 reviewer（`details.required_role="reviewer"`） |
| 404 | `not_found` | flow/version 不存在或跨租户 |
| 409 | `invalid_state_transition` | 版本不是 `shadow`/`rolled_back`（如直接从 `draft` 发布） |
| 409 | `publish_gate_failed` | 校验有 error / 双语缺翻 / `maturity=assisted` 但无合格评测 / 缺 `unverified_ack`；`details.gates` 给出哪条没过 |
| 422 | `high_risk_confirmation_required` | 高风险参数未确认（应带 `confirm_high_risk: true`） |
| 409 | `idempotency_conflict` | 同 Key 不同体 |
| 422 | `invalid_input` | `changelog` 缺语言、`eval_id` 指向不合格评测 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/versions/1.0.1/publish" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Idempotency-Key: publish-1.0.1" \
  -d '{"maturity":"shadow","changelog":{"zh":"夜间采样 3fps","en":"Night sampling 3fps"},
       "unverified_ack":true,"review_comment":"已看 diff"}'
```

**发布只改指针**：`ir_json` 不变（不可变版本），只写 `playbook_versions.status/maturity/published_at`
与 `playbook_live`（同事务）。**运行中的任务不受影响**（pin 语义，data-model §7.2）。

---

### 8.5 `POST /api/playbooks/{flow_id}/versions/{version}/rollback` — 回滚

**未实现（本 plan）**

> 路径里的 `{version}` 是**回滚目标**（要回到的版本），不是"当前版本"。

- **角色**：`admin`（`platform_admin`）；本租户 `tenant_admin` 只能回滚到**本租户**已发布过的版本
  （计划：`tenant_admin` 允许回滚本租户；跨租户仍 admin）
- **租户**：本租户；`details` 里不带其它租户信息
- **请求头**：`If-Match`（必填：当前 `playbook_live` 的 `published_hash` 的 `If-Match` 语义）、
  `Idempotency-Key`、`X-Panoptes-Client: web`。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "reason": "夜间 3fps 成本翻倍，先回 1.0.0",
  "confirmations": []
}
```

- **成功 `201`**：

```json
{
  "flow_id": "traffic.collision",
  "rolled_back_to": "1.0.0",
  "from_version": "1.0.1",
  "status": "rolled_back",
  "maturity": "shadow",
  "semantic_hash": "9f2c…",
  "live": {"published_version": "1.0.0", "previous_version": "1.0.1", "shadow_version": ""},
  "affected": {"new_tasks_only": true, "running_tasks_unchanged": 3},
  "audit_id": "pba_01J…",
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `version` 格式非法 |
| 403 | `forbidden` | 非 admin（且非本租户 tenant_admin） |
| 404 | `not_found` | flow/目标版本不存在或跨租户 |
| 409 | `invalid_state_transition` | 目标版本从未 `published` / 目标是当前版本（没用） |
| 409 | `precondition_required` / `playbook_stale_draft` | `If-Match` 缺失/不符（live 指针被人改过） |
| 409 | `idempotency_conflict` | — |
| 422 | `invalid_input` | `reason` 空/超长 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/versions/1.0.0/rollback" \
  -H "Authorization: Bearer $TOKEN" -H 'If-Match: "b71e…"' \
  -H "Content-Type: application/json" -d '{"reason":"夜间成本翻倍"}'
```

**回滚语义**：只移动 `playbook_live.published_version`；`1.0.1` 的 `status` 变 `rolled_back`
（内容仍可读、可重新发布）；**运行中任务保持原 pin**（`running_tasks_unchanged` 如实给数）。

---

### 8.6 `POST /api/playbooks/{flow_id}/versions/{version}/shadow` — 进入影子模式

**未实现（本 plan）**

- **角色**：`reviewer`（与 plan §10 #21 对齐：影子开关属评审动作）
- **租户**：本租户
- **请求头**：`If-Match`（必填）、`Idempotency-Key`、`X-Panoptes-Client: web`。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "duration_s": 0,
  "release_note": {"zh": "影子跑 24h，只记差异", "en": "Shadow for 24h, diff only"},
  "apply_to_versions": ["1.0.1"]
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `duration_s` | 否 | `0` = 手动结束；>0 到期自动退出（计划任务） |
| `release_note` | 是 | `{zh,en}` |
| `apply_to_versions` | 否 | 默认 `[version]`；一次只能影子一个版本 |

- **成功 `201`**：

```json
{
  "flow_id": "traffic.collision",
  "shadow_version": "1.0.1",
  "published_version": "1.0.0",
  "status": "shadow",
  "started_at": "2026-11-04T12:05:00+08:00",
  "ends_at": null,
  "effect": {"production_output_changed": false, "diffs_recorded_only": true},
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `duration_s` 越界（0 或 60–604800） |
| 403 | `forbidden` | 非 reviewer |
| 404 | `not_found` | flow/version 不存在或跨租户 |
| 409 | `preflight_failed` | 版本未通过 validate / 未 dry-run（`details.issues`） |
| 409 | `shadow_conflict` | 已有另一个版本在影子（先退出） |
| 409 | `precondition_required` / `playbook_stale_draft` | `If-Match` |
| 422 | `invalid_input` | `release_note` 缺语言 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/versions/1.0.1/shadow" \
  -H "Authorization: Bearer $TOKEN" -H 'If-Match: "b71e…"' \
  -H "Content-Type: application/json" \
  -d '{"release_note":{"zh":"影子跑 24h","en":"Shadow for 24h"}}'
```

**影子铁律**：与生产的差异**只记录**，不改变生产输出（SC-012）；
每条差异必须能追到 `node_id` 与证据（写 `recipe_runs.deviations_json` 或 `playbook_audit.detail_json`）。

---

## 9. 运行（RunTrace）

### 9.1 `POST /api/playbooks/{flow_id}/runs` — 发起运行

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：`video_id` 必须本租户；写入 `recipe_runs` 带 `tenant_id + user_id`
- **请求头**：`Content-Type: application/json`、`Idempotency-Key`（**强烈建议**：会花钱）、
  `X-Panoptes-Client: web`（Cookie 写）、`confirm_high_risk: true`（放宽预算/高风险参数时，§7.0.7）。
- **查询参数**：`lang`。
- **请求体**：

```json
{
  "version": "",
  "face": "pipeline",
  "video_id": "v_12b77175b49fe537",
  "time_range": {"start_s": 0, "end_s": 19.29},
  "inputs": {},
  "params": {"fps": 2},
  "task_id": "",
  "eval_run_id": "",
  "dry_run": false
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `version` | 否 | 默认 `playbook_live.published_version`；没有则最新草稿（响应 `pinned.version` 明示） |
| `face` | 否 | `pipeline`(默认)\|`workflow`\|`agent`；`agent` 时 `claim_ceiling` 强制降为 `suspected` |
| `video_id` | 是 | 本租户视频；缺失 → 422 |
| `time_range` | 否 | 默认全片；越界 → 422 |
| `inputs` | 否 | 覆盖流程输入 |
| `params` | 否 | 仅允许覆盖节点 `params` 已存在的键（同 harness 规则） |
| `task_id` | 否 | 关联既有分析任务（复用产物，不重复跑） |
| `eval_run_id` | 否 | 评测内部用；手动调用应留空（403 `internal_only`） |
| `dry_run` | 否 | `true` = 只排程不执行（等价 §5.3，返回 `run_id` 但不落执行） |

- **成功 `202`**：

```json
{
  "run_id": "run_01JABCDE",
  "task_id": "",
  "status": "queued",
  "pinned": {
    "flow_id": "traffic.collision",
    "version": "1.0.1",
    "ir_hash": "b71e…",
    "claim_ceiling": "confirmed",
    "effective_claim_ceiling": "confirmed",
    "face": "pipeline",
    "pack_id": "traffic"
  },
  "budget": {"max_cost_usd": 1.0, "max_wall_s": 600.0, "max_frames": 200, "max_calls": 40},
  "estimated": {"cost_usd": 0.0, "wall_s": 240.0, "frames": 200, "calls": 0},
  "events_url": "/api/playbooks/traffic.collision/runs/run_01JABCDE/events",
  "poll_after_ms": 1000,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `face`/`time_range` 格式非法 |
| 403 | `forbidden` / `internal_only` | 无权跑该版本；`eval_run_id` 由内部接口用 |
| 404 | `not_found` | flow/version/video 不存在或跨租户（同形） |
| 409 | `idempotency_conflict` | 同 Key 不同体 |
| 409 | `budget_exceeded` | 估算超出租户额度 |
| 422 | `invalid_input` | 缺 `video_id`；`time_range` 越界；`params` 试图新增键；版本未通过 validate |
| 422 | `capability_gap` | 版本含 `unavailable` 节点且 `on_failure=stop`（`details.gaps[]` + 替代路径） |
| 429 | `rate_limited` | 重活桶 |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/runs" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -H "Idempotency-Key: run-20261104-001" \
  -d '{"video_id":"v_12b77175b49fe537","face":"pipeline"}'
```

**pin 是硬约束**：响应必须回显 `pinned`，前端在任务页展示「本次用的版本」；
运行开始后发布/回滚都不改变它（data-model §7.2）。

---

### 9.2 `GET /api/playbooks/{flow_id}/runs` — 运行列表

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：**内容级**（`tenant_id + user_id`）：只列自己的运行
- **请求头**：`Authorization`/Cookie
- **查询参数**：`status`、`face`、`version`、`eval_run_id`、`since`（ISO 时间）、
  `sort`(`started_desc` 默认)、`limit`/`cursor`、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "flow_id": "traffic.collision",
  "items": [
    {
      "run_id": "run_01JABCDE",
      "task_id": "",
      "status": "degraded",
      "face": "pipeline",
      "version": "1.0.1",
      "ir_hash": "b71e…",
      "claim_ceiling": "confirmed",
      "effective_claim_ceiling": "confirmed",
      "video_id": "v_12b77175b49fe537",
      "started_at": "2026-11-04T12:10:00+08:00",
      "ended_at": "2026-11-04T12:14:00+08:00",
      "cost_usd": 0.0,
      "frames": 200,
      "degraded_nodes": ["skill"],
      "deviations": 0,
      "claims": {"confirmed": 0, "suspected": 1, "observation": 2}
    }
  ],
  "next_cursor": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `status`/`face`/`sort`/`since` 非法；`limit` 越界 |
| 400 | `invalid_cursor` | cursor 非法 |
| 403 | — | 不适用（读端点） |
| 404 | `not_found` | flow 不存在/跨租户 |
| 409 | — | 不适用 |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/runs?status=degraded&limit=10" \
  -H "Authorization: Bearer $TOKEN"
```

---

### 9.3 `GET /api/playbooks/{flow_id}/runs/{run_id}` — 运行详情（trace）

**未实现（本 plan）**

- **角色**：`operator`（仅本人运行；别人的 → 404 同形）
- **租户**：内容级
- **请求头**：`Authorization`/Cookie
- **查询参数**：`include_events`（默认 `false`：事件用 `/events` 单独拉）、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "run_id": "run_01JABCDE",
  "flow_id": "traffic.collision",
  "pinned": {"version": "1.0.1", "ir_hash": "b71e…", "claim_ceiling": "confirmed", "face": "pipeline"},
  "status": "degraded",
  "started_at": "2026-11-04T12:10:00+08:00",
  "ended_at": "2026-11-04T12:14:00+08:00",
  "budget": {"max_cost_usd": 1.0, "max_wall_s": 600.0, "max_frames": 200, "max_calls": 40},
  "budget_used": {"cost_usd": 0.0, "wall_s": 231.4, "frames": 200, "calls": 0},
  "node_results": [
    {"node_id": "input", "node_type": "video.input", "status": "succeeded",
     "latency_ms": 12, "cost_usd": 0.0, "frames": 0, "output_keys": ["video"], "error": ""},
    {"node_id": "skill", "node_type": "skill.traffic", "status": "degraded",
     "latency_ms": 210330, "cost_usd": 0.0, "frames": 200, "output_keys": ["coverage", "events"],
     "error": "handler_missing"}
  ],
  "coverage": {
    "time_ranges": [{"start_s": 0.0, "end_s": 19.29}],
    "fine_ratio": 0.0,
    "index_only": false,
    "unwatched": [],
    "scope": "full_video",
    "source": "measurement"
  },
  "claims": [
    {"claim_id": "cl_1", "kind": "collision", "status": "suspected", "node_id": "claim",
     "evidence": {"frames": [], "measurement": null, "model_quote": ""},
     "rationale_zh": "测量未给出有效间隙", "rationale_en": "Measurement gave no valid gap"}
  ],
  "degradations": [{"node_id": "skill", "code": "handler_missing",
                    "impact": "degrade", "report_to": "report"}],
  "deviations": [],
  "plan": null,
  "eval_run_id": "",
  "artifacts": {"report_id": "", "annotated_video": ""},
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `include_events` 非法 |
| 403 | — | 不用 403（他人运行走 404） |
| 404 | `not_found` | run/flow 不存在、不属于本人、或 flow 不匹配（同形） |
| 409 | — | 不适用 |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/runs/run_01JABCDE" \
  -H "Authorization: Bearer $TOKEN"
```

**三视图共享一份数据**（spec US6）：作者图、值班状态、审计 trace 都读这个响应 + `/events`；
`unwatched` 必须列出未看区间（FR-026），空数组表示真的全覆盖（不是"没算"）。

---

### 9.4 `GET /api/playbooks/{flow_id}/runs/{run_id}/events` — trace 事件（SSE **仅**显式请求）

**未实现（本 plan）**

- **角色**：`operator`（本人）
- **租户**：内容级
- **请求头**：

| 头 | 作用 |
|---|---|
| `Accept: text/event-stream` | **显式**要流；只有这种情况返回 SSE |
| `Accept: */*` 或 `application/json` | 返回 JSON 快照（**默认分支**） |
| `Last-Event-ID` | 续传游标（SSE） |
| `Authorization` / Cookie | 鉴权 |

- **查询参数**：`after_seq`（或 `after`，默认 0）、`limit`（默认 200，上限 500）、`types`（逗号分隔，可过滤）、`lang`。
- **请求体**：无

**成功 `200 application/json`（快照，默认）**：

```json
{
  "run_id": "run_01JABCDE",
  "items": [
    {"event_id": "evt_1", "seq": 1, "type": "node.started", "round_index": null,
     "payload": {"node_id": "input", "node_type": "video.input", "status": "running"},
     "created_at": "2026-11-04T12:10:00+08:00"},
    {"event_id": "evt_2", "seq": 2, "type": "node.finished",
     "payload": {"node_id": "input", "status": "ok", "latency_ms": 12},
     "created_at": "2026-11-04T12:10:00+08:00"},
    {"event_id": "evt_9", "seq": 9, "type": "flow.finished",
     "payload": {"status": "degraded", "ir_hash": "b71e…", "cost": 0.0,
                 "unwatched_ranges": []},
     "created_at": "2026-11-04T12:14:00+08:00"}
  ],
  "next_after_seq": 9,
  "execution_status": "degraded",
  "terminal": true,
  "face": "pipeline",
  "lang": "zh"
}
```

**成功 `200 text/event-stream`（仅显式 `Accept`）**：

```text
id: 1
event: node.started
data: {"seq":1,"type":"node.started","payload":{"node_id":"input","status":"running"}}

: heartbeat

id: 9
event: flow.finished
data: {"seq":9,"type":"flow.finished","payload":{"status":"degraded","ir_hash":"b71e…"}}
```

响应头：`Cache-Control: no-store`、`X-Accel-Buffering: no`。
流在 `flow.finished` / `run_cancelled` / `run_failed` 后**主动结束**；无新事件时每 5s 发 `: heartbeat`。

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `after_seq` 非整数、`types` 含未知类型 |
| 403 | — | 不用 403（他人运行 404） |
| 404 | `not_found` | run 不存在/不属于本人/flow 不匹配 |
| 409 | — | 不适用 |
| 422 | `not_acceptable` | `types` 过滤后为空（改成返回空 `items` 更友好，见下） |
| 429 | `rate_limited` | 事件流不加读豁免时会打到 429（**计划**加入豁免清单） |

- **示例**：

```bash
# 快照（默认，安全）
curl -s "$BASE/api/playbooks/traffic.collision/runs/run_01JABCDE/events?after_seq=0" \
  -H "Authorization: Bearer $TOKEN"

# 显式 SSE
curl -N "$BASE/api/playbooks/traffic.collision/runs/run_01JABCDE/events" \
  -H "Authorization: Bearer $TOKEN" -H "Accept: text/event-stream"
```

> **这条规则是血泪教训**：`/api/agent/runs/{id}/events` 曾因为浏览器 `fetch` 默认
> `Accept: */*` 落到流分支，拿到永不结束的 SSE，导致推理工作台空白（2026-11-01 修复）。
> Playbook 必须一开始就按「**只有显式 Accept 才开流**」实现，且 `types` 过滤无结果时返回
> `items: []` + `terminal` 字段，而不是 422。

**事件目录**（`plan_recorded / node.started / node.finished / node.degraded / plan_executed /
plan_revised / deviation / flow.finished / eval.*`）的 payload、顺序与可回放要求见
[data-model.md §6](../data-model.md)。

---

### 9.5 `POST /api/playbooks/{flow_id}/runs/{run_id}/cancel` — 取消运行

**未实现（本 plan）**

- **角色**：`operator`（本人运行）
- **租户**：内容级
- **请求头**：`Idempotency-Key`（建议）、`X-Panoptes-Client: web`（Cookie 写）
- **查询参数**：`lang`
- **请求体**：

```json
{"reason": "选错视频了"}
```

- **成功 `202`**：

```json
{
  "run_id": "run_01JABCDE",
  "status": "canceled",
  "cancelled_at": "2026-11-04T12:12:00+08:00",
  "kept": {"completed_nodes": ["input", "scope", "skill"], "deterministic_results_kept": true},
  "billed": {"model_calls_started": 0, "cost_usd": 0.0},
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | — |
| 403 | `forbidden` | 非本人 |
| 404 | `not_found` | run 不存在/跨租户/flow 不匹配 |
| 409 | `run_not_cancellable` | 已终态（`succeeded/degraded/failed/canceled`）；`details.status` |
| 422 | `invalid_input` | `reason` 超长 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/runs/run_01JABCDE/cancel" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"reason":"选错视频"}'
```

**取消语义（FR-020）**：不再安排新调用；已完成的确定性结果**保留**（`kept`）；
已开始的模型调用**计费并记录**（`billed`，不得写成 0 来"美化"）。

---

## 10. 数据集与评测

### 10.1 `GET /api/playbooks/datasets` — 数据集列表

**未实现（本 plan）**

- **角色**：`operator`
- **租户**：`tenant_id`（配置级）；样本计数只统计本租户
- **请求头**：`Authorization`/Cookie
- **查询参数**：`flow_id`、`pack_id`、`status`(`draft\|ready\|archived`)、`has_gt`(bool)、`limit`/`cursor`、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "items": [
    {
      "dataset_id": "pbd_01JABC",
      "name": "rail_19s_positive",
      "pack_id": "rail_intrusion",
      "flow_id": "rail_intrusion.watch",
      "status": "ready",
      "gt_ref": "",
      "has_gt": false,
      "sample_count": {"total": 12, "positive": 6, "hard_negative": 4, "boundary": 2},
      "created_by": "alice",
      "created_at": "2026-11-03T20:00:00+08:00",
      "updated_at": "2026-11-04T09:00:00+08:00",
      "archived_at": null
    }
  ],
  "next_cursor": null,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `status`/`has_gt` 非法 |
| 403 | — | 不适用（读端点） |
| 404 | — | 不适用（集合端点；`flow_id` 过滤不存在时返回空列表） |
| 409 | — | 不适用 |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/datasets?flow_id=rail_intrusion.watch" -H "Authorization: Bearer $TOKEN"
```

> `has_gt=false` 的数据集只能产出「未验证」评测（`unverified=1`），前端不得显示通过率。

---

### 10.2 `POST /api/playbooks/{flow_id}/evals` — 发起评测

**未实现（本 plan）**

- **角色**：`author`
- **租户**：数据集必须本租户；评测按内容级归属（`tenant_id + user_id`）
- **请求头**：`Content-Type: application/json`、`Idempotency-Key`（会花钱）、
  `X-Panoptes-Client: web`（Cookie 写）
- **查询参数**：`lang`
- **请求体**：

```json
{
  "dataset_id": "pbd_01JABC",
  "version": "1.0.1",
  "limit": 20,
  "allow_unverified": true,
  "params": {}
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `dataset_id` | 是 | 本租户数据集；`archived` → 409 |
| `version` | 否 | 默认 `published`，无则最新草稿；**pin** 进 `playbook_eval_runs` |
| `limit` | 否 | 1–200，默认 50；超样本数按实际 |
| `allow_unverified` | 否 | `false`（默认）时，`gt_ref=''` → 422 `insufficient_gt` |
| `params` | 否 | 覆盖节点参数（同 run 规则） |

- **成功 `202`**：

```json
{
  "eval_id": "pbe_01JABC",
  "flow_id": "traffic.collision",
  "dataset_id": "pbd_01JABC",
  "status": "queued",
  "pinned": {"version": "1.0.1", "ir_hash": "b71e…", "claim_ceiling": "confirmed"},
  "sample_total": 20,
  "unverified": false,
  "poll_after_ms": 1500,
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `limit` 越界 |
| 403 | `forbidden` | 非 author |
| 404 | `not_found` | dataset/flow/version 不存在或跨租户（同形） |
| 409 | `invalid_state_transition` | 数据集 `archived` |
| 409 | `eval_in_flight` | 同 dataset+version 已有未终态评测 |
| 409 | `idempotency_conflict` | — |
| 422 | `insufficient_gt` | `gt_ref=''` 且 `allow_unverified=false`（"没有 GT 不等于通过"） |
| 422 | `invalid_input` | 数据集为空（样本数 0） |
| 429 | `rate_limited` | 重活桶 |

- **示例**：

```bash
curl -s -X POST "$BASE/api/playbooks/traffic.collision/evals" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"dataset_id":"pbd_01JABC","version":"1.0.1","allow_unverified":true}'
```

---

### 10.3 `GET /api/playbooks/{flow_id}/evals/{eval_id}` — 评测详情

**未实现（本 plan）**

- **角色**：`operator`（仅本人发起；他人 → 404）
- **租户**：内容级
- **请求头**：`Authorization`/Cookie
- **查询参数**：`include_samples`（默认 `true`）、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "eval": {
    "eval_id": "pbe_01JABC",
    "flow_id": "traffic.collision",
    "dataset_id": "pbd_01JABC",
    "version": "1.0.1",
    "ir_hash": "b71e…",
    "status": "succeeded",
    "unverified": false,
    "sample_total": 20,
    "sample_done": 20,
    "metrics": {
      "accuracy": null,
      "recall": 0.83,
      "false_positive": 0.1,
      "coverage": {"duration_ratio": 1.0, "fine_ratio": 0.0},
      "cost_usd": 0.0,
      "latency_s": 214.0,
      "by_group": {"positive": 6, "hard_negative": 4, "boundary": 2},
      "skipped": 0,
      "degraded": 3
    },
    "started_at": "2026-11-04T12:20:00+08:00",
    "ended_at": "2026-11-04T12:24:00+08:00"
  },
  "samples": [
    {"sample_id": "pbs_1", "status": "ok", "claim_level": "suspected",
     "run_id": "run_01J…", "latency_ms": 12000, "cost_usd": 0.0, "degraded": false}
  ],
  "statement_zh": "20 个样本全部跑完；accuracy 未给出（无 GT 指标定义）；recall 0.83 为样本级口径。",
  "statement_en": "All 20 samples completed; accuracy withheld (no GT metric definition); recall 0.83 is sample-level.",
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `include_samples` 非法 |
| 403 | — | 不适用（读端点；他人评测走 404 同形） |
| 404 | `not_found` | eval/flow 不存在或跨租户 |
| 409 | — | 不适用（未完成也能读，status 仍是 `running`） |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/evals/pbe_01JABC" -H "Authorization: Bearer $TOKEN"
```

**诚实性硬约束**：`accuracy` 无定义时必须 `null`，**不得**用 `recall` 冒充；
`unverified=true` 时 `statement_zh/en` 必须明说「未验证」，且 `metrics` 不得给准确率。

---

### 10.4 `GET /api/playbooks/{flow_id}/evals/{eval_id}/samples/{sample_id}` — 逐样本下钻

**未实现（本 plan）**

- **角色**：`operator`（仅本人评测）
- **租户**：内容级（`eval_id` 必须属于本人；`sample_id` 必须在 `eval_id` 内）
- **请求头**：`Authorization`/Cookie
- **查询参数**：`include_trace`（默认 `true`：指向该样本运行的事件 URL）、`lang`。
- **请求体**：无
- **成功 `200`**：

```json
{
  "eval_id": "pbe_01JABC",
  "sample": {
    "sample_id": "pbs_1",
    "video_id": "v_12b77175b49fe537",
    "group_kind": "positive",
    "time_range": {"start_s": 0.0, "end_s": 19.29},
    "expected": {"event_count": 2, "claim_level": "suspected"},
    "label_source": "manual"
  },
  "result": {
    "status": "ok",
    "claim_level": "suspected",
    "run_id": "run_01J…",
    "error_code": "",
    "degraded": false,
    "latency_ms": 12000,
    "cost_usd": 0.0,
    "metrics": {"event_recall": 1.0, "false_events": 0, "claim_match": true}
  },
  "diff": {
    "expected": {"event_count": 2},
    "actual": {"event_count": 2},
    "explain_zh": "事件数与预期一致；结论等级 suspected 未越级。",
    "explain_en": "Event count matches expectation; claim level suspected does not overclaim."
  },
  "trace": {"events_url": "/api/playbooks/traffic.collision/runs/run_01J…/events", "run_id": "run_01J…"},
  "lang": "zh"
}
```

- **错误**：

| HTTP | code | 触发 |
|---|---|---|
| 400 | `validation_failed` | `include_trace` 非法 |
| 404 | `not_found` | eval/sample 不存在、样本不属于该评测、跨租户（同形） |
| 409 | — | 不适用 |
| 422 | — | 不适用 |
| 429 | `rate_limited` | — |

- **示例**：

```bash
curl -s "$BASE/api/playbooks/traffic.collision/evals/pbe_01JABC/samples/pbs_1" \
  -H "Authorization: Bearer $TOKEN"
```

**下钻要求**（spec US6 / design §3.4）：必须能一路点到 `run_id` → 事件 → 帧区间；
`explain_zh/en` 必须解释「为什么算过/没过」，不得只给布尔值。

---

## 11. 错误码总表（本前缀新增）

| code | HTTP | 何时 | 备注 |
|---|---|---|---|
| `not_found` | 404 | 对象不存在/跨租户/他人作业与运行 | **复用既有码**（同形 404） |
| `forbidden` | 403 | 角色不足 | 复用；`details.required_role` |
| `admin_only` | 403 | 仅 `platform_admin` 的动作 | 复用（`app.py::admin_of`） |
| `builtin_readonly` | 403 | 写内置 IR | **新增** |
| `validation_failed` | 400 | 查询/路径参数非法 | 复用 |
| `invalid_cursor` | 400 | cursor 非法 | 复用 |
| `invalid_input` | 422 | 请求体语义非法 | 复用 |
| `invalid_patch` | 422 | harness 补丁非法/整体拒绝 | 新增（023 已有同名 `PatchError` 语义，可复用 code） |
| `unsupported_variant` | 422 | 变体路径不在白名单 | 新增 |
| `model_not_configured` | 422 | 无模型档案 | 复用 |
| `capability_gap` | 422 | 能力缺口（缺节点/全不可映射） | 复用（`details.alternatives`） |
| `insufficient_gt` | 422 | 数据集无 GT 且未 ack | 新增 |
| `idempotency_conflict` | 409 | 同 Key 不同体 | 复用 |
| `idempotency_key_invalid` | 422 | Key 非法 | 复用 |
| `precondition_required` | 409 | 缺 `If-Match` | 新增 |
| `playbook_stale_draft` | 409 | `If-Match` 不符 | 新增 |
| `version_not_increasing` | 409 | 版本号不递增 | 新增 |
| `invalid_state_transition` | 409 | 状态机不允许的迁移 | 新增 |
| `publish_gate_failed` | 409 | 发布门禁未过 | 新增（`details.gates`） |
| `high_risk_confirmation_required` | 422 | 高风险参数未确认 | 新增（`details.confirmations`） |
| `playbook_exists` | 409 | 同租户 flow 已存在 | 新增 |
| `job_in_flight` | 409 | 同用户同 flow 已有未终态作业 | 新增 |
| `job_not_applicable` | 409 | 作业不可应用（版本过期/状态不对） | 新增 |
| `job_expired` | 409 | 作业超 TTL | 新增 |
| `job_already_applied` | 409 | 重复 apply **且** 请求版本与 `applied_version` 不同 | 新增 |
| `version_mismatch` | 409 | 请求 `version` 与作业 `proposed_version` 不一致 | 新增 |
| `job_not_cancellable` | 409 | 终态作业不能取消 | 新增 |
| `shadow_conflict` | 409 | 已有影子版本 | 新增 |
| `eval_in_flight` | 409 | 同数据集+版本已有评测 | 新增 |
| `run_not_cancellable` | 409 | 运行已终态 | 复用（`agent_api.py` 已用） |
| `internal_only` | 403 | `eval_run_id` 由内部用 | 新增 |
| `rate_limited` | 429 | 限流 | 复用（`Retry-After`） |
| `model_error` | 503 | 网关失败 | 复用 |
| `db_unavailable` | 503 | 库不可用 | 复用 |

**实现要求**：上表 `新增` 的 code **必须**同时补 `platform/messages.py::ERRORS`
的 zh/en 文案，否则 `t_error` 只回退到裸码（界面显示 `playbook_stale_draft` 而不是人话）。

---

## 12. CLI（`panoptes playbook`）

**未实现（本 plan）**

### 12.1 设计约束

- 与 `panoptes pack` 一致：**直连本地平台库**（`_cli_platform()`），不经 HTTP；
  审计仍写 `audit` + `playbook_audit` 两张表。
- 与其它子命令一致：argparse 二级子命令、`--json` 输出与 API 同形的 JSON、退出码
  `0` 成功 / `EXIT_USAGE` 用法错 / `1` 校验失败。
- 打印到 stdout 的人类可读摘要不得含密钥/端点口令；`--json` 走 `_print_json`。

### 12.2 命令

```bash
# 列表（内置 + 本租户）
panoptes playbook list [--pack PK] [--status draft|shadow|published|rolled_back|archived] [--json]

# 详情（默认：最新草稿；--version 指定）
panoptes playbook show FLOW_ID [--version V] [--view draft|published] [--graph] [--json]

# 校验（schema + SOP lint + 能力 + 双语）
panoptes playbook validate FLOW_ID [--version V] [--include-lint/--no-lint] [--json]
#   退出码：0 = publishable；1 = 有 error

# 零 token 预演
panoptes playbook dry-run FLOW_ID --video VIDEO [--version V] [--face pipeline|workflow|agent] \
  [--start-s S --end-s E] [--json]

# 运行（默认 pin 已发布版本，没有则最新草稿）
panoptes playbook run FLOW_ID --video VIDEO [--version V] [--face ...] \
  [--start-s S --end-s E] [--wait] [--json]

# 发布（需先 validate 通过 + dry-run 通过；无 GT 时必须 --ack-unverified）
panoptes playbook publish FLOW_ID --version V --maturity shadow|assisted|auto \
  [--eval-id EVAL_ID] [--changelog-zh TEXT --changelog-en TEXT] [--ack-unverified] \
  [--confirm TOKEN] [--json]

# 回滚（只影响新任务）
panoptes playbook rollback FLOW_ID --to V [--reason TEXT] [--json]
```

### 12.3 与 API 的对应

| CLI | HTTP | 差异 |
|---|---|---|
| `list` | `GET /api/playbooks` | 无 |
| `show` | `GET /api/playbooks/{flow_id}` | `--graph` 打印 ASCII 分层图 |
| `validate` | `POST …/validate` | 退出码承载 publishable |
| `dry-run` | `POST …/dry-run` | 打印估算与 `blocked[]` |
| `run` | `POST …/runs` | `--wait` 轮询 `/events` 到 `terminal:true`；**不得**把 `terminal:false` 当成功 |
| `publish` | `POST …/versions/{v}/publish` | `--ack-unverified` ↔ `unverified_ack` |
| `rollback` | `POST …/versions/{v}/rollback` | 无 |

### 12.4 示例

```bash
# 校验 6 个内置包（CI 用；任何 error → 非 0 退出）
for f in traffic road_debris wrong_way flow_stats zone_intrusion rail_intrusion; do
  panoptes playbook validate "$f" --json > /tmp/validate_$f.json || exit 1
done

# 跑一段真实视频并等终态
panoptes playbook run traffic.collision --video v_12b77175b49fe537 --start-s 0 --end-s 19.29 --wait
```

**不做**：CLI 不提供 `harness`（一句话改 IR 是交互式 + 模型调用，不适合 CI）、不提供跨租户操作。

---

## 13. 与 023 recipes API 的关系

### 13.1 复用什么

| 维度 | 复用 | 说明 |
|---|---|---|
| 事件读取协议 | **复用** | 同一 `Accept` 规则（只有显式 `text/event-stream` 才开流）、同一 JSON 快照形状（`items/next_after_seq/terminal`）、同一 `Last-Event-ID`/`after_seq` 续传语义 |
| 图投影形状 | **复用** | `graph.nodes[{id,use,label,when,checkpoint,on_failure,on_failure_label,depth}]` + `graph.edges[{from,to,label}]`，来自 `agent/recipes/graph.py::to_graph`；前端画布不改渲染器 |
| 补丁 op 词汇 | **复用** | `rename/set/add/remove/reorder` 同名同类；**整体失败不半应用**（`recipes/patch.py` 的 `PatchError` 语义） |
| 降级/失败词汇 | **复用** | `degradations`、`unavailable`、`not_found`、`timeout`、`parse_error`、`budget_exceeded` 不改名 |
| 幂等与限流 | **复用** | `platform/idempotency.py`、会话桶/Key 桶 |
| 运行观测面 | **复用** | 写同一张 `recipe_runs`/`recipe_steps`（V21 增列），不建第二套运行表 |

### 13.2 **不**复用什么（以及为什么）

| 023 端点 | 为什么 Playbook 不能直接用 |
|---|---|
| `POST /api/recipes/{id}/graph/apply` | 写的是 **`var/recipe_overrides/<tenant>/<recipe_id>.json` 文件**：没有版本、没有证据契约、没有发布门禁、没有 before/after 审计；多副本下文件不共享 → 运行结果不一致。Playbook 必须落 DB 版本 |
| `POST /api/recipes/{id}/graph/ask` | **只预览**：不落作业、无 dry-run 阶段、无高风险确认、无 `expires_at`、模型失败直接 422 而非可重试作业。Playbook 用 harness job（异步四阶段） |
| `DELETE /api/recipes/{id}/override` | 只是删覆盖文件；Playbook 没有"删覆盖"概念（回滚是移动 `playbook_live`，版本不可删） |
| `GET /api/recipes` / `{id}/graph` | 读可以借鉴，但字段语义不同（`RecipeSpec` 没有 `evidence_contract`/`claim_ceiling`/`applicable_scenes`/`model_policy`） |
| 023 的图编辑写入 | **无角色门禁**：`/api/recipes/*` 只做 `principal_of`，任何登录用户都能改 overrides（data-model §9 C-16）。Playbook 写接口必须按 §1.3 加角色 |

### 13.3 Recipe → Playbook 字段映射（给 015 §13.2「从 RecipeSpec 导入」用）

| Recipe 字段 | Playbook 字段 | 差异 / 迁移动作 |
|---|---|---|
| `recipe_id`（3 段：`a.b.c`） | `flow_id`（**2 段**：`a.b`） | **不兼容**：正则不同（`recipes/schema.py` vs `playbooks/schema.py`）；导入必须重命名，失败码 `invalid_flow_id` |
| `steps[].use` | `nodes[].type` | 语义相同（都是注册表名），需过节点注册表校验 |
| `steps[].needs` | `nodes[].needs` | 相同 |
| `steps[].when` | `nodes[].when` | 相同 |
| `steps[].params` | `nodes[].params` | 相同（Playbook 多一个 `label` 一等字段） |
| `steps[].budget`（自由 dict） | `nodes[].budgets`（`Budget` 四必填） | 类型更强；导入要补默认值，否则 422 |
| `steps[].checkpoint` | `nodes[].checkpoint` | 相同（Playbook 的执行器当前**不中断**） |
| `steps[].on_failure`（无 `report_to`） | `nodes[].on_failure`（`report_to` 必填） | 导入必须补 `report_to`，否则 lint error |
| `spec.checkpoints: ["after:<step>"]` | 无对应 | Recipe 的 spec 级 checkpoints 是冗余索引，丢弃 |
| `spec.maturity` | `playbook_versions.maturity` | 移出版本内容（不进 `semantic_hash`） |
| `spec.on_failure`（dict） | 无 | Playbook 只支持节点级；导入时展开到节点 |
| 无 | `applicable_scenes` / `evidence_contract` / `claim_ceiling` / `monitoring` / `provenance` | **无法自动补齐** → 返回 `capability_gap`/`unmapped[]`，要求作者手写 |

**结论**：可以「读 Recipe 的图当起点」，但**不能**把 Recipe 当 Playbook 的存储或执行物；
导入是**一次性迁移动作**（产生新 flow_id + 新版本），不是双向同步。

---

## 14. 实现顺序与门禁（建议，供 tasks.md 回填）

| 阶段 | 内容 | 出口门禁 |
|---|---|---|
| A | V21 迁移 + `playbook_versions`/`playbook_live` 读写 + `GET /api/playbooks`、`GET /{flow_id}`、`GET /versions*` | 内置 6 个 flow 能读出来；`versions` 为空时 `persisted=false` 正确 |
| B | `validate`/`dry-run`/`PUT /draft`（乐观锁 + 门禁） | `If-Match` 三条路径（缺/错/对）都有契约测试 |
| C | `runs` + `events`（SSE/JSON 双分支）+ `cancel` | 事件流在 `flow.finished` 后主动结束；`Accept: */*` 走 JSON |
| D | harness（`instructions`/`jobs`/`apply`/`cancel`） | 补丁整体失败不半应用；重复 apply 409 |
| E | `publish`/`rollback`/`shadow` | 发布门禁覆盖「无 GT 不得 assisted/auto」；运行 pin 不受回滚影响 |
| F | datasets/evals | `gt_ref=''` → `insufficient_gt`；无准确率不编 |
| G | `synthesize`/`variants` + CLI | `unmapped_steps` 逐条有原因；CLI `validate` 退出码正确 |

**发布前后硬门禁（不接受"先合并后补"）**：
- 事件白名单（`run_events.EVENT_TYPES`）未扩 → 不得开 `/events`（否则 500）。
- `messages.ERRORS` 未补 → 不得上线新错误码（界面会显示裸码）。
- 路由顺序（§1.12）未测 → 不得上线（`/packs` 会被 `{flow_id}` 吃掉）。
- `publish_gate_failed` 未覆盖「无 GT」→ 不得宣称 maturity 达到 `assisted/auto`。

---

## 15. 事实冲突（与 [data-model.md §9](../data-model.md) 共用编号）

| 编号 | 与 API 契约相关的事实 | 本契约的处理 |
|---|---|---|
| **C-01** | 029 `PackManifestV2` 无 `playbook_ref`/`agent_policy_ref` | §4.2 字段留着但必须回 `""`；`has_playbook` 由文件判定 |
| **C-04** | `/api/playbooks/*` 全部不存在 | 全文标「未实现（本 plan）」 |
| **C-08** | trace 白名单缺 `node.*`/`flow.finished`/`deviation`/`eval.*` | §9.4 依赖它；未扩白名单前该端点不可上线 |
| **C-10** | 错误信封实测是嵌套 `{"error":{…}}`，非扁平 | §1.5 按实测写；扁平只在客户端适配 |
| **C-13** | 角色词表是 `platform_admin｜tenant_admin｜member`，而部分既有路由判断 `{platform_admin, admin, owner}`（只有 `platform_admin` 实际生效） | §1.3 按真实词表投影；`playbook:author` 授权是计划项 |
| **C-15** | 30 个端点包含 lead 补充的 `POST /api/playbooks` | 与 `plan.md` 的「30」口径一致（§3 表计数） |
| **C-16** | `/api/recipes/*` 没有任何角色门禁（任何登录用户可改 overrides） | Playbook 写接口一律按 §1.3 加角色；不得照抄 023 的鉴权 |
| **C-17** | 现有 429 只有会话桶（300/min）+ Key 桶；`/events` 不在读豁免清单里 | §1.11 计划：`/events`/`GET /{flow_id}` 加读豁免，重活端点单独桶 |
| **C-18** | tasks.md 的端点覆盖不是 30/30 | tasks.md 2026-11-04 已补 T061–T097（V21 全表、路由骨架、读端点、validate/dry-run、harness、evals、publish/rollback/shadow、`POST .../runs` pin= T088）。仍**没有显式任务**：`POST /api/playbooks`（创建）、`PUT …/draft`（保存 + 乐观锁）、`GET …/diff`、`POST …/synthesize`、`POST …/variants`、`runs` 的列表/详情/events/cancel、以及 `panoptes playbook` CLI 七子命令 | 建议 lead 在 tasks.md 补 7 条（每条对应一组端点）；本文档不自行编号，避免与 T061–T097 冲突 |

---

*配套文件：`../spec.md`（FR-001..045 / SC-001..012）、`../plan.md`、`../data-model.md`、
`../contracts/packflow.schema.json`、`../contracts/node-descriptor.schema.json`。*
