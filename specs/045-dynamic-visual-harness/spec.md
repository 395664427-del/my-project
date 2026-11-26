# Feature Specification: 动态视觉推理 Harness 与开放视觉感知原语（`045-dynamic-visual-harness`）

**Feature Branch**: `045-dynamic-visual-harness`  
**Created**: 2026-11-17  
**Status**: Ready for Implementation（`spec.md` / `plan.md` / `research.md` / `data-model.md` / `contracts/` / `quickstart.md` / `tasks.md` 45 项已就绪；代码未动）  
**Migration Slot Reserved**: `V32`（若阶段二确认需要新增表/列则使用，不与 `043` `V30` / `041` `V31` 重叠；严格遵守租户+用户隔离与只增可逆原则）  
**Upstream Contracts**: 宪法 `v1.4.0`（I–XII）、[043 unified-investigation-session](../043-unified-investigation-session/spec.md)、[041 run-trace-single-source](../041-run-trace-single-source/spec.md)、[033 agent-capability-system](../033-agent-capability-system/spec.md)、[specs/_registry/README.md](../_registry/README.md)

---

## 0. 问题陈述与核心定位（对标视频领域的 Claude Code）

传统视频分析围绕“检测闭集类别 + 位置/特征值匹配 + 固定剧本流水线”运转，一旦目标没有预定义类别/特征值、或因果跨越多段时间窗与多路机位，系统就只能停留在关键词匹配或人工规则分支上。

本项目目标是对标软件工程领域的 **Claude Code**：以单一模型主导的 `InvestigationSession` / `SessionRuntimeAdapter`（`openjiuwen` 核心）为中心，把视频勘查做成**非线性、依据每步观测动态改道的动态工作流（Dynamic Workflow）**——发现包不见了，可以停下正序扫描、倒序追查携带者、放大核对手部动作、挂载轻量隔离视觉子代理比对前后场景、将确认的关键帧与外观特征钉入工作记忆，最后经四层独立内容复核与 `StopPolicy` 诚实结案（或诚实拒绝/标疑似）。

截至 2026-11-17，`043` 已把统一组合根、四层多模态复核（`T172`）、COCO-80 全类解锁（`detect_window`）、`indexed` 过滤（`T174`）与 ROI 参数校验接通主链；**仍缺的两翼**构成本规格范围：

1. **Wing A · 开放视觉感知原语（Open Perception Primitives）**：开放词汇/参考图指称定位、外观 ReID 候选与轨迹缝合、行为者—客体（持握/交接/携带）交互归因、轻量实例/接触掩码。
2. **Wing B · `openjiuwen` 动态工作流 Rails & Visual Working Memory**：在 `SessionRuntimeAdapter` 内部集成 `TaskPlanningRail`、`TaskCompletionRail`、`SubagentRail`、`SkillUseRail` 与 `ContextEngine`（承载可控视觉工作记忆），形成“观察 → 建假说 → 动态分叉/回溯 → 记忆钉扎/折叠 → 独立复核 → 闭合回答”的完整 agentic 推理循环。

> **架构红线（Constitution v1.4.0）**：
> - `045` **不得**新建第二套执行器（Executor）、平行 Planner、第二份 `RunStore` 或平行 `EntityRegistry`/`EvidenceGraph`（原则 X / XII）。一切控制流封装为 `SessionRuntimeAdapter` 内的 Rail / `ToolDescriptor` / `ContextEngine` 组件，Trace 全量写回 `041` (`panoptes.agent.run_events`)，`WorkingSet` (`EvidenceGraph` / `CoverageCube` / `QuestionGraph` / `HypothesisSet` / `EntityGraph`) 仍是唯一会话真相源。
> - `045` **不得**把场景逻辑写死进平台或核心工具卡（原则 VII）：通用视觉原语与领域知识/技能通过 `SkillUseRail` + `scenario/packs/` 注入，禁止按交通/安防/医疗/体育/影视硬写专用执行管线。
> - 一切 SC 阈值在 **042 外部锚点** 与 **043 独立人工 GT** 出数前一律标为 **`provisional`**（原则 VI）。

