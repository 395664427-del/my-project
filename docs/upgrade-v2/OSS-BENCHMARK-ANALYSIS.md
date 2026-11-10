# 开源长视频 Agent 对标分析

> **日期**：2026-11-09
> **目的**：深入研读 EGAgent / VideoDeepResearch / M3-Agent 三个开源项目的代码，提取可直接复用的架构、数据 schema、pipeline 和工具划分，对照本平台 012/032/033 spec 找差距。
> **方法**：直接读 GitHub 仓库源码（非二手综述），重点看 EGAgent 的 `langgraph_agent.py` 完整实现和 `prepare_datasources/` 离线 pipeline。

---

## 0. 一句话结论

**这三个项目走的路线和我们 032/033 spec 完全一致——先离线建结构化索引（实体图/帧向量/对白），再让 agent 用工具查询，而不是让 VLM 看完视频。** 我们不用从零发明任何数据结构，直接抄他们的 schema 和 pipeline，接上我们已有的证据链/预算/覆盖声明外壳，就是一个比他们更工程化的系统。

---

## 1. EGAgent（Meta FAIR, ACL 2026）——最值得抄的一个

**仓库**：`github.com/facebookresearch/egagent`（67 star，CC-BY-NC 4.0）
**验证场景**：EgoLife（7 天 × 8 小时可穿戴相机 ≈ 56 小时）、Video-MME-long（900 题）
**效果**：EgoLifeQA 57.5%，Video-MME-long 74.1%

### 1.1 离线 Pipeline（5 步，全部一次性跑完）

```
原始视频
  │
  ├─ Step 1: sample_videos_1fps.py
  │    1fps 抽帧（不是均匀抽，是每秒一帧，建视觉库）
  │
  ├─ Step 2: summarize_and_fuse_captions.py
  │    每 30 秒一个 clip，用 GPT-4.1 打 caption
  │    同时读 diarized audio transcript（pyannote 说话人分离）
  │    让 GPT-4.1 把 caption + transcript 融合成一段带时间戳的叙述
  │
  ├─ Step 3: create_entity_graph.py
  │    把融合后的叙述喂给 LLM，提取实体关系三元组
  │    输出 JSON：谁(source) --什么关系(rel)--> 谁/什么(target)，带 start_t/end_t
  │
  ├─ Step 4: create_db_entity_graph.py
  │    三元组建 SQLite 表，供在线 SQL 查询
  │
  └─ Step 5: create_db_visual_frames.py
       1fps 帧用 SigLIP 2 嵌入（1152 维），存 SQLite
       供在线文本→帧向量检索
```

**关键成本**：Step 5 在 EgoLife 上要 3 小时、40GB RAM + 2×RTX 4090。这是离线一次性成本，在线查询零 GPU。

### 1.2 实体图 Schema（直接抄）

这是最有价值的部分。他们的"实体场景图"不是图数据库，就是一张 SQLite 关系表：

```sql
entity_graph_table(
  id          INTEGER PRIMARY KEY,
  day         INTEGER,        -- 第几天（EgoLife 是多天视频）
  start_t     INTEGER,        -- 开始时间，如 13260970 = 13:26:09.70
  end_t       INTEGER,        -- 结束时间
  transcript  TEXT,           -- 这段时间说了什么
  source_id   TEXT,           -- 源实体名，如 "Jake", "Microwave", "Yard"
  source_type TEXT,           -- Person / Location / Object
  target_id   TEXT,           -- 目标实体名，如 "Phone", "Knife"
  target_type TEXT,           -- Person / Location / Object
  rel_type    TEXT            -- TALKS_TO / INTERACTS_WITH / MENTIONS / USES
)
```

**每条记录 = 一条带时间戳的三元组关系**。例如：
- `Jake (Person) --USES--> mobile phone (Object)` 在 13:26:09–13:26:15
- `Jake (Person) --TALKS_TO--> Sarah (Person)` 在 14:01:00–14:01:30

**对照我们 033 spec**：
| 033 spec 里的概念 | EGAgent 对应 |
|---|---|
| 实体时间线 | source_id + start_t/end_t 区间记录 |
| 持有关系 | `INTERACTS_WITH` + `USES` 关系 |
| 交接事件 | 没有专门建模，但可以从 `INTERACTS_WITH` 的时间区间重叠推出来 |
| 实例台账 | 没有（他们做的是 QA，不是计数） |
| 因果链 | 没有（他们做的是检索式 QA，不是叙事合成） |

