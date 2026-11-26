# NVIDIA Metropolis VSS（Video Search and Summarization）技术解剖

> 调研时间：2026-11-04 ｜ 覆盖版本：VSS 3.3.0（当前默认文档版）+ 2.x 历史
> 全部结论基于 NVIDIA 官方文档 / 官方博客 / GitHub（版本号与日期可核对）。凡不能核实的写在正文里标 **未核实**。
> 本文只做只读检索，没有下载或运行 VSS。

---

## 0. 一句话结论

VSS 不是「一个 VLM 看视频」，而是**一条以 N 秒 chunk 为基本数据单元、以时间码为主键的流式 ETL 管线**：
DeepStream 解码/批处理 →（CV 检测跟踪 ∥ 视频 embedding ∥ VLM 逐 chunk 结构化事件）→ Kafka/ELK 落库
→ LLM 分层聚合（CA-RAG）→ 多路检索 + VLM critic 复核 → Agent/MCP 出具报告与告警裁决。

它真正"看视频"的地方非常朴素：**每个 chunk 均匀抽 N 帧丢给 VLM**。工程复杂度全部在
「chunk 怎么切、抽几帧、事件怎么带时间码、跨 chunk 怎么合并、检索结果怎么复核、多少路/多贵」。

---

## 1. 版本与时间线（Q6）

