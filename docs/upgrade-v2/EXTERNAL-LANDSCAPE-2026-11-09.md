# 外部长视频 Agent 生态调研与借鉴清单

> **日期**：2026-11-09 · **核实方式**：GitHub REST API（仓库元数据）+ `raw.githubusercontent.com` README 原文。
> **证据分级**：**【一手】** = GitHub API 元数据 / 官方 README 原文；**【二手】** = 搜索摘要、论文解读站点、新闻稿，仅作线索，不作为结论依据。
> **用途**：可直接作为后续 spec 的 `research.md` 输入；本报告不改代码、不改现有 spec。
> 关联：[`SDD-SYSTEMIC-REVIEW-2026-11-09.md`](./SDD-SYSTEMIC-REVIEW-2026-11-09.md)

---

## 0. 结论先行

| # | 结论 |
|:--|:--|
| 1 | **有，而且是一个成熟群落**：微软 / Meta / NVIDIA / Salesforce / 港科大 / 杭电都有官方实现，2024–2026 集中爆发；已有综述收录 **106 篇论文 / 4 阶段 / 16 类**【一手：survey README】。 |
| 2 | **「电影都能看 → 安防更容易」不成立**。电影/剧集的「能看」是**有字幕 + 离线 + 多选题 + 叙事结构 + 不计较秒级误差**条件下的能看；安防在事件稀疏度、时间精度、误报代价、实时性、可审计性五个维度上**更难**。 |
| 3 | **可借鉴的是机制，不是成绩**。这些分数的前提（字幕、封闭选项、一次问答）在我们场景里几乎全不成立；但它们「先建离线证据基座、再让 agent 按需取证」的机器，正是我们最缺的那一半。 |
| 4 | **我们已经无意中复刻了其中 4 个**：012 三轮控制器 ≈ AVP 的 `plan→observe→reflect`（`max_turns=3`）；分层记忆 ≈ VideoARM 的 HM3；016 Superpod ≈ LongVideoAgent 的多 agent；004 的 clip 合并规则本来就是**学 NVIDIA VSS**。**缺的不是设计，是离线基座、真实评测、以及把预算墙交还给模型。** |
| 5 | **安防方向反而是空白**：GitHub 上「traffic incident video understanding」仅 1 个 0-star 仓库，异常检测+VLM 相关仓库多为 0–3 stars【一手：GitHub API 三次检索】。唯一成规模的工业参考是 **NVIDIA VSS（1,971 stars，2026-11-09 仍在更新）**。→ 这既是「没有现成答案可抄」的警讯，也是我们的差异化护城河。 |

---

## 1. 核实过的仓库（全部【一手】，2026-11-09 拉取）

### A. Agentic 长视频理解（最贴近「视频版 Claude Code」）

