# Implementation Plan: 视频深度推理（Video Deep Reasoning）

**Branch**: `012-video-deep-reasoning` | **Date**: 2026-10-24 | **Spec**: [spec.md](./spec.md)

**Input**: `specs/012-video-deep-reasoning/spec.md`（US1–US10，FR-001–FR-098，SC-001–SC-050）

## Summary

本方案不训练或引入新的视频模型，而是在现有 V13、分层索引、证据记忆和 `agent/reasoning/` 代码基线上，建立“开放目标 → 动态任务图 → 大小模型与工具协同 → 多假设证据验证 → 渐进式人机共同核验”的系统推理平台：

1. **开放目标**：TaskContract 表达用户目标、输出、范围、假设、风险、期限、预算、版本化 AnalysisRule 与请求产物；T1–T8 只作评测标签。
2. **动态编排**：版本化 TaskGraph 按证据缺口修订；简单问题单步完成，复杂问题按需多轮，模型提议、确定性 Policy 放行。
3. **能力路由**：免费信号、小模型、快 VLM、确定性工具和强模型按子任务协同，RoutingDecision 记录选择与升级原因。
4. **候选保真**：原始命中区间从检索/免费信号一直保留到观察窗口，杜绝长段中心导致的定位漂移。
5. **观察保真**：逐帧/逐片段记录真实来源；一次模型调用只能形成一个独立 corroboration group。
6. **多假设验证**：支持、反证、备选解释和未知并存；检索召回与 oracle-evidence 融合分别评测。
7. **发布保真**：执行、证据、前提三轴状态由 Answer Gate 与正文、Claim、负记忆统一校验；初步与最终回答版本化。
8. **运行可恢复**：统一 chat 入口支持异步受理，V14 持久事件提供真实进度、计划变化、确认、取消、纠错和刷新恢复。
9. **成本与时效可解释**：所有调用逐次入账；分别测量受理、真实进度、首个证据、部分验证和最终验证时延。
10. **真实效果后验**：先过候选、帧证、时序、引用、状态与成本门，再比较始终快、始终强、单次抽帧和消融的质量－时延－成本 Pareto。
11. **关联与否定分层**：TaskContract 显式记录 video_grounding；与视频无关、无法由视频核实、覆盖不足无法确认和具备否定资格的没有分别发布。
12. **可靠性与同源报告**：AnswerSnapshot 携带带适用域和校准版本的 ReliabilityAssessment；交通与通用报告只从固定回答快照投影，事实与引用不另起事实源。
13. **受控持续改进**：当前运行 Correction 与后续 FeedbackRecord 分离；模型、提示词、路由、Policy、pack、模板和校准只能经评测、审批、灰度及回滚门发布。
14. **自定义规则与标注证据**：数量、停留和区域关系由确定性测量执行 accepted 用户规则；EvidenceArtifact 以不可改原帧和可重算 overlay 交付截图／片段，原因与行为只经多假设证据链发布。

当前代码和 fixture 仅是实现基线。本计划完成代表**目标设计冻结**，不代表真实准确率、长视频能力、性能或成本已经验证。

## Technical Context

**Language/Version**: Python 3.11+；前端沿用零构建 HTML/JavaScript。

**Primary Dependencies**: 既有 FastAPI、Pydantic、SQLite/PostgreSQL、ffmpeg/ffprobe、OpenAI 兼容模型网关、EmbeddingGemma 2、YOLOX/MOG2、numpy/OpenCV。不新增深度学习运行时、专有视频模型或外部消息总线。

**Storage**: 复用既有关系库与对象存储。保留 V13 的 `temporal_segments`、`memory_summaries`、`negative_findings` 和 `index_records.segment_id`；新增 V14 `agent_run_events`。CandidateWindow、TimeAssertion、Coverage v2、成本明细与 v2 trace 存在 RunRecord JSON；Observation/Claim 继续复用既有证据表，不复制证据。

**Testing**: pytest unit/integration/contract/security；模型使用确定性桩，CI 不依赖真实付费网关。真实网关、真实长视频、性能和成本评测是单独人工触发的发布门，不得用桩结果替代。

**Target Platform**: Linux 服务器、本地私有化与边缘节点；沿用 docker compose。数据库可为 SQLite 或 PostgreSQL，事件补发不依赖单一进程或单一 worker。

**Project Type**: 单项目 Python 包 + 零构建 Web + CLI。

