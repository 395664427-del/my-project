<p align="center">
  <img src="docs/branding/video-arts/light-logo.png" alt="Video Arts" width="380" />
</p>

<h1 align="center">Video Arts</h1>

<p align="center">
  <strong>Agentic 视频理解 · 自主取证调查 · 可审计异常分析通用平台</strong><br/>
  <em>Every frame, accounted for. 每一眼，都有据可查。</em>
</p>

<p align="center">
  <a href=".specify/memory/constitution.md">项目宪法 v1.5.0</a> ·
  <a href="docs/architecture.md">架构总览</a> ·
  <a href="docs/agentic-video-platform/architecture.html">交互式架构图</a> ·
  <a href="docs/competitive/vlx-vr.md">联汇 VLX-VR 研判</a> ·
  <a href="docs/research/02-academic-sota.md">学术 SOTA 综述</a> ·
  <a href="specs/_registry/README.md">规格注册表</a> ·
  <a href="SECURITY.md">安全与生产清单</a>
</p>

---

## 一、项目定位与核心价值

**Video Arts** 是一套面向真实复杂视频场景的 **BS 架构多用户 Agentic 视频理解与异常取证平台**——旨在打造**「视频领域的 Claude Code」**。

* 产品品牌名 **Video Arts**：多路机位、多层信号与多工具协同，每一眼都有据可查。
* 运行时内核复用上游 `OpenJiuwen ReActAgent` 多轮探究范式；工程标识符（Python 包名、CLI 命令）保留历史命名，与展示品牌名互不影响。

### 为什么不做“把整段视频塞进一个 VLM 碰运气”？

一线安防、交通与轨交场景反复暴露出纯端到端大模型的四个硬伤：

1. **只看 2D 画面重叠会误判碰撞/接触**：远近景错车、栏杆遮挡下，仅凭大模型“看着像碰上了”就会给出严重假阳性，而压缩行车记录仪里低速剐蹭又往往没有碎片飞溅，导致严格 prompt 下反而大量漏判。
2. **整片硬灌上下文既贵又易漏细节**：长视频或高并发下每帧都走云端 VLM 在成本、时延和注意力稀释（丢帧缝、看漏小目标）上均不可持续。
3. **只有文字总结、没有可审计证据链**：业务复核、交通理赔或安全巡检需要的不是一句“可能有异常”，而是**精确时间区间 + 局部放大帧 + 确定性测量/轨迹依据 + 模型原话 + 未查看区间声明**。
4. **单靠大模型写不稳“全片台账”**：车辆/客流精确计数、停留时长、越线判断必须依靠确定性感知与状态机，而非语言模型“估算”。

为此，Video Arts 提出并落地了一套 **「自主勘查 Harness × 判别式定量测量 × 通用大模型语义 × 跨模态检索与并行切片」** 的工程体系：

| 核心价值 | 传统方案痛点 | Video Arts 的解决路径 |
|---|---|---|
| **像调查员一样自主看片** | 固定抽帧脚本，问什么都扫一遍固定流程 | 基于 `OpenJiuwen ReActAgent` + 统一调查会话（WorkingSet / CoverageCube），围绕假设自主决定`粗扫 → 重叠滑窗细看 → 小模型定位 → 接缝高清放大 → 校验复核` |
| **模型做语义，测量做裁决** | VLM 数数不准、把透视重叠当碰撞 | **宪法 Principle III 分层**：YOLOX / 跟踪器 / 掩码 / 几何规则做定位、框距收敛与计数台账；通用多模态大模型只做语义理解与推理；任何结论不得缺三元组证据 |
| **零 token 免费信号先行** | 全量视频直接调 VLM，算力与接口费用失控 | **L0–L4 注意力阶梯**：帧差突变、路面运动团块、列车在场信号、候选交汇对先本地零 token 筛片，命中高价值区间再按预算升档放大 |
| **绝不捏造“没看到 = 没有”** | 抽帧漏过关键 2 秒却自信回答“无异常” | 显式追踪 6 种覆盖分区（细看 / 测量 / 仅索引 / 抽样 / 未看 / 失败），未完整覆盖区间强制声明，单模型缺独立背书如实标记 `unverified` |
| **一套底座同时支撑开放问答 + 行业专包** | 一个新场景就要重写整条后端流水线 | **开放 Agent Loop + 声明式场景包（Scenario Packs）**：零代码/参数化扩展交通碰撞、抛洒物、逆行、车流统计、周界/铁路侵入、站台拥挤等场景 |

