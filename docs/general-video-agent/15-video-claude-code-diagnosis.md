# 诊断：为什么现在不像「视频版 Claude Code」

> 日期：2026-11-10。对照代码与宪法，不把文档里的目标写成现状。
> 可视化摘要：Cursor 画布 `video-agent-diagnosis.canvas.tsx`（可在对话旁打开）。
> 先前值班向差距见 [`00-research-gap-roadmap.md`](00-research-gap-roadmap.md)；本文只回答：**agentic video understanding / 模拟人看视频** 为什么跑不起来、缺什么、怎么改。

---

## 0. 一句话

仓库里已经有一批**看视频的零件**（抽帧、放大、运动图、检测、检索、ReAct、P0–P6、电影索引），但产品入口不是「一个 agent 围着目标自己决定怎么看」，而是「意图关键词 → 档位 A0–A4 → 各自一套引擎」。  
所以体感是：上传了视频、问了问题，系统要么澄清、要么走交通报告传送带、要么只看 3 次 × 8 秒窗口——**不像人，也不像 Claude Code**。

这不是「再加一个场景包」能修好的。要改的是**控制面**：一条循环、一套工具、一份工作记忆。

---

## 1. 目标对照（Claude Code ↔ 视频 Agent）

Claude Code 能部分替代人写代码，是因为：**一个循环 + 文件系统工具 + 模型自己规划下一步**，而不是「按题型把请求分流到 gcc / pytest / 某条 Makefile」。

| 人写代码时 | Claude Code | 视频应对等物 | 本仓现状 |
|---|---|---|---|
| 先扫仓库结构 | Glob / 索引 | 时长、镜头、运动曲线、分段索引 | 有 `free_segment` / film 镜头切分 / `motion_map`，**聊天默认不先建索引** |
| grep / 读文件 | Grep / Read | 检索、scan、按秒抽帧 | 检索 HTTP 已有；agent 检索工具曾长期 `service_unavailable`；scan 受 12 帧上限 |
| 打开可疑文件细看 | Read 局部 | zoom / dense_frames / ROI | `eyes` 已实现，但 ReAct **每轮 ≤3 次**、窗口常 **≤8s** |
| 跑测试 / linter | Bash | 小模型、CV、间隙、OCR | `detect_window` / `measure_gap` / `read_frame_text` 有；**A3 仍整包提交 P0–P6** |
| 记上下文 | 会话 + CLAUDE.md | 实体、时间线、已看/未看、负记忆 | `memory.py` 只存槽位与 scanned_ranges；宪法 XI 要求的账本**未落地** |
| 多文件联合 | 同一循环继续读 | 多视频时间线 + 外观线索 | `investigation.py` 只拼**已有任务产物**，没有联合勘查循环 |
| 技能 / 命令 | Skills | Recipe / Playbook | Recipe 是 DAG 声明；**A3 确认后仍跑既有管线**，Playbook 执行面未接聊天 |
| 在线改正在跑的进程 | 很少需要 | 实时流观测 | **017 后端零代码**（`src/panoptes/live/` 不存在） |

结论：要对齐的不是「再做一个更强的 VLM」，而是 **把看视频做成 Claude Code 那种工具循环**。

---

## 2. 现在实际怎么走（控制面诊断）

`handle_turn`（`src/panoptes/agent/core.py`）的真实路径：

```
用户话 + 附件
  → intent.classify（规则/关键词/槽位）
  → planning.select_ladder（intent → A0/A1/A2/A3/A4）
  → 分支执行：
       A0 元数据/澄清
       A1 检索
       A2 单轮观察 | 深推理控制器 | ReAct（仅部分词命中）
       A3/A4 计划确认 → 提交 P0–P6 / 统计 / 监测子进程
```

这直接违反宪法 **Principle X**：下一步看哪、用哪个原语，应由模型在白名单内决定；平台不得用「问题类型 → 路径」映射表当分发器。  
`select_ladder`、`_is_stats_query`、`_open_exploration`、`_should_react_observe` 全是这类表。

并行执行面（同一用户问题可能落到完全不同的引擎）：

| # | 引擎 | 入口 | 人看视频的对应 | 问题 |
|---|---|---|---|---|
| 1 | 确定性 A2 抽帧 | observe 默认 | 随便翻几张 | 覆盖不可控 |
| 2 | 012 ReasoningController | mode=deep | 有界 3 轮 locate/observe | 窗口仍短；精看后接 |
| 3 | openjiuwen ReAct + `inspect_video_window` | 点名秒数 / 开放探索 | 最接近 Claude Code | **不是默认路径**；预算紧 |
| 4 | P0–P6 交通管线 | A3 confirm | 按固定清单出事故报告 | 不能看电影/办案/任意目标 |
| 5 | stats / zone / rail 专用管线 | mode 或关键词 | 台账/闯入巡检 | 又一套 DAG |
| 6 | Superpod | 独立页/CLI | 切片并行粗扫 | 未成为 agent 主工具 |
| 7 | Film index（040） | `/api/videos/{id}/film-index` | 先建剧情目录 | **不在聊天循环里** |
| 8 | 017 Live | 规格 + 值班台演示页 | 在线值守 | 后端未动 |

