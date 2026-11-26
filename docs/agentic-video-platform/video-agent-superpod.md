# Video Agent Superpod：并行视频/大图分析的可行形态

> 设计分析（2026-10-28），**未实现**。配套需求规格：[`specs/016-video-agent-superpod/spec.md`](../../specs/016-video-agent-superpod/spec.md)。
> 端到端设计：[`video-agent-superpod-design.md`](./video-agent-superpod-design.md) ·
> 交互架构图：[`video-agent-superpod-architecture.html`](./video-agent-superpod-architecture.html)。
> 结论先行：Superpod 的正确定义是**“很多 worker、少数 agent、层级漏斗”**，不是“每帧一个 agent”。
> 文献支持并行化片段/区域，不支持对每一帧做通用 VLM 调用；后者通常更慢、更贵、且丢失时序。

## 0. 一页结论

1. **Superpod 不是模型，也不是 agent 数量**。它是一个可水平扩展的分析执行面：
   控制面（调度/配额/模型路由/预算）+ 感知面（L0、检测、跟踪、测量、切片/抽帧，确定性并行）
   + Agent 面（协调器、片段 agent、帧级验证器、聚合/复核）。
2. **并行单位是片段/区域，不是帧**。已发表系统全部按 clip、segment、shot、层级节点或网格 tile
   fan-out；没有一篇论文主张 per-frame general agent。VideoAgent 平均每题只用约 8 帧；
   VideoSeek 比稠密解析少 93% 的帧；Video-MME 长视频只用 0.5–1 fps。
3. **“25fps × 25 个 VLM”在 60 秒视频上 = 1,500 次调用、约 4.8 万–21.6 万视觉 token**
   （按 32–144 token/帧），且每次调用看不到帧间运动。它把“并行”变成了“更贵的独立看图”。
   正确的帧级用法只有一种：**在高价值 1–3 秒窗口内，用帧级 worker 回答专门的子问题**
   （信号灯颜色、手部动作、OCR、遮挡边界），而不是让 25 个 agent 各自描述整帧。
4. **速度来自四件事**：粗筛掉大部分画面（L0/小模型）、并行片段、模型服务批处理（continuous
   batching）、以及早停/缓存/straggler 控制。只增加 agent 数量，不会超过模型服务的吞吐上限。
5. **质量来自证据汇聚**：统一时间码、实体编号、测量、覆盖、冲突保留；不是“多个模型投票”。
   同一模型的多 worker 一致性不等于正确性，相关误差会一起错。
6. **卫星大图同理**：全局 overview → 20% 重叠切片 → 批量检测 → 只对候选 tile 调 VLM →
   地理坐标合并。 “上千 agent”实际是“上千 tile worker + 少量 VLM + 一个协调器”，
   不是每块图一个 LLM。
7. **当前平台离 Superpod 有真实差距**：`task_concurrency=1`、`tenant_concurrency=2`、
   `agent_concurrency=2`，引擎按任务子进程运行，没有 GPU 批处理服务。Superpod 需要新的
   执行面/worker 池，而不是调大一个环境变量。

## 1. “Video Agent Superpod”到底指什么

### 1.1 定义

> **Video Agent Superpod**：面向视频与大幅影像的**并行分析织体**。它把一次分析拆成有依赖关系的
> 任务图，把任务分发给一组专用 worker（确定性感知、帧批 VLM、片段 VLM、测量、验证），
> 由一个协调 Agent 维护共享证据黑板、控制下一轮、合并结论，并在预算/时限内给出带覆盖声明的结果。

三个平面：

| 平面 | 组成 | 职责 | 并行方式 |
|---|---|---|---|
| 控制面 | 调度器、准入控制、租户配额、模型路由、预算、重试、straggler 控制 | 决定“谁在什么时候跑什么” | 任务级 |
| 感知面 | L0 免费信号、检测、跟踪、测量、切片、抽帧、批推理 | 产出确定性事实与候选 | 片段/tile 级，批处理 |
| Agent 面 | 协调器、片段 agent、帧级验证器、聚合器、复核器 | 决定“看哪里、够不够、怎么合并” | 少量 agent，按需 |
| 证据面 | 共享黑板、证据图、覆盖账本、成本账本 | 保证结论可追溯、不越界 | 读写串行化/分区 |

### 1.2 它不是什么

- **不是“每帧一个聊天 agent”**。那会把时序推理拆成 25 份互不相干的单帧描述。
- **不是“模型越大越好”**。Superpod 的价值在调度与证据，不在换更大的 VLM。
- **不是“无限并发”**。模型服务、API 限流、GPU 显存、租户配额都是硬上限。
- **不是“多 agent 投票”**。同模型多 worker 的相关误差会一起错；需要测量、独立证据与冲突保留。
- **不是“通用工作流引擎”**。它只做视频/影像分析的分解、调度与证据合并。

### 1.3 三种可能的落点

| 形态 | 含义 | 是否建议 |
|---|---|---|
| 部署形态 | 一个可水平扩展的 GPU/CPU worker 池，多个租户共享 | 长期目标；需要调度与配额 |
| 分析模式 | 单次任务内部把视频切成片段并行分析 | **先做这个**；单机多 worker 即可验证 |
| 产品能力 | 对外宣称“Superpod 加速/大规模影像搜索” | 最后做；必须先有基线与评测 |

建议顺序：**分析模式 → 部署形态 → 产品能力**。先把单视频的并行分解与证据合并跑通，再谈集群。

## 2. 文献核对：哪些结论有证据

