# 062 · 大文件分片上传与 16 路多视频输入（Large Upload & 16-Source Intake）

**状态**: 实现中
**分支**: `062-large-upload-16-sources`
**宪法版本**: v1.6.0
**迁移槽**: V38（`upload_sessions` + 配额默认上调）+ V39（`videos/storage_objects.size_bytes` INTEGER→BIGINT，4GB 实跑修复）
**上游**: 055（多路 ≤8 与 MAX_CHILDREN 语义）、056（任意容器受理/归一化/每用户配额）、061（多源工具作用域）

## 1. 背景与问题（2026-11-26 实测审计）

用户要求支持**多个视频输入**与**更大的单文件**。系统性审计（代码 + 运行中容器实测）发现：

1. **名义单文件上限 512 MB**（`PANOPTES_MAX_UPLOAD_MB`，compose/env/管理台策略三处同口径），
   但**当前容器实际达不到**：
   - `panoptes-api-1` 内存限制 2 GiB，API 进程空闲常驻 anon ≈1.86 GiB（`memory.current`≈1.93 GiB）；
   - FastAPI `UploadFile` >1 MB 即 spool 到 `/tmp`，api 容器 `/tmp` 是 **tmpfs，记账进容器内存 cgroup**
     （实测：写 50 MiB → `memory.current` +46.5 MB、`shmem=50MiB`）；
   - 上传端点未提前 close spool，整文件在 probe/sha256/对象存储/归一化期间驻留 tmpfs；
   - **推论：单文件 >~200 MB 的上传会 OOM 杀掉 API 容器**。库内现有 68 个视频最大 21.5 MB，从未踩到。
2. **多视频单轮上限 8 路**：前端 `MAX_ATTACH_VIDEOS=8`（chat.js）与后端
   `loop/multisource.MAX_CHILDREN=8`（055 定义）同口径；超出显式声明"未提交、计入未看覆盖"。
3. 每用户存储配额默认 **20 GiB**（056 V37）：16 路 × 4 GB = 64 GB 会撞配额。
4. 单请求上传对 GB 级文件脆弱（网络抖动即整文件重传），无断点续传。

## 2. 用户故事

### US1 · 大文件上传（≥4 GB）不 OOM、可续传（P0）

**Given** 用户有一个 4 GB 的监控录像，**When** 在聊天页/提交页上传，
**Then** 上传走分片通道成功入库，API 容器不因 tmpfs spool OOM；中途网络中断后可从已传分片续传，
不必整文件重传；进度可见；超限/超配额在**发起时**即被拒绝（不白传）。

### US2 · 单轮 16 路多视频（P0）

**Given** 用户一次拖入 16 路视频问区域问题，**When** 提交，
**Then** 16 路全部受理进入同一会话；第 17 路起沿用 055 语义**显式声明**"因并发/预算上限未提交，
计入未看覆盖"，不静默丢弃；双语文案同批更新。

### US3 · 运维可配与诚实边界（P1）

**Given** 管理员，**When** 调整 `PANOPTES_MAX_UPLOAD_MB` / `PANOPTES_MAX_CHILDREN` / 管理台单文件上限，
**Then** 三处口径一致生效；配额、并发、TTL 有界且可审计；GC 清理过期分片会话。

## 3. 功能需求

- **FR-001** 上传 spool 移出内存：compose 给 api/worker 设 `TMPDIR=/data/tmp`（磁盘卷）；
  `PANOPTES_API_MEMORY` 默认 2g→4g 作为常驻内存安全余量。
- **FR-002** 分片上传协议（会话式，详见 `contracts/chunked-upload.md`）：
  `POST /api/videos/uploads`（init）→ `PUT /api/videos/uploads/{id}/chunks/{index}`（逐片）
  → `GET /api/videos/uploads/{id}`（状态/续传）→ `POST /api/videos/uploads/{id}/complete`（装配+入库）
  → `DELETE /api/videos/uploads/{id}`（放弃）。
- **FR-003** init 即校验：`total_size ≤ max_upload_mb`（413 `upload_too_large`）、
  配额预检（413 `storage_quota_exceeded`）、每用户活跃会话数上限（429 `too_many_uploads`）。
- **FR-004** 分片落盘 `/data/tmp/chunked/{tenant}/{user}/{upload_id}/`（磁盘卷，非 tmpfs）；
  逐片尺寸校验；重复传同一 index 幂等覆盖；complete 校验分片齐全与总尺寸后**流式装配**（低内存），
  复用与单请求上传**同一条** ingest 管线（sha256/probe/对象存储/归一化/staging/审计），原件不可变。
