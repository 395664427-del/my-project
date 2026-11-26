# 部署形态与边缘同步（011）

> 目标：同一套领域包/Recipe 在云端、本地 Linux、混合边缘、边缘独立与气隙环境运行；
> 能力差异必须声明，不能把“没部署”写成“没有异常”。

## 1. 五种 profile

声明文件在 `deploy/profiles/*.yml`，由 `panoptes.platform.profiles` 加载；
`GET /api/agent/deployment` 返回当前 profile 与全部声明。

| profile | 数据驻留 | 模型放置 | 离线 | 同步策略 |
|---|---|---|---|---|
| `cloud` | 区域 | central | 否 | none |
| `on_prem` | 客户机房 | central | 否 | none |
| `hybrid` | 客户机房 | central + edge | 否 | edge → central |
| `edge` | 站点 | edge | 是 | 双向，冲突保留双方证据 |
| `air_gapped` | 站点 | edge | 是 | 人工签名离线包 |

`profile` 是**声明**；实际能力健康仍由 `GET /api/agent/capabilities` 按配置探测。
两者不一致时以 health 为准，并在界面说明。

## 2. 环境变量

```bash
PANOPTES_DEPLOYMENT_PROFILE=edge      # cloud|on_prem|hybrid|edge|air_gapped
PANOPTES_DB_URL=postgresql://...
PANOPTES_STORAGE_BACKEND=s3
PANOPTES_RETRIEVAL_EMBEDDER=stub      # 边缘无向量模型时如实降级
PANOPTES_MCP_ENABLED=0
PANOPTES_A2A_ENABLED=0
```

气隙部署不要设置任何公网模型网关；`allow_local_model_urls`/`allow_insecure_model_urls`
在生产必须关闭（`create_app` 会 fail-fast）。

## 3. 边缘同步

边缘产生的 Observation 通过 `POST /api/agent/edge/merge` 批量提交：

```json
{"observations": [{ "observation_id": "obs_...", "source": {"type": "frame", "id": "..."}, "time": {...}, "modality": "visual", "content": {...}, "method": {...}, "confidence": {...} }]}
```

行为：

- 同一 `observation_id` 且语义字段一致 → `duplicates`，不重复写入；
- 同 id 但内容不同 → **不覆盖**：本地保留，远端写成新 Observation，并写
  `edge_sync_conflicts`；`GET /api/agent/edge/conflicts` 可见；
- 非法 Observation 逐条 `rejected`，不影响其他条目；
- 所有查询按 `tenant_id + user_id` 收窄。

**未验证**：没有在真实边缘节点上做 24 小时断网连续运行与恢复同步；当前只有
单元/集成级冲突测试。

## 4. 离线包

```bash
panoptes-agent-bundle build deploy/profiles docs/agentic-video-platform \
  --out /tmp/panoptes-offline.tar.gz \
  --signing-key-file /secure/offline.key

python scripts/build_offline_bundle.py verify /tmp/panoptes-offline.tar.gz \
  --signing-key-file /secure/offline.key
```

- 包内 `manifest.json` 记录每个文件的 sha256；`manifest.sig` 是 manifest 的 HMAC。
- 默认拒绝 `.env`、`var/`、`credentials/`、`oauth/`、`*.key` 等路径。
- 没有密钥时生成 `signed=false` 包，校验会拒绝把它当成已签名包。
- 签名密钥不进入仓库；本仓库没有生产签名密钥。

## 5. 升级/回滚

1. 备份 `var/platform.db`（或 PostgreSQL）与对象存储清单；
2. 运行迁移（启动即执行，v6–v10 全部为加法）；
3. 验证 `GET /api/health/ready`、`GET /api/agent/capabilities`、`GET /api/agent/deployment`；
4. 包版本回滚用 `POST /api/agent/packs/{pack_id}/rollback`；灰度用
   `POST /api/agent/packs/{pack_id}/rollout`（0–100，按租户稳定分桶）；
5. 应用回滚到上一镜像后，数据库保持向前兼容（只增列/表）。

## 6. 已知限制

- MCP/A2A 适配器是最小实现；没有官方 SDK 互通回归（057 跟进）。
- 边缘 profile 的 LLM/VLM/embedding 标记为 `requires_central_for`；离线时相关能力
  应显示不可用，而不是用弱模型替代。
