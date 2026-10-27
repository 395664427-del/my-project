# SDD Design & Consistency Checklist: 视频深度推理（012）

**Purpose**: Validate the 2026-10-24 system-reasoning SDD package and cross-document consistency; this is not a production effectiveness checklist.
**Feature**: [spec.md](../spec.md) · [plan.md](../plan.md) · [tasks.md](../tasks.md)

## A. Spec Kit 产物与需求一致性

- [x] `spec.md` 包含 US1–US10、独立测试、验收场景、FR-001–FR-098、SC-001–SC-050、边界与假设。
- [x] `research.md` 记录 D1–D40 的 Decision/Rationale/Alternatives、修订索引与已列来源；新增开放规则与产物决策不冒充论文效果证据，当前代码缺陷只称确定性桩复现。
- [x] `plan.md` 包含 Technical Context、开放系统推理 Mermaid 目标架构、项目结构、测试策略、交付阶段和 I–IX Constitution Check。
- [x] `data-model.md`、`contracts/`、`quickstart.md`、`tasks.md` 均已存在并与 012 同目录。
- [x] 用户故事编号与优先级没有混用；US1/US2/US7/US9 同为 P1，US9 是开放推理内核而非固定题型，US10 是标注／报告／反馈与受控改进闭环。
- [x] 规格、计划、研究和任务使用同一证据 rubric：T3 计数、T4 状态、T7 跨视频；T1–T8 只作评测标签，允许 `untyped` 和多标签。
- [x] 道路自定义规则与铁路边界／行为案例进入 US9/US10 共用闭环，没有新增 US11、场景专用控制器或 T207。
- [x] 没有 `[NEEDS CLARIFICATION]`、以内部 A/P/L 档位拒绝用户，或以“暂停”替代确认／取消状态的设计。

## B. 架构与数据契约一致性

- [x] V13 的段／摘要／负记忆资产保留；V14 只新增 `agent_run_events`，不引入 V15、Redis/NATS/pgvector。
- [x] 三轴枚举在 spec、data-model、run/trace schema 与 API 中一致。
- [x] CandidateWindow 在 spec、research、data-model、trace schema 与任务中均保留 anchor/source/score/reason/window/dedup。
- [x] Observation 区分可引用帧与独立 corroboration group；同次模型调用不得冒充多组独立证据。
- [x] TimeAssertion 含点值或区间、粒度、误差、绑定方法和证据；模型估计不能直接充当绑定时间。
- [x] Coverage v2 分离 evidence_status 与 negation_eligible/reason，并记录真实帧统计而非固定配置 fps。
- [x] ModelCallRecord 覆盖视觉、解释、意图、重试与在途取消，并关联 TaskNode 与 RoutingDecision；汇总金额由明细求和，未知为 null 而非 0。
- [x] RunEvent 以 `(run_id, seq)` 唯一、追加式、数据库可恢复；SSE/after_seq 不驱动业务重放，artifact/report/feedback 等运行级事件不伪造 round。
- [x] Citation 只含 video/time/相对授权地址，不含本地路径或永久绕权 URL。
- [x] v1 trace/coverage schema 未修改；新增 run/event/trace-v2/coverage-v2/reasoning-plan/evidence-artifact/reasoning-report 七份契约。
- [x] trace v2 仅对实际取证子循环记录 locate/observe/link/assess 四段；单步检索、确定性计算或既有证据充分的任务允许 `rounds=[]`，非循环新 Observation 以 task_id 保存在 trace 顶层。
- [x] ReasoningPlan 同时包含 TaskContract、AnalysisRule、requested_artifacts、typed TaskGraph、CapabilityDescriptor、RoutingDecision、HypothesisSet 与 AnswerSnapshot；首版无修订原因／diff，后续版本必须保留二者。
- [x] TaskGraph 由确定性 Policy 校验依赖、权限、能力前提、typed input/output、预算与终止；any-horizon 允许单步完成，模型只提议动作，只有 accepted 规则可执行。
- [x] 严格 `gt / 3`、真实轨迹／帧时间／ROI 几何、计数口径与采样不确定边界一致；模型不得静默改写操作符、阈值或用描述代替测量。
- [x] EvidenceArtifact 由来源运行 annotate 节点派生，保留原帧、来源回答、Observation/Citation、轨迹／测量、归一化 overlay 和版本链；产物不构成独立证据组。
- [x] 报告 statement 的 artifact_ids 与 Claim/Citation 同源；元数据与内容均校验 tenant/user、run/video/版本归属，来源删除后内容不可访问，旧版本只读。
- [x] plan/corrections API 使用当前／历史只读快照、expected_plan_version 与 Idempotency-Key；活跃 run 原地修订，终态 run 创建关联新 run，不改写历史。
- [x] 前端四联动展示对话、任务图、视频时间轴和证据矩阵，并提供标注／原帧对照；interim/final 与验证状态分离，不以原始 CoT、完整 prompt 或伪造进度代替事实状态。