「跑不起来」的体感，多半是这张表：用户以为在跟一个 agent 说话，后台却在选传送带。

---

## 3. 不是缺功能，是这七个结构洞

### D1 · 分发器取代了循环（阻塞）

关键词把「有没有事故」拆成：开放探索（A2，禁止定性）或 A3（P0–P6）。  
「这段电影谁是主角」既不是事故也不是监测，容易落到澄清 / 默认交通包 / 浅观察。  
**改法**：默认永远进同一 ReAct；档位只投影为预算、工具子集、收敛严格度（宪法 X 已写，代码未执行）。

### D2 · 「怎么看」不是一等状态

人会维护：已看区间、未看区间、当前假设、该放大的物体。  
代码里：`scanned_ranges` 有一点；覆盖声明在深推理单测里有；**没有跨轮可查询的 coverage map + 实体台账**。追问不能稳定做到「接着刚才没看的 6–12 秒」。  
宪法 XI 要求记忆单位是实体/时间线/状态迁移，当前 `memory.py` 明确写「不新建记忆库」。

### D3 · 领域管线是产品，agent 是壳

011 设计写「方法在 recipe」。实现是：A3 仍提交既有 P0–P6；Recipe/Playbook 能看能改，**运行时不驱动引擎内部阶段**。  
交通报告很强（008 真实网关 8m27s 出过证据链），但这是**报告工厂**，不是通用观看 agent。  
用报告工厂去承担「任意视频、任意任务」，必然跑不起来。

### D4 · 取证工具有，但被场景策略掐死

`eyes`：zoom / dense_frames / motion_map / scan / posture（启发式）。  
`eyes_tools`：道路/铁路窗口上限 **8 秒**；对话 **≤3 次**取证、每次 **≤12 帧**。  
人对 2 小时片子会快进、回放、跳切几十次。3×8s 只能答「这一小段里看见什么」，答不了剧情、案件链、长时行为。  
pose 仍 `return None`。

### D5 · 感知词表与事件模型是交通闭集

- 检测：YOLOX **6 类 COCO**（人/自行车/车/摩托/公交/卡车）。
- `EventType`：**collision / scratch / near_miss / abnormal_stop** 四值；抛洒物/逆行映射成 `near_miss`。
- 开放词表检测、ReID、音频 ASR：**未作为可调用能力**（catalog 里 ASR 有声明，执行返回 no audio）。
- 电影包诚实声明 **no_audio**，不能转写对白，也就做不了「靠台词推人物关系」。

任意物体「找这个红色行李箱」只能靠 VLM 在抽样帧上碰运气，没有检测器候选。

### D6 · 在线与离线被做成两个产品，两个都没闭环

用户目标包含「在线或离线分析任何视频」。  
017 把「通用 video agent」重新定义成值班员（Watch），规格 116 项未勾选，代码未动。  
Investigate（调查）本应是 Claude Code 类比的主战场，却被 001–031 的档位/管线/场景包切碎。  
**先做 017 不会让调查 agent 跑起来**；先做统一调查循环，在线只是把「文件」换成「环形缓冲里的时间窗」。

### D7 · 规格层过厚，运行时没有单一事实循环

001–040 大量 FR/SC 已勾选或部分勾选；AGENTS.md 自己反复写「不得把 fixture 说成召回」。  
对用户来说：页面能点、接口能 200，但问一句开放问题，覆盖、记忆、多视频、任意领域都不成立。  
这是**完成度幻觉**：任务勾选 ≠ 产品循环成立。

---

## 4. 「跑不起来」的运行时坑（叠加在结构洞上）

这些会让**已经实现的路径**也失败或静默变浅，容易被误判成「方案不行」：

