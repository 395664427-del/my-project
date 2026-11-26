# 视频版 Claude Code · 系统诊断复核与落地路线（2026-11-10）

> 定位：对 `AGENTIC-VIDEO-DIAGNOSIS-AND-TARGET-ARCHITECTURE-2026-11-10.md`（下称「主诊断」）的
> **独立复核 + 事实增补 + 收敛为可执行决策**。本报告不重复主诊断的全部论证，只做三件事：
> ① 用独立勘察验证/修正它的结论；② 补充它没有覆盖的事实；③ 把「怎么改」收敛成带验收门的路线图
> 和 5 个必须由用户拍板的决策。
>
> 证据标注约定：【实测】= 本轮亲手运行得到；【勘】= 只读勘察，带 file:line；【引】= 引用仓库内
> validation/规格文档，未独立复跑。宪法 v1.3.0（Principle X/XI/XII）是本报告的架构判据。

---

## 0. 结论先行

**「整个方案跑不起来」这个体感是准确的，但机理不是「坏」，而是「散」。**

- 底座是健康的：`tests/unit` 全绿（实测 exit 0）、平台可启动、上传/任务/报告链完整、
  电影 BUILD 管线今天刚把 1:52:40 的《刘三姐》完整跑了两遍（两次计数完全一致）。
- 但「视频版 Claude Code」的愿景链路在**六个结构性缺口**上断裂：决策权分裂、「看」的物理
  带宽不存在、记忆是表不是工作记忆、BUILD/QUERY 分裂、作业化与长视频经济模型缺失、
  评测无法证明目标行为。六个缺口里只有一个（决策权）已立项开修（032/033，分别 46/106、
  14/90），其余连任务都没开。
- 立场与主诊断一致并经本轮验证确认：**不要再写第七套系统，走 strangler 收编**。本轮新增的
  关键判断是：**「看电影分析剧情」这条愿景线当前被 ASR 缺失物理阻断**（27 部语料片字幕轨
  全为 0，无对白通道），这不是提示词或规划能绕过的，需要单独立项。

### 「跑不起来」的三个层次（分开处置）

| 层次 | 现象 | 处置 | 状态 |
|---|---|---|---|
| 表层 bug | film 脚本 `NameError`（`__main__` 守卫在函数定义前，BUILD 成功后报错退出 1） | 工作区已修（守卫移到末尾 + `--report-only`） | 【实测】`--report-only` EXIT=0，**未提交** |
| 接线断点 | 检索工具桩、timebase 零消费、loop 默认不接管聊天、track/measure/read_text/search_speech missing | 逐条接线，见 §4 Phase 1 | 部分已修（P0-1/2/3/4/6/7/8 已提交） |
| 架构缺口 | 唯一分发、作业化、ASR、长视频经济、外部评测锚点、在线运行时 | 立项，见 §4/§5 | 032/033/040/042 进行中，017 未动工 |

---

## 1. 本轮独立实证（主诊断之外的新事实）

1. 【实测】`scripts/run_film_build.py --report-only --db var/film_lsj.db` **EXIT=0**，
   输出完整报告：2587 镜头 / 1918 场景 / 63 角色簇 / 893 关系（全带证据）/ 9 幕、
   `scenes_with_act=1918, orphans=0, missing_act=0`。今天两次崩溃的构建产物完好，
   只差提交脚本修复。
2. 【实测】`var/film_lsj.db` 与 `var/film_lsj_rerun.db` 字节数一致（5,005,312 B），
   计数级复现成立（SC-009 的逐切点比对仍待跑）。
3. 【实测】`pytest tests/unit -q` 通过（exit 0）。P0 清单 8 项中 7 项已提交
   （81763aa/e68a395/c54a107/da7f775/2f33908），**P0-5（静默回退显式化）未完成**：
   `platform/config.py:343-345` 仍是"失败回退旧路径并如实标注"，无
   legacy/shadow/investigation_only 三态与 CI 门禁。