---

## 二、技术血脉：融合 Agentic 论文与海内外一线工业实践

本项目并非闭门造车，而是系统性消化了 **2024–2026 年 Agentic Video Understanding 学术界前沿工作**，结合 **国内深度推理方案（联汇科技 VLX-VR）** 与 **海外及澳大利亚智能安防产品（icetana、NVIDIA Metropolis VSS、Ambient.ai 等）** 的深度调研与真实素材实测，收敛出工程可落地、可审计的架构选择：

| 来源谱系 | 参考代表 / 调研基准 | 我们吸收并工程化的核心思想 | 调研文档 |
|---|---|---|---|
| **Agentic 视频理解论文** | **VideoAgent**（ECCV 2024）、**Deep Video Discovery**（NeurIPS 2025）、**ActiveVideoPerception**（CVPR 2026 Findings）、**VideoARM**（CVPR 2026）、**VideoLucy**（NeurIPS 2025） | 把视频视作可主动探索的交互环境：`plan → observe → think → memorize` 多轮取证；结构化时序与目标记忆代替纯文本长摘要；由粗到细工具调用配合有界停止规则 | [学术 SOTA 综述](docs/research/02-academic-sota.md) · [外部生态调研](docs/upgrade-v2/EXTERNAL-LANDSCAPE-2026-11-09.md) |
| **滑窗触发与视觉提示增强** | **SimpleStream**（`arXiv:2604.02317`）、**DeltaStreamer**（`arXiv:2610.19849`）、**ExtremeWhenBench**（`arXiv:2606.12300`）、**SeeUnsafe**（AAP 2025）、**PANDA**（NeurIPS 2025） | 先做对重叠滑窗、变化触发与检索定位再谈记忆（避免帧缝盲区与 85% 定位失败）；局部 ROI 裁切与框提示叠加大幅提升低速小目标/角碰辨识度；定向证据回放不丢上下文 | [学术 SOTA 综述](docs/research/02-academic-sota.md) · [方案总纲](docs/视频异常事件分析Agent平台方案.md) |
| **国内 · 杭州联汇科技（OmAI 联汇）** | **VLX-VR / om-agent**（`arXiv:2609.09985`，`Think–Memory–Observation` 视频深度推理） | 深入拆解其显式记忆读写与 MINERVA 评测口径（区分学术五选一 MCQ 与工业开放取证）；确立 **“不跟模型厂商卷榜单参数，把护城河建在 Harness 层的可审计记忆、四层复核门禁与确定性物理测量”** 的差异化策略 | [联汇 VLX-VR 研判](docs/competitive/vlx-vr.md) |
| **海外及澳大利亚 · icetana / NVIDIA VSS / Ambient.ai** | **澳大利亚 `icetana`**（自学习常态基线与人审低负荷工作点）、**NVIDIA Metropolis VSS**（切片检索与告警复核）、**Ambient.ai**（边缘 VLM 降误报与非人脸合规） | ① 借鉴 **澳大利亚 `icetana`** 的自学习常态异常发现作为 **L0 可选候选触发源**（只做候选触发、不越权定性）及“每路每日少量高价值待复核”的值班工作点建模；② 吸收 **NVIDIA VSS** 的片段时间合并与 `confirmed / rejected / unreviewed` 三态复核；③ 对齐非生物特征匿名统计合规红线 | [第二轮交叉验证](docs/general-video-agent/03-round2-cross-validation.md) · [系统总设计](docs/general-video-agent/02-overall-system-design.md) · [NVIDIA VSS 解剖](docs/research/nvidia-vss-2026.md) |

