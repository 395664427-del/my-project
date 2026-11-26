# Research: 统一调查会话（043）

**Date**: 2026-11-16  
**Inputs**: 043 spec、项目宪法 v1.4.0、当前架构、032/033 资产、041/042 边界、2026-11-16 系统审计

## R1. 唯一生产执行核

- **Decision**: 使用现有 openjiuwen `ReActAgent` 作为唯一生产模型执行核；所有轮次进入同一 `InvestigationSession` 门面。
- **Rationale**: 真实 ReAct 已存在且支持模型主导工具选择，重写会损失已验证的预算、工具和网关接线。统一的目标不是再写一个循环，而是移除循环外的题型路由与平行执行器。
- **Alternatives considered**: ① 以 `InvestigationLoop` 为生产核：其 Planner 与 ReAct 会形成第二决策核，且当前停止条件有缺陷；② 新建自定义 TAO：重复现有能力，迁移成本最高；③ 保留多引擎按题型选择：直接违反宪法 X。

## R2. 计划与 NLU 的职责

- **Decision**: NLU 只生成 `TaskContract` 所需的结构化目标、范围、约束、交付物和证据严格度。模型在 ReAct 内根据 `QuestionGraph`、证据缺口和工具目录选择下一步；不存在独立静态工具序列规划器。
- **Rationale**: 工具计划需要具体窗口、ROI、目标、预算和理由，只能在观察后动态形成。静态 dispatch 的 `args={}` 不是可执行计划。
- **Alternatives considered**: 保留 dispatch 作为工具计划器：仍会把意图映射为固定 ops；增加一个前置 LLM Planner：会形成第二规划事实源，增加漂移和成本。

## R3. 统一工作状态与旧状态迁移

- **Decision**: `WorkingSet` 成为新的会话级权威状态，包含 TaskContract、QuestionGraph、EntityGraph、HypothesisSet、EvidenceGraph 引用、CoverageCube、BudgetLedger 和 DeliveryState。现有 `InvestigationState` 通过适配器迁移并仅作旧记录投影。
- **Rationale**: 当前会话 slots、调查 state、ReAct coverage 和多视频 child 各自保存不同事实，无法可靠停止、恢复或复用。
- **Alternatives considered**: 在现有 `InvestigationState` 继续堆字段：需要兼容多个生产写入者，难以建立单一所有权；仅把全部状态塞入提示词：不可查询、不可版本化、不可恢复。

## R4. 事实轨迹与状态的关系

- **Decision**: 041 `TraceEvent` 是追加式执行事实源；043 `WorkingSet` 是由事件与工具产物形成的可恢复投影。每个状态 revision 指向导致它的事件，状态可重建，事件不可覆盖。
- **Rationale**: 计划不等于执行，回答需要仅凭轨迹复现；同时每次全部重放事件成本过高，需要快照。
- **Alternatives considered**: 在 043 新建第二套 run event 表：违反宪法 XII 和注册表；只保存最新状态：无法审计改判、取消与历史成本。

**上游依赖**: 041 的 V31 与基础 writer/reader 已落地；043 T009 仍须等待 T011 迟到隔离，生产 cutover 还须等待 T012/T013 conformance，不在 043 复制其规格主题。

## R5. 证据与 Claim 修订

- **Decision**: Observation 和原始工具产物不可变；Measurement/Relation 是 typed evidence；Claim 以 append-only revision、`supersedes` 和 `as_of` 表达。机制边必须绑定实体对、时序、机制证据与替代解释。
- **Rationale**: 既能避免“全局 measurement ⇒ 因果”，也能保留改判、撤回和历史报告的真实语义。
- **Alternatives considered**: 原地更新 claim：历史不可回放；只保存模型文字与引用：无法验证观察内容和对象关系。

## R6. 覆盖的真实语义

- **Decision**: 保留六分区作为最高证据等级投影，底层以 `CoverageObservation` 记录实际 timestamps、max gap、ROI、modality、question、method、semantic status 和 measurement validity。否定门使用问题相关覆盖与对照，不使用窗口秒数 alone。
- **Rationale**: 兼容 033 与注册表，同时修复“12 帧 zoom ⇒ 101 秒全细看”的语义漏洞。
- **Alternatives considered**: 新增第七种 coverage 类型：违反术语注册；只用 fps 阈值：不同事件时长、ROI 和问题需要不同密度，仍不能证明充分。

## R7. 工具与对象级正确性

