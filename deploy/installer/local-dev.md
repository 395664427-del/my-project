# 本地一键拉起（开发/体验形态）/ One-click Local Bootstrap (Dev Form)

> 拿到代码 → 一条命令 → 浏览器可用。**默认国内镜像**安装环境依赖与模型权重。
> Get the code → one command → usable in the browser. **CN mirrors by default** for
> environment dependencies and model weights.

```bash
bash scripts/quickstart.sh
```

## 1. 形态边界 / Form-factor boundary

- 本脚本一键化的是 README 既有的**开发路径**：`.venv` + `python -m panoptes.platform serve`，
  SQLite WAL + LocalStorage，**不需要 Docker**。数据落在 `var/`（gitignore）。
  This one-clicks the documented **dev path** (venv + platform serve) with SQLite WAL +
  LocalStorage and **no Docker**. Data lives in `var/` (gitignored).
- **生产部署仍是 `docker compose`**（宪法技术栈约束，不变）：
  `bash scripts/install.sh`（在线/离线/升级/回滚/卸载），见 [README](README.md) 与
  [distribution.md](distribution.md)。quickstart 不是 install.sh 的替代品。
  **Production deployment stays on `docker compose`** (constitution tech-stack rule):
  `bash scripts/install.sh`. quickstart does not replace install.sh.
- Windows：在 WSL2 内运行（见 [windows-wsl2.md](windows-wsl2.md)）；原生 Windows 不在 v1。
  Windows: run inside WSL2; native Windows is not in v1.

## 2. 用法 / Usage

| 命令 / Command | 作用 / Effect |
|---|---|
| `bash scripts/quickstart.sh` | 装环境+依赖+YOLOX 权重，然后启动平台（前台，Ctrl+C 停止）/ install + start (foreground) |
| `bash scripts/quickstart.sh --setup-only` | 只装不启动 / install only |
| `bash scripts/quickstart.sh --full` | 全量 extras（含 torch/embeddinggemma/interop 等）+ EmbeddingGemma-2 权重（~1.5GB）/ all extras + EG2 weights |
| `bash scripts/quickstart.sh --minimal` | 仅核心依赖；对话/小模型能力如实降级 / core only; honest degradation |
| `bash scripts/quickstart.sh --official` | 官方源（海外）/ official sources (overseas) |
| `bash scripts/quickstart.sh --no-models` | 不拉权重 / skip weights |
| `bash scripts/quickstart.sh --install-ffmpeg` | 自动装 ffmpeg（Linux 走宿主 apt 源；macOS brew 瓶源切清华 TUNA）/ auto-install ffmpeg (CN sources) |
| `bash scripts/quickstart.sh --port 18900` | 换端口 / custom port |
| `bash scripts/quickstart.sh --dry-run` | 只打印计划，不动系统 / plan only |

默认档位安装 `agent`（openjiuwen ReAct）+ `perception`（onnxruntime）+ `retrieval`
（onnxruntime/tokenizers/jieba）三个 extras——对话取证与小模型测量开箱可用；
语义检索（EmbeddingGemma-2）走 `--full` 或事后单独拉取（§5）。
The default tier installs the `agent` + `perception` + `retrieval` extras so chat
investigation and small-model measurement work out of the box; semantic search
(EmbeddingGemma-2) comes with `--full` or a separate fetch (§5).

## 2.1 维护命令（一键）/ Maintenance commands (one-click)

装好之后日常运维用 `scripts/ctl.sh`（本地形态）。**前后端一体**：前端是零构建静态页，
由平台同进程伺服，「启动前后端」就是启动平台这一个进程。
After setup, daily operations use `scripts/ctl.sh`. The zero-build frontend is served by
the same platform process — starting "front+back" means starting that one process.

