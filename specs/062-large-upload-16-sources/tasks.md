# 062 · 任务清单

## Setup
- [x] T001 注册表登记 062 + V38 + 变更日志（specs/_registry/README.md）
- [x] T002 spec/plan/data-model/contracts/quickstart 套件（本目录）

## Foundational（后端基础）
- [x] T003 config.py：max_upload_mb 默认 4096；新增 max_children=16 / upload_chunk_mb=8 /
      upload_session_ttl_h=24 / upload_max_active=4（env 可配）
- [x] T004 modelconfig._POLICY_DEFAULTS max_upload_mb 4096
- [x] T005 migrations.py V38：upload_sessions 表 + 2 索引；配额默认 100GiB + 旧默认行回填
- [x] T006 repo.py：upload_sessions CRUD（create/get/list_active/mark_received/finish/expire_sweep）
      + DEFAULT_STORAGE_QUOTA_BYTES 更新
- [x] T007 messages.py：4 个新错误码 zh/en

## US1 分片上传（后端）
- [x] T008 app.py：抽共享 `_ingest_uploaded_file`（单请求端点改为调用它，产物零差异）
- [x] T009 app.py：5 个分片端点 + 独立限流桶 + 惰性过期清理（契约见 contracts/）
- [x] T010 retention.py：GC 清扫过期分片会话与孤儿目录（dry-run 计数 + apply 删除 + 审计）

## US1 分片上传（前端）
- [x] T011 api.js：uploadVideoChunked（init/逐片/重试/GET 对齐/complete）+ uploadVideo 自动路由
      + localStorage 续传
- [x] T012 前端双语：分片进度/重试/续传提示（chat.js 键 + api.js 内联 zh/en）

## US2 16 路
- [x] T013 loop/multisource.py MAX_CHILDREN=16；investigation.py 默认 cap 读 settings.max_children
- [x] T014 chat.js MAX_ATTACH_VIDEOS=16 + dropSub zh/en + 注释
- [x] T015 tests/unit/test_region_parallel_budget.py 门禁 8→16；核查其余引用

## US3 运维口径
- [x] T016 compose.yaml：TMPDIR=/data/tmp、PANOPTES_API_MEMORY 默认 4g、
      PANOPTES_MAX_UPLOAD_MB 默认 4096、PANOPTES_MAX_CHILDREN 默认 16
- [x] T017 .env.example 同步 + 注释
- [x] T018 admin.js / submit.js 双语文案"默认 512"→4096

## 测试与门禁
- [x] T019 tests/contract/test_chunked_upload.py（SC-001 全项）
- [x] T020 tests/unit/test_upload_sessions.py（repo/迁移/配额回填/TTL）
- [x] T021 ruff check src tests；pytest tests/unit -q
- [x] T022 关联 contract/integration + web/tools/smoke.py
- [x] T023 check_i18n missing=0；dispatch_fingerprint --check；架构门禁 count_growth=0

## 实跑验证（SC-004）
- [x] T024 确认无 running 任务 → rebuild + up -d（api/worker）
- [x] T025 生成 ≥1GB 测试视频，走分片 API 上传成功；API 无 OOM、memory 增量 ≪ 文件大小
- [x] T026 16 路小视频聊天受理（同一会话、16 源）；清理测试数据
- [x] T027 validation.md 记录实测证据与边界