> 证据强度：**PR** = 同行评审；**arXiv** = 预印本；**PR-2026** = 新近同行评审、尚未独立复现。
> 具体数字来自论文摘要/正文；未逐表复核的已标注。

### 2.1 长视频 agent 与层级分解

| 工作 | 核心做法 | 对我们的意义 | 证据 |
|---|---|---|---|
| **VideoAgent**（Fan et al., ECCV 2024, arXiv:2403.11481） | 结构化时间/对象记忆 + 工具查询；零样本 | “协调器 + 共享记忆”的直系祖先；不是多 agent 蜂群 | PR |
| **VideoAgent**（Wang et al., ECCV 2024, arXiv:2403.10517） | 单个 LLM agent 迭代选关键帧，VLM 作为工具 | 平均每题只用 **8.4 帧**（EgoSchema）/ **8.2 帧**（NExT-QA）；少而准 > 多而杂 | PR |
| **VideoTree**（Wang et al., CVPR 2025, arXiv:2405.19209） | 查询自适应层级树，粗到细关键帧 | 层级分解的直接先例；训练-free | PR |
| **Deep Video Discovery**（Zhang et al., NeurIPS 2025, arXiv:2505.18079） | 多粒度视频数据库 + 搜索工具，agent 自选粒度 | **一个 agent、按需粒度**，不是固定多 agent；LVBench 74.2% | PR |
| **MR. Video**（Pang & Wang, arXiv:2504.16082, 2025） | Map：短片段独立密集感知；Reduce：联合聚合 | **最接近“片段并行 + 汇聚”的公开证据**；LVBench 提升 >10% | arXiv |
| **VideoAtlas**（Eltahir et al., arXiv:2603.17948, 2026） | Master–Worker 并行探索层级网格，递归缩放 | 与 Superpod 最像的架构；访问深度随视频长度对数增长；30–60% 多模态缓存命中 | arXiv |
| **MACF**（Chen et al., arXiv:2605.00444, 2026） | 局部预算 agent 编码片段为紧凑 token，中央协调器推理 | “片段 agent + 协调器”的 latent 通信版本；同预算下优于多 agent 系统 | arXiv |
| **A4VL**（Xu et al., CVPR 2026, arXiv:2603.14052） | 多 agent 团队，每个 agent 采样少量帧并对齐视频块；逐轮剪枝 | 事件驱动分块 + 少量帧/agent；不是逐帧 | PR-2026 |
| **LVAgent**（Chen et al., ICCV 2025, arXiv:2503.10200） | 模型库选队 + 多轮协作/反思 | 多 agent 团队可提升，但轮次与成本是代价；LongVideoBench +13.3 | PR |
| **VideoTapestry**（Liu et al., arXiv:2610.06672, 2026） | 每个层级一个专门 agent，共享层级记忆 | “每层级一个 agent”而非“每帧一个 agent” | arXiv |
| **Chain of Agents**（Zhang et al., NeurIPS 2024, arXiv:2406.02818） | 每个 worker 读一个 chunk，顺序传递，manager 汇总 | **文本、且严格串行**；不能当并行证据 | PR |
| **LLM×MapReduce**（Zhou et al., arXiv:2410.09342, 2024） | split → 逐块读 → 聚合；带冲突校准 | 文本 map-reduce 的参考；不是视频 | arXiv |
| **Mixture-of-Agents**（Wang et al., ICLR 2025, arXiv:2406.04692） | 分层 proposer + aggregator | 分层集成可提升质量，但首 token 延迟高；6×3 层成本 | PR |

### 2.2 长视频基准：瓶颈是帧预算，不是“推理不够”

| 基准 | 规模 | 关键发现 | 证据 |
|---|---|---|---|
| **Video-MME**（Fu et al., CVPR 2025） | 900 视频 / 254h / 2,700 QA | 长视频分数显著下降；作者归因于帧采样稀疏；固定预算常只有 8–384 帧 | PR |
| **LVBench**（Wang et al., arXiv:2406.08035） | 103 视频 / 117h / 1,549 QA | 人类 94.4%，Gemini-2.5-Pro 67.4%，GPT-4o 48.9%，Qwen2.5-VL-72B 44.0% | arXiv（venue 未核实） |
| **MLVU**（Zhou et al., CVPR 2025） | 1,730 视频 / 3,102 QA | 所有模型随时长下降；Video-LLaMA-2 在 3 分钟退化、10 分钟接近随机 | PR |
| **LongVideoBench**（Wu et al., NeurIPS 2024） | 3,763 视频 / 6,678 MCQ | 性能主要随“处理更多帧”提升 | PR |

**含义**：长视频不是“模型不会想”，而是“没看到”。Superpod 的第一价值是**在预算内看到更多相关画面**，
不是让更多 agent 对同一批稀疏帧发表意见。

### 2.3 “一帧一 agent”有没有依据

**没有。** 研究检索结果：

- arXiv 标题/摘要精确检索 `"one agent per frame"`、`"agent per frame"`、`"per-frame agents"`：0 条。
- `"per-frame" agent video` 的 17 条结果全部是逐帧标注/特征/标签，没有逐帧 agent。
- CVPR 2026 Open Access 标题扫描 `"Frame-level Agent"` / `"Agent per Frame"`：0 条。
- 实际粒度分布：少量帧/agent（VideoAgent ~8 帧、A4VL 少量帧）→ 时间窗（ParaVT）→
  片段/块（MR. Video、Deep Video Discovery、LVAgent、MACF）→ 镜头/层级（VideoTree、VideoTapestry、VideoAtlas）。