```bash
bash scripts/ctl.sh start            # 一键后台启动前后端，轮询 /api/health 就绪 / background start + readiness
bash scripts/ctl.sh status           # 进程/健康/数据库/权重/ffmpeg / process, health, db, weights, ffmpeg
bash scripts/ctl.sh stop             # 停止（TERM→15s→KILL，幂等）/ stop (idempotent)
bash scripts/ctl.sh restart          # 重启 / restart
bash scripts/ctl.sh passwd           # 交互式重置管理员口令（隐藏输入；默认账号 jamespang）
bash scripts/ctl.sh passwd --generate  # 随机强口令，只展示一次 / random strong password, shown once
bash scripts/ctl.sh doctor           # 平台自检 + 国内镜像可达性/权重/ffmpeg/磁盘诊断
bash scripts/ctl.sh logs -n 200      # 启动日志 / start log
bash scripts/ctl.sh setup            # 依赖补齐（= quickstart --setup-only）
bash scripts/ctl.sh stack up|down|ps|logs  # compose 生产栈薄封装 / thin compose wrapper
```

口令纪律：`passwd` 的口令只经隐藏输入或 env 注入子进程，**不进 argv、日志、文件**；
强度校验与改密走平台单点（`security.password_problem` + `repo.update_user`），落审计、
旧令牌立即失效。`--generate` 的随机口令只展示一次。
Passwords never enter argv/logs/files; strength check and update go through the platform's
single point with audit; prior tokens are revoked immediately.

## 3. 脚本做了什么 / What the script does

1. 预检：OS（Linux/macOS/WSL2）、curl、ffmpeg/ffprobe（缺失给安装指引并如实警告，不阻断）。
   Preflight: OS, curl, ffmpeg/ffprobe (missing → guidance + honest warning, not fatal).
2. 准备 `.venv`（Python ≥3.11；有 uv 时优先 `uv venv --python 3.13`，本机缺 3.13 自动经
   gh-proxy 下载托管 Python；已有合格 `.venv` 直接复用，幂等）。
   Prepare `.venv` (Python ≥3.11; prefer uv-managed 3.13, CN download via gh-proxy;
   an existing qualified `.venv` is reused — idempotent).
3. `uv export --frozen` 从 `uv.lock` 导出**带 sha256 哈希**的 requirements（不触网），
   从镜像源 `--require-hashes` 安装，再可编辑安装本项目。**镜像只换来源，字节必须与锁一致**
   （与 `deploy/Dockerfile` M8 同口径）。
   Export hashed requirements from `uv.lock` (offline), install from the mirror with
   `--require-hashes`, then editable-install the project. Mirrors change the source, never
   the bytes (same discipline as Dockerfile M8).
4. 拉取 YOLOX-S ONNX（~35MB，sha256 门；许可=待审查，见脚本头部）。失败不阻断启动——
   引擎会如实标注「小模型不可用」。`--full` 追加 EmbeddingGemma-2（~1.5GB，Apache-2.0）。
   Fetch YOLOX-S ONNX (~35MB, sha256 gate; license=pending review). Failure never blocks
   startup — the engine honestly marks the small model unavailable.
5. 首次启动（`var/platform.db` 不存在）生成**随机管理员口令**，只展示一次、不落任何文件
   （宪法 VIII）；已有数据库不触碰、不重置口令。
   On first start (no `var/platform.db`) a **random admin password** is generated and shown
   exactly once, never persisted; existing databases are never touched or reset.
6. 启动 `platform serve`（默认 `127.0.0.1:18898`），轮询 `/api/health` 确认就绪后打印
   控制台地址与登录信息；未就绪如实报错退出。
   Start `platform serve`, poll `/api/health` until ready, then print the console URL and
   login info; not-ready exits with an honest error.

## 4. 镜像矩阵与覆盖开关 / Mirror matrix & overrides

总开关：`PANOPTES_MIRROR=cn`（默认）| `off`（官方源，等价 `--official`）。
Master switch: `PANOPTES_MIRROR=cn` (default) | `off` (official, same as `--official`).

