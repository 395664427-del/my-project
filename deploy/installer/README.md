# 跨平台一键安装器 / Cross-platform One-shot Installer（056 US7）

**形态红线 / Form-factor red line**：安装器封装 `docker compose`（宪法技术栈合规）。
原生裸机 pkg/msi、原生 Windows 服务**不在 v1**（须先修宪）；Windows 经 WSL2 支持。
The installer wraps `docker compose` (constitution-compliant). Native bare-metal
pkg/msi and native Windows services are **not in v1** (constitution amendment
required first); Windows is supported via WSL2.

**诚实边界 / Honesty boundary**：真机安装验证（T059）需干净 Linux/macOS/WSL2
测试机，当前 **BLOCKED**。本目录文档与 `--dry-run`/单元测试是离线验证，
**不冒充真机安装结果**。
Real-machine install verification (T059) needs clean Linux/macOS/WSL2 test
machines and is currently **BLOCKED**. Docs here plus `--dry-run`/unit tests are
offline verification only — they do not impersonate real-machine results.

## 文档索引 / Index

| 文档 / Doc | 内容 / Content |
|---|---|
| [local-dev.md](local-dev.md) | **本地一键拉起（开发/体验，无 Docker）**：`scripts/quickstart.sh`，默认国内镜像 / **one-click local dev bootstrap**, CN mirrors by default |
| [macos.md](macos.md) | macOS 引导：Colima/Docker Desktop/OrbStack 检测，默认开源运行时 / macOS guidance |
| [windows-wsl2.md](windows-wsl2.md) | Windows WSL2 引导；原生 Windows 服务不在 v1 的如实声明 / WSL2 guidance |
| [distribution.md](distribution.md) | 分发渠道矩阵、私有鉴权、重包大小门、发布流水线与 CI / Distribution channels & release |

## 快速用法 / Quick usage

```bash
# 本地开发/体验一键（无 Docker；默认国内镜像装依赖与权重，然后启动平台）
# Local dev one-shot (no Docker; CN mirrors by default for deps & weights, then starts the platform)
bash scripts/quickstart.sh            # 详见 local-dev.md / see local-dev.md

# 装好后的维护命令：一键启动前后端 / 管理员口令 / 诊断 / 状态 / 日志
# Maintenance after setup: one-click start / admin password / doctor / status / logs
bash scripts/ctl.sh start
bash scripts/ctl.sh passwd --generate
bash scripts/ctl.sh doctor

# Linux 在线一键（预检→随机 .env→串行构建→等就绪→打印一次性管理员口令）
# Linux online one-shot (preflight -> random .env -> serial build -> wait ready -> one-time admin password)
bash scripts/install.sh

# 可选自动装 Docker（macOS 走开源 Colima）/ optional Docker auto-install (open-source Colima on macOS)
bash scripts/install.sh --install-docker

# 离线一键（无公网出口）/ offline one-shot (no public egress)
bash scripts/install.sh --offline bundle.tar.gz --signing-key-file /path/to/signing.key

# 升级 / 回滚 / 卸载 / 清档 / upgrade / rollback / uninstall / purge
bash scripts/install.sh --upgrade --manifest release-manifest.json
bash scripts/install.sh --rollback
bash scripts/install.sh --uninstall        # 默认保留数据卷 / keeps data volumes by default
bash scripts/install.sh --purge            # 二次确认：输入 PURGE / double confirmation: type PURGE

# 干跑（只打印计划，不动系统）/ dry-run (plan only, no system changes)
bash scripts/install.sh --dry-run
```

## 离线包布局 / Offline bundle layout

由 `scripts/build_offline_bundle.py build-installer` 产出（manifest HMAC 签名沿用既有原语）：
Produced by `scripts/build_offline_bundle.py build-installer` (manifest HMAC signing reuses existing primitives):

```text
bundle.tar.gz
├── images.tar              # docker save 镜像 tar / docker save image tar
├── deploy/compose.yaml     # compose 编排 / compose orchestration
├── deploy/.env.example     # 模板（占位符，无真实值）/ template (placeholders, no real values)
├── scripts/install.sh      # 安装器 / installer
├── scripts/up_stack.sh     # 串行构建（防 OOM）/ serial build (anti-OOM)
├── weights/<file>          # 仅 license_cleared=true 才内嵌 / embedded only when license_cleared=true
├── manifest.json           # version/arch/image_digests/weights/channels/files/signed
└── manifest.sig            # HMAC-SHA256 签名 / HMAC-SHA256 signature
```

**拒绝清单 / Deny list**：`.env`、`var/` 状态、`credentials/`、`oauth/`、`*.key`、`*.pem`
永不入包（`var/models` 受控权重是显式例外，仍过许可门 + sha256）。
`.env`, `var/` state, `credentials/`, `oauth/`, `*.key`, `*.pem` never enter the
bundle (`var/models` controlled weights are an explicit exception, still gated by
license clearance + sha256).

**权重许可门 / Weight license gate（D-5/D-7）**：`license_cleared=false` 的权重
不内嵌；目标机走运行时受控拉取 `scripts/fetch_smallmodel.sh`（可设
`PANOPTES_SMALLMODEL_URL` 指向 OBS/内网，同一 sha256 门）。
Weights with `license_cleared=false` are not embedded; the target machine uses
controlled runtime fetch via `scripts/fetch_smallmodel.sh` (set
`PANOPTES_SMALLMODEL_URL` to OBS/intranet, same sha256 gate).

## 安装态 / Install state

`var/install.json`（文件态，非 DB 权威）：已装版本/镜像 digest/上一版本 digest/
架构/数据卷/`admin_password_shown`/`channels[]`。安装器读此判幂等/升级/回滚。
`var/install.json` (file state, not a DB authority): installed version / image
digests / previous digests / arch / volumes / `admin_password_shown` /
`channels[]`. The installer reads it for idempotency / upgrade / rollback.

## 安全 / Security

- 口令与三钥 `openssl rand` 随机生成，`.env` 物化 0600；**已存在不覆盖**（幂等）。
  Passwords and three keys are random via `openssl rand`, `.env` materialized
  0600; **existing files are never overwritten** (idempotent).
- 管理员口令**一次性展示**（优先 /dev/tty），进度日志经脱敏，不落明文（宪法 VIII）。
  The admin password is **shown once** (prefers /dev/tty); progress logs are
  redacted and never contain plaintext (constitution VIII).
- 数据卷 `pgdata miniodata panoptes_data`：卸载默认保留；`--purge` 显式 + 二次确认才删。
  Data volumes `pgdata miniodata panoptes_data`: kept on uninstall; deleted only
  by explicit `--purge` with double confirmation.
- 三钥 env 注入与 US5 口径一致（`PANOPTES_JWT_KEY`/`PANOPTES_MEDIA_KEY` base64(32B)、
  `PANOPTES_SECRET_KEY` Fernet urlsafe-base64(32B)）。
  Three-key env injection matches US5 (`PANOPTES_JWT_KEY`/`PANOPTES_MEDIA_KEY`
  base64(32B), `PANOPTES_SECRET_KEY` Fernet urlsafe-base64(32B)).