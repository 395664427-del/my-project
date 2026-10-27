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

- MCP/A2A 适配器是最小实现；没有官方 SDK 互通回归，也没有多副本 SSE。
- 边缘 profile 的 LLM/VLM/embedding 标记为 `requires_central_for`；离线时相关能力
  应显示不可用，而不是用弱模型替代。
- 气隙部署没有真实离线升级演练记录。
