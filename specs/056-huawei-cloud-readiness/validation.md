# 056 华为云部署就绪 — 验证台账（validation）

**日期**: 2026-11-24 首跑 · 2026-11-25 T028/T048 本地实跑收口 · **纪律**: 实测与投影分离；缺真实环境一律 `real_run=false` / BLOCKED 诚实，不以本地/合成冒充真实云实证；无独立 GT 不宣称准确率（宪法 VI）。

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

### T028 本地 compose 整栈实跑（2026-11-25，用户拉起干净 Docker Desktop 29.9.2/aarch64，real_run=true）
- **形态**：从已推送 HEAD（c43c909）`git worktree` 干净检出构建（隔离并发 058 未提交编辑）；测试项目 `panoptes-smoke` 独立卷，一次性随机测试凭证（var/smoke056/.env，gitignore，不入库不打印），不触碰用户真实 deploy/.env。基础镜像 python:3.12-slim / postgres:16-alpine / pgsty/silo / redis:7-alpine 全部按 compose 内 digest 直拉成功（当日 Docker Hub 直连恢复）。
- **结果**：`smoke_compose.sh --rounds 3` **全过**——ready→登录→第二租户→上传→scan→succeeded（每轮 3–4s）→产物 200→跨租户 404→媒体 Range 206；**worker 重启后第 4 轮通过**（租约恢复）。
- **down/up 一致性**：整栈 `down`（保留卷）→`up`→ready→同任务终态保持 succeeded；`player_package.json` SHA-256 `7d273ddd…d980` 与原视频 SHA-256 `468024e3…1e60` **before/after 逐字节一致**（两轮独立任务复证）。
- **实跑抓出并修复 3 个部署 bug**（离线测试全绿但容器内必炸，T028 存在的理由）：
  1. **redis cap_drop ALL 崩溃循环**：redis-alpine 入口 root 下 `setpriv` 降权需 CAP_SETUID，被 cap_drop ALL 抽掉 → `setresuid EPERM`。修复=直接 `user: "999:1000"` 启动（入口跳过降权分支），**保留** cap_drop ALL/read_only（比 postgres 豁免更严）。
  2. **PG INTEGER 32 位溢出**：V36 `users.storage_quota_bytes INTEGER DEFAULT 20GiB` → PostgreSQL `NumericValueOutOfRange`（SQLite INTEGER 是 64 位所以单测全绿）。修复=BIGINT（双方言兼容）；V36 此前从未在任何 PG 成功应用，DDL 修正不构成已应用迁移漂移。
  3. **镜像漏 specs/ 契约**：`.dockerignore` 排除 specs + Dockerfile 未 COPY → 运行时读 `specs/041/…/trace-event.schema.json` 等 FileNotFoundError，chat/trace 路径 500。修复=Dockerfile `COPY specs ./specs`（≈34MB 已提交非密文档）+ .dockerignore 放行。
  4. **install.sh /dev/tty 探测假阳性**（全套回归抓出）：macOS 无控制终端时 `[ -w /dev/tty ]` 仍真 → `> /dev/tty` 打开 ENXIO → set -e 退出（离线安装测试 2 项失败；CI 无 TTY 同炸）。修复=子壳真实打开探测 `( : > /dev/tty ) 2>/dev/null`；test_installer 23 项复跑全绿。
  - 回归钉住：`tests/unit/test_deploy_live_fixes_056.py`（4 条）。
- **构建环境情报（非产品缺陷）**：华为 apt 镜像从本机下载 30MB 级大包循环失败（libllvm19/mesa-libgallium/libz3-4）；本机 DNS 代理 fake-IP 模式使 Docker VM 间歇解析到 198.18.x 保留段。测试构建改用 TUNA 镜像 + AliDNS DoH 真实 IP 钉扎（var/smoke056/compose.build-dns.yaml，仅测试用）。**华为 ECS 内网 mirrors.huaweicloud.com 不受此影响**，T029 演练时复核。
- **BLOCKED（real_run=false）**：T029 华为演练仍需 **RDS/OBS/SWR/ELB** 真实环境（U2/U3/U7）。