**结论**：我们 spec 里的"实体时间线+持有关系"比他们更细，但他们的 schema 已经能回答"谁在什么时候和谁/什么互动过"。我们可以直接用这张表作为起点，再加 `holding_id` / `transfer_event` / `instance_id` 字段。

### 1.3 在线 Agent（LangGraph 状态机）

他们用 LangGraph 编排，核心节点：

```
START
  │
  ▼
planner_node ──→ 把问题拆成 ≤5 步，每步选工具(visual/audio/eg)
  │
  ▼
route_next_tool_node ──→ 从 remaining_tools 弹出下一个工具
  │
  ├─→ get_retrieval_params_sql ──→ LLM 把当前子任务改写成
  │                                  短文本查询词(≤3个) + 时间区间
  │                                  （用于 SigLIP 向量检索）
  │
  ├─→ retrieve_frames_sql ──→ 用文本 embedding 查 SQLite 帧库，
  │                            topk=50，返回帧文件路径列表
  │
  ├─→ analyze_retrieved_frames ──→ 把帧 base64 喂给 VLM，
  │                                 输出"这些帧和问题有什么关系"
  │                                 追加到 working_memory
  │
  ├─→ retrieve_transcripts ──→ LLM 从全量 transcript 里挑相关段落
  │                            追加到 working_memory
  │
  ├─→ [eg SQL 查询] ──→ LLM 生成 SQL（从最严格到逐步放松）
  │                      查 entity_graph_table，结果追加到 working_memory
  │
  ▼
grade_plan_completion ──→ Grader 判断"working memory 够回答了吗？"
  │                        yes → generate_answer
  │                        no  → 回到下一步 plan
  │
  ▼
generate_answer ──→ 从 working_memory 生成最终答案
```

### 1.4 三个工具的详细设计

#### 工具 1：visual search（帧检索）

```python
@tool
def frame_retriever_sql(start_t, end_t, selected_video, queries: list[str], topk=5):
    # 1. 把 queries 用 SigLIP 编码成文本 embedding (N_q, 1152)
    # 2. 在 SQLite 帧表里按 cosine 相似度搜索，带时间区间过滤
    # 3. 返回 topk 帧的文件路径（最多 MAX_FRAMES_FOR_MLLM 帧）
```

**关键设计**：
- 查询词由 LLM 改写为"短、具体、无歧义"（CLIP 对短词效果好）
- 禁止用人名（CLIP 没见过训练集里的人名）
- 时间区间由 LLM 判断"大概在什么时候搜"，不确定就搜全片
- 返回的是**帧文件路径**，不是描述；描述由后续 `analyze_retrieved_frames` 节点用 VLM 生成

#### 工具 2：audio transcript search（对白检索）

两种模式：
- **LLM 模式**：把全量 transcript 喂给 GPT-4.1，让它挑相关段落（慢但准）
- **BM25 模式**：先用 LLM 生成关键词，BM25 词法检索，再让 LLM 判断相关性（快）

#### 工具 3：entity graph SQL search（实体图查询）——最精彩的部分

**LLM 写 SQL， progressively relax：**

```
规则：
1. 从最严格的过滤开始
2. 没结果就逐步放松，顺序：
   (a) 严格：精确时间 + 精确 source_id + 精确 target_id + 精确 rel_type
   (b) 放松时间：同上但不限时间区间
   (c) 放松实体：source/target 用 LIKE 模糊匹配
   (d) 放松关系：只按实体查，不限 rel_type
3. 禁止 SELECT transcript（先查结构，最后才看原文）
4. 禁止幻觉实体名，用 LIKE 模糊匹配建议候选
```

**这个设计直接回答了我们 033 spec 里"agent 怎么查实体时间线"的问题**——不是让 agent 自由发挥，是让它写 SQL 查表，而且有一套"严格→放松"的降级策略。

### 1.5 Grader（早停判断）

```python
class GradePlanCompletion:
    binary_score: str  # yes/no

# 提示词核心：
# "只有当 working memory 已经包含回答问题所需的全部信息时才答 yes"
# "以下情况必须答 no：还缺名字/时间/实体/关系；证据不完整；
#  还有 plan step 没跑；不确定时答 no，继续搜更安全"
```

**这就是我们 032 spec 里"判定：充分/不充分/冲突/前提不成立"四态的简化版**。他们只做了二值（够了/不够），我们做了四态更细。

### 1.6 和我们架构的逐模块对比

