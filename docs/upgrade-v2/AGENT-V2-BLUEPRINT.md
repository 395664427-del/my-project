# 视频理解 Agent 2.0 蓝图

**从「流水线 + 预算表」到「有身份的勘查员」**

> 输入：《视频理解 Agent 技术地图 · 2026.11》（23 篇论文 + 1 篇综述 + 6 个仓库）
> 输出：对本仓库 `九问百目 Panoptes` 的一次结构性改造方案
> 日期：2026-11-09 · 口径：代码事实以 `file:line` 为准；文档/单样本数字一律标注；估算单独标注

---

## 0. 一页速览

**一句话结论**：你想要的「agent 带角色、像人一样认真看视频」，不是把提示词写得更好，而是要把现在**"谁决定看哪一帧"的权力从代码还给模型**——同时给模型一副真正的眼睛（离线证据基座）、一本真正的账（结构化记忆）和一个真正的刹车（可见预算而不是静默硬墙）。

**六个必须同时成立的事实**（缺一个都做不成）：

1. **今天没有任何一个入口能让 agent 看完一个视频。** 对话路径单轮最多 3 次取证（`agent_runtime.py:277`），每次最多 12 帧（`eyes.py:84`），每次窗口被钳到 6–12 秒（`eyes_tools.py:188-190`）。任意长度视频，单轮上限 ≈ **36 帧 / 36 秒**。
2. **"全片粗看"在对话里物理上做不到。** `scan(0, 180)` 会被 `clamp_window` 静默截断成 `scan(0, 6)`，模型看到的备注只是一个字符串字段。文档里最基础的原语 `overview`，在我们这里是不存在的。
3. **五个原语只有 2 个。** 精看（focus/zoom/dense）有，时间戳绑定有；**候选窗口检索（skim）、跨镜头实体（track/ReID）、由细回粗（ascend）三个没有**。文档第 4.7 节点名说"缺 ascend 是主流 agent 的普遍缺陷"——我们正是那个缺陷。
4. **"角色"目前是一段工具卫生提示词。** `assistant@1.1`（`agent_runtime.py:1126-1197`）10 条固定规则里 8 条是卫生（不编造、不写操作、不漏密钥、格式），**没有一条要求把结论绑到时间戳**；六段式里【Toolkit】整段缺失，【State】只是一段被截断的对话历史。
5. **"记忆"是一张表 + 一个整片字符串。** 每次运行结束写一条 `memory_summaries`（整片 0–duration，`controller.py:1076-1107`），召回靠词重叠（`evidence/memory.py:349`）。没有 events 表、没有 entities 表、没有任何压缩或删除。文档第 6.2 节论证的"只追加必然崩"，我们正在经历。
6. **离线基座基本为空。** 没有分镜（shot detection）、没有 ASR、没有镜头级字幕、没有物体记忆。现有的是 2fps 帧差分段（`free_segment_v1`）+ CLIP/EmbeddingGemma 向量。所以 agent 每次提问都在**重新看片**，而不是**查一个已经看过一遍的人的记忆**。

**目标形态一句话**：

> 一个**身份**（勘查员 / 复核员 / 细查员 / 建档员 / 撰稿员 / 调度员）
> + 一套**原语**（12 个，覆盖 overview / skim / focus / track / measure / read / transcript / revisit / ascend / verify / answer / run_recipe）
> + 四层**记忆**（目录 / 事件 / 观测 / 帧）
> + 一个**模型驱动、无轮次硬上限**的勘查循环
> + 五个**可度量**的"认真度"指标。

**关于"不要带任何边界"**——这句话我是照字面执行的，但要拆成三类，否则会做出一个会说谎的系统：

| 类别 | 今天的样子 | 2.0 应该的样子 |
|---|---|---|
| **硬墙（静默截断）** | 3 次取证 / 12 帧 / 6–12 秒窗口 / 3 轮 / 120 帧 / 6 迭代 / 130 秒。模型不知道、用户看不见 | **全部拆除**，换成下面第二类 |
| **软治理（可见预算）** | 无 | 预算 = `{tokens, wall_s, cpu_s, frames}`，**模型可见、用户可见**；用到 80% 时模型必须显式选「收尾」或「申请扩张 + 理由」；扩张写进 trace 并显示在界面 |
| **认识论纪律** | 部分有（深推理有闸门，对话没有） | **全部保留并前移**：证据绑定、测量优先、覆盖声明、诚实降级、双语 |

> 真正的"无边界"不是"看无限多"，而是**"不存在一个它自己不知道的上限"**。人也会说"这段我看过了，没问题"和"这里看不清，建议调原片"——那是能力，不是限制。

**路线**：6 个 spec（032–037），约 **13 人周**（2 人 ≈ 7 周）。前 2 周就能同时做到"看 12–18 秒的细节"和"看完 20 分钟不瞎"。

---

## 1. 这份文档读到了什么

### 1.1 23 篇收敛成一件事

文档第 1.2 节那句话是对的，而且比它写得更狠：**固定采样（均匀抽 64/128 帧塞进 VLM）的上限，不是"帧不够多"，是"抽帧策略在拿到问题之前就定死了"**。三个锁：采样与问题无关；分辨率与覆盖率互斥；一次性推理无法纠错。

所以 2024 年之后所有工作都在做同一件事——**把采样从预处理搬进推理循环**。综述给它起了名字：`Fixed Video Processing → Adaptive Evidence Control`（arXiv:2609.31713）。

这句话对我们意味着：我们现在把"看哪里"写进了 P1/P3 的窗口规划和 `locate.py` 的固定权重（`0.45 semantic + 0.25 event_hit + 0.20 motion + 0.10 prior`，`locate.py:19-24`）。**这正是被这篇文献判死刑的那个范式**，只是换了个位置。

### 1.2 可以直接搬的 9 个设计（按"搬过来就有用"排序）

| # | 设计 | 出处 | 搬过来解决我们什么问题 |
|---|---|---|---|
| 1 | **六段式 system prompt**：Role / Environment / State / Workflow / Toolkit / Rules | VideoSeek §4.1 | 今天的提示词是"10 条卫生规则"，不是身份。换了之后模型第一次知道"我是什么角色、我手里有什么、我看过什么、我怎么推进" |
| 2 | **三个粒度就够**：全片 / 区间 / 片段 | VideoSeek、DVD | 我们只有"片段"（6–12 秒窗口），缺全片和区间 |
| 3 | **skim 返回候选窗口，不是帧** | VideoSeek、DVD Clip Search | 我们的 `scan` 返回帧，模型只能靠看图猜时间；候选窗口才是"拖进度条" |
| 4 | **三张结构化记忆表**：events / entities / observations | VideoAgent-Memory、DoraemonGPT | 我们只有 observations（且无 thought/action 列），没有 events/entities |
| 5 | **每 N 步重写记忆，删掉被证伪的假设** | VideoLoop §6.2 | 我们只追加、从不压缩（`retention.py` 只软删任务/视频） |
| 6 | **必须有"细→粗"的回退原语** | VideoSearchTree §4.7 | 我们只有粗→细（crop），早早期错了就再也出不来 |
| 7 | **六段式里把"证据充分性自检"放在 workflow 第一步** | VideoSeek | 我们的"够不够"逻辑只在深推理里（`assess.py`），对话路径没有 |
| 8 | **角色 = 提示词，不是模型**（同一模型四份 system prompt） | VideoMind §4.8 | 我们不必训四个模型就能拿到大部分收益；成本几乎为零 |
| 9 | **混合栈分工：CV 做测量、小模型做批标、大模型做裁决** | §1.4 / §8.6 | 我们的分工其实对（宪法 III 已写），但**小模型批标这一层根本没建**——没有镜头字幕，大模型只能自己看 |

### 1.3 文档里我认为最被低估的三条

