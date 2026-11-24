# 分发渠道与发布流水线 / Distribution Channels & Release Pipeline（056 US7 FR-041/042 / T063）

**核心规则 / Core rule**：**重包不入 git Release**——镜像走 registry、大二进制走
对象存储、git 只放轻量安装器/清单/校验和。
**Heavy packages never enter git Releases** — images go to registries, large
binaries to object storage, git holds only lightweight installer/manifest/checksums.

**验证状态 / Verification status**：渠道解析/大小门/签名校验/回退经契约测试
（`tests/contract/test_distribution.py`）；**真实发布账号缺失 → 干跑/blocked，
不冒充真实发布**（SC-010 provisional）。
Channel resolution / size gates / signature verification / fallback are covered
by contract tests; **without real publish accounts the pipeline dry-runs or
reports blocked — it never impersonates a real publish** (SC-010 provisional).

## 1. 分发矩阵（什么放哪）/ Distribution matrix (what goes where)

| 资产 / Asset | 国际 / Intl | 国内（私有）/ CN (private) | 限制/理由 / Limit & rationale |
|---|---|---|---|
| 源码 / install.sh / manifest / sha256 | GitHub | Gitee private 镜像 / Gitee private mirror | 小文件，git 擅长 / small files, git's strength |
| **Docker 镜像** / Docker images | GHCR（ghcr.io） | **华为 SWR** / Huawei SWR | 容器仓库专责，不进 git / registry's job, never git |
| 离线镜像 tar / 权重（大二进制）/ image tar / weights | OBS/S3（**不入 git Release**）/ OBS/S3 (**not git Releases**) | **华为 OBS** / Huawei OBS | FR-042 重包红线 / FR-042 heavy-package red line |
| 小发布附件（install.sh / checksum）/ small release assets | GitHub Releases（≤2GB/文件）/ (≤2GB/file) | Gitee Releases（≤100MB/附件）/ (≤100MB/asset) | 平台限制 / platform limits |