> **我们的理性收敛（参见 [`AGENTS.md`](AGENTS.md) 与 [系统诊断报告](docs/upgrade-v2/AGENTIC-VIDEO-DIAGNOSIS-AND-TARGET-ARCHITECTURE-2026-11-10.md)）**：  
> 行业内没有任何一家把「**自主取证 ReAct 循环 + 确定性小模型测量 + 证据链三元组/覆盖面追踪 + 诚实降级 + 多租户 BS 平台 + 场景包引擎**」完整收口成开源/可私有化白盒工程。我们不靠模型榜单数字营销，而是靠 **Harness 工程可验证性** 解决真实业务里“看得见、算得准、说得清、查得到”的最后一公里。

---

## 三、总体方案与核心架构

### 3.1 系统全景图

```
浏览器工作台（28 页零构建 HarmonyOS v2 全浅色前端 /web）
        │  JWT HttpOnly Cookie / API Key / Accept-Language + ?lang=
        ▼
FastAPI 平台网关（src/panoptes/platform/app.py）
  ├─ 认证与多租户隔离（scrypt 口令 · 同租户跨用户 404 隔离 · 游客一次性令牌 · 审计台账）
  ├─ 模型档案与 SSRF 门禁（fast / strong 两级路由 · 多模态连通测试 · 逐笔 token/成本账本）
  ├─ 统一对话与自主取证（/api/agent/chat → OpenJiuwen ReActAgent + 统一调查会话 043/045/046）
  │    ├─ TaskPlanningRail / SkillUseRail / TaskCompletionRail / VisualWorkingMemoryProcessor
  │    └─ 证据工具环：scan / 重叠 dense_frames / detect_window(MOT+pair_events) / zoom(seam ROI) / OCR-VQA
  ├─ 确定性与并行任务队列（platform/tasks.py + worker.py 子进程隔离执行）
  │    ├─ Opsis 深析（P0–P6） & 快速链路（road_debris / wrong_way）
  │    ├─ 确定性统计/监测管线（flow_stats / zone_intrusion / rail_intrusion / station_congestion）
  │    └─ Superpod 并行调度（15s 片段 / 地理栅格瓦片多池并发：agent/superpod + geo/）
  └─ 跨模态检索与空间视图（retrieval/：google/embeddinggemma-2 768d + RRF 融合 + 二维投影 /api/index/space）
        │
        ├── PostgreSQL（生产）/ SQLite WAL（开发）
        └── LocalStorage / S3 兼容对象存储（HTTP 206 Range 逐帧流播放）
```

> 更多细节见 [架构入口](docs/architecture.md)、[011 目标架构说明](docs/agentic-video-platform/architecture.md) 与可交互图表 [architecture.html](docs/agentic-video-platform/architecture.html)。

### 3.2 四大差异化技术支柱

1. **统一 Agentic 调查内核（`agent/agent_runtime.py` + `agent/session/` + `agent/loop/` + `agent/harness/`）**
   * **重叠滑窗防漏**：短片自动以带重叠步长切窗（如 6–8s 窗长、2s 步长重叠），强制 `max_frames<=12` 保持网关 `detail="high"` 高清输入，彻底消除“事件恰好卡在分段边界秒”的盲区。
   * **零 token 小模型反哺 VLM 放大**：[`detect_window`](src/panoptes/agent/tools/detect.py) 自动过滤行车记录仪底缘本车引擎盖干扰框，计算非本车目标的像素距离收敛与撞后共停特征（`pair_events`），并紧贴两车交界接缝算出 `contact_roi_xyxy` 喂给 [`tool_zoom`](src/panoptes/agent/eyes.py) 做均匀全窗高倍率核验——**不手猜 ROI、不盲信 2D 框重叠，也不以缺少碎片飞溅否定低速同深度相抵碰撞**。
   * **全链路可审计账本**：每次工具调用写明 `why`、预算余量与覆盖增量；`Observation / Claim / Citation` 严格校验，单模型缺独立验证时如实保留在未背书断言区，不污染已核实正文。