| 仓库 | 机构 / 会议 | Stars | 最近更新 | License | 核心机制 |
|:--|:--|--:|:--|:--|:--|
| `microsoft/DeepVideoDiscovery` (DVD) | 微软 / NeurIPS 2025 | 427 | 2025-11-03 | MIT | 分段剪辑当「探索环境」；自主规划 + 多粒度工具 + 对观察做反思；`global_browse_tool` 用**文字描述而非像素**做全片概览；`lite_mode` 只用字幕；MCP server 仍在 TODO |
| `MILVLG/videoarm` | 杭电 / CVPR 2026 | 41 | 2026-04-09 | Apache-2.0 | `observe–think–act–memorize` 自适应循环；**HM3 三层记忆**（感知/结果/工作）；粗到细工具集；`MAX_ITERATIONS=10`、`MAX_FRAMES_PER_TOOL=150`；**官方还发布了 Claude 式 skill 实现**（`VideoARM-skill` / ClawHub `video-reader`） |
| `YueFan1014/VideoAgent` | ECCV 2024 | 337 | 2024-12-05 | Apache-2.0 | **temporal memory**（2s 切片 caption）+ **object memory**（SQL：类别 / CLIP 特征 / 出现片段 / ReID）；4 工具：caption retrieval、segment localization、VQA、object memory querying；产物含 **replay with object re-ID** + **inference log (CoT)** |
| `worldbench/VideoLucy` | NeurIPS 2025 | 69 | 2026-02-10 | Apache-2.0 | **层级记忆 + 由粗到细的迭代回溯（B 树式）**；附 EgoMem 长视频 benchmark；demo 用 Qwen2.5-VL-7B + DeepSeek-R1 |
| `facebookresearch/egagent` | Meta / ACL 2026 | 67 | 2026-10-13 | **CC-BY-NC 4.0** | **Entity Scene Graph**；规划 agent 查三个工具：visual search / audio transcript search / entity graph search；默认 SigLIP 2 |
| `longvideoagent/LongVideoAgent` | 港科大 / ACL 2026 | 133 | 2026-09-15 | 未声明 | Master Agent 编排 Grounding Agent（定位片段）+ Vision Agent（取视觉观察）；附 LongTVQA / LongTVQA+ 剧集级数据集；**offline grounding cache 用字幕** |
| `EvolvingLMMs-Lab/LongVT` | CVPR 2026 | 274 | 2026-06-24 | Apache-2.0 | **把模型自身的 temporal grounding 当原生 crop 工具**，global→local 循环放大局部重采样；VideoSIAH 数据集 247.9K 训练样本【一手：README】 |
| `SalesforceAIResearch/ActiveVideoPerception` | Salesforce / CVPR 2026 Findings | 26 | 2026-06-02 | 未声明 | 把视频当交互环境，`plan → observe → reflect`；**`max_turns=3` + `confidence_threshold=0.7`**；自带 5 个 benchmark 评测模板 |
| `HKUDS/VideoRAG` | KDD 2026 | **3,518** | 2026-03-18 | 未声明 | 「Chat with Your Videos」：跨视频检索 + RAG |
| `HarryHsing/OmniAgent` | ICML 2026 | 86 | 2026-09-18 | Apache-2.0 | 原生全模态主动感知；README 自称 7B 在 LVBench 上以少 73% 帧胜过 Qwen2.5-VL-72B（**论文自述，未独立验证**） |
| `Haorane/VideoHV-Agent` / `64327069/LVAgent` / `Clare-Nie/Light-Omni` / `yiliu-li/Visual-Agentic-Memory` | 2025–2026 | 33 / 42 / 46 / 19 | — | 部分未声明 | 假设–验证多 agent / 多轮动态协作 / 长期记忆反思 / 在线索引与分层记忆 |

### B. 电影 / 剧集专用（但多为**模型**而非 agent）

| 仓库 | 会议 | Stars | 更新 | License | 说明 |
|:--|:--|--:|:--|:--|:--|
| `wenhaochai/MovieChat` | CVPR 2024 | 711 | 2025-01-29 | BSD-3-Clause | 「From Dense Token to **Sparse Memory**」——把逐帧 token 压成稀疏记忆；是**模型压缩**不是结构化事件台账 |
| `Vision-CAIR/MiniGPT4-video` (Goldfish) | — | 639 | 2024-12-10 | BSD-3-Clause | 电影长视频理解；短片走 MiniGPT4-video |
| `Leon1207/Video-RAG-master` | NeurIPS 2025 | 466 | 2026-06-26 | 未声明 | Visually-aligned Retrieval，training-free / plug-and-play |
| `wenhaochai/MovieChat` 之外的剧集向 | — | — | — | — | LongVideoAgent 的 LongTVQA、VideoLucy 的 EgoMem 属「剧集/日常长视频」评测集 |

### C. 工业界 / 安防相关（**最该抄的一条**）

| 仓库 | Stars | 更新 | License | 为什么重要 |
|:--|--:|:--|:--|:--|
| `NVIDIA-AI-Blueprints/video-search-and-summarization` (VSS) | **1,971** | **2026-11-09** | Apache-2.0 | 直接面向 smart spaces / warehouse / SOP 校验。三段架构：① **实时视频智能**（特征提取、embedding、流理解 → message broker）② **下游分析**（元数据丰富成**轨迹 / 事件 / 已验证告警**）③ **agentic 与离线处理**（搜索、QA、摘要、片段检索，**含 MCP**）。Agent Workflows 明确列出 **Alert Verification**：先用检测+跟踪+行为分析产生告警，再用 VLM 复核**降低误报**；另有 Real-Time Alerts、Long Video Summarization（分块 + dense caption 聚合） |
| `NVIDIA/context-aware-rag` | 93 | 2026-10-20 | Apache-2.0 | 知识图谱摄取/检索，agentic RAG |
| `OpenMOSS/MOSS-VL` | 825 | 2026-10-14 | Apache-2.0 | 开源权重 11B，长视频 + 实时双形态 |
| `SharpAI/DeepCamera` | 3,136 | — | — | 本地 VLM 视频分析 / AI NVR 技能平台（**不是深度推理 agent**，仅作生态参考）【一手：GitHub API 检索】 |