---

## 1. User Scenarios & Testing *(mandatory)*

### User Story 1 - 开放词汇与参考图指称定位（Priority: P1 · Wing A）

调查 Agent 在面对没有 COCO 固定类别名、或需要属性/空间区分的目标（例如"柜台角落深蓝色帆布双肩包"、"持拐杖且穿黄色反光背心的人"、或用户上传/裁剪的一张参考图）时，能调用开放指称原语返回候选边界框、匹配置信度、指称方式与权重版本。当指称模型未就绪、目标被严重遮挡或无法定位时，原语明确返回 `capability_gap` / `no_confident_match`，绝不偷偷退回到闭集类别乱猜。

**Why this priority**: "没有固定特征值时也能找得到、跟得住"是跳出传统检测/特征匹配的第一步；否则 `detect_window` 即使开放了 COCO-80 仍无法定位长尾物体与细粒度描述实体。

**Independent Test**: 注入受控视频帧与模拟开放指称 Backend（正常命中、空结果、未配置模型三态）跑闭环单测与会话集成测试；断言失败/未配置时返回 `capability_gap` 且绝不调用闭集分类顶替。

**Acceptance Scenarios**:

1. **Given** 会话已打开当前用户所属的视频且开放指称 Backend 可用，**When** Agent 发起文本指称或参考图 crop 指称请求，**Then** 原语返回标准化像素/归一化边界框、置信度、时间戳与源帧引用（带 `ArtifactRef` 与模型/权重指纹），且作用域严格收窄至当前 `tenant_id + user_id + conversation` 视频。
2. **Given** 开放指称权重缺失、超时或目标不在视野内，**When** 调用指称原语，**Then** 返回明确 `capability_gap` 或空候选 + 诚实原因码，不得把闭集检测器（如把"工具箱"硬猜成 `suitcase`）当作指称结果。

---

### User Story 2 - 外观 ReID 候选与跨时间窗/跨视角实体关联（Priority: P1 · Wing A）

在同一视频的不同时间段（目标遮挡、离开画面后重入、场景切换倒追"五分钟前是谁拿着它"）或经父级授权的多机位调查中，Agent 可提取并比对目标的外观嵌入特征（复用或扩展检索同空间表征及专用行人/物体 ReID 提取器），联合时空约束产出带相似度与阈值口径的 **ReID 候选关联表**（`candidate` / `conflict` 保留，不自动确认唯一身份）。

**Why this priority**: 偷包倒追、交通肇事前后追踪、教学/体育动作连续性分析以及多摄像头关联都依赖"跨中断把人/物重新接上"，且必须严格守住 `043` "cross-source identity cannot auto-confirm" 红线。

**Independent Test**: 构造遮挡重入与外观相似干扰项测试夹具，断言高相似度输出为候选记录并保留竞争匹配，跨源结果永远维持 `candidate` / `suspected`（不可 `confirmed`）。

**Acceptance Scenarios**:

1. **Given** 两个时窗内存在两条断档 tracklet 与其裁剪图像产物，**When** 调用外观 ReID 比对原语，**Then** 返回有序候选对 `(track_a, track_b)`、原始余弦相似度、所用模型与校准信息，并将候选写入 `WorkingSet` / `EvidenceGraph` 供后续 `verifier` 复核。
2. **Given** 两个不同外观特征相似个体形成冲突，**When** 相似度差低于消歧裕度或存在时空矛盾，**Then** 明确标为 `ambiguous` / 保留双方冲突记录，不得强行合并轨迹 ID。

---

### User Story 3 - 行为者—客体交互归因与轻量实例/接触掩码（Priority: P2 · Wing A）