2. **宪法 `v1.5.0` 工程治理（[`.specify/memory/constitution.md`](.specify/memory/constitution.md)）**
   * **12 条核心原则（I–XII）** 硬约束代码行为：证据三元组优先（I）、免费信号先行（II）、判别式测量×通用模型语义分离（III）、全站中英双语零缺翻（IV）、诚实降级（V）、对照组与回归纪律（VI）、场景包参数化边界（VII）、凭证不出内存（VIII）、不以内部档位拒绝用户意图（IX）、模型决策权与统一执行循环（X）、记忆与时间线是一等产物（XI）、追加式单一轨迹事实源（XII）。
   * 受控静态门禁保障演化不走样：`scripts/dispatch_fingerprint.py --check`、`scripts/check_session_architecture.py`、`scripts/check_i18n.py`、`ruff` 与多级 pytest。

3. **跨模态检索与语义空间视图（004 + 010）**
   * 自 2026-10-23 起默认编码器升级为 **`google/embeddinggemma-2`**（740M，768 维 `omni_v1`：文本走 query/document 非对称 prompt，图像/视频帧同空间对齐；保留 SigLIP 2 int8 ONNX 兼容回滚），融合词法检索（`lexical_v1`）与 RRF（`rrf_fused_v2`），并支持视频级聚合及同视频相邻片段智能合并。
   * 提供离线二维投影空间视图（`web/space.html` + `/api/index/space`、`POST /api/search/space`）：投影仅作可视化展示，打分排序严格以高维原始余弦与检索融合为准（带单测门禁）。

4. **多尺度长内容并行架构（016 Superpod）**
   * 支持长视频（15s 片段 ±1s 重叠 / 1fps 粗扫 + 3–5s 细看）与 **GeoTIFF / 常规大图栅格瓦片**（`512–1024px` + 20% 重叠 + 父图坐标并集融合，支持无 CRS 纯像素坐标、>200MP 显式拒绝）的进程内多池并发调度，兼顾覆盖完整性与调用预算收敛。

---

## 四、界面预览与功能矩阵

平台前台采用 **零构建原生 ES Module + 全浅色 HarmonyOS v2 视觉规范**（`web/app/harmony.css`，共 **28 个 HTML 页面**，参见 [视觉规范文档](docs/frontend-visual-system.md) 与 [`web/README.md`](web/README.md)）：

| 主控制台（欢迎页与智能路由） | 跨模态检索与素材库 |
|---|---|
| ![主控制台欢迎页](docs/shots/frontend-v2/web-welcome.png) | ![跨模态检索页](docs/shots/frontend-v2/web-search.png) |

* **主对话与推理工作台（`chat.html` / `analysis.html` / `report.html`）**：支持自动判档 / 视频分析 / 深度推理 / 交通流统计 / 区域监测 / Superpod 并行分析切换；展示实时推理轨迹、证据封面图、关键帧 BBOX 叠加与 HUD 切换、六章节双语取证报告及导出。
* **检索与空间视图（`search.html` / `space.html`）**：支持以文搜视频、以图搜视频、以视频搜视频及向量分布探索。
* **并行分析与行业专包台（`superpod.html` / `packs.html` / `events.html` / `investigations.html` / `dossier.html` / `duty.html`）**：覆盖场景包测试、多视频案卷汇总、ROI 区域绘制与值班监测演示视图。

### 已登记场景包与分析模式一览（[源码目录](src/panoptes/scenario/packs/)）

