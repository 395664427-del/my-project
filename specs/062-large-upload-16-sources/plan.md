# 062 · 实现计划

## 1. 技术上下文

- 后端 FastAPI（`platform/app.py` 单请求上传端点已存在）；存储 MinIO/S3 + `/data` 共享卷；
  关系库 PG16（迁移走 `migrations.py` `_needs(db, N)` 幂等槽）。
- 前端零构建（宪法技术栈）：`web/app/api.js` 的 `uploadVideo` 是所有入口的唯一上传函数。
- 运行容器：Docker Desktop VM 14 CPU / 15.6 GiB；api 2 GiB（常驻 1.86 GiB）/ worker 4 GiB。
- 关键实测：tmpfs `/tmp` 记账进 api cgroup（50 MiB 探针 +46.5 MB）→ spool 必须落磁盘卷。

## 2. 设计决策

| # | 决策 | 理由 / 否决的替代 |
|---|---|---|
| D1 | `TMPDIR=/data/tmp`（compose env）+ API 内存 2g→4g | spool/临时文件落磁盘卷，内存增量 O(1)；4g 给常驻 1.86 GiB 留余量。否决"只加内存"：tmpfs 仍随文件线性吃内存，8 GB 文件无解 |
| D2 | 会话式分片（init/chunk/status/complete/abort），状态落 V38 `upload_sessions`，分片落磁盘 | 与 056 配额/审计/归一化同库同口径；否决纯磁盘 manifest（跨副本不可见、GC 无锚点） |
| D3 | complete 流式装配后**复用**单请求 ingest（抽共享 helper `_ingest_uploaded_file`） | 宪法 VII 产物零差异；否决第二套入库管线 |
| D4 | 分片写独立限流桶 2400/min burst 120 | 512 片/4GB 不被会话桶 300/min 误伤，仍有界；否决完全豁免（DoS 面） |
| D5 | 前端 >64 MiB 自动分片，8 MiB/片，3 次重试 + GET 对齐续传 + localStorage | 小文件零变化；否决全量走分片（小文件多 3 个 RTT 无收益） |
| D6 | `MAX_CHILDREN=16` + `settings.max_children` 可配；investigate 默认 cap 读 settings | 055 语义（超出显式未提交）不变；执行循环/分发零改动（宪法 X） |
| D7 | 配额 20→100 GiB，仅回填等于旧默认的行 | 16×4GB=64GB 必须可用；自定义配额是运营决定，不覆盖 |
| D8 | TTL 24h + init 惰性清理 + retention.apply 清扫 | 不留孤儿分片吃磁盘；GC 留审计 |

## 3. Constitution Check（v1.6.0 逐条）

| 原则 | 结论 | 说明 |
|---|---|---|
| I 证据链 | PASS | 不改事件判定；入库 sha256/probe 实测口径不变 |
| II 免费信号 | PASS | 不涉及模型调用路径 |
| III 分层模型 | PASS | 不涉及 |
| IV 双语 | PASS | 新错误码/前端文案同批 zh/en；`messages.audit` 与 check_i18n 门禁 |
| V 诚实降级 | PASS | 缺片/过期/超限显式错误码；续传失败如实提示；不静默丢分片 |
| VI 回归纪律 | PASS | 不改提示词/模型/管线参数；上传契约测试 + 055 门禁更新 |
| VII 场景包边界 | PASS | 平台层能力；complete 与单请求产物零差异（同一 helper） |
| VIII 凭证纪律 | PASS | 不读 .env/密钥；分片路径不含凭证；审计不落敏感内容 |
| IX 不拒绝任务 | PASS | 上限是资源边界不是意图闸门；超限给明确 413 与下一步 |
| X 决策权/唯一循环 | PASS | **执行循环与 dispatch 零改动**；MAX_CHILDREN 是并发/预算投影参数；dispatch 指纹门禁验证 |
| XI 记忆/时间线 | PASS | 不涉及 |
| XII 轨迹单一事实源 | PASS | 上传审计走既有 audit；分片会话状态单一权威在 V38 表 |
| 技术栈 | PASS | FastAPI/compose/零构建前端不变 |
| SDD/注册表 | PASS | 062 与 V38 先登记再实现 |

## 4. 变更面

- `src/panoptes/platform/`: config.py、modelconfig.py、migrations.py（V38）、repo.py、
  app.py（共享 ingest + 5 端点 + 限流桶）、messages.py、retention.py（GC 钩子）、
  agent_api.py 不改；`agent/investigation.py`（cap 读 settings）、`agent/loop/multisource.py`（16）。
- `web/app/`: api.js（分片上传器）、views/chat.js（16 路 + 文案）、views/admin.js、views/submit.js（默认值文案）。
- `deploy/`: compose.yaml（TMPDIR/内存/上限/MAX_CHILDREN）、.env.example。
- `tests/`: 新增 contract/test_chunked_upload.py、unit/test_upload_sessions.py；
  更新 unit/test_region_parallel_budget.py（8→16）。
- `specs/_registry/README.md`: 062 登记 + V38 占用 + 变更日志。

## 5. 风险与缓解

- **重启栈会打断运行中任务**（AGENTS.md 明示）：实跑前先查 tasks 无 running，再 rebuild+up。
- **大文件归一化耗时**：complete 同步保持（NFR-002 如实声明）；实测用 remux 友好的 mp4。
- **磁盘峰值**：单文件峰值 ≈ 分片 + 装配 + MinIO + 分析副本 ≈ 4×size；宿主余 237 GB，受控。
- **既有未提交工作区改动**（models.js 等）：不混入本 spec 提交面；只改清单内文件。