| 下载项 / Item | 国内默认 / CN default | 单项覆盖 / Per-item override |
|---|---|---|
| pip 依赖 / pip deps | 清华 TUNA `https://pypi.tuna.tsinghua.edu.cn/simple` | `PANOPTES_PIP_INDEX_URL` |
| uv 托管 Python / uv-managed Python | gh-proxy 代理 python-build-standalone | `UV_PYTHON_INSTALL_MIRROR` |
| HF 权重（SigLIP 2 / EmbeddingGemma-2） | `https://hf-mirror.com`（失败兜底官方站） | `PANOPTES_HF_ENDPOINT` > `HF_ENDPOINT` |
| YOLOX-S（GitHub release） | `gh-proxy.com` → `ghfast.top` → GitHub 原站兜底 | `PANOPTES_SMALLMODEL_URL`（OBS/内网，同一 sha256 门） |
| D-FINE-S ONNX | hf-mirror（`scripts/fetch_dfine.sh` 既有默认） | 脚本内候选列表 |
| Docker 构建 apt / pip | 阿里云 `mirrors.aliyun.com` / 清华 TUNA | `APT_MIRROR` / `PIP_INDEX_URL`（deploy/.env） |
| Docker Hub 基础镜像拉取 | 需 Docker daemon 配置 registry-mirrors（见 §6） | daemon `/etc/docker/daemon.json` |

**完整性不随镜像放宽 / Integrity is never relaxed by mirrors**：YOLOX 与 EmbeddingGemma-2
权重过固定 sha256 门；pip 依赖过 `uv.lock` 哈希门（`--require-hashes`）。任何镜像/代理返回的
字节不一致即拒绝并尝试下一候选。
YOLOX and EmbeddingGemma-2 weights pass pinned sha256 gates; pip deps pass the `uv.lock`
hash gate. Any mirror/proxy returning mismatched bytes is rejected and the next candidate
is tried.

## 5. 模型权重清单 / Model weights

| 权重 / Weight | 大小 / Size | 许可 / License | 获取 / Fetch |
|---|---|---|---|
| `var/models/yolox_s.onnx` | ~35MB | **待审查**（生产/再分发前必须完成，债 D-5/D-7） | `bash scripts/fetch_smallmodel.sh`（quickstart 默认拉取） |
| `var/models/embeddinggemma-2/` | ~1.5GB | Apache-2.0 | `bash scripts/fetch_embedding_model.sh`（quickstart `--full` 拉取） |
| `var/models/siglip2-base-patch16-224/`（legacy） | ~393MB | 见上游模型卡 | `bash scripts/fetch_retrieval_model.sh` |
| `var/models/dfine_s_coco.onnx`（可选） | ~80MB | Apache-2.0 | `bash scripts/fetch_dfine.sh` |

权重一律不入 git；缺失时能力目录/报告**如实降级**，不伪造「未检出」。
Weights never enter git; when missing, the capability catalog/reports **degrade honestly**.

### 5.1 依赖分层与 CUDA 审计 / Dependency tiers & CUDA audit

**结论：CUDA 不是必装项。默认安装与 Docker 镜像零 torch/零 CUDA。**
**Bottom line: CUDA is NOT required. The default install and the Docker image contain zero
torch / zero CUDA.**

| 层 / Tier | 内容 / Content | 是否必须 / Required? | 来源 / Source |
|---|---|---|---|
| 核心运行时 | opencv/numpy/Pillow/requests/pydantic/PyYAML/jsonschema/FastAPI/uvicorn/PyJWT/cryptography/psycopg | 必须 / yes | PyPI → 清华 TUNA（哈希门） |
| 默认 extras（quickstart 默认档） | `agent`=openjiuwen ReAct；`perception`/`retrieval`=**CPU 版 onnxruntime** + tokenizers/jieba | 推荐（缺则对话/检测如实降级）/ recommended | PyPI → 清华 TUNA |
| 可选 extras | `storage`=boto3（S3/OBS）；`redis`；`interop`=mcp/a2a-sdk | 按需 / optional | PyPI → 清华 TUNA |
| `embeddinggemma` extra（仅 `--full`） | torch/torchvision/sentence-transformers/sentencepiece | **可选**——语义检索用；缺则降级词法检索 / optional (semantic search) | PyPI → 清华 TUNA |
| 系统依赖 | ffmpeg/ffprobe（硬依赖）、curl、Python ≥3.11 | 必须 / yes | Linux apt（华为 ECS 默认内网镜像）；macOS brew（TUNA 瓶源） |
| 前端 | 零构建静态页，**部署无需 npm install**（web/package.json 只是 lint 工具） | 否 / no | 平台同进程伺服 |

