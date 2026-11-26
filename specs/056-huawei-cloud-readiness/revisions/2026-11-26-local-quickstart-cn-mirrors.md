# 056 补口修订：本地一键拉起 + 国内镜像默认（2026-11-26）

> 形态：056（华为云部署就绪 / 跨平台一键安装）范围内的补口修订，不新开 spec 编号。
> 触发：用户直接需求——「别人拿到我们的代码就可以直接在本地拉起来；大部分是国内用户，
> 默认走国内镜像安装模型和环境依赖」。

## 1. 动机与影响面

- 既有 `scripts/install.sh`（056 US7）是 **compose 生产安装器**：需要 Docker、构建镜像、
  ≥12GB 构建内存，不适合「拿到代码先在本机跑起来看看」的开发/体验场景。
- README 既有开发路径（`uv venv` + `uv sync` + `fetch_smallmodel.sh` + `serve`）是 4 步手工操作，
  且默认源全部是海外（PyPI / GitHub / HuggingFace），国内网络经常不通。
- 本修订把开发路径一键化，并把**环境依赖与模型权重的默认下载源切到国内镜像**；
  生产 compose 路径不变（宪法技术栈约束「部署：全栈 docker compose 编排」不受影响——
  quickstart 是 README 已存在的开发工作流的一键化，不是新的生产部署形态）。

## 2. 变更清单

