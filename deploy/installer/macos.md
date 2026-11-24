# macOS 安装引导 / macOS Install Guidance（056 US7 FR-036 / T055）

**复用同一脚本 / Same script**：macOS 与 Linux 共用 `scripts/install.sh`；
平台分支自动检测运行时并给出引导。原生 `.pkg` 不在 v1（需公证 + 修宪）。
macOS and Linux share `scripts/install.sh`; the platform branch detects the
runtime and prints guidance. A native `.pkg` is not in v1 (notarization +
constitution amendment required).

**验证状态 / Verification status**：本文档与脚本分支经 mock 单测覆盖；
**真机 macOS 安装验证 BLOCKED**（T059，待干净测试机），不冒充实测。
This doc and the script branch are covered by mock unit tests; **real macOS
machine verification is BLOCKED** (T059, awaiting a clean test machine) — no
impersonation of real results.

## 1. 运行时检测 / Runtime detection

`install.sh` 在 macOS 上经 `docker context show` 识别：
On macOS `install.sh` detects via `docker context show`:

| 运行时 / Runtime | 许可 / License | 默认引导 / Default guidance |
|---|---|---|
| **Colima**（开源）/ Colima (open source) | Apache-2.0，免费 / free | ✅ 推荐 / recommended |
| **Rancher Desktop**（开源）/ Rancher Desktop (open source) | Apache-2.0，免费 / free | ✅ 推荐 / recommended |
| Docker Desktop | **>250 人或 >$10M 营收的企业需付费订阅** / enterprises >250 people or >$10M revenue need a paid subscription | ⚠️ 检测到即提示许可风险 / warned when detected |
| OrbStack | 个人免费、商用需许可 / free personal, commercial license | ⚠️ 提示开源替代 / open-source alternatives noted |

**为什么默认开源 / Why open source by default**：避免 Docker Desktop 企业许可
风险（宪法合规与成本诚实）。脚本不强制卸载任何已有运行时。
To avoid Docker Desktop enterprise-license risk (constitution compliance and
honest cost). The script never force-uninstalls an existing runtime.

## 2. 开源运行时安装（Colima 示例）/ Open-source runtime install (Colima example)

```bash
# Homebrew 安装 Colima + docker CLI + compose 插件
# Install Colima + docker CLI + compose plugin via Homebrew
brew install colima docker docker-compose

# 构建需要 Docker VM ≥12GB 内存（003 T074 OOM 先例）；磁盘 ≥60GB 建议
# Building needs a Docker VM with >=12GB RAM (003 T074 OOM precedent); >=60GB disk suggested
colima start --cpu 4 --memory 12 --disk 60

# 验证 / verify
docker info
docker compose version
```

Rancher Desktop 用户：安装后在设置里启用 dockerd（moby）运行时，并确认
`docker compose` 可用。
Rancher Desktop users: enable the dockerd (moby) runtime in settings and confirm
`docker compose` works.

## 3. 一键安装 / One-shot install

```bash
bash scripts/install.sh
# 或让脚本经 Homebrew 自动引导 Colima（可选、显式）
# or let the script auto-guide Colima via Homebrew (optional, explicit)
bash scripts/install.sh --install-docker
```

预检（双语拦截，不静默失败）/ Preflight (bilingual blocking, no silent failure)：

- OS/arch：Darwin + x86_64/arm64（**Apple Silicon 用 arm64 镜像**）。
  OS/arch: Darwin + x86_64/arm64 (**Apple Silicon uses arm64 images**).
- 内存：构建模式 Docker VM ≥12GB；运行最低 4GB（`PANOPTES_MIN_RUN_MEM_GB` 可配）。
  Memory: build mode Docker VM >=12GB; runtime minimum 4GB (`PANOPTES_MIN_RUN_MEM_GB`).
- 磁盘：≥20GB（`PANOPTES_MIN_DISK_GB` 可配）。Disk: >=20GB (`PANOPTES_MIN_DISK_GB`).
- 端口：`PANOPTES_PORT`（默认 8080）占用即拦截；已安装实例重跑不拦截本栈端口。
  Port: `PANOPTES_PORT` (default 8080) conflict blocks; re-runs of an installed
  instance do not block on the stack's own port.
- Docker/Compose v2：缺失/守护进程不可达/无权限/仅 v1 → 双语原因 + 引导。
  Docker/Compose v2: missing / daemon unreachable / permission denied / v1 only
  → bilingual reason + guidance.

## 4. 幂等与数据 / Idempotency & data

- 重跑不毁数据卷（`pgdata miniodata panoptes_data`）；`deploy/.env` 已存在不覆盖。
  Re-runs never destroy data volumes; an existing `deploy/.env` is never overwritten.
- 管理员口令仅首次安装一次性展示；之后不重复回显（重置见 README）。
  The admin password is shown once at first install only (reset: see README).
- 升级/回滚/卸载/清档口径与 Linux 完全一致（`--upgrade/--rollback/--uninstall/--purge`）。
  Upgrade/rollback/uninstall/purge semantics are identical to Linux.

## 5. 国内网络 / CN networks

- 镜像拉取回退 SWR（`PANOPTES_SWR_REGISTRY`、`PANOPTES_DIST_REGION=cn`）。
  Image pulls fall back to SWR (`PANOPTES_SWR_REGISTRY`, `PANOPTES_DIST_REGION=cn`).
- 构建源可配：`APT_MIRROR`（如 `mirrors.huaweicloud.com`）、`PIP_INDEX_URL`。
  Build mirrors configurable: `APT_MIRROR` (e.g. `mirrors.huaweicloud.com`), `PIP_INDEX_URL`.
- GitHub 不可达 → Gitee/OBS 回退；完全无公网 → 离线包（见 README）。
  GitHub unreachable → Gitee/OBS fallback; fully air-gapped → offline bundle (see README).

## 6. 已知边界 / Known boundaries

- Colima 默认 NFS/virtiofs 挂载性能与 Docker Desktop 不同；大视频上传 staging
  在命名卷内，不受影响。
  Colima's default NFS/virtiofs mount performance differs from Docker Desktop;
  large upload staging lives in named volumes and is unaffected.
- 真机性能/资源基线未测（BLOCKED）；本文数值是预检门槛，不是性能承诺。
  Real-machine performance/resource baselines are untested (BLOCKED); numbers
  here are preflight thresholds, not performance promises.