在“谁拿走了/放下了某物体”“人与物体何时发生持握、递接或物理接触”问题中，Agent 可调用交互归因原语取得行为者—客体候选对与关键动作窗口，并可按需请求轻量实例/接触掩码作为精确几何测量（对齐 `gap_scan.v1`）与四层复核的辅助输入。当无法分辨具体行为者时，原语诚实输出 `direction_only_no_actor` 或 `association_undeterminable`，禁止编造主体归属。

**Why this priority**: 这是连接 "看到人 + 看到包" 与 "推导出谁拿了包" 的关键感知桥梁；掩码则为碰撞接触判定提供亚框级几何依据。

**Independent Test**: 用交互测试夹具与掩码合成夹具验证：① 清晰接触+持握返回候选与关键时间戳；② 遮挡/多人交错下输出 `direction_only_no_actor` 且保留竞争候选；③ 掩码失败显式降级而不阻塞主回路。

**Acceptance Scenarios**:

1. **Given** 一个已定位的客体窗口及周围人物轨迹，**When** 调用交互归因原语，**Then** 输出带时间支撑区间的 `InteractionCandidate`（`actor_candidate_ids` 可空，标注状态 `carrying` / `handover` / `picking_up` / `putting_down` / `undeterminable` 等）与对应源帧证据引用。
2. **Given** 多人同时遮挡或背对镜头导致无法归因，**When** 归因原语运行完成，**Then** 显式返回 `direction_only_no_actor`（仅给出状态变化时间与区域），不强绑某一人 ID。

---

### User Story 4 - `openjiuwen` 动态工作流 Rails（自适应重规划、回溯与轻量视觉子代理）（Priority: P1 · Wing B）

Agent 不再受限于单次线性 `scan → dense → zoom`，而是在单一 `SessionRuntimeAdapter` 执行核内通过可插拔的 **`openjiuwen` Rails** 实现真正的动态推理流：

- **`TaskPlanningRail`**：依据每一步工具返回与假设验证结果动态改写调查子目标（例如正序扫描在 `t=42s` 发现包已消失，主动裂变“0–42s 倒追最后一次见到包 + 识别当时接触者”，或因线索否证回粗 `ascend` 换窗再探），所有修改必须以 `QuestionGraph` / `HypothesisSet` 增量落回 `WorkingSet`，**禁止先于循环静态排定固定工具剧本**。
- **`TaskCompletionRail`**：在框架声明“尝试结束”时拦截校验——挂接 `StopPolicy` 与 `adjudicate_candidate` 状态，存在未闭合必答子目标、未经像素/测量核验的正文 Claim、或高假阴性覆盖空洞时返回可执行的重开/补缺指引。
- **`SubagentRail`**：面向高耗时或相互独立的调查支路（例如"同时对照 2 号通道走廊入口 00:30–02:00 谁经过"、或长视频两段孤立窗口精看），从主代理安全派生受 `Tenant/User` 隔离、配额受主 `BudgetLedger` 约束的轻量隔离视觉子代理，回收结构化 `EvidenceGraph` 增量，冲突与未核验标识原样保留（对齐 `043` `merge_source_graph`）。
- **`SkillUseRail`**：按任务域与当前线索动态发现与注入领域分析指南/工具组合卡片（交通/安防/电影/体育/教学/医疗辅助说明等），而不引入 `if domain == ...` 硬编码分支或专用流水线。

**Why this priority**: 对标 Claude Code 的灵魂不在堆 CV 工具，而在"根据当前看到的结果随时拐弯、分拆子任务、回退重查、按技能规范查缺补漏"的动态控制环与严格的完成校验门。

**Independent Test**: 构造"动态分叉/倒追 + 死路回粗 + 早停拦截"三类确定性集成场景与 `SubagentRail` 预算/隔离测试：验证同一 `SessionRuntimeAdapter` 主循环在不同中间观测下走出的工具轨迹与 `QuestionGraph` 自适应演化，且每个动作事件全部进入 `041 TraceEvent`。

