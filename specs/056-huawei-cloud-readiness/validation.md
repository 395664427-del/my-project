# 056 华为云部署就绪 — 验证台账（validation）

**日期**: 2026-11-24 · **纪律**: 实测与投影分离；缺真实环境一律 `real_run=false` / BLOCKED 诚实，不以本地/合成冒充真实云实证；无独立 GT 不宣称准确率（宪法 VI）。

## US1 任意格式上传与入库归一化（MVP，偿还 047 D1 CRITICAL）

### 真实语料验收（T021，本机素材可用，非 BLOCKED）
- 语料：`/Users/jameswang/Desktop/videoTest` **28 段**（篮球/打架/路口/4K 交通监控/车站 HGN·KVN 30min DVR 等）。
- 跑者：`scripts/format_matrix.py --real`（T017），台账 `var/format_matrix/real_ledger.jsonl`（28 条，合 format-matrix.schema.json，`provisional=false`）。
- **结果：28/28 上传受理 + 归一化后分析兼容（analysis_compatible=true，100%）**。处置分布：`accepted_asis` 23 / `remuxed` 5（无损 `-c:v copy -movflags +faststart`）。
- 真实 HGN 素材三源时基校准：流声明 8.5fps vs 实测 PTS 等效 8.0fps（偏差 5.9%>2%）→ 正确判 `measured_packet_pts`（复现 047 虚标场景，禁线性估算）。
- `browser_playable` 台账恒 `null`（未做真实浏览器逐段实测，诚实留空）。

### 合成夹具 + 契约/集成（T008/T009/T020）
- 格式矩阵合成 25 组合（lavfi 确定性）：cv2 经验门**真实发现** vp8/flv1/wmv1/wmv2/rv10 过 ffprobe 但 cv2 wheel 解不出 → 自动转码 H.264 分析副本（R2 经验门存在的理由）；ogv_theora 因本机 ffmpeg 缺 libtheora 编码器如实记 `generation_failures`，不宣称支持。
- `tests/contract/test_upload_format.py`：accept-any（mp4/mkv/webm 真实 MIME，禁写死 video/mp4）、损坏 422、配额 413 不删既有、入库读取面 + 跨用户/不存在同形 404。
- `tests/integration/test_ingest_normalization.py`：非 faststart remux + 原件哈希不变、mkv provenance、损坏拒绝不登记资产。
- `tests/unit/test_media_normalize.py`（20）/`test_probe_056.py`（17）/`test_timebase_056.py`（19）：决策树五分支、provenance 合 schema、损坏音轨 -an、cv2 门 mock、PTS 三口径。

## US2 华为云容器化部署（T022–T029）
- **已验**：`docker compose -f deploy/compose.yaml config`（含 ops/tls profile）与华为 override 合并 config 客户端校验通过；worker healthcheck DB 心跳片段实跑（DB 不可达 exit=1）；fetch_smallmodel 缺失源 exit≠0 零残留、预签名 query 零泄露；OBS/RDS 集成测试 6 项 skip-if-unset（无环境不伪造）。
- **BLOCKED（real_run=false）**：T028 本地 compose 实跑需 **docker daemon 运行**（当前 CLI 在、socket 无）；T029 华为演练需 **RDS/OBS/SWR/ELB** 真实环境。Docker Hub 直连被重置，digest 经 DaoCloud pull-through 读取（内容寻址），部署前建议 `buildx imagetools inspect` 复核；minio/mc 镜像已退出 Docker Hub，minio-init 改用 silo 自带 mc（**运行时行为待 T028 确认**）。

## US3 模型接入（T030–T037）
- **已验**：`tests/contract/test_model_access.py`（35）+`tests/unit/test_modelconfig_056.py`（34）：白名单 DB 覆盖免重启、非法主机 422、huawei-maas 预设、import-local 未知网关→custom+空模型名、capabilities no/yes/auto、4xx 不盲重试、capabilities 不入 profile_fingerprint。邻接回归 110 通过。
- **BLOCKED（real_model_run=false）**：T037 gt_v2 网关切换回归需**真实 MaaS 网关+Key**；huawei-maas `base_url`/模型 ID 留空待华为官方文档核实（U1），未宣称华为真实兼容。

## US4 多用户生产加固（T038–T043）
- **已验**：`tests/contract/test_account_hardening.py`（6）+`tests/unit/test_invites.py`（6）+`test_user_quota.py`（4）：注册突发 429+Retry-After+审计、窗口锁定、邀请二次兑换统一 401+并发原子（rowcount 守卫）、裸 tenant id 拒绝、配额键非负、改密旧 JWT 立即失效+调用者重发+审计无口令物质。邀请语义迁移同步更新既有 playbook/platform 测试。

