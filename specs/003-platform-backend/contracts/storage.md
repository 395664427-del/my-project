# 对象存储与媒体契约（003）

**Feature**: 003-platform-backend | **Date**: 2026-10-20 | **Plan**: [plan.md](../plan.md) | **API**: [api-v1.md](api-v1.md)

本文件规定对象键布局、存储后端接口、上传/产物同步、媒体 Range、删除/GC、迁移与凭证边界。对象存储是 FR-036…039 的实现基础。

## 1. 后端与配置

| 后端 | 用途 | 配置 |
|---|---|---|
| `LocalStorage` | 本地开发、单测、零依赖 smoke | `PANOPTES_STORAGE=local`；根目录 `var/objects/` |
| `S3Storage` | compose/生产（MinIO、AWS S3、火山 TOS 等） | `PANOPTES_STORAGE=s3` + `PANOPTES_S3_*` |

```text
PANOPTES_STORAGE=local|s3
PANOPTES_S3_ENDPOINT=http://minio:9000
PANOPTES_S3_REGION=us-east-1
PANOPTES_S3_BUCKET=panoptes
PANOPTES_S3_ACCESS_KEY=…
PANOPTES_S3_SECRET_KEY=…
PANOPTES_S3_USE_SSL=false
PANOPTES_S3_PATH_STYLE=true          # MinIO 需要；AWS 通常 false
```

- 桶默认**私有**；不配置公共读、不生成匿名 URL。
- 启动时 `ensure_bucket()`；失败则 `/api/health/ready` 返回 503 `storage_unavailable`，任务提交返回 503，不静默落本地。
- 凭证只经环境变量注入；不写入镜像、仓库、日志、产物、DB。错误信息经 `redact()`。
- 生产建议开启服务端加密（SSE-S3/SSE-KMS）与版本控制；生命周期/归档由存储侧策略负责，应用只做逻辑删除。

## 2. 对象键布局

```text
videos/{tenant_id}/{user_id}/{video_id}/{filename}
tasks/{tenant_id}/{user_id}/{task_id}/{artifact_name}
tasks/{tenant_id}/{user_id}/{task_id}/frames/{frame_name}
tasks/{tenant_id}/{user_id}/{task_id}/progress.jsonl
tasks/{tenant_id}/{user_id}/{task_id}/llm_calls.jsonl
```

规则：
- `filename`/`artifact_name` 必须清洗：去掉路径分隔符、`..`、控制字符；仅保留 basename；空名拒绝。
- 键前缀必须匹配认证主体的 `tenant_id`/`user_id`；任何跨租户键在写入/读取/删除时拒绝。
- 键中不含绝对路径、主机名、用户名以外的 PII；`video_id`/`task_id` 为不透明 ID。
- 产物名沿用现有白名单：`report.md`、`report.html`、`report.zh.md`、`report.en.md`、`report.zh.html`、`report.en.html`、`events.json`、`player_package.json`、`video_annotated.mp4`、`contact_sheet.jpg`、`run_log.json`；`llm_calls.jsonl` 仅内部/eval 使用，不对外下载。
- 对象元数据：`sha256`、`tenant_id`、`user_id`、`task_id`、`kind`、`created_at`；不写凭证。

## 3. 存储后端接口

```python
class StorageBackend(Protocol):
    def ensure_bucket(self) -> None: ...
    def put(self, key: str, source: Path, *, content_type: str,
            sha256: str, metadata: dict[str, str]) -> ObjectInfo: ...
    def head(self, key: str) -> ObjectInfo | None: ...
    def open_range(self, key: str, start: int, end: int) -> Iterator[bytes]: ...
    def delete(self, key: str) -> bool: ...          # 幂等
    def list_prefix(self, prefix: str) -> Iterator[ObjectInfo]: ...
```

- `ObjectInfo`: `key, size_bytes, content_type, sha256, etag, last_modified`。
- `LocalStorage` 用文件系统 + `seek/read`；`S3Storage` 用 `head_object` + `get_object(Range=...)`。
- 所有方法必须线程安全；boto3 client 每进程一个，按需重建。
- 单测用 `LocalStorage` + 临时目录；MinIO 集成测试标记 `integration_s3`。

## 4. 上传流程（原始视频）

```text
client → POST /api/videos
  1. 流式写 var/tmp/upload_<rand>_<name>，逐块计大小，超限 413
  2. ffprobe 解码实测（duration/fps/分辨率/帧数）；不可解析 422，不登记资产
  3. 计算 sha256；生成 video_id 与对象键
  4. put_object(videos/.../filename)
  5. DB 插入 videos(storage_key, sha256, probe…) + storage_objects(kind=original_video)
  6. 写审计 video_upload
  7. 删除临时文件（finally）
```

失败处理：
- 步骤 4 失败 → 不插 DB，返回 503 `storage_unavailable`。
- 步骤 5 失败 → 尽力 `delete_object`，返回 500；不留“有对象无记录”的孤儿（GC 兜底）。
- 客户端中断 → 临时文件在 finally 清理；不登记资产。
- 重复上传：同一用户同 sha256 允许（不同 video_id），但 API 返回 `notes` 提示已存在；不跨用户暴露。

## 5. 产物同步（任务结束后）

引擎仍写本地 `run_dir`（`var/tasks/{task_id}`），平台在任务终态后同步：

```text
1. 扫描 run_dir 白名单产物 + frames/*
2. 逐个 put_object(tasks/{tenant}/{user}/{task_id}/...)，计算 sha256
3. upsert storage_objects；写 tasks.artifacts_manifest_json
4. 更新 tasks.storage_prefix
5. 默认清理本地产物（PANOPTES_KEEP_LOCAL_ARTIFACTS=1 可保留用于排障）
```