> **尖锐的一点**：`AGENTS.md` 里 004 检索明确写着「同视频相邻片段合并 … **学 VSS 的 clip 合并规则**」——我们抄了它的**片段合并细节**，却没抄它的**三段骨架**（实时流 → 轨迹/事件 → 已验证告警 → MCP agent）。而后者才是 017 在线运行时真正缺的东西。

### D. 可直接拿来当外部基线的评测集【一手】

| 仓库 / 数据集 | Stars | 备注 |
|:--|--:|:--|
| `JUNJIE99/MLVU` | 268 | 多任务长视频理解 benchmark |
| `zai-org/LVBench` | 157 | ICCV 2025，极端长视频 |
| `mll-lab-nu/TStar` | 99 | CVPR 2025 关键帧搜索 + **LV-Haystack 时序搜索** |
| `ttgeng233/LongVALE` | 65 | CVPR 2025，视觉-音频-语言-**事件**时间感知 |
| `PhuTran1005/Awesome-Long-Video-Agent-Papers` | 41 | **106 篇 / 4 阶段 / 16 类**综述 |

AVP 仓库【一手：README】自带的评测模板规模：**MINERVA 1,473 / LVBench 1,549 / MLVU 2,175 / Video-MME (long) 2,700 / LongVideoBench 1,337**。
对照我们：`eval/dr_v1.yaml` **60 题，其中 56 题期望「无法确定」**，`eval deep --allow-cost` 从未跑，`gt_v2` 真实回归未跑。**外部一条现成评测线的题量，是我们全部评测资产的 20–45 倍。**

---

## 2. 这些项目的共同骨架（综述的 4 阶段）【一手：survey README】

综述给出的 **agentic 判据**非常锋利，建议直接引进我们的宪法：

> 「A later video-evidence action depends on an observation made earlier in the same inference trajectory.」
> （后续的取证动作，必须依赖同一推理轨迹里更早的观察结果。）

| 阶段 | 回答的问题 | 子类数 | 代表 | 我们对应 |
|:--|:--|:--|:--|:--|
| **1 Acquire 取证** | 下一步看哪？ | Retrieval 16 / Hierarchical 10 / Learned 10 / Programmatic 2 | DVD、VideoLucy、LongVT、AVP | `locate.py` 固定权重（**模型不参与**）、`scan` 被钳到 6s |
| **2 Remember 记忆** | 记住什么、以什么结构？ | 结构化 / 流式 / 分层 | VideoAgent SQL object memory、EGAgent entity graph、VideoARM HM3 | `memory_summaries` 整片字符串、无实体表 |
| **3 Plan 控制** | 用什么工具、何时停？ | 学习式 / 多 agent / 反思 | LongVideoAgent、LVAgent、VideoHV-Agent | 三轮控制器 + 静默硬墙 |
| **4 Verify 验证** | 答案站得住吗？ | 证据对齐 / 置信度 / 裁决 | VideoSEAL、VideoHV-Agent | **我们最强项**：证据三元组、四分区覆盖、`answer_gate`、假前提门禁、诚实降级 |

**按上述判据自检**：012 控制器第二轮靠 `_novel_windows` 依赖第一轮看过区间 → 勉强算 agentic；**chat / ReAct 路径没有窗口记忆，`history=None` → 不算 agentic**。这与 `CLAUDE-CODE-FOR-VIDEO.md` 的判据一致。

---

## 3. 对上我们缺口的 9 个可直接借鉴机制

