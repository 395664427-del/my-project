# Contract: 跨平台一键安装器（056 US7）

**Spec**: FR-033–040 / SC-009 | **Plan**: Summary §7 | **依赖**: US2 资产（compose 加固/权重 OBS/三钥注入/国内源/digest）
**形态红线**: 安装器 MUST 封装 docker compose（宪法合规）；原生裸机 pkg/msi、原生 Windows 服务不在 v1（须先修宪）。

## 1. Linux 在线 install.sh（FR-033/039/040）

`scripts/install.sh`（bash，set -euo pipefail，幂等）：

```
预检 → [可选]装 Docker → 拉镜像/串行构建 → 生成 .env → up → 等 ready → 打印访问信息
```

- **预检**（双语拦截，不静默失败）：OS/arch（x86_64/arm64）、内存（构建 Docker VM ≥12GB，003 T074 OOM 先例；运行最低内存/磁盘声明）、端口占用、Docker 已装/权限/Compose v2。
- **Docker 缺失**：可选自动安装（get.docker.com 或发行版包），失败引导手动；国内可配镜像加速。
- **.env 生成**：从 deploy/.env.example 派生；`openssl rand` 随机 POSTGRES_PASSWORD/MINIO_ROOT_PASSWORD/PANOPTES_S3_SECRET_KEY/**PANOPTES_ADMIN_PASSWORD**/PANOPTES_BACKUP_PASSPHRASE；三钥按 US5 口径生成/注入（env 或文件，物化 0600）；**已存在 .env 不覆盖**（幂等）。
- **构建/拉取**：复用 [up_stack.sh](../../scripts/up_stack.sh) 串行构建防 OOM；或拉 digest 固定镜像（SWR/国内 mirror，FR-039）。
- **等就绪**：轮询 `/api/health/ready`（既有）超时诚实报错。
- **打印**：访问 URL + **一次性管理员口令**（随机生成，生产 fail-fast 禁默认；提示立即改密）；安装日志**不落明文口令/密钥**（宪法 VIII）。
- **子命令**：`--upgrade`（新 digest+up，加法迁移自动）/`--rollback`（上一镜像）/`--uninstall`（默认保留数据卷）/`--purge`（显式删卷，二次确认）。

## 2. 离线一键包（FR-034）

扩展 [build_offline_bundle.py](../../scripts/build_offline_bundle.py)（既有 manifest sha256+HMAC 签名原语）：

```
bundle.tar.gz = 镜像 tar(docker save) + compose.yaml + .env.example + install.sh
              + 权重(yolox_s.onnx, sha256, 许可门) + manifest.json + manifest.sig
```

- **权重许可门**：内嵌权重 MUST 先过许可审查（D-5/D-7，YOLOX 许可未载明）；未清 → 包内不含权重，install.sh 走运行时受控拉取（PANOPTES_SMALLMODEL_URL）并声明。
- 目标机：`docker load -i images.tar` → `install.sh --offline`（无公网出口）；manifest 校验拒绝篡改/未签名当已签名。
- 沿用既有拒绝清单（.env/var/credentials/*.key 不入包）。

## 3. macOS（FR-036）

install.sh 平台分支 + [deploy/installer/macos.md](../../deploy/installer/macos.md)：检测 Colima/Docker Desktop/OrbStack；**默认引导开源 Colima/Rancher**（避 Docker Desktop 企业许可：>250 人或 >$10M 营收需付费）；Apple Silicon arm64 镜像；其余同 Linux。原生 .pkg 不在 v1（需公证+修宪）。

## 4. Windows WSL2（FR-037）

[deploy/installer/windows-wsl2.md](../../deploy/installer/windows-wsl2.md) + 引导脚本：`wsl --install` → Docker Desktop/Rancher（WSL2 后端）→ WSL 内跑 install.sh。**原生 Windows 服务不在 v1**（worker.py:91 SIGTERM 服务语义/bash 脚本/子进程 env/0600 权限/ffmpeg.exe 需独立移植审计）；界面/文档如实声明"Windows 经 WSL2 支持"。

## 5. 安全与数据（FR-038/040）

- 幂等：重跑不毁命名卷（pgdata/miniodata/panoptes_data）；.env 已存在不覆盖。
- 升级：digest 固定 + 加法迁移（V36 等）自动；回滚上一镜像（release.md 口径，DB 向前兼容）。
- 卸载：默认保留数据卷；`--purge` 显式 + 二次确认。
- 口令/密钥：随机生成、一次性展示、日志脱敏；三钥与 US5 注入口径一致。

## 6. InstallManifest（文件态，非 DB）

`var/install.json`（安装态）+ 离线包 manifest.json 扩展字段：
```json
{ "version": "…", "image_digests": {"api":"sha256:…"}, "arch": "x86_64|arm64",
  "weights": [{"file":"yolox_s.onnx","sha256":"…","license_cleared":true}],
  "admin_password_shown": true, "volumes": ["pgdata","miniodata","panoptes_data"],
  "signed": true }
```
安装器读此判幂等/升级/回滚；非第二事实源（部署实证仍落 validation）。

## 7. 验收（SC-009，provisional）

干净 Linux 机一键达 ready + 冒烟过；离线无公网装成功；重跑幂等；macOS/WSL2 引导文档化+实测。**无真实测试机 → BLOCKED 诚实，不得以脚本干跑冒充真机安装。**