1. **第 8.2 节的"Rules"里有一条：「同一区间不得连续调用 skim 两次」。** 文档说这是实测中最常见的失败模式。我们今天的对话循环**完全没有窗口记忆**（`agent_runtime.py:273` 附近只有计数，没有 `seen_windows`），3 次调用可以全部打在同一个区间。
2. **第 7.2 节的"帧效率"**：VideoSeek 用 92 帧赢 384 帧。这不是省钱技巧，是**准确率手段**——大模型被无关帧稀释注意力。我们今天把"少看"当成成本妥协，其实它是质量来源。
3. **第 8.7 节那笔算术**：1 小时视频分层策略 ≈ 1500 帧，<8% 进大模型，是均匀 2fps 的 1/70。**这直接给出了我们长视频路线的可行性证明**，而我们现在 468 秒的视频就要 137–248 次调用、32.8–60.4 万输入 token（`var/tasks/task_0773cc*`、`task_3b814a*`）。

---

## 2. 我们今天的真实位置

> 这一节只写能在代码里指到的东西。所有结论都有 `file:line`，详细版本见 `docs/upgrade-v2/recon/01–04`。

### 2.1 四个循环，没有一个是"勘查"

| 引擎 | 谁能进 | 谁决定下一步 | 上界 | 判断 |
|---|---|---|---|---|
| 确定性 A2 | 默认 | **没人**，`_a2_frame_plan` 按片长算 6–40 帧（`core.py:219-225`） | 2 次调用 | 不是 agent，是一次性抽样 |
| openjiuwen ReAct | **只有** `mode=auto` + 单视频 + 有视觉 + 命中「开放问题/看细节/点名秒数」之一（`core.py:695-713`） | 模型 | 3 次取证 / 12 帧/次 / 6 迭代 / 130 秒 | 唯一真 agent，但被削到只能看 36 秒 |
| ReasoningController | `mode=deep` | **`locate.py` 的固定加权评分器**，模型只在每轮提一个 ≤3 步的取证计划（`plan_tools.py`） | 3 轮 / 120 帧 / 12 次视觉 | 是"带模型顾问的调度器"，不是 agent |
| P2 Opsis | 管线内部 | 模型（`agent_stage.decide_p2`） | 6 次工具调用 | 只做候选三选一，不能选窗口 |

**最讽刺的一条**：`mode=deep` **永远不进 ReAct**（`core.py:700-701`）；`mode=auto` 是唯一进入 ReAct 的路径。所以"统一 ReAct 循环"（spec 024 的标题）实际上是一个很窄的 A2 子分支。用户点「深度推理」，拿到的反而是一个代码驱动的状态机。

**另一个被高估的资产**：`capabilities/nodes.py` 声明了 **16** 个节点，`node_adapters.py` 只注册了 **11** 个 handler。没有 handler 的 5 个是 `l0.motion`、`detect.objects`、`measure.gap`、`agent.inspect_window`、`human.confirm`——它们可以被画进 Playbook、可以通过校验、出现在能力目录里，执行时只返回 `handler_unavailable`。`AGENTS.md` 写的"22 节点"在代码里没有对应物（我按描述符与 handler 注册表逐个点过）。

### 2.2 三道静默硬墙

| 墙 | 值 | 位置 | 后果 |
|---|---|---|---|
| 取证次数 | **3** | `agent_runtime.py:277` 一个 `if`，无配置项 | 3 次 × 12 帧 = 36 帧 |
| 每次帧数 | **12** | `eyes.py:84,119,143` 的默认参数，调用点全部不传 | 3 秒窗口 = 4fps；12 秒窗口 = 1fps（低于自家 `assess.py:73-81` 对"秒级结论"要求的 1fps 门槛） |
| 场景窗口 | **6 / 8 / 8 / 12 秒** | `eyes_tools.py:57-92`，强制于 `:188-190` | `scan(0,180)` → `scan(0,6)`，**全片粗看在对话里不存在** |

这三条加起来的直接后果：**不管视频多长，一轮对话最多认真看 36 秒**。20 分钟的视频等于只看 3%。而系统给用户的回答里，只会有一句"本次只观察了 N 个指定帧"。

### 2.3 五原语只有 2 个

| 原语 | 状态 | 证据 |
|---|---|---|
| overview / 全片粗看 | **残缺** | 有 `scan`（`eyes.py:84`），但被强制截断到 6–12 秒 |
| skim → 候选窗口 | **缺失** | 最接近的是 `locate.locate`（`locate.py:250-315`），但它是代码内部打分器，吃 `question` 不吃模型给的 query，**从不暴露为工具** |
| focus / 放大 / 逐帧 | **有** | `zoom`（`eyes.py:119`，裁切+≤2.5×）、`dense_frames`（`eyes.py:143`，4–12fps） |
| track / 实体一致性 | **缺失** | `observe.py:206-219` 的 observation 只有 `call_id`，没有 `track_id`；`identity_ambiguous` 硬编码 `False`（`controller.py:375`）；数据库没有 entities 表 |
| revisit / **由细回粗** | **缺失** | `revisit_reason` 是一个永远是 `None` 的字段（`locate.py:193`、`trace_v2.py:24`）。全文没有 ascend/widen 分支 |
| answer + 时间戳 | **有（但只有深推理有闸门）** | `eyes.meta_line`（`eyes.py:341-370`）、`TimeAssertion`（`trace_v2.py:100-110`）；但 `answer_gate.py` 只被深推理调用（`controller.py:553`），对话路径没有 |

### 2.4 身份 = 一段工具卫生提示词

`assistant@1.1` 逐段对照六段式（`agent_runtime.py:1166-1197`，中文 938 字、英文 2428 字）：

| 六段 | 状态 | 缺什么 |
|---|---|---|
| 【Role】 | **半有**：只有一句"你是平台内的 ReAct 助手" | 没有"现场勘查员"的身份、没有认识论立场（宁可说"不确定"也不要猜）、没有"我对证据负责" |
| 【Environment】 | **隐性**：只有"工具返回的事实是唯一实时信息" | 没有时长、没有 fps/分辨率、没有场景域、**没有字幕**（ASR 声明"未接入"）、没有工具清单 |
| 【State】 | **隐性**：一段被截断到 8 条/6000 字的对话历史 | 没有 (thought, action, observation) 账本，没有"行动前先读"，没有"不得重看同一段" |
| 【Workflow】 | **隐性**：只有规则 11/13 两句话 | 没有充分性自检、没有"观察并入记忆"、没有给模型看 max_steps |
| 【Toolkit】 | **整段缺失** | 工具语义只存在于英文 function schema 里；连 `ToolSpec.boundary`（"我不能做什么"）都在上线前被丢掉了（`agent_runtime.py:43` 只投影 `description`） |
| 【Rules】 | **半有，但选错了 10 条** | 10 条里 8 条是卫生；**没有一条要求结论绑时间戳**，没有一条禁止重复扫同一区间，没有一条把推理与答案分开 |

加一条成本上的观察：**没有任何 prompt caching**（全仓 0 命中 `cache_control|prompt_cache`），而整段系统提示是一根 f-string，历史还被塞在同一个字符串末尾（`:1196-1197`）。所以每一轮都在重复付费。

### 2.5 记忆 = 一张表 + 一个整片字符串

| 参考设计要的 | 我们有的 | 差距 |
|---|---|---|
| `events(id,start,end,subjects,action,place,confidence,evidence_frames)` | 只有管线产出的 `events.json`（任务级），没有可查询的 events 表 | 追问"4.3 秒发生了什么"无法从记忆回答 |
| `entities(entity_id,name,first_frame,track,appearance_vector)` | **不存在** | 无法回答"是不是同一辆车"，无法做实体级干扰测试 |
| `observations(step,thought,action,observation,t)` | `observations` 表存在，但**没有 thought/action 列** | 无法复盘"它为什么看这里" |
| 每 N 步压缩、删掉被证伪假设 | **只追加，从不压缩/删除** | 8 次运行 = 8 条整片字符串，全被召回，按词重叠排序 |

最要命的一点：`_write_memory` 写的是**一次运行的整片结论**，`scope_time={0, duration}`，并明确标注为不可引用（`memory.py:221`）。也就是说——**记忆里没有"事件"这个粒度**。文档第 8.4 节要的三张表，我们只有半张。

### 2.6 离线基座是空的