| 场景包 ID / 模块 | 模式 | 核心机制与能力 |
|---|---|---|
| `traffic` | `analyze`（P0–P6） | 交通事故全流程深析：008 感知骨架（YOLOX/D-FINE 路由、ByteTrack 风格跟踪、单方撞护栏/翻车轨迹、`sustained_contact` 边界、GrabCut 接触核查）+ AR 标注视频 + 双语六章报告 |
| `road_debris` / `wrong_way` | 快速链路（L0+L1→P2→P6） | 固定机位公路抛洒物（YOLOX + MOG2/亮斑）与逆行快速识别；夜间仅有车灯时保持“疑似”保守定性 |
| `flow_stats`（013） | `statistics`（零 token 主线） | `2fps` + `3×3` 切片车辆/行人双跟踪 + 停车段状态机 → 逐车台账、截图画廊与统计 HUD 标注视频；可选有界 VLM 复核（硬限 ≤30 分钟） |
| `zone_intrusion` / `rail_intrusion`（014） | `monitoring` | `2fps` + `6×6` 切片人员检测、断档/并发碎片缝合 + 脚点区域包含状态机 + 列车在场两级三态裁决；场景门禁检测到铁路场景时可自动改派 `rail_intrusion` |
| `station_congestion`（048） | `monitoring` | 基于真实 704×576 站台 DVR 素材打磨：`tile_grid=1` 整帧防虚增人数 + 本机位分位数拥挤分级 + 门态三字段（`train_present`/`psd_state`/`car_load`）有界复核「上不了车」 |
| `escalator_verdict` / `train_verdict` / `film_index` / `water_level` | 专用/扩展包 | 扶梯/列车/电影分镜索引与水位扩展能力 |

---

## 五、目录结构

```text
AIVideoPlatform/
├── .specify/memory/constitution.md   # ★ 项目宪法 v1.5.0（十二条不可协商约束）
├── specs/                            # ★ Spec Kit 规格库（001–048 + _registry 唯一注册表）
├── src/panoptes/                     # ★ 核心实现
│   ├── agent/                        #   ReAct 主循环 · session/ 工作集与四层复核 · harness/ · superpod/
│   ├── pipeline/                     #   P0–P6 深析引擎 · stats/zone/station 确定性管线 · HUD 渲染
│   ├── perception/ & smallmodel/     #   YOLOX-S / D-FINE 适配 · ByteTrack 跟踪 · 几何/缝合 · 可选姿态接口
│   ├── signals/                      #   L0/L4 零 token 免费信号（帧差 / SSIM / 间隙扫描 / 列车信号）
│   ├── retrieval/ & geo/             #   EmbeddingGemma 2 / SigLIP 2 跨模态检索 · 二维投影 · 地理栅格切片
│   ├── scenario/packs/               #   声明式场景包（领域阈值/提示词/词表与平台层严格隔离）
│   ├── platform/                     #   FastAPI 网关 · 多租户隔离 · 任务租约队列 · 凭证加密库 · 双语协商
│   ├── capabilities/ & packs/ & i18n/#   能力目录与诚实降级校验 · 扩展包校验 · 中英双语表
├── web/                              # ★ 28 页零构建前端（HarmonyOS v2 视觉层 + 原生 ES Module）
├── deploy/                           #   Docker Compose / Dockerfile / Caddyfile / 环境模板
├── docs/                             #   方案文档 · 学术/竞品研判 · 架构图 · 视觉规范
├── tests/                            #   unit（零 token）/ integration / contract（含契约与架构指纹校验）
├── scripts/                          #   架构指纹门禁 · 双语检查 · 锚点评测 · 索引重建脚本
└── eval/                             #   种子视频与 gt_v2 评测配置
```

---

## 六、快速开始

### 1. 一键本地拉起（推荐，默认国内镜像）

```bash
bash scripts/quickstart.sh
```

一条命令完成：预检 → `.venv`（Python 3.11+，优先 uv 托管 3.13）→ 从 `uv.lock` 哈希锁定安装依赖
（默认清华 TUNA 镜像）→ 拉取 YOLOX-S 小模型权重（默认 gh-proxy/hf-mirror 国内候选，sha256 门）→
启动平台并验证就绪。浏览器访问 `http://127.0.0.1:18898/web/index.html`；首次启动随机管理员口令
**只展示一次**。海外或镜像故障加 `--official`；只装不启动加 `--setup-only`；全量依赖（含
torch/EmbeddingGemma-2 语义检索，~1.5GB 权重）加 `--full`。详见
[`deploy/installer/local-dev.md`](deploy/installer/local-dev.md)（镜像矩阵/覆盖开关/排障）。

