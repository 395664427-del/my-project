# 062 · Quickstart

## 离线验证
```bash
ruff check src tests
pytest tests/unit/test_upload_sessions.py tests/unit/test_region_parallel_budget.py -q
pytest tests/contract/test_chunked_upload.py -q
python scripts/check_i18n.py
python scripts/dispatch_fingerprint.py --check
```

## 实跑（本机容器栈）
```bash
# 0) 确认没有运行中任务（重启会如实标失败）
docker exec panoptes-db-1 psql -U panoptes -d panoptes -t \
  -c "SELECT count(*) FROM tasks WHERE status IN ('queued','running');"
# 1) 重建并滚动重启 api/worker（migrate 自动跑 V38）
docker compose --env-file deploy/.env -f deploy/compose.yaml up -d --build api worker
# 2) 分片上传冒烟（登录态 Cookie 由脚本携带；示例用 curl 手工验证）
#    init → PUT chunks → complete；观察 docker stats panoptes-api-1 内存不随文件增长
# 3) 16 路受理：聊天页拖入 16 段小视频提问，或 POST /api/agent/investigate（video_ids 16 个）
```

## 运维调参
- `PANOPTES_MAX_UPLOAD_MB`（默认 4096）：单文件上限；管理台可运行时覆盖。
- `PANOPTES_MAX_CHILDREN`（默认 16）：单轮多视频执行上限。
- `PANOPTES_API_MEMORY`（默认 4g）：API 容器内存；常驻 ~1.9 GiB，勿低于 3g。
- 配额：users.storage_quota_bytes（新默认 100 GiB）。