| 模块 | EGAgent | 我们（032/033） | 谁更好 |
|---|---|---|---|
| **编排框架** | LangGraph 状态机 | 自写 loop/（state + transitions + governor） | 我们更可控；他们更快搭起来 |
| **规划** | Planner 一次拆 ≤5 步，静态执行 | Planner 动态修订（revise/add/close） | 我们更灵活 |
| **工具数** | 3 个（visual/audio/eg） | 12+1 个（scan/focus/zoom/track/measure/...） | 我们更全；他们的 3 个覆盖了 80% 场景 |
| **实体图** | SQLite 一张关系表，LLM 写 SQL | spec 里的实体时间线+持有关系+交接事件+实例台账 | 我们更细；他们的 schema 可以直接抄 |
| **视觉检索** | SigLIP 2 1fps 帧库 | embeddinggemma-2 已建（004），但 loop 里 index=None | 我们已有底座，差一行接线 |
| **音频** | pyannote diarization + Whisper transcript | 完全没有（032 主动移出关键路径） | **他们强，我们缺** |
| **覆盖声明** | 无 | 六分区覆盖（视觉细看/已测量/仅索引/抽样/未看/失败） | **我们强，是护城河** |
| **证据三元组** | 无（MCQ 选择题，不需要证据帧） | 帧区间+测量值+模型原话 | **我们强** |
| **诚实降级** | 无（搜不到就蒙答案） | 预算断路器+失败即取证失败+未看必须声明 | **我们强** |
| **预算控制** | MAX_PLANNING_STEPS=5，token 记账 | 四维软预算+扩张审计+租户配额 | 我们更工程化 |
| **复核** | 无（一个 agent 从头跑到尾） | 独立 Verifier 复核（033 FR-062..066） | 我们更强 |
| **多轮记忆** | 无（单次 QA） | L2 会话内记忆+L3 素材库 | 我们更强 |

---

## 2. VideoDeepResearch / VideoExplorer（人大 RUC-NLPIR）

**仓库**：`github.com/yhy-2000/VideoDeepResearch`（155 star）
**路线**：纯文本 reasoning LLM（DeepSeek-R1 类）+ 模块化多模态工具，不训练视频模型

### 2.1 和 EGAgent 的区别

| | EGAgent | VideoDeepResearch |
|---|---|---|
| 谁做规划 | GPT-4.1/Gemini | 纯文本 LRM（不看画面） |
| 视觉怎么看 | SigLIP 检索帧 → VLM 分析 | LanguageBind 多模态检索器 + 视觉感知器 |
| 实体图 | SQLite 三元组表 | 没有，靠工具动态探索 |
| 离线建索引 | 重（3 小时 GPU） | 轻（只抽 dense frames） |
| 适合场景 | 长时程（小时/天） | 中长视频（分钟级） |

### 2.2 核心循环

```
1. Formulates a sub-question  （拆子问题）
2. Locates the relevant moments  （检索定位）
3. Performs task-oriented perception  （细看）
4. Repeats until answer
```

**和我们 032 的"定位→观察→链接→充分性评估"四步循环几乎一模一样。**

### 2.3 可借鉴点

- **LanguageBind 检索器**：他们用一个统一的多模态 embedding 空间（文本/图像/视频帧），比我们单独的 CLIP/SigLIP 更紧凑。
- **训练数据构造**：他们公开了 7K SFT + 2K DPO 的轨迹数据集（HuggingFace `avery00/VideoExplorer-Dataset`），可以直接用来做我们的评测集种子。
- **工具划分**：retriever（找候选）vs perceiver（看具体帧）的二分法，比我们的 scan/focus/zoom 更清晰。

---

## 3. M3-Agent（字节 Seed, ICLR 2026）

**仓库**：`github.com/bytedance-seed/m3-agent`（1.5k star，Apache 2.0）
**路线**：实体中心的多模态记忆图，在线构建

### 3.1 架构

两个并行进程：
- **Memorization（记忆构建）**：把视频切成 30 秒片段，用 M3-Agent-Memorization 模型生成 episodic + semantic memory，组织成**实体中心的多模态图**
- **Control（控制/问答）**：根据用户指令，多轮 think + retrieve from memory graph

### 3.2 离线索引 pipeline

```
视频 → 切成 30 秒片段
  → Face Detection（人脸检测）
  → Speaker Diarization（说话人分离，用 speakerlab + ERes2Net）
  → M3-Agent-Memorization 模型：
       对每个 30 秒片段生成 caption + 实体 ID + 关系
  → 合成 Memory Graph（.pkl 文件）
```