- **Decision**: 复用现有工具实现，通过统一 typed schema 修正：zoom 增加 ROI/坐标基准；detect 分离 detection/track/entity count；方向反转按 track；measure 强制实体对；track/measure 转 typed Observation 并进入综合。
- **Rationale**: 优先修正已有工具语义，而不是再增加一套“更正确”的工具。
- **Alternatives considered**: 新建一套 v2 工具并保留旧语义：会让模型面对两套相似工具并增加误用；仅改提示词：不能防止跨轨计数和错误测量。

## R8. BUILD / QUERY 与证据复用

- **Decision**: 采用统一的两阶段生命周期：需要目录时自动排队或执行可恢复 BUILD；QUERY 只补算缺失窗口/ROI/实体/模态。所有阶段按七项指纹和参数版本失效；EvidenceUnit `match` 真正短路。
- **Rationale**: 预处理必须减少重复计算并支持增量追问，不能在缺目录时静默 direct。
- **Alternatives considered**: 每次全量 BUILD：成本不可控；没有目录直接抽样：跨时和否定结论不可信；只缓存 JPEG：无法减少检测、跟踪和语义重复计算。

## R9. 正确停止

- **Decision**: 停止由确定性 `StopPolicy` 判定，模型不能自行声明完整成功。`answered` 需要必需子目标允许终态、Claim 证据政策、交付物、冲突处理和成本停止理由；复核拒绝与撤回重新打开子目标。
- **Rationale**: “模型决定何时收工”指模型提出停止建议，平台负责执行证据和交付硬门，二者不矛盾。
- **Alternatives considered**: 完全由模型停止：当前会过早收尾；固定观察次数/工具上限：上限只说明资源耗尽，不说明任务完成。

## R10. 分层复核

- **Decision**: 验证分为形式、内容、推理和独立四层。内容复核工具实际读取像素与原始工具产物；同一模型同上下文复核只算推理复核，不算独立证据。
- **Rationale**: 引用存在不等于描述为真，模型自评不等于独立验证。
- **Alternatives considered**: 所有 Claim 都做人工复核：成本不可接受；继续 text-only verifier：无法发现窗口幻觉。

## R11. 多来源联合调查

- **Decision**: 父 InvestigationSession 维护全局 QuestionGraph/HypothesisSet；`investigate_source` 是复合工具，调用同一 ReAct 实现处理子会话。父循环根据新证据选择下一来源/窗口/模态，子证据回写父 WorkingSet。
- **Rationale**: 保留局部隔离和并行能力，同时让后续选择受全局假设驱动。
- **Alternatives considered**: 纯 for-each + merge：不能联合调查；父级直接操作所有帧而无子会话：预算、权限和覆盖难隔离。

## R12. 音频生产化

- **Decision**: 复用可插拔 ASR adapter/stage，将真实后端加入生产 stage/tool registry，保存词/段时间戳和覆盖；说话人分离作为可选 Provider，不可用时 speaker 保持 unknown。
- **Rationale**: 代码骨架已有，缺的是配置、生产暴露、音视关联和真实验收。
- **Alternatives considered**: 把 ASR 文本直接交给 VLM 猜说话人：无证据归因；等待完美 diarization 再接 ASR：会阻塞大量只需文本与时间戳的任务。

## R13. 独立评测与简单基线

- **Decision**: 先交 B0 评测器信任门，再冻结 80 个独立任务与七类简单/消融基线。严格成功要求答案正确且证据/路径有效；所有启动案例保留分母；同模型同预算做配对比较和 pass^k。
- **Rationale**: 防止自产 witness、异常剔除、拒答刷分和最佳一次选择。
- **Alternatives considered**: 只用 042 TempCompass：它是外部时序锚点，不覆盖产品对象关系/归因/交付；继续扩 `dr_v1`：拒答比例过高且没有独立证据 GT。

## R14. 扩展边界

- **Decision**: 只保留 Knowledge Pack 与 Capability Provider 两类扩展。前者组合已有工具，后者提供真实算法部署；统一 capability id、schema、tool card 和接口投影，Provider 走签名 sidecar/沙箱子进程。
- **Rationale**: 区分“知识变化”与“实现变化”，既保持核心零改动，又不伪装声明包能创造算法。
- **Alternatives considered**: 外部包直接注入 Python 到平台进程：凭证、崩溃和供应链风险不可接受；继续维护 Pack/Recipe/Playbook/Skill 多套事实：必然漂移。

