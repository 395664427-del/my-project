# 007 API 契约增量

所有错误保持 003 形状：`{"error":{code,message,request_id,lang}}`；跨用户资源一律 `404 not_found`。

## 游客令牌

### `POST /api/admin/guest-tokens`（platform_admin）
请求：`{"label": "客户演示", "ttl_hours": 24}`
响应 201：
```json
{"ok": true, "token": "pg_...", "guest": {"id": "...", "label": "...", "expires_at": "...",
 "login_url": "/web/login.html?guest=pg_...", "status": "active"}}
```
完整 `token` 只在此响应出现一次。

### `GET /api/admin/guest-tokens`
响应：`{"tokens":[{id,label,username,tenant_id,created_at,expires_at,used_at,revoked_at,status}]}`
`status` ∈ `active|used|expired|revoked`。

### `POST /api/admin/guest-tokens/{id}/revoke`
响应：`{"ok": true, "token": {...}}`

### `POST /api/auth/guest`
请求：`{"token": "pg_..."}`
响应 200：与 `/api/auth/login` 同形状（`token/expires_at/user/tenant/lang`）。
失败一律 401 `guest_token_invalid`（不区分已用/过期/吊销）。

## 模型档案

档案视图（掩码，永不含 api_key）：
```json
{"id":"mp_...","scope":"user","name":"我的 DeepSeek","preset":"custom","label":"...",
 "base_url":"https://...","api_key_hint":"…1234","models":["..."],
 "fast_model":"...","strong_model":"...","vision":true,"vision_ok":false,
 "tested_at":"","tested_models":[],"is_default":true,"enabled":true,
 "updated_at":"..."}
```

### `GET /api/model/profiles`
响应：`{"profiles":[档案...],"active_id":"mp_...","system":档案|null,
"gate":{"require_vision_test":true,"can_submit_analyze":false,"reason":"model_not_verified"}}`
平台管理员可加 `?scope=system` 取系统档案列表。

### `POST /api/model/profiles`
请求：`{name?, preset, base_url, kind?, api_key, models[], fast_model, strong_model, vision?}`
响应 201：`{"profile":档案}`。首份档案自动成为默认；`vision_ok=false` 直到测试通过。

### `PUT /api/model/profiles/{id}`
同 POST 字段；`api_key` 省略 = 沿用已存 Key。改 base_url/模型/Key 会重置 `vision_ok`。
响应：`{"profile":档案}`

### `DELETE /api/model/profiles/{id}`
响应：`{"ok": true, "active_id": ""}`；删除默认后不自动信任其它未验证档案。

### `POST /api/model/profiles/{id}/test`
对快/强模型分别发起带图调用（同模型去重），会消耗少量 token。
响应：
```json
{"ok":true,"vision_ok":true,"tested_at":"...","models":[
 {"model":"...","ok":true,"probe":"vision","latency_ms":123,"reply":"..."}],
 "note":"..."}
```
任一模型失败则 `vision_ok=false`，档案不得用于 analyze。

### `POST /api/model/profiles/{id}/activate`
仅当 `vision_ok=true` 时成功；否则 409 `model_not_verified`。
响应：`{"ok":true,"active_id":"..."}`

## 任务

`POST /api/tasks` 与 `POST /api/conversations/{id}/messages` 新增可选字段 `model_profile_id`。
任务视图新增：`model_profile_id`。
analyze 且解析出的档案未验证 → 422 `model_not_verified`，不创建任务。

## 逐笔台账

### `GET /api/tasks/{id}/calls`
响应：
```json
{"calls":[{"seq":1,"ts":"...","stage":"P1","model":"...","prompt_version":"v-sweep@...",
 "window_start":0.0,"window_end":5.0,"fps":10,"frames":8,"cached":false,
 "input_tokens":1200,"output_tokens":40,"latency_s":3.2,"ok":true,
 "error":"","parse_failed":false}],
 "totals":{"calls":12,"input_tokens":34567,"output_tokens":890,"cached":3,"failed":1},
 "complete":true,"note":""}
```
`complete=false` 表示引擎中途退出、任务仍在运行或台账文件可能不完整（如实标注，不补造）。
任务 `running/queued` 时，服务端直接读取引擎正在追加的 `llm_calls.jsonl`，返回的条目带
`"live": true`；此时 `note` 明确说明是运行中台账，不是最终统计。跨用户/跨租户 404。

## 健康

`GET /api/health` 的 `capabilities` 增加 `"guest_tokens"`、`"model_profiles"`、`"token_ledger"`，并新增 `"email": false`。