### 3.3 可借鉴点

- **实体中心记忆图**：和 EGAgent 的 entity graph 思路一致，但 M3-Agent 用模型端到端生成，不需要 GPT-4.1 两步走。
- **M3-Bench 评测集**：100 个机器人第一视角视频 + 920 个 web 视频，带 QA 对。可以直接下载来做我们的评测起点。
- **Face Detection + Diarization 现成工具链**：他们用的 speakerlab + ERes2Net 是开源的，可以直接用。

---

## 4. 我们该抄什么、怎么抄

### 4.1 直接抄 Pipeline（离线索引层）

| 步骤 | EGAgent/M3-Agent 做法 | 我们怎么接 |
|---|---|---|
| **1fps 抽帧** | ffmpeg 抽帧 | 我们已有 ffmpeg 封装 |
| **人脸检测** | M3-Agent 用开源 face detector | 接 RetinaFace，输出人脸 bbox + embedding |
| **说话人分离** | pyannote / speakerlab | 接 pyannote.audio，输出"谁在什么时候说话" |
| **ASR 转写** | Whisper / faster-whisper | 接 faster-whisper，输出词级时间戳 |
| **每 30 秒 caption** | GPT-4.1 / M3-Agent-Memorization | 用我们的视觉档案（Deepseek-VL/GLM-VL），每 30 秒打一段 caption |
| **实体关系提取** | LLM 从 caption+transcript 提取三元组 | 同一个 VLM，用结构化输出 schema（source/rel/target/start_t/end_t） |
| **建 SQLite 表** | create_db_entity_graph.py | 直接照抄他们的表 schema |
| **帧向量嵌入** | SigLIP 2 1152 维 | 我们已有 embeddinggemma-2 768 维，直接用 |

**总工作量**：这套 pipeline 大约 2-3 周（一个人），大部分是调通现成开源工具，不需要自己写算法。

### 4.2 直接抄 Schema（实体图）

把 EGAgent 的 `entity_graph_table` 作为我们 `035-narrative-film` spec 的起点：

```sql
-- 基础版（照抄 EGAgent）
CREATE TABLE entity_relations (
  id          INTEGER PRIMARY KEY,
  start_t     REAL,           -- 秒
  end_t       REAL,
  transcript  TEXT,
  source_id   TEXT,           -- 实体名，如 "role_001"
  source_type TEXT,           -- Person/Location/Object
  target_id   TEXT,
  target_type TEXT,
  rel_type    TEXT,           -- TALKS_TO/INTERACTS_WITH/USES/MENTIONS
  evidence_frames TEXT         -- 我们加的：证据帧路径
);

-- 扩展版（我们 033 spec 的额外要求）
-- 加 holding_id / transfer_event / instance_id / measurement 字段
```

### 4.3 直接抄工具划分（在线 agent）

EGAgent 的三个工具，对应我们的原语：

| EGAgent 工具 | 我们的原语 | 差距 |
|---|---|---|
| `frame_retriever_sql`（SigLIP 检索帧） | `skim`（但 index=None 没接） | **一行接线**：把 SegmentIndexAdapter 注入 RealPorts |
| audio transcript search | `search_speech`（missing） | 接 pyannote + Whisper 后实现 |
| entity graph SQL search | **没有对应原语** | **新增 `query_entity_graph(sql)` 原语** |
| analyze_retrieved_frames（VLM 看帧） | `focus` | 已有 |

**关键发现**：EGAgent 的"LLM 写 SQL 查实体图"这个设计，比我们 033 spec 里设想的"实体时间线查询"更简单也更实用。不需要图数据库，SQLite 一张表 + LLM 写 SQL 就够了。

### 4.4 我们比他们强的地方（护城河，别丢）

| 能力 | EGAgent/M3-Agent | 我们 |
|---|---|---|
| 证据三元组（帧+测量+原话） | 无 | 有（宪法 Principle I） |
| 六分区覆盖声明 | 无 | 有（033 FR-107） |
| 诚实降级（失败≠未发现） | 无 | 有（宪法 Principle V） |
| 预算断路器+成本记账 | 只有 token 数 | 四维软预算+扩张审计 |
| 独立 Verifier 复核 | 无 | 有（033 FR-062） |
| 多轮会话记忆 | 无 | L2+L3 |
| 双语 | 英文 only | 中英双语 |
| 租户隔离 | 无 | 有 |