关于 CUDA 的如实说明 / Honest CUDA notes:
- `uv.lock` 中 torch 的 Linux 依赖含 `cuda-toolkit/nvidia-cudnn-cu13/nvidia-nccl-cu13/triton`
  等（`sys_platform=='linux'` 标记），**只在安装 `embeddinggemma` extra 时进入**。
  Linux 上 `--full` 会下载合计数 GB 的 CUDA 运行库——国内镜像可下，但纯 CPU 机器纯属占磁盘。
  The lock's torch Linux deps include CUDA runtime libs; they enter ONLY with the
  `embeddinggemma` extra. On Linux `--full` downloads several GB of CUDA libs — CN mirrors
  carry them, but on CPU-only machines it is pure disk cost.
- 装了这些库也**不要求有 GPU**：torch/onnxruntime CPU 推理照常工作。
  Having them installed does NOT require a GPU; CPU inference works as usual.
- GPU 部署才需要 `onnxruntime-gpu`（替换 CPU 版，CUDA 版本由部署侧选择）——不在默认锁内。
  Only GPU deployments need `onnxruntime-gpu` (manual swap, not in the default lock).
- 想要纯 CPU 版 torch（不下载 CUDA 库）需换 PyTorch CPU 索引，会**脱离 uv.lock 哈希门**，
  属显式手动操作，脚本不默认做（可复现性优先）。
  A CPU-only torch build requires the PyTorch CPU index, which LEAVES the uv.lock hash gate —
  an explicit manual choice, never done by default (reproducibility first).

## 6. 排障 / Troubleshooting

- **端口被占 / Port in use**：`--port N` 或先停掉占用进程（脚本会预检并如实拒绝）。
- **ffmpeg 缺失 / missing ffmpeg**：macOS `brew install ffmpeg`；Debian/Ubuntu
  `sudo apt-get install -y ffmpeg`。缺失时平台可启动但上传/分析不可用（脚本会警告）。
- **镜像不通 / mirror down**：`--official`（或 `PANOPTES_MIRROR=off`）切官方源；
  单项故障用 §4 的单项覆盖。YOLOX 也可设 `PANOPTES_SMALLMODEL_URL` 指向 OBS/内网副本。
- **Python 版本 / Python version**：需 ≥3.11（推荐 3.13）。已有 `.venv` 版本过低时脚本
  如实拒绝，删除 `.venv` 后重跑。
- **模型网关连不上（代理 fake-IP）/ gateway unreachable (proxy fake-IP)**：本机代理把网关
  域名解析到保留网段时，SSRF 门禁会拦截；启动前设
  `PANOPTES_MODEL_URL_ALLOWED_HOSTS=<网关域名>` 显式白名单（协议/口令检查仍在前）。
- **compose 生产路径拉不下基础镜像 / compose base-image pulls fail**：Docker Hub 直连在国内
  常被重置——给 Docker daemon 配 registry-mirrors 后重试；镜像引用仍按 digest 固定，
  不改成 `:latest`。
- **内存紧张 / low memory**：不要 `--full`（torch 常驻 GB 级）；语义检索可事后单独启用。

### 6.1 华为云一键部署 / Huawei Cloud one-click

两条路径都已国内镜像化 / Both paths are CN-mirrored:

**A. ECS 本地形态（开发/体验，无 Docker）/ ECS local form (dev, no Docker):**

