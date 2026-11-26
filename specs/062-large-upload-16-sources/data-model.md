# 062 · 数据模型（V38）

## upload_sessions（分片上传会话）

| 列 | 类型 | 说明 |
|---|---|---|
| id | TEXT PK | `up_` + 16 hex |
| tenant_id | TEXT NOT NULL | 双收窄 |
| user_id | TEXT NOT NULL | 双收窄 |
| filename | TEXT NOT NULL | 原始文件名（Path.name 净化） |
| total_size | BIGINT NOT NULL | 声明总字节（init 校验 ≤ 上限） |
| chunk_size | INTEGER NOT NULL | 服务端给定（默认 8 MiB） |
| received_chunks | TEXT NOT NULL DEFAULT '[]' | JSON 数组，已收 index（幂等去重） |
| received_bytes | BIGINT NOT NULL DEFAULT 0 | 已收字节（= Σ 分片实际尺寸） |
| status | TEXT NOT NULL | `uploading` / `completed` / `aborted` / `expired` |
| video_id | TEXT NOT NULL DEFAULT '' | complete 成功后的 videos.id |
| created_at | TEXT NOT NULL | UTC ISO |
| updated_at | TEXT NOT NULL | UTC ISO（TTL 判定锚点） |

索引：`(tenant_id, user_id, status)`；`(status, updated_at)`（GC 清扫）。

分片文件：`{var_dir}/tmp/chunked/{tenant_id}/{user_id}/{upload_id}/{index:06d}.part`。
装配目标：`{var_dir}/tmp/upload_{rand}_{filename}`（与单请求上传同目录同命名族）。

## 配额默认（同槽 V38）

- `DEFAULT_STORAGE_QUOTA_BYTES` 20 GiB → 100 GiB。
- PG：`ALTER TABLE users ALTER COLUMN storage_quota_bytes SET DEFAULT ...`；
  `UPDATE users SET storage_quota_bytes=新默认 WHERE storage_quota_bytes=旧默认`（仅回填旧默认行）。
- SQLite：列默认不可加法改 → `repo.create_user` 显式写列（沿用 056 V37 口径）+ 同条件 UPDATE。

## 状态机

```
uploading --complete(齐全+校验+配额)--> completed（video_id 落库，分片目录删除）
uploading --DELETE--> aborted（分片目录删除）
uploading --updated_at 超 24h--> expired（init 惰性/GC 清扫，分片目录删除）
completed/aborted/expired 为终态；终态会话的 chunk/complete 一律 404/409 同形处理
```
## V39（4GB 实跑修复）

`videos.size_bytes` / `storage_objects.size_bytes`：PG INTEGER→BIGINT
（4GB 文件 complete 时 NumericValueOutOfRange，与 056 T028 配额列同类）。
SQLite INTEGER 亲和即 64 位，无需改列。单测：`test_v39_size_bytes_beyond_int32`。