4. 【勘】`src/panoptes/timebase.py` 与 `intervals.py` 质量高（整微秒时基 + Allen 13 关系 +
   500 组性质测试），但**生产代码零消费**，且 `var/platform.db` 的 schema 版本停在 24，
   V25（timebases/spatial_assertions 两表）未应用——F0 是"库已建、未接线、未迁移"。
5. 【勘】`var/platform.db` 实测：`memory_summaries` 48 行（全 semantic）、
   `negative_findings` **0 行**、`temporal_segments` 21 行（全 free_segment，无 scene/act 层）。
   负记忆库有表无数据——"学习不得自动生效"的闭环从未在生产触发过。
6. 【勘】agent harness 的四个检索工具（`agent/harness/toolkit.py:14-50`）仍是一律
   `service_unavailable` 的桩；真实检索只接在 A1 档（`agent/search_tools.py`）与深推理
   locate（`agent/reasoning/adapters.py`）两条固定路径上，**通用工具环不能自主发起语义检索**。
7. 【勘】媒体层（`src/panoptes/media/`）只支持本地文件：无 URL/RTSP 输入、每次抽帧都是
   完整 ffmpeg 子进程（无解码帧缓存）、上传时 `-count_frames` 精确计数超时 900s
   （`media/probe.py:87-94`，1 小时视频入库要全量解码一遍）、检索索引采样上限 300 帧
   （`retrieval/frames.py:26-31`，1 小时视频 ≈ 每 12 秒 1 帧）。
8. 【勘】一次对话的「看」预算：ReAct 环 = 12 次调用 × 12 帧 = **144 帧封顶**
   （`agent/loop/governor.py` + `platform/config.py:345-354`）；深推理 = 120 帧/300s；
   032 规格自证 `scan(0,180)` 被静默钳成 `scan(0,6)`。**「认真看完一个视频」在物理上不存在**。
9. 【勘】聊天分发仍是**关键词映射**：`intent_rules.py:14-86` 十余张词表 +
   `planning.py` 关键词路由 + `core.py` 正则（`_EVENT_TERMS`/`_OPEN_PATTERNS`/
   `_LOOK_QUESTION_RE`），共 5+ 个分发点——宪法 X（唯一分发入口、禁读映射表）合规度为 0。
10. 【勘】音频/ASR **完全不存在**（全 src 无 whisper/transcribe 实现；
    `film/__init__.py:7` 明示"无对白通道"；probe 只记 `has_audio` 布尔）。

---

## 2. 愿景拆解 × 现状判定

用户愿景：「像 Claude Code 至于 AI Coding 一样的 video agent——在线/离线分析任何视频，
按任务目标动态规划观看方式，快速了解→粗看→精看，围绕目标/上下文/记忆找物体、推理、
分析案件、看电影讲剧情和人物关系；能调小模型和 CV；能快进/回放/抽帧/放大/抠图；
多视频联合；部分替代人工。」