- **FR-005** 租户+用户双收窄：跨用户/跨租户访问分片会话与不存在同形 404。
- **FR-006** 分片写走**独立限流桶** `up:{tenant}:{user}`（2400/min、burst 120），
  不占用通用会话桶（300/min），避免 4 GB/8 MiB=512 片被 429 误伤；仍有界。
- **FR-007** 前端 `uploadVideo` 自动路由：`file.size > 64 MiB` 走分片（8 MiB/片、逐片 3 次重试、
  失败后 GET 状态对齐再续传；`localStorage` 记录 upload_id 支持刷新后续传），小文件保持单请求。
  所有入口（chat/welcome/submit/search）经同一 `uploadVideo` 自动受益。
- **FR-008** `MAX_CHILDREN` 8→16；`settings.max_children`（`PANOPTES_MAX_CHILDREN`，默认 16，≥1）
  可配；`investigation.investigate` 默认 cap 读 settings；前端 `MAX_ATTACH_VIDEOS=16`
  （chat.js 与 welcome.js 同口径，welcome 于 2026-11-26 扩展）；
  超出部分沿用 055 显式"未提交"声明（FR-077/080 语义不变）。
- **FR-009** 默认值同步：`PANOPTES_MAX_UPLOAD_MB` 512→4096（compose/.env.example/config/modelconfig
  四处）；管理台/提交页双语文案中的"默认 512"同步为 4096。
- **FR-010** 配额默认 20 GiB→100 GiB（V38：新行默认 + 仅回填仍等于旧默认 20 GiB 的行，
  自定义配额不动）；complete 时复检配额。
- **FR-011** 分片会话 TTL 24h：init 时惰性清理本人过期会话；GC（retention.apply）清扫全部过期会话
  与孤儿分片目录，留审计。
- **FR-012** 新增用户可见字符串（错误码/进度/重试/续传/上限文案）同批 zh/en（宪法 IV）。
- **FR-013** 单请求 `/api/videos` 与 `/api/superpod/images` 保留（小文件/图像兼容），
  上限同口径；不做第二套 ingest。

## 4. 非功能与边界（诚实声明）

- **NFR-001** 4 GB 分片上传期间 API 容器内存增量应为 O(单片)（≤8 MiB 级），不得随文件线性增长。
- **NFR-002** complete 的归一化对需要转码的大文件可能耗时数分钟（请求保持打开，前端 XHR 无超时）；
  remux/直通为 I/O  bound。此为已知边界，v1 不做异步归一化。
- **NFR-003** 16 路 high 档最坏墙钟 ≈ 8 批 × 单源预算（360–1080s），成本随路数线性增长；
  并发仍由 effort 投影（medium=1/high=2/max=4），本 spec **不改**执行循环与分发（宪法 X）。
- **边界**：不做跨设备续传（localStorage 仅本机本浏览器）；不做分片级 sha256 强校验
  （整文件 sha256 在 complete 计算，与现状同口径）；不改 superpod/统计/监测"恰好 1 路"约束。
  ~~首页 welcome 单附件入口保持（多路走聊天页）~~ **2026-11-26 用户拍板扩展**：首页 welcome
  同批开放多附件（≤16 路，与聊天页同语义：`multiple` 选择/多路拖拽、name+size 去重、
  超出显式「已忽略」、逐路上传总进度、失败重试不重传、`video_ids` 全量携带），
  见 `web/app/views/welcome.js`（v=20261126a）。

## 5. 成功标准

- **SC-001** 契约测试：init 超限/超配额/超活跃数拒绝；分片幂等；缺片 complete 拒绝；
  跨用户/跨租户 404 同形；complete 产物与单请求上传同构（videos 行 + storage_objects + staging）。
- **SC-002** 16 路：`investigate` 提交 16、第 17 路显式 skipped；前端上限 16；
  `test_region_parallel_budget` 门禁更新为 16。
- **SC-003** 门禁：`ruff check src tests`、`tests/unit`、关联 contract/integration、
  `web/tools/smoke.py`、`check_i18n missing=0`、dispatch 指纹不变、架构门禁 count_growth=0。
- **SC-004** 实跑（容器栈）：≥1 GB 真实视频分片上传成功且 API 容器无 OOM、
  `memory.current` 增量 ≪ 文件大小；16 路小视频聊天受理进入同一会话。
- **SC-005** 配额：旧默认 20 GiB 行回填 100 GiB；自定义值不变（单测）。

## 6. 不做（Out of Scope）

- 分片并行上传（v1 串行，进度与重试简单可审计）；S3 multipart 直传；
- 异步归一化/上传任务化；>16 路；跨设备续传。~~前端 welcome 多附件~~（2026-11-26 已移入范围，见 §4 边界）。