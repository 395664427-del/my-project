# Windows WSL2 安装引导 / Windows WSL2 Install Guidance（056 US7 FR-037 / T056）

**如实声明 / Honest statement**：**原生 Windows 服务不在 v1**。平台经 WSL2
（Linux 子系统）支持 Windows；`install.sh` 在 WSL2 的 Linux 环境内运行，
与 Linux 路径完全一致。原生移植（worker.py SIGTERM 服务语义、bash 脚本、
子进程 env、0600 权限、ffmpeg.exe）需独立审计与修宪，不在本 spec。
**Native Windows services are not in v1.** Windows is supported via WSL2;
`install.sh` runs inside the WSL2 Linux environment, identical to the Linux
path. A native port (worker.py SIGTERM service semantics, bash scripts,
subprocess env, 0600 permissions, ffmpeg.exe) needs a separate audit and
constitution amendment — out of scope here.

**验证状态 / Verification status**：引导路径文档化；**真机 WSL2 安装验证
BLOCKED**（T059，待干净测试机），不冒充实测。
The guidance path is documented; **real WSL2 machine verification is BLOCKED**
(T059, awaiting a clean test machine) — no impersonation of real results.

## 1. 启用 WSL2 / Enable WSL2

```powershell
# 管理员 PowerShell / Administrator PowerShell
wsl --install            # 默认 Ubuntu；已装则 wsl --update / default Ubuntu; if installed: wsl --update
wsl --set-default-version 2
# 重启后进入 Ubuntu / reboot, then enter Ubuntu
wsl
```

要求 / Requirements：Windows 10 21H2+ 或 Windows 11；虚拟化已在 BIOS 启用。
Windows 10 21H2+ or Windows 11; virtualization enabled in BIOS.

## 2. Docker 运行时（WSL2 后端）/ Docker runtime (WSL2 backend)

二选一 / pick one：

| 选项 / Option | 许可 / License | 步骤 / Steps |
|---|---|---|
| **Rancher Desktop**（开源，推荐）/ Rancher Desktop (open source, recommended) | Apache-2.0 | 安装 → 设置启用 WSL2 集成与 dockerd → Ubuntu 内 `docker compose version` 验证 / install → enable WSL2 integration + dockerd → verify inside Ubuntu |
| Docker Desktop | **>250 人或 >$10M 营收企业需付费** / enterprises >250 people or >$10M revenue need paid | 安装 → Settings → Resources → WSL Integration 启用 Ubuntu / enable Ubuntu integration |

也可在 WSL2 Ubuntu 内直接装 Docker Engine（原生 Linux 路径）：
Or install Docker Engine directly inside WSL2 Ubuntu (native Linux path):

```bash
# WSL2 Ubuntu 内 / inside WSL2 Ubuntu
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker "$USER"   # 重登生效 / re-login to take effect
```

**资源预检 / Resource preflight**：构建需 Docker VM ≥12GB 内存（003 T074 OOM
先例）。WSL2 默认内存可能不足，在 Windows 用户目录 `.wslconfig` 调整：
Building needs a Docker VM with >=12GB RAM (003 T074 OOM precedent). WSL2
defaults may be insufficient; tune via `.wslconfig` in the Windows user dir:

```ini
[wsl2]
memory=12GB
processors=4
```

## 3. 一键安装 / One-shot install

```bash
# WSL2 Ubuntu 内，仓库根目录 / inside WSL2 Ubuntu, at repo root
bash scripts/install.sh
```

预检/随机 .env/串行构建/等就绪/一次性口令/幂等/升级回滚卸载——全部与 Linux
同口径（见 [README](README.md)）。架构按 WSL2 宿主 CPU（x86_64/arm64）拉取
多架构镜像。
Preflight / random .env / serial build / wait ready / one-time password /
idempotency / upgrade-rollback-uninstall — all identical to Linux (see
[README](README.md)). Multi-arch images are pulled per the WSL2 host CPU
(x86_64/arm64).

**访问 / Access**：默认绑 127.0.0.1:8080；WSL2 的 localhost 转发使 Windows
浏览器可直接访问 `http://127.0.0.1:8080`。对外暴露经 Caddy/ELB TLS，不直连。
By default binds 127.0.0.1:8080; WSL2 localhost forwarding lets Windows
browsers reach `http://127.0.0.1:8080` directly. Expose via Caddy/ELB TLS,
never direct.

## 4. 国内网络与离线 / CN networks & offline

- `PANOPTES_DIST_REGION=cn` + `PANOPTES_SWR_REGISTRY`/`PANOPTES_DIST_GITEE`/
  `PANOPTES_DIST_OBS` 国内优先；GitHub 不可达自动回退。
  CN-first with `PANOPTES_DIST_REGION=cn`; automatic fallback when GitHub is
  unreachable.
- 无公网出口：离线包 `install.sh --offline bundle.tar.gz --signing-key-file KEY`
  （docker load + compose up --no-build，权重许可门同 Linux）。
  Air-gapped: offline bundle (docker load + compose up --no-build, same weight
  license gate as Linux).

## 5. 不在 v1 的清单（如实）/ Not in v1 (honest list)

- 原生 Windows 服务（SCM 注册/_SIGTERM 语义）/ native Windows service (SCM
  registration / SIGTERM semantics)
- 原生 pkg/msi 安装器 / native pkg/msi installer
- Windows 原生 ffmpeg.exe 管线审计 / native ffmpeg.exe pipeline audit
- 真机 WSL2 验收（T059 BLOCKED）/ real WSL2 acceptance (T059 BLOCKED)

以上须先修宪/独立移植 spec；当前 Windows 支持口径 = **经 WSL2**。
The above require a constitution amendment / separate porting spec first;
the current Windows support statement is **via WSL2**.