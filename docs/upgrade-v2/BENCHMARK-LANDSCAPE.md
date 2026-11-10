# 对标分析：长视频 / 电影理解的开源现状（2026-11-09 核实）

> **核实方法**：逐个抓取 GitHub 仓库页 + GitHub API 元数据（star/许可/推送时间）+ arXiv 摘要页。
> 凡标注"已核实"的，均有一手页面证据；"未核实"的明确写出。
> **用途**：给 040（电影叙事索引）与 033（能力系统）做"抄什么、不抄什么"的判据。
> **纪律**：本文件只分析开源项目的**设计与结构**；**代码与权重不进入本仓库**（见 §4 许可红线）。

---

## 0. 结论先行

1. **路线判断成立**：EGAgent、PlotTree、MMCTAgent 都是"**先建结构化索引（实体图/剧情树/知识图），再让 agent 查询**"，与 032/033 的 loop + 工具 + 索引完全同构。不是我们在自嗨。
2. **但没有一个做"给一部电影出叙事索引"的产品**：它们的目标是 **benchmark QA**（EgoLifeQA / Video-MME / StoryVideoQA）。产物是"一句答案"，不是"场景表 + 泳道图 + 关系图"。
3. **最大的坑是许可**：EGAgent **CC-BY-NC 4.0**、StoryTeller **CC BY-NC-SA 4.0**、VideoDeepResearch **未声明许可**。三者**都不能把代码抄进商用产品**。可抄的是设计与 schema，抄完要自己重写。
4. **最硬的证据来自 PlotTree**：StoryVideoQA 的 **20 个 SOTA 方法**"无法维持长程角色关联、无法构建连贯剧情理解"。这正好证明我们要做的"角色簇 + 时间线 + 泳道"不是锦上添花，而是别人做不好的地方。

---

## 1. 核实结果（5 个项目）