| # | 愿景能力 | 现状 | 判定 | 关键证据 |
|---|---|---|---|---|
| 1 | 任意视频接入（离线） | 本地文件上传→ffprobe→任务链完整 | ✅ 底座可复用 | 【勘】media/probe.py、platform/app.py:742 |
| 2 | 在线视频接入 | 017 规格完整（70 FR/28 SC/145 tasks），后端零代码 | ❌ 仅规格 | specs/017；Q1–Q5 未拍板 |
| 3 | 任务目标动态规划观看 | loop 有 plan→act→revise 闭环，但默认不接管聊天、max_steps=8、失败回退 | 🟡 原型 | 【勘】loop/service.py:316-425 |
| 4 | 快速了解视频内容（目录） | film 有 shots/scenes/acts/characters；监控视频只有 2fps 分段索引；通用 catalog 原语 degraded | 🟡 一条线有、未通用化 | 【勘】tools/registry.py:15-39 |
| 5 | 粗看/精看/逐帧/回放 | scan/focus/zoom/dense_frames 真实可解码；但 12 帧/次、144 帧/会话封顶 | 🟡 带宽被掐死 | §1.8 |
| 6 | 目标驱动找物体 | detect_window（YOLOX COCO 6 类）有；开放词汇检测/按查询跟踪无 | 🟡 窄 | specs/027 |
| 7 | 上下文/记忆推理 | 跨轮 slots 已接（不重扫已看区间）；实体时间线/台账/失效传播未做；负记忆 0 行 | 🟡 半成品 | §1.5；宪法 XI |
| 8 | 案件级推理（事件定性） | 交通事件三元组证据链是全仓最强资产；但 90s 真实样本暴露"invalid 写成未接触"（已修） | ✅ 最强，且刚过真实性门 | c54a107；docs/upgrade-v2/evidence/90s |
| 9 | 看电影讲剧情/人物 | BUILD 结构层真实（零 token、可复现）；QUERY 层（泳道/关系图/回帧补看）0 开工；**ASR 缺失物理阻断对白理解** | 🟡 半程 | specs/040 tasks 9/64；§1.10 |
| 10 | 调用小模型/CV | YOLOX/跟踪/几何/GrabCut 在 perception 完整；但新内核 track/measure 是 missing 桩 | 🟡 资产未接线 | tools/adapters.py:77-125 |
| 11 | 快进/回放/抽帧/放大/抠图 | Web 播放器人可用（seek/倍速/逐帧/胶片条）；agent 工具只有 eyes 5 件 + pose 空壳；抠图（分割/SAM）无 | 🟡 人有、agent 未长齐 | 主诊断 §2 |
| 12 | 多视频联合 | 旧 A4 = 已有任务事件汇总 + dossier，不是联合勘查；loop 无 parent/children | ❌ 演示级 | specs/011 validation §5 |

**矩阵读法**：没有一项是"从零开始"，也没有一项是"完成"。12 项里 8 项 🟡——
这正是"散"的定量表达：每项能力都存在 1–2 个可复用的真实现，但没有任何两项被同一个
执行闭环串起来。

---

## 3. 六个结构性根因（按因果链排序，非并列）

> 主诊断给出七根因（§3.1–3.7），本轮全部验证成立。这里重组为**因果链**：
> R1 是因，R2–R5 是 R1 在四个面上的投影，R6 让你没有能力发现和度量这一切。

**R1 决策权分裂（根因的根因）。** 固定 P0–P6、旧 ReasoningController、openjiuwen ReAct、
superpod、旧 A4、032 loop——六套执行体各自持有调度、账本与答案生命周期。宪法 v1.3.0
（2026-11-09）刚把目标态写死（X 唯一分发 / XI 记忆一等 / XII 单一轨迹），但对应改造
（033 P8 的 S1–S4）任务勾选为 0，分发基线指纹连 JSON 都没登记。聊天主路径仍是
5+ 个关键词分发点（§1.9）。**这就是"加功能不收敛"的机制**：每个新需求都落在某一套
执行体上，越加越散。

**R2 「看」的物理带宽不存在。** Claude Code 之所以是 Claude Code，是因为 Read/Grep/Glob
对代码库的访问是**廉价且无上限**的；我们的 `scan/focus` 对视频的访问是 12 帧/次、
144 帧/会话、每次完整 ffmpeg 子进程（无帧缓存）、索引 300 帧 cap。`scan(0,180)`
被钳成 `scan(0,6)` 时，"先粗看全片"就不是策略问题而是物理问题。叠加 ASR 为零
（§1.10），电影对白这一半信息天然不可见。**R2 是"部分替代人的工作"这条产品承诺的
第一阻断点。**