## US3 模型接入（T030–T037）
- **已验**：`tests/contract/test_model_access.py`（35）+`tests/unit/test_modelconfig_056.py`（34）：白名单 DB 覆盖免重启、非法主机 422、huawei-maas 预设、import-local 未知网关→custom+空模型名、capabilities no/yes/auto、4xx 不盲重试、capabilities 不入 profile_fingerprint。邻接回归 110 通过。
- **BLOCKED（real_model_run=false）**：T037 gt_v2 网关切换回归需**真实 MaaS 网关+Key**；huawei-maas `base_url`/模型 ID 留空待华为官方文档核实（U1），未宣称华为真实兼容。


### 诊断根因化 + 一键连接诊断（2026-11-25 晚，用户实跑反馈驱动）
- 用户容器实跑反馈「粘贴 Key 后调用失败、不说为什么」。根因＝本机 fake-IP DNS 使 SSRF 门拦截专属网关（已白名单解除）+ 失败诊断不透明确。
- 落地：`dns_verdict`/`explain_block`/`diagnose`（modelconfig）+ `POST /api/model/doctor` + 前端「一键诊断」逐步面板与测试失败根因/处置块；probe 加法 root_cause/remedy（错误码契约不变）。
- 验证：unit 7 + contract 3 绿；邻接 88 绿；容器内对真实网关实测四步判定符合预期（dns warn fake-IP / ssrf ok / gateway 401 未带钥 / models skip）；zh/en 10 键配对 missing=0。


### 模型接入一键化（2026-11-25 夜，DSH 参照设计驱动）
- 设计稿 `docs/design/model-onboarding-autoflow.md`（参照 DSH 安装版 providers.zh.md 五原则）。
- **深层根因发现**：旧大表单保存走 `PUT /api/model/config`（model_config 表），而 resolve 只读档案表——保存后不影响聊天/分析（死路）。一键化把主保存改走档案 create/update→test→activate 真实路径。
- 后端加法：`modelconfig.suggest_roles`（快/强名称启发式默认建议，非能力断言）+ `/api/model/available` 响应 suggested_fast/strong；单元 5 绿。
- 契约 5 绿（test_model_onboarding_api）：探测不落脚、保存→验证→激活三态、缺视觉 activate 409 不假装、跨用户同形 404、旧 PUT 兼容保留。
- 前端编排落地（子代理实现+lead 审查纠偏）：芯片选择/保存并启用/密钥芯片/三态状态；复用并发 autoFetch 不重写。
- lead 拍板纠偏：① autoTiers/autoFetch 成功分支加守卫——**不覆盖用户已选**快/强与模型列表（仅空时播种）；② 三态分类修 bug：认证/网络失败归 failed（带根因+处置），仅"全模型缺视觉"归 vision_missing（classifyTest 共享函数）；③ 失败芯片渲染根因+怎么办+重测。
- **浏览器 E2E 实跑通过**（var/smoke056/onboarding_e2e.py + onboarding_e2e.png）：临时用户→填 URL+假 Key→自动探测显示"网关拒绝了凭证(HTTP 401)+手动/重试引导"→手动录入同等可用→保存并启用→failed 芯片含 401 根因+处置+重测；截图核对视觉符合设计。
- 模型面回归 89 绿；dispatch dbc4c5f9 / i18n 0 / secrets 0。

## US4 多用户生产加固（T038–T043）
- **已验**：`tests/contract/test_account_hardening.py`（6）+`tests/unit/test_invites.py`（6）+`test_user_quota.py`（4）：注册突发 429+Retry-After+审计、窗口锁定、邀请二次兑换统一 401+并发原子（rowcount 守卫）、裸 tenant id 拒绝、配额键非负、改密旧 JWT 立即失效+调用者重发+审计无口令物质。邀请语义迁移同步更新既有 playbook/platform 测试。

## US5 多副本与密钥治理（T044–T048）
- **已验**：`tests/unit/test_key_injection_env.py`（10）：env>*_KEY_FILE>file、jwt/media base64(32B) vs secret Fernet、物化 0600、生产 REPLICAS>1 禁自动生成 fail-fast、日志只记来源。`tests/integration/test_two_replica.py`：跨副本同钥逐字节一致、RESUME_LEADER 门控、帧缓存逐副本目录。