## R15. 迁移与回滚

- **Decision**: 采用 `legacy shadow → session canary → session only` 三阶段。影子期只比较，不双写权威状态；canary 按租户/会话灰度；生产只能有一个实际执行器。回滚通过代码 revert 和可逆加法迁移，不保留运行时双引擎开关。
- **Rationale**: 长期双轨会延续多账本与规格漂移，影子/灰度可提供对照证据。
- **Alternatives considered**: 一次性删除旧路径：回归风险高；永久保留旧路径开关：违反唯一执行循环目标。

## R16. 技术选型结论

- **Language/Version**: Python 3.11+。
- **Runtime/API**: 现有 openjiuwen、FastAPI、零构建 Web、CLI。
- **Storage**: 现有 SQLite/PostgreSQL 迁移与对象存储；V30 只做 043 必要增量。
- **Media/CV**: 现有 ffmpeg/ffprobe、OpenCV、检测/跟踪/几何；新开放词汇/姿态/ReID 走 Provider，不预设未验证模型。
- **Evaluation**: 新增产品评测模块，042 继续独立提供外部锚点；判分规则零模型，人工 adjudication 独立于被测输出。
- **Unknowns**: 无 NEEDS CLARIFICATION。真实模型/Provider 的具体选择通过许可与质量 bake-off 决定，不阻塞统一契约；未选定前不得宣称对应能力可用。

## R17. Phase 1 契约复核裁定

- **Decision 1（undeterminable）**: 只有任务验收判据本身要求“证明不可判定”且证据充分时，required 子问题才能以 undeterminable 进入完整回答；普通预算耗尽、能力缺失或没查到只能 partial/blocked。
- **Decision 2（覆盖优先级）**: 六分区最高等级投影只允许在同 question + ROI + modality + 当前有效记录内计算；全图成功不得覆盖局部失败。032/033 旧语义由适配器迁移，不直接改写历史记录。
- **Decision 3（Finding/Claim）**: 复用 `investigation_findings` 承载追加 Claim 修订，迁移期只允许一个权威 writer；旧 Finding 只读映射，Shadow 不双写，Session-only 后旧 writer 退役。
- **Decision 4（评测存储）**: 首版使用不可变 JSON/artifact 与 hash，不在 V30 建在线评测表，不新建评测 run store。
- **Decision 5（复核与预算）**: `not_performed` 是执行状态而非第四裁决；预算预设不含 unlimited，扩张必须由用户或已审批租户策略批准。
- **Rationale**: 这些裁定消除 data-model 初审的开放点，并与宪法 X–XII、术语注册表和诚实降级一致。
- **Alternatives considered**: 把 unknown 当成功、无限预算、第四复核态、全图覆盖压过局部失败、另建在线评测库，均因会放宽证据或治理口径被否决。

## R18. Fresh 独立运行与 longitudinal 历史 provenance

- **Decision**: `independent_run` 仅用于协议有效的 `fresh_independent`。fresh 禁止全部预存案例级派生产物，即使只是检测/向量；当前 attempt 可由原始媒体即时生成目录、测量和语义产物。通用资产必须冻结并通过案例内容审查。`longitudinal_memory` 单独评估真实历史，使用 `evaluation-history-manifest.schema.json` 记录逐项 provenance，永远不参与 fresh 认证。
- **Rationale**: “gold 独立”与“执行未读历史”是两个维度。允许未声明的旧索引会让系统以既往计算自证；一刀切禁止当前索引又会错误破坏正常调查。按产物来源与当前 attempt 划分可同时保持公平和真实能力。
- **Alternatives considered**: 只禁报告/答案但允许旧检测和向量：仍有信息泄漏与版本污染；把 longitudinal 也称 independent：混淆复用收益与新鲜推理；禁止一切通用知识：不符合真实部署且无法评估 Knowledge Pack，改为冻结审查。

## R19. 评测 API、Session 确认与 CLI 所有权

- **Decision**: `platform/evaluation_api.py` 负责 case validate、evaluation run 读取/启动和 outcome 读取；`investigations_api.py` 负责 tool invocation 确认、budget expansion、claim revision 等 Session 端点；`capabilities_api.py` 负责 Provider manifest 只读投影。`scripts/eval_investigation.py` 的 `gt lint/gt freeze/history lint` 与 API 复用同一校验器。
- **Rationale**: 契约必须有明确实现 owner，CLI 与 API 不得各自漂移；离线 GT 工作流不要求为了标注启动在线服务。
- **Alternatives considered**: 首版只写 CLI 并保留公开 API 为“将来”：会形成不可执行的死契约；在平台路由中直接复制 schema 规则：多份判据必然漂移。