- 气隙部署没有真实离线升级演练记录。
- 多副本为**有界就绪**（056 US5）：持久 run 的 SSE 已 DB 流式跨副本安全；legacy 进程内总线
  无 sticky 时跨副本重连可能丢事件（如实声明，见 §7）。真实 ELB/SFS 语义待验证（provisional）。

## 7. 多副本部署（056 US5）

**必须共享（一个 SFS/NFS 挂载到 `PANOPTES_VAR_DIR=/data` 即可）**：
- 三钥（`jwt.key`/`media.key`/`secret.key`）——或经 env/`*_KEY_FILE` 统一注入（推荐）；
- `progress/`、`tasks/` run 目录、`recipe_overrides/`、上传 staging。
- DB（RDS PostgreSQL）与对象存储（OBS）本就是共享真相。

**可逐副本（不必共享）**：帧缓存（纯 sha256 键控，miss=重算），经 `PANOPTES_FRAME_CACHE_DIR`
指向本地盘即可。

**硬性要求**：
- `PANOPTES_REPLICAS>1` 且生产 ⇒ 三钥必须 env/预存注入，**禁止自动生成**（启动 fail-fast）；
- **Redis 必须**（限流/登录锁定跨进程一致）；
- **ELB sticky session 必须**（legacy SSE 总线无 sticky 会跨副本丢事件）；ELB 空闲超时 **> 心跳**
  （建议 ≥60s > 心跳 15s/5s）；
- `PANOPTES_RESUME_LEADER`：仅 leader 副本恢复 pending run（防双副本重复恢复），非 leader 诚实跳过。

**口径**：2 副本本地基线为 provisional；真实 ELB sticky/SFS 语义未验证前**不宣称"支持多副本生产"**。
华为模板见 `deploy/huawei/README.md`。

## 8. GC 定时化（056 US6 / T051）

产物清理默认 **dry-run 保留**，`RETENTION_DAYS>0` 才真清。宿主定时（二选一）：

```bash
# cron（每日 03:30，真清需显式 --apply）
30 3 * * * cd /opt/panoptes && docker compose -f deploy/compose.yaml run --rm gc \
  python -m panoptes.platform gc --apply >> /var/log/panoptes-gc.log 2>&1
```

```ini
# systemd timer（panoptes-gc.service + .timer，OnCalendar=daily）
[Service]
Type=oneshot
WorkingDirectory=/opt/panoptes
ExecStart=/usr/bin/docker compose -f deploy/compose.yaml run --rm gc python -m panoptes.platform gc --apply
```

- 清理只针对**超过保留期**的产物；未到期不受影响；清理写审计（可查）。
- 卸载默认保留数据卷，`install.sh --purge` 才显式删卷（二次确认）。

## 9. 模型档案隔离口径（056 US4 / FR-026 / T043）

- `model_profiles.scope` 只有 `user`（属主 `owner_id`=user_id）与 `system`（全局，`owner_id=""`）两种，
  **没有 `tenant_id` 列——这是显式设计，不是遗漏**：模型接入是"个人/全局"资源，不按租户切分。
- `system` 默认档案跨租户共享，由 **platform_admin** 治理（签发/修改/测试）；普通用户只能管自己的 `user` 档案。
- 用户档案属主校验同形 404（跨用户/不存在不可区分）；凭证只回掩码，完整 Key 永不出库。
- 含义：同一租户内不同用户可各自配自己的模型；租户级隔离靠内容查询的 `tenant_id+user_id` 双收窄，
  而非模型档案。

## 10. 上传限制与断点续传口径（056 US6 / T049，SHOULD 诚实声明）

- **v1 为单请求上传**，上限 `max_upload_mb`（默认 512MB，管理员可调）。**未实现分片断点续传**——
  界面如实声明单请求限制，不假装支持续传。
- 大文件经反向代理时须调高超时（Caddy/ELB `read_timeout`/`idle_timeout` ≥ 上传耗时），否则代理先断；
  华为 ELB 空闲超时建议 ≥60s（见 §7）。
- 上传失败可重新整文件上传（原件按内容 sha256 去重登记）；中断不产生半成品资产。
- 断点续传列为后续可选演进；引入前不宣称"支持续传"。
