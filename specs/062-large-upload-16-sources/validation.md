# 062 · 验证记录

**日期**: 2026-11-26
**分支/提交**: `062-large-upload-16-sources`（用户并入 96759d2）
**宪法**: v1.6.0

## 1. 问题实证（修复前，运行中容器实测）

| 事实 | 证据 |
|---|---|
| 名义上限 512 MB，实际不可达 | api 容器 `printenv PANOPTES_MAX_UPLOAD_MB`=512；DB settings 无覆盖 |
| API 常驻内存几乎吃满 2 GiB 限制 | `memory.current`≈1.93 GiB；进程 anon≈1.86 GiB（61 线程）；`docker stats` 1.786/2 GiB |
| UploadFile spool 走 /tmp tmpfs 且记账进容器 cgroup | 50 MiB 探针：`memory.current` +46.5 MB、`memory.stat shmem=52428800` |
| 推论：>~200 MB 上传即 OOM | 2.147 GiB 限制 − 1.93 GiB 常驻 ≈ 213 MB 余量；库内 68 视频最大 21.5 MB 从未踩到 |
| 多视频上限 8 | chat.js `MAX_ATTACH_VIDEOS=8`；`loop/multisource.MAX_CHILDREN=8`（055） |
| 配额 20 GiB | DB users.storage_quota_bytes=21474836480 |

## 2. 离线验证（修复后）

- `ruff check src tests`：**All checks passed**。
- `check_i18n.py`：**missing=0**（745 keys + 17 paired tables）。
- `dispatch_fingerprint.py --check`：**OK dbc4c5f95a060fe5**（执行循环/分发零改动，宪法 X）。
- `check_session_architecture.py --tree WORKTREE`：**OK**，166 files，wiring 8/8，count_growth=0。
- 新增 `tests/contract/test_chunked_upload.py` **10/10**、`tests/unit/test_upload_sessions.py` **5/5**；
  既有 `test_upload_format.py` 4/4、`test_region_parallel_budget.py`（18 路→16 提交+2 显式未提交）、
  `test_user_quota.py`、`test_migrations_version_ledger.py`（100 GiB 默认）全绿。
- `test_trace_event_migration.py` 注册表锚点同步 V38→V39（062 占用 V38）。
- 全量 `tests/unit tests/contract`：见 §4 最终计数。
- **预先存在失败（干净 HEAD worktree 复证，与 062 无关）**：
  `test_provider_security.py::test_memory_limit_reports_honest_failure`（unit+contract 各一）、
  `test_loop_adapters.py::test_focus_honours_requested_frame_count`。
- `web/tools/smoke.py`（Playwright headless）：25 页渲染+双语，**仅 playbook.html 一个 404**
  （dev 数据面未实现 /api/playbooks，030 既有边界；playbook.js/server.py 最后修改于 15aa1f95，非本 spec）。

## 3. 容器实跑（SC-004）——通过

脚本：`scripts/verify_062_live.py`（注册一次性测试用户，不读 deploy/.env；跑完自动清理测试视频）。
构建：TUNA apt/pip + 056 DoH 钉扎 override（fake-IP DNS 代理干扰，见 §5）。

| 项 | 结果 |
|---|---|
| 配置生效 | api/worker `printenv`：MAX_UPLOAD_MB=4096 / MAX_CHILDREN=16 / TMPDIR=/data/tmp；api 内存限制 4 GiB |
| V38 | `upload_sessions` 表存在；配额 9 用户 20→100 GiB 回填，运营 0=不限不动 |
| V39（4GB 实跑抓出） | 首跑 4GB complete 500 `NumericValueOutOfRange`：videos/storage_objects.size_bytes PG INTEGER 32 位溢出 → V39 加宽 BIGINT，复跑通过 |
| **4.1 GB 分片上传** | 490 片 × 8 MiB，**41.0s** 传完（~100 MB/s 环回）；complete（装配+sha256+MinIO+归一化）总 **70.0s**；`size_bytes=4105864180`、`ingest_status=ready`（rawvideo MKV 非 mp4 容器同受理） |
| **内存** | 上传前 160 MB → 峰值 4295 MB（=cgroup 上限的可回收 page cache）→ 结束 497 MB；**anon 恒 ~300 MB**；`memory.events oom=0 oom_kill=0`。增量是磁盘卷 page cache（内核压力下回收），不是进程内存——spool 落盘修复确证 |
| 1.2 GB 对照 | 同通过（峰值 3869 MB cache，anon 395 MB，零 OOM） |
| **16 路受理** | 17 段小视频入库；聊天异步 202，`plan.video_ids=16`，随即 cancel（202，零模型成本）；第 17 路未提交语义由单测覆盖（18→16+2 显式声明） |
| 前端 | 容器内 `/web/app/api.js` 含 uploadVideoChunked；chat.js MAX_ATTACH_VIDEOS=16 + 中英"最多 16 路/up to 16" |

## 4. 最终测试计数

全量 `tests/unit tests/contract`：**5962 项 = 5955 通过 + 5 跳过 + 2 失败**。
两项失败甄别：
- `test_loop_adapters::test_focus_honours_requested_frame_count`：**预先存在**（干净 HEAD worktree 复证）。
- `test_trace_event_migration::test_v31_..._registry_allocation`：全量跑期间注册表 V39→V40 编辑竞态；
  跑后单独复跑**绿**（锚点已同步 V40）。
即最终有效状态：**5956 通过 / 5 跳过 / 1 预先存在失败**。
另：`test_provider_security::test_memory_limit_reports_honest_failure` 本轮通过（环境性偶发，HEAD 亦曾失败）。

## 5. 已知边界（诚实声明）

- complete 同步归一化：需转码的大文件请求保持打开数分钟（NFR-002）；前端 complete 超时 30 分钟。
- 跨设备续传不做（localStorage 仅本机本浏览器）；分片级 sha256 不做强校验（整文件 sha 在 complete）。
- 16 路 high 档最坏墙钟 ≈ 8 批 × 单源预算；成本随路数线性（并发仍 effort 投影 1/2/4）。
- 本机构建需 DoH 真实 IP 钉扎（fake-IP DNS 代理干扰，056 既有情报）：
  `APT_MIRROR=mirrors.tuna.tsinghua.edu.cn PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`
  + `-f var/smoke056/compose.build-dns.yaml`（extra_hosts 101.6.15.130，2026-11-26 DoH 复核未变）。
  华为 ECS 内网不受影响。
- 配额回填只动等于旧默认 20 GiB 的行；0=不限与自定义值不变（单测覆盖）。