| 版本 | 日期 | 事实 | 来源 |
|---|---|---|---|
| 蓝图首发 | 2024-07-29（原文），2025-01-06 改写为 Blueprint | 早期访问（early access）；组件 = stream handler / NeMo Guardrails / DeepStream VLM pipeline / Milvus / CA-RAG / Graph-RAG | [blog-2025-01](https://developer.nvidia.com/blog/build-a-video-search-and-summarization-agent-with-nvidia-ai-blueprint/) |
| v2.0.0（GitHub tag `v1.0`） | 2025-03-15 | 早期访问版首次进 GitHub | [releases API](https://api.github.com/repos/NVIDIA-AI-Blueprints/video-search-and-summarization/releases) |
| 2.2.0 | — | 引入 **GraphRAG** 性能改进、**NVILA-15B** 研究模型、`num_frames_per_chunk`/`vlm_input_width` 等参数 | [2.x notes](https://docs.nvidia.com/vss/3.3.0/release-notes/vss-2-x-release-notes) |
| 2.3.0 | GitHub 2025-04-21；GA 博客 2025-05-18 | **首个 GA**；单卡 A100/H100/H200；NVILA + Llama 3.1 8B；Riva ASR 音频；Grounding DINO + SAM2 + NvDCF；GraphRAG 边摄取边建 | [blog-2025-05](https://developer.nvidia.com/blog/advance-video-analytics-ai-agents-using-the-nvidia-ai-blueprint-for-video-search-and-summarization/) |
| 2.3.1 | 2025-07-04 | B200、GCP OneClick | releases |
| 2.4.0 | 2025-09-24 | **Cosmos-Reason1（7B）**；`/generate_vlm_captions`、`/reviewAlert`；Event Reviewer；精度评测框架 | 2.x notes |
| 2.4.1 | 2026-01-28 | Cosmos-Reason2 + Qwen3-VL；GH200/GB200；**移除 VILA-1.5 / NVILA** | 2.x notes |
| 3.0.0 | 无 GitHub tag（**未核实**具体日期） | 模块化重构：RTVI（RT-CV / RT-Embedding / RT-VLM）、VIOS、Behavior Analytics、Alert MS、API Gateway/MCP；早期访问 | [3.3 release notes](https://docs.nvidia.com/vss/3.3.0/release-notes) |
| 3.1.0 | 2026-03-18 | attribute search、multi-embedding fusion、**critic agent**；RADIO-CLIP/SigLIP2 目标级 embedding；AGX Thor / DGX Spark | releases |
| 3.2.0 | 2026-06-16 | **首个 3.x GA**；**全部微服务与 agent 源码上 GitHub**；Agent Skills、Helm、RT-CV-3D(MV3DT)、音频 | release notes |
| 3.2.1 | 2026-07-23 | 默认 VLM 换 Cosmos Reason 3 Nano | releases |
| 3.3.0 | 2026-10-21 | Adaptive EVS（token 剪枝）、`vss` CLI、CLI memory、`vss-build-vision-ai` 单一部署技能 | releases / [blog-2026-05](https://developer.nvidia.com/blog/transform-video-into-instantly-searchable-actionable-intelligence-with-ai-agents-and-skills/) |

2026 年的两条公开叙事：**5 月**讲"agentic search + skills"，**9 月**讲"降本（Adaptive EVS + 一键编排）"——
[blog-2026-09](https://developer.nvidia.com/blog/lower-the-cost-of-building-and-running-visual-ai-agents-with-nvidia-vss-blueprint-3-3/)。

---

## 2. 管线：每一层跑在哪、负责什么（Q1）

VSS 官方把系统分三层：**Real-Time Video Intelligence**、**Downstream Analytics**、**Agent & Offline Processing**
（[3.3 首页](https://docs.nvidia.com/vss/3.3.0/)）。

| # | 阶段 | 跑在哪 | 组件 | 输入 → 输出 |
|---|---|---|---|---|
| 1 | 接入/录像 | CPU（容器化微服务） | **VIOS / VST / NVStreamer** | RTSP / 文件 → 可回放的 clip URL（按 sensor_id + 时间戳取片段） |
| 2 | 解码 | **GPU：NVDEC** | DeepStream `Gst-nvvideo4linux2` | 码流（H.264/H.265/AV1/JPEG/MJPEG）→ NV12/YUV 帧 |
| 3 | 批处理 | GPU | **nvstreammux** | 多路帧 → 一个 batch（这是"单卡多路"的关键） |
| 4 | CV 检测/分类/跟踪 | GPU：TensorRT / Triton | **RT-CV**（rtvi-cv-app，基于 deepstream-test5）：`nvinfer`/`nvinferserver` + `nvtracker` | 帧 → 框/类别/ID/轨迹 → protobuf → Kafka |
| 5 | 目标级 embedding | GPU | RT-CV 内置 SigLIP2（3.1 起还有 RADIO-CLIP） | 目标 crop → 向量（供以图搜图/属性检索） |
| 6 | 行为分析 | CPU（Kafka 流处理） | **Behavior Analytics** | 帧元数据 → 速度/方向/轨迹、tripwire/ROI/邻近 → `nv.Incident` / `nv.Behavior` |
| 7 | 视频 embedding | GPU：Cosmos-Embed1 TensorRT | **RT-Embedding**（DeepStream 管线） | chunk（默认示例 10s；检索入库基准 5s）→ 每 chunk 1 个向量（chunk 内均匀抽 **8 帧**） |
| 8 | VLM 逐 chunk 推理 | GPU：**vLLM** 上的 VLM（本地 NIM 或远端） | **RT-VLM** | chunk（N 帧）→ 结构化事件 JSON / 描述（SSE 或 Kafka） |
| 9 | 聚合/摘要 | LLM 服务（NIM） | **Video Summarization MS + CA-RAG**（3.3 起不再申请 GPU） | 事件序列 → `structured_events`（每批 ≤50 条）+ `aggregated_summary` |
| 10 | 告警裁决 | VLM + CPU 服务 | **Alerts Microservice** | 告警时间窗 clip + 分类型 prompt → verdict `confirmed/rejected/unverified` + reasoning → ES |
| 11 | 检索 | ES kNN + LLM 路由 + VLM critic | **Search workflow / search agent** | 自然语言 → embed/attribute/fusion/object/tag 五路 → 带时间码 clip |
| 12 | Agent/报告 | LLM + MCP | **VSS Agent**（Nemotron）+ VA-MCP + tools | 问题 → 计划 → 工具调用 → 报告/答案 |
| 13 | 交付面 | CPU | Next.js UI、Kibana、Phoenix、Kafka topic | 人看的界面与下游消费者 |

关键事实：

- **RT-CV 就是 DeepStream**："leverages NVIDIA DeepStream SDK… builds on deepstream-test5"，核心组件明列
  nvstreammux / nvdspreprocess / nvinfer / nvtracker / msgbroker（[RT-CV 文档](https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/object-detection-and-tracking)）。
- **NVDEC 是硬解码**：`Gst-nvvideo4linux2` "uses the **NVDEC** hardware engine to decode the bitstream"
  （[DeepStream 插件文档](https://docs.nvidia.com/metropolis/deepstream/dev-guide/text/DS_plugin_gst-nvvideo4linux2.html)）。
- **NIM 的位置**：VLM / LLM / embedding 都是 NIM（Cosmos-Reason2-2B/8B、Cosmos3-Reasoner、Cosmos-Embed1、Nemotron-3.5-Lightning-30B-A3B），
  但**可以换成本地容器或远端 OpenAI 兼容端点**（[许可页](https://docs.nvidia.com/vss/3.3.0/appendix/license-information)）。
- **不是每层都上 GPU**：3.3 起 Video Summarization 服务不再占卡，解码+CV+embedding+VLM 才吃 GPU。

---

## 3. 「一帧到底怎么被分析」——逐步走一遍

以一段 RTSP 仓库摄像头为例（数字均为文档默认/基准配置）：

1. **注册流**：VIOS 收录 RTSP，返回 asset/stream id；后续所有元数据都以 `sensor_id` 为键。
2. **硬解**：NVDEC 解出 1080p30 帧。若开了 `RTVI_ENABLE_GOP_DECODE_OPT`（默认 true，仅文件解码），
   **整个 GOP 内没有命中抽样帧时直接丢弃 delta 帧**——这是"不做无谓解码"的第一道省算力。
3. **合批**：nvstreammux 把多路帧拼 batch；batch-size 是吞吐旋钮（文档示例 16）。
4. **CV 分支**：`nvinfer` 跑 TensorRT 引擎（默认 2D 检测 RT-DETR；开放词表用 Grounding DINO），
   `nvtracker` 给 ID，输出 protobuf 到 Kafka `mdx-*`。单卡 H100 在默认设置下 **8 路 1080p30 不掉帧**；
   要更多路就开 `skip-interval` / `smart-infer`（同一目标不重复算 embedding）。
5. **Embedding 分支**：把流按 `chunk_duration` 切块（检索入库基准 **5s**），每块**均匀抽 8 帧**，
   Cosmos-Embed1 出**一个 chunk 向量**（含帧级元数据一起进 Kafka）。
   可选**时序去重**：滑动窗口（如 60 个向量）比较连续相似度，只保留"新内容"的向量（[RT-Embedding](https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/video-embedding-generation)）。
6. **VLM 分支**：同一个 chunk 按 `chunk_duration` + `chunk_overlap_duration` 切，抽 **N 帧**
   （环境变量默认 `30`；性能基准里摘要用 20 帧、实时 VLM 用 80 帧 / 448×448 / 7,840 vision tokens），
   送 vLLM 上的 Cosmos3-Nano-Reasoner。
7. **VLM 输出**：不是自由文本，而是**结构化事件对象数组**——见 §4.1，形如
   `{"id":4,"type":"ladder use","start":7.0,"end":29.33,"description":"..."}`，
   外加整段 chunk 的简短 summary。需要纯描述时开 `ENABLE_DENSE_CAPTION`。
8. **落库**：SSE 实时回 + Kafka（`mdx-vlm-captions`）→ Logstash → Elasticsearch；
   每条消息带 `chunkIdx / start_pts / end_pts(ms) / start_ntp / end_ntp / is_first / is_last`。
9. **聚合**：CA-RAG 把事件按批（≤50 条）聚成 `structured_events`，再出一条 `aggregated_summary`；
   跨 chunk 同类事件默认用 `|` 拼接原文，开 `LVS_ENABLE_LLM_MERGING` 则让 LLM 合成一段通顺描述（多一次 LLM 调用）。
10. **检索**：用户问"有人搬梯子吗"→ LLM 先做 query decomposition（重写 query / attributes / 时间范围），
    路由到 embed / attribute / fusion / object / tag；ES 召回后 **critic agent（Cosmos3 Nano VLM）逐条复核**，
    再返回带 `start_time/end_time`（ISO 8601）的 clip + 截图。
11. **告警**：CV/行为分析触发 `nv.Incident` → Alerts MS 按 sensor + 时间戳去 VIOS 取那段 clip（常见只有 2 秒级）
    → base64 塞进 VLM + 该告警类型的 prompt → verdict + reasoning → ES/Kafka。
12. **Agent 收口**：VSS Agent 用 Nemotron 规划，经 MCP 调 video understanding / search / summarization / snapshot，
    产出报告；同一个 agent 还能被 Claude Code / Codex / OpenClaw 用 Agent Skills 驱动。

---

## 4. 模型与「VLM 到底被要求输出什么」（Q2）

### 4.1 每个 chunk 的输出（实测到的真实 schema）

摘要工作流的默认输出是**事件级 JSON**，不是 caption（[Video Summarization 文档](https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/video-summarization)）：

```json
{
  "id": 4,
  "type": "ladder use",
  "start": 7.0,
  "end": 29.33,
  "description": "The individual approaches the ladder, suggesting intent to use it ... | A worker wearing a yellow hard hat ... climbs the ladder ..."
}
```

- 字段固定为 `id / type / start / end / description`；`start/end` 是**秒**，由 VLM 在 chunk 内自报。
- 跨 chunk 同一事件会变成多条相邻同类型事件（默认 `|` 拼接，可选 LLM 合并）。
- 另一条路径是**二值告警**：实时 VLM 用 `OSL=1`，只要一个 Yes/No token（[RT-VLM 性能页](https://docs.nvidia.com/vss/3.3.0/appendix/performance/microservices/rt-vlm-performance)）。
- 告警复核路径输出 `Incident` JSON：`category / isAnomaly / llm.queries[].response / info.reasoning / info.priority`，
  裁决映射为 `confirmed / rejected / unverified`（[Alerts MS](https://docs.nvidia.com/vss/3.3.0/system-components/analytics-microservices/alerts-microservice)）。

**粒度**：默认 **per N-second chunk**（示例 10–15s，最佳实践建议 30–60s），不是 per frame，也不是 keyframe。
帧只是 chunk 内的采样证据；事件时间码由模型给，精度上限 = chunk 长度 + 模型的时间判断（**误差指标未核实**）。

### 4.2 模型清单

| 角色 | 模型 | 规模/精度 | 备注 | 来源 |
|---|---|---|---|---|
| VLM（当前默认） | **Cosmos3-Nano-Reasoner** / Cosmos3-Super-Reasoner | Nano 可单卡、Super 在 L40S 上放不下；NVFP4/FP8/BF16 | 3.2.1 起默认 | 性能页 / 许可页 |
| VLM（通用） | **Cosmos-Reason2-2B / 8B** | 2B、8B | NVIDIA Open Model License | 许可页 |
| VLM（历史） | **Cosmos-Reason1-7B** | 7B（同系列还有 56B） | 2.4.0 引入；论文只给 7B/56B 两档 | [arXiv 2503.15558](https://arxiv.org/abs/2503.15558) |
| VLM（历史） | **NVILA-15B**（VILA-1.5 同族） | 15B 级 | 2.2 引入，**2.4.1 移除** | 2.x notes |
| VLM（替代） | Qwen3-VL-8B / 30B-A3B-Instruct | — | openai-compat 模式可换 | 2.x notes / 3.3 文档 |
| 音频 VLM | Nemotron 3 Nano Omni | — | base profile 的 audio-in-video | 3.2 notes |
| 视频 embedding | **Cosmos-Embed1-448p / 336p / 224p**（+ `-anomaly-detection` 变体） | 448p 为默认，检索工作流默认 anomaly 变体 | chunk 内 8 帧 → 1 向量 | RT-Embedding |
| 目标 embedding | **SigLIP2**（3.1 起 RADIO-CLIP 亦可） | — | 目标 crop → 向量，以图搜图 | 模型总览 |
| 检测 | RT-DETR（2D）、Grounding DINO / Mask-Grounding-DINO（开放词表）、Sparse4D / MV3DT（3D 多机位） | TAO 可微调 | 早期版本用 PeopleNet/TrafficCamNet 一类 DeepStream 模型（**3.3 许可清单仍列 TrafficCamNet**；PeopleNet 未在清单中，**未核实**） | RT-CV / 许可页 |
| 摘要 LLM | **Nemotron-3.5-Lightning-30B-A3B**（3.3 默认）；Nemotron-Nano-9B-v2；历史 Llama 3.1 8B/70B | MoE 30B/A3B | 3.3 起替换掉 `gpt-oss-20b` | release notes |

### 4.3 RAG / 检索组件

- **CA-RAG**（Caption-Augmented RAG）：不是向量库，而是"把逐 chunk caption/event 聚合成 summary"的那层函数管线，
  内部走 ES / Milvus / ArangoDB / Neo4j 四种后端（`LVS_DATABASE_BACKEND`）。
- **Graph-RAG**：1.x 就在（Milvus + 图库）；2.2 起"边摄取边建图"；3.3 仍支持 `graph_db`(Neo4j) / `graph_db_arango`。
- **NeMo Retriever**：**在 3.3 文档里没有出现**；当前检索栈是 Cosmos-Embed1 + SigLIP2 + Elasticsearch。
  2.x 时代"embedding + reranker 各自一个 NIM"是确定的（[2025-05 博客](https://developer.nvidia.com/blog/advance-video-analytics-ai-agents-using-the-nvidia-ai-blueprint-for-video-search-and-summarization/)），
  但是否就是 NeMo Retriever 系列模型 ID —— **未核实**。
- **NeMo Agent Toolkit**：只在 UI 仓库里留了名字——`services/ui/apps/**nemo-agent-toolkit-ui**`（[README](https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization)）。
  Agent 本体（`services/agent/src/vss_agents/`）+ MCP 是 VSS 自己的；"VSS 用 NeMo Agent Toolkit 编排"——**未核实**。

---

## 5. 长视频的时间机制（Q3）

**结论：按时间等分 chunk + chunk 内均匀抽帧 + 文本层分层聚合；没有场景切分/关键帧选择，也没有跨 chunk 的时序模型。**

| 机制 | 具体做法 | 粒度 |
|---|---|---|
| 切块 | `chunk_duration`（示例 10–15s；建议 30–60s）+ `chunk_overlap_duration`（防事件跨边界） | N 秒 |
| 抽帧 | chunk 内**均匀采样** `num_frames_per_chunk` 帧；embedding 固定 8 帧；RT-VLM 默认值 30（帧数或 fps，取决于 `VLM_USE_FPS_FOR_CHUNKING`） | N 帧/chunk |
| 事件 | 每 chunk 输出事件数组，`start/end` 秒级；跨 chunk 同类型事件用竖线拼接或 LLM 合并 | 秒（模型自报） |
| 分层摘要 | 逐 chunk 事件 → 每批 ≤50 条 `structured_events` → 一条 `aggregated_summary`；单流另有 `summary_duration` 控制"每 N 分钟出一段摘要" | chunk → batch → 视频 |
| Token 级"看哪儿" | **EVS**（固定比例剪枝）+ **Adaptive EVS**（逐 patch 与上一帧比余弦不相似度，阈值默认 0.4，越大剪越狠；按 token 预算打包多个 clip 再生成） | patch/frame |
| 事件感知批处理 | 变化保留率 >≈70% 的 clip 当"事件"批处理，<≈30% 的直接丢弃/冲刷 | clip |
| 时序去重 | embedding 滑动窗口（如 60 向量）只留新内容 | chunk |
| 告警触发 | 真·事件驱动：CV/行为分析出 incident 才去取 clip 复核 | clip（常 2s 级） |

**可核实的时长/成本**（[摘要性能页](https://docs.nvidia.com/vss/3.3.0/appendix/performance/agent-workflows/video-summarization-performance)，
配置：chunk 10s / 20 帧 / 9k vision tokens / 输出 ≤100 tokens）：

| 硬件（2 卡：VLM+LLM） | 模型 | EVS++ | 1 min | 60 min | 720 min |
|---|---|---|---|---|---|
| H100 | Cosmos3 Nano | off | 4.99 s | **155 s** | 1702 s |
| H100 | Cosmos3 Nano | on | 4.06 s | **87.8 s** | 985 s |
| H100 | Cosmos3 Super | on | 6.00 s | 147 s | 1589 s |
| L40S | Cosmos3 Nano | off | 10.5 s | 547 s | 6065 s |
| B200 | Cosmos3 Nano | on | 3.23 s | 76.0 s | 743 s |

**搜索粒度**：chunk 级 clip 窗口（不是整段视频、也不是单帧）。检索库入库基准 **5s/chunk**；
返回 `start_time/end_time`（ISO 8601）；同一 `sensor_id+object_id` 的相邻结果会自动合并成更长的 clip，
<1s 的片段会被补到 1s（[Search 文档](https://docs.nvidia.com/vss/3.3.0/vision-agent/agent-workflows/search)）。

**入库不是免费的**：140 分钟视频 → 1684 个 chunk → H100 上 **8458 s**（≈2.35 小时，"长视频入库耗时约等于播放时长"）；
60 分钟 → 720 chunk → 3625 s（[搜索性能页](https://docs.nvidia.com/vss/3.3.0/appendix/performance/agent-workflows/search-performance)）。

---

## 6. 部署与成本约束（Q4）

### 6.1 硬件

- **官方验证 GPU**：H100、GB300、RTX PRO 6000 Blackwell、L40S、DGX Spark、**IGX Thor / AGX Thor**、
  RTX PRO 4500 Blackwell（**仅** alerts profile，且必须远端 LLM）。
  驱动/JetPack 前置里出现了 **Jetson AGX Orin / Orin NX（JetPack 7.2.2）**，但 profile 支持表并未列这两块板
  → Orin 是否真被支持 **未核实**（[Prerequisites](https://docs.nvidia.com/vss/3.3.0/getting-started/prerequisites)）。
- **整机**：18 核 x86、**128 GB RAM**、1 TB SSD、1 Gbps 网卡；驱动 580.x / 595.x（分平台）；
  Docker Engine 必须 < 29.5.0（否则拉不动 NGC 镜像）。
- **卡数**（H100 / L40S 为例）：

| Profile | H100 共享单卡 | H100 独占 | L40S |
|---|---|---|---|
| base（Q&A+报告） | 1 | 2 | 2 |
| lvs（长视频摘要） | 1 | 2 | 2 |
| alerts（含 VLM 复核） | 2 | 3 | 3 |
| search（agentic search） | 2 | 4 | 4 |

- **边缘**：DGX Spark / AGX Thor 基本 1 卡；**LVS（摘要）在边缘平台不支持**；
  search 在 DGX Spark/AGX Thor 上"必须 LLM 与 VLM 都放远端"；IGX Thor 不支持 search。
- **消费级 GeForce / 单卡 24GB**：文档未列 → 视为**未验证**（**未核实**）。显存绝对值文档没给，
  只能从"Cosmos3 Super 放不进 L40S(48GB)"和 NVFP4/FP8 精度反推 → 具体 VRAM 数字 **未核实**。
- **吞吐（单卡 H100，实测表）**：
  - RT-CV：**8 路 1080p30** 不掉帧（默认设置）；
  - RT-VLM：alerting(OSL=1) **51 路**、captioning(OSL=100) **33 路**；
  - agentic search：**33 路**并发流，0.079 s 入库时延、**2.24 s 检索时延**；RTX PRO 6000 为 51 路 / 1.87 s；
  - alert verification：H100 **147 路**、复核时延 **1.01 s**（平均每路每分钟 1 个告警）；DGX Spark/AGX Thor **14 路**。
  > 注意：[2026-05 博客](https://developer.nvidia.com/blog/transform-video-into-instantly-searchable-actionable-intelligence-with-ai-agents-and-skills/)
  > 的 **AI 生成摘要**把 33 写成 330、0.079 写成 0.79，正文表格才是对的。引用时用表格。

### 6.2 许可与"是否开源"

| 对象 | 许可 |
|---|---|
| 部署文件 / 脚本（repo） | **Apache 2.0** |
| **蓝图微服务容器** | **NVIDIA Software and Model Evaluation License**（评估许可，不是开源） |
| 模型权重 | NVIDIA Open Model License（Cosmos/RT-DETR/Grounding DINO 等） |
| NIM 容器 | NVIDIA Software License Agreement |
| Elasticsearch | Elastic License |

- README 明说："**NVIDIA AI Enterprise developer licence required to local host NVIDIA NIM**"。
- **源码可见**：3.2.0 起"source code released for all microservices and agent workflows"，
  repo 里有 `services/agent`、`services/analytics`、`deploy/docker`、`skills/`。
- 所以准确表述是：**source-available 的参考架构（blueprint），不是可自由商用的开源产品**。
  「完全开源」和「只是 PPT 参考架构」都不对——代码给你，许可卡你。

### 6.3 成本直觉（算术，不是报价）

- 摘要：H100×2 跑 155 s / 视频小时 → **≈0.086 GPU·h / 视频小时**；开 EVS++（87.8 s）约 **0.049 GPU·h / 视频小时**。
  若按 $2–3/GPU·h 粗算：不开 EVS ≈ **$0.17–0.26 / 视频小时**，开 EVS ≈ **$0.10–0.15 / 视频小时**
  （云价是外部假设，**未核实**；NVIDIA 没给价格）。
- 检索入库：**≈1 GPU·h / 视频小时**（H100，60 min→3625 s），比摘要贵一个量级——这是"可搜索"的真实代价。
- 实时告警复核：单卡 H100 147 路 × 1 告警/分钟 ≈ **2.4 次 VLM 复核/秒**。

---

## 7. 已知限制（Q5）

### 7.1 NVIDIA 文档自己写的

| 限制 | 原文要点 | 来源 |
|---|---|---|
| 安全 | 组件间**多数链路无 TLS**、Agent/MCP **无鉴权**、**无限流**；必须部署在可信隔离网络 | [Known Limitations](https://docs.nvidia.com/vss/3.3.0/appendix/known-limitations) |
| 静默空结果 | CA-RAG 解析不了 RT-VLM 输出时，**事件为空但接口返回成功** | 3.3 release notes（Known Issues） |
| 字段缺失 | VLM 可能给出缺 `type`/`description` 或空字符串的事件；chunk span 被 mask 时该段零事件 | Video Summarization 故障排查 |
| 量化掉点 | "hallucinations may occur with `modelopt-fp8` / `modelopt-nvfp4` variants"（Cosmos3 Nano） | RT-VLM 文档 |
| 告警复核 | 默认**5 s 超时**，远端 VLM 常常不够；clip 太短（2 s 级）会拉低 VLM 准确率；verdict 只认 `A/B`、`Yes/No`，语义正确的 `rejected` 也可能被判 `verification-failed` | Alert 文档 / 排障 |
| 积压 | CV 出告警比 VLM 复核快 → backlog；单卡上 VLM 抢 GPU 会**拉低 CV 的 FPS** | Alert Verification 文档 |
| 并发 | Video Summarization **一次只处理一个**视频/流，第二个请求直接 503 | Video Summarization 文档 |
| 边缘内存 | DGX Spark / Thor 上并发摘要可能 OOM → RT-VLM 被杀 → 503 | 3.3 release notes |
| 输入协议 | 只保证 RTSP / 文件；HLS、RTMP 需要自己插 GStreamer element 或加网关 | RT-CV 文档 |
| 检索保留期 | Search 向量默认最小索引龄 **48 h**，之后按 ILM 过期 | Search 文档 |

### 7.2 结构性限制（我的判断，基于上述机制）

1. **时间精度被 chunk 锁死**：事件 `start/end` 是 VLM 在 chunk 内"估"的秒数，没有检测器/跟踪器对齐，
   秒级以下定位不可靠；官方没有给时间误差指标（**未核实**）。
2. **没有跨 chunk 时序推理**：每个 chunk 独立看，事件之间的因果/先后靠 LLM 在文本层拼，不是模型在看连续视频。
3. **长视频靠"文本压缩"续命**：12 小时能跑（720 min 有基准），但信息损失发生在每一次 chunk→batch→summary 的聚合里。
4. **成本结构与"实时"矛盾**：真心要"实时看所有流"就得每路都跑 VLM（51 路/卡），否则只能 CV 触发 + 抽样复核。
5. **没有合规/证据链层**：文档里没有 chain-of-custody、证据哈希、审计裁决、法规推理这类能力；
   只有一个"trusted isolated network"的部署建议。**"没有监管推理层"这一条是文档缺位观察，非官方声明。**
6. **生态锁定**：NVIDIA GPU + 驱动 580/595 + NGC 镜像 + NIM 许可 + Docker <29.5；没有 CPU/AMD 路径。
7. **第三方独立评测**：我用中英文检索没有找到可信的独立复现/评测（只有厂商博客与转载）——**未核实**，
   所以本报告不引用任何"实测准确率"数字。

---

## 8. 和「朴素抽帧 + VLM」到底差在哪

先承认相同点：**核心确实是"每 N 秒抽若干帧问 VLM"**，NVIDIA 文档自己就是这么描述的
（"chunk_duration 分段，chunk 内抽 N 帧送 VLM"）。差别不在模型，在**工程契约**：

1. **解码/批处理在 GPU 管线里，不在 Python 循环里**
   NVDEC 硬解 + nvstreammux 批处理 + nvinfer TensorRT，才有"单卡 51 路 VLM / 8 路 1080p30 CV"这种密度。
   朴素方案调 API，一路一个请求，密度差一到两个数量级。
2. **主键是时间码，不是文本**
   每个 chunk 带 `chunkIdx / start_pts / end_pts / NTP`，事件带秒级 `start/end`，检索返回 ISO 时间窗。
   朴素方案的 VLM 输出通常无法可靠回指视频时刻。
3. **两套独立向量空间 + 融合 + 复核**
   视频级（Cosmos-Embed1，chunk 向量）与目标级（SigLIP2，crop 向量）分开建索引，
   查询先 LLM 分解成 embed/attribute/fusion/object，再 RRF 融合，最后 **VLM critic 逐条复核**。
   文档给的分解：单查询检索 E2E 2.5 s 里 **VLM 推理占 65%**——它把算力花在"确认"而不是"召回"上。
   朴素方案是一次 CLIP top-k，没有复核环节。
4. **省算力省在 token 层，不在帧层**
   EVS 按固定比例剪枝；Adaptive EVS 逐 patch 比"与上一帧的余弦不相似度"，只把变化的 patch 送进 LLM，
   再按 token 预算把多个 clip 打包生成。官方数据：60 分钟摘要**时间减半、视觉输入 token 少 80%**，
   告警上下文化时延 −17%，并发流 +46%。
   朴素方案降本只能"少抽帧"，直接丢事件；这里丢的是**没变化的像素**。
5. **事件驱动的第二条路径**
   CV/行为分析出 incident 才取 clip 复核，prompt 按告警类型配置，还能二次"enrichment"调用补描述，
   裁决落 `confirmed/rejected/unverified` + reasoning trace。朴素方案没有"告警"这个概念，只有问答。
6. **事件 schema + 明确的合并策略**
   固定字段 `type/start/end/description`，跨 chunk 默认 `|` 拼接（保原文），需要可读性再花一次 LLM 合并。
   这是"可审计的聚合"，不是让模型自由写摘要。
7. **解耦的消息总线**
   caption / embedding / 事件 / 摘要各自成 Kafka topic，Logstash 入 ES，Kibana 可查，可重放、可多消费者。
   朴素方案是一条脚本，失败即丢。
8. **运维面**
   docker-compose profile 按工作流拆（base/alerts/lvs/search）、Helm、边缘设备、`vss` CLI、
   Agent Skills（Claude Code / Codex / OpenClaw 直接驱动部署与检索）。朴素方案没有这一层。

**补充一条最容易忽略的差异：VLM 看到的往往不是原帧。**
2.3 起的 CV 管线会先把**跨 chunk 的检测/跟踪元数据融合成"像一段连续视频"的元数据**，
再把框/掩码/跟踪 ID **叠加到采样帧上**送 VLM，即 Set-of-Mark prompting——
VLM 是对着"带标注的帧"回答，而不是裸帧（[2025-05 博客](https://developer.nvidia.com/blog/advance-video-analytics-ai-agents-using-the-nvidia-ai-blueprint-for-video-search-and-summarization/)）。
这也是为什么"事件按 object_id 归并"能成立。3.3 默认是否仍开 SoM —— **未核实**（现有 3.3 文档未直接描述该开关）。

**反过来说，它没有做的事**（避免过度神化）：
没有学习式关键帧选择、没有场景切分、没有跨 chunk 的视频时序模型、没有帧级 grounding、
没有合规裁决层；"理解"仍然是单 chunk 内的 VLM 语义能力，长视频的"记忆"是文本摘要而不是视频表征。

---

## 9. 未核实清单（明确标注，不猜）

1. VSS 是否在 GTC 2024/2025 主题演讲上正式发布（我只核到 2024-07-29 的博客与 2025-01 的 early access 页面）。
2. **VSS 3.0.0** 的具体发布日期（文档有版本，GitHub 无 tag）。
3. Cosmos3-Nano / Super Reasoner 的参数量（文档只给名字与精度）。
4. 具体显存（VRAM）需求数值；消费级 GeForce 是否可跑。
5. NeMo Retriever 在 VSS 2.x 中使用的确切模型 ID；NeMo Agent Toolkit 除 UI 外是否参与编排。
6. PeopleNet 在 3.x 是否仍被使用（3.3 许可清单只列 TrafficCamNet / RT-DETR / Grounding DINO / Sparse4D）。
7. 事件时间码的实测误差、长视频摘要的事实一致性/幻觉率——官方与第三方都没有可引用的量化结果。
8. 云 GPU 单价（成本换算用了假设价，未核实）。

---

## 10. 来源

1. https://docs.nvidia.com/vss/3.3.0/ — 架构总览（三层划分）
2. https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/object-detection-and-tracking — RT-CV / DeepStream / nvstreammux
3. https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/real-time-vlm — chunk/EVS/帧采样/事件 schema
4. https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/video-summarization — CA-RAG / 事件合并 / 503
5. https://docs.nvidia.com/vss/3.3.0/system-components/vision-microservices/video-embedding-generation — Cosmos-Embed1 / 8 帧 / GOP 优化
6. https://docs.nvidia.com/vss/3.3.0/vision-agent/agent-workflows/search — 四路检索 / RRF / 时序去重
7. https://docs.nvidia.com/vss/3.3.0/vision-agent/agent-workflows/video-summarization — 分段→VLM→合成
8. https://docs.nvidia.com/vss/3.3.0/system-components/analytics-microservices/alerts-microservice — verdict / prompt / reasoning
9. https://docs.nvidia.com/vss/3.3.0/getting-started/prerequisites — GPU 清单 / 128GB RAM / 卡数表
10. https://docs.nvidia.com/vss/3.3.0/appendix/license-information — 许可矩阵
11. https://docs.nvidia.com/vss/3.3.0/appendix/known-limitations — 安全限制
12. https://docs.nvidia.com/vss/3.3.0/appendix/performance/agent-workflows/video-summarization-performance — 时长/延迟表
13. https://docs.nvidia.com/vss/3.3.0/appendix/performance/agent-workflows/search-performance — 检索 QPS / 入库延迟
14. https://docs.nvidia.com/vss/3.3.0/appendix/performance/microservices/rt-vlm-performance — 51/33 路
15. https://docs.nvidia.com/vss/3.3.0/release-notes 与 /release-notes/vss-2-x-release-notes — 版本特性
16. https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization — README / 仓库结构
17. https://api.github.com/repos/NVIDIA-AI-Blueprints/video-search-and-summarization/releases — 发布日期
18. https://developer.nvidia.com/blog/build-a-video-search-and-summarization-agent-with-nvidia-ai-blueprint/ — 2025-01（1.x 架构）
19. https://developer.nvidia.com/blog/advance-video-analytics-ai-agents-using-the-nvidia-ai-blueprint-for-video-search-and-summarization/ — 2025-05（2.3 GA）
20. https://developer.nvidia.com/blog/transform-video-into-instantly-searchable-actionable-intelligence-with-ai-agents-and-skills/ — 2026-05（VSS 3）
21. https://developer.nvidia.com/blog/lower-the-cost-of-building-and-running-visual-ai-agents-with-nvidia-vss-blueprint-3-3/ — 2026-09（Adaptive EVS 降本）
22. https://arxiv.org/abs/2503.15558 — Cosmos-Reason1 7B/56B
23. https://docs.nvidia.com/metropolis/deepstream/dev-guide/text/DS_plugin_gst-nvvideo4linux2.html — NVDEC
24. https://build.nvidia.com/nvidia/video-search-and-summarization — 产品入口
