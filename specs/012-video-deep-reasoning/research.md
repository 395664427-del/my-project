# Research: 视频深度推理（012）

**Date**: 2026-10-23（初版）/ 2026-10-24（有效性 remediation 设计） · **Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md)

本文件记录 Phase 0 的技术决策。每条包含 **Decision / Rationale / Alternatives considered**，并尽量引用外部论文、仓库实测与宪法条款。目标不是综述，而是把"为什么这样实现、为什么不那样实现"钉死，供 `tasks.md` 与实现阶段直接使用。

D1–D16 是初版决策；D17–D24 基于当前代码走查与确定性桩复现，定义达到真实有效性前必须完成的修正。桩复现只证明控制与记账缺陷，不代表真实模型准确率。

**2026-10-24 系统推理修订索引**：D9 的静态快慢分工由 D27 的 TaskNode 级能力路由取代；D13 中按单一 T1–T6 触发控制器的做法只保留为 legacy 兼容，新的开放入口以 D25 的 TaskContract 为准；D16 的“固定 DAG”方案由 D25/D26 的版本化 TaskGraph 与 any-horizon 执行取代，但仍保留有界 Policy；D22 的 T1–T8 权威语义转为评测标签与历史映射规则，新开放问题允许 `untyped` 和多标签；D23 的三层信息密度由 D30 扩展为四联动工作台，不再作为交互上限；D24 的基础证据门继续有效，并由 D28/D29/D31/D32 增加检索／融合分离、分阶段时效、校准、步骤级与 Pareto 发布门。D33–D37 继续补充视频关联与否定边界、失效预警、证据化报告、受控改进和用户主旅程，不改变较早决策的证据优先原则。D38–D40 将用户临时规则、确定性测量、派生标注证据和交通／铁路开放场景纳入同一 TaskGraph，不增加固定题型控制器。后续实现以较新的修订决策为准，不删除旧决策及其否决理由。

## 0. 外部证据摘要（只取可核对的事实）

| 来源 | 事实 | 对本规格的含义 |
|---|---|---|
| VLX-VR（arXiv:2609.09985） | MINERVA 78.79%；<5min 76.70、5–15min 78.73、15–30min 83.40、**>30min 74.75**；轨迹一致 96.20% 仅统计答对样本，答案+轨迹联合 75.80%；无消融、无权重、记忆 schema 未公开 | 借控制结构，不借"1 小时更强"的营销结论；不宣称轨迹忠实 |
| MINERVA（arXiv:2505.00681） | 1,515 题 / 223 视频，1–10 题/视频，2–100 分钟，均值 12 分钟；5 选 1；人类 92.54，最佳模型 66.20；人类评分最低为时序 grounding（0.440）与感知正确性（0.625）；MiRA 与人类相关性：时序 0.79、逻辑 0.17 | 时序定位是主战场；轨迹评测只对时序 grounding 用 LLM judge |
| Agentic Video Understanding 综述（arXiv:2609.31713） | 领域已收敛到"层次证据记忆 + 主动取证 + 状态跟踪 + 多模态协调"；VideoAgent 一脉把视频问答变成 `(s,a,o)` 决策过程 | 我们的路线不是新发明，风险低；重点是工程质量与证据纪律 |
| 仓库 004 验证 | EmbeddingGemma 2 文搜图 R@1 0.65；无匹配最高分高于正确对均值；检索不得用于时刻定位/接触判定 | 检索只做候选生成，不做真值；必须叠加 L0/事件索引 |
| 仓库 008 验证 | 感知 CPU 约 13–18 秒/5 秒候选；摩托车—MPV 正样本零提示确认；白车超车硬负样本未 confirmed | 测量可信但昂贵；适合"候选窗口内"使用，不适合全片 |
| 仓库 011 验证 | A3 仍提交既有 P0–P6；A2 只观察 ≤4 帧；Claim 生产写入未接；SC-005/015/016 证据不足 | 本规格必须先把证据与预算接线补齐，否则循环无可信输入 |
| 仓库 012 当前实现（2026-10-24 走查） | V13 与 `agent/reasoning/`、`evidence/memory`、`retrieval/segments` 已存在；确定性桩复现仍出现命中锚点丢失、同窗口重复观察、一次输出复制到多帧、T6 状态不闭合与成本少计 | 初版代码/fixture 不能视为有效能力；先修证据保真、运行控制与记账，再做真实评测 |

### 2026-10-24 系统推理增补证据

以下元数据与摘要事实均由本轮 Scholar 检索后在官方出版页或作者公开页面复核；不使用第三方检索的引用数作结论。论文结果属于各自数据集，未在本平台复现，不能转移为本平台准确率。