| 文档要求（§8.3） | 我们的状态 |
|---|---|
| 分镜 PySceneDetect | **NOT FOUND**（全仓无 shot/scene detection） |
| ASR Whisper（词级时间戳） | **未接入**，能力目录里诚实标注 `health="unavailable"`（`capabilities/registry.py:305-307`） |
| OCR PaddleOCR | 有，但**只在单帧工具里**（`read_frame_text`），没有进索引 |
| 画面描述（镜头级字幕） | **没有**；`index_records` 的帧标题直接写视频文件名，`text_norm=""` |
| 实体记忆（检测+跟踪+ReID） | 有跟踪器（`perception/mot.py`），但**不在 agent 循环里**，也没有外观向量 |
| 语义检索 | **有且不错**：`embeddinggemma-2` 768 维 + 词法/视觉 RRF |

翻译成一句人话：**我们没有"看一遍就记住"的能力，只有"每次重新看"的能力。** 这就是为什么长视频在我们这里是不可行的——成本随片长二次爆炸，而且看完也留不下东西。

### 2.7 评测：五个"认真度"指标缺三个

| 文档指标（§7.2） | 我们 |
|---|---|
| 帧效率（答对一题消耗多少帧） | **NOT FOUND** |
| 工具调用步数 | 只有原始计数（`scripts/eval_evidence_loop.py:113`），没有指标化 |
| 证据正确率（引用的时间戳是否真的支持结论） | **NOT FOUND**；而且 `citation_rate` 是**同义反复**——它统计的 `accessible` 在生产代码里硬编码为 `True`（`citations.py:17`），真正的解析器 `store.py:284-300` 只有测试在调 |
| 抗干扰性（90% 无关片段） | **NOT FOUND** |
| 自纠正率 | 有机制（`reasoning_corrections`），**没有率** |

更要说清楚的是：**本仓库唯一一次真实的端到端事件级测量，结果是 0/5**（2026-10-20，5 段种子视频，`specs/002-agent-runtime/validation-2026-10-20.md:25-33`），此后所有"100%"都是**窗口级 GT**（4 例 + 23 例），而且 gold 来自平台自己已确认的报告。`dr_v1` 60 题里 **56 题期望"无法确定"**——这套评测是"拒答就能过"的。

这不是骂人，是提醒：**我们要做的改动，必须配一套能测出改动的评测，否则"提升"无法被证明。**

### 2.8 成本真相（这一节会改变优先级）

从 76 份真实 `run_log.json` 汇总出来的三条：

1. **墙钟的主项是零 token 的本地测量。** 42.58 秒视频官方跑 507 秒，其中 P3∥P4 = 436.6 秒，**86%**。想让 agent"看得更认真还更快"，省 token 没用，**必须缩小 P4 的测量范围**。
2. **长视频是二次爆炸。** 468 秒视频：137–248 次真实调用、**32.8–60.4 万输入 token**、879–1246 秒。对比 42.58 秒：5 次调用、9758 token。时长 11 倍 → 调用 27–50 倍 → token 34–62 倍。
3. **缓存让同一视频的 e2e 差 26 倍**（20.4 秒 vs 530 秒），而缓存键含 `prompt_version`（`window_call.py:80-92`）。**这意味着我们改提示词的当天，所有线上缓存作废**——这件事必须排进迁移计划，不能当意外。

### 2.9 文档预言的 5 个失败模式，我们 5 个全中

这是整份分析里我最想让你看的一张表。文档 §8.8 列了 5 个典型症状，逐条对上来：

| # | 文档的失败模式 | 我们的同一病症 | 证据 |
|---|---|---|---|
| 1 | 反复扫同一段、不收尾 | 对话循环**没有窗口记忆**，3 次调用可全打在同一区间；反空转只在深推理里 | `controller.py:744-760` vs `agent_runtime.py:273` |
| 2 | 答案很流畅但没依据 | 对话路径**没有证据闸门**，只追加一句覆盖声明就出版；`zh=text, en=text` 原样落盘 | `core.py:733-761`；`answer_gate.py` 只服务深推理 |
| 3 | 早期定位错，后面全错 | 只有粗→细，**没有细→粗**；`revisit_reason` 永远是 `None` | `locate.py:193` |
| 4 | 看得很细但答非所问 | 问题分解（QuestionPlan）**只在深推理有**，对话循环没有分解步骤 | `question.py:160` |
| 5 | 同一物体认错 | 没有实体表、没有 ReID，`identity_ambiguous` 硬编码 `False` | `controller.py:375`；迁移里无 entities |

**一个系统同时中五条，说明问题不在调参，在骨架。**

---

## 3. 判断：不是模型不够聪明，是架构不允许它认真

### 3.1 三条结构性病灶

**病灶一：决策权分裂。**
"下一步看哪里"这件事，在四个地方被四拨人决定：`_a2_frame_plan`（按片长算）、`locate.py`（固定权重）、`roi_focus.should_focus`（关键词表）、`plan_tools`（模型，但只给建议）。**没有一个地方是"勘查员在决定"。** 所以加多少工具、多聪明的模型，都不会让它"像人"——因为它的手不归它指挥。

**病灶二：观测被预算切断在"窗口"这一层。**
`clamp_window` 把所有动作都压到 6–12 秒，等于**给 agent 装了望远镜但拆了广角镜**。文档说人的动作是"先拖着进度条扫一遍"——我们连拖进度条这个动作都没有。

**病灶三：记忆不承接。**
一次运行结束，写一条整片字符串；下一次提问，从零开始。所以"认真"无法累积。**人认真的前提是记得上次看到哪。**

### 3.2 一个反证

如果病灶是"模型不行"，那么把模型换强应该变好。但实测反过来：42.58 秒视频 `mode=deep` 用旗舰模型跑 50.4 秒，**仍然看不出 4.33 秒和 17.5 秒的接触**（AGENTS.md 024/026 段自述）；而 P4 的本地测量早就测到了 contact 1.75s / gap 0。**同一件事，"看"看不到，"测"测得到**——问题不在智力，在证据通道。

这条反证决定了 v2 的核心原则：**不是让大模型看更多，是让它在对的地方看，并且能拿到测量的数字。**

---

## 4. 目标架构 v2

### 4.0 一句话与分层

> **离线把视频变成"可检索的事实库"；在线让一个有身份、有记忆、有预算意识的勘查员在库里工作。**

```
┌─────────────────────────────────────────────────────────────┐
│ L7 评测  frame efficiency · tool steps · evidence correctness│
│           interference · self-correction   （5 指标 + gt_v4）│
├─────────────────────────────────────────────────────────────┤
│ L6 编排  单视频 → 长视频(≥15min) → 多视频/dossier → 在线(017) │
├─────────────────────────────────────────────────────────────┤
│ L5 复核  verifier（只读证据，不看推理链）→ 三态 + 原话        │
├─────────────────────────────────────────────────────────────┤
│ L4 记忆  目录 / 事件 / 观测 / 帧   四层 + 压缩 + 跨轮状态      │
├─────────────────────────────────────────────────────────────┤
│ L3 原语  12 个工具（下表）                                    │
├─────────────────────────────────────────────────────────────┤
│ L2 循环  AnalystLoop：模型决定 → 执行 → 并入 → 自检 → 停止    │
├─────────────────────────────────────────────────────────────┤
│ L1 身份  6 角色 × 五元组（提示词/工具子集/停止判据/契约/档位） │
├─────────────────────────────────────────────────────────────┤
│ L0 基座  分镜 → ASR → OCR → 镜头字幕 → 实体 → 向量 → 事件目录  │
└─────────────────────────────────────────────────────────────┘
```

**最重要的一条架构决定**：**P0–P6 从"主线"降级为"一个 Recipe / 一个工具"**（`run_pipeline(pack, scope)`）。它继续存在、继续产出报告、继续被评测，但它不再是唯一的路径。主线是 `AnalystLoop`。

这不是推倒重来。`pipeline/` 的 26 个文件、`perception/` 的 19 个文件全部保留，只是**从"传送带"变成"工具箱"**（recon 04 给了 10 个解耦动作，第 1 条 `pipeline/stages.py` 门面就是切口）。

### 4.1 L0 离线证据基座