**Acceptance Scenarios**:

1. **Given** 工具观测否定了初始假设或揭示关键转折时刻，**When** `TaskPlanningRail` 在步骤边界评估当前 `WorkingSet`，**Then** 动态更新开放问题与竞争假设并允许倒序跳窗或尺度升档（`zoom` / `dense_frames`），不强迫走完线性扫描。
2. **Given** 主模型企图在关键问题未闭合或内容未复核时结束对话，**When** `TaskCompletionRail` 拦截收尾，**Then** 拒绝停机并向模型反馈精确缺口与覆盖未看区间，迫使其继续调查或诚实给出 `partial` / `unknown` 收束。
3. **Given** 多区域或多摄像头需并行/隔离勘查，**When** `SubagentRail` 派生受限子调查，**Then** 子代理共享根 `BudgetLedger` 总限额且继承 `tenant_id + user_id` 与源权限；子代理产出的 Claim 在合入父图后保持非确认态直至独立复核。

---

### User Story 5 - `ContextEngine` 与可控 Visual Working Memory（Priority: P1 · Wing B）

面对长视频、多轮追问或高频高清裁图，Agent 通过集成在 `openjiuwen` `ContextEngine` 上的 **Visual Working Memory（视觉工作记忆）** 保持上下文清醒与证据不断链：

- Active Working Memory 分层管理：① 已钉扎的高证据帧与 ROI `ArtifactRef` + 结构化外观/位置卡片；② 跨轮实体与时空线索摘要；③ **显式负发现区间（Negative Finding Memory）**；④ 受 Token/帧预算触发的摘要折叠——始终保留原始 `observation_id` / `coverage_id` / `source_frame` 指针；
- 一旦某条 Claim 或假设在 `EvidenceGraph` 中被推翻或撤回，`ContextEngine` 自动将其从活跃工作记忆清退或标为 `superseded/retracted`，确保下一轮推理与后续追问不会再被错误先验误导；
- 所有记忆状态与 `WorkingSet.EntityGraph` / `CoverageCube` 单一事实源绑定，不生成第二份平行数据库或隐形状态机。

**Why this priority**: 没有视觉工作记忆的 ReAct 到第 6–8 轮必然失忆或爆窗口；而直接压文本摘要又会丢掉时空定位和已否决记忆，导致重复看片或幻觉延续。

**Independent Test**: 构造 12+ 步长程调查与 Claim 撤回重审集成测试：① 验证触发记忆折叠后上下文 Token 增长有界；② 关键证据 `ArtifactRef` 与 `SourceFrameLocator` 可 100% 追回；③ 被撤回 Claim 的关联断言立即从后续轮次提示上下文消失。

---

### Edge Cases & Failure Modes

- **开放模型未配置 / 权重未下载**：Wing A 原语全部返回结构化 `capability_gap`（含中英文原因），Agent 如实降级用已有 VLM 局部精看替代或声明无法定位，不得捏造框坐标。
- **跨租户 / 跨用户参考图或跨视频 ID 访问**：`refer_object` / `reid_candidates` / `SubagentRail` 全部强制校验 `tenant_id + user_id` 与当前会话视频归属，越权与不存在统一 404 / `video_not_found`。
- **子代理配额耗尽或超时**：`SubagentRail` 按主会话剩余预算切分上限，超时/失败保留已落库的部分 `Observation` 与 `failed` 覆盖区间并写 `041 TraceEvent`，不静默吞掉费用或结果。
- **记忆折叠误丢否定结论**：压缩策略必须豁免 `CoverageCube` 中已提交的强否定区间与活跃竞争假设，确保“某时段已精看确认无异常”在折叠后依然阻止重复无谓扫描。

---

## 2. Requirements *(mandatory)*

### Wing A · 开放视觉感知原语（只读感知、结构化输出、零隐式确认）