**结论**：per-frame 或 per-second 的通用 agent 是**没有文献支撑的更细粒度**。可以做，但必须自己出消融，
证明它比“片段并行 + 多帧 VLM”更好；不能把它当默认架构。

### 2.4 多帧一次调用 vs 多帧多次调用

文献没有干净的“同 token 预算下 1 次 k 帧 vs k 次 1 帧”A/B。可用的间接证据：

- **LongVA**（Zhang et al., arXiv:2406.16852）：单次调用增加帧数，Video-MME 从 8 帧 47.9 升到
  64 帧 52.4、128 帧 52.6，之后不再升；144 token/帧。
- **Qwen2.5-VL**（Bai et al., arXiv:2502.13923）：动态 FPS + 绝对时间 ID；评测上限 768 帧 /
  24,576 video tokens（约 32 token/帧）。
- **IG-VLM**（Kim et al., arXiv:2403.18406）：把多帧拼成一张图，单次调用在 9/10 个零样本
  VideoQA 基准上超过既有方法（预印本，无逐帧调用消融）。
- **Vinoground**（Zhang et al., arXiv:2410.02763）：即使帧在同一上下文里，模型的时序绑定仍很弱
  （最好约 50%，人类约 90%）。说明“把帧塞进一次调用”也不自动获得时序推理，必须设计时间结构。
- **VideoAgent**：平均 8 帧/题；**VideoSeek**（Lin et al., arXiv:2603.20185）：主动 seek，
  比 GPT-5 基线少 93% 的帧，LVBench +10.2。

**含义**：默认用**多帧批调用**（8–16 帧/次）保留时序；帧级独立调用只在专门子问题上用。

### 2.5 服务吞吐：批处理比“多开 agent”更有效

| 工作 | 结论 | 证据 |
|---|---|---|
| **Orca**（Yu et al., OSDI 2022） | iteration-level scheduling / continuous batching；同延迟下 36.9× 吞吐 | PR |
| **vLLM / PagedAttention**（Kwon et al., SOSP 2023） | KV cache 分页；同延迟 2–4× 吞吐 | PR |
| **Sarathi-Serve**（Agrawal et al., OSDI 2024） | chunked prefill；2.6–5.6× 服务容量 | PR |
| **DistServe**（Zhong et al., OSDI 2024） | prefill/decode 分离；7.4× 更多请求或 12.6× 更紧 SLO | PR |
| **Llumnix**（Sun et al., OSDI 2024） | 动态重调度；尾延迟数量级下降、成本降 36% | PR |
| **The Tail at Scale**（Dean & Barroso, CACM 2013） | hedged/tied requests、微分区、选择性复制 | PR |
| **MapReduce**（Dean & Ghemawat, OSDI 2004）/ **LATE**（Zaharia et al., OSDI 2008） | backup tasks / speculative execution for stragglers | PR |
| **Dolly**（Ananthanarayanan et al., NSDI 2013） | 生产 straggler 平均慢 8×，任务时长 +47%；clone 小任务 5% 额外资源换 34–46% 加速 | PR |

**含义**：如果瓶颈在模型服务，先做批处理/副本/调度；只增加 agent 数量会把请求堆在同一个队列里。
“Superpod”的控制面必须知道服务的并发上限，而不是假设无限并行。

### 2.6 卫星/大图：切片是标准做法，但不是每块一个 LLM

| 工作 | 结论 | 证据 |
|---|---|---|
| **SAHI**（Akyon et al., ICIP 2022） | 重叠切片 + 可选全图推理 + NMS 合并；FCOS/VFNet/TOOD 分别 +6.8/+5.1/+5.3 AP；切片微调再 +12.7/+13.4/+14.5 AP | PR |
| **QASHI**（Tang et al., Remote Sensing 2026） | 全图 + 4 个重叠 tile + 最多 3 次 ROI 重推理；比 SAHI +2.84 AP、延迟 -14.4%；比全图 +5.74 AP、延迟 4.52× | PR-2026 |
| **Local NMS**（Felten et al., ISPRS Annals 2026） | tile 级异步 NMS 与推理重叠；DOTA-v2.0 端到端最多 -60.77% | PR-2026 |
| **DOTA**（Xia et al., CVPR 2018） | 4,000×4,000 大图、15 类、18.8 万实例；大图小目标基准 | PR |
| **WiCoNet**（Ding et al., IEEE TGRS 2022） | 裁剪会丢失长程上下文；需要全局上下文分支 | PR |
| **WBF**（Solovyev et al., Image and Vision Computing 2021） | 跨 tile 重复框的加权融合 | PR |
| **GeoChat**（Kuckreja et al., CVPR 2024） | 遥感 VLM 的区域对话/接地，但输出是图像坐标，不是地理坐标 | PR |
| **EarthVQA**（Wang et al., AAAI 2024） | 6,000 图 / 208,593 QA；判断、计数、关系推理 | PR |
| **TEOChat**（Irvin et al., ICLR 2025） | 时序遥感变化检测/变化 QA；优于 GPT-4o/Gemini 1.5 Pro | PR |
| **RS-Agent**（Xu et al., Science China Information Sciences 2026） | 中央控制器 + 工具库 + 知识空间；18 任务 >95% 规划准确率 | PR |
| **GeoLLM-Squad**（Lee et al., IGARSS 2025） | 编排与遥感子 agent 分离；正确率 +17% | PR |
| **Trust Before Autonomy**（Angelidis et al., arXiv:2610.18789, 2026） | 12 项 agentic RS 研究只有 1 项重复运行；任务成功可比工具调用正确率高 54pp；无校准测量 | arXiv |

