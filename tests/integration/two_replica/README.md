# 双副本本地基线实跑资产（056 T048，2026-11-25 首跑全过）

quickstart §5 的可复现编排。`compose --scale api=2` 无法逐副本差异化 env
（RESUME_LEADER），且固定宿主端口会冲突；本资产以 **api（leader=1）/api-b（leader=0）
双服务 + 本机随机端口映射**等价模拟，测试直连两副本 = 无 sticky 最坏情形（替代 ELB）。

## 用法

```bash
# 1) 生成测试 env（一次性随机凭证/三钥，勿入库；var/ 已 gitignore）
#    基础项同 deploy/.env.example；另需：
#    PANOPTES_REPLICAS=2 / PANOPTES_JWT_KEY / PANOPTES_MEDIA_KEY（base64(32B)）
#    PANOPTES_SECRET_KEY（Fernet=urlsafe-base64(32B)）
#    PANOPTES_LOGIN_RATE_PER_MIN=200 / PANOPTES_LOGIN_RATE_BURST=100（抬高 IP 桶避免与用户级锁定混淆）
cp tests/integration/two_replica/env.2r.example tests/integration/two_replica/.env.2r  # 自行填值
# 负例 env：同基础项 + PANOPTES_REPLICAS=2，不含三钥 → .env.neg

# 2) fail-fast 负例（全新空卷项目，无钥 REPLICAS=2 必须拒绝启动）
bash tests/integration/two_replica/failfast.sh

# 3) 起双副本栈（独立项目名，独立卷）
docker compose -p panoptes-2r --env-file tests/integration/two_replica/.env.2r \
  -f deploy/compose.yaml -f tests/integration/two_replica/compose.two-replica.yaml up -d

# 4) 17 项跨副本检查（需 source .env.2r 进环境取管理员凭证）
set -a; . tests/integration/two_replica/.env.2r; set +a
python3 tests/integration/two_replica/check.py   # 证据 → var/two_replica/evidence.json

# 5) 拆栈
docker compose -p panoptes-2r --env-file tests/integration/two_replica/.env.2r \
  -f deploy/compose.yaml -f tests/integration/two_replica/compose.two-replica.yaml down -v
```

## 诚实边界

- 本地 bind 卷 ≠ SFS/NFS；ELB sticky/空闲超时未测（U4/U5 BLOCKED）。
- RESUME_LEADER 防双恢复：单元级 + 非 leader 正常启动验证；未注入 pending run 做真实对照。
- 首跑证据见 `specs/056-huawei-cloud-readiness/validation.md` US5 节。