1. **模型 URL SSRF**：本机网关走代理假 IP 时 ReAct 整段回退单次回答（`model_url_blocked`）。未设 `PANOPTES_MODEL_URL_ALLOWED_HOSTS` 时，助手循环等于没跑。
2. **无分段索引 → 自动深推理关闭**（`index_missing`）。用户以为选了智能，实际单轮抽帧。
3. **GET `/api/agent/runs/{id}/events`**：不带 `Accept: text/event-stream` 才给 JSON；曾导致推理工作台空白（已修，仍说明事件面易碎）。
4. **场景门禁**：铁路视频确认 traffic 会 422 或改 rail 包；室内/其他仍拒绝。通用提问被场景包挡在门外。
5. **A2 超时**：前端约 330s；深推理+多次视觉在真实网关常 40–120s，第四次工具直接 `budget_exceeded`。
6. **对象存储片源**：film-index 不支持仅 `storage_key` 的视频（422）。云盘视频建不了叙事索引。
7. **小模型权重不在仓库**：未跑 `scripts/fetch_smallmodel.sh` 时检测/hazard 诚实降级，看起来像「什么都没看见」。

结构对了之后，这些仍要做成 **doctor 一键诊断**，否则循环会再次静默降级。

---

## 5. 必须保留的资产（不要推倒重来）

与 [`05-in-repo-refactor-plan.md`](05-in-repo-refactor-plan.md) 一致：**在本仓重构，不另起炉灶。**

- 证据三元组、诚实降级、双语、租户隔离、子进程隔离、密钥纪律。
- `agent/eyes.py` + `inspect_video_window`（看的原语已经对）。
- 免费信号、检测/跟踪/几何、检索（EmbeddingGemma 2）、superpod 切片。
- 平台任务队列、审计 `agent_runs/steps`。
- 交通/监测/统计/电影索引：降级为 **Skill**（可调用的编译产物），不再当分发终点。

---

## 6. 目标架构：Video Agent Loop（对标 Claude Code）

### 6.1 产品定义（收窄）

**做**：给定 1～N 个视频（文件或流切片）和自然语言目标，agent 动态规划观看策略——粗看、定位、精看、测量、检索、跨视频对照——产出带覆盖声明与证据指针的回答；必要时再提议跑专用 Skill（事故报告、区域监测、电影索引）。

**不做**：用一个 VLM 看完所有像素；做人脸/车牌身份认定；把内部档位 A0–A4 暴露成用户必须选的流程；把「没看」说成「没有」。

在线 vs 离线只是**媒体源**：`VideoHandle` 可以是文件、对象存储、或 live ringbuf 的 `[t0,t1]`。Agent 循环相同。

### 6.2 唯一控制面

```
                    ┌─────────────────────────────────────┐
   用户 / CLI / API │           Agent Loop（唯一）          │
                    │  think → choose tool → observe       │
                    │       → update working set → …      │
                    └──────────────┬──────────────────────┘
           ┌───────────┬───────────┼───────────┬───────────┐
           ▼           ▼           ▼           ▼           ▼
        Media        Measure      Memory      Search      Skills
        scan         detect       coverage    lexical     film.index
        seek         track        entities    visual      traffic.report
        zoom         gap          timeline    similar     zone.watch
        dense        ocr          negatives               stats.ledger
        crop         motion       claims                  superpod.scan
        playback     (pose later)
           │                         │
           └──────────► Evidence store（帧/测量/原话/工具轨迹）◄─┘
```

规则（必须写进实现，而不是再写一篇 011）：

1. **新增能力 = 新工具或新 Skill，禁止改 `handle_turn` 的 if。**  
2. **Pack 只提供**：工具参数、提示词、阈值、评测，不提供第二条入口。  
3. **Skill**（今日的 Recipe/P0–P6/film-index）由模型提议、用户确认后执行，结果写回 Memory，循环继续。  
4. **预算**按墙钟/token/本地 CPU 双记；用尽则停并展示已看/未看，不换一条静默浅路径。  
5. **记忆**跨轮继承，带索引/模型/工具版本指纹；不匹配则作废并声明。

### 6.3 Working set（人脑里那张草稿纸）

每轮结束必须可序列化：

- `coverage[]`：已看区间 + 方法（scan/zoom/dense）+ 分辨率
- `unseen[]`：显式未看
- `entities[]`：外观描述 + 轨迹片段（descriptive，非身份）
- `hypotheses[]`：待证/已证/已否
- `budget_left`
- `citations[]`：指向 Evidence

回答必须能只凭轨迹复现（宪法 XII）。

### 6.4 与 011/017 的关系

| 文档 | 仍有效的部分 | 停止当作主线的部分 |
|---|---|---|
| 宪法 I–XII | 全部 | — |
| 011 Answer Ladder | 成本标签、确认写操作 | 用 ladder **选择引擎** |
| 012 深推理 | 有界循环、覆盖声明 | 与 ReAct 两套控制器并存 |
| 016 Superpod | 长视频/大图并行扫 | 独立产品页作为唯一入口 |
| 017 Live | 流、ringbuf、相机表 | 「先做值班才能做 agent」 |
| 040 Film | 镜头/场景索引算法 | 聊天外的孤岛 API 作为唯一用法 |