**含义**：卫星大图的正确形态是**“全局 overview + 重叠 tile 批量检测 + 候选 tile VLM + 地理坐标合并”**。
“上千 agent”在这里是“上千 tile worker”，不是“上千 LLM 各自看图”。

### 2.7 多 agent 系统的失败模式

| 工作 | 结论 | 证据 |
|---|---|---|
| **Why Do Multi-Agent LLM Systems Fail?**（Cemri et al., NeurIPS 2025, arXiv:2503.13657） | 1,600+ 轨迹、7 个框架、14 种失败模式；相对单 agent 的收益常常很小 | PR |
| **MultiAgentBench**（Zhu et al., ACL 2025） | 评测完成度与协作里程碑；图结构在研究中最好；规划提升 3% | PR |
| **AutoGen**（Wu et al., COLM 2024） | 系统论文；无吞吐/延迟基准 | PR |
| **REALM-Bench**（Geng et al., KDD 2026） | 并行线程/依赖/中断的规划调度基准；框架差异显著 | PR-2026 |

**含义**：多 agent 不是免费午餐；必须把“协调开销、重复工作、冲突、失败恢复”计入评测，否则
“看起来很多 agent”只是更贵的单 agent。

## 3. 粒度决策：25fps × 25 agents 该不该做

### 3.1 成本算术

以 60 秒、25fps 为例：

| 方案 | 调用数 | 帧数 | 视觉 token（32/144 每帧） | 时序上下文 |
|---|---:|---:|---:|---|
| 每帧 1 个 VLM（25 agents） | 1,500 | 1,500 | 48K / 216K | 每次只看 1 帧，无运动 |
| 1fps + 8 帧/次 | 8 | 60 | 1.9K / 8.6K | 每次 8 帧，有短时序 |
| 3 秒窗 + 12 帧/次（20 窗） | 20 | 240 | 7.7K / 34.6K | 每窗 12 帧，覆盖 3s |
| 3 秒窗 + 25 帧/次（20 窗） | 20 | 500 | 16K / 72K | 每窗 25 帧，接近原生 |

（token 数按 Qwen2.5-VL 约 32 token/帧、LongVA 144 token/帧估算；实际随分辨率/模型变化。）

**结论**：每帧 1 个调用比“1fps + 8 帧批”多 **187×** 的调用、**25×** 的帧。除非你确实需要
每帧的独立属性，否则这是纯浪费；而且它没有帧间运动信息。

### 3.2 五个反对“每帧通用 agent”的理由

1. **时序丢失**：碰撞、开门、变灯是帧间变化；单帧描述看不到。Vinoground 显示即使多帧同上下文，
   时序绑定仍很弱，逐帧更糟。
2. **冗余**：25fps 相邻帧高度相似；L0/网格帧差/SSIM 可去掉大部分。把相似的帧分别送模型，
   是在为重复信息付费。
3. **服务瓶颈**：25 个并发请求不等于 25 倍吞吐；API 限流、GPU 显存、KV cache 会把它们排队。
   没有批处理/副本，agent 越多，尾延迟越差。
4. **合并成本**：25 条自由文本要合并成一条结论，冲突、重复、幻觉都要处理；证据质量取决于
   合并器，而不是 worker 数量。
5. **可复现性**：1,500 次非确定性调用，任何一次失败/超时都会改变结论；重放与审计成本高。

### 3.3 什么时候帧级 worker 值得

| 场景 | 用帧级 worker | 用什么 |
|---|---|---|
| 碰撞/接触瞬间（±0.5s） | 是 | 25–75 帧做测量/光流/接触，不是 75 次通用 VLM |
| 信号灯状态变化 | 是 | 每帧 ROI 颜色分类（确定性 CV），VLM 只复核争议帧 |
| 手部/安全带/打电话 | 是（专门子问题） | 对驾驶员 ROI 的帧级 VLM/分类器，问同一个问题 |
| OCR/车牌/标志 | 是（专门子问题） | 帧级 OCR，不是通用描述 |
| 普通“看看这段发生了什么” | 否 | 8–16 帧一次的多帧 VLM |
| 长视频粗扫 | 否 | L0 + 片段级低 fps 扫描 |

**规则**：帧级 worker 必须有**明确的子问题、明确的 ROI、明确的合并规则**；否则不允许 fan-out。

### 3.4 推荐粒度阶梯（漏斗）

| 层 | 输入 | 方法 | 成本 | 产出 |
|---|---|---|---|---|
| L0 | 全片 | 元数据 + 网格帧差/活动/光流 | 零 token | 活动峰、候选区间 |
| L1 | 10–30s 片段 | 1–2fps 检测/跟踪/小模型 + 低分辨率 VLM | 低 | 片段摘要、候选事件 |
| L2 | 3–5s 窗口 | 4–8fps 抽帧，8–16 帧/次 VLM | 中 | 事件描述、实体、时序 |
| L3 | 1–3s 高价值窗口 | 帧级 worker（测量/OCR/属性/验证） | 高 | 精确时刻、属性、证据 |
| L4 | 跨窗口/跨机位 | 协调器 + 证据图 | 中 | 事件链、冲突、报告 |

**不是每一层都要跑满**。简单问题在 L1/L2 结束；只有高风险/高价值才下到 L3。

## 4. 架构：三平面 + 一条漏斗