| # | 外部机制 | 出处 | 对上我们的哪个缺口 | 建议落点 |
|:--|:--|:--|:--|:--|
| 1 | **先建离线证据基座**（caption / subtitle / 分镜 / 实体 / 音频转录），agent 只查不重扫 | DVD `global_browse_tool`、EGAgent datasources、LongVideoAgent offline grounding cache、VSS dense caption | D-04「离线证据基座为空」；`index_records` 帧标题还是文件名 | `S-5 / 044 offline-evidence-catalog` |
| 2 | **对象记忆 = SQL 表 + ReID + CLIP 特征 + 出现片段** | VideoAgent (ECCV 2024) | 「多目标 / 实体推理」不可表达；`investigation_entities` 零写入 | `S-5` + 032 的跨时五对象 |
| 3 | **B 树式由粗到细回溯** | VideoLucy | 我们**完全没有 `ascend`**，`revisit_reason` 永远 `None` | `S-6 / 045 navigation-primitives` |
| 4 | **分层记忆 HM3 + observe–think–act–memorize** | VideoARM | 与 `RUNTIME-MODEL.md` 的「一个账本 + 五转移」几乎同构 → **证明我们的设计方向是对的**，可放心加速实现 | `032` + `S-2` |
| 5 | **Entity Scene Graph + 三工具（视觉/字幕/实体图）** | EGAgent | 检索没接进循环、`index` 端口传 `None`、音频塔为 0 点 | `S-5`、`S-7` |
| 6 | **把模型自身的时序定位当原生 crop 工具** | LongVT | 模型不能自主决定「放大哪一段」 | `S-6` |
| 7 | **Master / Grounding / Vision 三 agent 分工** | LongVideoAgent | A4 与勘查循环「两套口径」；016 Superpod 未统一 | `S-2` 统一执行体 |
| 8 | **千题级外部 GT + 消融 + LLM judge 校准** | AVP / MLVU / LVBench / LongVideoBench | 006 未实现、`dr_v1` 60 题、无真实回归 | `S-3 / 042 eval-baseline-gate` |
| 9 | **感知出告警 → VLM 复核降误报 → MCP agent** | NVIDIA VSS Alert Verification | 017 后端代码未动；宪法 III 分层模型已有，缺工程骨架 | **修订 017**，或纳入 `S-4` |

---

## 4. 「电影能看 ≠ 安防能做」：难度不对称矩阵

| 维度 | 电影 / 剧集 / Vlog | 安防 / 城市交通 / 消防 | 谁更难 |
|:--|:--|:--|:--|
| **输入信号** | 有字幕、对白、剧本、剪辑结构、清晰主角；DVD 有 `lite_mode` 纯字幕、LongVideoAgent 的 grounding cache 用 subtitles、EGAgent 有 audio transcript search | 常无音轨、固定机位、480P、夜间红外、镜头脏污、遮挡 | **安防** |
| **任务形态** | **多选题为主**（VideoARM 默认 A–D；AVP eval anno 有 `options`；VideoLucy EgoMem 有 options） | 开放式取证 + 事件级判定 + 处置建议，没有选项可蒙 | **安防** |
| **答案契约** | 选对 A/B/C/D 即可 | 宪法 I：帧区间 + 测量值 + 模型原话三元组；V：未看区间必须声明；产品红线：不做责任认定 | **安防** |
| **事件稀疏度** | 每几分钟有情节，信息密度高 | 数小时里几秒异常，极端类别不平衡；「没检出」必须证明配置有效（宪法 VI 对照组） | **安防** |
| **时间精度** | 「第几次 / 谁先谁后」 | `\|t_pred_center − t_gt_center\| ≤ 1s`，且要 SURVIVE 到帧号 | **安防** |
| **实时性** | 离线、可反复看、无时限 | 在线流 + 前因回捞 + 断网自治（017） | **安防** |
| **误报代价** | 答错一题扣一分 | 误报 = 出警/问责；漏报 = 事故；需要「疑似/已复核/未复核」三态 | **安防** |
| **可审计** | 部分项目输出 CoT | 多租户隔离、双语、密钥纪律、agent 操作轨迹可复现、成本台账 | **安防** |
| **领域先验** | 通用常识即可 | 需领域词表/阈值/判据 → 但**词表小且稳定**，可用场景包固化 | **安防略易**（宪法 VII 已解决） |
| **机位** | 频繁切镜、运动镜头 | 固定机位多，几何/标定可复用 | **安防略易**（008 感知层已解决） |

**结论**：10 个维度里安防 **8 个更难、2 个更容易**，而那 2 个我们恰好已经解决了（场景包 + 感知层）。所以正确的表述不是「电影都能看，安防当然能做」，而是：

> **可以借来「怎么找、怎么记、怎么回看」的机器；不能继承「看懂了」的结论。**
> 而且电影那边的「能看」本身也要打折——它是在**有字幕 + 多选题 + 离线**条件下的能看，不是「真看完 1 小时并能对任意追问负责」。

---

## 5. 反过来：我们领先他们的地方（别在改造中丢掉）

| 我们有 | 外部现状 |
|:--|:--|
| 证据三元组（帧区间 + 测量值 + 模型原话） | 学术项目多给文字答案 + 时间戳，极少给可复核测量值 |
| 四分区覆盖 + `answer_gate` + 假前提门禁 | 综述第 4 阶段「Verification & Aggregation」是**论文数最少的阶段**【一手：survey taxonomy】；我们反而是最厚的 |
| 诚实降级 / 失败 ≠ 未检出 / 已知局限 | 几乎无对应机制 |
| 双语、多租户隔离、密钥纪律、成本台账、产品红线 | 学术仓库基本不涉及 |
| 推理工作台（SSE / 四视图 / citation 回原帧 / 版本与纠错） | 多数只有 Gradio demo + `--no-save` 的 trace 文件 |