**Performance Goals**（目标值，当前未验证）:
- 正常负载下异步受理 p95 ≤2 秒，首个真实执行事件 p95 ≤5 秒；伪造进度不计入。
- 分别报告首个可行动证据、部分已验证回答、最终已验证回答的 p50/p95 与期限内完成率；不用首个 token 冒充有效时效。
- 5–15 分钟视频端到端深度问答 p95 ≤5 分钟；
- 60 分钟视频建索引 p95 ≤15 分钟，定向问答 p95 ≤5 分钟（不含建索引）；
- 5–15 分钟视频单次问答中位 ≤25 次视觉模型调用、≤80K 输入 token；
- 标准档单次问题 ≤45 帧，宽度 ≤640px、JPEG q72；叙事档仅按宪法用于可选连续校验。
- 路由与始终快／始终强模型对照报告质量－时延－成本 Pareto；目标为相对始终强模型中位成本下降 ≥20% 且答案可接受率下降 ≤2 个百分点，未实测前不是能力结论。

**Constraints**:
- L0 免费信号先于模型调用并覆盖 100% 时长；索引缺口与解码缺口必须显式记录。
- 所有结论落 Observation/Claim/Citation；事件 confirmed 遵循证据三元组、独立证据与人工复核。
- 预算降级固定为“降低抽帧密度 → 合并或加大候选窗口以减少调用 → 跳过可选连续校验/复核”，全程可见且不得丢命中锚点。
- 所有新查询带 `tenant_id + user_id`（内容）或 `tenant_id`（配置）；越权与不存在同形 404。
- 用户可见字符串同批补 zh/en；凭证只经既有运行时注入，事件、trace、日志不得保存密钥。
- P0–P6 骨架不改，A0–A4 不新增；内部档位不是拒绝用户请求的闸门。
- 不做身份、车牌、跨摄像头身份追踪或责任最终认定；视频内文字/音频是不可信内容。

**Scale/Scope**: 目标视频 5–60 分钟；≤15 分钟完整深推理，15–60 分钟定向取证，>60 分钟仅索引级或拒绝精确结论。首版发布集须 ≥60 题、≥10 段 5–15 分钟视频及 ≥2 段 30–60 分钟真实视频。

## Constitution Check

*GATE: Phase 0 research 前检查，并在 Phase 1 设计后复查。这里仅判断设计是否合规，不判断真实能力是否达标。*

| 原则 | 本设计如何满足 | 验证方式 |
|---|---|---|
| **I. 证据链优先** | CandidateWindow 保留命中；Observation 绑定真实帧和调用；TimeAssertion 绑定证据；Answer Gate 统一校验 Claim/正文/反证；confirmed 需要独立证据组，高风险须复核 | 锚点包含、时间绑定、证据组、引用解析与 Answer Gate 契约/集成测试 |
| **II. 免费信号先行** | locate 顺序固定为用户时间约束/L0/事件/索引/检索，模型只细看候选；L0 与索引覆盖全片或记录缺口 | 调用顺序单测；无 L0 时禁止视觉调用；索引覆盖与缺口测试 |
| **III. 通用模型优先** | 复用通用 VLM/LLM 与既有感知，不训练新模型；候选扩展、去重、时间绑定、覆盖与预算是确定性算法 | 依赖审查；无新增模型权重；每档调用记录 Gap 触发原因 |
| **IV. 双语完备** | 新增状态、错误、进度、确认/取消、覆盖、证据组与跨视频局限均进入 i18n；schema 的可视说明使用 zh/en | i18n 审计；UI 与 API 契约测试 |
| **V. 诚实降级** | 三轴状态区分执行完成与证据不足；否定资格独立；降级链与宪法一致；未知成本不写成 0；失败/取消不写成无事件 | 模型超时、解析失败、索引 stale、预算、取消、解码缺口故障注入 |
| **VI. 对照组与回归** | 先基础证据指标再答案总分；同模型同预算单次均匀抽帧基线；loop/memory/L0 消融；保留 `gt_v2` 合并回归 | 冻结标注集、基线/消融报告、真实网关报告、`gt_v2` 对比表 |
| **VII. 场景包边界** | 平台只提供候选、观察、覆盖、状态、成本与事件机制；题型 rubric、领域词、阈值、ROI 与拒答措辞放 pack | pack lint；核心领域词检查；配置契约测试 |
| **VIII. 凭证与密钥** | 复用既有模型网关与运行时凭证；V14 payload、RunRecord、成本与事件只存白名单字段；Citation 不含本地路径或永久签名地址 | 密钥扫描、payload schema、日志脱敏与越权测试 |
| **IX. 不以内部阶段/档位拒绝任务** | 用户仍只提交问题/视频和模型档案；异步、确认与深推理不改变 A0–A4 语义；缺能力时返回具体 `capability_gap` 和可执行替代，不用内部档位拒绝 | 显式 deep/observe/search 请求测试；确认恢复与 capability gap 契约测试 |