```mermaid
flowchart TB
  subgraph CP["控制面"]
    ADM["准入/配额/预算"]
    SCH["调度器 + 任务图"]
    MR["模型路由/批处理"]
    STR["straggler/重试/取消"]
  end
  subgraph PP["感知面（确定性，可批处理）"]
    L0["L0 活动/帧差/光流"]
    DET["检测/跟踪/切片"]
    MEAS["测量/几何/接触"]
    TILE["大图切片/坐标变换"]
  end
  subgraph AP["Agent 面（少量、选择性）"]
    CO["协调器"]
    SEG["片段 agent"]
    FR["帧级验证器"]
    AGG["聚合/复核"]
  end
  subgraph EV["证据面"]
    BB["共享黑板"]
    EG["证据图/覆盖/成本"]
  end
  U["用户/任务"] --> ADM --> SCH
  SCH --> L0 & DET & TILE
  L0 --> SEG
  DET --> SEG
  MEAS --> SEG
  TILE --> SEG
  SEG --> CO
  CO --> FR
  FR --> CO
  CO --> AGG
  AGG --> EG
  CO <--> BB
  SCH --> MR
  MR --> SEG & FR
  STR --> SCH
```

### 4.1 控制面

- **准入**：按租户/任务配额、模型并发上限、GPU 可用量决定接不接、排队还是降档。
- **任务图**：分解成 `Task`（scope、依赖、schema、deadline、budget）；DAG 可并行。
- **模型路由**：按任务选 fast/strong/vision/OCR/检测；记录 RoutingDecision。
- **批处理**：相同模型/提示/尺寸的调用合并批次；自托管用 continuous batching，外部 API 用并发池。
- **straggler**：hedged request、克隆慢任务、deadline 调度；重复结果去重。
- **预算**：任务级/租户级硬上限；预检估算；超限降档或停止。

### 4.2 感知面

- L0：元数据（解码帧数/时长/fps/分辨率）、网格活动、帧差、光流；零 token。
- 检测/跟踪：按片段或 tile 并行；输出 track_id、bbox、时间、置信。
- 测量：间隙、速度、TTC、PET、停留、区域包含；确定性。
- 切片：大图/高分辨率帧的 tile、overlap、坐标变换；批推理。
- 产物：帧/裁片/HUD/测量表，内容寻址缓存。

### 4.3 Agent 面

- **协调器**：读候选/证据/覆盖/预算，决定下一轮看哪里；维护任务图与停止条件。
- **片段 agent**：负责一个 10–30s 片段；输入片段帧批/感知结果；输出结构化观察。
- **帧级验证器**：只回答专门子问题；输入单帧/小窗 + ROI；输出属性/测量/证据。
- **聚合器**：合并事件链、去重、冲突保留、覆盖声明、报告。
- **复核器**：独立证据组/测量优先；高风险 claim 需要第二意见。

### 4.4 证据合并

- 统一时间码：所有 worker 用同一时基；帧时刻来自解码器，不用模型自报。
- 实体编号：跨 worker 用 track_id/锚点；不允许“一辆白车”式裸指代。
- 去重：时间重叠 + 实体重叠 + 证据相似；重复结果合并，不重复计数。
- 冲突：保留双方证据，标 `conflict`；不平均、不静默选一个。
- 覆盖：每个任务声明 scope；合并取并集、等级取最弱；否定结论需要负发现。
- 成本：每个 worker 的调用/token/帧进入账本；汇总到任务/租户。

### 4.5 协调器循环

```text
plan(question, duration, budget)
  → dispatch(coarse tasks)
  → collect(results, coverage, cost)
  → assess(sufficiency, conflicts, marginal gain)
  → if enough: merge + report
    else if budget: stop + declare gaps
    else: dispatch(focus tasks)  # 只对候选窗口
```

停止条件与 012 一致：证据充分、预算触顶、边际增益低于阈值、连续两轮无新增、用户取消。
**显式深请求不得被内部档位拒绝**；缺能力时返回具体 `capability_gap`（宪法 IX）。

## 5. 卫星/大图：同一套漏斗

### 5.1 推荐流程

1. **全局 overview**：降采样全图，保留全局上下文，抓大目标/场景。
2. **切片**：512–1024px tile，约 20% overlap；记录 tile 原点、仿射变换、CRS。
3. **批量检测**：所有 tile 走检测器（批处理）；不要每 tile 一个 LLM。
4. **候选排序**：按检测分数/任务相关性选 top-k tile。
5. **VLM/分割**：只对候选 tile 调 VLM 或分割模型；问题要具体（“有没有白色卡车”“跑道是否有裂缝”）。
6. **地理合并**：tile 坐标 → 父图坐标 → CRS；NMS/WBF/局部 NMS；跨 tile 重复目标合并。
7. **变化/时序**：多时相影像对齐后做变化检测；TEOChat/变化 QA 类任务。
8. **覆盖声明**：每个 tile 的检测状态；没有覆盖完不能说“没有目标”。

### 5.2 “上千 agent”怎么落地

- 上千个 **tile worker**（确定性检测）可以并行；这是批处理问题，不是 agent 问题。
- 只有 top-k tile 进入 VLM；每块的问题/输出 schema 固定。
- 协调器负责候选排序、冲突、地理合并、报告。
- 如果一个 tile 一个 LLM：成本 = tile 数 × 图像 token；8K 图约 50–200 tiles，
  每 tile 1–2K token，仍是 5–40 万 token/图，且大部分 tile 是空的。先用检测器过滤。

### 5.3 失败模式

