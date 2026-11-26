# Feature Specification: 外部锚点评测（External Anchor Evaluation）

**Feature Branch**: `042-eval-external-anchor`

**Created**: 2026-11-09

**Status**: Draft（规格 + 计划完成；**实现按 tasks.md 勾选为准**，两个锚点源形态不同，见下文）

**Implementation Status（2026-11-17 对账）**: 本规格覆盖**两个**外部锚点源——TempCompass（冲突对 + 单帧基线对照，
形态为 parquet + 随包视频）与 MINERVA（带人工 reasoning 轨迹 + 视频不可托管，形态为 JSON + YouTube ID）。
**MINERVA 的数据侧已落地**（工具、题表、选集、溯源、视频 manifest、边界测试）；**TempCompass 侧尚未落地**
（`src/panoptes/eval/anchor.py` 与 `scripts/eval_anchor.py` 尚不存在）。**两个锚点都跑过真实推理并给出成绩
之前，任何产物里都不允许出现锚点成绩数字。** 任务与 FR 的追溯见 [tasks.md](./tasks.md)。

**Input**: 系统评审与外部调研的共同结论——"**所有数字都来自自产 GT**"是当前最致命的问题：唯一真实事件级实测是 0/5（**口径**：2026-10-20 的 5 段种子中 4 段正样本未按 GT 定型、1 段负样本 0 事件**判对**；把负样本算进召回分母会失真，因此**任何引用都必须带这条括注，且不得写成「0/5 召回率」**）；`dr_v1` 60 题里 56 题期望拒答；窗口级 GT 的 gold 取自平台自身报告；`citation_rate` 的 `accessible` 是硬编码 `True`。在此之前，任何"变好了"的说法都不可证伪。

## 背景与定位

我们缺的不是功能，是**一把不是自己造的尺子**。

| 现状 | 问题 |
|---|---|
| `specs/002/validation-2026-10-20.md`：事件级 0/5（4 正样本未按 GT 定型 + 1 负样本判对；**不是** 0/5 召回） | 唯一一次真实测量，之后没再跑过 |
| `eval/dr_v1.yaml`：60 题，56 题期望"拒答" | 拒答即通过 → 评测退化为"话术匹配" |
| `specs/025/gt.json`：gold 来自平台自己的报告 | 自产 gold 只能做回归，不能做准确率 |
| `citations.py:17`：`"accessible": True` 硬编码 | 引用可解析率是同义反复 |

**本规格交付的是一台"外部锚点"**：用**别人标注的题、别人提供的视频**，跑我们的完整系统，出可对外的数字，并且**与内部 0/5 同表并列**。

### 为什么选 TempCompass（已核实）