> 形态边界：quickstart 是**开发/体验**形态（SQLite + LocalStorage，无 Docker）；
> **生产部署仍走 `docker compose`**：`bash scripts/install.sh`（在线/离线一键，见
> [`deploy/installer/README.md`](deploy/installer/README.md)）。华为云 ECS 一键与镜像覆盖见
> [`deploy/installer/local-dev.md`](deploy/installer/local-dev.md) §6.1。

装好后的日常维护（一键启动前后端/管理员口令/诊断）：

```bash
bash scripts/ctl.sh start              # 后台启动前后端（零构建前端由平台同进程伺服）并验证就绪
bash scripts/ctl.sh passwd --generate  # 随机强管理员口令（只展示一次）；交互式：ctl.sh passwd
bash scripts/ctl.sh doctor             # 平台自检 + 国内镜像可达性/权重/ffmpeg/磁盘诊断
bash scripts/ctl.sh status|stop|restart|logs
```

### 2. 手动环境准备（等价路径，Python 3.11+，推荐 3.13 + `uv`）

```bash
# 基础环境（引擎 + FastAPI 平台）；国内网络可先 export UV_DEFAULT_INDEX/PANOPTES_PIP_INDEX_URL
uv venv .venv --python 3.13
uv sync --frozen --all-extras   # 含 openjiuwen ReAct / onnxruntime / embeddinggemma 依赖

# 可选：拉取本地小模型权重（权重不随仓库提交，放 var/models/；默认国内镜像候选 + sha256 门）
bash scripts/fetch_smallmodel.sh
# 语义检索编码器（Apache-2.0，~1.5GB，默认 hf-mirror.com）
bash scripts/fetch_embedding_model.sh
```

> 说明：不装 `agent` extra 时对话会诚实回退单次模型问答；不装 `perception` extra 时小模型检测会明确标为不可用而不伪造“未检出”。生产容器化编排参考 [`deploy/compose.yaml`](deploy/compose.yaml) 与 [`deploy/.env.example`](deploy/.env.example)（构建源默认国内镜像，可覆盖）。

### 3. 启动 BS 平台服务与控制台

```bash
.venv/bin/python -m panoptes.platform serve --port 18898
# 或使用 uvicorn（接入外部网关域名白名单时按需设置 PANOPTES_MODEL_URL_ALLOWED_HOSTS）
.venv/bin/uvicorn panoptes.platform.app:create_app --factory --host 127.0.0.1 --port 18898
```

浏览器访问 `http://127.0.0.1:18898/web/index.html`。quickstart 首次启动会生成**随机管理员口令（只展示一次）**；手动路径使用内置默认管理员账号 `jamespang`，部署前必须修改口令（详见 [`SECURITY.md`](SECURITY.md)）。模型 API Key 仅在运行时经控制台“模型与接入”配置并加密入库，绝不写入代码或日志。

### 4. CLI 常用命令

```bash
.venv/bin/panoptes doctor                                        # 环境、依赖、双语与凭证路径自检
.venv/bin/panoptes packs                                         # 查看全部已加载场景包
.venv/bin/panoptes scan eval/videos/jilin_tonghua_rear_end.mp4   # 零 token L0 扫描分析
.venv/bin/panoptes analyze eval/videos/jilin_tonghua_rear_end.mp4 --concern "分析有没有交通事故" --lang zh
.venv/bin/panoptes stats <video>                                 # 013 交通流统计台账与 HUD
.venv/bin/panoptes zone <video>                                  # 014 区域/轨道侵入监测
.venv/bin/panoptes station <video>                               # 048 地铁站台拥挤分析（默认关 HUD 盲测，可加 --hud）
```

### 5. 代码与契约校验（修改后必跑）

```bash
ruff check src tests                                             # 代码规范检查
python scripts/dispatch_fingerprint.py --check                   # 核心调度/循环 AST 指纹守护
python scripts/check_session_architecture.py --check --tree WORKTREE  # 会话接线完整性与不增长门禁
python scripts/check_i18n.py --check                             # 中英双语 0 缺翻门禁
pytest tests/unit -q                                             # 确定性单元测试（零网络、零 token）
```

---

## 七、当前真实状态与诚实边界（不夸大、可核验）