| 失败 | 原因 | 缓解 |
|---|---|---|
| 接缝/切断目标 | tile 边界无重叠 | 20% overlap；边界感知合并 |
| 重复目标 | 跨 tile 重复检测 | NMS/WBF/局部 NMS；统一坐标 |
| 全局上下文丢失 | 只看 tile | 全图 overview；全局分支/降采样 |
| 坐标错误 | 图像坐标当 CRS | 仿射变换/CRS 元数据；控制点校验 |
| 幻觉 | VLM 对遥感图编造 | 接地提示、检测/分割交叉验证、拒答 |
| token 爆炸 | 每 tile 都调 VLM | 检测器过滤 + top-k + token 压缩 |
| 尾延迟 | 慢 tile/慢 worker | hedged/clone、deadline 调度、局部 NMS 异步 |

## 6. 速度与成本的正确算法

### 6.1 墙钟时间

```text
T_wall ≈ T_ingest + T_coarse/parallelism + T_focus(critical path) + T_merge + T_queue
```

- `parallelism` 受 worker 数、模型服务并发、租户配额共同限制。
- `T_merge` 是串行部分；Amdahl 定律：若合并/协调占 20%，最大加速比 5×。
- `T_queue` 在过载时主导；加 agent 只会让队列更长。
- 真正的加速来自：减少要看的帧（L0 门控）、批处理、缓存、早停，而不是无限 fan-out。

### 6.2 成本

```text
Cost ≈ Σ(frames_i × tokens_per_frame_i × price) + detection/compute + merge/agent overhead
```

并行不降低总 token；只有**少看**（候选筛选）和**批处理**（服务效率）能降成本。
“更快”和“更便宜”同时成立的条件是：**粗筛砍掉大部分帧**，而不是把全部帧并行看一遍。

### 6.3 一个可核对的例子

1 小时 25fps 视频 = 90,000 帧：

| 方案 | VLM 调用 | 帧数 | token（32/帧） | 备注 |
|---|---:|---:|---:|---|
| 每帧 1 次 | 90,000 | 90,000 | 2.88M | 不现实；无时序 |
| 1fps + 8 帧/次 | 450 | 3,600 | 115K | 粗扫可行 |
| 1fps 选 10% 候选 + 3s 窗 12 帧 | ~45 + 120 | ~1,800 | ~58K | 粗到细 |
| 3s 窗全片 12 帧/次 | 1,200 | 14,400 | 461K | 细看全片，仍比每帧少 75× |

**结论**：Superpod 的默认策略应是“1fps 粗扫 → 候选窗 8–16 帧细看”，而不是“每帧一个 agent”。
在 25fps 下，帧级只用于测量/验证，不用于通用描述。

## 7. 质量保证与评测

### 7.1 质量风险

- **时序丢失**：片段/帧 worker 各自看局部，协调器必须重建顺序；用统一时间码 + 事件链。
- **重复/漏检**：overlap + 去重 + 覆盖账本；跨 worker 实体对齐。
- **相关错误**：同一模型的多 worker 会一起错；用测量、独立证据、不同模型/提示做复核。
- **合并幻觉**：聚合器不能补充 worker 没看到的细节；只能引用证据。
- **覆盖误报**：没看过的片段不能写成“没有”；负发现需要记录。
- **服务过载**：尾延迟/超时会把“没看到”伪装成“没有”；失败必须显式。

### 7.2 评测矩阵

| 维度 | 基线 | 对照 |
|---|---|---|
| 粒度 | 单 agent 1fps/12 帧 | 30s/10s/3s/1s/帧级 |
| 并行 | 串行片段 | 2/4/8/16/32 workers |
| 批处理 | 逐次调用 | 批处理/continuous batching |
| 协调 | 无协调器 | 有协调器 + 证据合并 |
| 卫星 | 全图一次检测 | tile + overlap + 全局 pass |
| 失败 | 无故障 | 慢 worker/超时/限流 |

指标：候选 Recall@k、时序误差、答案可接受率、引用可解析率、覆盖诚实率、重复/冲突率、
p50/p95 延迟、首证据时间、成本/分钟、worker 利用率、straggler 影响、GPU 利用率。
**必须在同预算下比较**；不能拿“无限并行”对比“单次 12 帧”。

### 7.3 关键消融

1. 粒度：per-clip vs per-3s vs per-second vs per-frame。
2. worker 数：1/4/8/16/32；看加速比是否饱和。
3. 批处理：开/关；看服务吞吐与尾延迟。
4. 协调器：开/关；看合并质量与成本。
5. 全局 pass：卫星图有无 overview；看大目标/上下文。
6. overlap：0/10/20/30%；看接缝/重复。
7. 帧级验证器：只在候选窗开 vs 全片开；看质量/成本。

## 8. 与现有平台的关系

### 8.1 现状

- `TaskRunner` 使用 `ThreadPoolExecutor`；`task_concurrency=1`、`tenant_concurrency=2`、
  `agent_concurrency=2`；引擎按任务子进程运行。
- 已有任务租约/心跳/重试（`platform/worker.py`、`platform/tasks.py`），可复用为 Superpod 的任务队列。
- 012 已有证据/覆盖/预算/停止条件；015 已有节点/流程契约；013/014 已有确定性管线。
- **缺**：worker 池/服务化、模型批处理、任务图存储、跨 worker 证据合并、GPU 调度、配额。

### 8.2 复用与新增

| 能力 | 复用 | 新增 |
|---|---|---|
| 任务队列/租约 | 003 | 任务图/子任务/依赖 |
| 证据/覆盖 | 012 | 跨 worker 合并/冲突 |
| 技能节点 | 015 | `superpod.scan` / `superpod.focus` 节点 |
| 确定性管线 | 013/014/008 | 片段/tile 级包装 |
| 模型网关 | 007/011 | 批处理/并发池/路由 |
| 前端 | 005 | 运行图/worker 状态/成本/覆盖 |

### 8.3 不做什么