**R3 记忆是表结构，不是工作记忆。** timebase/intervals 是全仓质量最高的新组件但零消费
（§1.4）；负记忆 0 行（§1.5）；跨轮继承只有 slots 级（视频 ID/时间窗/题型）。
宪法 XI 要求"第几次/多久/谁先谁后必须由时间线与台账回答"——当前没有任何模块
持有实体时间线，这类问题必然靠摘要冒充或答不出。

**R4 BUILD 与 QUERY 分裂。** film（040）有很好的 BUILD（结构、幂等、零 token）但 QUERY
侧 US2/US3/US4 整体未开工；监控侧有 QUERY 用的管线但没有 BUILD 目录（catalog 原语
degraded、2fps 分段索引只是弱目录）。Claude Code 的对应物是：**目录（repo map）是
每次会话的起点，而不是每次提问都从黑盒重新开始**。两个领域各缺一半，且目录格式不统一。

**R5 作业化与长视频经济模型缺失。** `/api/investigations` 仍是同步请求（P0-7 刚提交
runner 但聊天未接）、BUILD 无断点续跑（040 T014 未竟）、45–60 分钟视频零实测、
上传 count_frames 900s 线性代价、一次 2.6h 电影 cards 阶段实测 43 万 token/828s。
「任何视频」的承诺背后没人算过一小时视频的 P95 时延与成本曲线。

**R6 评测无法证明目标行为。** 全部 GT 自产（gt_v2/gt_v3 来自平台已确认报告）、
外部锚点 042（TempCompass 1580 MCQ）0/42 未跑、dr_v1 是 60 题草稿、引用可解析率
曾硬编码 True（同义反复，属宪法 M-4 待修）。**没有独立尺子 → 无法回归 → 每次改动
都不知道变好还是变坏 → 只能靠加功能表达进展 → 加剧 R1。** 这是散的惯性来源。

---

## 4. 落地路线图（strangler 收编，不重写）

> 排序原则：先恢复"可度量"（R6/R1 的最小闭环），再把"看"的带宽打开（R2），
> 然后才是记忆（R3）与目录（R4）；在线（017）永远最后。

### Phase 0 · 本周（恢复基线与可度量性）

| 动作 | 验收门 | 状态 |
|---|---|---|
| 提交 `run_film_build.py` 修复 + 用 `--report-only` 补出两份报告 | 本报告 §1.1 已验证，待提交 | 🔴 未提交 |
| 整理工作树（104+ 项未提交 → 按主题分组提交） | `git status` 干净；分发基线指纹 `contracts/dispatch-baseline.json` 登记（M-5） | 🔴 |
| 完成 P0-5（显式 legacy/shadow/investigation_only 三态 + CI 禁静默回退） | 契约错误/异常必须可见；能力缺失只能显式 degraded | 🔴 |
| 跑 042 外部锚点第一轮（哪怕单帧基线） | TempCompass 子集出第一张对比表，废除"无独立尺子"状态 | 🔴 |
| `citation_rate` 改真解析（宪法 M-4） | 指标不再同义反复 | 🔴 |

### Phase 1 · 2–4 周（唯一内核接管聊天 + 工具接线）

1. **S1–S4 分发收口**（033 P8）：`dispatch()` 唯一入口，只读问题/工具目录/预算/素材状态
   四类输入；A0/A1/A2 合并，A3→`run_pipeline` 工具，A4→for-each+merge。验收门：
   **新增能力时分发模块零改动**（宪法 X 验收门）。
2. **loop 接管聊天**：`investigation_default_mode` 灰度→默认开（先在 21 题调查集 +
   025 的 23 例窗口 GT 上达标）。
3. **接线四个 missing 原语**：`track`/`measure` 复用 perception（MOT/几何已存在）；
   `read_text` 复用 027 的 `read_frame_text`；harness 检索桩换成真 `search_tools.search`。
4. **作业化接线**：P0-7 的 runner 接进聊天异步路径（202 + lease + 逐步快照 + 取消恢复）。
5. **帧缓存 v0**：`<var>/cache/frames/<video_id>/` 镜头关键帧 + 索引帧常驻，eyes 工具
   优先读缓存；验收门：同视频第 2 次勘查的媒体耗时下降 ≥50%。