按照宪法 Principle V 与 [`AGENTS.md`](AGENTS.md) 的工程纪律，本 README 明确区分 **“已跑通”** 与 **“尚未闭环 / 待实测”**，不把单段定性样本或离线 fixture 测试宣传为通用指标：

1. **交通事故与对话自主取证（008 / 043 / 045 / 046）**：
   * 确定性 P0–P6 在 `jilin_tonghua_rear_end.mp4` 实测全链路打通；对话 ReAct 重叠滑窗 + 小模型 `pair_events` + 接缝 `zoom` 已在第三方低速碰撞实片（`stream.mp4` 无剧透中文提问）验证检出碰撞与同深度核验。
   * **尚未完成**：大规模真实 60 段分层盲测人类真值（GT）评测集与多模型消融回归；D-FINE 11 类自定义权重训练接入（当前由 YOLOX-S COCO 兜底）；街景 `gap_scan.v1` 对暗色沥青路面像素间隙退化仍待后续掩码升级；未配置双模型档案时，单模型断言将如实标为未获独立模型背书。
2. **交通流 / 区域闯入 / 站台客流专项管线（013 / 014 / 048）**：
   * 产品流水线、报告与 HUD 已落地并在真实样本跑通（`flow_stats` 184s 道口片段 371 轨/132 停、`zone_intrusion` 真实网关 3/3 列车误报复核通过、`station_congestion` 22 段 SD 站台参数基线验证通过）。
   * **尚未完成**：`flow_stats` / `zone_intrusion` / `station_congestion` 的独立人工标注事件级 GT 尚未完备（不宣称全局 P/R）；`flow_stats` 当前受单段解码算力限制**硬上限 30 分钟**，>30 分钟分段统计与跨块轨迹缝合归属于待实现的 **047 通用长视频分层上下文底座**。
3. **开放词汇检测与人体关键点（045 Wing A）**：
   * 开放词汇/参考图指称（`OpenReferringProvider`）与人体关键点（`perception/pose.py` RTMPose 适配器）已做好接口与诚实降级契约，**默认环境下均不挂载外部权重**，遇到特定专有大件物品识别或高精度摔倒姿态估计时，明确返回 `capability_gap` 或退回框比例/VLM 辅助观察，不冒充精密骨骼/开集检测。
4. **在线实时流与长视频冷热分层底座（017 / 047 / 048）**：
   * `017` 在线实时运行时（`web/duty.html` 最小演示界面已就位）**后端流式服务尚未动手**，平台当前严格定位为**离线视频与已归档片段的事后深度取证与复核**（不宣称毫秒级实时布控）；`047` 三源 `TimeBase` 与五级长视频上下文体系处于规格已立项待实施阶段。
5. **跨模态检索与并行（004 / 010 / 016）**：
   * 音频理解塔与原生整段视频编码器尚未加载（语音查询返回 0 命中）；向量仍存储在关系库 `vector_json`（pgvector 与独立 embed sidecar 待扩展）；`016` Superpod 已完成 112.9MP Maxar GeoTIFF 与平台图像/视频入口验证，真实 1 小时超长视频全量消融待跑。

---

## 八、延伸阅读

* 完整产品与演进方案：[docs/视频异常事件分析Agent平台方案.md](docs/视频异常事件分析Agent平台方案.md)
* 系统架构与目标演进：[docs/architecture.md](docs/architecture.md) · [docs/agentic-video-platform/architecture.md](docs/agentic-video-platform/architecture.md)
* 竞品与学术调研：[联汇 VLX-VR 研判](docs/competitive/vlx-vr.md) · [工业平台调研](docs/research/01-industry-platforms.md) · [学术 SOTA 综述](docs/research/02-academic-sota.md) · [外部生态调研](docs/upgrade-v2/EXTERNAL-LANDSCAPE-2026-11-09.md)
* 前端设计规范与控制台说明：[docs/frontend-visual-system.md](docs/frontend-visual-system.md) · [web/README.md](web/README.md)
* 安全合规与贡献约定：[SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [感知模型合规政策](docs/perception-models.md)
