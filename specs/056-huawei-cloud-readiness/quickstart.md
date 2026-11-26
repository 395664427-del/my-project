# Quickstart: 056 华为云部署就绪整改 — 验证指引

**Plan**: [plan.md](plan.md) | **Contracts**: [contracts/](contracts/) | **Data Model**: [data-model.md](data-model.md)
**纪律**: 离线测试通过 ≠ 华为云实证；真实环境/网关缺失项 **BLOCKED 诚实**（`real_run=false`、`quality_conclusion=null`），不得以本地结果冒充（宪法 V/VI）。所有质量指标 provisional。

## 0. 前置

```bash
# 055 工作树先提交过门禁（FR-011 前置，E6）
ruff check src tests
pytest tests/unit -q
python scripts/dispatch_fingerprint.py --check        # dbc4c5f95a060fe5 不变
python scripts/check_i18n.py --check                  # missing=0
bash scripts/check-secrets.sh                         # 0 新增命中（topk_ 预存误报除外）
# 本地工具链
which ffmpeg ffprobe && ffmpeg -version | head -1     # 矩阵合成依赖
```

## 1. US1 格式上传与归一化（MVP）

```bash
# 单元/契约（离线）
pytest tests/unit/test_media_normalize.py tests/contract/test_upload_format.py -q
# 合成矩阵：eval/videos 种子 × ≥20 容器/编码 → 逐格式受理/归一化/cv2 经验门/台账
python scripts/format_matrix.py --synthetic --out var/format_matrix/ledger.jsonl
# 真实语料验收（本机已有，不入 Git）：22 段 MPEG-PS + 4K VFR
python scripts/format_matrix.py --real /Users/jameswang/Desktop/videoTest --out var/format_matrix/ledger.jsonl
```

**期望**：
- 台账逐行合 [format-matrix.schema.json](contracts/format-matrix.schema.json)；可解码受理率 100%；不可解码 100% 双语拒绝（422/503），裸 500 计数 0。
- MPEG-PS 伪装 .mp4 + 损坏 mp2：remux faststart + `audio_status=dropped_broken` + 原件哈希不变；浏览器 Range 可播；三口径时基误差 <0.1s（22/22）。
- mkv/webm/flv 登记真实 MIME（非 video/mp4）；cv2 不兼容编码 → 转码分析副本或 capability_gap 显式声明。
- 前端：首页/聊天拖入 .flv/.wmv 不再被门禁拦截（Playwright 冒烟 `python web/tools/smoke.py`）。
- 大文件快探 ≤60s 返回（provisional），count_frames 后台、ingest_status 可轮询。

## 2. US2 华为云部署实证

```bash
# 本地重验（当前 HEAD，偿还 2026-10-20 后验证债）——必须先过
bash scripts/smoke_compose.sh                          # ×3 轮 + worker 重启（2026-11-25 实跑全过）
bash scripts/smoke_down_up.sh                          # 整栈 down/up 产物 SHA-256 一致（同日实跑全过）
# 华为真实环境（⚠ 用户提供 RDS/OBS/SWR/ELB 后）
docker compose -f deploy/compose.yaml -f deploy/huawei/compose.huawei.yaml --env-file deploy/huawei/.env.huawei up -d --build
BASE_URL=https://<ELB 域名> bash scripts/smoke_compose.sh
pytest tests/integration/test_obs_rds.py -q            # integration_s3/integration_pg marker，env 守卫 skip-if-unset
```

**期望**：ready 全绿；上传→任务→产物可取回；重启/down-up 终态明确、产物哈希一致；OBS multipart/Range/CRC32 行为记录（U2）；RDS sslmode 记录（U3）；权重 OBS 下载 sha256 通过（U7）；能力接口降级项 100% 声明。
**BLOCKED 诚实**：无华为环境 → validation 记 `huawei_real_run=false`，本地 3 轮证据独立成节，不冒充。

## 3. US3 模型接入

```bash
pytest tests/contract/test_model_access.py tests/unit/test_model_url_guard.py -q   # 离线：白名单 DB 覆盖/预设/协商三分支
# 真实 MaaS（⚠ 用户提供端点+Key 后）：管理台建档案→拉取模型→带图测试→激活→聊天可用
# 网关切换回归（宪法 VI）
python scripts/eval_033_gt.py --gt eval/seed/gt_v2.yaml --profile <新档案>   # 前后对比表落 validation
```

**期望**：白名单 UI 修改免重启生效（API+worker 一致）；非法主机 422；空值安全提示；huawei-maas 预设可选；import-local 未知网关 → custom+空模型名（不猜）；thinking 协商 no/yes/auto 三分支契约通过；4xx 不盲重试。
**BLOCKED 诚实**：MaaS 未提供 → 预设 base_url/模型 ID 标"待核实"，兼容宣称禁止；gt_v2 回归 `real_model_run=false` exit 诚实。

## 4. US4 账号加固

```bash
pytest tests/contract/test_account_hardening.py tests/unit/test_user_quota.py tests/unit/test_invites.py -q
```