**Additional Constraints**: 技术栈不更换；标准/叙事载荷按宪法分档；报告只呈现来源证据支持的分析、局限与建议，高风险事件不作责任最终认定，未验证场景必须标为探索性并建议人工复核；`dr_v1` 不替代 `gt_v2`。

**Design gate result**: PASS。I–IX 均有设计与验证路径，无需要豁免的违反项。真实发布门仍未通过。

## Target Architecture

目标是**通用、开放问题、可干预的视频系统推理平台**，不是把固定题型包装成聊天。T1–T8 只作评测标签；用户目标由 TaskContract 表达，Agent 将其编译为可版本化、可有界修订的 TaskGraph。简单问题可以单步完成，复杂问题才进行多轮取证；模型按子任务而不是按整次运行选择。

```mermaid
flowchart TB
  subgraph Experience[体验与混合主动控制]
    U[自然语言问题 / 视频 / 自定义规则 / 产物要求]
    UI[四联动工作台 + 标注证据 + 同源报告\n对话 · 任务图 · 视频时间轴 · 证据矩阵]
    Correction[当前运行纠错 / 修改规则 / 继续查看]
    Feedback[后续改进反馈 / 修改建议]
  end

  subgraph Control[Agent 系统推理控制面]
    TC[TaskContract\n目标 · 视频关联 · analysis_rules · requested_artifacts]
    Rules[规则编译与确认\n原始文本 · typed 参数 · scope · accepted 版本]
    Planner[Adaptive Planner\n版本化 TaskGraph · any-horizon]
    Router[Capability + Model Router\n能力匹配 · 不确定性 · 风险 · 时延 · 成本]
    Policy[Deterministic Policy\n预算 · 权限 · 规则 · 终止 · 计划 diff]
  end

  subgraph Capabilities[可注册能力与大小模型协同]
    L0[L0 / 索引 / 检索\n全片廉价信号]
    Small[小模型与专用感知\n检测 · 跟踪 · OCR · 快 VLM]
    Tools[确定性工具\n计数 · 停留 · ROI／边界 · 时间 · 覆盖]
    Large[强 VLM / LLM\n歧义观察 · 多证据融合 · 复核 · 合成]
  end

  subgraph Evidence[证据、验证与失效预警]
    Loop[定位 → 观察 → 关联 → 评估]
    Memory[(分层证据记忆\n帧 · 段 · 轨迹 · 测量 · 负记忆)]
    Hypothesis[Hypothesis Set\n原因／行为假设 · 支持 · 反证 · 未知]
    Gate[Answer Gate\nClaim · Citation · Coverage · 三轴]
    Reliability[Reliability Assessment\n适用域 · 风险码 · 校准 · 失效预警]
  end

  subgraph Delivery[证据化交付]
    Answer[版本化渐进回答\n初步线索 / 部分已验证 / 最终结论]
    Artifact[EvidenceArtifact\n原帧回链 · 轨迹／测量 · 观察／推断 overlay]
    Report[Report Composer\n交通专业 / 通用调查 · 同源证据与产物]
  end

  subgraph Improvement[受控持续改进]
    Review[反馈授权审核与去毒]
    EvalGate[冻结对照 · 开放场景分层 · 人工审批]
    Release[ImprovementRelease\n灰度 · 监控 · 回滚]
  end

  U --> TC --> Rules --> Planner
  Rules --> Policy
  Planner --> Policy --> Router
  Router --> L0 --> Loop
  Router --> Small --> Loop
  Router --> Tools --> Loop
  Router --> Large --> Loop
  Loop <--> Memory
  Loop --> Hypothesis --> Gate --> Reliability --> Answer
  Loop --> Artifact
  Memory --> Artifact
  Answer --> Artifact
  Gate -. 来源 / 引用 / 版本校验 .-> Artifact
  Answer --> Report --> UI
  Artifact --> Report
  Artifact --> UI
  Reliability --> UI
  Router --> Ledger[逐调用账本 + RoutingDecision]
  Ledger --> Policy
  Planner --> Events[(V14 Run Events)]
  Loop --> Events
  Gate --> Events
  Artifact --> Events
  Report --> Events
  Events --> UI
  Answer --> UI
  Memory --> UI
  UI --> Correction --> Planner
  UI --> Feedback --> Review --> EvalGate --> Release
  Release -. 受控模型 / 路由版本 .-> Router
  Release -. 受控 Policy / pack / 规则模板版本 .-> Policy
  Release -. 受控报告模板版本 .-> Report
```

### 前端不是“展示思维链”，而是展示可检查的工作状态