| 来源 | 可核对事实 | 对本架构的约束 |
|---|---|---|
| [VITAL / Thinking With Videos, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Zhang_Thinking_With_Videos_Multimodal_Tool-Augmented_Reinforcement_Learning_for_Long_Video_CVPR_2026_paper.html) | 通过视觉工具按需密集取帧，把时序定位与问答联合为工具增强推理 | 观察必须由问题驱动，不能只靠文本 CoT；本方案借工具交互，不借训练要求或论文分数 |
| [VideoARM, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Yin_VideoARM_Agentic_Reasoning_over_Hierarchical_Memory_for_Long-Form_Video_Understanding_CVPR_2026_paper.html) | 控制器连续执行观察、思考、行动、记忆，按粗到细自适应调用工具并构建层次记忆 | 记忆按需生长，避免全片昂贵预处理；控制器与记忆都需要版本与证据边界 |
| [SAGE, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Jain_SAGE_Training_Smart_Any-Horizon_Agents_for_Long_Video_Reasoning_with_CVPR_2026_paper.html) | 简单问题单轮，困难问题多轮，强调 any-horizon 而非所有输入同一推理长度 | 引入单步／多步自适应执行，禁止为了“深度”强制多轮 |
| [VideoITG, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Wang_VideoITG_Multimodal_Video_Understanding_with_Instructed_Temporal_Grounding_CVPR_2026_paper.html) | 按用户指令选择相关段与关键帧，指出固定采样难以满足复杂指令 | 用户目标必须进入定位与采样，不允许脱离问题做统一抽帧 |
| [HERBench, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Ami_HERBench_A_Benchmark_for_Multi-Evidence_Integration_in_Video_Question_Answering_CVPR_2026_paper.html) | 多证据题把失败分为 retrieval deficit 与 fusion deficit；即使给齐证据也可能融合失败 | 候选召回和 oracle-evidence 融合必须分开评测，不能只报最终答案分 |
| [StreamReady, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Azad_StreamReady_Learning_What_to_Answer_and_When_in_Long_Streaming_CVPR_2026_paper.html) | 回答在证据出现前是猜测，过晚又损失实时效用；用带早晚惩罚的时机目标评价 | 时效不仅看总耗时；记录证据何时可用、回答何时发布以及过早／过晚代价 |
| [Agent-X, ICLR 2026](https://proceedings.iclr.cc/paper_files/paper/2026/hash/51e8b7b635204ca57f3252b7450c6cec-Abstract-Conference.html) | 评价多步视觉 Agent 的步骤、逻辑一致性与工具使用，并报告完整链路成功率 | 增加动作／步骤级评测，不用最终答案碰巧正确掩盖错误路径 |
| [VL-RouterBench, CVPR 2026](https://openaccess.thecvf.com/content/CVPR2026/html/Huang_VL-RouterBench_A_Benchmark_for_Vision-Language_Model_Routing_CVPR_2026_paper.html) | 联合评估路由准确率、成本和吞吐，最佳路由器与理想 Oracle 仍有差距 | 路由必须同始终快／始终强模型对照，报告质量－成本－时延，不假定路由天然最优 |
| [Unveiling Uncertainty, COLING 2025](https://aclanthology.org/2025.coling-main.208/) | 研究观察到多模态模型误校准及倾向回答而非承认未知 | 自报置信度不是概率；用留出集校准、风险－覆盖和“无法确定”评价 |
| [MIVAIS, arXiv 2026](https://arxiv.org/abs/2609.04983) | 混合主动可视分析需要人机状态同步和多模态 provenance | 前端与 Agent 共用可恢复状态；用户纠错和系统动作都应进入可回放记录 |

## D1. 用"外置循环"而不是端到端视频模型

**Decision**: 不训练/微调/蒸馏视频模型；把 Think–Memory–Observation 实现为平台控制器 + 工具 + 记忆。

**Rationale**:
- 论文自己的失败分析指向时序 grounding 与感知正确性；这两项恰好可以用确定性测量与索引补强，而不是靠更大模型。
- 我们已有 008 的接触/轨迹/测量和 011 的 Observation/Claim/Citation；缺的是控制与记忆，不是感知权重。
- 宪法 III 要求"通用模型优先"；引入专有视频模型需要论证，而本路线不需要。

**Alternatives considered**:
- 微调一个开源 VLM 做长视频 QA：没有领域标注、没有 GPU 训练预算，且无法保证证据可追溯；否决。
- 直接调用外部长视频模型 API：无法控制证据、成本与数据边界；且对方权重/接口不稳定；否决。
- 纯提示词"让模型看完"：MINERVA 已证明单次/固定抽帧在时序与感知上失败；否决。

## D2. 模块落点与依赖方向

**Decision**:
- 控制器与题型逻辑：`src/panoptes/agent/reasoning/`；
- 记忆读写：`src/panoptes/evidence/memory.py`；
- 分段索引：`src/panoptes/retrieval/segments.py` + `segment_repo.py`；
- 评测：`src/panoptes/eval/deep_reasoning.py`。

**Rationale**:
- `agent/reasoning` 是"决定做什么"，只依赖 `evidence`、`retrieval` 与既有 `llm` 客户端；不 import `pipeline`，避免 `analysis → agent` 的反向依赖。
- `evidence/memory.py` 只做存取与派生，不决定策略；它可以把 `perception.json`、Observation、Event、Claim、Segment 适配成统一的记忆记录。
- `retrieval/segments.py` 与索引共用帧/向量数据面，放在检索层最自然。
- 符合 `docs/agentic-video-platform/structure.md` 的依赖规则：`agent → capabilities/evidence/packs → analysis/perception/retrieval → platform core`。

**Alternatives considered**:
- 放 `pipeline/`：会让分析内核依赖 agent，违反结构规则；否决。
- 放 `platform/`：继续扩大上帝包；否决。
- 新建独立 `reasoning/` 顶层包：与 agent 边界重叠，且会绕开现有 harness/预算；否决。

## D3. 记忆模型：四类记忆 + 复用证据表

**Decision**: 四类记忆：
- 工作记忆：本次问题的槽位、假设、已看范围、预算，存 RunRecord JSON，不落独立表；
- 情景记忆：段/帧/轨迹/观察，复用 `observations`、`index_records`、`perception.json`，新增 `temporal_segments`；
- 语义记忆：事件/结论/摘要，复用 `claims`，新增 `memory_summaries`（必须带 `evidence_ids`）；
- 负记忆：查过但没有的区间/原因，新增 `negative_findings`（带覆盖与索引版本）。

**Rationale**:
- 不复制 Observation/Claim，避免"记忆里一套、证据里一套"的双写漂移。
- 摘要必须指向证据，满足宪法 I；负记忆解决 004 未实现的"误报记忆/查过但没有"。
- 追加式写入 + 版本字段，满足审计与纠错留痕。

**Alternatives considered**:
- 新建独立 memory 库/向量库：重复存储、双写漂移、迁移成本高；否决。
- 纯上下文记忆（把历史塞进 prompt）：不可审计、不可复核、token 爆炸；否决。
- 把摘要当证据引用：违反宪法 I；否决。

## D4. 分层时间索引：免费信号分段 + 段内关键帧

**Decision**:
- 以 2 fps 扫描 100% 时长（长视频可分块并行），用帧差、直方图距离、亮度突变、运动能量做边界打分；
- 双阈值（高阈值切段、低阈值合并）+ 最短段长度（如 2 秒）+ 最长段长度（如 120 秒）；
- 段内关键帧自适应：变化大处密、静止处疏；每段至少 1 帧，最多 30 帧；
- 不引入学习型镜头检测器；版本号 `free_segment_v1`。

**Rationale**:
- 宪法 II 要求免费信号先行且覆盖 100%；帧差/直方图是零 token、CPU 可跑。
- 现行 1 fps/300 帧上限会把 1 小时视频降到约 1 帧/12 秒，无法支持秒级定位；分层索引绕开这个上限。
- 免费分段对监控/固定机位足够；对渐变、低光、抖动需要双阈值与回退。

**Alternatives considered**:
- TransNetV2 等学习型镜头检测：需要新模型权重与推理依赖，违反宪法 III 的"先论证"要求；首版不做。
- 固定 5 秒切段：不随内容变化，事件跨段时定位差；作为回退方案保留。
- 全帧 1 fps 索引：60 分钟 3,600 帧，成本与存储不可接受；否决。

## D5. 候选定位：多信号融合，检索只做候选

**Decision**: 候选段打分：
`score = 0.45 * semantic + 0.25 * event_hit + 0.20 * motion + 0.10 * prior`
- semantic：段级文本/图像相似度（复用检索向量）；
- event_hit：事件/轨迹/测量与问题的实体/类型匹配；
- motion：L0 运动显著度；
- prior：上一轮/上一问的时间邻近与用户指定范围。
取 top-k 候选（默认 3）进入细看。每个候选必须保存原始命中 `anchor_start_s/anchor_end_s`、来源、分数与选择原因；观察窗口以锚点为中心按题型扩展，并保证 `window_start_s <= anchor_start_s` 且 `window_end_s >= anchor_end_s`。长段只用于召回，不得再把段分数映射为整段后取段中心代替锚点。同一 run 以视频、重叠区间与证据版本去重，累计已细看覆盖；重看必须有新索引、新实体或用户纠错等明确理由。

**Rationale**:
- 004 的 R@1 0.65 且阈值不可分，单靠向量会漏；L0 与事件索引能补。
- 权重是初值，放配置/pack，不写死；先用候选 Recall@k 验证，再调权重。
- 检索只生成候选，不参与"是否发生"的判定，符合 004 的边界。
- 当前实现会把 95–96 秒命中丢成 55–65 秒观察窗，且下一轮重新选择同一窗口；保留锚点与累计覆盖是定位有效性的前置条件。

**Alternatives considered**:
- 纯向量 top-k：漏检与误检都高；否决。
- 纯 L0 峰值：对静态事件（灯变色、门开）无效；否决。
- 全片均匀抽帧后再让模型选：成本高且没有"看哪里"的决策；否决。

## D6. 充分性 rubric 与终止条件

**Decision**: 按题型定义证据槽位；每轮结束计算：
- `filled_ratio`：已填槽位/必需槽位；
- `new_evidence`：本轮新增独立 Observation 数；
- `conflict`：测量与模型/检测冲突；
- `cost_delta`：本轮调用/token/帧数。
终止条件（任一）：
1. 所有必需槽位 filled 且无未解决冲突；
2. 预算耗尽；
3. 连续两轮 `new_evidence=0` 或 `filled_ratio` 增量 < 0.1（边际收益低）；
4. 检测到振荡（同一窗口重复访问 ≥2 次且无新增证据）。
终止原因写入 `ReasoningTrace.termination`。

**Rationale**:
- 论文用 RL 学终止；我们用可解释 rubric 替代，符合"不做 RL"的边界。
- 宪法 V 要求证据不足可解释；rubric 让"为什么停"可审计。
- 阈值放 pack，允许交通/水位等场景不同。

**Alternatives considered**:
- 固定 3 轮：简单但可能浪费或过早停；作为兜底上限保留。
- 模型自评"证据够了吗"：不可靠、额外调用；只作为辅助信号，不作唯一判据。
- 学到终止策略：需要 RL 与大量轨迹；不在本规格。

## D7. 假前提与反证

**Decision**:
1. 从问题抽取预设：实体（红车/警车）、事件（开枪/碰撞）、时间（到达后）；
2. 映射到 pack 本体与事件类型；
3. 对每个预设查事件/Claim/段/检索；
4. 若找到反证（如实际是白车追尾）→ `refuted` + `counter_evidence_ids`；
5. 若查不到且覆盖充分（问题相关区间已按足够密度看过）→ `refuted` + 覆盖证明；覆盖证明本身就是"否定"的测量槽位：已扫描时长、采样密度、对照窗有效性，空覆盖不得否定；
6. 若覆盖不足 → `insufficient`，回答"无法确定"并列出未看区间；
7. 用户坚持错误前提 → 重复一次证据化纠正，记录分歧，不顺着编。

**Rationale**:
- 这是论文演示中最有说服力的能力，但可以用确定性流程实现，且比模型自省更可审计。
- 011 已有 `refuted`/`counter_evidence_ids`，只是未接线；复用成本低。
- 宪法 V 要求"未检出"必须有对照组有效性证明；覆盖证明就是这里的对照组。

**Alternatives considered**:
- 让模型自行判断"问题前提是否成立"：容易顺着用户编；否决。
- 直接回答"没有"：无法区分"没看"与"没有"；违反宪法 V；否决。
- 只做检索不做覆盖：检索不到不等于不存在；否决。

## D8. 事件链与因果边界

**Decision**:
- 事件链节点：事件/状态/实体；边：`before/after`（时间）、`triggers`（仅在测量支持时）、`same_entity`（外观相似 + 时间连续 + 空间可达）；
- 输出分两栏："观察到的"与"推断的"；
- 只有存在测量或两条独立观察时，才允许把边标为"机制"；否则只给时间顺序；
- 不输出"根因/责任"。

**Rationale**:
- 宪法 I 与产品红线禁止无证据结论；"前因后果"必须可证据化。
- 论文的因果题准确率 72.73，说明即便端到端模型也弱；我们不该假装更强。
- 事件链能把"过程"讲清楚，同时保留推断标注。

**Alternatives considered**:
- 让 LLM 自由写因果叙事：不可验证、容易编；否决。
- 只给事件列表：用户要的"为什么"没有回答；否决。
- 引入因果推断模型：新模型、新数据，超出范围；否决。

## D9. 模型分工与提示词

**Decision**:
- 快模型：单帧/短片段观察、OCR（画面文字）、槽位候选抽取；
- 强模型：题型分类兜底、预设抽取、证据链接建议、最终回答合成；
- 所有提示词带版本，写入 RunRecord `versions.prompt`；
- 观察提示词只允许"描述可见内容"，禁止定性；合成提示词强制"结论→证据→覆盖"结构；
- 模型输出必须是结构化 JSON；解析失败重试一次，再降级为自由文本 + 否定优先词表。

**Rationale**:
- 复用 007/011 的快/强两级路由与预算；不新增供应商。
- 观察与定性分离，避免模型在观察阶段就把"疑似"写成"确认"。
- 结构化输出便于落 Observation 与证据校验。

**Alternatives considered**:
- 全用强模型：成本高、延迟大；否决。
- 全用快模型：复杂合成质量不足；否决。
- 让模型直接输出 Claim：绕过证据与状态机；否决。

## D10. 预算与降级

**Decision**: `ReasoningBudget` 默认值（可按 pack/租户收紧）：
- `max_rounds=3`（长视频定向 4）；
- `max_windows_per_round=3`；
- `max_frames=45`；
- `max_vision_calls=12`；
- `max_input_tokens=80_000`；
- `max_wall_s=300`；
- `max_cost_usd`：可选硬费用上限；金额不可核验时不得假定零成本。
降级链固定：降低抽帧密度 → 合并或加大候选窗口以减少调用 → 跳过可选连续校验/复核 → 返回"无法确定"+覆盖。窗口调整必须继续包含原始命中锚点。
视觉、解释及其他模型调用都逐次记账；总额由明细求和，`amount_status=estimated|unavailable` 不得伪装成精确值。

**Rationale**:
- 与 SC-008/009 对齐；远低于宪法"≤40 次调用、≤400K token/分钟视频"的上限。
- 降级链固定且可见，并与宪法 V 的"降 fps → 加大窗长 → 砍可选连续校验"一致。
- 预算必须在每次付费调用前强制；只在工具入口记录或在结束后估算，无法阻止超额。
- 当前桩复现中实际 4 次调用只记 3 次，说明汇总字段不能作为账本真相。

**Alternatives considered**:
- 不设硬上限，让模型自己停：成本不可控；否决。
- 只按 token 限：帧数与调用数仍可能爆炸；否决。
- 超预算直接失败：用户拿不到部分结论；改为降级 + 覆盖。

## D11. 评测集与指标

**Decision**:
- `eval/dr_v1.yaml`：≥60 题、≥10 段 5–15 分钟视频、≥2 段 30–60 分钟；题型覆盖 T1–T8；假前提 ≥10、应拒答 ≥10、计数 ≥10；
- 每题字段：`case_id`、`video_ref`、`question`、`question_type`、`answer`、`acceptable_answers`、`reference_evidence`、`should_refuse`、`difficulty`、`tags`；
- 指标：答案可接受率（人工 4 轴 rubric）、时序误差、引用可解析率、无证据结论率、假前提纠错率、幻觉事件率、覆盖完整率、成本、时延、轮数；
- 时序 grounding 可用 LLM judge（MiRA 相关性 0.79）；逻辑/完整性必须人工或规则判定（相关性 0.17，不可靠）；
- 消融：`--no-loop`（单次均匀抽帧）、`--no-memory`（不读历史）、`--no-l0`（跳过免费信号）。

**Rationale**:
- 直接补 011 的 SC-005/015/016 缺口；MINERVA 的教训是"答案对不等于过程对"。
- 我们不追求单一总分，按题型报告，避免用平均分掩盖计数/因果弱项。
- 消融能证明每个部件的贡献，这是论文自己没做的事。

**Alternatives considered**:
- 只用 5 段 `gt_v2`：样本不足，无法覆盖题型；否决。
- 纯 LLM judge 打所有分：逻辑相关性 0.17；否决。
- 只报总分：掩盖弱项；否决。

## D12. 长视频边界

**Decision**:
- ≤15 分钟：完整循环；
- 15–60 分钟：分层索引 + 定向取证 + 覆盖声明；
- >60 分钟：仅索引级或拒绝精确结论；
- 不承诺 1 小时全片细粒度推理；多事件不合并。

**Rationale**:
- 论文 >30 分钟准确率回落到 74.75%；我们连 >10 分钟都不支持。承诺 1 小时是不诚实的。
- 分层索引让"问哪里看哪里"成立，成本可控。
- 与 spec FR-043 一致。

**Alternatives considered**:
- 全片 1 fps 细看 1 小时：3,600 帧 + 数百次调用，成本与时延不可接受；否决。
- 直接拒绝 >10 分钟：放弃真实监控场景；改为定向取证。

## D13. 与 011 A0–A4 的集成

**Decision**:
- 不新增档位；
- A2 增加内部"深度观察"模式：当问题为 T1–T6 且需要 >4 帧时，走有界循环；仍不做事件定性；
- 事件级问题在 A2 取证后升级 A3；A3 确认后，循环的候选窗口作为 P0–P6 的提示，P0–P6 仍是权威判定；
- `IntentRecord` 增加 `question_type` 与 `deep_reasoning` 槽位；`select_ladder` 据此选择 A2 深度观察或 A3；
- A3/A4 的计划预览增加"轮数/调用/成本"估算。

**Rationale**:
- 保持 011 的档位语义与确认机制，避免"深推理绕过确认"。
- A2 仍只观察，符合 011 的边界；事件定性仍归 A3。
- P0–P6 不改，避免重复实现与回归风险。

**Alternatives considered**:
- 新增 A5 档：破坏 011 的档位与前端；否决。
- 让循环直接替代 P0–P6：范围过大且会绕过测量；否决。
- 只在 A3 后做问答：A2 的观察问题无法受益；否决。

## D14. 租户隔离与审计

**Decision**:
- 所有记忆/段/轨迹查询强制 `tenant_id + user_id`（内容）或 `tenant_id`（配置）；
- 跨租户与不存在同形 404；
- 引用解析复用 `resolve_citation`，越权返回不可访问并阻止发布；
- RunRecord 记录 question/rounds/slots/coverage/cost/versions，不存 prompt 原文与密钥；
- 高成本/高风险运行留审计：谁、何时、看了什么、结论、复核。

**Rationale**:
- 宪法与 011 data-model 的硬约束；记忆是新的数据面，必须从第一天就隔离。
- 审计是"可复核"的前提；没有轨迹就无法证明"不是蒙对"。

**Alternatives considered**:
- 记忆按视频共享：跨用户泄露；否决。
- 只在 API 层过滤：绕过接口的 CLI/工具会漏；否决。

## D15. 先修五个接线缺陷

**Decision**: Phase 0 必须先完成：
1. A2 任务内帧时间戳 `0.0` → 真实时刻；
2. `start_s/end_s` 与 `start/end` 口径统一（缺键报错）；
3. `get_task_events` 返回 frames/`t_contact_est`，与 `inspect_evidence_frame` 对齐；
4. 任务完成时生成 Event Claim（`build_event_claim` 接入生产）；
5. `HarnessBudget.before_tool()` 接入工具路径，调用/token 上限真正生效。

**Rationale**:
- 没有真实时间戳，"几分几秒"必然错；没有 Claim，证据链无法引用；没有预算强制，循环会烧钱。
- 这些是 bug/接线，不是新功能；放在新功能前面，避免把缺陷带进新路径。

**Alternatives considered**:
- 在循环里绕过这些缺陷：会复制逻辑、掩盖问题、后续更难修；否决。
- 先做循环再补：时序与引用不可信，评测没有意义；否决。

## D16. 其他被否决的方案

| 方案 | 否决理由 |
|---|---|
| pgvector / 新向量库 | 当前向量存 `index_vectors.vector_json`，规模与评测尚未证明需要 pgvector；迁移成本高，收益不确定。保留为后续优化。 |
| 自由 ReAct（无界工具循环） | 成本与振荡不可控；宪法 V 与 FR-025/027 要求有界；用固定 DAG + 内层有界循环替代。 |
| 学习型镜头/动作检测器 | 宪法 III 要求先论证；首版用免费信号足够；无标注与权重。 |
| 1 小时全片细粒度推理 | 论文 >30min 已回落；成本不可接受；改为定向取证 + 覆盖声明。 |
| 端到端 RL 训练取证策略 | 无轨迹数据、无训练预算、不可审计；用 rubric + 预算替代。 |
| 让 VLM 直接输出 Claim | 绕过证据与状态机，无法保证三元组与独立性；否决。 |
| 用音频塔做语义 | v1 无音频能力；先声明缺口，避免假承诺。 |

## D17. 命中锚点与证据绑定的时间断言

**Decision**: `CandidateWindow` 是不可丢字段的候选契约：保留 `anchor_start_s/anchor_end_s`、来源、分数、选择原因与最终窗口；最终窗口必须包含锚点。T2 及所有时间结论使用 `TimeAssertion(value_s|range, granularity, error_s, binding_method, evidence_ids)`。点值只能来自有效测量边界或能支持该时刻的观察；前后帧只能夹出区间时，就输出区间并以下界/上界计算误差，禁止把解释模型给出的 `time_s/time_error_s` 直接当成测量。

**Rationale**: 当前定位把检索分映射回长段，再取长段中心 ±5 秒，确定性桩中 95–96 秒命中变成 55–65 秒窗口；同时时间槽只寻找最近 Observation，没有包含关系或距离校验。这两处会使后续观察再清晰也回答错时间。锚点包含与时间证据绑定是可测试的不变量，不依赖模型能力。

**Alternatives considered**:
- 继续用段中心并靠增加轮次修正：会反复看错位置并放大成本；否决。
- 信任模型自报时间和误差：模型没有解码时钟与帧索引时无法核验；否决。
- 所有情况都只给长区间：安全但无法满足可测量事件的秒级需求；不作为统一策略。

## D18. 逐帧观察、独立证据组与累计覆盖

**Decision**: 观察输出分为 `frame_observation`、`clip_observation` 与 `window_summary`。每条都记录真实 `frame_id/time_s`、`model_call_id`、`observation_kind` 和 `corroboration_group`。一次调用若只返回整体描述，只能形成窗口级观察，不能复制成每帧独立观察；若返回逐帧结构化结果，可分别引用各帧，但仍属于同一 corroboration group。独立证据要求不同调用/算法/测量来源且内容确实支持同一命题。
Coverage v2 按区间记录 `frame_count/unique_frame_count/effective_fps/max_gap_s`，由实际帧时间计算；控制器在同一 run 内排除已观察窗口并累计覆盖，追问再跨 run 复用已验证覆盖。

**Rationale**: 当前实现把一次 VLM 文本复制到全部帧，桩中 12 条 Observation 只有 1 份唯一文本；同时每轮重取同一 top-k，最终以 `low_gain` 停止。把“可引用帧数”与“独立证据组数”分开，既保留逐帧复核能力，也防止虚假 corroboration；真实采样统计才能判断覆盖是否足够。

**Alternatives considered**:
- 以 Observation 数量代表独立证据：会鼓励复制文本；否决。
- 每帧强制单独调用：成本过高，且独立调用不必然等于独立信息；否决。
- 只按窗口时长计算 fps：无法反映解码失败、重复帧与大间隔；否决。

## D19. 三轴运行状态与统一 Answer Gate

**Decision**: 运行状态拆为：
- `execution_status=queued|awaiting_confirmation|waiting_index|running|cancelling|completed|degraded|failed|cancelled`；
- `evidence_status=pending|sufficient|insufficient|contradicted`；
- `premise_status=not_applicable|holds|refuted|unknown`。
Coverage 另设 `negation_eligible` 与 `negation_reason`，由实际细看范围、有效采样、索引新鲜度和解码缺口决定，不与答案充分性共用一个布尔值。发布前由 Answer Gate 统一校验解释模型结果、正文、Claim、Citation、负记忆与三轴状态；任何一层不满足都不得发布，需转为 insufficient/degraded 或补充证据。

**Rationale**: 当前真实解释器路径中，模型的 `refuted` 会被后处理降为 `unknown`，控制器却判定 `sufficient`，正文仍保留否定式答案且负记忆为空。这不是单一状态字段错误，而是缺少统一发布边界。`completed + insufficient` 也必须合法，才能区分“运行完成”与“答案有证据”。

**Alternatives considered**:
- 继续用一个 `status=succeeded`：把执行成功误写成证据成功；否决。
- 只在 compose 后替换否定措辞：Claim、记忆与正文仍会分裂；否决。
- 让解释模型直接决定所有状态：不可审计且无法保证覆盖条件；否决。

## D20. 异步运行、持久事件与协作恢复

**Decision**: 保留 `POST /api/agent/chat` 统一入口；深推理前端发送 `Prefer: respond-async`，服务端立即返回 `202`、`run_id`、占位助手消息及 run/events/trace 链接，旧同步客户端不变。V14 只新增追加式 `agent_run_events`，以 `(run_id, seq)` 唯一；数据库是事件事实源，现有进程内 bus 仅作低延迟优化。SSE 支持 `Last-Event-ID/after_seq` 从数据库补发，并定期从数据库追赶其他 worker 写入的事件。高成本确认在同一 run 上恢复；取消是协作式状态转换。模型调用不包在长事务中，调用前后分别提交事件、证据与成本。

**Rationale**: 当前事件在整个 `handle_turn` 完成后才发布，聊天没有实时读取路径，刷新也无法可靠恢复。持久有序事件用最小存储改动同时解决实时进度、断线重连、多 worker 与审计，不需要先引入 Redis/NATS。

**Alternatives considered**:
- 只加速现有同步请求：无法解决超时、刷新与恢复；否决。
- 仅用进程内队列/SSE：进程重启或换 worker 即丢事件；否决。
- 首版引入外部消息总线：增加部署与运维复杂度，当前规模无必要；保留为后续扩展。

## D21. 逐调用成本账本与费用硬门

**Decision**: 每次视觉、解释、意图或其他模型调用都有 `ModelCallRecord`，记录用途、模型/提示词版本、输入帧、token、开始/结束、错误、取消、`amount` 与 `amount_status=exact|estimated|unavailable`。汇总只由明细求和；任一明细金额未知时，总金额与状态必须反映未知，不能用 0 补齐。硬费用上限在每次付费调用前检查；价格或额度不可核验时以 `cost_cap_unverifiable` 停止或要求确认。取消前已开始的调用完成后仍补记账本。

**Rationale**: 当前两轮实际发生 2 次视觉 + 2 次解释，共 4 次调用，却只记录 3 次，且 `max_cost_usd` 没有形成强制门。只有逐调用账本才能同时对账、恢复、取消和审计；估算与精确金额必须分开，避免制造虚假成本确定性。

**Alternatives considered**:
- 结束时按轮数估算：漏掉解释/重试/取消中调用；否决。
- 未知金额写 0：会错误放行硬上限；否决。
- 数据库事务包裹整个模型调用：长事务、锁竞争且无法及时发布进度；否决。

## D22. 题型与读取契约的版本兼容

**Decision**: 规格继续以 T1 事实、T2 时序/片内先后、T3 计数、T4 状态、T5 因果、T6 假前提、T7 跨视频、T8 总结为权威。新执行与 v2 契约写 `reasoning.question@2`；历史 RunRecord 不改写，由读取适配层按原版本映射：legacy T3→T4、legacy T4→T3；legacy T7 仅多视频时→T7，片内时序关系→T2，无法确定时重新分类并标注。现有 v1 `reasoning-trace` 与 `coverage-report` schema 保持不变，新增 v2 schema；v2 的 rounds 记录真实 `locate/observe/link/assess` 四段结构。

**Rationale**: 当前代码把 T3/T4 对调，并把 T7 用作通用关系，直接改枚举会让历史结果语义反转。显式版本和读取适配可以同时保证新实现一致与历史可审计；保留 v1 schema 也避免设计阶段无谓破坏现有契约测试。

**Alternatives considered**:
- 原地改写历史题型：破坏审计且可能误分类；否决。
- 为兼容继续沿用错误题型：会让新评测与 UI 永久歧义；否决。
- 直接改 v1 schema：旧客户端与历史记录立即不兼容；否决。

## D23. 授权引用与三层可复核界面

**Decision**: Citation locator 只暴露 `video_id`、`time_s/time_end_s`、相对 `stream_url/frame_url` 与可选观察 ID，不暴露本地路径。视频播放复用 `GET /api/videos/{video_id}/stream`，库帧复用 `GET /api/videos/{video_id}/frames/{name}`；Agent 运行帧新增受权 observation frame 读取接口。界面分三层：L1 进度/状态/累计成本，L2 每轮四步与证据组，L3 覆盖、缺口、降级与版本；点击引用后在授权播放下 seek 到对应时刻。

**Rationale**: 当前 trace 的 `answer.reasoning` 不带 rounds，而前端按 rounds 渲染；RunRecord 白名单还会过滤 cost/versions/degradations，引用只是不可点击文本。三层视图避免把全部内部细节堆给用户，同时让进度、证据与覆盖分别可核验。

**Alternatives considered**:
- 返回本地文件路径或永久签名 URL：泄露部署信息或绕权；否决。
- 只展示最终答案：无法复核过程与成本；否决。
- 默认展示全部内部 prompt/轨迹：泄露敏感信息且不可读；否决。

## D24. 真实有效性发布门与证据优先级

**Decision**: 发布评测按顺序设置闸门：①候选 Recall@k 与锚点包含；②逐帧证据一致性、时间绑定、引用定位；③T6 三轴/正文/Claim/负记忆一致；④真实成本对账与预算；⑤才计算答案可接受率、时序误差和题型指标。基线必须是同模型、同预算、单次均匀抽帧；消融分别关闭 loop、memory、L0。`dr_v1` 当前只有 60 题草稿，只有 T2 有时刻标注且缺少 30–60 分钟真实视频，必须补标注与真实语料后才能作为发布集。

**Rationale**: 候选未命中、帧证不一致或账本失真时，答案总分没有解释力。当前 fixture 与合成测试能验证契约，但不能证明真实网关准确率、长视频能力或成本收益；把这些证据分开可以防止“测试全绿”被误读为“生产有效”。

**Alternatives considered**:
- 先追求答案总分再补基础指标：可能靠猜测得分并掩盖系统性失真；否决。
- 只用 LLM judge：逻辑与完整性判断不可靠；沿用人工/规则主评。
- 只用既有 5 段 `gt_v2`：样本与题型不足；`gt_v2` 继续作为回归门而非能力证明。

## D25. 开放 TaskContract 与版本化 TaskGraph

**Decision**: 不再把 T1–T8 当作封闭意图路由。所有请求先形成 TaskContract：`goal/output_kind/video_ids/time_scope/assumptions/risk/deadline/max_cost/evaluation_tags`。T1–T8 只用于评测切片，可为空或多标签。Agent 再把目标编译为 typed TaskGraph，节点包括 `retrieve/locate/observe/measure/compare/count/link/verify/synthesize/clarify`，带依赖、槽位、状态、能力和路由决策。计划可随证据修订，但每次产生 plan version、diff 与原因；模型只能提议，确定性 Policy 才能批准执行。

**Rationale**: 固定题型加固定四步循环无法覆盖真实用户的组合问题、比较问题、开放调查和追问。typed graph 同时提供开放表达与有界执行，比自由 ReAct 更可控，比固定 DAG 更灵活。VITAL、VideoARM 支持按需工具交互，SAGE 支持不同推理长度；本方案把这些思想外置为可审计控制，不引入训练。

**Alternatives considered**:
- 继续强制一个主题型：会把复合目标压扁，用户无法表达开放调查；否决。
- 无界自由 ReAct：成本、权限、振荡与恢复不可控；否决。
- 为每种场景写死 workflow：场景越多维护越差；改为通用节点、能力注册和 pack 配置。

## D26. Any-horizon 执行与边际证据收益

**Decision**: 简单问题允许一次检索／观察／计算后结束；复杂问题才展开多轮。每轮由 Planner 根据未填槽位、未排除假设、冲突、风险、期限和预算提出候选下一动作。首版以可解释规则估计“预期槽位增益 + 不确定性下降 + 风险下降”相对于调用成本／时延的收益，记录估计与真实结果；不得把模型自报“还想再看”直接当执行依据。原有四步是取证子循环，不要求每个简单请求形式上凑齐四轮或四个阶段。

**Rationale**: SAGE 的核心启发是不同问题需要不同推理长度。统一多轮既拖慢简单问题，也不保证复杂问题找到证据。以证据收益控制执行可同时服务准确率和时效性，并保留硬上限与诚实降级。

**Alternatives considered**:
- 所有问题固定三轮：简单问题浪费，复杂问题仍可能不足；否决。
- 完全由模型决定何时继续：无法保证预算和终止；仅允许提议。
- 只按 wall clock 截断：可能在证据即将闭合时停止；预算与证据收益共同决定。

## D27. 能力优先的大小模型级联，而非静态快慢分工

**Decision**: 用 CapabilityDescriptor 注册每个工具／模型的 typed input/output、模态、证据类别、前提、版本和成本／时延画像。路由最小单位是 TaskNode：L0／索引做全片廉价覆盖，小模型和快 VLM 做局部候选与观察，确定性工具做时间／几何／计数／覆盖，强 VLM／LLM 处理歧义、多证据融合、冲突与最终合成。升级到强模型必须有 `ambiguity/conflict/high_risk/insufficient_observation/fusion_required/user_requested` 等原因；每次选择写 RoutingDecision 并关联实际 ModelCallRecord。首版用规则与留出集标定，不训练路由器。

**Rationale**: 静态“快模型观察、强模型合成”仍会对简单观察过度调用、对困难观察调用不足。VL-RouterBench 说明路由需要联合质量、成本与吞吐评价，且现实路由与 Oracle 有差距；因此路由本身也必须成为评测对象，不能宣称天然节省或天然更准。

**Alternatives considered**:
- 全用强模型：成本与时延不可控，也不能修复检索缺证；否决。
- 全用小模型：复杂融合与歧义处理不足；否决。
- 多 Agent 默认互相讨论：没有独立信息时只增加 token 与虚假一致；只在有明确角色与证据增益时使用。

## D28. 多假设、反证与检索／融合分离

**Decision**: 对歧义、因果、假前提和开放调查维护 HypothesisSet，每个假设有 `open/supported/refuted/unknown`、支持证据、反证与来源。Planner 不只寻找支持当前叙述的证据，也要安排能区分备选解释的观察或测量。评测增加两条诊断路径：正常端到端路径用于测检索+融合；把人工参考证据直接提供给融合器的 oracle-evidence 路径用于单独测融合。失败归因至少区分 `retrieval/fusion/both/unknown`。

**Rationale**: HERBench 明确区分 retrieval deficit 与 fusion deficit；仅看最终答案无法知道应该改定位还是改模型。多假设可避免 Agent 把第一片段当唯一解释，也能让“为什么继续看”具有可检查的证伪目标。

**Alternatives considered**:
- 只优化最终答案总分：可能靠猜对，无法定位瓶颈；否决。
- 找到支持证据就停止：确认偏差高；高风险与歧义问题必须考虑反证。
- 把 oracle-evidence 成绩当真实端到端成绩：只用于诊断，发布报告必须分列。

## D29. 版本化渐进回答与有效时效

**Decision**: AnswerSnapshot 区分 `interim/final` 与 `unverified/partially_verified/verified/insufficient/contradicted`，每个版本关联 Claim、证据状态、时间和被替代版本。系统可以尽早发布“已确认的小结论／正在核查／仍未知”，但不得把初步线索显示成最终答案。时效指标至少包括：受理时延、首个真实进度、首个可行动证据、部分已验证回答、最终已验证回答的 p50/p95，以及配置期限内的完成率；流式场景另记录相对首个充分证据的过早／过晚时间。

**Rationale**: 用户需要尽早知道系统发现了什么，但过早回答会变成猜测。StreamReady 表明“何时回答”与“回答什么”应共同评价；对离线深推理，对应设计是版本化渐进输出和分阶段时延，而非只看请求总耗时。

**Alternatives considered**:
- 一直等待最终答案：长任务体验差，用户无法及时纠偏；否决。
- 尽早输出未标记猜测：会误导并污染后续记忆；否决。
- 用首个 token 当时效指标：不代表有可用证据；必须分别测首个真实证据与已验证回答。

## D30. 四联动混合主动工作台，而非思维链展示

**Decision**: 前端由同一 RunRecord／Plan／Event 事实源投影四个联动视图：对话、任务图、视频时间轴、证据矩阵。用户能看到当前目标、下一动作及原因、工具／模型选择、已看与未看、支持／反证、初步／最终状态和成本；可纠正实体、前提、证据或范围，可要求继续查看、重查、确认或取消。纠错形成用户来源记录和新 plan／answer version；已完成 run 的纠错创建关联的新 run，不改写历史。只展示可审计动作和证据摘要，不输出隐藏 CoT、完整 prompt 或敏感上下文。

**Rationale**: 当前“每轮四步”只能证明后端有动作，不能帮助用户理解为什么这样分析或如何介入。MIVAIS 强调混合主动系统的状态同步与 provenance；四视图把用户判断纳入同一个可恢复控制回路，而不是另做一套前端假状态。

**Alternatives considered**:
- 展示完整 CoT／prompt：既不等于忠实解释，又可能泄露敏感信息；否决。
- 只做进度条和最终引用：无法看见计划、反证与覆盖，也无法有效纠错；否决。
- 前端自行推断进度：与后端状态漂移；所有视图必须从事实源投影。

## D31. 校准、选择性回答与质量－覆盖联合发布

**Decision**: 模型自报置信度只保留为原始信号，不直接显示为概率。按场景、任务、模型与证据状态在冻结留出集上标定可靠性；没有适用校准数据时只显示“未校准／证据状态”，不显示精确百分比。发布报告同时给出回答覆盖率、已回答错误率、高置信错误率、证据不足率与 risk–coverage 曲线；不得通过增加拒答隐藏错误，也不得通过强行回答掩盖不确定性。

**Rationale**: Unveiling Uncertainty 观察到 MLLM 误校准及倾向回答而非承认未知。证据充分性是工程门，统计校准是真实数据门，两者不能互相替代。用户真正需要的是“在承诺的风险水平下能覆盖多少问题”，而非脱离覆盖率的准确率。

**Alternatives considered**:
- 直接显示模型 0.9 为 90% 正确：没有统计含义；否决。
- 只报选择性回答后的准确率：会隐藏大量未回答；必须同时报覆盖。
- 所有场景共用一个置信阈值：领域与任务漂移下失效；按适用域标定并报告过期。

## D32. 场景扩展、开放问题与步骤级泛化评测

**Decision**: 核心控制器只理解通用 TaskContract、TaskNode、CapabilityDescriptor 和证据语义；领域词、阈值、ROI、rubric、可用能力与发布范围放场景包。新增能力通过注册与契约测试接入，不在控制器堆领域 if/else。真实评测除 T1–T8、时长与难度分层外，必须包含组合问题、同义改写、未见场景／未见能力组合和人工参考证据；同时评估节点动作是否合法、工具输入是否匹配、步骤是否产生新证据、完整链路是否成功。发布按质量－时延－成本 Pareto 对照始终快、始终强、单次均匀抽帧与 loop/memory/L0 消融。

**Rationale**: “最灵活”不能等于无边界，也不能等于每个场景重新写一套管线。Agent-X 强调步骤与工具使用评价，VL-RouterBench 强调联合质量成本；只有开放改写和未见组合才能检验平台是否真正通用，而非记住固定模板。

**Alternatives considered**:
- 用固定题库总分证明通用：容易过拟合模板；否决。
- 核心代码写领域分支：违反场景包边界并降低扩展性；否决。
- 只选表现最好的模型／场景报告：产生选择偏差；必须冻结全集与全部对照。

## D33. 视频关联、可否定缺失与不可核实问题必须分开

**Decision**: TaskContract 增加 `video_grounding=video_only/video_with_context/not_video_grounded/unknown`。对可在视频中验证的存在性问题，系统通过相关范围检索、细看与 Coverage 的否定资格区分“明确没有／未观察到／无法确认”；对与视频无关或无法由视频核实的问题，直接说明边界，不开展无意义的全片扫描，也不得把它伪装成“视频没有”。外部上下文若被允许，必须与视频证据分源标注，不能混入视频 Claim。

**Rationale**: 开放世界中没有“检索不到就等于不存在”的通用规则。用户希望得到明确答案，但明确不等于武断：可否定缺失需要覆盖证明，无关问题需要范围识别。这个分离同时减少无意义模型成本，并防止 Agent 为了迎合问题编造视频内容。

**Alternatives considered**:
- 所有“没有结果”的问题都回答“视频中没有”：把召回失败、解码缺口和无关问题混成否定；否决。
- 所有不确定情况都拒绝回答：无法满足可证明否定与无关问题的清晰反馈；否决。
- 让模型自由判断相关性：缺少覆盖与发布约束；模型只提议，Answer Gate 按证据状态决定最终措辞。

## D34. 失效预警使用可靠性评估，而不是正确率承诺

**Decision**: 每个 AnswerSnapshot 增加 ReliabilityAssessment：`band/applicability/calibration_profile_id/risk_codes`。风险码至少覆盖相关范围未细看、采样间隔过大、索引 stale、解码缺口、证据冲突、测量无效、身份歧义、模型／场景域外和校准缺失。系统根据这些工程信号与 D31 的留出集校准产生可靠性档位和失效预警；域外或无适用校准时只能 `unassessed`，不输出伪造百分比。真实评测预先定义“人工不可接受回答或关键路径无效”为失败，报告预警召回、误报、覆盖和分层置信信息。

**Rationale**: “失效可预估”应理解为对已知风险与统计失效的预警，而不是预言每一次错误。D31 说明模型自报置信度不可靠；把可审计工程风险与真实校准结合，才能在发布前选择回答、降级、继续取证或人工复核，并让界面解释为什么可能失败。

**Alternatives considered**:
- 给所有答案显示一个模型置信百分比：误校准且无适用域；否决。
- 只在失败后记录原因：无法提前干预；风险码和预警必须在回答发布时生成。
- 承诺可靠性档位保证答案正确：统计校准不能消除个体错误；明确禁止。

## D35. 报告是 AnswerSnapshot 的受控投影，不是第二套推理

**Decision**: 新增 ReportContract 与 `reasoning-report.schema.json`。交通专业模板和通用调查模板都从固定 source_answer_version 生成，报告包含版本化章节与 statement；observed/inferred/refuted statement 必须关联 Claim/Citation，覆盖、局限、探索性状态和模板版本随报告保存。来源回答更新后只有用户或明确策略请求才生成新 report version，旧报告只读。额外模型合成仍走 TaskNode、RoutingDecision、预算和 Answer Gate。

**Rationale**: 报告的主要风险不是排版，而是为了章节完整引入来源之外的事实。把报告约束为证据投影可以同时支持交通六章式专业表达与其他场景的通用摘要、时间线、备选解释和建议，并避免聊天答案与报告各说一套。

**Alternatives considered**:
- 另起一个报告 Agent 自由阅读视频并写作：重复取证、成本增加且结论可能漂移；否决。
- 只把聊天文本放进固定模板：无法逐条验证事实与数字；否决。
- 所有场景共用交通章节：不符合非交通用户目标；通用 profile 与场景 pack 分离。

## D36. Correction、Feedback 与 ImprovementRelease 三段分离

**Decision**: Correction 只修正当前／关联运行的目标、实体、前提、证据或范围；FeedbackRecord 只记录面向后续改进的评价与建议，含目标版本、审核状态和是否允许评测使用；ImprovementRelease 才负责提示词、模型档案、路由、Policy、pack、模板和校准的版本化发布。反馈必须经授权审核与去毒后进入冻结／调参数据，生产变更必须有关联对照、关键分层、审批、灰度和回滚。禁止未经审核的在线自改提示词、模型或规则。

**Rationale**: “用户提建议后持续提升”需要闭环，但直接把反馈变成生产规则会被误解、恶意输入或单一样本带偏。三段分离既能让当前任务立即重查，也能保证长期改进可评价、可回滚、可审计；这与 D24 的真实发布门和 D30 的混合主动 provenance 一致。

**Alternatives considered**:
- 用户点踩后自动改写系统提示词：不可预测且易被提示注入；否决。
- 把当前纠错直接当真值训练：用户也可能出错，且污染评测；必须审核。
- 只做线下人工记录而没有版本关联：无法证明哪次变更带来提升；否决。

## D37. 以用户主旅程验证界面，而非堆叠技术面板

**Decision**: 默认信息架构围绕“提问 → 查看计划／证据 → 纠错／继续 → 生成报告”，四联动仍是同一事实源的视图，不是四个并列复杂菜单。默认展示直接回答、当前动作、关键证据与风险；任务图、成本、版本和技术细节按渐进披露展开。至少用 8 名目标用户验证证据定位、覆盖／初步状态理解、纠错和报告导出，按分析员、复核员等角色记录任务成功率与误解点，再调整菜单与默认展开状态。

**Rationale**: 用户需要判断系统是否在回答自己的问题、证据是否足够以及如何介入，而不是理解 A0–A4、P0–P6 或事件 schema。MIVAIS 的混合主动状态同步解决“同一事实源”，可用性任务测试解决“用户是否真能使用”；两者不能相互替代。

**Alternatives considered**:
- 以全部技术面板同时展开证明系统强大：认知负担高，关键风险被淹没；否决。
- 只做极简聊天隐藏全部过程：无法复核和干预；否决。
- 由开发者走查替代目标用户测试：无法发现真实角色误解；否决。

## D38. 用户规则编译进 TaskContract，测量交给确定性能力

**Decision**: TaskContract 增加 `analysis_rules` 与 `requested_artifacts`。AnalysisRule 保存原始文本、`source=user|pack|derived`、开放 kind、typed parameters、scope 与 `proposed/accepted/rejected/unsupported` 状态；模型可以提议结构化规则，但 CapabilityDescriptor 的 typed schema 与确定性 Policy 负责校验，只有 accepted 规则进入 TaskGraph。用户修改阈值、范围或产物要求时生成新 plan version 和 diff，不覆盖历史执行。以“停留超过 3 秒”为例，规范参数是 `operator=gt/threshold_s=3`；2.9、3.0、3.1 秒是必测边界，采样误差另作为测量不确定性处理。

**Rationale**: 开放灵活性不等于让模型自由解释数字。把“用户意图的可变表达”与“计算语义的确定执行”分开，既能承载大量临时问题，又能测试规则是否被忠实执行；kind 保持开放避免新型规则受枚举限制，typed parameters 又防止任意文本直接进入工具。

**Alternatives considered**:
- 为临停、铁路入侵等分别增加固定意图与控制器：无法覆盖用户临时改阈值、组合输出和新场景；否决。
- 把原始提示词直接交给大模型计算数量和时长：无法保证边界、去重和几何一致；否决。
- 用场景默认规则静默覆盖用户规则：回答看似稳定但答非所问；必须显示冲突并确认或拒绝执行。

## D39. EvidenceArtifact 是可重算的派生标注层，不是新事实源

**Decision**: 新增 `evidence-artifact.schema.json`，统一标注截图、片段、时间线和数据表的来源版本。标注图保留不可改原帧与授权 `source_frame_url`，派生内容使用受权相对 `content_url`；记录 run／plan／answer、video/time、Observation／Citation 及适用轨迹／测量。overlay 含目标、双语 label、归一化几何与 `observed/inferred/unknown` 模式，应用层校验坐标边界、引用存在性、版本链和租户权限。产物可由同源证据重新生成，但不因此成为新的独立 corroboration group；报告只引用 artifact id，事实仍由 Claim/Citation 约束。

**Rationale**: 用户需要“截图标识出来”，但图片本身可能放大误判：一个框或“故障”文字会让猜测看似已被证实。原帧与标注层分离、观察与推断视觉分层、版本与引用闭合，才能让截图既可读又可审计，也避免把派生图重新当作独立证据循环加强结论。

**Alternatives considered**:
- 直接改写原帧并覆盖保存：破坏证据保真和历史复核；否决。
- 只返回图片路径或 Base64，不保存来源：无法授权、回链或重算；否决。
- 把标注图当成新观察再次喂给融合器增加置信：属于同源证据循环；禁止。

## D40. 交通与铁路共用测量—假设—产物闭环，场景差异留在 pack

**Decision**: 道路组合任务复用通用 `count/measure/verify/annotate/synthesize` 节点：先明确计数时间与去重口径，再由轨迹计算停留，按 accepted 规则筛选，生成回链截图，最后用 HypothesisSet 评估故障、上下客、如厕等原因。铁路任务复用同一节点体系：以授权 ROI／边界和轨迹时空相交形成入侵测量，以连续动作、人员—区域关系及年龄组不确定性区分玩耍、经过、停留和未知。领域词、ROI 语义、规则模板、测量前提、rubric 和报告 profile 由 pack 注册；缺边界、标定或连续证据时只输出可完成部分与 capability gap。真实评测按道路、铁路各至少 10 段视频单列；无外部真值的原因只评价证据合规，不创造“原因准确率”。

**Rationale**: 两个案例共同检验平台是否真正开放：变化的是规则、几何和 rubric，不变的是证据槽位、动态计划、确定性测量、多假设和产物契约。这样能支持灵活问题，同时避免把“小孩”“车辆停住”等单帧外观直接升级为行为或原因事实。

**Alternatives considered**:
- 为两个案例各写一条端到端固定 workflow：短期可演示，长期会复制控制、证据与报告逻辑；否决。
- 用大模型从一张截图直接判断故障、如厕或儿童玩耍：外观无法唯一决定这些结论；只能形成待证假设。
- 没有真实标注也报告原因或行为准确率：制造不可核实的有效性；只允许冻结 rubric 与明示未知。

## 未决与需实测项

1. **分段阈值**（高/低阈值、最短/最长段）需在真实监控/行车记录仪 fixture 上标定；首版给初值，评测后调。
2. **候选打分权重**（0.45/0.25/0.20/0.10）是初值；用 `dr_v1` 做小规模网格搜索，但不得过拟合。
3. **状态变化检测**的具体算法（帧差 + ROI 均值 + 颜色直方图）需按场景包配置；交通信号灯与门开是首批用例。
4. **45 分钟索引耗时**需本机实测；若 p95 超 15 分钟，先降关键帧密度，不降覆盖。
5. **人工可接受率 rubric** 需在 Phase 5 前冻结；否则 SC-001 无法判定。
6. **停留测量与采样误差** 需在真实轨迹上标定，严格阈值语义不变，但跨阈值的不确定区间必须单独报告。
7. **铁路 ROI／标定与儿童行为 rubric** 需由授权边界和连续人工标注建立；没有这些输入时不能验收入侵或“玩耍”结论。
8. **开放场景样本量与置信区间** 需在 SC-050 实测后评估；各 10 段仅是最低入门样本，不构成全场景保证。

以上是待标定参数，不是需求澄清项，不阻塞 P0 缺陷修复与契约落地；但在对应真实语料、标注和网关评测完成前，SC-001/002/004/006–011/021/029–050 只能标记“未验证”。P0 证据保真与记账缺陷未修复前，不得开始答案总分的发布验收。