| 项 | 事实（一手核实） |
|---|---|
| 出处 | 北大 / 港大 / 华为诺亚 · ACL 2024 Findings · [arXiv 2403.00476](https://arxiv.org/abs/2403.00476) |
| 数据 | HF `lmms-eval/TempCompass` **公开、非 gated**；`tempcompass_videos.zip` + 四个 parquet（**文件名未在本机核实**，以 T007 查 HF API 的结果为准）；总存储约 419MB |
| 题量 | multi-choice **1580** / yes-no **2453** / caption-matching 1503 / captioning 2004 |
| 许可 | **CC BY-NC 4.0（仅学术研究）** |
| 关键设计 | **冲突视频**：两段视频静态内容相同、只改时间关系（正放 / 倒放 / 变速 / 换序）→ **单帧偏见与语言先验都无法取巧** |
| 维度 | action / direction / speed / order / attribute_change 等 9 个时序方面 |

**它为什么正好打在我们的要害上**：我们的核心主张是"**跨时推理、不是看几帧然后编**"。TempCompass 的冲突对**只**能靠时间信息区分——如果我们的系统在两段上给出**相同答案**，就等于当众承认自己在吃静态偏见。

### 为什么选 MINERVA（第二个锚点源，已核实）

> 2026-11-17 增补。TempCompass 的**冲突对**设计是 042 的核心实验，但它的形态假设
> （parquet + 随包视频 + `pyarrow` 可选依赖）在本仓库**尚未落地**；MINERVA 是**数据侧已经跑通**的
> 第二个锚点源。**两个都保留**：TempCompass 保留"冲突对 + 单帧基线对照"实验，MINERVA 提供
> "带人工 reasoning 轨迹 + 视频不可托管"的过程可核形状。二者失败模式不同，
> **不得合并分母、不得互相替对方背书**。

| 项 | 事实（一手核实） |
|---|---|
| 出处 | Google DeepMind `neptune` 仓库 · MINERVA（arXiv:2505.00681） |
| 标注 | `https://storage.googleapis.com/neptunedata/minerva.json`——本机落地 **1269 题 / 184 视频**，**100% 带人工 reasoning 轨迹（含 mm:ss 时间戳）**；`https://storage.googleapis.com/neptunedata/neptune_full.json`——**2955 题 / 2175 视频**，带技能标签、**无** reasoning 轨迹 |
| 题型 | 5 选 1（Counting / Object Recognition / Event Occurence / Listening / Temporal Reasoning / Reading / Numerical Reasoning / Spatial Perception / Cause and Effect / Counterfactual …） |
| 许可 | **CC BY 4.0**（`neptune` 仓库声明，适用标注与配套材料）；**视频本身是 YouTube 上的第三方内容** |
| 视频托管 | **不托管**——只给 YouTube ID。本项目**不重分发**视频 |
| 关键设计 | 每题带**人工 reasoning 轨迹** → 可与模型自报的证据时间做**区间重合**核对（"过程可核"），这是 TempCompass 没有的形状 |
| 论文量级 | 论文报告 1515 题 / 223 视频（人类 92.54 / 最佳模型 66.20；见本仓库 `specs/012-video-deep-reasoning/research.md` 的登记）。**本机 `minerva.json` 是其子集（1269 题 / 184 视频）**——对外引用必须写清用的是哪一份 |

**本机现状（2026-11-17 核实）**：

| 产物 | 位置 | 状态 |
|---|---|---|
| 工具 | `scripts/anchor_minerva.py`（`prepare` / `videos` / `status`；`prepare --require-local` 只选本地已有视频；`videos` 用 yt-dlp 断点续传并写 manifest） | ✅ 存在 |
| 标注 | `var/anchors/minerva/{minerva.json,neptune_full.json}` | ✅ 已落地 |
| 题表 | `var/anchors/minerva/items_minerva.jsonl` | ✅ **1269 行** |
| 选集 | `var/anchors/minerva/selection.json` | ✅ **66 题 / 22 视频**，三档时长 **18 / 24 / 24**（<5min / 5–15min / >15min），**本地零缺失** |
| 视频 | `var/anchors/minerva/videos/` | ✅ **30 个 mp4，约 1.5GB**（全部 gitignore，不入库） |
| 溯源 | `var/anchors/minerva/SOURCE.json`（URL / 时间 / sha256 / 许可 / notice）、`videos.manifest.json` | ✅ 存在 |

**诚实边界（必须写进报告"已知局限"）**：

- YouTube 下载在早期一轮 24 个视频里有 **3 个失败**（`videos.manifest.json` 记 `timeout` 与分片残留；
  终端原始报错为 `Please sign in` / `The page needs to be reloaded` 的登录墙与机器人校验）。**无 cookie 无解**，
  因此选集用 `--require-local` 收敛到 **22 视频 / 66 题**——**这是可复现性限制，不是"已跑全量"**。
- MINERVA 是**选择题**锚点，**不是**事件级 GT；它的成绩只能表述为"外部锚点上的选择题准确率"。
- MINERVA 属 `non_independent_regression` / 外部锚点，**不得**进入 043 的 SC-008 / SC-009 认证分母。

## 关键决定

| # | 问题 | 决定 | 理由 |
|---|---|---|---|
| D1 | 锚点源用几个？ | **两个，形态不同、互不替代**：TempCompass（**冲突对 + 单帧基线对照**的唯一来源，parquet + 随包视频）、MINERVA（**带人工 reasoning 轨迹 + 视频不可托管**的过程可核来源，JSON + YouTube ID）。第三个（TemporalBench/Vinoground）仍列可选扩展 | 把两种形态塞进一条管线会把两边的失败模式混在一起；分开保留才能分别如实记录失败，也才能分别写清许可边界（CC BY-NC vs CC BY） |
| D2 | 我们的自由文本怎么对到选项？ | **锚点模式提示词**要求直接给选项字母；匹配失败即**拒答**，拒答**计入分母**（不许丢弃） | 丢样本是最常见的作弊方式 |
| D3 | 要不要用 LLM 当裁判？ | MCQ / yes-no **禁止**（规则判定）；caption 类才允许，且必须标注"二手裁判" | 用另一个模型当 GT 等于把别人的偏见当尺子 |
| D4 | 怎么证明"我们真的用了时间"？ | **同系统单帧基线**：同题同视频只给 1 帧，比较 `pair_acc` 与 `same_answer_rate` | 这是唯一不依赖外部系统的内部对照 |
| D5 | 选项顺序会不会造成位置偏见？ | 固定原题顺序跑一次；再跑一次**选项洗牌**并报告两次差异 | 位置偏见是 MCQ 的经典伪影 |
| D6 | 数据能不能进仓库？ | **不进**。`var/anchors/` + `.gitignore`；产物只记录版本与 hash | CC BY-NC + 体积 |

## 范围与边界

| 类别 | 是否在本规格 | 说明 |
|---|---|---|
| 数据获取、校验、离线存放、许可登记 | ✅ | 一次性、可复现 |
| 锚点运行器（把外部题喂给现有系统，不改系统） | ✅ | **不改分发、不改原语**（宪法 X 草案 / 033 DI） |
| 答案映射与规则判分 | ✅ | 含拒答处理 |
| **单帧基线对照** | ✅ | 本规格的核心 |
| 报告契约（与内部 0/5 同表） | ✅ | 缺一不得对外引用 |
| **第二个锚点源（MINERVA：JSON + YouTube ID + yt-dlp）** | ✅ | **数据侧已落地**（题表 / 选集 / 溯源 / 视频 manifest）；判分、报告与真实运行**未做** |
| MINERVA 的视频再分发 | ❌ | 视频是 YouTube 第三方内容，只作内部评测输入，**不重分发** |
| MINERVA 成绩进入 043 认证分母 | ❌ | MINERVA 属 `non_independent_regression` / 外部锚点，不进 043 的 SC-008 / SC-009 |
| 第二个 benchmark（TemporalBench / Vinoground） | ⚠️ 可选 | 首个跑透后再加 |
| captioning 类的 LLM 裁判 | ❌ | 首版不做 |
| 用锚点成绩对外宣称产品准确率 | ❌ | **禁止**：CC BY-NC 数据 + MCQ 口径 ≠ 安防召回率；MINERVA 同理（选择题口径 ≠ 事件级召回） |
| 训练 / 微调 / 权重 | ❌ | 不做 |

## User Scenarios & Testing

### User Story 1 - 平台负责人：第一次能拿出"不是自己批的卷子" (Priority: P1)

把 TempCompass 的题和视频拉到本机，用**现有系统**跑一遍，得到 acc / 拒答率 / 冲突对表现，并且知道每一题的证据帧。

**Why this priority**: 没有外部数字，所有内部改进都无法证明；有它，才有讨论"变好了没"的共同语言。

**Independent Test**: 在无网络环境用已下载数据重跑，两次结果差异 ≤1pp。

**Acceptance Scenarios**:

1. **Given** 数据已下载并校验，**When** 跑 multi-choice 抽样 200 题，**Then** 产出每题记录（题号/维度/答案/是否拒答/证据帧）+ 汇总。
2. **Given** 一次跑完，**When** 复跑，**Then** 汇总差异 ≤1pp（同模型档位、同 prompt 版本）。
3. **Given** 许可为 CC BY-NC，**When** 生成报告，**Then** 报告头部标"学术研究用途，不构成产品准确率声明"。

---

### User Story 2 - 客户/评审：凭什么说你们真的在看"时间" (Priority: P1)

同一批题，一段视频正常看、一段只给单帧。若我们只是靠单帧偏见，两段会给出**同样的答案**；若真的用了时间，冲突对上的答案应当不同且都对。

**Why this priority**: 这是"跨时推理"这个卖点唯一可证的实验。

**Acceptance Scenarios**:

1. **Given** 冲突视频对（正放 / 倒放），**When** 跑完整系统，**Then** 报告 `pair_acc`（两段都对的比例）与 `same_answer_rate`（两段答案相同的比例）。
2. **Given** 同一批题的单帧基线，**When** 对比，**Then** 我们的 `pair_acc` 高于单帧基线，且 `same_answer_rate` 低于基线。
3. **Given** 某维度我们的表现低于单帧基线，**When** 汇总，**Then** 报告必须如实列出该维度并解释（不许只报平均）。

---

### User Story 3 - 研究员：外部成绩与内部 0/5 同表并存 (Priority: P2)

一张表里同时有：外部锚点成绩、内部 0/5、窗口级 GT 结果。三者不互相掩盖，各自标注口径与 GT 来源。

**Acceptance Scenarios**:

1. **Given** 一份锚点报告，**When** 打开首页，**Then** 首屏即见三行对照表，每行标 GT 来源。
2. **Given** 内部指标缺失（如未重跑 0/5），**When** 生成报告，**Then** 该行写"未测"，不得留空或推测。

---

### User Story 4 - 研究员：第二个锚点源（MINERVA）能跑，且它的边界写在明处 (Priority: P2)

用 MINERVA（5 选 1、每题带人工 reasoning 轨迹与时间戳）做**第二个外部锚点**：
数据可复现地落到本机、许可写清、选集口径公开、失败逐条登记；成绩只能以
"外部锚点上的选择题准确率"出现，**不得**进入 043 的认证分母。

**Why this priority**: TempCompass 的冲突对实验需要一个尚未落地的大件（parquet + 随包视频）；
MINERVA 的数据侧已经跑通，能立刻给仓库一个**真实的第二个锚点形状**，也让"外部尺子"这件事
不再押在单一数据集上。

**Independent Test**: 在**已有本地视频**的选集上，零网络重跑"prepare → 题表 → 选集"，
得到同一份题表行数、同一份选集题数/视频数与同一份许可声明；下载失败的条目逐条可查。

**Acceptance Scenarios**:

1. **Given** 标注 JSON 已下载，**When** 跑 `prepare`，**Then** 产出题表（`items_*.jsonl`）、选集（`selection.json`，含三档时长分布与题数/视频数）与溯源（`SOURCE.json`，含 URL / 时间 / sha256 / 许可）。
2. **Given** 某视频因登录墙 / 机器人校验取不到，**When** 跑 `videos`，**Then** 该条在 manifest 里记为失败并带原因，**不得**静默丢弃；选集收敛到本地实际可用的子集，报告必须写明"这是收敛后的子集，不是全量"。
3. **Given** MINERVA 侧产出任何对外文案，**When** 检查措辞，**Then** 只出现"外部锚点上的选择题准确率"，且**不出现**产品准确率 / 事件召回率 / 安防结论；**并显式声明不进 043 的 SC-008 / SC-009 认证分母**。

## Requirements

### 数据与许可

- **FR-001**: 系统 MUST 提供一条可复现的数据获取命令，把 TempCompass 的题目 parquet 与视频包下载到 `var/anchors/tempcompass/`，并记录 URL、下载时间、文件 hash。
- **FR-002**: 数据 MUST NOT 进入版本库；`.gitignore` 必须覆盖 `var/anchors/`；仓库内只允许存"版本 + hash + 获取脚本"。
- **FR-003**: 许可 MUST 被显式记录，并**按锚点源分别声明**（TempCompass = **CC BY-NC 4.0，仅学术研究**；MINERVA / Neptune = **CC BY 4.0**），并在任何产出的报告头部自动带上该声明。把两者混写成同一个许可的产物视为不合规。
- **FR-004**: 数据完整性 MUST 可校验（文件数 / 视频可解码抽查 ≥10 条）；校验失败 MUST 中止并报出缺哪个文件。

### 运行与映射

- **FR-005**: 锚点运行器 MUST 复用统一生产会话入口（经 `core.handle_turn` → `InvestigationSession` / `SessionRuntimeAdapter`），MUST NOT 为锚点新增分发分支或专用捷径（宪法 v1.4.0 原则 X「唯一执行循环」；旧 `agent/loop/service.py::run_once` 已退役）。 **唯一允许的评测策略级参数**：单帧对照臂通过会话/评测工具策略注入 `single_frame_t: float | None = None`——它属**对照臂证据策略**，不改变意图/任务分发、不新增分发分支；主臂 MUST 以 `single_frame_t is None` 断言（T025）。
- **FR-006**: 锚点模式 MUST 在提示中要求"直接给出选项字母"；映射失败 MUST 记为**拒答**，MUST NOT 丢弃该题。
- **FR-007**: 拒答 MUST 计入分母（按错误计），并单独报告拒答率。
- **FR-008**: MCQ 与 yes/no MUST 使用规则判定；MUST NOT 调用模型当裁判。
- **FR-009**: 每题结果 MUST 记录：video_id、维度（dim）、题目、系统答案、是否拒答、耗时、token、证据帧。
- **FR-010**: 系统 MUST 记录本次使用的模型档位、prompt 版本、工具开关，供复现。

### 对照与判据

- **FR-011**: 系统 MUST 提供**单帧基线**：同一题、同一视频、只给 1 帧（默认取中点帧），其余流程一致。
- **FR-012**: 报告 MUST 给出四项指标：`acc`（拒答计错）、`refusal_rate`、`pair_acc`（冲突对两段都对）、`same_answer_rate`（冲突对两段答案相同）。
- **FR-013**: 指标 MUST 按维度（action / direction / speed / order / attribute_change …）分别给出，MUST NOT 只给平均。
- **FR-014**: 证据覆盖率 MUST 报告：带 ≥1 证据帧的答案占比。
- **FR-015**: 至少跑一次**选项洗牌**对照，并报告洗牌前后 `acc` 差异；差异 >5pp MUST 在报告中标为"存在位置偏见风险"。

### 诚实与对外口径

- **FR-016**: 报告 MUST 首屏给出三行对照：外部锚点 / 内部 0/5 / 窗口级 GT，各自标注 GT 来源与是否独立。
- **FR-017**: 内部指标未测时 MUST 写"未测"，MUST NOT 用外部成绩替代或推测。
- **FR-018**: 报告 MUST NOT 把 MCQ 准确率表述为事件召回率或产品准确率；措辞固定为"外部基准上的选择题准确率"（锚点路径上的同义固定措辞为"**外部锚点上的选择题准确率**" / "multiple-choice accuracy on an external anchor (external benchmark)"）。二者指同一口径，**任一锚点源都不得改写成别的说法**。
- **FR-019**: 任何对外文案引用锚点成绩时，MUST 同时引用拒答率与单帧基线对照，缺一不得引用。

### 成本与可复现

- **FR-020**: 每次运行 MUST 输出总耗时、总 token、每题均耗；纳入现有成本口径。
- **FR-021**: 同配置重跑的 `acc` 差异 MUST ≤1pp；超出 MUST 报"不稳定"并给出可能原因（模型抖动 / 超时 / 拒答波动）。

### 第二个锚点源：MINERVA（数据集身份、许可、复现性、口径）

- **FR-022**: 每个锚点源 MUST 记录**数据集身份与溯源**：来源 URL、论文/仓库出处、获取时间、文件 sha256 与条目计数（题数、视频数）；溯源 MUST 落在与数据同目录的 `SOURCE.json`，仓库内只留"版本 + hash + 获取脚本"（与 FR-002 一致）。
- **FR-023**: 许可 MUST **按锚点源分别声明**：TempCompass = **CC BY-NC 4.0（仅学术研究）**；MINERVA / Neptune = **CC BY 4.0**（`neptune` 仓库声明）。任何把两者混写成同一个许可的产物视为不合规；许可声明 MUST 同时出现在报告头部与 `SOURCE.json`。
- **FR-024**: 锚点源**不托管视频**时（MINERVA 只给 YouTube ID），系统 MUST 如实记录**复现性限制**：视频不随数据集分发、获取依赖第三方平台、失败逐条登记原因；选集 MUST 收敛到**本地实际可用的子集**并声明收敛后口径，**不得**把收敛后的子集说成"全量"。
- **FR-025**: MINERVA 侧的成绩 MUST 以固定措辞表述为"**外部锚点上的选择题准确率**"（en: "multiple-choice accuracy on an external anchor (external benchmark)"）；MUST NOT 表述为产品准确率、事件召回率、时间定位准确率或安防结论。MINERVA 属 `non_independent_regression` / 外部锚点，**MUST NOT** 进入 043 的 SC-008 / SC-009 认证分母。
- **FR-026**: 抽样与选集 MUST 声明：MINERVA 侧按**视频时长三档**（<5min / 5–15min / >15min，以 reasoning 轨迹最晚时间戳作代理）分层，每视频题数与题型去重规则公开；抽样只用于跑通管线，**MUST NOT** 被表述为准确率声明。
- **FR-027**: 任何失败（下载失败、超时、登录墙/机器人校验、字段缺失、超限）MUST 逐条写入可核对的记录（manifest / 逐题记录），MUST NOT 被静默丢弃或用空值掩盖。

### Key Entities

- **锚点数据集（Anchor Dataset）**：外部 benchmark 的题目 + 视频 + 标注 + 版本 hash + 许可。
- **冲突对（Conflicting Pair）**：静态内容相同、时间关系不同的两条视频；用于检测单帧偏见。
- **锚点运行（Anchor Run）**：一次完整评测，含配置快照、逐题记录、汇总指标。
- **逐题记录（Item Record）**：题号、维度、系统答案、是否拒答、证据帧、成本。
- **对照表（Comparison Table）**：外部锚点 / 内部实测 / 窗口级 GT 三行并列。
- **锚点题表（Anchor Items）**：规范化后的一行一题（`item_id` / `dataset` / `video_id` / `question` / `options` / `answer_key` / `reasoning` / `reasoning_timestamps` / `duration_bucket` / `evaluation_protocol`）。
- **溯源清单（SOURCE.json）**：某个锚点源的 URL / 获取时间 / sha256 / 许可 / 用途声明。
- **视频清单（Video Manifest）**：每个 YouTube ID 的获取结果（`ok` / `failed` + 原因 + sha256），失败条目**逐条保留**。
- **选集（Selection）**：从题表里挑出的可跑子集（题数 / 视频数 / 时长分档 / 是否本地齐备）。

## Success Criteria

- **SC-001**: 能在**数据与判分离线**的条件下跑通 multi-choice 全 1580 题（或明确声明的抽样集，≥300 题），并产出逐题记录。
  **口径限定（2026-11-09 分析后固定）**：推理走外部模型网关，**数据离线 ≠ 推理离线**。因此本规格区分两条口径——
  ① `replay` 口径：同一批 `predictions.jsonl` 离线重算指标，差值 MUST 为 0（本 SC 只覆盖这一条）；
  ② 真实重跑口径：需要模型档案与网关可达，两次重跑 `acc` 差异 ≤1pp（归 SC-006）。
  无可用模型档案时 MUST 记 `BLOCKED` 并写明缺什么，**不得写成 0 分**。
- **SC-002**: 报告 100% 包含四项指标 + 分维度拆分 + 证据覆盖率；缺任一即为不完整。
- **SC-003**: 冲突对 `pair_acc` 高于单帧基线 ≥15pp（首值 provisional，以首轮实测为准；达不到必须如实写"未证明跨时优势"）。
- **SC-004**: `same_answer_rate` **至少低于单帧基线 5pp**（同口径、同题集），否则判"未证明显式利用时间信息"。差值必须与判定一起报出；低于但 <5pp 时判"有方向、未达显著"，同样不得写成"证明显式利用时间信息"。
- **SC-005**: 带 ≥1 证据帧的答案占比 100%。
- **SC-006**: 同配置两次重跑 `acc` 差异 ≤1pp。
- **SC-007**: 报告首屏三行对照表 100% 存在，且内部行未测时显示"未测"。
- **SC-008**: 报告头部许可声明 100% 存在；对外引用缺少拒答率或单帧对照的次数为 0。
- **SC-009**: 单题平均耗时与 token 可查询；全量 1580 题的总成本可预估，**口径**：开跑前按“抽样 n 题实测 × 外推倍数”落盘一份预估（含 token 与墙钟），全量跑完后与实测比对，**误差 ≤20%**；预估文件缺失或跑完才补写即判不通过。
- **SC-010**: MINERVA 侧 MUST 产出可核对的**选集与溯源记录**（题表行数、选集题数/视频数与时长分档、下载失败条数与原因、许可声明与 sha256），并 MUST 在任何产物中保持 FR-025 的固定措辞。**本 SC 不含任何准确率阈值**：真实推理未跑前 MUST NOT 出现锚点成绩数字；跑过后也不得把该数字写成产品指标。**MINERVA 成绩 MUST NOT 计入 043 的 SC-008 / SC-009 分母。**

## Assumptions

- **事实假设**：TempCompass 数据公开可下载（已核实 HF 非 gated、419MB、四个 parquet **数量**）；**具体文件名未核实**；本机网络对 huggingface.co 可达（已实测 200）。
- **口径假设**：MCQ 准确率只用于**内部改进的方向判断**与**外部可比性**，不作为产品指标；产品指标仍是事件级召回/误报/时延，需要自己的 GT（006）。
- **抽样假设**：全量 1580 题若受成本限制，允许先抽 300 题，但 MUST 声明抽样方式（分层：按 9 个维度均匀），且不得在抽样跑完后改口称"全量"。
- **许可假设**：CC BY-NC 允许研究与评测使用；我们不重分发数据、不基于其训练、不对外宣称产品能力。
- **系统假设**：现有对话入口能处理"给一段视频 + 一道题"的最小场景；若某维度需要新工具（如 order 需要时间线），本规格**只暴露缺口，不在锚点里补功能**。
- **风险假设**：短视频 + 无音轨 + 我们的"无对白"设定，可能与 benchmark 的预期输入形式不完全一致；这类偏差 MUST 在报告"已知局限"中写明，不得隐去。

### MINERVA 侧的追加假设（2026-11-17）

- **溯源假设**：两个标注 JSON 公开直连、无需鉴权（本机已落地并记录 sha256）；本机 `minerva.json` 为论文 1515 题的**子集**（**1269 题 / 184 视频**），`neptune_full.json` 为 **2955 题 / 2175 视频**——引用时必须写清用的是哪一份，不得混用论文量级。
- **视频假设**：视频**不可随数据集分发**，获取依赖第三方平台；同一 YouTube ID 在不同时间/出口可能取不到（登录墙 / 机器人校验，本机实测 3/24 失败，无 cookie 无解）。因此"可复现"的准确含义是"**给定本地已落盘的视频 + 已记录的 sha256** 可复现"，而不是"任何人重跑都能拿到同一批视频"。
- **口径假设**：MINERVA 的 reasoning 轨迹是**人工**过程标注，可用于"模型自报的证据时间是否落在人工认为相关的区间"这一**过程核对**；它**不是**事件级 GT，因此不改变 042/043 的任何产品指标口径，也不进 043 的认证分母。
- **许可假设**：MINERVA / Neptune 标注按 `neptune` 仓库声明为 **CC BY 4.0**；**视频是 YouTube 第三方内容**，我们只作内部学术评测输入、**不重分发**、不基于其训练。
- **分工假设**：TempCompass 承担"冲突对 + 单帧基线"（US2），MINERVA 承担"过程可核 + 不可托管视频"（US4）；**两者的数字不得合并成一个分母，也不得互相替代**。