**目标**：视频入库时做一次"贵但只做一次"的事，之后所有提问都查它。

| 步骤 | 实现 | 产出 | 成本 |
|---|---|---|---|
| 分镜 | PySceneDetect（或 ffmpeg `select='gt(scene,0.3)'`）；失败退化到 `free_segment_v1` 的 2fps 帧差分段 | `shots[]`：`{shot_id, t0, t1, keyframes[]}` | 0 token，~0.5–2 s/分钟 |
| ASR | Whisper large-v3 / turbo，本地；词级时间戳 | `transcript[]`：`{t, text, words[]}` | 0 API token，CPU 5–8 min/小时 |
| OCR | 现有 PaddleOCR，按镜头 2–3 关键帧批跑 | `ocr[]`：`{shot_id, t, text}` | 0 API token |
| 镜头字幕 | **便宜 VLM**（7B 级）每镜头 3 帧 → 一句结构化描述（主体/动作/环境/可见文字） | `captions[]` | ≈120 次调用/小时，便宜档 |
| 实体 | 现有 YOLOX + ByteTracker + 外观向量（新增轻量 ReID 头或直接用 CLIP 特征） | `entities[]`：`{entity_id, cls, first_t, track[], appearance_vec}` | 0 token，CPU |
| 向量 | 现有 `embeddinggemma-2`，对镜头字幕 + ASR 段 + OCR 行建索引 | `index_records` 扩展 | 0 token |
| **事件目录** | 汇总成**可查询的目录**：镜头清单 + 每镜一句 + 实体清单 + 已建索引状态 | `catalog`（一条 API 就能拿到的结构） | 0 token |

**为什么这是最关键的一层**：文档 §8.7 的算术成立的前提就是它——只有"镜头级字幕"能把 7200 帧压成 ~120 条可检索文本，让大模型只看 60–100 帧。没有它，agent 只能在原始帧上穷举，无论预算多大都会爆。

**今天的缺口**：分镜、ASR、镜头字幕、实体四项全缺（§2.6）。这层是长视频路线的**唯一前提**，也是 6 个 spec 里工作量最大的一个（3–4 周）。

### 4.2 L1 身份层：角色 = 五元组

**角色不是一个称呼，是五样东西绑在一起**：

```
role = (system_prompt, tool_subset, stop_criteria, output_contract, model_tier)
```

六个角色：

| 角色 | 何时激活 | 提示词要点 | 工具子集 | 停止判据 | 档位 |
|---|---|---|---|---|---|
| **建档员** archivist | 离线建索引 | 只做客观描述，不推断因果、不下结论 | 无（批处理） | 全部镜头打完标 | 便宜 VLM |
| **调度员** dispatcher | 多视频 / 入口分诊 | 判断该问谁、要不要拆、要不要跑整条管线 | 只读目录与元数据 | 产出计划即停 | 中档 |
| **勘查员** investigator | **默认**：单视频分析 | 谨慎、证据优先、先粗后细、允许说"不确定"、结论必须指到秒 | 全部取证工具 | 充分性 + 边际收益 | 旗舰 |
| **细查员** examiner | 单窗口 / 单目标深挖 | 只看这一块，**禁止推断区域外** | focus / track / measure / read_text | 单窗口问题答完 | 中档 |
| **复核员** verifier | 结论落库前 | **只读证据包，不看推理链**；给三态 + 原话 | 无取证工具，只有证据 | 必出三态 | 旗舰（独立上下文） |
| **撰稿员** narrator | 出报告 | 结构化写作，**不得引入新事实** | 只读 findings | 章节齐全 | 中档 |

**六段式 system prompt（`investigator` 版，中文示意，实际用英文省 token）**：

```
【Role】你是一名现场勘查员。你不逐帧通读视频，而是像人一样：先粗看建立目录，
        再定点细看，遇到矛盾就回看或退到更粗的一层重新选路。
        你只回答有画面依据的问题；宁可说"这一段我看不清"，也不猜。
        你的每条结论必须指到具体时间点；指不到的结论不许写进正文。

【Environment】输入：视频（时长 {duration}，{fps}fps，{w}×{h}）、镜头目录 {n_shots} 条、
        可选字幕（{has_asr}）、已建索引（{index_state}）、用户问题。
        你可以调用的工具见 Toolkit；除此之外你没有信息来源。
        你没有看到的区间，回答里必须列出来。

【State】你的记忆是一串 (thought, action, observation) 账本，外加：
        · 已访问区间 [{visited}] —— 同一区间不得用同一工具再看一次，除非理由是"复核"
        · 已确认结论 [{findings}] / 已否证假设 [{falsified}] / 待回看标记 [{open}]
        每次行动前先读它。

【Workflow】1) 自检：现在的证据够回答吗？(够 → answer；不够 → 指出缺哪一段)
        2) 选一个工具补充；3) 把观察并入 State；
        4) 重复直到充分，或边际收益归零，或预算触顶；
        5) 收尾时必须给：结论 + 时间 + 看到什么 + 还看不清什么 + 未看区间。

【Toolkit】{逐个工具：语义 / 输入 / 成本 / 不能做什么}

【Rules】- 不确定时明说，不要猜；
        - 同一区间同一工具不得连调两次；
        - 答案必须绑定 ≥1 个时间戳证据；
        - 推理过程与最终答案分开输出；
        - 预算 {budget_left}，低于 20% 时必须选择"收尾"或"申请扩张+理由"。
```

**三个工程要点**：

1. **静态前缀必须稳定**，才能开 prompt caching。把六段（不含 State 动态部分）与工具 schema 做成稳定前缀，`State`/`history` 作为后续消息，而不是拼进同一个字符串末尾。
2. **`ToolSpec.boundary` 必须上线**。今天它被 `agent_runtime.py:43` 丢掉了——宪法 II 要求"工具必须说明它不能做什么"，纸面合规、线上丢失。
3. **场景包只注入词汇与判据，不注入流程**。今天 `pack.prompts` 是死的（`packs/builtin/manifests.py:100` 直接写成 `[]`）。v2 里 pack 提供：事件类型表、判据文本、领域词表、阈值；角色与流程是平台资产。

### 4.3 L2 勘查循环：AnalystLoop

**把两个循环合成一个。** 今天的 ReAct（对话）和 ReasoningController（deep）各有一套取证栈、两套提示词、两套预算——合并后只有一个引擎，`deep` 只是"预算档 + 允许的工具集"不同。

```python
state = InvestigationState(
    question, scope, catalog,
    visited=[], findings=[], falsified=[], open_questions=[],
    coverage={"touched": [], "untouched": [whole]},
    budget=Governor(tokens=..., wall_s=..., cpu_s=..., frames=...),  # 软预算，模型可见
)

while True:
    # 1) 充分性自检（不调工具，先想）
    suf = assess(state)          # sufficient | insufficient(where) | contradiction | premise_false
    if suf == sufficient:
        return answer_gate(state)            # 证据闸门：没证据就打回，不是标注

    # 2) 预算治理：到 80% 让模型自己选
    if state.budget.used_ratio > 0.8:
        choice = model.choose(["finish_with_gaps", "request_extension(why, how_much)"])
        if choice == finish_with_gaps:
            return answer_with_gaps(state)   # 必须列未看区间
        state.budget.extend(choice)          # 写 trace，UI 可见

    # 3) 模型决定动作
    act = model.decide(state)     # {op, args, why, expect, cost_hint}
    if act.op == "answer":
        return answer_gate(state)

    # 4) 反空转
    if violates_visited(act, state):
        state.warn("already_looked_here"); continue

    # 5) 执行并并入
    obs = execute(act)            # 永远返回 budget_left + coverage_delta
    state.merge(obs)

    # 6) 边际收益
    if state.no_new_evidence >= 2:
        state = ascend(state) or answer_with_gaps(state)   # 由细回粗，或诚实收尾
```

**与今天的 5 个差别**：