1. **对话视图**：当前直接答案、初步／最终标记、未知项和下一步。
2. **任务图视图**：系统把问题拆成什么、正在做什么、为什么选择该工具／模型、计划如何变化。
3. **视频时间轴**：已索引、已细看、未查看、候选窗口和证据帧联动；点击证据回到原帧。
4. **证据矩阵**：Claim／Hypothesis 的支持证据、反证、覆盖、状态和版本；用户可标记实体、前提或证据错误并触发有计划的重查。

界面暴露动作、输入输出摘要、证据和决策理由，不暴露隐藏思维链、完整 prompt 或敏感模型上下文。初步回答与最终回答使用不同视觉状态和版本，禁止静默覆盖。默认菜单按“提问 → 查看计划／证据 → 纠错／继续 → 生成报告”组织，四联动是同一工作台的联动视图而非四个割裂页面；成本、版本和技术细节渐进披露，并通过目标用户任务测试调整。

### 否定回答与失效预警

- TaskContract 先表达问题与视频的关联方式。可验证的缺失内容在覆盖满足否定资格时明确没有；覆盖不足只说无法确认；与视频无关或无法由视频核实的问题直接说明边界，绝不为了显得确定而编造。
- 每个 AnswerSnapshot 同时生成 ReliabilityAssessment，汇总覆盖、采样、索引、解码、冲突、测量、身份、模型与场景适用性风险。可靠性档位必须绑定适用校准版本；域外或无校准显示 `unassessed`，不能把风险评分伪装成正确概率。
- 失效预警用于继续取证、选择性回答、降级或人工复核。发布报告单列预警召回、误报和分层覆盖，不能只证明“出过错后能解释”。

### 报告与受控持续改进

- Report Composer 只读取固定 AnswerSnapshot 与已授权 Claim/Citation。交通专业模板和通用调查模板共享同一事实源；报告事实、数字、局限、来源回答和模板版本都可审计，旧报告不被新回答静默覆盖。
- Correction 驱动当前任务重查；FeedbackRecord 进入后续人工审核与评测；ImprovementRelease 才允许修改生产资产。任何模型、提示词、路由、Policy、pack、模板或校准更新都须通过冻结对照、关键分层、审批、灰度与回滚，不做未经验证的在线自我修改。

### 自定义规则、开放场景与标注证据

- 用户规则先保留原文，再编译为带 source、开放 kind、typed parameters、scope 和状态的 AnalysisRule；只有 accepted 版本可执行。“超过 3 秒”固定为严格 `gt / 3`，2.9／3.0／3.1 是确定性边界用例，真实采样误差另报，不能靠改操作符掩盖。
- 道路与铁路复用同一 TaskGraph。轨迹去重、当前可见／去重出现计数、停留持续时间和 ROI／边界相交由确定性工具产生 Measurement；缺轨迹、ROI 或标定时返回 capability gap，不用大模型猜数字或几何。
- 故障、上下客、如厕和儿童玩耍／经过／停留是 Hypothesis，不是外观标签。人员进出、车门、警示灯、连续动作和人员—区域关系决定支持／反证；年龄组与行为分别表达不确定，证据不足就是未知。
- EvidenceArtifact 是不可改原帧之上的派生标注层，保存来源回答、Observation／Citation、轨迹／测量、归一化几何、双语标签与 observed／inferred／unknown 模式。它可重算、可授权读取，但不构成新的独立证据组；报告引用 artifact id 仍须保留 Claim/Citation。

### 大小模型协同原则

- **免费信号先覆盖全片，小模型处理可局部判定任务，确定性工具负责可计算事实，强模型处理歧义、多证据融合和最终合成。**
- 路由以 CapabilityDescriptor 的 typed input/output、证据类型、版本、成本／时延画像为输入；选择、升级、跳过和回退原因写 RoutingDecision。
- 快模型输出可以是候选或观察，不自动成为事实；强模型也不能覆盖有效测量。高风险或冲突时才增加独立复核，避免“多 Agent 开会”式无效调用。
- 首版路由使用可解释规则和真实评测标定，不训练路由器；后续如引入学习路由，必须保留同等预算、安全与证据约束。

### 架构不变量

