# API Contract: 在线视频运行时（Live）

**Date**: 2026-10-31 | **Spec**: [../spec.md](../spec.md) | **Schemas**: 同目录 `*.schema.json`

所有端点挂在既有 FastAPI 应用（`src/panoptes/platform/app.py` + 新 `live_api.py`），路径带 `/api` 前缀。
错误形状与平台既有契约一致：`{error: {code, message_zh, message_en, request_id}}`。

## 0. 通用约定

| 项 | 约定 |
|---|---|
| 鉴权 | 会话 Cookie / Bearer JWT；未登录 401 |
| 租户隔离 | 读写同时带 `tenant_id + user_id`（内容）或 `tenant_id`（配置）；跨租户/不存在 **同形 404** |
| 相机级权限 | `camera_acl` 未授权 → 404（不泄露存在性） |
| 语言 | `?lang=zh|en` 或 `Accept-Language`；文案成对 `_zh/_en` |
| 幂等 | `POST /api/live/events/{id}/ack`、`/reject` 支持 `Idempotency-Key` |
| 时间 | ISO-8601 UTC；秒数用浮点 |
| 分页 | `?limit=&cursor=`；`limit` 默认 50、上限 500 |
| 缓存 | 运行中状态 `Cache-Control: no-store` |

---

## 1. 站点与相机

### `POST /api/sites`
```json
{"name": "南门站", "timezone": "Asia/Shanghai", "geo": {"lat": 1.30, "lng": 103.85}}
→ 201 {"site_id": "st_01H...", "created_at": "2026-10-31T12:00:00Z"}
```

### `GET /api/sites` → `{"items":[{site_id,name,timezone,camera_count}]}`

### `POST /api/cameras`
```json
{
  "site_id": "st_01H...",
  "name": "站台黄线-东",
  "stream_kind": "rtsp",
  "stream_ref": "vault://cam/st_01H/east",
  "profile": {"width": 1920, "height": 1080, "fps": 25, "codec": "h264"}
}
→ 201 {"camera_id": "cam_01H...", "state": "offline"}
```
| 校验 | 行为 |
|---|---|
| 同租户 `stream_ref` 重复 | 409 `duplicate_stream` |
| `stream_ref` 含明文口令（`://user:pass@`） | 422 `credential_in_url` |
| 站点不存在/无权限 | 404 |

### `GET /api/cameras?site_id=&state=` → 列表（含 `health`, `last_seen_at`, `fps_actual`）

### `GET /api/cameras/{camera_id}` → 详情（含 `config_version`, `needs_recalibration`）

### `PATCH /api/cameras/{camera_id}/config`
写入新版本（不覆盖旧版本，`version+1`）：
```json
{
  "zones": [{"id":"platform_edge","name_zh":"站台临空区","name_en":"Platform edge",
             "polygon":[[100,400],[900,400],[900,900],[100,900]]}],
  "lines": [{"id":"gate_line","p1":[0,500],"p2":[1920,500],"allowed_dir":"down"}],
  "calibration": {"kind":"homography","H":[[...]],"note":"1m 标尺实测"},
  "thresholds": {"P02.dwell.min_s": 60, "P04.direction.tol_deg": 90}
}
→ 200 {"config_version": 3, "needs_recalibration": false}
```

### `GET /api/cameras/{camera_id}/state`
```json
{
  "health": "degraded", "reason_zh": "画面被遮挡", "reason_en": "view occluded",
  "last_frame_at": "2026-10-31T12:00:03Z", "clock_offset_ms": 12,
  "fps_actual": 4.8, "drop_ratio": 0.02, "decode_errors": 3
}
```

### `GET /api/cameras/{camera_id}/health` → `{ok: bool, checks:{stream,disk,clock,model}}`

### `GET /api/cameras/{camera_id}/live.mjpg`
MJPEG 预览流（2–5 fps）。需有效会话；`Content-Type: multipart/x-mixed-replace`。

---

## 2. 规则（Watch Rules）