---

## 7. 怎么改（按顺序，禁止并行开新 spec 大包）

### 阶段 0 · 先让「任意视频 + 一句话」进入同一循环（2–4 周）

验收：**同一段路口视频、同一段铁路、同一部公版电影、同一段监控**，用户只说目标，系统默认 ReAct，轨迹里能看到粗看→定位→精看，回答列出未看区间。不要求事故定性、不要求实时。

任务：

1. `handle_turn` 有视频则默认 `agent_loop`；A0/A1 仅当无视频或纯检索。删除「题型 → 引擎」主路径。  
2. 合并 012 控制器与 chat ReAct 为 **一个** runtime（保留预算与事件类型）。  
3. 取证预算改为「按视频时长比例 + 用户档位」，下限保证能扫完全片 motion_map + 若干 scan，而不是死 3 次。  
4. 每次工具调用写入 coverage map，下一轮提示词只给 map + 目标，不把历史像素再塞一遍。  
5. `panoptes doctor agent`：模型连通、视觉、SSRF 白名单、权重、索引状态，缺什么印成 capability_gap，禁止静默 A0。

### 阶段 1 · 记忆与索引成为默认前置（3–6 周）

验收：追问「刚才没看清的人后来去哪了」能引用上一轮实体与未看区间；2 小时片先出镜头/运动目录再问，不先烧几十次 VLM。

任务：

6. 上传或选中视频后异步建 **免费索引**（分段 + motion_map + 可选 film 镜头）。聊天等待或增量使用。  
7. 落地宪法 XI：`timelines` / `entities` / `negative_findings` 真正读写，摘要不得当证据。  
8. 把 detect / track / gap / ocr / superpod.window 全部挂到同一工具表。  
9. A4：多视频 = 同一循环里对每个 `VideoHandle` 调工具 + 统一时间线，而不是只合并旧报告。

### 阶段 2 · Skill 化专用管线；在线只加源（之后）

验收：用户说「按交通事故标准出报告」才跑 P0–P6；说「建剧情索引」才跑 film-index；说「盯这路流」才把 live ringbuf 注册成 VideoHandle。三种都回到同一条轨迹。

任务：

10. P0–P6 / zone / stats / film-index 包成 Skill，输入输出进 Evidence/Memory。  
11. 再写 017 的 `live/`：相机 + RTSP + ringbuf，**复用阶段 0 循环**，不要第二套 agent。  
12. 感知加项按任务：开放词表检测（找任意物体）、pose、ASR（电影/审讯）。每一项先当工具，再谈场景包。

### 明确不做（现阶段）

- 再开 018/019/020 大规格，直到阶段 0 有真实对话轨迹。  
- 新场景包若需要新的 `pipeline/*_pipeline.py` 入口。  
- 宣称 MINERVA 级长视频准确率、实时毫秒告警、身份追踪。  
- 用更大 VLM 代替 coverage map（LVBench/ExtremeWhenBench 已说明单体 Video-LLM 找不到片段）。

---

## 8. 成功标准（阶段 0 就能证伪）

用四段素材、四个任务，只评「像不像人在看」，不评行业召回：

| ID | 素材 | 任务 | 通过 |
|---|---|---|---|
| T-road | 已有 42.58s 路口 | 「到底有没有碰」 | 粗看全片 + 对峰值精看；回答疑似+时刻+未看；可提议 Skill 出报告 |
| T-rail | 19s 铁路 | 「有没有人上轨」 | 不因缺 target 澄清；不误跑 traffic 报告 |
| T-film | 一部公版片 10min 切片 | 「主要人物和关系」 | 先索引或 scan；声明无对白则不编台词；关系=同场共现不是身份 |
| T-multi | 两段同路口 | 「两段里那辆白车是否同一线索」 | 联合时间线 + 外观相似 + 需人审，不给身份 |

任一条仍走「关键词 → 另一套引擎」或「3 次工具后瞎编全片结论」，阶段 0 失败。

---

## 9. 给决策的建议

1. **目标对齐**：对外只承诺「调查型 video agent（离线为主，在线后置）」，值班实时是同一循环的源，不是当前 P0。  
2. **工程对齐**：冻结新场景包与 017 实现，直到 Agent Loop 成为唯一聊天执行面。  
3. **组织对齐**：评进度用「四条 T-* 真实对话轨迹」，不用 tasks.md 勾选数。

若只做一件事：把 `handle_turn` 从分发器改成循环。其余零件已经够阶段 0 使用。