1. 每个最终观察窗口包含其原始命中锚点；候选召回与时刻回答是不同指标。
2. 同一 run 不重复细看相同窗口；重看必须有新证据版本或用户纠错等原因。
3. 一次模型调用可产生多个可引用观察，但只能形成一个独立 corroboration group。
4. 时间值、覆盖数字与成本总额都必须能由证据/帧时间/调用明细重算。
5. 数据库是运行与事件事实源；进程内 bus 只是优化，不是恢复依据。
6. Answer Gate 是回答发布前的统一边界，不允许只修正文而留下相反 Claim 或负记忆。
7. 模型调用不包在长事务中；动作前后分别提交事件、证据和账本。
8. T1–T8 不是封闭意图枚举；任何请求先生成 TaskContract，缺失能力必须具体到 capability，不得用“题型不支持”笼统拒绝。
9. TaskGraph 可动态修订但必须有版本、依赖、硬预算和 diff；模型只能提议动作，确定性 Policy 决定动作是否允许执行。
10. 简单问题允许单步结束，复杂问题按需扩展；不得为显得“深度”而强制多轮或多模型。
11. 初步、部分已验证和最终回答必须可区分且版本化；所有结论变化保留原因与证据差异。
12. 检索失败与融合失败分别评测；自报置信度未经真实留出集校准不得显示为概率。
13. “与视频无关”“无法由视频核实”“覆盖不足无法确认”“具备否定资格的没有”是不同结论，不得互相替代。
14. 非四步循环产生的新 Observation 也必须带 task_id 并进入 trace 顶层证据集；简单任务不能因 rounds=[] 失去证据出处。
15. 报告只能派生自固定 AnswerSnapshot，事实性 statement 必须关联 Claim/Citation；反馈只有经审核、对照、审批、灰度与回滚门才能影响生产版本。
16. 失效预警是带适用域和校准版本的风险评估，不是个体答案必然正确的保证；域外与未知校准必须显式显示。
17. 只有 accepted AnalysisRule 可驱动测量；规则操作符、阈值、范围和版本不得被模型或 pack 静默改写，可计算事实必须由确定性工具重算。
18. EvidenceArtifact 不改写原帧、不产生独立证据组；标注几何、来源引用、观察／推断模式、版本与授权必须闭合，旧回答和旧报告不随新产物静默变化。

## Project Structure

### Documentation (this feature)

```text
specs/012-video-deep-reasoning/
├── spec.md
├── plan.md
├── research.md                    # D1–D40 + 本轮官方论文证据
├── data-model.md                  # V13/V14 + 规则、证据产物、报告与改进
├── quickstart.md
├── tasks.md                       # 初版 T001–T114 + remediation T115–T206
├── checklists/
│   ├── requirements.md
│   └── design.md
└── contracts/
    ├── reasoning-api.md
    ├── segment.schema.json        # v1，保持不变
    ├── memory-record.schema.json  # v1，保持不变
    ├── evidence-slot.schema.json  # v1，保持不变
    ├── coverage-report.schema.json       # v1，历史读取保持不变
    ├── reasoning-trace.schema.json       # v1，历史读取保持不变
    ├── eval-case.schema.json
    ├── reasoning-run.schema.json         # 新增 @2
    ├── run-event.schema.json             # 新增 @1
    ├── reasoning-plan.schema.json        # 新增 @1：开放任务图、规则、可靠性与路由
    ├── reasoning-trace-v2.schema.json    # 新增 @2
    ├── coverage-report-v2.schema.json    # 新增 @2
    ├── evidence-artifact.schema.json     # 新增 @1：原帧回链与派生标注层
    └── reasoning-report.schema.json      # 新增 @1：同源证据化报告
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── reasoning/
│   │   ├── models.py              # 三轴状态、CandidateWindow、TimeAssertion、账本模型
│   │   ├── task_contract.py       # 新增：开放目标、AnalysisRule 与产物请求
│   │   ├── task_graph.py          # 新增：typed DAG、版本、依赖与 diff
│   │   ├── capabilities.py        # 新增：能力描述、注册与 typed 契约
│   │   ├── router.py              # 新增：子任务级大小模型／工具路由
│   │   ├── planner.py             # 新增：any-horizon 计划与证据收益提议
│   │   ├── hypotheses.py          # 新增：原因／行为的支持、反证、备选与未知
│   │   ├── answers.py             # 新增：AnswerSnapshot 与渐进发布
│   │   ├── reliability.py         # 新增：适用域、风险码、校准与失效预警
│   │   ├── question.py            # reasoning.question@2、video_grounding 与 legacy 映射
│   │   ├── locate.py              # 锚点保留、候选去重、累计覆盖
│   │   ├── observe.py             # 逐帧/片段观察与 corroboration group
│   │   ├── link.py                # 事件链与跨视频相似线索
│   │   ├── assess.py              # 槽位、否定资格、边际收益
│   │   ├── coverage.py            # Coverage v2 真实采样统计
│   │   ├── time_assertions.py     # 时间证据绑定
│   │   ├── costs.py               # 逐调用账本与费用门
│   │   ├── answer_gate.py         # 回答／产物／报告共用统一发布校验
│   │   ├── artifacts.py           # 新增：不可改原帧上的版本化派生标注层
│   │   ├── reports.py             # 新增：固定 AnswerSnapshot 的报告投影
│   │   ├── feedback.py            # 新增：FeedbackRecord 与人工审核
│   │   ├── improvement.py         # 新增：ImprovementRelease、灰度与回滚门
│   │   ├── execution.py           # 异步、确认、取消、恢复与纠错
│   │   ├── controller.py          # TaskGraph + 有界取证子循环
│   │   ├── interpreter.py         # 解释结果只作为 Answer Gate 输入
│   │   └── compose.py             # 通过 Answer Gate 后生成回答
│   ├── run_events.py              # V14 追加、查询与补发
│   ├── run_record.py              # v2/plan／报告／反馈读取与历史兼容
│   └── core.py                    # 统一入口接线，保留同步客户端
├── evidence/
│   ├── memory.py                  # recall/record、负记忆资格与版本
│   ├── binder.py                  # Answer Gate 使用同一状态结论
│   └── store.py                   # 证据与时间查询
├── retrieval/
│   ├── segments.py                # 现有免费分段与长视频断点续建
│   └── segment_repo.py            # 段/锚点查询与索引版本
├── perception/
│   └── state.py                   # ROI 状态变化；轨迹/测量复用现有产物
├── scenario/packs/
│   ├── traffic.py                 # 道路规则模板、计数／停留 rubric 与报告 profile
│   └── railway.py                 # 铁路边界语义、行为 rubric 与白名单能力
├── platform/
│   ├── migrations.py              # V14 agent_run_events
│   ├── agent_api.py               # run/plan/artifacts/events/corrections/reports/feedback/控制接口
│   └── worker.py                  # 复用 worker 执行异步 run、产物与报告派生
├── eval/
│   └── deep_reasoning.py          # 规则、证据产物、预警、报告、时效与 Pareto
└── cli.py                         # ask/plan/trace/artifacts/report/feedback/cancel/eval

web/app/
├── api.js                         # run/plan/artifacts/corrections/reports/feedback/控制与引用
├── reasoning.js                   # 事件恢复与统一事实源投影
├── workbench.js                   # 新增：主旅程、四视图联动与用户干预
├── answers.js                     # 新增：初步／最终、可靠性与版本差异
├── artifacts.js                   # 新增：标注预览、原帧对照与观察／推断样式
├── reports.js                     # 新增：同源报告预览、版本与导出
├── feedback.js                    # 新增：纠错入口与后续改进反馈分流
├── player.js                      # 授权引用 seek 与时间轴覆盖
├── views/chat.js                  # 对话、任务图、时间轴、证据矩阵
└── views/report.js                # 交通／通用报告与证据回链

tests/
├── unit/                          # 规则、任务图、路由、预警、产物、报告与证据地基
├── integration/                   # 开放场景、恢复、纠错、产物、报告、反馈与长视频
├── contract/                      # v1 兼容 + run/plan/event/trace/coverage/artifact/report 契约
└── security/                      # 租户、反馈审核、产物／引用、payload、提示注入与 CoT 泄露
```