```bash
# 华为云 ECS（Ubuntu/HCE）：apt 源默认已是华为内网镜像，ffmpeg 安装不出公网
# Huawei ECS apt sources already point at intranet mirrors — ffmpeg install stays domestic.
bash scripts/quickstart.sh --install-ffmpeg
bash scripts/ctl.sh start && bash scripts/ctl.sh passwd --generate
```

pip/权重默认国内源（§4）；`--full` 的 torch+CUDA 大包也走清华 TUNA（见 §5.1 的体积提醒）。
pip/weights default to CN sources; even the `--full` torch+CUDA bulk goes through TUNA.

**B. ECS + compose 生产形态（推荐）/ ECS + compose production (recommended):**

```bash
bash scripts/install.sh                 # 在线一键：预检→随机 .env→串行构建→等就绪
# 或华为托管服务形态（RDS/OBS/DCS/SFS + SWR 镜像）：见 deploy/huawei/README.md
```

- 应用镜像构建：apt 默认阿里云、pip 默认清华 TUNA（`deploy/.env` 可覆盖；华为云内网可改
  `mirrors.huaweicloud.com`）；依赖过 `uv.lock` 哈希门。
  App image build: apt=Aliyun, pip=TUNA by default (overridable; Huawei intranet may use
  mirrors.huaweicloud.com); deps pass the uv.lock hash gate.
- **Docker Hub 基础镜像**（python/postgres/redis/silo/caddy，digest 固定）：国内直连常被重置。
  三个解法（按推荐序）：① 华为云 SWR 同步所需镜像后用 `POSTGRES_IMAGE/REDIS_IMAGE/
  MINIO_IMAGE/CADDY_IMAGE` 覆盖钩子指向 SWR digest（compose 已留钩子）；② Docker daemon
  配 registry-mirrors；③ 构建机提前 `docker pull` 后 `docker save/load` 离线搬运
  （install.sh 离线包路径）。**不改 digest 固定口径，不写 :latest。**
  Docker Hub base images (digest-pinned) are often reset in CN. Three fixes in preference
  order: ① sync them to Huawei SWR and use the POSTGRES_IMAGE/REDIS_IMAGE/MINIO_IMAGE/
  CADDY_IMAGE override hooks (already in compose); ② daemon registry-mirrors; ③ offline
  save/load via install.sh's bundle path. Digest pinning is never relaxed to :latest.
- 华为托管形态（`deploy/huawei/compose.huawei.yaml`）：db→RDS、存储→OBS、redis→DCS、
  TLS→ELB、共享卷→SFS，应用镜像→SWR——**数据面与镜像面全部华为国内服务，无 Docker Hub 依赖**
  （自建 redis 的 `--profile local-redis` 除外，此时用 SWR 覆盖 REDIS_IMAGE）。
  The Huawei managed form replaces db/storage/redis/TLS/share with RDS/OBS/DCS/ELB/SFS and
  the app image with SWR — fully domestic, no Docker Hub dependency (except the optional
  self-hosted redis profile; override REDIS_IMAGE from SWR then).
- 诚实边界：华为模板未经真实华为环境演练（056 T029 BLOCKED）；本机已验证构建源可达与
  哈希门逻辑，ECS 真机首装待环境。
  Honesty: the Huawei template has not been rehearsed on real Huawei Cloud (T029 BLOCKED).

## 7. 诚实边界 / Honesty boundary

- 本文档与 quickstart 的验证口径：**本机幂等重跑 + 真实启动就绪验证**（见
  `specs/056-huawei-cloud-readiness/revisions/2026-11-26-local-quickstart-cn-mirrors.md`）；
  **干净新机器克隆→首装**的完整真机验证与 T059 同口径，仍待干净测试机，不冒充。
  Verification here = idempotent re-run + real start/readiness on this machine; a clean
  clone-to-first-install real-machine pass (same bar as T059) is still pending.
- 模型 API Key 只在运行时经控制台「模型与接入」配置并加密入库；仓库/脚本/日志不含任何真实 Key。
  Model API keys are configured at runtime in the console and encrypted at rest; no real
  key ever lives in the repo, scripts, or logs.