- 不训练/微调视频模型（宪法 III）。
- 不做实时流（v1）；实时是另一个问题。
- 不做跨机位身份确认（产品红线）。
- 不把“每帧一个通用 VLM”作为默认；需要专门论证与消融。
- 不把“多 agent 投票”当准确率；必须证据化。

## 9. 路线图

| 阶段 | 周期 | 交付 | 退出标准 |
|---|---|---|---|
| **SP0 基线 + 模拟器** | 2–3 周 | 单 agent 基线、片段并行模拟器、评测 harness；10 段视频（含 1h） | 同预算下测出串行 vs 并行的加速/质量/成本；明确瓶颈（模型/合并/IO） |
| **SP1 片段并行粗扫** | 3–4 周 | 片段任务图、4–8 worker、L0 门控、证据合并、覆盖/成本账本 | 1h 视频粗扫 p95 达标；候选召回不低于基线；成本不超基线 1.2× |
| **SP2 候选窗细看 + 帧级验证** | 2–3 周 | 3–5s 窗口、8–16 帧批 VLM、帧级验证器（专门子问题）、协调器 | 时序误差/证据合规达标；帧级 only on focus；消融证明收益 |
| **SP3 卫星/大图** | 3–4 周 | overview + tile + 批检测 + top-k VLM + 地理合并 | 8K 图 tile 召回/重复率/坐标误差达标；无覆盖不否定 |
| **SP4 服务化/调度** | 3–4 周 | worker 池、批处理、hedged/straggler、配额、可观测 | 16–32 worker 下尾延迟可控；故障/限流下降级可见 |

SP0 必须先做：没有基线，无法证明“Superpod 更快”；没有消融，无法证明“帧级有必要”。

## 10. 风险与待决策

| 风险 | 影响 | 缓解 |
|---|---|---|
| 成本爆炸 | 每帧调用/多 agent 重复 | 默认片段粒度；L0 门控；预算/配额；禁止无子问题的帧级 fan-out |
| 服务限流 | agent 越多越慢 | 先测服务吞吐；批处理/副本；准入控制；hedged |
| 上下文丢失 | 局部 worker 看不到前后 | overlap、时间码、事件链、协调器重建 |
| 合并错误 | 重复/冲突/幻觉 | 证据图、去重、冲突保留、复核器 |
| 相关错误 | 同模型多 worker 一起错 | 独立证据/测量/不同模型；不把一致性当正确 |
| 复现困难 | 1,500 次非确定性调用 | 记录版本/提示/种子；确定性 worker 缓存；可重放 |
| 隐私 | 跨租户/人脸/车牌 | 租户隔离、脱敏、红线 |
| 供应商锁定 | 外部 API 不支持批处理 | 抽象模型网关；自托管 vLLM 选项；按能力降级 |
| 命名夸大 | “Superpod”被当成无限算力 | 对外口径：并行分析织体，不承诺无限并发/全场景 |

**待决策**：

1. 默认粒度：建议 **10–30s 片段**，候选窗 3–5s；帧级只做验证。
2. 是否允许租户配置 per-frame 全片扫描：建议**不允许默认**；需专门能力+预算+消融。
3. worker 上限：按模型服务并发与租户配额定，不按 CPU 线程数拍脑袋。
4. 自托管 vs 外部 API：外部 API 难做 continuous batching；自托管 vLLM 才能吃到批处理收益。
5. 卫星 CRS/切片标准：按数据源定；必须存仿射/CRS；不统一坐标系不合并。
6. 任务图存储：复用现有任务队列还是新建；建议复用租约/重试，新增子任务表。
7. 评测集：需要 1h 视频、3s 高价值窗、8K 图、慢 worker/限流故障注入；没有就不宣称。

## 11. 参考文献（可核查）

> 仅列本文直接引用的；预印本已标注。2026 年条目为当前可见的预印本/新近会议论文，
> 引用时需注明证据强度。

**视频 agent / 长视频**

1. Fan et al. *VideoAgent: A Memory-augmented Multimodal Agent for Video Understanding.* ECCV 2024. https://arxiv.org/abs/2403.11481
2. Wang et al. *VideoAgent: Long-form Video Understanding with Large Language Model as Agent.* ECCV 2024. https://arxiv.org/abs/2403.10517
3. Wang et al. *VideoTree: Adaptive Tree-based Video Representation for LLM Reasoning on Long Videos.* CVPR 2025. https://arxiv.org/abs/2405.19209
4. Zhang et al. *Deep Video Discovery: Agentic Search with Tool Use for Long-form Video Understanding.* NeurIPS 2025. https://arxiv.org/abs/2505.18079
5. Pang & Wang. *MR. Video: "MapReduce" is the Principle for Long Video Understanding.* arXiv 2025. https://arxiv.org/abs/2504.16082
6. Eltahir et al. *VideoAtlas: Navigating Long-Form Video in Logarithmic Compute.* arXiv 2026. https://arxiv.org/abs/2603.17948
7. Chen et al. *Scaling Video Understanding via Compact Latent Multi-Agent Collaboration.* arXiv 2026. https://arxiv.org/abs/2605.00444
8. Xu et al. *A Multi-Agent Perception-Action Alliance for Efficient Long Video Reasoning.* CVPR 2026. https://arxiv.org/abs/2603.14052
9. Chen et al. *LVAgent: Long Video Understanding by Multi-Round Dynamical Collaboration of MLLM Agents.* ICCV 2025. https://arxiv.org/abs/2503.10200
10. Liu et al. *VideoTapestry: Query-Adaptive Memory Refinement for Multi-Agent Long-Video Understanding.* arXiv 2026. https://arxiv.org/abs/2610.06672
11. Zhang et al. *Chain of Agents: Large Language Models Collaborating on Long-Context Tasks.* NeurIPS 2024. https://arxiv.org/abs/2406.02818
12. Zhou et al. *LLM×MapReduce: Simplified Long-Sequence Processing using Large Language Models.* arXiv 2024. https://arxiv.org/abs/2410.09342
13. Wang et al. *Mixture-of-Agents Enhances Large Language Model Capabilities.* ICLR 2025. https://arxiv.org/abs/2406.04692