## R20. 三个易遗漏的旧生产消费者

- **Decision**: T050/T051/T064 分别显式退役 ReAct 前置 `_evidence_plan_hint` 与固定提示工具序列、ReAct 接受/降级时清空 observations/evidence IDs、`scene_guard.generic_fallback→task.mode=scan`。T002/T008 将三者纳入静态基线和运行时 writer 断言。
- **Rationale**: 宽泛的“删除旧入口”不能保证清除这些符号级旁路；它们分别会制造第二 Planner、证据丢失和场景→执行器映射。
- **Alternatives considered**: 仅保留为“建议/兼容”：前置模型计划和固定序列仍影响决策权，清证据仍破坏审计，固定 fallback 仍绕过统一循环，因此不能以注释改名保留。

## R21. 门槛登记覆盖

- **Decision**: `thresholds-v1.json` 登记 SC-001–SC-022 的全部硬门/provisional 门；机制、真实素材、独立质量和安全门使用各自 scope，不把 JSON 中存在阈值误判为已达标。
- **Rationale**: 统一机器登记消除 SC-004–007、SC-012、SC-018、SC-020–022 只存在于自然语言的漂移。
- **Alternatives considered**: 把文件改名为“质量阈值子集”：会分散门槛所有权，不利于发布判定和追溯。

## R22. 真实源帧时间与规范化媒体时间

- **Decision**: V25 timebase 继续作为权威；新增 SourceFrameLocator/SourceTimingEvidence/SeekMeasurement，同时保存 raw PTS、codec time base、presentation/decode 顺序、源起始偏移和规范化媒体时间。容器 duration/fps 仅作提示；只有锚点验证的 CFR 才可按序号补间，VFR/非零或负 PTS/丢帧/seek 必须记录误差或未知。解码、模型输入和语义成功分别计数。
- **Rationale**: `t` 和 `frame_no` 无法证明帧级来源，尤其不能覆盖 VFR、B 帧和 seek。保留双轨时间可避免把原始 PTS 强行改成非负数，也避免跨来源直接比较 raw PTS。
- **Alternatives considered**: 继续使用 `frame_no/fps`：对 CFR 理想情形可近似，但无法证明一般情形；放宽 Window 允许负数以保存 raw PTS：会破坏既有媒体相对时间语义，改为 SourceFrameLocator 单独保存。

## R23. 候选边界、三帧复核与不确定区间

- **Decision**: 候选转换点与边界复核分离。以 presentation order 的实际前/中/后相邻帧复核，按需扩大候选邻域并逐步精修；每次保存候选、实际 Observation、修订、停止理由和非对称不确定区间。缺帧或复核失败不得 localized，也不得提交 inspected/measured 成功覆盖。
- **Rationale**: 固定五秒、整秒和工具窗口是调查参数，不是动作真值；±1 秒截图既不能证明转换，也不能证明持续过程。
- **Alternatives considered**: 直接输出模型给的整秒：实现简单但假精确；只保存两个标量 uncertainty：无法表达非对称区间和复核证据，旧标量仅作 legacy 投影。

## R24. 动作、结束与结果正交

- **Decision**: 扩展既有 InstanceLedger，不新建第二 Action 实体或执行器。动作生命周期为 `candidate/ongoing/completed/interrupted/undeterminable`；`activity_observed/outcome_observed` 使用 true/false/null，false 需要有效反证，null 才是未观察；另记 `outcome_status/end_visibility` 和前态/过程/后态/反证。动作 completed/interrupted 与 Claim confirmed/suspected/unreviewed、Coverage 和 QuestionNode 状态完全正交。
- **Rationale**: 看到动作结束不等于结果成功，结果未知也不否定可见的动作中断；对象出现、静态接触或术后状态均不能替代连续过程。
- **Alternatives considered**: 复用 Claim 三态表示动作生命周期：会混淆语义；要求 completed 必须 outcome_observed=true：会重新合并动作结束与结果两个问题；用 confidence 直接升级 completed：绕过证据门。

## R25. 通用时间分段、unknown 与政策置信度