| 维度 | 今天 | v2 |
|---|---|---|
| 停止 | 轮次/帧数触顶（`for round in range(3)`） | **充分性 + 边际收益**；预算只是软治理 |
| 预算可见性 | 模型不知道剩多少 | 每次工具返回 `budget_left`，提示词里也有 |
| 反空转 | 只在深推理（`_novel_windows`） | 全循环 `visited` 账本，违规直接被拒 + 提示 |
| 回退 | 无 | `ascend(node)`：回到父窗口/粗粒度重新选路 |
| 复核 | 深推理末尾（`answer_gate`） | **独立 verifier 角色**，只读证据 |

**预算治理的量纲要改**：今天的预算是"调用次数"，而真实成本 86% 是 **CPU 分钟**（P3∥P4）。所以 Governor 必须是 `{tokens, wall_s, cpu_s, frames}` 四维，否则 agent 会为了省 1 次调用花 7 分钟。

### 4.4 L3 原语矩阵（12 个）

| # | 原语 | 语义 | 今天 | 动作 | 成本 |
|---|---|---|---|---|---|
| 1 | `catalog(scope)` | 全片事件目录：镜头清单 + 每镜一句 + 实体清单 | **无** | 新增（依赖 L0） | 0 token |
| 2 | `skim(t0,t1,query)` → `windows[]` | 在区间内找候选时刻（"拖进度条"） | `locate.py` 内部有，**未暴露** | 暴露 + 支持自然语言 query | 0 token（词法/向量/运动） |
| 3 | `overview(0,duration)` | 全片稀疏抽样 | 有，但被钳到 6–12 秒 | **豁免 clamp**（scan 是采样器不是"看"） | 1 次视觉 |
| 4 | `focus(t0,t1,fps,roi)` | 高帧率精读 | 有，12 帧封顶 | 帧数与 fps 参数化 | 1 次视觉 |
| 5 | `track(entity_id \| box, t0,t1)` | 跨时间轨迹 | 无（只有 6 帧检测） | 新增（接 `perception/mot.py`） | 0 token |
| 6 | `measure(...)` | 接触/间隙/计数/停留 | 有，但是**假的**（6–8 帧 + bbox_gap 启发式） | **换成真引擎** `perception.engine` | 0 token，高 CPU |
| 7 | `read_text(t0,t1)` | OCR | 有单帧 | 批量 + 进索引 | 1 次视觉 |
| 8 | `transcript(query)` | 语音检索 | **无**（ASR 未接） | 新增（依赖 L0） | 0 token |
| 9 | `revisit(t)` | 回到某时刻再确认 | 无 | 新增（受 visited 约束） | 1 次视觉 |
| 10 | `ascend(node)` | **由细回粗**，回父窗口换分支 | **无** | 新增 | 0 token |
| 11 | `ask_verifier(claim, evidence)` | 独立复核 | **无** | 新增（独立上下文） | 1 次旗舰 |
| 12 | `answer(text, evidence[], gaps[])` | 证据绑定的作答 | 深推理有闸门，对话没有 | 统一 | 0 |

**这里有一个必须修的真 bug**：`detect_window` / `measure_gap_window` 用的是 `bbox_gap_pixel_heuristic`（`agent_runtime.py:455-493`），而 P4 用的是 `perception/engine.analyze_candidates`。**两套实现会给出互相矛盾的数**——agent 说"间隙 0.0px"，管线说"测量无效"。这是公开矛盾，必须在 v2 第一阶段消掉（recon 04 第 3 条动作）。

### 4.5 L4 记忆：四层 + 三表 + 一个状态

**四层（越往下越贵、越少用）**：

| 层 | 内容 | 大小（1 小时） | 谁写 |
|---|---|---|---|
| L0 目录 | 镜头清单 + 每镜一句 + 实体清单 | ~120 条 / 2–4k token | 建档员 |
| L1 事件 | `events` 表：结构化事件（时间/主体/动作/置信/证据） | 10–50 条 | 勘查员 + 管线 |
| L2 观测 | `observations` 表：`(thought, action, observation, t, evidence_id)` | 每次运行 10–50 条 | 循环每步 |
| L3 帧 | 关键帧文件 + 缩略图 | 按需 | 建档员 |

**三张结构化表**（文档 §8.4）：

```sql
events(id, video_id, t0, t1, subjects[], action, place, confidence, evidence_frames[], status)
entities(entity_id, video_id, cls, first_t, track_json, appearance_vec, merged_into)
observations(id, run_id, step, thought, action, observation, t, evidence_id, superseded_by)
```

**一个跨轮状态** `InvestigationState`（今天完全没有）：已看窗口、已确认结论、已否证假设、待回看标记、未覆盖区间。它随会话持久化，下一轮直接读——**这是"记得上次看到哪"的实现**。

**压缩策略**（今天完全没有）：每 N 步或"连续两轮无新证据"触发一次**重写**（不是截断）：把已确认观测合并进 `events`，把被证伪的假设标 `refuted` 并保留（供"少看/更快"用），把流水账改写成"结论 + 证据指针"。

> 这一条直接来自 VideoLoop（arXiv:2609.38119）的论证：只追加的记忆会被自己的噪声淹死。

### 4.6 L5 复核：Verifier 只读证据

今天 `answer_gate.py` 只在深推理调用（`controller.py:553`），对话路径的答案是"标注而非拦截"——`zh=text, en=text` 原样出版（`core.py:739`）。

v2：

- **独立角色、独立上下文**：只给 `claim + evidence[]`（帧、时间、测量值、原话），**不给推理链**。
- **输出三态**：`supported` / `unsupported` / `insufficient` + 一句原话 + 缺什么。
- **拦截而非标注**：`unsupported` 直接打回循环，最多两轮；两轮不过则降级为"疑似"并写明。
- **复用已有资产**：`v-verify@1.0`（`prompts/versions/v_verify.py:15-38`）已经是"只读测量摘要 + 前序裁决"的正确形态，只是活在 P4 里；把它搬到对话循环即可。

### 4.7 L6 多尺度

| 尺度 | 策略 |
|---|---|
| 短视频（<60s） | 直接勘查，允许高帧率；不需要离线索引 |
| 中视频（1–15min） | 后台建 L0 索引 + 在线勘查；首次问答可"边建边查" |
| 长视频（≥15min） | 必须等目录就绪；勘查从 `catalog` 开始；预算按 token/分钟计 |
| 多视频 / dossier | 调度员拆题 → 每片一个细查员 → 汇总员合并（冲突保留双方） |
| 在线（017） | 未来的另一个消费者：实时流做 L0 增量，勘查循环按需触发 |

### 4.8 L7 评测：五个指标 + gt_v4 + 消融

| 指标 | 定义 | 怎么测 |
|---|---|---|
| 帧效率 | 答对一题消耗多少帧 | `frames / TP` |
| 工具步数 | 一次问答几轮工具调用 | `len(tool_trace)` |
| 证据正确率 | 引用的时间戳是否真的支持结论 | **真解析**（`evidence/store.validate_citations`）+ 断言 `t ∈ [t0,t1]` |
| 抗干扰性 | 90% 无关片段的视频上是否还说对了 | 合成干扰语料 |
| 自纠正率 | 早期定位错了之后能否靠回看改对 | 注入错误初始定位，看是否修正 |

**gt_v4 要求**：≥30 条**有真实答案 + 时间窗**的用例（不是"期望拒答"）、≥10 条长视频（5–15 分钟）、≥10 条硬负样本、≥10 条模糊指令（"帮我找一下那天开会的片段"）。

**消融**：有/无 L0 索引、有/无 verifier、有/无 ascend、单角色 vs 多角色。每个消融跑同一份 gt_v4，出四张小表。

---

### 4.9 一次真实的勘查长什么样（目标态的样子）

**输入**：20 分钟监控视频，用户只说一句「有没有发生什么值得看的事？」