- **先对象、后 DB**：对象上传失败 → 任务仍可 `succeeded`，但 `has` 标记缺失、报告页显示“产物未同步”；不得假装产物可取回。
- 同步幂等：按 `object_key + sha256` 判重；重试只补缺失对象。
- 台账 `llm_calls.jsonl` 与进度 `progress.jsonl` 也上传，供 006 评测/跨重启读取；不对外下载。
- 本地 scratch 清理由 GC 执行；不在任务线程里删正在读的文件。

## 6. 媒体访问与 Range

统一入口：

```text
GET /api/media/{task_id}                       # 原始视频
GET /api/media/{task_id}/frames/{name}         # 证据帧
GET /api/media/{task_id}/artifact/{name}       # video_annotated.mp4 / contact_sheet.jpg
```

- 认证：Cookie/Bearer，或 `?token=` 短时签名（见 [api-v1.md](api-v1.md) §6）。
- 授权：任务/视频归属 + 未删除；跨用户/跨租户 404。
- Range：单段 `bytes=start-end|start-|-suffix`；200/206/416；`Accept-Ranges: bytes`；`Content-Range` 正确；`Cache-Control: private, max-age=0, no-store`。
- `head_object` 拿总大小/content-type；`get_object(Range=...)` 流式返回，chunk 64 KB。
- 对象缺失：404 `storage_object_missing`（不泄露键/桶）。
- 删除后：即使 token 未过期也 404（每次请求查归属 + `deleted_at`）。

## 7. 删除与 GC

### 7.1 任务删除（手动）

- 仅终态任务；`queued/running` 返回 409 `task_active`。
- 软删 `tasks.deleted_at`；删除 `llm_calls`、`event_dispositions`、`report_appends`、进度文件。
- 删除 `tasks/{tenant}/{user}/{task_id}/` 前缀下所有对象；`storage_objects` 标 `deleted_at`。
- 保留原视频、审计；任务行保留墓碑（隔离/审计可追溯）。
- 删除幂等：对象不存在视为成功。

### 7.2 视频删除（手动）

- 软删 `videos.deleted_at`；删除 `videos/...` 原始对象；媒体立即 404。
- 不级联删除任务/产物（历史报告仍可解释其来源）；任务产物保留至自身 TTL。
- 审计保留。

### 7.3 GC / 保留

```bash
python -m panoptes.platform gc --dry-run
python -m panoptes.platform gc --apply
```

- 选择：终态且 `ended_at + retention_days < now` 的任务；`retention_days=0` 的不选。
- `dry-run` 只输出将删的任务/对象/字节数，不写库、不删对象。
- `apply` 顺序：对象删除（幂等）→ DB 内容清理 → 任务墓碑；失败记录并继续，下次重试。
- orphan 扫描：`list_prefix` 与 `storage_objects` 比对；只报告，不自动删（避免误删未登记对象）。
- 审计默认不删；`video_retention_days=0` 默认不删源视频。

## 8. 迁移（本地 → 对象存储）

```bash
python -m panoptes.platform migrate-storage --dry-run
python -m panoptes.platform migrate-storage --apply
python -m panoptes.platform migrate-storage --verify
python -m panoptes.platform migrate-storage --purge-local   # 仅在 verify 通过后
```

- 视频：读 `videos.rel_path` → 校验存在 → sha256 → put `videos/...` → 插入 `storage_objects` → 更新 `storage_key/sha256`。
- 任务：扫描 `tasks.run_dir` 白名单 → put `tasks/...` → 清单 → 更新 `storage_prefix`。
- 幂等：同键同 sha256 跳过；对象存在但 DB 无行 → 补行；DB 有行但对象缺失 → 报告。
- 回滚：`--apply` 不删本地；`--purge-local` 前必须 `--verify` 全部通过；失败可重新运行。
- 迁移期间平台可继续服务（旧任务读本地，新任务写对象）；迁移完成后切换 `PANOPTES_STORAGE=s3`。

## 9. 备份与恢复

`platform backup` 产物：

```text
var/backups/<ts>/
├── platform.db          # SQLite 模式
├── platform.sql         # PG 模式（pg_dump）
├── secret.key           # 凭证加密密钥（必需；丢失则所有模型 Key 不可解密）
├── jwt.key              # 会话签名密钥（可选；不备份则重启后需重新登录）
├── media.key            # 媒体签名密钥（可选；不备份则旧媒体链接失效）
├── objects.jsonl        # 对象清单：key,size,sha256,content_type
└── manifest.json        # 时间、密钥指纹、对象数/字节数、note
```

- 恢复顺序：停 api/worker → 恢复 DB → 放回密钥 → 启动 → `doctor` 校验 → `verify-objects` 按清单检查对象存在与哈希。
- 对象缺失在恢复报告中逐条列出；不把缺失对象标为“已恢复”。
- 备份不自动清理；`key_included=false` 时 manifest 与 UI 红色警示。

## 10. 凭证与安全边界

- S3/DB 凭证只经环境变量；不写入 `.env` 之外的代码/镜像；`.env` 在 `.gitignore`。
- 桶策略拒绝公共读；CORS 仅允许平台域名（如需要）。
- `presign` 不使用；媒体 token 由平台签发（见 api-v1 §6）。
- 日志中不打印对象键以外的签名、AK/SK、token；错误经 `redact()`。
- 备份文件权限 0600；`secret.key`/`media.key`/`jwt.key` 均 0600。