### `POST /api/cameras/{camera_id}/rules`
```json
{"primitive_ids":["P02","P04"],"params":{"P02.min_dwell_s":10,"P04.tol_deg":90},"enabled":true}
→ 201 {"rule_id":"wr_01H...","version":1}
```

### `PATCH /api/live/rules/{rule_id}` → `{"version": 2}`（热更新，≤5 s 生效）
### `POST /api/live/rules/{rule_id}/dry-run`
用最近 10 分钟历史片段回放，不产生真实告警：
```json
{"window_s": 600} → {"would_fire": 7, "samples":[{"t":1730000000.0,"primitive":"P02","value":12.4}]}
```

---

## 3. 事件与告警

### `GET /api/live/events?camera_id=&type=&state=&from=&to=&limit=`
```json
{"items":[{
  "event_id":"evt_01H...","camera_id":"cam_01H...","event_type":"person_dwell",
  "capability_tier":"auto","severity":"high","state":"suspected",
  "t_start":1730000000.0,"t_end":1730000012.4,
  "summary_zh":"站台临空区滞留 12.4 秒","summary_en":"12.4s dwell at platform edge",
  "has_clip":true,"clip_ready":true,"alert_id":"alt_01H..."
}],"next_cursor":"..."}
```

### `GET /api/live/events/{event_id}` → 完整事件（含 `primitives[]`、`evidence`、`coverage`）

### `GET /api/live/events/{event_id}/clip?token=...`
短时签名令牌；`302` 到对象存储，或直接 200 流式返回。未授权 404。

### `POST /api/live/events/{event_id}/ack` → `{"alert_id":"...","status":"acknowledged"}`
### `POST /api/live/events/{event_id}/reject`
```json
{"reason":"legit_semantics","note":"工作人员"} 
→ {"status":"false_positive"}
```
**副作用**：`state=refuted`；同 `dedup_key` 进入静默期（默认 600 s）；**不再推送**。

### `GET /api/live/alerts?status=open&severity=high` → 告警队列（值班台用）

### `GET /api/live/stream`（SSE）
```
event: alert
data: {"alert_id":"alt_...","event_id":"evt_...","severity":"high","title_zh":"...","title_en":"..."}

event: camera
data: {"camera_id":"cam_...","health":"degraded","reason_zh":"..."}

event: heartbeat
data: {"ts":1730000000}
```
支持 `Last-Event-ID` 续传；断线重连由浏览器 EventSource 自动完成。

---

## 4. 覆盖率与成本

### `GET /api/live/coverage?camera_id=&date=2026-10-31`
```json
{"camera_id":"cam_...","date":"2026-10-31","observed_s":86400,"sampling":"5fps",
 "gaps":[{"from":"12:00:00","to":"12:04:00","reason":"stream_offline"}]}
```

### `GET /api/live/cost?date=2026-10-31`
```json
{"items":[{"camera_id":"cam_...","observation_bytes":172800000,"clip_bytes":94371840,
 "vlm_calls":18,"tokens_in":43200,"tokens_out":3600,"alerts":5,"events":7}]}
```

---

## 5. 错误码

| code | HTTP | 说明 |
|---|---|---|
| `unauthenticated` | 401 | 未登录 |
| `not_found` | 404 | 不存在或无权限（同形） |
| `duplicate_stream` | 409 | 同租户 stream_ref 重复 |
| `credential_in_url` | 422 | 流地址含明文口令 |
| `stream_unreachable` | 422 | 登记时探测失败（可 `force=true` 忽略） |
| `camera_degraded` | 409 | 相机非 online，规则/干跑需确认 |
| `clip_not_ready` | 409 | 片段仍在生成 |
| `budget_exceeded` | 429 | 租户 token/调用超限 |
| `conflict` | 409 | 同一事件被并发确认 |

---

## 6. 与既有 API 的关系

| 复用 | 说明 |
|---|---|
| `/api/alerts` | 告警状态机与转换表来自 `platform/alerts.py`；新增 `live_event_id` 外键 |
| `/api/videos/*` | 离线链路不变；live 事件可导出为"证据包"供离线深推理（019/020） |
| `/api/search` | 片段/事件可被检索索引（复用 `retrieval/`，后续规格） |