### Phase 2 · 4–8 周（带宽、记忆、目录——"看电影"成立的最小集）

1. **ASR 进 BUILD**（对白转录 + 说话人分离可选）。选型建议：本机
   faster-whisper/SenseVoice 小模型（符合宪法 III 测量层：许可/确定性/可离线），
   网关 ASR 作语义层备选。验收门：一部 2h 片转录 ≤30min、零外呼；
   `search_speech` 原语从 missing → ready。
2. **统一 CatalogSnapshot**：film 六表 + 监控分段索引 + OCR/ASR 投影成同一目录契约
   （阶段幂等、指纹化）；`catalog/skim` 原语 ready。film 的 shots/scenes/acts 直接收编，
   不重写。
3. **记忆接线**：timebase 成为 EvidencePointer 的时间口径（V25 应用到 platform.db）；
   实体时间线/实例台账落地（033 五对象里的 TargetTemplate/EntityTimeline 先行）；
   负记忆写入条件放宽到"覆盖声明完整 + 人工确认队列"（宪法 XI：学习不自动生效）。
4. **长视频经济**：BUILD 断点续跑（040 T014 剩余）+ 分级预算（目录级零 token、
   精看级按窗口计价）+ 一部 45–60 分钟片的真实 P95/成本报告。
5. **多视频 parent/children**：每路子 run 独立账本，merge 输出 agree/conflict/insufficient。

### Phase 3 · 8 周+（在线，017）

前置：Phase 1 的唯一内核稳定 + 用户拍板 Q1–Q5（§6 D4）。路线维持主诊断 §5.5 三段式
（感知候选→共享测量→有界复核队列），SLO-1 只覆盖前两段。

---

## 5. 目标架构（增量修正，非替代）

主诊断 §5 的目标架构（Clients → WatchSession/Event Log → BUILD → 唯一 Investigation
Kernel → 共享工具 → 唯一事实 → 在线三段）本轮**验证认可**，作为目标态基座。这里只给
四条增量修正，每条都对应一个根因：

**A1. 用 Claude Code 的七个对应物重述架构（对齐 R1/R2）**——让"收编"有明确的映射表：

| Claude Code | 本系统目标态 | 现有可收编资产 |
|---|---|---|
| 文件系统 + fs cache | 媒体内核 + **帧缓存**（Phase 1.5） | media/、film 关键帧、检索索引帧 |
| repo map / codebase index | **CatalogSnapshot**（shots/scenes/acts/OCR/ASR/tracks/entities） | film 六表、temporal_segments、retrieval |
| Read/Grep/Glob 无上限 | scan/focus/zoom/detect/track/measure/ocr/asr/search 白名单工具，**预算投影为成本参数而非硬拒绝**（宪法 IX） | eyes、027 工具、perception |
| 主循环（plan→act→observe→reflect） | Investigation Kernel（032 loop 五转移） | loop/、planner、governor |
| CLAUDE.md / 记忆文件 | Session Memory Projection（时间线+台账，宪法 XI） | memory_summaries、slots |
| Plan mode / 权限确认 | Gates + A3 计划确认（已有） | confirmation.py、run_record |
| evals / 反馈回路 | 外部锚点 + 自产回归双层评测 | 042、025 GT、gt_v2/v3 |

**A2. 音频是一等模态（对齐 R2，主诊断只列为关键缺口，本轮升级为硬阻断）**：
BUILD 阶段必须有 ASR 产物（带时间戳的转录进 CatalogSnapshot），否则"电影剧情/人物关系"
只能靠画面猜对白。27 部语料片字幕轨为 0 是实测事实，没有捷径。