| # | 项目 | 一手地址 | 论文 | 许可 | 规模（核实） | 一句话 |
|---|---|---|---|---|---|---|
| 1 | **EGAgent**（Meta FAIR） | [facebookresearch/egagent](https://github.com/facebookresearch/egagent) | [arXiv 2601.18157](https://arxiv.org/abs/2601.18157) · ACL 2026 Main | **CC-BY-NC 4.0（非商用）** | 67★ · 2026-01 建 · 2026-10 最后推送 · Python | 实体场景图 + 规划 agent + 三工具（视觉检索 / 音频转写检索 / **实体图检索**） |
| 2 | **VideoExplorer**（人大 RUC-NLPIR） | [RUC-NLPIR/VideoDeepResearch](https://github.com/RUC-NLPIR/VideoDeepResearch) | [arXiv 2506.10821](https://arxiv.org/abs/2506.10821) | **未声明（= 保留所有权利）** | 155★ · 2025-06 建 · Python | "think with video"：迭代产生子问题 → 定位片段 → 定向感知；**两阶段训练**（轨迹 SFT + 偏好优化） |
| 3 | **StoryTeller** | 论文（未核实代码仓库） | [arXiv 2411.07076](https://arxiv.org/abs/2411.07076) | 论文 CC BY-NC-SA 4.0 | — | 音画角色识别（diarization + 人脸 + cast list）→ 让每句对白带上角色名 |
| 4 | **MMCTAgent**（微软） | [microsoft/MMCTAgent](https://github.com/microsoft/MMCTAgent) | [arXiv 2405.18358](https://arxiv.org/abs/2405.18358) | 未核实 | — | Planner + Critic；含 **graph_agent**：Neo4j 知识图 + AutoGen swarm（Planner/Video/Image/Critic 协作、带引用回答） |
| 5 | **PlotTree / StoryVideoQA** | [nercms-mmap/StoryVideoQA](https://github.com/nercms-mmap/StoryVideoQA)（论文给出的项目页） | [arXiv 2606.06338](https://arxiv.org/abs/2606.06338) · IJCV 2026 | 论文 arXiv 非独占分发 | 363K QA · **393.2 小时** · 电影平均 **7,878s（2.2h）** | 把长视频重组为**层级剧情树**，按问题路由到子树 |

---

## 2. 必须纠正的 4 处

| # | 原说法 | 核实结果 | 影响 |
|---|---|---|---|
| C-1 | VideoDeepResearch 是"清华/上交" | 实际是**中国人民大学 RUC-NLPIR**（Ji-Rong Wen、Zhicheng Dou 等） | 引用与归属会错；合作/请教对象找错 |
| C-2 | 论文叫 "VideoDeepResearch" | 论文标题是 **VideoExplorer**；`VideoDeepResearch` 只是**仓库名** | 检索会搜不到；写规格引用会错 |
| C-3 | "不用端到端视频模型，只用纯文本 LLM + 工具" | 它**训练了 agent 策略**（轨迹 SFT + 轨迹级偏好优化），不是开箱即用的提示词工程 | 想复现，得先有训练管线与数据；**我们不做训练**，只能借它的"子问题→定位→感知"结构 |
| C-4 | StoryTeller 解决整片角色识别 | 它的单位是 **3 分钟片段**（MovieStory101），评测是 StoryQA 选择题 | 别指望它直接处理 2 小时；跨片段一致性仍是我们自己的活 |

另有一处未核实：EGAgent 的"**50 小时**"——摘要是"days or even weeks"级，具体小时数未在摘要中出现，标为**未核实**。

---

## 3. 可抄 / 不可抄

### 3.1 可抄（设计、协议、schema，属思想层面）

| 来源 | 抄什么 | 落到我们哪 |
|---|---|---|
| EGAgent | **三类工具的切分**：视觉检索 / 音频转写检索 / **实体图检索** | 我们是 `skim`/`scan` + `search_speech`（missing）+ **缺"图检索"** → 040 要加 `graph_query` |
| EGAgent | **实体场景图**：people / places / objects + **带时间的关系** | 我们的 `characters / regions / holdings / transfers` 图化；schema 可直接对表 |
| PlotTree | **层级剧情树**（幕→场景→镜头）+ 按问题路由子树 | 我们 `temporal_segments` 已是树；补"卡通层"与"路由规则" |
| MMCTAgent | **Planner–Critic 协议** + 图数据库编排（Neo4j）+ 带引用回答 | 我们的复核员（033 §9）+ 关系图查询；"带引用"与我们证据指针同构 |
| StoryTeller | **音画角色识别 pipeline**：diarization → 人脸嵌入 → cast list 余弦匹配 | 我们 M1/M2 的路线图（pyannote + ArcFace） |

### 3.2 不可抄（会踩法律或工程坑）

| 不可抄 | 原因 |
|---|---|
| EGAgent / StoryTeller 的**代码** | CC-BY-NC(-SA)：**非商用**。哪怕改一遍，只要是"衍生作品"仍受约束 |
| VideoDeepResearch 的**代码** | **未声明许可** = 保留所有权利；fork/复制进商业仓库有风险 |
| 任何项目的**训练权重/策略** | 我们不做训练；且权重许可与代码许可可能不同 |
| 它们的"benchmark 通过"表述 | 选择题准确率 ≠ 能产出叙事索引；不能拿来当我们的验收证据 |

> **执行口径**：如需借鉴具体实现，只允许"读源码 → 在自己的仓库按本仓库规范重写"，并在 PR 里注明"参考了某项目某文件的设计，未复制代码"。

---

## 4. 对 040（电影叙事索引）的三条具体改动

1. **新增工具 `graph_query`**（工具层，注册即生效，不改分发）
   - 对应 EGAgent 的 entity graph search / MMCTAgent 的 graph_agent。
   - 查"某人某时段在哪、和谁在一起、拿过什么"，返回带时间与证据的节点/边。
   - 这解释了为什么"关系图"不能只是渲染产物：**它必须能查**。

2. **`search_speech` 从"可选项"升为"电影场景必需项"**
   - 033 把它标 `missing`（无音频管线）。三家（EGAgent / StoryTeller / PlotTree 的数据）都吃音频/字幕。
   - 我们第一版不做对白是**降级方案**，必须在产物里声明"无音频通道"，不得与含对白的系统比准确率。

3. **覆盖单位再确认**：镜头/场景，不是秒
   - PlotTree 与 EGAgent 都按层级结构组织；StoryVideoQA 的电影平均 2.2 小时。
   - 这印证 033 的"六分区 + 密度"与 040 的"镜头级 100% 归属"不冲突：前者管秒，后者管结构。

---

## 5. 对"电影能看 ⇒ 安防能做"的修正判断

**不同意"电影更难所以安防更容易"这个单维排序**。两者难在不同维度：

| 维度 | 电影 | 安防 / 交通 / 消防 | EGAgent 能否证明 |
|---|---|---|---|
| 时长 | 2 小时 | 事件通常 1–60 秒 | ✅ 能（days/weeks 级） |
| 视角 | 剪辑、多机位 | 固定机位 | ❌ 不能 |
| 目标尺寸 | 主角居中 | 小目标、遮挡 | ❌ 不能 |
| 主信号 | 对白 + 表演 | 运动 + 几何 | ❌ 不能（它吃音频） |
| 后果 | 总结不完美可接受 | 漏报即事故 | ❌ 不能 |
| 实时 | 不需要 | 10 秒级 | ❌ 不能 |

**可迁移的是"索引 + agent + 图检索"这套骨架；不可迁移的是判据、传感器模型、实时性与误报率。** 后者正是 008/013/014 已在做的事——两条线不冲突，但也不能互相背书。

---

## 6. 待办（登记到 `specs/_registry`）

| # | 事项 | 归属 |
|---|---|---|
| L-1 | 在技术债表登记"许可红线：CC-BY-NC 与无许可项目不得复制代码" | registry |
| L-2 | 040 增加 `graph_query` 工具条目与实体图 schema 对表 | 040 spec |
| L-3 | `search_speech` 的缺失原因从"无音频管线"改为"未接 ASR；电影场景为阻断项" | 033 / registry 术语表 |
| L-4 | 引用 PlotTree 的"20 个 SOTA 无法长程关联角色"作为角色泳道的价值依据 | 040 research.md |


---

## 7. 代码级二次核实（针对 `OSS-BENCHMARK-ANALYSIS.md`）

> 该文档声称"直接读源码"，本节能验证它到底读没读。方法：GitHub Trees API 拉全量文件树 + 拉具体源文件。

### 7.1 已逐项核实为真

| 声称 | 核实结果 | 证据 |
|---|---|---|
| `prepare_datasources/sample_videos_1fps.py` | ✅ 存在（5.4KB） | Trees API |
| `prepare_datasources/summarize_and_fuse_captions.py` | ✅ 存在（18.6KB） | Trees API |
| `prepare_datasources/create_entity_graph.py` | ✅ 存在（20.6KB） | Trees API |
| `prepare_datasources/create_db_entity_graph.py` | ✅ 存在（11.2KB） | Trees API |
| `prepare_datasources/create_db_visual_frames.py` | ✅ 存在（9.9KB） | Trees API |
| `egagent/langgraph_agent.py` 为核心（43KB） | ✅ 存在 | Trees API |
| `entity_graph_table` 九列 schema | ✅ **逐字一致** | 见 7.2 |
| `start_t` 为整数、形如 `13260970` | ✅ 正确：`ts_to_int_centiseconds()` 把 `"13:26:09,700"` 编成 `13260970`（HHMMSScc） | 源文件 |
| 用 SQLite 而非图数据库 | ✅ 正确（`sqlite3`，9 个索引） | 源文件 |
| M3-Agent 1.5k★ / Apache-2.0 | ✅ 1475★ / Apache-2.0 | GitHub API |

### 7.2 实际 schema（可直接作为 040 起点，**重画版**）

```sql
CREATE TABLE entity_relations (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id      TEXT,              -- 我们加：EGAgent 用 day，我们是多视频
  start_t       REAL,              -- 秒（同时保留 src_start_raw 原始串，避免 HHMMSScc 转换坑）
  end_t         REAL,
  transcript    TEXT,              -- 该区间的对白（无对白时为空）
  source_id     TEXT, source_type TEXT,   -- Person / Location / Object
  target_id     TEXT, target_type TEXT,
  rel_type      TEXT,              -- TALKS_TO / INTERACTS_WITH / USES / MENTIONS
  evidence_frames TEXT,            -- 我们加：证据帧路径
  confidence    REAL,              -- 我们加
  unit_id       TEXT               -- 我们加：镜头/场景 id（覆盖单位）
);
```

**比 EGAgent 多出来的三个建模细节（文档没提，但源码里有）**：

1. **一条关系可带多个时间区间**：`rel['intervals']` 是数组，插入时展开成多行。
   → 我们 033 的"实体时间线"应吸收：一条边不是"一个时间"，而是"多个出现区间"。
2. **时间戳是整数 HHMMSScc**，不是浮点秒。
   → 我们内部用秒/帧号，若对接该 schema 必须写转换；这也再次说明"时间基准唯一"（032 FR-058）的必要性。
3. **9 个索引** 覆盖 `video_id/day/start/end/(组合)/source/target/两类型/rel_type`
   → 直接告诉我们 `graph_query` 的过滤维度：实体 + 类型 + 关系 + 时间窗。

### 7.3 必须修正该文档的三处

| # | 文档说法 | 核实/判断 | 处置 |
|---|---|---|---|
| M-1 | "`create_db_entity_graph.py` 直接照抄" | 源文件头写明 **CC-BY-NC 4.0** | 改为"按字段重写"；代码一律不复制（registry D-5） |
| M-2 | "电影跑通后，安防/交通是降维打击" | **不同意**。57.5% 是选择题准确率；安防要漏报率≈0 + 秒级 + 小目标。且"监控不需要人脸 re-ID"是错的——跨摄像头同一人是安防的硬需求 | 保留"骨架可迁移"，删除"降维打击"表述 |
| M-3 | "我们 033 的五个对象过度设计，退回一张表" | **部分接受**：过度设计风险真实（从未跑过真实视频）；但"交接事件/实例台账"是"谁拿走了/几次"的唯一载体，EGAgent 不做是因为它不做这类任务 | 改为"**表先行、对象后补**"：先跑通一张表 + SQL 查询，再按真实失败加 holding/transfer/instance |

### 7.4 因此对 040 的三处升级

| 项 | 上一轮结论 | 本轮修正 |
|---|---|---|
| 实体图存储 | "要能查，考虑图数据库/Neo4j（MMCTAgent 路线）" | **改：SQLite 一张关系表 + `graph_query(sql)`**。EGAgent 在 56 小时视频上验证过，够用且便宜 |
| 查询方式 | 未定 | **LLM 写 SQL + 严格→放松降级**（时间/实体/关系逐级放宽）；两条护栏：禁止先 `SELECT transcript`、禁止裸实体名（必须 LIKE 候选确认） |
| 对象落地顺序 | 先建五对象 | **改：表先行**——先 `entity_relations` + 帧库，跑通后再补 holding/transfer/instance |


---

## 8. 并入 `EXTERNAL-LANDSCAPE-2026-11-09.md` 的结论（2026-11-09 三次核实）

### 8.1 独立复核（用 GitHub API，不信二手综述）

| 仓库 | 报告声称 | 我的复核 | 结论 |
|---|---|---|---|
| `NVIDIA-AI-Blueprints/video-search-and-summarization` | 1,971★ · Apache-2.0 · 仍在更新 | ✅ 1,971★ · Apache-2.0 · **pushed 2026-11-09（当天）** | 真，且是工业级 |
| `microsoft/DeepVideoDiscovery` | 427★ · MIT | ✅ 427★ · **MIT** | 真，**许可证可直接借鉴** |
| `longvideoagent/LongVideoAgent` | 133★ · license 未声明 | ✅ 133★ · **license: null** | 真，只能参考架构 |
| `ByteDance-Seed/m3-agent` | 1.5k★ · Apache-2.0 | ✅ 1,475★ · Apache-2.0 | 真 |
| `facebookresearch/egagent` | 67★ · CC-BY-NC | ✅ 67★ · CC-BY-NC（源文件头已见） | 真，**代码不可商用** |

**方法认可**：它明确写了"未核实：各论文宣称的 SOTA 分数、VideoARM token 压缩比等仅见二手解读"——这是四份外部输入里唯一主动划清证据边界的。

### 8.2 采纳：10 维难度不对称矩阵（替换我此前的 6 维）

| 维度 | 电影 / 剧集 | 安防 / 交通 / 消防 | 谁更难 |
|---|---|---|---|
| 输入信号 | 有字幕/对白/剧本/剪辑结构 | 常无音轨、480P、夜间、遮挡 | **安防** |
| 任务形态 | **多选题为主**（A–D） | 开放式取证 + 事件判定 + 处置建议 | **安防** |
| 答案契约 | 选对选项即可 | 三元组 + 未看声明 + 不做责任认定 | **安防** |
| 事件稀疏度 | 每几分钟有情节 | 数小时里几秒，类别极不平衡 | **安防** |
| 时间精度 | "第几次/谁先谁后" | `≤1s` 且要落到帧号 | **安防** |
| 实时性 | 离线可反复看 | 在线流 + 断网自治 | **安防** |
| 误报代价 | 答错扣一分 | 误报=出警问责，漏报=事故 | **安防** |
| 可审计 | 部分输出 CoT | 多租户/双语/密钥/轨迹复现/成本台账 | **安防** |
| 领域先验 | 通用常识 | 需领域判据，但**词表小且稳定** | 安防略易（场景包已解决） |
| 机位 | 频繁切镜 | 固定机位，几何可复用 | 安防略易（008 已解决） |

**结论（采纳）**：10 维里安防 8 更难、2 更容易，而那 2 项我们恰好已解决。正确表述是
"**可以借来「怎么找、怎么记、怎么回看」的机器，不能继承「看懂了」的结论**"。
并且电影侧的"能看"要打折：那是**有字幕 + 多选题 + 离线**条件下的能看。

### 8.3 采纳：两个最能落地的动作

1. **外部锚点（解决"所有数字都是自产 GT"的死结）**
   选一个外部 benchmark 的**时序子集**（建议 LV-Haystack 或 MLVU 时序定位子集）跑一次，
   与 `0/5` 同表并列；**禁止**用 LLM judge 当 GT。
   落点：`S-3 / 042 eval-baseline-gate`，优先级高于任何新功能。

2. **入境检查清单（外部方法进入本平台前必须回答）**
   | 问题 | 为什么必须答 |
   |---|---|
   | 依赖字幕/文本吗？ | 我们的安防素材无音轨，电影首版也无对白 |
   | 是选择题还是开放取证？ | 选择题准确率不能当召回率 |
   | 能给出秒级/帧级定位吗？ | 宪法 I 要求帧区间 |
   | 误报代价与实时约束？ | 安防是出警级后果 |
   **答不上来 → 不得进实现**。建议写进 `research.md` 模板作为固定小节。

### 8.4 需要修正该报告的两处

| # | 报告说法 | 核实/判断 |
|---|---|---|
| N-1 | "我们抄了 VSS 的 clip 合并细节，却没抄三段骨架（有点扎心）" | **不准确**。我们**已经引用**了 VSS 的语义分层：`specs/017/spec.md:263`（"借鉴 NVIDIA VSS：`rejected` 不产生实时事件流"）、`specs/031/research.md:16`（"VSS 的 confirmed/rejected/verification-failed 正好是复核三态"）。真实缺口是**017 后端代码未动**，不是没抄骨架 |
| N-2 | "安防/交通/消防方向的推理 agent 几乎空白" | **需限定**：**学术界**空白成立（traffic incident 相关仓库确实 0–3 star），但**工业界不空白**——NVIDIA VSS（1,971★，Apache-2.0，当天仍在更新）就是面向实时视频分析与已验证告警的参考架构。准确说法：*学术原型空白、工业参考架构存在，但后者不含我们的证据链/多租户/双语/覆盖声明* |

另有一项未核实：报告引用 AVP 的题量（MLVU 2,175 / Video-MME long 2,700 / LongVideoBench 1,337）**未标注为二手**，暂不作为论据。

### 8.5 许可分级（并入 registry D-5）

| 级别 | 仓库 | 允许动作 |
|---|---|---|
| **禁商用** | `facebookresearch/egagent`（CC-BY-NC） | 只读论文与设计 |
| **无许可声明** | `longvideoagent/LongVideoAgent`、`HKUDS/VideoRAG`、`SalesforceAIResearch/ActiveVideoPerception` 等 | 只参考架构与评测协议 |
| **可借鉴** | MIT：`DeepVideoDiscovery`、`TimeSuite`、`LongVALE`；Apache-2.0：`VideoARM`、`VideoLucy`、`video-search-and-summarization`（VSS）、`m3-agent`；BSD-3：`MovieChat`、`MiniGPT4-video` | 可读源码并按本仓规范重写；**权重一律不入库** |