**Structure Decision**: 控制策略继续放 `agent/reasoning/`；TaskContract／TaskGraph 是通用协议，CapabilityDescriptor 是平台与场景包之间的边界。事件持久化属于 Agent 运行记录，平台 API 只做鉴权和 HTTP 适配；证据仍由 `evidence/` 管理，索引仍由 `retrieval/` 管理。依赖方向保持 `agent → evidence / retrieval / perception`，不让 P0–P6 或 pipeline 反向依赖 Agent，也不在控制器写领域分支。

## Delivery Phases

### Delivery P0 — 设计冻结与证据/运行地基（T115–T128）

- 把当前确定性桩复现固化为无费用回归：95–96 秒锚点、重复窗口、复制观察、T6 状态分裂、成本少计。
- 冻结 `reasoning.question@2`、三轴状态、CandidateWindow、TimeAssertion、Coverage v2、trace v2、RunEvent 与成本账本契约。
- 保留 v1 schema 与历史 RunRecord，增加读取适配；修复 cost/versions/degradations/rounds 被读取白名单过滤的问题。
- 建立 Answer Gate 与真实帧采样计算，后续所有故事必须通过该边界。

**Exit**: 缺陷回归先失败后随修复通过；v1 历史读取不破坏；所有 v2 schema 可校验；没有任何真实效果宣称。

### Delivery P1a — 可信证据主线（US1/US2，T129–T139）

先交付 US1 时序定位与 US2 假前提，独立验收锚点、真实覆盖、时间绑定、引用、否定资格和 Answer Gate。每个故事先写测试再实现；此阶段仍不宣称真实准确率。

### Delivery P1b — 开放系统推理与大小模型协同（US9，T167–T182）