**这些是我们的工程化优势，学术原型没有。** 把他们的离线索引 pipeline 拿过来，包上我们这层壳，就是一个能进客户流程的系统。

---

## 5. 对电影方向的具体施工建议

### 5.1 PoC（1 周）

1. 找一部公版电影（《大都会》1927，133 分钟，无版权问题）
2. 跑通离线 pipeline：
   - ffmpeg 抽 1fps 帧
   - faster-whisper 转字幕（这部片有原生字幕更好）
   - pyannote diarization
   - RetinaFace 检测人脸 + ArcFace embedding + DBSCAN 聚类 → 得到 "role_001/002..."
   - 每 30 秒用 VLM 打 caption
   - LLM 从 caption+transcript 提取三元组建 SQLite 表
3. 在线用 EGAgent 那套 Planner→Router→3 工具→Grader 的循环，回答 10 个问题：
   - 主角第一次出场是几分几秒？
   - 主角和反派共出现了几次？
   - 谁在最后 10 分钟出现了？
4. 看跑通率和成本

### 5.2 垂直切片（2 周）

在 PoC 基础上：
- 把实体图查询接进我们的 loop/ 作为新原语 `query_entity_graph`
- 把帧检索接进 `skim`（修 index=None）
- 前端加一个简单时间轴，显示实体关系记录
- 跑通"给一部电影 → 输出主角时间线 + 人物共现矩阵"

### 5.3 不要做的事

- ❌ 不要自己训练视频模型（EGAgent/M3-Agent 都没这么做，用 GPT-4.1 打 caption 就够了）
- ❌ 不要用图数据库（SQLite 一张关系表就够，EGAgent 验证过）
- ❌ 不要让 VLM 逐窗口看完整部电影（离线 caption + 在线查询，不是在线看片）
- ❌ 不要一上来就做 2 小时，先跑通 10 分钟片段

---

## 6. 关键认知纠正

### 6.1 "电影能看，安防/交通就能做"——反过来才对

EGAgent 在 56 小时可穿戴视频（镜头乱晃、人在动、没有固定机位）上跑通了。**固定机位监控比这简单一个数量级**：
- 不需要镜头切分（机位不动）
- 不需要人脸 re-ID（目标是人/车，YOLOX 直接检测）
- 不需要 ASR（监控没声音）
- 背景差/光流免费信号更可靠

**结论**：电影方向跑通后，安防/交通/救火场景是降维打击，不是更高难度。

### 6.2 "我们 spec 里设计的实体时间线比 EGAgent 复杂"——但复杂不等于对

EGAgent 用一张 SQLite 表 + LLM 写 SQL，在 56 小时视频上达到 57.5%。我们 spec 里设计的"实体时间线+持有关系+交接事件+实例台账"四个对象，理论上更精细，但：
- 我们没有在任何真实视频上跑过
- EGAgent 已经验证了"简单 schema + LLM SQL"能 work
- **建议**：先照 EGAgent 的简单 schema 跑通，再按真实失败加字段。不要先建四个对象再发现根本用不上。

### 6.3 "离线建索引是一次性成本"——这是关键

EGAgent 花 3 小时 GPU 建索引，但在线查询是毫秒级 SQLite + 少量 GPT-4.1 调用。**这个"离线重、在线轻"的模式是长视频 agent 能跑通的核心**。我们现在 spec 里想做"在线增量建索引"（视频上传时就建），方向对，但不要指望在线实时建出实体图——那是离线批处理的活。

---

## 7. 参考仓库与资源

| 项目 | 仓库 | 许可证 | 直接用什么 |
|---|---|---|---|
| EGAgent | github.com/facebookresearch/egagent | CC-BY-NC 4.0 | 实体图 schema、3 工具设计、离线 pipeline |
| VideoDeepResearch | github.com/yhy-2000/VideoDeepResearch | 学术 | 训练数据集（HuggingFace avery00/VideoExplorer-Dataset） |
| M3-Agent | github.com/bytedance-seed/m3-agent | Apache 2.0 | Face Detection + Diarization 工具链、M3-Bench 评测集 |
| StoryTeller | arXiv 2411.07076（未开源代码） | — | 音画角色识别 pipeline 设计参考 |
| MMCTAgent | Microsoft Research / AutoGen | MIT | Planner-Critic 架构参考 |
| GROVE | github.com/SitongGong/GROVE | 开源 | 时间分层记忆设计 |
| MovieUN | github.com/yuezih/MovieUN | 学术 | 电影理解数据集 + 演员照片作为外部知识的做法 |