- **Decision**: 新增 TemporalSegmentationResult 作为统一 typed tool 输出，回写 Observation/Measurement/InstanceLedger/EvidenceGraph/Coverage，不建第二存储或题型分支。`resolved/other/content_undeterminable/observation_unavailable` 分离；高/中/低由确定性政策根据直接连续证据、边界/归因限制、冲突和内容复核计算，unknown/unavailable 的 level=not_applicable。旧裸数值 confidence 只能标 uncalibrated producer score。
- **Rationale**: “其他”是分类，“无法判断”是证据消歧失败，“未获得足够观测”是执行/覆盖缺口，三者混用会制造错误确认。
- **Alternatives considered**: 由模型自报高/中/低：不可校准且会把语言确信当证据；把一切未知映射为 other：会伪造已分类结果；为每个领域增加 segmentation Provider kind/执行路径：违反统一目录与循环零增长。

## R26. 原 80 例收紧与 thresholds-v2

- **Decision**: 在任何 GT 标注和 held-out 成绩产生前，以 `thresholds-v2` 收紧原 80 例组成：多段 temporal_state 和动作/结果 adversarial 各有明确 dev/test 配额，新增 `dense_full_clip` 第七基线。保留 thresholds-v1 原文与 hash，v1/v2 数据、配置、成本和成绩不得混报；`test_general_30` 只是分层名称，必须连同 dataset/protocol/threshold 版本解释。
- **Rationale**: 不增加平行演示集，能让正式三类认证覆盖多段动作，同时保留简单方法获胜的可能。新密帧基线冻结选帧/分批，标准 ≤45、叙事 ≤90，完整范围不等于全部源帧输入。
- **Alternatives considered**: 另建 non-certifying segmentation 集：不会污染 v1，但无法修复主认证对多段动作覆盖不足；原地修改 v1 而不留版本：会把认证语义变化伪装成无变化；只比较统一 Agent 与弱均匀抽帧：会系统性高估 Agent 价值。

## R27. 协议有效臂、54 例双标与 source_group 统计

- **Decision**: v2 注册八臂不等于 fresh 八臂。fresh 有效集合为 unified + single_frame + uniform_frames + fixed_window_pipeline + dense_full_clip + no_index + no_verifier；no_memory 仅 longitudinal，real Provider 另组且不进入受控 max。成本同时报 fresh 有效运行量和加入 no_memory 的注册上限。原 50 例双标不变，额外 4 个 dev 多段也双标，总计 54；五类反例至少 10 个且每类 dev/test 各 ≥1。split 与 bootstrap 都使用 source_group_id。
- **Rationale**: 防止用无效 fresh no-memory 对照、弱基线或拆散同片动作段证明 Agent 优势，也防止多段 dev 只有单标却宣称全部多段双标。
- **Alternatives considered**: 强制八臂全部 fresh：与 no_memory 定义冲突；把 real Provider 放入 max：模型/预算不等价，不能证明架构 uplift；只规定反例总数：不能保证五类都进入 held-out test。

## R28. Trace 可表示性、空游标与支出批准

- **Decision**: ToolInvocation 将标准 `TraceRef(last_event_id,last_seq)` 与 `invocation_event_refs(planned,started,finished)` 分离。Session 空游标允许 `last_seq=0`，但 invocation 必须已有首个 planned，故 `last_seq>=1`。executing 可有零成本 entry，终态至少一条；late_rejected 允许当前计划 rejected/superseded，开始批准由 041 因果链证明。
- **Decision**: 组合根不得把嵌套 `db.tx()` 当作共享事务。实现必须在“041 共享游标无提交接口 + 同事务 WorkingSet CAS”与“Trace-first + CAS 失败重放对账”之间显式选择并做故障注入；planned pending confirmation 不能通过 revised 隐式批准。
- **Decision**: spend 使用版本化阈值、金额/币种、余额和配置 hash 批准；任一未知均需确认并阻断未批准非必要支出。评测 API 同样要求 `cost_estimate/cost_approval_ref`。严格成功额外要求 `reasoning_valid=true`，不能由语义碰巧正确绕过推理门。
- **Rationale**: 这些约束消除了执行中被逼迫假成本、迟到审计篡改计划状态、两种游标无法互转、未批准全量评测和推理越界仍成功五类系统性风险。
- **Alternatives considered**: executing 强制已有成本、late 强制 approved、复用两种 TraceRef、只靠 write 确认、strict success 不查推理，均会直接制造错误事实或绕过发布门。