平台限制来源 / Platform limit sources：[GitHub Release 2GB/file](https://github.com/orgs/community/discussions/196657)、
[Gitee 附件 100MB/仓库 1GB](https://help.gitee.com/repository/release/create)。

**重包大小门 / Heavy-package size gate**（`release_publish.py release_asset_gate`）：
- `kind ∈ {image-tar, weights}`：**无论大小**拒绝入 git Release，引导 OBS/registry。
  `kind ∈ {image-tar, weights}`: refused for git Releases **regardless of size**;
  routed to OBS/registry.
- 轻量附件：Gitee 单附件 ≤100MB、GitHub 单文件 ≤2GB；超限拒绝并引导 OBS/registry。
  Light assets: Gitee ≤100MB/asset, GitHub ≤2GB/file; over-limit refused with
  OBS/registry guidance.

## 2. 私有渠道鉴权（宪法 VIII）/ Private channel auth (constitution VIII)

| 渠道 / Channel | 鉴权 / Auth | env 注入 / env injection |
|---|---|---|
| GitHub private | PAT（`Authorization: token …`） | `PANOPTES_GITHUB_TOKEN` |
| Gitee private | 私人令牌 / private token | `PANOPTES_GITEE_TOKEN` |
| SWR/GHCR 私有镜像 / private images | docker login（`--password-stdin`） | `PANOPTES_REGISTRY_USER` / `PANOPTES_REGISTRY_PASSWORD` |
| OBS/S3 私有桶 / private bucket | 签名 URL 或 AK/SK / signed URL or AK/SK | `PANOPTES_S3_ACCESS_KEY` / `PANOPTES_S3_SECRET_KEY`（既有 / existing） |

纪律 / Discipline：
- token **只经 env**（CI secrets），绝不入仓库、绝不落日志；报告只记渠道
  host/base_url/auth 形态。`install.sh` 日志经 `redact_text` 脱敏；
  `release_publish.py` 经 `redact()`。
  Tokens **only via env** (CI secrets), never in the repo or logs; reports record
  only channel host/base_url/auth kind. Logs are redacted in both scripts.
- registry 口令经 `--password-stdin`，不进 argv（ps 可见面）。
  Registry passwords go through `--password-stdin`, never argv (ps-visible).
- 下载 **MUST sha256 + manifest 签名校验**（沿用 `build_offline_bundle.py` HMAC
  原语）；校验失败拒绝安装/升级。下载 manifest 必须附 `--manifest-sha256`。
  Downloads **must pass sha256 + manifest signature verification** (existing HMAC
  primitives); failures refuse install/upgrade. Downloaded manifests require
  `--manifest-sha256`.
- 签名密钥不入仓库；CI 经 secrets 物化到 runner 临时文件，用后即删。
  Signing keys never enter the repo; CI materializes them to a runner temp file
  from secrets and deletes it after use.
- 权重许可（D-5/D-7）private 不豁免：`license_cleared=false` 不内嵌、不发布。
  Weight licensing (D-5/D-7) is not waived by private channels:
  `license_cleared=false` → not embedded, not published.

## 3. install.sh 多源下载 / Multi-source download

base URL 可配 / Configurable base URLs：

| env | 默认 / Default | 用途 / Purpose |
|---|---|---|
| `PANOPTES_DIST_GITHUB` | `https://github.com/video-arts/panoptes` | 源码/脚本/轻量 manifest / source/scripts/light manifest |
| `PANOPTES_DIST_GITEE` | （未设不启用）/ (unset = disabled) | 国内 git 镜像 / CN git mirror |
| `PANOPTES_DIST_OBS` | （未设不启用）/ (unset = disabled) | 大二进制/离线包 / large binaries/offline bundle |
| `PANOPTES_REGISTRY` | `ghcr.io` | 国际镜像 / intl images |
| `PANOPTES_SWR_REGISTRY` | （未设不启用）/ (unset = disabled) | 华为 SWR，如 `swr.cn-north-4.myhuaweicloud.com` |
| `PANOPTES_DIST_REGION` | `intl` | `cn` 时国内渠道优先 / CN-first when `cn` |

回退 / Fallback：默认 intl 优先（GitHub/GHCR），不可达自动回退国内
（Gitee/SWR/OBS）；`PANOPTES_DIST_REGION=cn` 反转顺序。**离线包不依赖在线 git**。
Default intl-first with automatic CN fallback; `cn` reverses the order.
**Offline bundles never depend on online git.**

渠道记入 InstallManifest / Channels recorded in InstallManifest：
`var/install.json channels[]`（kind/host/base_url/auth/region/verified），
只记形态不记 token 值。
`var/install.json channels[]` (kind/host/base_url/auth/region/verified) — kind
only, never token values.

## 4. 发布流水线 / Release pipeline（scripts/release_publish.py）

```text
build（串行，防 OOM）→ push 镜像 SWR/GHCR（digest 固定）→ 离线包上传 OBS
→ GitHub/Gitee Release 附 install.sh + manifest.json + sha256（轻量）
→ 双仓库同步（git push tag 两 remote）→ 统一 manifest 校验
build (serial, anti-OOM) -> push images SWR/GHCR (digest-pinned) -> offline bundle to OBS
-> GitHub/Gitee Release with install.sh + manifest.json + sha256 (lightweight)
-> dual-repo sync (git push tag to both remotes) -> unified manifest verification
```

- **digest 固定**：push 后读 `RepoDigests`，产出 `repo@sha256:…`；升级/回滚
  只用 digest，不用 `:latest`。
  **Digest pinning**: read `RepoDigests` after push; upgrade/rollback use
  digests only, never `:latest`.
- **诚实报告**：缺凭证的步骤 `status=blocked` + 原因；失败 `status=failed`；
  `real_publish` 只在外部发布步骤真实完成时为 true。默认干跑（plan），
  `--execute` 才真实执行；有 blocked/failed 时退出码 2。
  **Honest reporting**: credential-missing steps are `blocked` with reasons;
  failures are `failed`; `real_publish` is true only when external publish steps
  actually completed. Default is dry-run (plan); `--execute` runs for real;
  exit code 2 when blocked/failed.

```bash
# 干跑计划（无账号也安全）/ dry-run plan (safe without accounts)
python scripts/release_publish.py --version 0.2.0 --bundle dist/bundle.tar.gz

# 真实执行（需 env 凭证；缺失即 blocked，不冒充）
# real execution (requires env credentials; missing => blocked, no impersonation)
python scripts/release_publish.py --version 0.2.0 --bundle dist/bundle.tar.gz --execute
```

## 5. CI（.github/workflows/quality.yml）

- tag `v*` 触发 `release` job：build → push → publish；私有账号经 **CI secrets**
  （`PANOPTES_REGISTRY_USER/PASSWORD`、`PANOPTES_GITHUB_TOKEN`、
  `PANOPTES_GITEE_TOKEN`、`PANOPTES_S3_*`、`PANOPTES_BUNDLE_SIGNING_KEY`），
  **不入仓库**。
  Tag `v*` triggers the `release` job: build → push → publish; private accounts
  via **CI secrets**, **never in the repo**.
- secrets 缺失 → 只产出干跑计划 + warning，不冒充发布。
  Missing secrets → dry-run plan + warning only, no impersonated publish.
- 渠道 base URL 经 repository **vars**（非敏感）：`PANOPTES_DIST_OBS`、
  `PANOPTES_SWR_REGISTRY`、`PANOPTES_DIST_GITEE`。
  Channel base URLs via repository **vars** (non-sensitive).

## 6. 验收口径（SC-010，provisional）/ Acceptance (SC-010, provisional)

已离线验证 / Verified offline：多源解析（bash/python 同口径）、token env 不落日志、
sha256+签名校验、重包大小门、国内回退、blocked 诚实报告。
**BLOCKED（待真实账号）**：digest 固定镜像真实推 SWR/GHCR、OBS 真实上传、
GitHub/Gitee 真实 Release、双仓库真实同步。不得以干跑冒充。
**BLOCKED (awaiting real accounts)**: real digest-pinned pushes to SWR/GHCR,
real OBS uploads, real GitHub/Gitee Releases, real dual-repo sync. Dry-runs
must not impersonate these.