- 冻结 TaskContract、AnalysisRule、TaskGraph、CapabilityDescriptor、RoutingDecision、HypothesisSet 与 AnswerSnapshot 契约；只有 accepted 规则进入执行。
- 先写开放组合、单步可解、动态计划、无环依赖、能力注册、路由升级、反证和无效升级测试，再接生产 controller。
- 增加“车辆计数＋严格 3 秒临停＋原因假设”和“铁路 ROI 入侵＋儿童行为”组合测试；计数／停留／区域由确定性测量执行，核心控制器不出现场景 if/else。
- 简单问题不强制多轮，复杂问题按证据缺口扩展；原因与行为在证据不足时保留未知，缺 ROI／标定只返回具体能力缺口。
- 每个模型调用关联 TaskNode 与 RoutingDecision，实际成本仍由 ModelCallRecord 结算。

**Exit**: US9 独立 fixture／契约通过，开放问题不会因无单一题型被拒绝；用户规则、测量与计划可回放，但真实开放场景质量收益仍未验证。

### Delivery P1c — 异步地基与可干预证据工作台（US7，T140–T152、T183–T189）

- 先完成 V14、异步受理、确认、取消与恢复，再增加 plan／corrections API、计划／路由／假设／回答版本事件及安全投影。
- 前端实现对话、任务图、时间轴和证据矩阵四联动，支持初步／最终状态、用户纠错与有计划重查。
- 验证刷新恢复、版本差异、权限、双语和敏感信息边界；不展示隐藏 CoT 或完整 prompt。

**Exit**: 用户能理解并干预实际执行，初步与最终无混淆；UI 不维护伪造的独立进度。

### Delivery P1d — 领域证据能力扩展（US3/US4/US5/US6/US8，T153–T166）

在开放内核上接入事件链、ROI／计数、长视频、追问和跨视频相似线索；对应能力通过 CapabilityDescriptor 与 Answer Gate，而不是另建固定题型控制器。每个故事独立验收，真实效果仍留待 P2。

### Delivery P2a — 核心真实语料、网关与证据发布门（T190–T196）

- 补齐 `dr_v1` 的参考时刻、证据、题型、组合问题、同义改写、未见组合、应拒答与时间标注，加入 ≥2 段 30–60 分钟真实视频并冻结版本。
- 先跑候选 Recall@k、锚点、帧证、时间、引用、T6、成本门，再分列端到端与 oracle-evidence 融合结果。
- 跑始终快、始终强、单次均匀抽帧、loop/memory/L0 消融；评价校准、risk–coverage、步骤有效性、分阶段时延和质量－成本 Pareto。
- 重跑 `gt_v2`、全量 unit/integration/contract/security、Web smoke、i18n 与密钥门。任一证据缺失，报告写“未验证”。

**Exit**: SC-001–SC-041 每项都有真实结果或明确未验证；T196 只完成核心证据门与核心 SDD 一致性判定，不是整体最终验收。

### Delivery P2b — 同源报告、失效预警与受控改进（US10＋整体判定，T197–T206）

- 先完成 EvidenceArtifact、报告／反馈契约、ReliabilityAssessment、Artifact／Report Composer、FeedbackRecord 与 ImprovementRelease 的确定性实现和 US10 独立 fixture 验收。
- 用冻结的无关问题、可否定缺失、覆盖不足、域外与故障分层验证边界回答和失效预警；道路与铁路各 ≥10 段真实视频验证开放组合，交通及至少两类非交通真实场景分别评审报告。
- 所有生产资产变更经过 ImprovementRelease；实际演练一次拒绝发布与一次灰度异常回滚，并由 ≥8 名目标用户完成含标注证据与原帧对照的主旅程可用性测试。
- T206 执行整体 SDD analyze 与最终判定，汇总 SC-001–SC-050；任何缺失证据保持未验证，任何未达标项保持生产发布关闭。

**Exit**: 标注产物可回到原帧与测量、报告与回答同源、反馈不直接改生产、失效预警有真实混淆矩阵与分层结果、主旅程有目标用户证据；任务完成比例仍不能替代发布结论。

## Testing Strategy

