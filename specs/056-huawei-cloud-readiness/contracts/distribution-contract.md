# Contract: 分发渠道与发布流水线（056 US7 / FR-041/042 / SC-010）

**Spec**: FR-041–042 / SC-010 | **依赖**: US2（SWR/OBS/digest）+ US7 安装器
**核心规则**: **重包不入 git Release**——镜像走 registry、大二进制走对象存储、git 只放轻量安装器/清单/校验和。

## 1. 分发矩阵（什么放哪）

| 资产 | 国际 | 国内（私有） | 限制/理由 |
|---|---|---|---|
| 源码 / install.sh / manifest / sha256 | GitHub | Gitee private 镜像 | 小文件，git 擅长 |
| **Docker 镜像** | GHCR（ghcr.io） | **华为 SWR** | 容器仓库专责，不进 git；[SWR 支持 Gitee 推送即构建](https://help.gitee.com/devops/connect/HUAWEI-Cloud-SWR/) |
| 离线镜像 tar / 权重（大二进制） | GitHub Releases（<2GB）或 S3 | **华为 OBS** | Gitee 单附件 ≤100MB/仓库 ≤1GB；GitHub 单文件 ≤2GB |
| 小发布附件（install.sh / checksum） | GitHub Releases | Gitee Releases（<100MB） | 可行 |

平台限制来源：[GitHub Release 2GB/文件](https://github.com/orgs/community/discussions/196657)、[Gitee 附件 100MB/仓库 1GB](https://help.gitee.com/repository/release/create)。

## 2. 私有渠道鉴权（宪法 VIII）

| 渠道 | 鉴权 | 安装器处理 |
|---|---|---|
| GitHub private | PAT（`Authorization: token …`） | `PANOPTES_GITHUB_TOKEN` env |
| Gitee private | 私人令牌 access_token | `PANOPTES_GITEE_TOKEN` env |
| SWR/GHCR 私有镜像 | docker login（AK/SK 或临时令牌） | `PANOPTES_REGISTRY_USER/PASSWORD` env |
| OBS/S3 私有桶 | 签名 URL 或 AK/SK | `PANOPTES_S3_ACCESS_KEY/SECRET_KEY`（既有） |

- token **经 env 注入，日志脱敏**（只记渠道/来源，不记值）；签名密钥不入仓库。
- 下载 MUST sha256 + manifest 签名校验（沿用 build_offline_bundle.py HMAC 原语）；校验失败拒绝安装。
- 权重许可（D-5/D-7）private 不豁免，内嵌前须 clears。

## 3. install.sh 多源下载（FR-041）

- base URL 可配：`PANOPTES_DIST_GITHUB`/`PANOPTES_DIST_GITEE`/`PANOPTES_DIST_OBS`/`PANOPTES_REGISTRY`（默认 ghcr.io + swr.<region>.myhuaweicloud.com）。
- 国内回退：GitHub 不可达 → Gitee（源码/脚本）/SWR（镜像）/OBS（大文件）；离线包不依赖在线 git。
- 渠道选择记入 InstallManifest（来源/区域/校验结果）。

## 4. 发布流水线（FR-042，scripts/release_publish.py + CI）

```
build → push 镜像 SWR/GHCR（digest 固定）→ 离线包上传 OBS
→ GitHub/Gitee Release 附 install.sh + manifest.json + sha256（轻量）
→ Gitee 镜像同步（强制同步/双 remote）→ 统一 manifest 校验
```

- **重包大小门**：上传 git Release 前校验单文件 ≤2GB（GitHub）/≤100MB（Gitee）；超限拒绝并引导 OBS/registry。
- 镜像 digest 固定（056 US2 T024）；离线包 manifest 签名；双仓库 release 资产同步脚本。
- CI 扩展 [.github/workflows/quality.yml](../../.github/workflows/quality.yml)：tag 触发 build→push→publish（私有账号经 CI secrets，不入仓库）。

## 5. DistributionChannel（文件态，非 DB）

`deploy/installer/distribution.md` 渠道矩阵 + InstallManifest 扩展 `channels[]`：
```json
{ "channels": [
  {"kind":"git","host":"github","base_url":"…","auth":"pat_env","region":"intl"},
  {"kind":"git","host":"gitee","base_url":"…","auth":"token_env","region":"cn"},
  {"kind":"registry","host":"swr","base_url":"swr.<region>.myhuaweicloud.com","auth":"docker_login","region":"cn"},
  {"kind":"object-store","host":"obs","base_url":"…","auth":"signed_url","region":"cn"} ] }
```

## 6. 验收（SC-010，provisional）

digest 固定镜像（SWR/GHCR）+ OBS 离线包 + GitHub/Gitee 轻量 Release + 统一 sha256/签名；私有 token 鉴权下载成功且日志无明文；国内渠道可达；重包不入 git Release（契约校验）。**无真实发布账号 → BLOCKED 诚实。**