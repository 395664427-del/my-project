# Data Model: 056 华为云部署就绪整改（V36）

**Date**: 2026-11-24 | **Plan**: [plan.md](plan.md) | **Research**: [research.md](research.md) R12/R13c
**迁移槽**: `V36`（注册表已分配，下一可用 V37）。单 `if _needs(db, 36):` 块，双方言 DDL（sqlite/postgresql 共享列表，类型差异处分列），守卫 ALTER（`_table_exists` + `_columns` 判重），`_record(db, 36, …)` 幂等。**只增不改不回填**（V30/V31/V35 纪律）。时基复用 V25 `timebases`，不建新表；V33 归 047 不占用。

## 1. 实体总览

| 实体 | 落位 | 性质 | 故事 |
|---|---|---|---|
| UserQuota（用户配额） | `users` 加法列 ×2 | 既有表扩展 | US4 |
| InviteCredential（邀请凭证） | `invite_credentials` 新表 | 哈希入库/单次/可过期可吊销 | US4 |
| MediaProvenance（媒体溯源） | `videos` 加法列 ×7 + `media_meta_json.provenance` | 既有表扩展 + JSON blob | US1 |
| CanonicalTimeBase 扩展 | `timebases`（V25）加法列 ×3 | 既有表扩展（047 口径） | US1 |
| GatewayCapabilities（网关能力） | `model_profiles.capabilities_json` | 既有表扩展 | US3 |
| FormatMatrix（格式接收矩阵） | `var/format_matrix/ledger.jsonl`（文件，不入 Git/DB） | 实测台账，契约 schema 约束 | US1 |
| DeploymentEvidence（部署实证） | `specs/056/validation.md` + smoke 输出（文档态） | 非 DB 实体 | US2/US5 |
| 注册/配额/改密审计 | 既有 `audit` 表新 action 值 | **不建新表**（"两套事实"禁令） | US4 |
| 运行时设置 | 既有 `settings` KV 表新键 | 无 DDL | US3/US4 |

## 2. V36 DDL（加法）

### 2.1 users 加法列（US4 / FR-024）

```sql
ALTER TABLE users ADD COLUMN storage_quota_bytes INTEGER NOT NULL DEFAULT 0;
ALTER TABLE users ADD COLUMN max_running_tasks   INTEGER NOT NULL DEFAULT 0;
```

- **0 = 不限**（沿 `tenants.call_quota` 惯例）；默认值文档化：运营建议 20GB/2 并发由管理员设置，**代码默认 0 保持既有行为不回归**。
- 校验：非负整数（镜像租户 PATCH app.py:3376-3388）；管理面 user PATCH 键集 + `repo.update_user` 白名单扩展。
- 用量**不落列**：`SELECT COALESCE(SUM(size_bytes),0) FROM storage_objects WHERE user_id=? AND deleted_at IS NULL`（R6：无计数器=无漂移/无对账机制）。
- 并发软执行声明：并发上传可越过 SUM 预检（v1 软执行 + `quota_reject` 审计；严格事务预留=v2）。

### 2.2 invite_credentials 新表（US4 / FR-023）

```sql
CREATE TABLE IF NOT EXISTS invite_credentials (
  id               TEXT PRIMARY KEY,           -- inv_<16hex>
  token_hash       TEXT NOT NULL UNIQUE,       -- SHA-256(完整令牌)，明文仅签发响应一次
  tenant_id        TEXT NOT NULL REFERENCES tenants(id),
  role             TEXT NOT NULL DEFAULT 'member',  -- member|tenant_admin（platform_admin 不可经邀请授予）
  label            TEXT NOT NULL DEFAULT '',
  created_by       TEXT NOT NULL,              -- 签发管理员 user_id
  created_at       TEXT NOT NULL,
  expires_at       TEXT,                       -- NULL=不过期（默认 168h，1–168 可配，沿游客令牌口径）
  used_at          TEXT,
  revoked_at       TEXT,
  redeemed_user_id TEXT                        -- 兑换创建的用户（审计用，nullable）
);
CREATE INDEX IF NOT EXISTS idx_invite_tenant ON invite_credentials(tenant_id);
```

- **原子兑换**（照抄 guest_tokens 模式 repo.py:1495-1501）：`UPDATE invite_credentials SET used_at=?, redeemed_user_id=? WHERE id=? AND used_at IS NULL AND revoked_at IS NULL AND (expires_at IS NULL OR expires_at>?)` + rowcount==1 守卫；失败原因统一 401 `invite_invalid`（不区分已用/过期/吊销/不存在，防探测）。
- 兑换成功 → 在目标租户**创建**用户（role 按凭证）→ 铸会话；与游客令牌（返回既有用户）语义分离，故不扩展 guest_tokens（R5：user_id NOT NULL + JOIN 污染）。
- 注册入口：有效邀请 → 加入租户；无邀请 → 自助新租户（007 FR-015 保留，限流）。
- 管理面：签发/列表/吊销（镜像游客令牌 UI admin.js:85-115）；列表只回掩码/状态，不回哈希。