**A3. 「看」的成本模型要显式入账（对齐 R2/R5）**：宪法已要求成本量纲双记；
补一条——**帧预算必须表达为"每分钟视频的可看帧数密度"，并作为能力声明的一部分**
（如 standard 档 2fps 密度、deep 档 12fps 窗口密度），用户选档看到的是密度与价格，
不是内部阶段名（宪法 IX/X）。

**A4. 明确不做什么**：① 不训练通用 VLM（语义层永远外购/网关）；② 不做第七套执行体
（含不做"电影专用 agent"——film QUERY 走同一内核）；③ 在线在 Phase 1/2 完成前不动工；
④ 不宣称实时告警（boundary: bc_no_realtime_claim 仍然有效）。

---

## 6. 需要用户拍板的 5 个决策

| # | 决策 | 选项与建议 | 影响 |
|---|---|---|---|
| D1 | **主线优先级** | a) 电影叙事线（040 QUERY + ASR）b) 监控调查线（S1–S4 + 工具接线）c) 通用问答线。建议：Phase 1 先 b（决策权收口是所有线的公共前置），Phase 2 主攻 a（电影是最能对外证明"像人看片"的场景，且 BUILD 资产最新鲜） | 决定 Phase 2 排序 |
| D2 | **ASR 方案** | a) 本机 faster-whisper/SenseVoice（离线、免费、符合宪法 III）b) 网关 ASR（快、花钱、走语义层）。建议 a 为主 b 兜底 | 一部 2h 片的 BUILD 时延/成本 |
| D3 | **单次调查成本上限** | 电影级调查允许花多少 token/墙钟？（实测参照：cards 阶段 43 万 token/828s 每 2.6h 片）。没有这个数，预算断路器只能沿用监控口径，电影线会处处触顶 | Phase 2 预算参数 |
| D4 | **017 的 Q1–Q5**（硬件/路数/形态/HLS/SLO 转正时机） | 维持 spec 建议默认值即可开工，但需用户确认（spec 明言口径属主在用户） | 仅影响 Phase 3 |
| D5 | **收编路线确认** | 是否接受 strangler（本报告 §4）而非重写。主诊断与本报告一致建议 strangler | 全局 |

---

## 7. 与既有文档的关系

| 既有文档 | 本报告动作 |
|---|---|
| `AGENTIC-VIDEO-DIAGNOSIS-AND-TARGET-ARCHITECTURE-2026-11-10.md` | 七根因与目标架构**全部验证成立**；其 §0.2 的 focus AttributeError / indexed→is_full 已被 P0-1/P0-3 提交修复（本报告 §1.3 更新状态） |
| `specs/032`（46/106）、`specs/033`（14/90） | 完成度核实；033 缺 validation.md 属实（GOV 门） |
| `specs/040`（9/64 + 12 半） | tasks 勾选核实；BUILD 可复现性获得第二轮实测支持；US2/3/4 未开工属实 |
| `specs/017` | Q1–Q5 原文核实，维持"未拍板、不拍板不开工" |
| AGENTS.md「当前真实状态」 | 已滞后于仓库（未记载 032/033/040/042 与 loop/jobs/film 模块），建议下轮同步 |

---

## 8. 一段话总结

这个仓库的问题从来不是能力缺失——检测、跟踪、测量、检索、证据链、报告、电影结构构建
都是真资产，今天还刚证明了 1:52:40 的电影能零 token、可复现地建成结构索引。问题是
**六套执行体把同一份注意力切成六个互相看不见的孤岛**，而"像人一样看视频"需要的恰恰是
一条贯通的注意力链：目录 → 计划 → 看 → 记 → 改判 → 收工。宪法 v1.3.0 已经把目标态
写清楚了，032/033 已经把新内核的地基打了一半；现在需要的不是新能力，而是**停止增加
并行真相，把 Phase 0 的五件事做完，然后让唯一内核接管聊天**。之后每一步（帧缓存、
ASR、目录统一、多视频）都是在同一条链上加带宽，而不是再加一套系统。