**期望**：注册突发 → 429+Retry-After+audit；邀请凭证二次兑换统一 401（并发仅一次成功）；裸 tenant id 作邀请码被拒；配额超额 413 双语+审计、既有数据不删；自助改密 → 旧 JWT 立即失效、调用者会话重发、其他设备退出（UI 文案双语）；弱口令 422；审计无口令物质。

## 5. US5 多副本与密钥（provisional）

```bash
pytest tests/unit/test_key_injection_env.py -q         # env>file 优先/编码差异/物化 0600/REPLICAS>1 fail-fast
# 本地双副本实跑编排（2026-11-25 首跑 17 项全过；api/api-b 双服务等价 scale=2，
# 逐副本 RESUME_LEADER + 本机随机端口直连 = 无 sticky 最坏情形）：
bash tests/integration/two_replica/failfast.sh         # 负例：无三钥 REPLICAS=2 拒绝启动
# 起栈 + 17 项跨副本检查：见 tests/integration/two_replica/README.md
pytest tests/integration/test_two_replica.py -q        # 单元级：同钥一致/leader 门控/帧缓存逐副本
```

**期望**：A 登录 B 取媒体有效；未注入钥多副本启动 fail-fast；RESUME_LEADER 门控防双恢复；legacy SSE 无 sticky 边界如实记录。
**BLOCKED 诚实**：ELB/SFS 真实语义（U4/U5）未测 → provisional，不宣称"支持多副本生产"。

## 6. US6 演进（P3）

断点续传：实现则中断恢复不重传契约测试；未实现则界面限制声明检查。向量评估：报告含口径对照+成本（不静默替换）。GC：cron `gc --apply` 清理过期产物审计可查、未到期不受影响。

## 7. US7 跨平台一键安装（provisional）

```bash
# 离线契约/单测（无真机，mock 预检/.env 生成/幂等/manifest/许可门）
pytest tests/unit/test_installer.py -q
# Linux 在线一键（⚠ 需干净测试机；本机干跑仅验脚本逻辑，不冒充真机安装）
bash scripts/install.sh                 # 预检→随机 .env→串行构建→等 ready→打印 URL+一次性口令
BASE_URL=http://127.0.0.1:8080 bash scripts/smoke_compose.sh   # 安装后冒烟
# 离线包构建 + 无公网安装
python scripts/build_offline_bundle.py --images --weights --out /tmp/panoptes-bundle.tar.gz
# 目标机：docker load -i images.tar && bash install.sh --offline
# 幂等/升级/回滚/卸载
bash scripts/install.sh                 # 重跑不毁数据卷
bash scripts/install.sh --upgrade       # 新 digest + 加法迁移
bash scripts/install.sh --rollback      # 上一镜像
bash scripts/install.sh --uninstall     # 默认保留卷；--purge 显式删
```

**期望**：干净 Linux 机达 ready + 上传→任务→产物冒烟过 + 打印一次性口令（日志无明文）；离线无公网装成功；重跑幂等；低配/端口冲突/架构不符预检双语拦截；权重未过许可审查则离线包不内嵌（运行时拉取声明）。
**macOS/WSL2**：按 deploy/installer/{macos.md,windows-wsl2.md} 引导（Colima/Rancher 开源、WSL2）后复用脚本。
**BLOCKED 诚实**：无干净 Linux/macOS/WSL2 测试机 → validation 记 `installer_real_run=false`，脚本干跑/单测证据独立成节，不冒充真机安装（SC-009）。

**分发渠道（FR-041/042 / SC-010）**：
```bash
pytest tests/contract/test_distribution.py -q     # 多源 URL/私有 token 不落日志/sha256+签名/重包大小门/回退
# 发布流水线（⚠ 需真实 GitHub/Gitee/SWR/OBS 账号；私有 token 经 env）
python scripts/release_publish.py --tag v0.x --registry swr.<region>.myhuaweicloud.com --obs-bucket <bucket>
# 校验：镜像 digest 固定 + OBS 离线包 + GitHub/Gitee 轻量 Release（install.sh+manifest+sha256）+ 重包未入 git Release
```
**期望**：私有渠道 token 鉴权下载成功且日志无明文；国内 Gitee/SWR/OBS 可达；重包（镜像 tar/权重）走 registry/OBS 而非 git Release（Gitee ≤100MB/GitHub ≤2GB 门）；权重内嵌须许可审查。**无真实发布账号 → BLOCKED 诚实（SC-010）。**

## 8. 收口门禁（每次合并前）

```bash
ruff check src tests
pytest tests/unit tests/contract -q
python scripts/dispatch_fingerprint.py --check                     # 不变（056 零冻结符号编辑）
python scripts/check_session_architecture.py --check --tree WORKTREE  # count_growth=0
python scripts/check_i18n.py --check                               # missing=0
bash scripts/check-secrets.sh                                      # 0 新增
python web/tools/smoke.py                                          # 19 页双语冒烟
pytest tests/unit/test_migrations_version_ledger.py -q             # V36 幂等/双方言
```

validation.md 逐 US 落证据；BLOCKED 槽位（U1–U8）诚实登记；provisional 纪律延续。