| 文件 | 变更 |
|---|---|
| `scripts/quickstart.sh`（新增） | 一键本地拉起：预检 → `.venv`（优先 uv 托管 3.13，国内经 gh-proxy 下载托管 Python）→ `uv export --frozen` 哈希锁定 + 镜像源 `--require-hashes` 安装 → 可编辑安装本项目 → YOLOX-S 权重（`--full` 追加 EmbeddingGemma-2）→ 首次启动随机管理员口令（只展示一次、不持久化）→ 启动并轮询 `/api/health` 就绪验证。`--setup-only/--full/--minimal/--official/--no-models/--dry-run/--port/--python`；`main()` + source guard（同 install.sh 可单测口径） |
| `scripts/fetch_smallmodel.sh` | 默认候选改为 `gh-proxy.com → ghfast.top → GitHub 原站兜底`；`PANOPTES_SMALLMODEL_URL` 覆盖语义不变（唯一来源）；`PANOPTES_MIRROR=off` 仅原站；**同一 sha256 门逐候选校验，坏字节拒绝**；预签名 query 不进日志（宪法 VIII 保持） |
| `scripts/fetch_retrieval_model.sh` | SigLIP 2（legacy）默认端点 `hf-mirror.com`，失败自动兜底官方站；覆盖链 `PANOPTES_HF_ENDPOINT > HF_ENDPOINT > PANOPTES_MIRROR=off` |
| `scripts/fetch_embedding_model.sh`（新增） | 默认检索编码器 EmbeddingGemma-2（Apache-2.0，~1.5GB）受控获取：hf-mirror 默认 + 官方兜底、逐文件原子落盘、`model.safetensors` 固定 sha256（`197a3296…`，与 HF LFS oid 一致，见 004 validation-2026-10-23-eg2）+ 尺寸门、`.part` 断点续传、幂等 |
| `deploy/Dockerfile` | `APT_MIRROR` 默认 `mirrors.aliyun.com`、`PIP_INDEX_URL` 默认清华 TUNA（原默认官方源）；海外/华为云覆盖方式写明；`--require-hashes` 哈希门不变 |
| `deploy/compose.yaml` | `x-app-build` 两个构建参数默认值同步国内镜像（可经 deploy/.env 覆盖） |
| `deploy/.env.example` | `APT_MIRROR`/`PIP_INDEX_URL` 国内默认 + 覆盖说明；`PANOPTES_SMALLMODEL_URL` 注释更新为镜像候选语义 |
| `scripts/install.sh` | 仅构建源提示文案更新（默认国内、海外可覆盖）；安装逻辑零改动 |
| `README.md` §六 | 快速开始以 `bash scripts/quickstart.sh` 为首选；手动路径保留为等价替代；登录口径区分 quickstart 随机口令与手动默认账号 |
| `deploy/installer/local-dev.md`（新增） | 双语指南：形态边界、用法、镜像矩阵与覆盖开关、权重清单（含许可状态）、排障、诚实边界 |
| `deploy/installer/README.md` | 索引与快速用法加入 local-dev 入口 |
| `tests/unit/test_quickstart.py`（新增） | 31 条 mock 单测：镜像选择纯函数、Python 版本门、extras 档位、`--dry-run` 零副作用、source 不执行 main、fetch 候选顺序/覆盖/哈希门拒绝坏字节/预签名 query 不泄露 |
| `scripts/ctl.sh`（新增，第二波） | 维护命令套件：`start`（一键后台启动前后端——零构建前端由平台同进程伺服；pidfile+日志+就绪轮询+幂等）、`stop/restart/status/logs/setup`、`passwd [用户名] [--generate]`（隐藏输入/env 注入，不进 argv/日志；强度门+审计+旧令牌失效走平台单点）、`doctor`（平台 doctor + 国内镜像可达性/权重/ffmpeg/磁盘）、`stack up\|down\|ps\|logs`（compose 薄封装） |
| `scripts/quickstart.sh`（第二波增强） | `--install-ffmpeg`（Linux 走宿主 apt 源——华为 ECS 默认内网镜像；macOS brew 瓶源切清华 TUNA，实测可达）；`--full` 在 Linux 显式警告 torch 捆绑 CUDA 运行库（数 GB，非必装）；fresh-DB 判定尊重 `PANOPTES_VAR_DIR` |
| `tests/unit/test_ctl.py`（新增，第二波） | 10 条：纯函数/诚实报告/口令不一致拒绝/env 注入改密+强度门+旧口令失效（真实隔离 SQLite）/--generate 只展示一次且可验证/未知用户同形拒绝/**真实隔离 start→幂等→status→logs→stop 生命周期**（随机空闲端口+独立 var，不触用户实例） |
| `deploy/installer/local-dev.md`（第二波增补） | §2.1 维护命令；§5.1 依赖分层与 CUDA 审计（默认零 torch/CUDA；CUDA 库仅 embeddinggemma extra 引入、CPU 推理不要求 GPU、CPU-only torch 需脱离哈希门属显式手动）；§6.1 华为云一键（ECS 本地形态 + compose/SWR/RDS/OBS 形态 + Docker Hub 基础镜像三解法） |

## 3. 镜像默认与完整性口径

- 总开关 `PANOPTES_MIRROR=cn|off`（默认 cn；`--official` 等价 off）。单项覆盖：
  `PANOPTES_PIP_INDEX_URL` / `PANOPTES_HF_ENDPOINT`（> `HF_ENDPOINT`）/
  `PANOPTES_SMALLMODEL_URL` / `UV_PYTHON_INSTALL_MIRROR` / `APT_MIRROR` / `PIP_INDEX_URL`。
- **镜像只换来源，不改字节**：pip 依赖过 `uv.lock` sha256 哈希门（`--require-hashes`，
  与 Dockerfile M8 同口径）；YOLOX 与 EmbeddingGemma-2 权重过固定 sha256 门。
  任何候选返回坏字节即拒绝并尝试下一候选。
- 镜像可达性于 2026-11-26 本机实测：TUNA/阿里云 PyPI、hf-mirror（SigLIP config 200、
  EG2 config 200、EG2 safetensors x-linked-size=1,488,915,288）、gh-proxy 与 ghfast
  （YOLOX 200，35,858,002 B）、阿里云 debian 目录 200。

## 4. Constitution Check

| 原则 | 结论 |
|---|---|
| III 分层模型 | 不涉及模型运行时改动；权重获取脚本只搬运既有已登记模型 |
| IV 双语 | 所有新增用户可见输出 zh/en 成对（`bi()`）；文档双语 |
| V 诚实降级 | 权重下载失败不阻断启动且如实警告；ffmpeg 缺失如实警告；就绪验证失败如实报错退出；dry-run 明示「未做任何变更」 |
| VIII 凭证纪律 | 随机管理员口令只展示一次、不落文件不进日志；预签名 URL query 不打印；仓库无真实 Key |
| 技术栈约束 | 生产部署仍 compose（install.sh 不变）；quickstart 是既有开发路径一键化，非新生产形态 |
| X 决策权 / 分发指纹 | 零 src 改动 → `loop/dispatch.py` 等冻结面零触碰，分发指纹不变 |

## 5. 验证记录（本机，2026-11-26）

- `bash -n` 四个脚本通过；`ruff check src tests` 全绿。
- `tests/unit/test_quickstart.py` 31 条通过；`tests/unit/test_installer.py` +
  `test_deploy_live_fixes_056.py` 30 条通过（install.sh 文案改动无回归）。
- **真实幂等重跑**：`bash scripts/quickstart.sh --setup-only` 在本机成功——复用 .venv（3.13）、
  `uv export --frozen` 离线导出、TUNA 源哈希门安装（把 venv 收敛回 uv.lock 锁定版本）、
  可编辑安装 panoptes、YOLOX 权重 sha256 复核通过（零下载）。
- **真实隔离启动**：`PANOPTES_VAR_DIR=<临时目录> quickstart --port 18901 --no-models`
  全新 SQLite 库启动并轮询 `/api/health` 就绪（不触碰用户 18898 运行实例与数据）。
- macOS bash 3.2 兼容修复：变量后紧跟全角标点必须 `${VAR}` 花括号（3.2 会把多字节字符
  并入变量名）——已全量排查修复，单测覆盖。
- **第二波（维护命令）**：`tests/unit/test_ctl.py` 10 条通过，含真实隔离生命周期
  （start 就绪→重复 start 幂等→status 健康→logs→stop 端口释放）与真实改密
  （旧口令立即失效、弱口令被强度门拒绝、随机口令可验证）。修复两个真实 bug：
  ① `( … & )` 子壳包裹后台进程会持有调用方 capture 管道且 pidfile 记到子壳 PID →
  改直接后台化 + 全 fd 重定向；② fresh-DB 判定未尊重 `PANOPTES_VAR_DIR`。
- **依赖审计（第二波）**：uv.lock 中 43 个 nvidia-*/cuda-* 包全部经 torch 的
  `sys_platform=='linux'` 标记引入，而 torch 仅属 `embeddinggemma` extra——
  **默认档位与 Docker 镜像零 CUDA**；onnxruntime 为 CPU 版；前端零构建无需 npm；
  系统硬依赖仅 ffmpeg/ffprobe（+curl/Python）。结论与口径写入 local-dev.md §5.1。

## 6. 诚实边界（不冒充）

- **干净新机器「克隆→首装」完整真机验证未做**（与 056 T059 同口径，待干净测试机）：
  本机验证是幂等重跑 + 隔离启动，依赖与权重已存在；首次冷下载（uv 托管 Python、
  全量依赖、1.5GB EG2）只验证了镜像 URL 可达与哈希门逻辑，未在本机完整冷拉一遍。
- gh-proxy/ghfast 是第三方公共代理，可用性随时间变化——sha256 门保证坏字节不会被接受，
  代理失效时候选链自动兜底原站；OBS/内网受控分发（`PANOPTES_SMALLMODEL_URL`）仍是
  生产/气隙的推荐路径。
- YOLOX 权重许可仍为 **pending review**（债 D-5/D-7），本修订不改变该状态；
  生产/离线内嵌/再分发前必须完成许可审查。
- Docker Hub 基础镜像拉取（compose 路径）仍需 daemon registry-mirrors 或内网 SWR，
  本修订不改 digest 固定口径。