→ **改造方向应是「装上离线基座 + 拆预算墙 + 接真评测」，而不是把这些护城河替换成端到端视频大模型**（后者也直接违反宪法 III）。

---

## 6. 合规提醒（宪法 III / VII 许可白名单）

| 类别 | 仓库 | 处置 |
|:--|:--|:--|
| **明确禁商用** | `facebookresearch/egagent` = **CC-BY-NC 4.0** | `docs/architecture.md:201` 的白名单逻辑对 `CC-BY-NC` 直接 `license_blocked` → **只读论文/思路，不得引入代码或权重** |
| **License 未声明 / NOASSERTION** | `HKUDS/VideoRAG`、`SalesforceAIResearch/ActiveVideoPerception`、`longvideoagent/LongVideoAgent`、`Leon1207/Video-RAG-master`、`64327069/LVAgent`、`Clare-Nie/Light-Omni` | 仅参考架构与评测协议；引入前逐仓确认 |
| **可商用（仍需常规合规审查）** | MIT：`DeepVideoDiscovery`、`TimeSuite`、`LongVALE`；Apache-2.0：`VideoARM`、`VideoLucy`、`VideoAgent`、`LongVT`、`OmniAgent`、`VSS`、`context-aware-rag`、survey；BSD-3-Clause：`MovieChat`、`MiniGPT4-video` | 可优先借鉴 |

> 另外：**权重不入库**（宪法 III）同样适用——EGAgent 用 SigLIP 2 giant、LongVT 用自训 7B、LongVideoAgent 放 Qwen2.5 微调权重；这些都不该进本仓库。

---

## 7. 建议（按 Spec Kit 产物形态）

| 优先级 | 动作 | 落点 |
|:--|:--|:--|
| **P0** | 把综述的 **4 阶段 / 16 类 taxonomy** 与 agentic 判据写进宪法新增条款 X，并把本报告作为 `specs/040-platform-glossary-contract/research.md` 的输入 | 宪法修订 + S-1 |
| **P0** | 选**一个**外部 benchmark 子集（建议 `LV-Haystack` 时序搜索 或 `MLVU` 的时序定位子集）跑一次，作为「外部锚点」与 0/5 同表并存；**不得**用 LLM judge 当 GT | `S-3 / 042` |
| **P1** | 把 **VSS 三段架构 + Alert Verification** 补进 017（后端代码尚未动，正是好时机）；把「感知出候选 → VLM 三态复核」与现有 014 列车裁决统一口径 | 修订 017 |
| **P1** | 按 §3 表格逐条把 9 个机制映射到 `S-4 / S-5 / S-6 / S-7`，每个机制给一条可判定 SC | 见 `SDD-SYSTEMIC-REVIEW` §6.2 |
| **P1** | 给「电影 → 安防」立一条**规格级边界**：任何外部方法引入前，必须在 `research.md` 回答「字幕依赖？多选还是开放？秒级定位？误报代价？」，答不上来不得进实现 | 宪法 / `S-3` |
| **不要做** | ① 引入端到端长视频大模型替代分层测量（违宪法 III）；② 把多选题准确率当安防召回率对外宣称；③ 抄 CC-BY-NC 代码；④ 用平台自身报告当外部 GT | — |

---

## 附录 · 核实命令与来源

```bash
# 仓库元数据（star / pushed_at / license）
curl -sS -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/{owner}/{repo}"
# 官方 README 原文
curl -sS "https://raw.githubusercontent.com/{owner}/{repo}/main/README.md"
# 主题检索
curl -sS "https://api.github.com/search/repositories?q=long+video+understanding+agent&sort=stars"
```

**一手来源**：上述 26 个仓库的 GitHub API 元数据 + 10 份官方 README；`PhuTran1005/Awesome-Long-Video-Agent-Papers/main/README.md` 的 Taxonomy 段。
**二手线索（未采信为结论）**：搜索摘要中的 `guthub.com` / `git-hub.com` / `github.es` / `github.cc` 等镜像域名、论文解读站、新闻稿——所有仓库名与数字均已回查 GitHub API 确认，未使用镜像站数据。
**未核实**：各论文宣称的 SOTA 分数、VideoARM「token 降至 DVD 的 1/34」等数字仅见于二手解读，本报告未作为论据。