| 步 | 角色 | 动作 | 成本 |
|---|---|---|---|
| 0 | — | 离线目录已就绪：94 个镜头 + 94 句字幕 + 37 个实体 + 字幕转写 | 已摊销 |
| 1 | 勘查员 | `catalog()` → 拿到 94 条目录，粗读，标出 5 条"运动突变/人群聚集"的镜头 | 0 token |
| 2 | 勘查员 | 自检："目录里有 5 个可疑点，但没有时间分辨率" → 选 `skim(季度区间, "倒地/碰撞/聚集")` | 0 token |
| 3 | 勘查员 | `skim` 返回 3 个候选窗口（带分数与理由：12:41–12:47 人群聚集；03:10–03:14 车辆急停；17:55–17:58 物体静止） | 0 token |
| 4 | 勘查员 | `focus(12:41, 12:47, fps=8)` → 49 帧 | 1 次视觉 |
| 5 | 细查员 | `track(entity#E12)` 确认"倒地的人"与 90 秒前站立的是同一人 | 0 token |
| 6 | 勘查员 | `measure` 量接触 → gap=0，但**视觉判断说"像被人扶起来，不像撞倒"** → **口径冲突** | 0 token |
| 7 | 勘查员 | 触发 `ascend(镜头#41 的父窗口)` → 退回 12:30–13:00 重看，发现 12:39 有一辆车经过 | 1 次视觉 |
| 8 | 复核员 | `ask_verifier(claim="12:41 有一人倒地", evidence=[帧, 测量, 原话])` → `insufficient`："看不到倒地瞬间，只看到已倒地" | 1 次视觉 |
| 9 | 勘查员 | 收到 `insufficient` → `revisit(12:41)` 用 `dense_frames(fps=12)` 补看 40 帧 | 1 次视觉 |
| 10 | 复核员 | 复议 → `supported`（附 12:41.6 的原话） | 1 次 |
| 11 | 勘查员 | `answer`：3 条候选 + 每条时间戳 + 证据 + **"未看区间：00:00–03:10、07:20–12:30 等 6 段，因目录判定为低价值"** + **"一次自我纠正：第 7 步推翻了第 4 步的因果判断"** | 0 |

**总计**：~5 次视觉调用、~6 万输入 token、3–4 分钟；**并且答案里明确列了它没看的地方**。

对比今天：同样的问题，3 次取证、36 帧、最多 36 秒画面，答案是一段无法核对的自然语言。

> 这就是"认真"的可度量形态——**不是看得多，是能说出自己在哪、为什么、还缺什么，并且改过一次。**

---

## 5. 「不要带任何边界」的工程定义

你说"不要带任何边界"。我照做了，但要拆成三类——因为**边界分两种：限制能力的，和保护可信度的**。前者全拆，后者一条不能动。

### 5.1 拆掉：9 处静默硬墙

| # | 墙 | 位置 | 替换为 |
|---|---|---|---|
| 1 | 3 次取证/轮 | `agent_runtime.py:277` | Governor（可配置 + 模型可见剩余） |
| 2 | 12 帧/次 | `eyes.py:84,119,143` | 工具参数（`max_frames`），按窗口长度自适应 |
| 3 | 场景窗口 6–12s | `eyes_tools.py:188-190` | `scan` 豁免；`focus` 按"fps × 时长"预算，不按硬上限 |
| 4 | 深推理 3 轮 / 120 帧 / 12 次 | `reasoning/budget.py:22-28` | 充分性 + 边际收益驱动；预算只做治理 |
| 5 | 6 迭代 / 12 工具 / 130 秒 | `harness/runtime.py:373`、`agent_runtime.py:1282-1286` | 按请求设置；去掉 `max(base,130)` 的地板 |
| 6 | 定位权重写死 | `locate.py:19-24` | 暴露候选给模型，权重只作为默认建议 |
| 7 | 对话无历史 | `platform/agent_api.py:610` | 传 `memory.compact_history`（旧路由已经这么做） |
| 8 | 报告截断 8000 字 | `agent_runtime.py:727` | 分段读 + 摘要 |
| 9 | `frames_per_window` 读不存在的配置 | `budget.py:43` | 补配置项（现在是死旋钮） |

### 5.2 新增：软治理协议（"看得见的上限"）

```json
{
  "budget": {"tokens": {"total": 200000, "used": 61000},
             "wall_s": {"total": 300, "used": 92},
             "cpu_s":  {"total": 120, "used": 8},
             "frames": {"total": 400, "used": 96}},
  "action_required": "continue | finish_with_gaps | request_extension",
  "estimate_next": {"tokens": 9000, "wall_s": 14}
}
```

规则：
1. **每次工具返回都带剩余预算**（今天的返回值里没有）。
2. 用到 **80%** 时，模型必须二选一：收尾，或申请扩张并写理由。
3. **扩张写进 `run_events` 并在界面显示**（"第 7 步：申请多看 2 个窗口，理由：4.3 秒与 17.5 秒存在口径冲突"）。
4. 用户可以在会话里设上限（"这题最多花 5 分钟"），也可以设"不限"。

### 5.3 保留：5 条认识论纪律（一条都不能松）

| 纪律 | 来自 | 为什么不能松 |
|---|---|---|
| 证据三元组：帧区间 + 测量值 + 模型原话 | 宪法 I | 没有它，"认真分析"和"编故事"无法区分 |
| 测量优先于口供；冲突并列 | 宪法 I | 我们已经有"看说没接触、测说 gap=0"的真实冲突，靠这条才没写错 |
| 覆盖声明：看了哪些、没看哪些 | 宪法 V | 这是"无边界"的另一面——**允许不看，但不许假装看过** |
| 诚实降级：失败 ≠ 没有 | 宪法 V | 否则一次网关超时就会变成"未发现异常" |
| 双语 | 宪法 IV | 产品硬约束（但实现方式要改，见 §6.5） |

> **一句话**：我们把"上限"从**代码里的 if** 变成**对话里的预算**。前者它不知道，后者它必须交代。

---

## 6. 施工路线

六个 spec，编号接在 031 之后。工期按 2 名熟悉仓库的工程师估算。

### 6.1 依赖图

```
033 身份层 (2w) ──┐
                  ├─→ 034 勘查循环 (3w) ─→ 035 原语矩阵 (2.5w) ─→ 036 记忆引擎 (2w)
032 离线基座 (3.5w)┘                                            └─→ 037 评测 v4 (2w，可从第 2 周并行)
```

**关键路径是 032**（离线基座）。它决定长视频能不能做，也决定 `catalog`/`skim`/`transcript` 三个原语有没有数据源。

### 6.2 032 · 离线证据基座

| 项 | 内容 |
|---|---|
| **目标** | 视频入库后 10–15 分钟内建完目录，之后所有提问查目录而不是重看 |
| **新增** | `src/panoptes/index/`：`shots.py`（分镜）、`asr.py`（Whisper 本地）、`captions.py`（镜头字幕批跑）、`entities.py`（检测+跟踪+外观向量）、`catalog.py`（目录聚合） |
| **改造** | `retrieval/indexer.py`（接目录）、`platform/migrations.py`（V22：`shots`/`entities`/`transcripts`） |
| **接口** | `GET /api/videos/{id}/catalog`、`POST /api/videos/{id}/index`（扩展 kind）、CLI `panoptes index build --kinds shots,asr,ocr,captions,entities` |
| **验收** | ① 1 小时视频建库 ≤15 分钟（CPU 8 核）；② 目录接口 ≤300ms；③ 随机抽 20 个镜头，字幕人工可读率 ≥90%；④ ASR 词级时间戳误差 ≤0.5s；⑤ 同一辆车跨镜头能被 `entity_id` 关联（人工抽检 10 对） |
| **风险** | Whisper 本地吞吐；镜头字幕成本；许可证（Whisper MIT / PySceneDetect BSD） |

### 6.3 033 · 身份层与六段式

| 项 | 内容 |
|---|---|
| **目标** | 六个角色，每个是五元组；系统提示可缓存、可版本化、可审计 |
| **新增** | `src/panoptes/agent/roles/`：`catalog.py`（六角色定义）、`prompts/{investigator,verifier,examiner,archivist,narrator,dispatcher}.py`、`render.py`（六段式渲染 + 缓存分界） |
| **改造** | `agent_runtime.py:1065-1197`（替换 `_system_prompt`）、`agent_runtime.py:43`（把 `boundary` 送到线上）、`run_record.py:97-105`（持久化 role + prompt_version）、`prompts/registry.py` |
| **接口** | 回答 payload 增加 `role`、`prompt_version`、`budget`、`coverage` |
| **验收** | ① 六段式自检脚本（每段非空 + 有金标 key）；② 同一角色前缀跨轮字节级稳定（缓存命中率 >0，网关支持时）；③ `boundary` 出现在线上 tool schema（抓包断言）；④ prompt_version 出现在报告与 run_record |
| **风险** | prompt 变更让缓存全失效（§2.8 第 3 条）——必须灰度、按视频 A/B |