- **FR-001**: 系统 MUST 在 `043` 唯一工具目录体系下新增开放词汇与参考图指称原语（如 `refer_window` / `refer_object`），支持文本短语与当前会话授权内的参考图裁剪作为指称查询，返回边界框、归一化/像素坐标、置信度、时间戳、`SourceFrameLocator` 与模型/权重指纹。
- **FR-002**: 开放指称原语在模型未启用、权重缺失或无匹配目标时 MUST 返回显式 `capability_gap` / 空结果+原因码；MUST NOT 回落到 `CLOSED_CLASSES`（COCO-80）类别近似替换或猜测目标。
- **FR-003**: 系统 MUST 提供外观 ReID 特征提取与跨窗/跨源候选比对原语，输出候选对相似度、特征空间版本与阈值说明；跨源比对结果 MUST 保持为 `candidate` / `suspected` 状态，MUST NOT 自动标为 `confirmed`。
- **FR-004**: 系统 MUST 提供行为者—客体交互归因原语（覆盖持握、递接、拿取、放下等交互窗口），当主体无法唯一识别或多人重度遮挡时 MUST 返回显式 `direction_only_no_actor` / `association_undeterminable` 与可空 `actor_candidate_ids`。
- **FR-005**: 系统 MUST 提供轻量实例/接触掩码原语，输出多边形或掩码产物引用（`ArtifactRef`）及几何测量接口对齐（供 `gap_scan.v1` 与 `PixelReviewReader` 消费），并诚实标明当前边界范围。
- **FR-006**: 所有 Wing A 原语产出的观测均 MUST 遵循 `Observation` + `CoverageObservation` + `TraceEvent`（041）三件套契约，带采集计数与内容哈希，租户+用户双字段严格隔离。

### Wing B · `openjiuwen` 动态工作流 Rails 与 Visual Working Memory

- **FR-007**: 动态工作流控制逻辑 MUST 以 Rails / Hook 形态运行在 `SessionRuntimeAdapter` 的唯一 `openjiuwen` 执行环内，MUST NOT 新增第二个 Agent 循环、外部静态 DAG Runner 或独立 `RunStore`。
- **FR-008**: `TaskPlanningRail` MUST 根据已接受 `Observation` 增量动态更新 `WorkingSet.question_graph` 与 `WorkingSet.hypothesis_set`（支持正向/倒序时间跳跃、假说分叉、死路回粗 `ascend`），所有规划变化必须经 `041 TraceEvent` 可审计留痕，且不得在循环开始前预设固定工具调用序列（符合 `scripts/check_session_architecture.py` `fixed_prompt_tool_sequence` 门禁）。
- **FR-009**: `TaskCompletionRail` MUST 在每次终止尝试前联动 `043 StopPolicy` 与 `review_turn_evidence_graph` 门禁检查：存在未满足必需子问题、未经像素/测量内容核验的 Claim、或有效覆盖不足时阻止以 `answered` 收尾，并返回结构化缺口指引。
- **FR-010**: `SubagentRail` MUST 支持受控派生轻量隔离视觉/线索子调查，强制继承父级 `tenant_id`、`user_id`、`media` 权限与总 `BudgetLedger` 配额上限；子代理产物只能通过 `EvidenceGraph.merge_source_graph` 口径回流父会话（冲突保留、未独立复核不得入正文）。
- **FR-011**: `SkillUseRail` MUST 支持按当前问题类型与观测语义动态检索/挂载领域分析技能卡片与可组合工具指引（复用 `scenario/packs/` 声明与技能规范），MUST NOT 在核心执行路径引入按行业/领域名称分叉的可执行逻辑。
- **FR-012**: `ContextEngine` MUST 维护每会话唯一的 Visual Working Memory（活跃关键帧/ROI 引用、实体外观卡、开放假说、已确认/已撤回结论索引、负发现已看区间），在上下文预算逼近上限时自动折叠冗余观测，同时确保核心 `ArtifactRef` 与 `SourceFrameLocator` 零丢失，且立即剔除被 `Claim` 修订撤回的失效断言上下文。
- **FR-013**: Wing B 中任何外部知识、技能文本与多模态内容复核提示均 MUST 继续严格遵守凭证纪律（Constitution VIII）与“非可信输入防御”（外部文本不可越权改写工具白名单或租户边界）。