## C. 宪法 I–IX

- [x] I 证据链：锚点、真实帧、测量、模型调用、Claim/Citation、EvidenceArtifact 与 Answer Gate 形成校验链，派生产物不增加独立证据。
- [x] II 免费信号：L0/索引先于模型，覆盖缺口可见，模型只细看候选。
- [x] III 通用模型：不训练或新增专有视频模型；确定性控制与测量外置，大小模型按 TaskNode 动态协同。
- [x] IV 双语：新增状态、进度、错误、覆盖、规则、overlay、计划修订与 UI 均有 zh/en 任务和审计门。
- [x] V 诚实降级：三轴、否定资格、测量缺口、故障／取消／能力缺口可见；降级链与宪法一致。
- [x] VI 对照回归：基础证据门先于总分；端到端／oracle、检索／融合归因、校准、步骤、始终快／强、同预算基线、消融和 Pareto 均在真实发布门。
- [x] VII 场景包：核心只保留通用机制，交通／铁路领域 rubric／规则模板／词汇／ROI 和白名单能力归 pack，未验证领域只能探索性分析。
- [x] VIII 凭证：事件／plan／trace／账本／产物不存密钥、完整 prompt、本地路径或永久签名地址；引用不暴露本地敏感路径。
- [x] IX 不阶段拒任务：统一入口、具体 capability gap 与替代路径，用户无需选择内部档位，用户规则不能绕过安全与证据门。

## D. 任务质量与覆盖

- [x] 初版 T001–T114 保留为历史记录，并注明 `[X]` 不代表生产验收。
- [x] T097/T101/T102/T106 已按实际证据撤回为未完成。
- [x] T115–T206 按 P0 证据地基、US1/US2、US9 开放内核与规则、US7 四联动、其他能力、核心真实门、US10 与整体发布组织；每个故事先测试后实现。
- [x] US1–US10 均有独立任务组和验收出口；T167 只表示 SDD 设计冻结，不代表开放内核已实现，T206 只形成最终判定而非自动通过。
- [x] 新任务均含精确路径；共享 controller/compose/API/migrations/execution/run_record/workbench 的任务要求串行。
- [x] Requirement Coverage 覆盖全部 FR/SC，并明确任务完成不等于 SC 达成。
- [x] 核心真实网关、长视频、对照、校准、时效、成本、安全与回归集中在 T190–T196；道路／铁路开放场景、产物、报告、发布演练与目标用户证据集中在 T197–T206。

## E. 自动检查（只在实际运行后勾选）

- [x] 所有 JSON schema 可解析，且七份新 schema 通过 Draft 2020-12 `check_schema`。
- [x] 新 schema 的有效／无效样例按预期通过／拒绝，特别是 DAG、规则 scope／状态、版本链、路由关联、金额未知、覆盖采样、时间点／区间、产物几何与报告同源引用。
- [x] 应用层探针覆盖严格 `gt / 3` 的 2.9／3.0／3.1、accepted 规则、artifact 原帧／Observation／Citation／Claim／版本／URL／权限及 report artifact_ids 同源。
- [x] 任务 ID 连续 T001–T206、无重复，US1–US10 均有任务，任务含路径，T168–T206 未被设计审计虚假勾选。
- [x] FR-001–FR-098 与 SC-001–SC-050 无编号缺口，且任务覆盖矩阵包含全部编号。
- [x] spec/plan/research/data-model/contracts/quickstart/tasks 无相互矛盾的降级链、状态枚举、固定题型／场景路由、四步执行要求或产物独立证据语义。
- [x] 既有 v1 schema 与所选现有契约测试未被本轮设计改动破坏。
- [x] 全部设计文档无 `[NEEDS CLARIFICATION]`，并明确“设计完成不等于真实有效”。

## 检查结果

- 2026-10-24 执行 `.venv/bin/python var/tmp/validate_012_sdd.py`：通过；解析 13 份 JSON Schema，7 份新契约通过 Draft 2020-12 校验；规则、阈值、版本链、几何、授权地址、产物与报告同源探针通过；核对 T001–T206、US1–US10、FR-001–FR-098、SC-001–SC-050。
- 2026-10-24 执行 `validation.md` 第 5 节所列定向回归：选定 46 项全部通过；执行 `ruff check src tests`：`All checks passed!`。
- 以上均为本轮实际结果，不沿用旧版 4／5／6 份新 Schema、T001–T196、US1–US9、FR86／SC41 或旧 passed 数。

以上检查即使全部通过，也只证明设计包一致性、新契约样例和既有定向回归，不证明生产能力。真实网关准确率、真实长视频、开放场景、校准、时效、路由收益、报告质量与成本仍需 T190–T206 验证；SC-030–SC-050 在真实证据产生前保持“未验证”。