### 6.4 034 · AnalystLoop

| 项 | 内容 |
|---|---|
| **目标** | 一个引擎取代 ReAct + ReasoningController；`deep` 变成预算档不是另一条路 |
| **新增** | `src/panoptes/agent/loop/`：`state.py`（InvestigationState）、`governor.py`（四维软预算）、`decide.py`（动作解析与校验）、`execute.py`（工具调度）、`stop.py`（充分性/边际收益/oscillation）、`ascend.py` |
| **改造** | `agent_runtime.py:1236`（入口改调 loop）、`core.py:1182`（deep 走同一引擎）、`harness/budget.py`（接 Governor）、`reasoning/controller.py` 降级为"管线型 recipe" |
| **验收** | ① 同一问题在 auto/deep 下走同一引擎（trace 断言）；② 反空转：重复 skim 被拒并留痕；③ 预算 80% 触发 `finish_with_gaps` 或 `request_extension`；④ 20 分钟视频单轮覆盖 ≥80% 时长（today ≈3%）；⑤ 删掉 `reasoning/review.py`（544 行死代码）与 `hypotheses.py`/`reliability.py` |
| **风险** | 合并两套循环是最大重构；建议保留旧 controller 一个版本做回归对照 |

### 6.5 035 · 原语矩阵

| 项 | 内容 |
|---|---|
| **目标** | 12 个原语全部可用，且**语义与成本一致** |
| **新增** | `agent/tools/{catalog,skim,track,transcript,revisit,ascend,verify}.py` |
| **改造** | `agent_runtime.py:397-630`（detect/measure 换真引擎）、`eyes_tools.clamp_window`（scan 豁免）、`eyes.py`（帧数参数化）、`perception/engine.py`（暴露 `analyze_scope`） |
| **验收** | ① `scan(0,duration)` 真的覆盖全片；② `skim` 返回带分数与理由的候选窗口；③ 同一素材上 agent 的 `measure` 与 P4 的 `Measurement` 数值一致（零矛盾）；④ `ascend` 在注入错误初始定位后能回到父窗口；⑤ 每个工具返回 `budget_left` |
| **风险** | 真引擎是 86% 的 CPU 成本——必须能"窄范围调用"（依赖 `pipeline/stages.py` 的 `scope_s`） |

### 6.6 036 · 记忆引擎

| 项 | 内容 |
|---|---|
| **目标** | 三张表 + 四层 + 压缩 + 跨轮状态 |
| **新增** | `src/panoptes/memory/`：`events.py`、`entities.py`、`observations.py`、`compress.py`、`recall.py`（向量召回，替掉词重叠） |
| **改造** | `controller.py:1076-1107`（按事件写，不写整片字符串）、`migrations.py`（V23）、`segment_repo.py`（写 `parent_id`） |
| **验收** | ① 追问"4.3 秒那辆车后来去哪了"能纯查记忆回答（0 视觉调用）；② 压缩后 token 下降 ≥50% 且关键结论不丢（人工抽检）；③ 被否证假设被保留并可被后续运行读取；④ 记忆召回从词重叠换成向量后 R@1 ≥0.8（当前参照 0.65–0.75） |
| **风险** | 压缩是一次 LLM 调用（成本），要按"步数 + 无新证据"触发而不是每轮 |

### 6.7 037 · 评测 v4

| 项 | 内容 |
|---|---|
| **目标** | 五个指标可算、gt_v4 可跑、四个消融出表 |
| **新增** | `src/panoptes/eval/{efficiency,evidence,interference,correction}.py`、`eval/seed/gt_v4.yaml`、`scripts/make_distractor_corpus.py` |
| **改造** | `eval/metrics.py`（加字段）、`eval/deep_reasoning.py`（`citation_rate` 改真解析）、`gt_v2.yaml:114-121`（成本字段真的算） |
| **验收** | ① 五个指标都有数和对照；② **重跑 2026-10-20 那 5 段视频**，给出真实对比（这是唯一的历史基线）；③ 每个消融有 ≥3 次重复；④ 所有数字标 `n=` 和"单样本/多次" |
| **风险** | 标注是人力，30 条真实答案用例约 3–5 人日 |

### 6.8 两个可以先做、两周见效的子集

**A. 拆墙包（3–4 天）**——不依赖任何新架构，直接提升现有对话质量：

1. 把 `agent_runtime.py:277` 的 `>= 3` 换成 `Governor`，默认 12 次；
2. `clamp_window` 对 `scan` 豁免；
3. `eyes.py` 的 `max_frames` 参数化，`dense_frames` 按 (时长 × fps) 计算；
4. `agent_api.py:610` 传 history；
5. `agent_runtime.py:43` 把 `boundary` 送到线上。

**B. 目录包（2 周）**——只做 `shots + captions + catalog`，不做 ASR/实体：

做完 B，一个 20 分钟的视频第一次能"先看目录再决定看哪"，这正是文档第 8.1 节"离线建库 / 在线检索"的最小闭环。

### 6.9 第一周就能提的 6 个 PR

| # | PR | 改动 | 预期效果 |
|---|---|---|---|
| 1 | `budget: replace 3-call cap with governor` | `agent_runtime.py:277` + 新 `loop/governor.py` | 单轮取证上限 36 帧 → 可配 |
| 2 | `eyes: let scan cover the whole video` | `eyes_tools.py:188-190` | 全片粗看第一次可用 |
| 3 | `chat: pass conversation history` | `agent_api.py:610` | 追问不再从零开始 |
| 4 | `harness: put tool boundary on the wire` | `agent_runtime.py:43` | 宪法 II 纸面合规 → 线上合规 |
| 5 | `chore: delete dead reasoning modules` | `review.py`(544) / `hypotheses.py` / `reliability.py` | 少 600 行噪音 |
| 6 | `eval: make citation_rate real` | `eval/deep_reasoning.py:114-118` | 评测从同义反复变成真检查 |

前 4 个加起来不到 300 行，但会立刻改变对话质量。

---

## 7. 成本模型：一小时的视频到底要花多少

### 7.1 现状（实测，标 `n`）

| 视频 | 端到端 | 真实调用 | 输入/输出 token | 样本 |
|---|---|---|---|---|
| 42.58s | 507s（P3∥P4 436s，86%） | 5（冷跑） | 9,758 / 1,246 | 单样本 |
| 468s | 879–1,246s | 137–248 | 328k–604k / 7.7k–8.8k | n=2 |
| 42.58s 重跑 | 20.4–530s（差 26 倍） | 1–4 | 3.5k–11.2k | n=8，缓存主导 |

**二次爆炸**：时长 11× → 调用 27–50× → token 34–62×。按此外推到 1 小时：**约 1000–1900 次调用、2.5–4.6M 输入 token、2–3 小时墙钟**（外推，未实测）。

### 7.2 v2（估算，需实测验证）

| 阶段 | 1 小时视频 | 成本 |
|---|---|---|
| L0 建库（一次性） | 分镜 120 个；镜头字幕 120 次便宜模型调用（3 帧/次）；ASR 本地；OCR 本地；实体本地 | ≈18 万输入 / 1.2 万输出 token（便宜档）；墙钟 10–15 分钟（ASR 主导） |
| 每个追问 | `catalog`(0) → `skim`(0) → 6–10 次 `focus`（150–350 帧）+ 1 次 verifier | ≈7–16 万输入 token（旗舰档）；墙钟 2–5 分钟 |
| 第二个追问（同片） | 目录已在，只做定点取证 | ≈2–5 万 token；1–2 分钟 |

**关键差别不是"更便宜"，是"边际成本结构变了"**：今天是"每问一次重看一遍"，v2 是"看一遍，之后查账"。同一段素材被问 10 次，今天的成本是 10×，v2 是 1× 建库 + 10× 小额。