### Cross-Cutting · 评测与诚实约束

- **FR-014**: 所有新原语及动态工作流分支 MUST 同时提供双语（`zh`/`en`）用户可见状态提示与能力缺口说明（Constitution IV / V）。
- **FR-015**: `045` 的任何效果结论 MUST 通过 **042 外部锚点**（TempCompass 冲突对 + MINERVA 长视频推理轨迹）及 **043 独立标注 GT / 消融臂对照**（开启 vs 关闭 Rails/Visual Working Memory/开放感知原语）进行评测，禁止用仅测试脚本通过的 fixture 宣称通用推理准确率提升。

---

## 3. Non-Goals & Architectural Boundaries（v1 明确不做）

- **不新建平台执行管线**：不在 `src/panoptes/pipeline/` 新增场景流水线或按“案件/体育/医疗/解说”分叉执行器；场景差异通过 Skill 与 `scenario/packs/` 表达。
- **不做模型权重训练与微调**：v1 只做推理侧开放模型/表征原语适配器与多版本模型指纹登记，不引入训练任务或标注训练流水线。
- **不做跨摄像头/人脸身份 Confirmed 判决**：ReID 永远停留在带相似度与竞争项的 `candidate` 级别；涉及隐私识别的人脸库比对明确不在 v1。
- **不承担毫秒级在线流实时告警 SLA**：实时低时延底座归口 [017 live-video-runtime](../017-live-video-runtime/spec.md)；`045` 专注于离线/近线/点播与会话式深度调查推理质量与通用性。

---

## 4. Success Criteria *(provisional — 待 042 外部锚点 + 043 独立人工 GT 验证)*

- **SC-001** `[provisional]`: **开放指称零误降级率 = 100%** —— 在开放指称失败/未配置用例集上，系统绝不默默落回闭集类别替换猜框；可用状态下开放词汇基准 IoU/定位准确率较闭集基线具备统计显著提升（具体样本与基线见 042/043 GT）。
- **SC-002** `[provisional]`: **ReID 诚实关联** —— 跨窗/跨源冲突干扰用例 100% 保留竞争候选并拒绝 auto-confirm；人工标注跨中断同一实体归并任务上（如携带者换衣/短暂遮挡场景）比无外观 ReID 基线提升线索召回。
- **SC-003** `[provisional]`: **交互归因安全边界** —— 在多人重遮挡不可分辨用例上，`direction_only_no_actor` 正确拒答/保留悬疑比率 100%（零强行乱点名）；清晰交接/拿取正样本给出正确区间窗口。
- **SC-004** `[provisional]`: **动态重规划自适应性** —— 在非线性因果反转/倒追评测题（如“物品何时丢失/谁在最后接触前离开”）中，开启 `TaskPlanningRail` + `TaskCompletionRail` 相比固定线性扫描显著降低无效帧查看数或提升答案正确率，同时保持 041 TraceEvent 与工作集审计零漂移。
- **SC-005** `[provisional]`: **长程视觉工作记忆稳定性** —— 在 ≥15 步/30 分钟以上的模拟长调查中，`ContextEngine` 折叠使提示上下文 token 维持在配置预算内，被撤回 Claim 在下一轮零残留命中，`SourceFrameLocator` 溯源可解析率 100%。
- **SC-006**: **架构与安全门禁 100% 零回归** —— `scripts/check_session_architecture.py`、`scripts/dispatch_fingerprint.py`、`scripts/check_i18n.py` 与全部跨租户越权安全门禁维持零生长通过，所有 Rails 无新增未登记执行分支或第二套状态账本。