### 2.3 videos 加法列（US1 / FR-003/004/005/006）

```sql
ALTER TABLE videos ADD COLUMN source_container TEXT NOT NULL DEFAULT '';  -- ffprobe format_name 原值
ALTER TABLE videos ADD COLUMN content_type     TEXT NOT NULL DEFAULT '';  -- 真实 MIME（派生映射）
ALTER TABLE videos ADD COLUMN ingest_status    TEXT NOT NULL DEFAULT 'ready';
ALTER TABLE videos ADD COLUMN normalized_key   TEXT NOT NULL DEFAULT '';  -- storage_objects kind=normalized_video
ALTER TABLE videos ADD COLUMN analysis_key     TEXT NOT NULL DEFAULT '';  -- kind=analysis_video（转码副本）
ALTER TABLE videos ADD COLUMN audio_status     TEXT NOT NULL DEFAULT '';  -- ok|dropped_broken|none
ALTER TABLE videos ADD COLUMN timebase_id      TEXT NOT NULL DEFAULT '';  -- ref V25 timebases
```

- `ingest_status ∈ {probing, normalizing, counting, ready, capability_gap, failed}`（状态机 §3.1）；旧行默认 ready 不回填。
- **原件不可变**：`videos.sha256` 恒为原件哈希；rel_path/storage_key swap 指向分析就绪文件；归一化/分析副本哈希在各自 storage_objects 行。
- `media_meta_json.provenance` 叙事 blob 遵 [contracts/media-provenance.schema.json](contracts/media-provenance.schema.json)（047 ingest_provenance 扩展）；写入经 create_video(media_meta=…) / 新 `update_video_ingest` 助手（update_video_metadata 白名单仅相机字段，不复用）。
- MIME 映射（format_name→content_type）：mov,mp4,m4a…→video/mp4；matroska→video/x-matroska；webm→video/webm；mpeg→video/mpeg；mpegts→video/mp2t；avi→video/x-msvideo；flv→video/x-flv；asf/wmv→video/x-ms-asf；ogv→video/ogg；rm→application/vnd.rn-realmedia；**归一化产物恒 video/mp4**；未知→application/octet-stream（诚实，播放端按实测）。

### 2.4 timebases（V25）加法列（US1 / FR-008，047 口径）

```sql
ALTER TABLE timebases ADD COLUMN timebase_source     TEXT NOT NULL DEFAULT 'synthesized_fallback';
ALTER TABLE timebases ADD COLUMN stream_duration_s   REAL;
ALTER TABLE timebases ADD COLUMN container_duration_s REAL;
```

- `timebase_source ∈ {measured_packet_pts, decoded_pts, verified_cfr, synthesized_fallback}`；VFR/偏差>2% MUST measured_packet_pts（宪法媒体条款）。
- PTS 表复用既有 `vfr_json`（今天恒 []）；`timebase_version=hash(n_frames|fps_num/fps_den|pts_us)` 口径不变 → **帧缓存七项指纹（055 T028）自然失效旧缓存**，无需额外失效机制（宪法 XI 指纹校验）。

### 2.5 model_profiles 加法列（US3 / FR-019）

```sql
ALTER TABLE model_profiles ADD COLUMN capabilities_json TEXT NOT NULL DEFAULT '{}';
```

- 形如 `{"supports_thinking":"auto|yes|no","supports_reasoning_effort":false}`；**不入 models_json、不入 profile_fingerprint**（能力学习不使视觉测试失效，R4）。
- 平台 probe 测试时持久化学习结果；LLMClient 启动读档案能力映射。

### 2.6 索引

```sql
CREATE INDEX IF NOT EXISTS idx_storage_user ON storage_objects(user_id);  -- 配额 SUM（今天仅 tenant+task/video）
```

## 3. 状态机

### 3.1 ingest_status（媒体入库）

```
probing ──快探失败──▶ failed（422/503 双语，临时文件清理）
   │成功
   ▼
normalizing ──cv2 经验门──┬─兼容─▶（非 faststart/非标准容器? remux : asis）─▶ counting
   │                      └─不兼容─┬─转码副本成功─▶ counting（analysis_key 写入）
   │                               └─转码失败/不可行─▶ capability_gap（可播放，分析受限显式声明）
   ▼
counting ──后台 count_frames+PTS 完成─▶ ready（n_frames/duration_s/timebase 更新）
   └──后台失败─▶ ready + provenance.ingest_error（快探值可用，精确计数缺失如实声明，不伪造）
```

- `capability_gap` 是**诚实终态**不是失败：原件可播、分析路径受限原因双语落 provenance 与能力声明（FR-004）。
- 后台计数失败不阻断入库（快探 nb_frames/duration×fps 回退链已在），但 MUST 留痕（宪法 V）。

### 3.2 InviteCredential 生命周期

```
active ──兑换(原子)──▶ used（终态）
   ├──吊销──▶ revoked（终态）
   └──到期──▶ expired（终态，查询时判定）
```
失败对外统一 `invite_invalid` 同形 401；并发兑换仅一次成功（rowcount 守卫）。