### 7.3 迁移成本（必须提前说）

改提示词 = 所有 `ResultCache` 失效（缓存键含 `prompt_version`，`window_call.py:80-92`）。所以 033 上线那一周，线上所有重复运行的"20 秒"会变回"8 分钟"。**必须**：灰度发布、按视频预热、在运维文档里写明。

---

## 8. 评测与诚实声明

### 8.1 必须停止宣称的 6 句话

| 现在会说的话 | 为什么不能说 | 换成 |
|---|---|---|
| "agent 全链路调度" | P0–P6 仍是代码顺序调用（`orchestrator.py:82`），agent 只在 P2 做三选一 | "管线由代码调度；agent 可对候选做复核" |
| "已实现统一 ReAct 循环" | `mode=deep` 从不进 ReAct；ReAct 只是 A2 的一个子分支（`core.py:695-713`） | "A2 场景下有一个有界的 ReAct 取证环" |
| "23 例窗口 GT 100%" | GT 是窗口级、gold 来自平台自己的报告 | "23 例窗口命中，非独立人工标注" |
| "支持 5 分钟以上长视频" | 468 秒实测 879–1246 秒、137–248 次调用，且未验证质量 | "可运行，质量未验证；成本随片长二次增长" |
| "证据正确率" | 该指标今天是同义反复（`citations.py:17`） | "引用可访问率（非正确率）" |
| "22 个可编排节点" | 实际 16 个描述符 / 11 个 handler，5 个节点执行时返回 `handler_unavailable` | "16 个节点声明，11 个可执行" |

### 8.2 一致性分析（`/speckit-analyze` 口径）

按 spec-kit 的交叉一致性检查，把"技术地图"当作目标规格、把本仓库当作实现，得到 11 条发现：

| ID | 类别 | 严重度 | 位置 | 摘要 | 建议 |
|---|---|---|---|---|---|
| C1 | 宪法冲突 | **CRITICAL** | `constitution.md:8` vs `core.py:733-761` | 宪法 I 要求"每条结论三元组"，但对话回答无证据闸门，只加覆盖声明 | 把 `answer_gate` 前移到所有回答路径（034） |
| C2 | 文档漂移 | **CRITICAL** | `AGENTS.md:270` vs `core.py:360-419` | 声称"A2 已换成调用工具"，实际内联 `eyes.run` 仍在且绕过场景钳制 | 删除内联分支，统一走 `inspect_window`（033） |
| C3 | 未登记约束 | **HIGH** | `agent_runtime.py:277` | "每轮 3 次取证"是产品级约束，但不在任何 spec/配置里 | 变成 Governor 并写进 spec（034） |
| C4 | 宪法冲突 | **HIGH** | 宪法 VI（提示词版本入报告）vs `run_record.py:97-105` | `assistant@1.1` 只在 `replay.requires_versions` 存活，P6 报告不印 | 补持久化 + 报告章节（033） |
| C5 | 文档漂移 | **HIGH** | `core.py:700-701` | "统一循环"名不副实：deep 不进 ReAct | 合并循环（034） |
| C6 | 实现矛盾 | **HIGH** | `agent_runtime.py:455-493` vs `perception/engine.py:72` | 两套测量实现，可能给出互相矛盾的数 | 统一到真引擎（035） |
| C7 | 未实现声明 | **HIGH** | `gt_v2.yaml:114-121` | GT 声明了"调用次数/token/时延"三项成本指标，无代码计算 | 补实现或删字段（037） |
| C8 | 同义反复 | **HIGH** | `citations.py:17` | `accessible=True` 硬编码，`citation_rate` 恒真 | 改真解析（037） |
| C9 | 死配置 | MEDIUM | `budget.py:43` | `frames_per_window` 读一个不存在的配置项 | 补配置（034） |
| C10 | 死代码 | MEDIUM | `review.py`(544)、`hypotheses.py`、`reliability.py` | 零引用 | 删除或接入（034） |
| C11 | 术语漂移 | LOW | 全仓 | "plan" 有三种含义（A3 计划 / 取证计划 / Recipe 计划） | 统一命名 |

**覆盖率统计（文档 §8 的 12 项能力 × 当前实现）**：完全实现 2（focus、answer+时间戳）；部分 3（overview、mechanical measurement、ocr）；缺失 7（skim-as-windows、track/ReID、ascend、catalog、transcript、verifier、compression）。

### 8.3 gt_v4 的最低要求

- ≥30 条**有真实答案和时间窗**（不是"期望拒答"）；
- ≥10 条 5–15 分钟长视频；
- ≥10 条硬负样本（白车超车那类）；
- ≥10 条模糊指令；
- 每条标 `n` 与"是否独立人工标注"；
- **必须重跑 2026-10-20 的 5 段**，把 0/5 与改后结果放在同一张表里。

---

## 9. 风险与反模式

### 9.1 不要做的 8 件事

1. **不要把"无限预算"当成"无限认真"。** 没有充分性判据的 agent 会反复看同一段——文档 §8.8 第 1 条就是我们的现状。
2. **不要先做 UI。** 推理工作台已经够用了；先把脑后接上。
3. **不要训模型。** 文档说得很清楚：同一模型四份 system prompt 能拿大部分收益（VideoMind）。RL 训练是第 10 步，不是第 1 步。
4. **不要把 P0–P6 删掉。** 它是最稳的资产（六章报告、证据链、双语）。降级成工具，不要拆掉。
5. **不要在改提示词的同一周改缓存键。** 会让成本归因完全失效。
6. **不要不加 GT 就宣称提升。** 我们已经有过 0/5 的教训。
7. **不要让 verifier 看推理链。** 它会认同推理，复核就失去意义。
8. **不要把"未看区间"藏起来。** 那是这个产品唯一的诚实来源。

### 9.2 五个真实风险

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 合并两套循环导致回归 | 高 | 高 | 保留旧 controller 一版做 A/B；feature flag |
| 长视频 ASR 太慢 | 中 | 高 | Whisper turbo + 分段并行；先只做目录字幕，ASR 后置 |
| 镜头字幕质量差导致 skim 不准 | 中 | 高 | 便宜模型 + 双帧一致性校验；不准就退回向量检索 |
| 成本失控 | 中 | 高 | Governor 四维预算 + 每次返回剩余 + 会话级上限 |
| 评测标注人力不足 | 高 | 中 | 先做 30 条核心集，其余用合成干扰语料补 |

---

## 10. 下一步

**本周（3 天）**：拆墙包 A 的 5 个 PR（§6.8）。
**两周**：目录包 B（`shots + captions + catalog`），让 20 分钟视频第一次"先看目录"。
**四周**：033 身份层 + 034 勘查循环骨架，跑通"一个角色、一个循环、十二个原语"的最小闭环。
**八周**：032 离线基座补齐 ASR/实体，长视频路线成立。
**十二周**：036 记忆 + 037 评测 v4，出第一张能与 0/5 对比的表。

**验收的最终标准**（我建议就用这一条）：

> 给一段 20 分钟、没人提示过的视频，问一句"有没有发生什么值得看的事"，
> agent 能在 5 分钟内给出：**3 条以内的时间点 + 每条的时间戳证据 + 一条"我没看的地方"清单 + 一次自我纠正的记录**。

做到这一条，才叫"像人一样认真"。

---

## 附：本文引用的一手材料

- 技术地图原文：`视频理解Agent技术地图_2026-11.docx`（23 篇论文 + 综述 arXiv:2609.31713）
- 勘察报告：
  - `docs/upgrade-v2/recon/01-agent-loop.md`（循环/工具/硬上限，404 行）
  - `docs/upgrade-v2/recon/02-persona-prompts.md`（身份/提示词，633 行）
  - `docs/upgrade-v2/recon/03-memory-eval.md`（记忆/评测，489 行）
  - `docs/upgrade-v2/recon/04-pipeline-coupling.md`（管线/成本，约 700 行）
- 宪法：`.specify/memory/constitution.md` v1.2.0（I 证据链 / II 免费先行 / III 测量 vs 语义 / IV 双语 / V 诚实降级 / IX 不以档位拒绝）