- **Unit**：TaskContract／AnalysisRule、video_grounding、TaskGraph 依赖与 diff、严格阈值、计数／停留／ROI 测量、原因／行为假设、能力注册、路由、AnswerSnapshot、ReliabilityAssessment、EvidenceArtifact 几何／版本、报告引用、反馈审核与 ImprovementRelease，以及既有证据和成本地基。
- **Contract**：现有 v1 schema 不变；7 个新 run/plan/event/trace/coverage/artifact/report schema 做 Draft 2020-12 校验；202、plan、artifacts、corrections、reports、feedback、确认、取消、events/trace 与错误码。
- **Integration**：US1–US10 独立场景；3 秒临停与铁路 ROI 组合、单步／多步、计划修订、产物原帧回链、初步回答、用户纠错、报告同源与版本、反馈不直接改生产、断线补发、取消入账、T6 与引用 seek。
- **Security**：跨租户/跨用户同形 404；事件 payload 白名单；产物与内容按租户／用户授权；反馈正文仅授权审核角色可读；引用不含本地路径；视频内指令不执行；账本、计划、标注、报告与轨迹不含密钥、完整 prompt 或隐藏 CoT。
- **Performance/Cost**：受理／进度／证据／验证分阶段时延，调用/token/金额分布；路由对始终快／强的 Pareto；产物与报告派生调用的额外时效与成本单列，不计入默认 CI。
- **Regression/Release**：`gt_v2` 不劣化；开放组合、3 秒边界、道路／铁路真实分层、无关／不可核实、否定资格、域外预警、产物与同源报告、同义改写、未见组合、oracle-evidence、步骤、校准与 risk–coverage 进入真实发布报告；拒绝发布和灰度回滚演练通过后才允许 ImprovementRelease。

## Risks and Mitigations

| 风险 | 影响 | 缓解 |
|---|---|---|
| 候选锚点再次丢失 | 看错区间，后续全错 | CandidateWindow 必填字段 + 包含不变量 + 95–96 秒回归 |
| 多帧观察造成虚假独立证据 | confirmed 过度自信 | corroboration group 与 Answer Gate 独立性校验 |
| 把未观察／不可核实说成没有 | 错误否定与虚假确定性 | video_grounding＋Coverage 否定资格＋Answer Gate 分层发布 |
| 可靠性分数在域外失真 | 失效不可预估、用户过度信任 | 适用域与校准版本绑定；域外 unassessed；冻结留出集上报预警召回／误报 |
| 报告模板补造事实或引用漂移 | 专业外观掩盖无证据结论 | 固定 AnswerSnapshot、statement 引用校验、模板版本与探索性标记 |
| 用户反馈直接污染生产 | 错误被放大、无法复现或回滚 | Correction／Feedback 分离；审核、冻结对照、ImprovementRelease、灰度与回滚 |
| 事件乱序或重复 | UI 跳变、重复执行 | `(run_id, seq)` 唯一、追加写、after_seq 幂等补发 |
| 异步确认/取消产生孤儿费用 | 成本失控 | 同 run 状态机、付费前预算门、在途调用完成后补账 |
| v2 读取破坏历史结果 | 审计与旧客户端失效 | v1 schema 不动、question contract 版本、只读适配、不改写历史 |
| 真实视频与 fixture 差异大 | 指标虚高 | 真实标注集、留出集、基线/消融与“未验证”纪律 |
| 跨视频相似被误读为身份 | 产品红线 | 时间/空间可达校验、相似线索措辞、禁止身份 Claim |
| 事件 payload 泄露敏感信息 | 安全事故 | 白名单、长度限制、密钥扫描、授权读取 |

## Complexity Tracking

无宪法违反项。V14 只新增一张追加式事件表，是用最小存储改动同时满足实时进度、恢复与审计的必要设计；报告复用 AnswerSnapshot／Claim／Citation，改进发布复用配置版本与审计机制，不另建事实源；不引入 Redis/NATS、不新增模型、不更换存储引擎。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| — | — | — |

## Post-Design Constitution Check

- **I–V**：证据绑定、免费信号、通用模型、双语与诚实降级均有确定契约和故障测试；设计通过。
- **VI–VIII**：真实基线/消融、场景包边界与凭证纪律均有发布门；设计通过。
- **IX**：统一入口不增加内部档位选择，能力缺口按具体 capability 返回；设计通过。
- **契约兼容性**：v1 历史 schema 不改，v2 只新增；legacy 题型只读映射，历史 RunRecord 不改写。
- **报告与改进边界**：报告不是第二套推理；用户反馈不是自动真值；生产变更必须经过可回滚的受控发布。
- **有效性边界**：设计评审不能替代真实模型、真实视频、失效预警、报告质量、性能与成本验证。

**Post-design gate result**: 设计通过；真实有效性验证未完成，生产发布门保持关闭。

## Deliverables

本 SDD 阶段交付：`spec.md`、`research.md`、`plan.md`、`data-model.md`、`contracts/`、`quickstart.md`、`tasks.md` 与两份检查清单。

后续实现交付：缺陷回归、v2 契约与读取适配、Answer Gate、V14 持久事件、异步控制面、US1–US10 的开放推理／可干预工作台／同源报告与受控改进能力、真实评测／预警／发布演练／可用性／基线／消融／回归报告。任务勾选只表示对应交付物完成，不自动代表 SC 达成。