### 3.3 归一化决策树（确定性，零模型调用）

```
真实容器(format_name) + 编码(codec_name)
├─ 解码失败/无视频流 ────────────────▶ rejected_undecodable（422 双语）
├─ cv2 1帧实测兼容
│   ├─ mp4/mov 且 faststart ─────────▶ accepted_asis
│   └─ 其他容器/非 faststart ────────▶ remuxed（-c:v copy -movflags +faststart；损坏音轨 -an）
└─ cv2 不兼容
    ├─ 转码 H.264 yuv420p 成功 ──────▶ transcoded_analysis_copy（原件保留）
    └─ 失败 ─────────────────────────▶ capability_gap（显式声明）
```

## 4. 设置键与审计 action（无 DDL）

**settings KV 新键**：`model_url_allowed_hosts`（逗号分隔主机名，小写无 scheme/path；空=任意公网放行，UI 修改时双语安全提示；env 为引导默认，DB 值覆盖）。

**audit 新 action 值**（append-only 既有表）：

| action | result | 触发 |
|---|---|---|
| `register` | `rejected` | 注册限流/窗口锁定（成功已审计 app.py:613） |
| `invite_issue` / `invite_revoke` | `ok` | 管理面签发/吊销 |
| `invite_redeem` | `ok` / `rejected` | 兑换（rejected 不记原因细节） |
| `password_change` | `ok` / `rejected` | 自助改密（**永不记口令物质**） |
| `quota_reject` | `rejected` | 存储配额超额拒绝 |
| `admin_settings_update` | `ok` | 既有（allowlist 变更自动入审计） |

## 5. 关系与隔离

- 所有内容查询维持 `tenant_id + user_id` 双收窄、同形 404（宪法/007 纪律）；invite_credentials 管理面仅 platform_admin；兑换端点未鉴权可达但统一 401 防探测。
- storage_objects 新 kind（normalized_video/analysis_video）沿用租户/用户前缀键与媒体 HMAC token 口径；**原件对象永不覆盖**。
- FormatMatrix 台账是文件态实测记录（schema 约束），不是 DB 权威；受理权威永远是服务端解码验证（FR-001）。
- DeploymentEvidence 落 validation.md（轮次/哈希/ready/BLOCKED 槽位），不进 DB（避免第二事实源）。

## 6. 迁移验收

- `tests/unit/test_migrations_version_ledger.py` 扩展 V36 断言：幂等（re-apply applied==[]）、晚到仍跑、双方言 DDL 一致、源码含 `_needs(db, 36)`。
- 旧库升级：既有 videos 行 ingest_status=ready、content_type=''（播放回退现有 guess_type 直至重探——**不回填**，列表对空值如实显示"未探测"）。
- 配额默认 0：升级后所有用户不限（既有行为零回归），管理员按需收紧。

## 7. 安装器资产（US7，文件态，无新 DB 迁移）

**V36 不变**——安装器不新增表/列；安装态与清单是文件态（避免第二事实源）。

| 资产 | 落位 | 说明 |
|---|---|---|
| InstallManifest（安装清单） | 离线包 `manifest.json`（扩展 build_offline_bundle.py） | version/image_digests/arch/weights(sha256+license_cleared)/signed；HMAC 签名沿用既有原语 |
| InstallerState（安装态） | `var/install.json` | 已装版本/卷清单/admin_password_shown 标记；安装器读此判幂等/升级/回滚 |
| 生成 .env | `deploy/.env`（安装器随机生成） | 随机口令+三钥；已存在不覆盖（幂等）；不入 Git/离线包 |
| 离线包布局 | `bundle.tar.gz` | 镜像 tar(docker save)+compose+.env.example+install.sh+权重(许可门)+manifest+sig |
| 平台引导文档 | `deploy/installer/{macos.md,windows-wsl2.md}` | Colima/Rancher 开源引导；WSL2 引导；原生 Windows 声明不在 v1 |

- **权重许可门**：weights[].license_cleared=false 时离线包不内嵌该权重，install.sh 走运行时受控拉取（FR-034，D-5/D-7）。
- **数据卷持久**：pgdata/miniodata/panoptes_data 命名卷；卸载默认保留，`--purge` 显式删（FR-038）。
- 安装日志脱敏：口令/密钥不落明文（宪法 VIII，FR-040）；部署实证仍落 validation.md（非 install.json）。
- **DistributionChannel（分发渠道，FR-041/042）**：InstallManifest 扩展 `channels[]`（kind=git/registry/object-store、host、base_url、auth=pat_env/token_env/docker_login/signed_url、region）；**重包宿主规则**：镜像→registry（SWR/GHCR）、大二进制→OBS、轻量→git Release（Gitee ≤100MB/GitHub ≤2GB 大小门）；私有 token 经 env 不落日志、签名密钥不入仓库（宪法 VIII）；详见 contracts/distribution-contract.md。