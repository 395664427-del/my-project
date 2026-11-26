# 062 · 分片上传 API 契约（chunked-upload@1）

所有端点：会话 Cookie 鉴权 + `X-Panoptes-Client: web`（CSRF，写请求）；租户+用户双收窄；
跨用户/跨租户与不存在**同形 404** `not_found`。语言协商同平台（`?lang=` / Accept-Language）。

## 1. POST /api/videos/uploads — 发起

请求 JSON：`{"filename": "a.mp4", "total_size": 4294967296}`
（`chunk_size_mb` 可选，服务端钳制 4–64 MiB，缺省 8 MiB）。

校验顺序：filename 非空 → total_size>0 → `total_size ≤ max_upload_mb`（413 `upload_too_large`,
`limit_mb`）→ 配额预检 `used + total_size ≤ quota`（413 `storage_quota_exceeded`）→
活跃会话数 < 4（429 `too_many_uploads`）。init 同时惰性清理本人过期会话。

201：
```json
{"upload": {"id": "up_…", "chunk_size": 8388608, "total_chunks": 512,
            "received_chunks": [], "received_bytes": 0, "status": "uploading",
            "expires_at": "…Z"}}
```

## 2. PUT /api/videos/uploads/{id}/chunks/{index} — 传一片

Body：原始字节（`application/octet-stream`，非 multipart）。index 0-based。
- 不存在 / 跨用户 / 已完成或已放弃终态 → 404 `not_found`（同形）；
  已过期 → 410 `upload_session_expired`（显式可行动）。
- index 越界（≥ total_chunks）→ 422 `validation_failed`。
- 尺寸校验：非末片必须 == chunk_size；末片 == total_size − index×chunk_size；
  不符 → 422 `chunk_size_mismatch`（期望值在 detail）。
- 幂等：同 index 重传覆盖旧分片，received 集合不重复计。
- 限流：独立桶 `up:{tenant}:{user}` 2400/min burst 120（不占会话桶）。

200：`{"received_chunks": [...], "received_bytes": N, "total_chunks": M}`

## 3. GET /api/videos/uploads/{id} — 状态（续传对齐）

200：同 init 的 upload 对象（含 received_chunks）。只读，走会话桶。

## 4. POST /api/videos/uploads/{id}/complete — 装配入库

- 缺片 → 422 `chunks_missing`（`missing` 列表前 20 个 + 计数）。
- 复检配额（413）；流式装配到 tmp → **与单请求上传同一 ingest**：
  sha256(原件) → ffprobe → 对象存储 → 归一化 → staging → recount/autobuild → audit。
- 成功 201：`{"video": {…与 POST /api/videos 的 video 同构…}, "notes": [...]}`；
  会话置 completed、落 video_id、删分片目录。
- ingest 失败（不可解码等）→ 与单请求同错误码（422 `video_unreadable` 等）；
  会话**保持 uploading**（可修复后重试 complete，分片不丢）。

## 5. DELETE /api/videos/uploads/{id} — 放弃

200 `{"ok": true}`；置 aborted、删分片目录。终态会话再 DELETE → 404 同形。

## 6. 错误码新增（messages.py，zh/en 同批）

| code | HTTP | 语义 |
|---|---|---|
| too_many_uploads | 429 | 活跃分片会话达上限（4），先完成或放弃旧的 |
| chunk_size_mismatch | 422 | 分片尺寸与协议不符（带期望值） |
| chunks_missing | 422 | complete 时缺片（带缺失清单） |
| upload_session_expired | 410 | 会话超 24h 已过期，请重新发起 |

## 7. 前端路由契约

`uploadVideo(file)`：`file.size > 64 MiB` → 分片（init→逐片 PUT→complete），
否则原单请求。分片失败重试 3 次/片；网络错误后 GET 对齐 received 再续传；
`localStorage["panoptes.upload.resume"]` 存 {id,name,size,lastModified,chunkSize}，
同文件再选时优先续传（complete/abort 后清除）。进度 = (已完成片 + 当前片 pct)/总片数。