## US5 多副本与密钥治理（T044–T048）
- **已验**：`tests/unit/test_key_injection_env.py`（10）：env>*_KEY_FILE>file、jwt/media base64(32B) vs secret Fernet、物化 0600、生产 REPLICAS>1 禁自动生成 fail-fast、日志只记来源。`tests/integration/test_two_replica.py`：跨副本同钥逐字节一致、RESUME_LEADER 门控、帧缓存逐副本目录。
- **BLOCKED/provisional**：T048 双副本本地基线需 docker scale api=2；ELB sticky/SFS 真实语义（U4/U5）待真实环境，不宣称"支持多副本生产"。

## US7 一键安装与分发（T052–T063）
- **已验**：`tests/unit/test_installer.py`（17）+`tests/contract/test_distribution.py`（16）+离线包回归（3）：预检、.env 随机已存在不覆盖、幂等/升级/回滚/卸载/purge、离线 manifest 合 schema、权重许可门、多源 URL/私有 token 不落日志、重包大小门（Gitee≤100MB/GitHub≤2GB，image-tar/weights 无论大小拒入 git Release）。`bash -n install.sh` + `--dry-run/--help` 实跑。
- **BLOCKED（installer_real_run=false / real_publish=false）**：T059 真机安装需干净 Linux/macOS/WSL2 测试机；T062 真实发布需 GitHub/Gitee/SWR/OBS 账号。脚本干跑/单测独立成节，不冒充真机/真实发布。

## BLOCKED 槽位汇总（诚实，待用户提供环境）
| 槽 | 任务 | 缺什么 |
|---|---|---|
| U1 | T037 | 真实华为 MaaS 网关 + Key（base_url/模型 ID 核实） |
| U2 | T029 | OBS 真实读写（CRC32 when_required 行为） |
| U3 | T029 | RDS sslmode=require/verify-full 真实连接 |
| U4 | T048 | ELB sticky / 空闲超时真实语义 |
| U5 | T048 | SFS 共享挂载真实语义 |
| U6 | T028 | docker daemon（本地 compose 实跑） |
| U7 | T029 | SWR 构建推送 + 镜像体积 |
| — | T059 | 干净 Linux/macOS/WSL2 测试机 |
| — | T062 | GitHub/Gitee/SWR/OBS 发布账号 |

## 门禁（T064/T067 收口跑批，2026-11-24）

| 门禁 | 结果 |
|---|---|
| `ruff check src tests` | ✅ All checks passed |
| `dispatch_fingerprint.py --check` | ✅ OK dbc4c5f95a060fe5（056 零冻结符号编辑） |
| `check_session_architecture.py --check --tree WORKTREE` | ✅ count_growth=0、unexpected=0、wiring 8/8（含代评审 055 T066 agent_api 重构） |
| `check_i18n.py --check` | ✅ STRINGS=720、missing=0 |
| `check-secrets.sh` | ✅ 0 命中 |
| `test_migrations_version_ledger.py` | ✅ 7 passed（V36 幂等/双方言/晚到补跑） |
| `pytest tests/unit tests/contract` | ✅ 除下列**预存/环境/排序**项外全过（均非 056 引入，单跑复核通过） |
| `web/tools/smoke.py` | ⚠️ 环境受限：Playwright chromium 下载被沙箱/网络阻断；已以 `node --check`（admin/models/api/settings/auth/welcome/chat/submit 全过）+ i18n `audit()`（missing=0、duplicates=0）替代验证 |

**非 056 的残留失败（如实列出，单跑复核）**：
- `test_memory_limit_reports_honest_failure`（unit+contract）：沙箱禁 /bin/ps 的墙钟-vs-内存计时环境性。
- `test_focus_honours_requested_frame_count`：053 T020 roi_too_large 预存。
- `test_t175_live_repo_wiring…` / `test_chdir_relative_read…`：**单跑通过**，仅全套并跑时排序干扰。
- 修复的 stale 项：a2a 品牌名（Video Arts）、registry 下一可用号 V37、reasoning-report schema 补 evidence_frames/hud_tracks 加法字段。

**结论**：056 编辑面门禁全绿；真实环境实证（U1–U8）BLOCKED 诚实登记，不以本地/合成冒充。