**基准 / 帧预算**

14. Fu et al. *Video-MME.* CVPR 2025. https://arxiv.org/abs/2405.21075
15. Wang et al. *LVBench.* arXiv 2024. https://arxiv.org/abs/2406.08035
16. Zhou et al. *MLVU.* CVPR 2025. https://arxiv.org/abs/2406.04264
17. Wu et al. *LongVideoBench.* NeurIPS 2024. https://arxiv.org/abs/2407.15754
18. Zhang et al. *LongVA.* arXiv 2024. https://arxiv.org/abs/2406.16852
19. Bai et al. *Qwen2.5-VL.* arXiv 2025. https://arxiv.org/abs/2502.13923
20. Kim et al. *IG-VLM: An Image Grid Can Be Worth a Video.* arXiv 2024. https://arxiv.org/abs/2403.18406
21. Zhang et al. *Vinoground.* arXiv 2024. https://arxiv.org/abs/2410.02763
22. Lin et al. *VideoSeek: Long-Horizon Video Agent with Tool-Guided Seeking.* arXiv 2026. https://arxiv.org/abs/2603.20185

**服务 / 调度 / 尾延迟**

23. Yu et al. *Orca: A Distributed Serving System for Transformer-Based Generative Models.* OSDI 2022. https://www.usenix.org/conference/osdi22/presentation/yu
24. Kwon et al. *Efficient Memory Management for Large Language Model Serving with PagedAttention.* SOSP 2023. https://arxiv.org/abs/2309.06180
25. Agrawal et al. *Taming Throughput-Latency Tradeoff in LLM Inference with Sarathi-Serve.* OSDI 2024. https://arxiv.org/abs/2403.02310
26. Zhong et al. *DistServe.* OSDI 2024. https://arxiv.org/abs/2401.09670
27. Sun et al. *Llumnix.* OSDI 2024. https://arxiv.org/abs/2406.03243
28. Dean & Barroso. *The Tail at Scale.* CACM 2013. https://doi.org/10.1145/2408776.2408794
29. Dean & Ghemawat. *MapReduce.* OSDI 2004. https://www.usenix.org/conference/osdi-04/mapreduce-simplified-data-processing-large-clusters
30. Zaharia et al. *Improving MapReduce Performance in Heterogeneous Environments.* OSDI 2008. https://www.usenix.org/conference/osdi-08/improving-mapreduce-performance-heterogeneous-environments
31. Ananthanarayanan et al. *Effective Straggler Mitigation: Attack of the Clones.* NSDI 2013. https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/ananthanarayanan

**大图 / 遥感**

32. Akyon et al. *Slicing Aided Hyper Inference and Fine-tuning for Small Object Detection.* ICIP 2022. https://arxiv.org/abs/2202.06934
33. Tang et al. *QASHI.* Remote Sensing 2026. https://doi.org/10.3390/rs18203587
34. Felten et al. *Local Non-Maximum Suppression.* ISPRS Annals 2026. https://doi.org/10.5194/isprs-annals-XI-3-2026-81-2026
35. Xia et al. *DOTA.* CVPR 2018. https://arxiv.org/abs/1711.10398
36. Ding et al. *Looking Outside the Window: Wide-Context Transformer.* IEEE TGRS 2022. https://doi.org/10.1109/TGRS.2022.3168697
37. Solovyev et al. *Weighted boxes fusion.* Image and Vision Computing 2021. https://arxiv.org/abs/1910.13302
38. Kuckreja et al. *GeoChat.* CVPR 2024. https://doi.org/10.1109/CVPR52733.2024.02629
39. Wang et al. *EarthVQA.* AAAI 2024. https://doi.org/10.1609/aaai.v38i6.28357
40. Irvin et al. *TEOChat.* ICLR 2025. https://arxiv.org/abs/2410.06234
41. Xu et al. *RS-Agent.* Science China Information Sciences 2026. https://arxiv.org/abs/2406.07089
42. Lee et al. *Multi-Agent Geospatial Copilots for Remote Sensing Workflows.* IGARSS 2025. https://doi.org/10.1109/IGARSS55030.2025.11243915
43. Angelidis et al. *Trust Before Autonomy: Rethinking Agentic Remote Sensing for Crisis Response.* arXiv 2026. https://arxiv.org/abs/2610.18789

**多 agent 失败模式**

44. Cemri et al. *Why Do Multi-Agent LLM Systems Fail?* NeurIPS 2025. https://arxiv.org/abs/2503.13657
45. Zhu et al. *MultiAgentBench.* ACL 2025. https://doi.org/10.18653/v1/2025.acl-long.421
46. Wu et al. *AutoGen.* COLM 2024. https://arxiv.org/abs/2308.08155

---

**一句话**：Superpod 的“超级”不在 agent 数量，而在**把正确的任务放到正确的并行层**：
大部分画面用零 token 的感知面处理，少量候选用片段级 VLM，极少数高价值窗口才下到帧级验证；
协调器负责证据、覆盖、冲突与成本，而不是让 25 个 agent 各自猜一帧。