### T048 双副本本地基线实跑（2026-11-25，real_run=true，provisional）
- **形态**：项目 `panoptes-2r`，三钥统一 env 注入（测试随机钥）+ `PANOPTES_REPLICAS=2`；compose `--scale` 无法逐副本差异化 env，故以 **api（leader=1）/api-b（leader=0）双服务**等价模拟 scale=2（var/smoke056/compose.two-replica.yaml，仅测试用）；端口本机随机映射、测试直连两副本 = **无 sticky 最坏情形**（替代 ELB）。
- **结果：17 项跨副本检查全过**（var/smoke056/two_replica_evidence.json）：
  - 两副本 `rate_limit_backend=redis`（共享限流口径）；
  - A 登录 cookie 在 B 直接有效（JWT 互认）+ B 独立登录同账号；第二租户经 B 注册（共享 DB）；
  - A 上传/提交 scan → **B 轮询至 succeeded**（跨副本队列）→ B 取产物 200；
  - A 签发媒体 token 在 B 取回 200 且 SHA-256 逐字节一致（`468024e3…`）+ B Range 206；跨租户经 B 同形 404；
  - **共享登录锁定**：牺牲账号 A 错 4 次 + B 错 4 次（8×401）→ 第 9 次正确口令仍 429（失败计数走共享 DB；IP 令牌桶测试期抬高避免混淆，如实记录）；
  - **异步 deep run 受理即落**：A 202+run_id → B 读 run 200 → B events 无 Accept 回 JSON 快照（terminal=true，items=6，不卡 SSE）→ A 显式 Accept 回 SSE 流 200（跨副本重连可读）。
- **fail-fast 负例**：全新空卷项目 `panoptes-neg`，`REPLICAS=2` 无三钥 → api 拒绝启动 exit=1，`RuntimeError: … PANOPTES_REPLICAS>1 requires injected/pre-existing keys (auto-generation forbidden): jwt,media,secret`（var/smoke056/failfast.log）。
- **诚实边界**：RESUME_LEADER 防双恢复仅单元级 + 非 leader 副本正常启动服务验证，未注入 pending run 做真实双恢复对照；**ELB sticky/空闲超时（U4）与 SFS 并发写（U5）真实语义未测**——本地 bind 卷≠NFS，不宣称"支持多副本生产"。
- **BLOCKED/provisional**：U4/U5 待真实华为环境。

## US7 一键安装与分发（T052–T063）
- **已验**：`tests/unit/test_installer.py`（17）+`tests/contract/test_distribution.py`（16）+离线包回归（3）：预检、.env 随机已存在不覆盖、幂等/升级/回滚/卸载/purge、离线 manifest 合 schema、权重许可门、多源 URL/私有 token 不落日志、重包大小门（Gitee≤100MB/GitHub≤2GB，image-tar/weights 无论大小拒入 git Release）。`bash -n install.sh` + `--dry-run/--help` 实跑。
- **BLOCKED（installer_real_run=false / real_publish=false）**：T059 真机安装需干净 Linux/macOS/WSL2 测试机；T062 真实发布需 GitHub/Gitee/SWR/OBS 账号。脚本干跑/单测独立成节，不冒充真机/真实发布。

## BLOCKED 槽位汇总（诚实，待用户提供环境）
| 槽 | 任务 | 缺什么 |
|---|---|---|
| U1 | T037 | 真实华为 MaaS 网关 + Key（base_url/模型 ID 核实） |
| U2 | T029 | OBS 真实读写（CRC32 when_required 行为） |
| U3 | T029 | RDS sslmode=require/verify-full 真实连接 |
| U4 | T048 | ELB sticky / 空闲超时真实语义（本地基线 2026-11-25 已过，17 项） |
| U5 | T048 | SFS 共享挂载真实语义（本地 bind 卷≠NFS） |
| ~~U6~~ | ~~T028~~ | ✅ 已解除（2026-11-25 干净 Docker 整栈实跑全过，见 US2 节） |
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