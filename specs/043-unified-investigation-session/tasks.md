---

description: "Tasks for 043 unified investigation session"
---

# Tasks: 统一调查会话（可信单循环视频深度推理）

**Input**: Design documents from `specs/043-unified-investigation-session/`

**Prerequisites**: [spec.md](./spec.md)、[plan.md](./plan.md)、[research.md](./research.md)、[migration-map.md](./migration-map.md)、[data-model.md](./data-model.md)、[contracts/](./contracts/)、[quickstart.md](./quickstart.md)

**Status**: 共 **187** 项任务，当前 **156 项完成、31 项未完成**（逐项以本文 `[X]` 为准；**本行计数必须由脚本生成，不得手写**，见 T176）。T005 因缺当前工作树同指纹 REAL_RUN 保持 BLOCKED 且未勾选；T005 关闭前仅允许 offline-only 实现与机制测试，禁止 canary/cutover。B0 v1 24/24 与 v2 32/32 已实际运行通过，80 例独立 GT 与 54 例双标仍未采集。032/033 的旧 `[X]` 只表示资产可复用，不由本清单继承；凡审计发现生产语义未达标的资产均为 `migrate-revalidate`。

> **2026-11-17 `/speckit-analyze` 追加 T170–T187（生产接线、可完成性与门禁对齐）**：审计确认 043 的 91 FR / 27 SC
> **名义覆盖率 100%，但"任务勾选"与"需求被满足"之间存在系统性断层**——已写好的库普遍没有生产调用者，
> 且默认聊天路径在结构上无法 `answered`。T170–T176 专门关闭这个断层（当初使总任务数 169 → 176，随后追加门禁与契约修复项 T177–T187；**唯一权威总数以本文件上方 `**Status**:` 状态行及 `scripts/check_session_status.py` 为准**），**是 T064/T158/T162 的前置**，不得因旧开放列表未涵盖而跳过。

**Tests**: 规格要求契约、反例、属性、集成和真实 Gate。每个实现任务先附能失败的反例测试；真实模型/媒体验收不得以 fixture 代替。

## Format

- `[P]`：不同文件、无未完成依赖，可并行。
- `[US#]`：对应 spec.md 的 User Story；Setup、Foundational、Polish 不带故事标签。
- 所有任务只写目标文件，不授权 `git add -A`，不授权读取/打印任何凭证。

---

## Phase 1: Setup（权威、基线与上游依赖）

**Purpose**: 在改代码前冻结编号、旧资产处置、执行/成本基线、评测协议和 Trace 上游边界。

- [X] T001 评审并补齐 032/033 资产与 T129/T131/T132/T138/T142 吸收矩阵，T126 标记退役，登记 V25–V30 与术语于 `specs/043-unified-investigation-session/migration-map.md`、`specs/_registry/README.md`（FR-024, FR-081，SC-021）
- [X] T002 [P] 盘点当前执行器、计划器、状态 writer、成本 writer 与生产调用图，生成 `specs/043-unified-investigation-session/contracts/legacy-execution-baseline.json`，逐项标 retain/migrate-revalidate/retire；必须单列 `scene_guard.generic_fallback→task.mode=scan`、`agent_runtime._evidence_plan_hint/_plan_block` 前置 Planner、`core` ReAct 接受/降级路径清空 observations/evidence IDs 三个消费者（FR-013, FR-014, FR-019, FR-020, FR-021, FR-022，SC-004, SC-021）
- [X] T003 完成上游 041 最小独立 SDD 与 TraceEvent/writer 契约，明确复用或迁移现有 run events，禁止 043 第二账本，产物在 `specs/041-run-trace-single-source/{spec.md,plan.md,tasks.md,contracts/trace-event.schema.json}`（FR-020, FR-021，宪法 XII）
- [X] T004 [P] 在查看 held-out 结果前冻结 B0 24/24、fresh_independent/longitudinal_memory、n=5、pass@1/pass@3/pass^3、源视频聚类 bootstrap 与全部 SC-001–SC-022 的 hard/provisional 机器门于 `specs/043-unified-investigation-session/eval/thresholds-v1.json`、`specs/043-unified-investigation-session/eval/README.md`（FR-003, FR-004, FR-005, FR-010, FR-011, FR-012, FR-062，SC-001–SC-022）
- [ ] T005 [P] 冻结交通与现有专用能力的用户结果、工具事件、证据、覆盖、交付物和成本 parity 基线于 `specs/043-unified-investigation-session/contracts/parity-baseline.json`、`specs/043-unified-investigation-session/validation.md`（FR-019，SC-021）
- [X] T006 [P] 建立 `src/panoptes/agent/session/`、`src/panoptes/eval/investigation/`、`tests/unit/session/` 与对应 contract/integration/falsification 目录和最小包说明，不新增执行器或 run store（FR-013, FR-017）
- [X] T007 [P] 依据 `specs/043-unified-investigation-session/data-model.md` 评审 V30 只增可逆迁移、旧数据只读投影与租户索引，核对 `src/panoptes/platform/migrations.py` 不占用 041/其他版本（FR-034, FR-055, FR-061, FR-083）
- [X] T008 建立循环/计划生成/执行路由/状态与成本 writer 的结构指纹和禁止模式基线于 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`、`scripts/check_session_architecture.py`；禁止模式覆盖 `generic_fallback→scan`、ReAct 前置 `_evidence_plan_hint`、固定提示工具序列、接受回答清证据、静态空参数与第二权威 writer，并区分 legacy-no-growth 与 session-only-zero（FR-014, FR-017, FR-019, FR-020, FR-021, FR-022, FR-024，SC-004）

**Checkpoint**: G0 的文档与可执行契约已建立，但 Setup 在 T005 关闭前仍为 **BLOCKED**。其后只允许 **offline-only** 的 Foundation、评测器和机制反例先行；不得 canary/cutover、不得宣称 SC-021 parity 或生产统一通过。041 未具备可执行契约时，后续统一轨迹任务标 blocked，不得绕道另建账本。

---

## Phase 2: Foundational（统一状态、证据、执行与停止地基）

**Purpose**: 所有故事共享的最小领域、存储、运行时和硬门；本阶段仍不对用户宣称统一完成。

- [X] T009 按 041 契约实现唯一追加式 Trace writer/reader adapter，区分 planned/rejected/executed/observed/revised/finished，复用并改造 `src/panoptes/agent/run_events.py`，将 `src/panoptes/agent/run_record.py`、`src/panoptes/agent/harness/runlog.py` 收敛为 writer/reader adapter 与只读投影，配 `tests/contract/test_session_trace.py`；不得新建不存在的 `harness/trace.py` 旁路。硬依赖为 **041 T004/T005/T011 已完成**；生产 cutover 还须等待 041 T012/T013 conformance。显式实现空 Trace `last_seq=0` bootstrap、首个 planned 后初始快照，以及共享事务游标或 Trace-first/CAS 失败重放对账之一，禁止声称嵌套 `db.tx()` 天然原子（FR-020, FR-021, FR-023）
- [X] T010 [P] 实现 TaskContract、QuestionGraph、子目标状态与验收判据模型于 `src/panoptes/agent/session/contracts.py`，拒绝空目标图和非法终态，配 `tests/unit/session/test_contracts.py`（FR-013, FR-015, FR-025, FR-026）
- [X] T011 [P] 实现 WorkingSet、EntityGraph、HypothesisSet、EvidenceGraph 引用、DeliveryState 与 revision 模型于 `src/panoptes/agent/session/state.py`，配 `tests/unit/session/test_working_set.py`（FR-031, FR-032, FR-034, FR-055）
- [X] T012 实现 V30 session/state revision/evidence relation/coverage/delivery 加法迁移与回滚测试于 `src/panoptes/platform/migrations.py`、`tests/contract/test_session_v30_migration.py`，Trace 表归 041（FR-034, FR-055, FR-061, FR-083）
- [X] T013 实现带 `tenant_id + user_id` 的 Session/WorkingSet 仓储、revision 乐观并发和同形 404 于 `src/panoptes/agent/session/store.py`、`tests/contract/test_session_store_isolation.py`（FR-013, FR-023, FR-083）
- [X] T014 [P] 实现 typed Observation/Measurement/Relation/Claim/Citation 与 Claim 类型证据政策于 `src/panoptes/evidence/graph.py`，配 `tests/unit/session/test_evidence_graph.py`（FR-033, FR-034, FR-035, FR-036, FR-049, FR-050）
- [X] T015 [P] 实现 CoverageObservation/CoverageCube、实际 timestamps/max_gap/ROI/modality/question/semantic_status/validity 与六分区投影于 `src/panoptes/evidence/coverage.py`，配 `tests/property/test_coverage_cube.py`（FR-037, FR-038, FR-039, FR-040）
- [X] T016 [P] 实现统一 BudgetLedger 和直接/间接 VLM、工具、CPU、墙钟、解码、存储成本 wrapper 于 `src/panoptes/agent/session/budget.py`，配 `tests/unit/session/test_budget_ledger.py`（FR-011, FR-022，SC-019）
- [X] T017 [P] 实现逐工具 args/why/expected_gain/permission/cost/coverage schema 与实际执行 wrapper 于 `src/panoptes/agent/session/invocation.py`，校验 `contracts/tool-invocation.schema.json`；区分 executing 可有零成本 entry 与终态至少一条（unknown 也入账），late_rejected 允许当前计划 rejected/superseded，标准 TraceRef 与 invocation_event_refs 分离；spend 按冻结阈值、价格/币种/余额与配置 hash 批准，unknown 严格阻断非必要支出；覆盖 planned pending→批准→executed 的可执行确认协议（FR-016, FR-017, FR-021, FR-022, FR-084）
- [X] T018 实现 openjiuwen ReAct 的 Session runtime adapter 与工具观察 hook，确保没有第二模型规划核，位于 `src/panoptes/agent/session/runtime.py`、`tests/integration/test_session_runtime_adapter.py`（FR-014, FR-017, FR-018）
- [X] T019 [P] 实现确定性 StopPolicy、allowed terminal states、partial/unknown/blocked 与 no-progress 处理于 `src/panoptes/agent/session/stop.py`，配开放子目标/空计划/预算/交付反例（FR-027, FR-028, FR-029, FR-030, FR-032，SC-005）
- [X] T020 实现 InvestigationSession create/turn/cancel/resume/rebuild 服务于 `src/panoptes/agent/session/service.py`，保证迟到响应 fencing 和幂等（FR-013, FR-020, FR-023）
- [X] T021 [P] 实现旧 InvestigationState/ReAct coverage/会话 slots 到 WorkingSet 的单向迁移与只读投影于 `src/panoptes/agent/session/migrate.py`，配 `tests/unit/session/test_legacy_migration.py`（FR-019, FR-055）
- [X] T022 [P] 实现复合技能内部步骤、成本、证据嵌套回写协议于 `src/panoptes/agent/session/compound.py`，不在内部另选 Agent（FR-018, FR-020, FR-021, FR-022）
- [X] T023 [P] 增加 Session 错误、停止原因、交付状态、Provider 状态和 capability gap 的 zh/en 文案及安全错误形状于 `src/panoptes/i18n/strings.py`、`src/panoptes/agent/session/errors.py`（FR-082, FR-083, FR-084）
- [X] T024 运行 foundational 全量契约与架构反例，证明五类请求可进入同一 facade、planned 不算 executed、12 帧不等于细看、直接 VLM 入账，记录于 `tests/integration/test_session_foundation.py`、`specs/043-unified-investigation-session/validation.md`（FR-014, FR-016, FR-020, FR-021, FR-022, FR-037, FR-038，SC-004, SC-005, SC-006, SC-019）

**Checkpoint**: Foundation ready；任何用户故事都不能绕过 Session、WorkingSet、BudgetLedger、StopPolicy 或 041 Trace。

---

## Phase 3: User Story 1 - 独立尺子证明是否答对 (Priority: P1) 🎯 评测 MVP

**Goal**: 交付可信评测器、独立任务集和七类注册简单/消融基线；fresh/longitudinal 使用各自有效臂。

**Independent Test**: 不启用统一 Agent，仅运行作弊臂与简单基线，也能得到完整、不可放水的评测报告。

- [X] T025 [P] [US1] 实现 EvaluationCase/EvaluationOutcome/ExecutionProtocol/HistoryManifest/prediction/run/metrics schema 与 fresh、longitudinal、泄漏正反 fixture 于 `src/panoptes/eval/investigation/schema.py`、`specs/043-unified-investigation-session/contracts/evaluation-case.schema.json`、`specs/043-unified-investigation-session/contracts/evaluation-outcome.schema.json`、`specs/043-unified-investigation-session/contracts/evaluation-history-manifest.schema.json`（FR-001, FR-002, FR-004, FR-005, FR-006, FR-007, FR-008, FR-062）
- [X] T026 [P] [US1] 实现完整正确、部分正确、合理/错误拒答、错误答案、错误确认、证据/推理交叉与严格成功判分于 `src/panoptes/eval/investigation/score.py`，配 `tests/unit/test_eval_session_score.py`；strict_success 必须同时要求 `reasoning_valid=true`，补 `semantic_correct=true + reasoning_valid=false + strict_success=true` 的 schema/判分/认证分母反例（FR-006, FR-008）
- [X] T027 [P] [US1] 实现 planned=recorded 分母守恒、missing/duplicate/timeout/crash/cancel 保留、BLOCKED≠0、未定义比率=null 于 `src/panoptes/eval/investigation/outcomes.py`（FR-007，SC-001）
- [X] T028 [P] [US1] 实现 gold 来源、dev/test 内容 hash、task/report/witness 注入、fresh 预存案例级派生产物禁入、当前 attempt provenance、longitudinal history manifest 与近重复泄漏守门于 `src/panoptes/eval/investigation/independence.py`（FR-003, FR-004, FR-005, FR-062）
- [X] T029 [P] [US1] 实现 citation 的媒体 hash、租户、时间、帧存在与权限解析于 `src/panoptes/eval/investigation/citations.py`，跨租户/错帧/失败覆盖均拒绝（FR-008, FR-009）
- [X] T030 [P] [US1] 实现独立内容支持复核输入/裁决/未复核阻塞接口于 `src/panoptes/eval/investigation/review.py`，同模型口头复核不得独立完成内容支持（FR-006, FR-008, FR-012）
- [X] T031 [P] [US1] 创建 `b0-mutations-v1` 登记的全部 **24 个** B0 mutation fixtures 与逐例预期 scorecard 于 `specs/043-unified-investigation-session/eval/mutations/`、`tests/fixtures/investigation_session/`，覆盖 spec FR-009 全类及答案型历史/预存索引泄漏；后续注册项只增不减且全部通过（FR-004, FR-009，SC-001）
- [X] T032 [US1] 实现 B0 runner、fail-closed 报告与 CI 门于 `src/panoptes/eval/investigation/mutations.py`、`scripts/eval_investigation.py`，任何作弊臂通过即非零（FR-009, FR-012，SC-001）
- [X] T033 [P] [US1] 实现逐题 pass@1/pass@3/pass^3/pass^5 与宏平均、k>n 报错、失败非成功于 `src/panoptes/eval/investigation/metrics.py`，配精确数学测试（FR-010，SC-003）
- [X] T034 [P] [US1] 实现按 source_group_id 聚类 paired bootstrap、risk–coverage 与样本量/区间报告；每个 replicate 重新执行分段匹配、F1/IoU/边界 p95，支持 selective risk 于 `src/panoptes/eval/investigation/statistics.py`，不得把 attempts 当独立样本（FR-010, FR-011，SC-003, SC-008）
- [X] T035 [P] [US1] 实现运行指纹、逐 attempt JSONL、离线 replay 零差异与真实成本缺失=unknown 于 `src/panoptes/eval/investigation/run.py`（FR-011, FR-012，SC-003, SC-019）
- [X] T036 [P] [US1] 实现单帧、均匀抽帧、固定窗口/固定流程、完整范围固定密帧 once/fixed-batch、无记忆、无索引、无复核七基线配置与工具/预算守卫；dense_full_clip 先做零模型 L0 全时覆盖并记 CPU，再保存逐调用源帧/PTS/每 call window 重算 max_gap/载荷和批间连续性和 decoded/model-input/semantic-success 计数，标准≤45/叙事≤90；fresh 各臂无预存案例级历史且 no_memory 不得作为 fresh 有效臂，longitudinal memory/no-memory 单独配对，no-index 同时禁用预存与当前目录于 `src/panoptes/eval/investigation/baselines.py`、`specs/043-unified-investigation-session/contracts/evaluation-input-manifest.schema.json`（FR-004, FR-005, FR-062, FR-091，SC-027）
- [X] T037 [P] [US1] 实现协议有效臂注册、no_memory 仅 longitudinal、dense 实际输入清单、记忆臂真实 history manifest 非空、无记忆臂跨轮清空、无索引臂预存/当前目录均未读、无复核臂保留形式与推理门及 fresh/longitudinal 不混算的集成断言；真实 Provider 另组且不进入受控 max 于 `tests/integration/test_eval_baseline_guards.py`（FR-004, FR-005, FR-062）
- [X] T038 [P] [US1] 完成 `043-annotation-protocol@2`、匿名实体、多段 gold、实测 PTS manifest、五类动作/结果反例、54 例双标与 adjudication 实例映射协议于 `specs/043-unified-investigation-session/eval/annotation-protocol.md`、`eval/manifest.schema.json`（FR-001, FR-002, FR-085, FR-090）
- [X] T169 [US1] 在 GT 采集/冻结前建立 `thresholds-v2.json` 实现、v2 dataset/protocol/profile 隔离、B0 v2 32/32（保留 v1 24 并新增 M25–M32）、一对一多段匹配与 label macro-F1/matched+coverage-adjusted IoU/boundary MAE-p95/活动结果分面/selective-risk 于 `src/panoptes/eval/investigation/{metrics,segment_matching,mutations}.py`、`specs/043-unified-investigation-session/eval/mutations-v2/`；v1/v2 成本与成绩不得混报，real Provider 另组，T039–T044 依赖本任务（FR-005, FR-009, FR-090, FR-091，SC-001, SC-003, SC-026, SC-027）
- [ ] T039 [P] [US1] 先登记 source_group_id 并预分配 dev/test，再采集并独立初标 20 个时间定位/状态变化任务于 `specs/043-unified-investigation-session/eval/annotations/state-change.jsonl`，含媒体 hash、独立 PTS manifest 与逐案时间容差；至少 8 例含 ≥2 转换/≥3 段且 dev/test 各 ≥4，逐段 lifecycle/outcome/end_visibility/边界区间/证据齐全，额外 4 个 dev 多段纳入双标（FR-001, FR-002, FR-085, FR-090，SC-026）
- [ ] T040 [P] [US1] 先登记 source_group_id 并预分配 dev/test，再采集并独立初标 20 个对象关系/持有或交接任务于 `specs/043-unified-investigation-session/eval/annotations/relations.jsonl`，含前后状态与交接窗口（FR-001, FR-002）
- [ ] T041 [P] [US1] 先登记 source_group_id 并预分配 dev/test，再采集并独立初标 20 个重复动作及行为者归因任务于 `specs/043-unified-investigation-session/eval/annotations/repeated-actions.jsonl`，含逐实例清单、精确计数和行为者；v2 增加 activity/outcome 分面、前态/过程/后态与结束可见性（FR-001, FR-002, FR-087, FR-090）
- [ ] T042 [P] [US1] 先登记 source_group_id 并预分配 dev/test，再采集并独立初标 20 个假前提、硬负样本、遮挡、镜头运动与多实例任务于 `specs/043-unified-investigation-session/eval/annotations/adversarial.jsonl`；至少 10 例覆盖外观≠过程、残留≠结果、出现/接触≠动作、后态≠正在动作、尝试≠成功，五类 dev/test 各 ≥1，并配正对照与 unknown 对照（FR-001, FR-002, FR-090，SC-026）
- [X] T043 [US1] 实现 `POST /api/evaluation-cases:validate`、`POST /api/evaluation-runs`、`GET /api/evaluation-runs/{run_id}`、`GET /api/evaluation-runs/{run_id}/outcomes` 于 `src/panoptes/platform/evaluation_api.py`、`tests/contract/test_evaluation_api.py`；实现 `scripts/eval_investigation.py gt lint|gt freeze|history lint` 与 `scripts/check_investigation_eval_manifest.py dataset|dense` 共用跨文件唯一案例、group/split/hash、实际配额、双标、dense 逐调用计数校验、完整报告、fresh 12 dev×3×7=252/注册上限 288 与 fresh held-out 1400/注册上限 1600 成本预估；另列 cert fresh 1050/上限 1200、全量 fresh 2800/上限 3200 和 real Provider N×5×1 于 `src/panoptes/eval/investigation/report.py`。所有支出运行必须携带与配置 hash 匹配的 cost_estimate/cost_approval_ref，价格、币种或余额 unknown 时不得按 0 放行，未批准成本不跑全量（FR-003, FR-004, FR-005, FR-007, FR-010, FR-011, FR-012, FR-062, FR-084，SC-002, SC-003）
- [ ] T044 [US1] 使用 T043/T169 的 lint/freeze 工具对原 50 例及额外 4 个 dev 多段共 54 例双人独立标注并 adjudicate，按 source_group_id/场景冻结 v2 40 dev/40 test，校验多段与五类反例配额、previous hash 和 v1/v2 隔离于 `specs/043-unified-investigation-session/eval/manifest.yaml`，源重叠、自产 gold、未声明历史与 fresh/longitudinal 混算均为 0（FR-002, FR-003, FR-004, FR-062，SC-002）

**Checkpoint**: SC-001, SC-002 可独立验收；B0 未通过或 GT 未冻结时，Agent 质量报告保持 BLOCKED。

---

## Phase 4: User Story 2 - 同一对话持续调查直到正确结案 (Priority: P1) 🎯 产品 MVP

**Goal**: 一个 Session、一个 ReAct、动态工具、正确停止与真实交付。

**Independent Test**: 假模型驱动五类请求，验证同一执行核和状态，停止/重开/取消/恢复不依赖真实模型。

- [X] T045 [P] [US2] 先写五类请求同一 facade、不同工具序列、无 intent/shape 路由的架构与集成失败测试于 `tests/integration/test_session_single_loop.py`、`tests/unit/session/test_no_static_dispatch.py`（FR-013, FR-014, FR-015, FR-016, FR-017，SC-004）
- [X] T046 [P] [US2] 先写空计划、两个 open 子目标、缺交付、预算耗尽、复核拒绝与撤回的停止失败测试于 `tests/unit/session/test_stop_policy.py`、`tests/integration/test_session_stop_reopen.py`（FR-025, FR-026, FR-027, FR-028, FR-029, FR-030, FR-031, FR-032，SC-005, SC-017）
- [X] T047 [US2] 将 NLU 收敛为 TaskContract 提取器，删除其固定 ops/path 输出，位于 `src/panoptes/agent/loop/question_facts.py`、`src/panoptes/agent/session/contracts.py`（FR-015）
- [X] T048 [US2] 实现 `update_question_graph` typed 工具及依赖/验收/空图校验于 `src/panoptes/agent/session/question_tools.py`（FR-025, FR-026）
- [X] T049 [P] [US2] 实现 `update_hypotheses` typed 工具，记录支持/反证/未知/可证伪动作于 `src/panoptes/agent/session/hypothesis_tools.py`（FR-031）
- [X] T050 [US2] 让 ReAct 直接选择带完整 args/why/gain/cost 的工具，删除生产静态 `_tool(args={})` 与共用理由于 `src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/session/invocation.py`；显式移除 `src/panoptes/agent/agent_runtime.py` 的 `_evidence_plan_hint/_plan_block/plan_tools.heuristic_plan` 前置规划与系统提示中的固定 `motion_map→scan→dense/zoom` 序列，只允许当前 ReAct 在观察后形成工具计划，配调用数与无第二 Planner 反例。按 `contracts/legacy-execution-baseline.json` 逐项关闭 `agent.planning.plan_for/_recipe_for/_generic_steps` 与 `answer_with_fallback` 的符号级退役/迁移 owner 和运行时零调用断言；保留的 persist/confirm 只能是按工具确认投影，不得复活静态 Recipe/level Planner 或第二回答执行面（FR-014, FR-015, FR-016, FR-017, FR-019，SC-004）
- [X] T051 [US2] 将 `core.handle_turn` 收敛为 TaskContract/Session/响应投影 adapter，移除 shape/ops/A0–A4 执行分支于 `src/panoptes/agent/core.py`；显式删除 `route=accept/investigation_degraded` 时的 `observations=[]`、`evidence_ids=[]` 清证据行为，ReAct 实际 Observation/Measurement/Citation 必须经 Session adapter 保留，配成功与降级两条 writer 断言（FR-013, FR-014, FR-019, FR-020, FR-021, FR-033, FR-035，SC-004）
- [X] T052 [US2] 退役 `loop/dispatch.py` 的 intent→ops，仅保留无路径语义的预算投影或删除，更新 `scripts/check_session_architecture.py`（FR-014, FR-015, FR-019, FR-024）
- [X] T053 [US2] 将 InvestigationLoop 旧 Planner/_drive/_should_stop/_finish 转为 shadow adapter，复用其库但不允许生产执行于 `src/panoptes/agent/loop/service.py`（FR-019, FR-027, FR-028）
- [X] T054 [US2] 将旧 ReasoningController 退出生产，禁止自动负记忆与全局 measurement→triggers，保留离线回放于 `src/panoptes/agent/reasoning/controller.py`、`src/panoptes/agent/reasoning/link.py`（FR-019, FR-036, FR-056）
- [X] T055 [P] [US2] 实现 DeliveryState 的真实文件存在、类型、时间戳、归属与完整性校验于 `src/panoptes/agent/session/delivery.py`（FR-027, FR-032，SC-017）
- [X] T056 [US2] 将 StopPolicy 接入 ReAct propose-stop，完整回答/partial/unknown/blocked 分流于 `src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/session/service.py`（FR-027, FR-028）
- [X] T057 [US2] 实现复核拒绝、证据撤回和关键假设否证的子目标 reopen 与有预算重入于 `src/panoptes/agent/session/service.py`（FR-029）
- [X] T058 [P] [US2] 实现动作证据增益、重复无进展检测和换窗/换法/回退/停止建议于 `src/panoptes/agent/session/progress.py`（FR-030）
- [X] T059 [US2] 将工具内直接 VLM 与复合技能调用全部接入统一 BudgetLedger，清理局部零成本假账于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/loop/platform_tools.py`（FR-022，SC-019）
- [X] T060 [US2] 实现取消、恢复、重复提交与迟到响应 fencing 的生产接线于 `src/panoptes/agent/session/service.py`、`src/panoptes/agent/jobs/runner.py`（FR-023，SC-012）
- [X] T061 [US2] 将 P0–P6、统计、监测、superpod、电影索引包装为可分解复合工具并回写 Session 于 `src/panoptes/agent/session/compound.py`、`src/panoptes/agent/loop/platform_tools.py`（FR-018）
- [X] T062 [P] [US2] 增加 session create/list/get/working-set/turn/get-tool-invocation/cancel/resume/evidence-graph/claim-revisions/coverage/budget/deliveries API，以及 `POST .../confirmations` 对 tool_invocation 与 budget_expansion 的按工具确认和扩张端点于 `src/panoptes/platform/investigations_api.py`、`tests/contract/test_investigation_session_api.py`，完整遵循 `contracts/investigation-api.md` 的 Idempotency-Key/If-Match/双语/同形 404（FR-013, FR-020, FR-021, FR-022, FR-023, FR-027, FR-032, FR-065, FR-083, FR-084）
- [X] T063 [US2] 让默认聊天与后台作业共享 Session ID、恢复和终态回写于 `src/panoptes/platform/agent_api.py`、`src/panoptes/agent/jobs/runner.py`（FR-013, FR-020, FR-023）
- [ ] T064 [US2] 完成 shadow→canary→session-only cutover、旧生产入口清理、parity 和前端只读 Trace 投影于 `src/panoptes/agent/core.py`、`web/app/reasoning-workbench.js`、`tests/regression/test_session_cutover.py`；显式移除 `src/panoptes/agent/scene_guard.py::generic_fallback` 返回 `task.mode=scan/pack=generic` 的固定执行回退，场景检查只可形成知识/能力缺口与工具上下文，由同一 ReAct 决定后续工具，配场景到执行器映射为零的运行时断言（FR-014, FR-019, FR-021, FR-024, FR-082，SC-004, SC-021）

**Checkpoint**: SC-004, SC-005, SC-012, SC-017, SC-019, SC-021 机制门通过；未通过前不得删除旧记录或宣称生产统一完成。

---

## Phase 5: User Story 3 - 证据、覆盖与对象级工具可信 (Priority: P1)

**Goal**: 让“看了什么、测了谁、为何推理”都可核对。

**Independent Test**: 合成帧点、轨迹、测量和机制反例即可独立验证，不需要真实 VLM。

- [X] T065 [P] [US3] 将视觉/检测/跟踪/测量/OCR/语音/检索/人工输入统一适配为 typed Observation 于 `src/panoptes/evidence/adapters.py`、`src/panoptes/agent/agent_runtime.py`（FR-033）
- [X] T066 [P] [US3] 实现 EvidenceGraph 持久化、Claim append-only revision/supersedes/as_of 与历史报告 stale 标记于 `src/panoptes/evidence/store.py`（FR-034, FR-061）
- [X] T067 [US3] 让 track/measure 进入子目标修订、假设评估、最终综合与复核，移除 `interpreted=true` 过滤于 `src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/loop/service.py`（FR-035，SC-007）
- [X] T068 [P] [US3] 实现机制边主体/客体/关系/时序/机制证据/替代解释硬校验，删除全局 measurement 补边于 `src/panoptes/evidence/graph.py`、`src/panoptes/agent/reasoning/link.py`（FR-036）
- [X] T166 [P] [US3] 实现 SourceFrameLocator/SourceTimingEvidence/SeekMeasurement 与独立解码 manifest 于 `src/panoptes/media/source_frames.py`、`specs/043-unified-investigation-session/contracts/source-frame-locator.schema.json`，覆盖 CFR/VFR、非零/负 PTS、B 帧、丢帧、EOF、seek signed/absolute error；decoded/model-input/semantic-success 分列，未验证 frame_no/fps 只可 legacy/unverified，配 `tests/property/test_source_frame_pts.py`、`tests/contract/session/test_source_frame_locator.py`（FR-085，SC-023）
- [X] T167 [US3] 实现候选转换点→presentation 前/中/后相邻源帧复核→逐步精修与非对称不确定区间于 `src/panoptes/agent/session/boundaries.py`，记录候选/邻域/实际 Observation/修订/停止理由；缺帧、错源、timebase 不符或失败不得 localized/成功覆盖，配 `tests/unit/session/test_boundary_refinement.py`（FR-086，SC-023）
- [X] T069 [US3] 将 zoom/dense/scan/measure 的实际帧点、SourceFrameLocator、max_gap、ROI、模态、问题、方法和有效性写入 CoverageCube 于 `src/panoptes/evidence/coverage.py`、`src/panoptes/agent/loop/runtime.py`；legacy null source_frame 不得通过新精确边界/强否定门，依赖 T166/T167（FR-037, FR-038, FR-085, FR-086，SC-023）
- [X] T070 [US3] 实现视觉判读、解析、测量后处理失败时覆盖回滚 failed/unknown 于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/evidence/coverage.py`（FR-039，SC-006）
- [X] T071 [US3] 重写问题相关否定门，要求时间/ROI/对象/模态/证据政策和对照有效性于 `src/panoptes/evidence/coverage.py`、`src/panoptes/agent/session/stop.py`（FR-040，SC-006）
- [X] T072 [P] [US3] 为 ReAct zoom 增加 ROI/bbox/坐标基准，缺定位时返回 gap 而非中央 50% 于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/eyes.py`（FR-041，SC-007）
- [X] T073 [P] [US3] 将 detect_window 输出拆为 detection_count、unique_track_count、candidate_entity_count 与口径于 `src/panoptes/agent/agent_runtime.py`（FR-042，SC-007）
- [X] T074 [P] [US3] 将 direction_reversal 改为逐 track 计算并处理 ID 切换/镜头切换于 `src/panoptes/agent/loop/counting.py`（FR-043，SC-007）
- [X] T075 [P] [US3] 强制 measure_gap_window 接受实体/轨迹对并返回有效性，不再任意检测对取最小值于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/tools/measure.py`（FR-044，SC-007）
- [X] T076 [US3] 建立匿名实体登记、tracklet 跨窗口关联、遮挡/离画/推断恢复与断裂版本于 `src/panoptes/agent/session/entities.py`、`src/panoptes/agent/loop/timeline.py`（FR-045）
- [X] T168 [P] [US3] 实现通用 TemporalSegmentationResult、动作生命周期、activity/outcome/end_visibility、前态/过程/后态/反证、other/content unknown/observation unavailable 与政策置信度于 `src/panoptes/agent/session/{actions,segmentation}.py`、`specs/043-unified-investigation-session/contracts/temporal-segmentation.schema.json`；回写既有 EvidenceGraph/InstanceLedger/Coverage，不建第二存储或路径，配 `tests/contract/session/test_temporal_segmentation.py`（FR-087, FR-088，SC-024）
- [X] T077 [US3] 基于 T168 实现动作实例、行为者关联、判据、证据和候选/未归因分离于 `src/panoptes/agent/session/actions.py`、`src/panoptes/agent/loop/ledger.py`（FR-046）
- [X] T078 [P] [US3] 修正 COCO 闭集、框几何、通用嵌入、无关键点和未接 Provider 的工具卡/capability gap；增加 referring/open-vocab、跨帧关联、对象对交互、视野质量与 presence/contact/measurement/process/outcome claim_support 声明 于 `src/panoptes/agent/harness/specs.py`、`src/panoptes/agent/tools/registry.py`（FR-047, FR-048, FR-089，SC-025）
- [X] T079 [P] [US3] 实现按 Claim 类型的证据政策与 `not_applicable` 理由校验于 `src/panoptes/evidence/policies.py`（FR-049）
- [X] T080 [P] [US3] 实现测量/模型冲突并列、状态映射与禁止文字投票于 `src/panoptes/evidence/conflicts.py`、`src/panoptes/agent/loop/verdict_map.py`（FR-050）
- [X] T081 [P] [US3] 保证 HypothesisSet 只保留有依据的替代解释，无法形成第二种时显式未知而非编造于 `src/panoptes/agent/session/hypothesis_tools.py`（FR-031, FR-036）
- [X] T082 [P] [US3] 写 101 秒 12 帧、ROI 半覆盖、indexed-only、无效测量、VLM 失败、source_frame=null、未验证 PTS 与解码≠模型输入反例于 `tests/unit/session/test_coverage_truth.py`、`tests/property/test_coverage_cube.py`（FR-037, FR-038, FR-039, FR-040，SC-006）
- [X] T083 [P] [US3] 写无 ROI、重复检测、多轨反转、错误实体对、对象出现/接触≠动作、后态≠ongoing、动作尝试≠成功、模型自报置信度工具反例于 `tests/unit/session/test_tool_correctness.py`（FR-041, FR-042, FR-043, FR-044，SC-007）
- [X] T084 [US3] 写时间状态、多段边界精修、人—物关系、重复动作归因三类假模型集成测试，覆盖 ongoing/completed/interrupted/outcome 与 other/unknown/unavailable 于 `tests/integration/test_session_object_questions.py`，断言证据与未解决部分而非只查工具名（FR-045, FR-046，SC-007, SC-008）
- [X] T085 [P] [US3] 让 citation 能回溯源帧 PTS/presentation/timebase、边界复核、原始轨迹、测量、OCR/ASR 与模型原话于 `src/panoptes/evidence/citations.py`（FR-033, FR-034, FR-049）
- [X] T086 [US3] 将证据可访问、内容支持、轨迹合法、子目标与交付闭合接入严格评分；多段 semantic_correct 要求 IoU=0.5 一对一 required 段匹配及类别/参与者/lifecycle/outcome/边界容差，禁止额外 unsupported 段于 `src/panoptes/eval/investigation/score.py`、`tests/integration/test_eval_evidence_matrix.py`（FR-008, FR-034, FR-049，SC-003, SC-007）

**Checkpoint**: SC-006, SC-007 全绿；对象级真实任务是否达标仍由独立 GT 决定，不由这些机制测试推断。

---

## Phase 6: User Story 4 - 追问复用、预处理与恢复 (Priority: P1)

**Goal**: match 真短路、完整 WorkingSet 继承、可恢复 BUILD、审批记忆与全面撤回。

**Independent Test**: 三轮追问中注入版本变化、取消、重启与撤回，验证复用和失效精确发生。

- [X] T087 [P] [US4] 先写缺目录不 direct、match 零重算、真实索引换代、未审批负记忆和撤回全路径失败测试于 `tests/integration/test_session_reuse.py`、`tests/unit/session/test_memory_guards.py`（FR-051, FR-052, FR-053, FR-054, FR-055, FR-056, FR-057, FR-058, FR-059, FR-060, FR-061, FR-062，SC-010, SC-011）
- [X] T088 [US4] 将 catalog `ready_for` 缺目录处理改为真实 queued/building/blocked，删除 `catalog_build_out_of_scope→direct` 于 `src/panoptes/agent/loop/service.py`、`src/panoptes/catalog/ready.py`（FR-051）
- [X] T089 [US4] 实现 Session 自动异步 BUILD、阶段进度、取消、恢复与同 Session 回写于 `src/panoptes/agent/session/build.py`、`src/panoptes/agent/jobs/runner.py`（FR-051, FR-052）
- [X] T090 [P] [US4] 补齐实测 PTS/timing/seek、时基/分镜/检测/跟踪/OCR/ASR/向量/语义 stage 的质量与覆盖记录，复用 T166 SourceFrameLocator，容器 fps/duration 不作实测定位于 `src/panoptes/catalog/quality.py`、`src/panoptes/catalog/stages.py`（FR-052）
- [X] T091 [P] [US4] 将内容 hash、真实 index generation、时基、判据、模型、工具、提示词七项指纹接入所有缓存/继承于 `src/panoptes/agent/loop/fingerprint.py`、`src/panoptes/media/frame_cache.py`（FR-053）
- [X] T092 [US4] 让 EvidenceUnit lookup 传完整指纹且 match 真正跳过媒体/模型，mismatch/stale 才重取于 `src/panoptes/agent/loop/evidence_units.py`、`src/panoptes/agent/core.py`（FR-054，SC-010）
- [X] T093 [US4] 将实体时间线、实例台账、假设、Claim、覆盖、子目标、交付与预算纳入继承于 `src/panoptes/agent/loop/inherit.py`、`src/panoptes/agent/session/migrate.py`（FR-055）
- [X] T094 [P] [US4] 将所有负记忆写/读统一为 pending_review→approved→active，禁用旧控制器自动生效于 `src/panoptes/agent/loop/learning.py`、`src/panoptes/agent/reasoning/controller.py`（FR-056）
- [X] T095 [P] [US4] 将撤回过滤覆盖 summaries、negative、EvidenceUnit、检索、规划、追问和报告于 `src/panoptes/evidence/memory.py`、`src/panoptes/agent/memory_recall.py`、`src/panoptes/pipeline/p6_report.py`（FR-057）
- [X] T096 [P] [US4] 过滤零相关、越权、失配和撤回记忆，记录召回分数/理由于 `src/panoptes/evidence/memory.py`、`src/panoptes/agent/memory_recall.py`（FR-058, FR-083）
- [X] T097 [P] [US4] 实现跨块 tracklet/entity stitching、断裂、依据和前后版本于 `src/panoptes/catalog/detect_stage.py`、`src/panoptes/catalog/stitch_stage.py`（FR-059）
- [X] T098 [P] [US4] 实现按缺失窗口/ROI/实体/模态的增量补算而非全量 BUILD 于 `src/panoptes/catalog/incremental.py`、`src/panoptes/agent/session/build.py`（FR-060）
- [X] T099 [P] [US4] 持久化 Claim、Hypothesis、Memory 版本图及历史报告 stale/as_of 于 `src/panoptes/evidence/store.py`、`src/panoptes/agent/loop/claims.py`（FR-061）
- [X] T100 [US4] 扩展缓存以复用检测、跟踪、OCR、ASR、向量与语义判读而非只存 JPEG 于 `src/panoptes/catalog/artifact_cache.py`、`src/panoptes/media/frame_cache.py`（FR-052, FR-053, FR-054）
- [X] T101 [US4] 实现 WorkingSet snapshot + 041 replay 恢复、幂等副作用与迟到 fencing 于 `src/panoptes/agent/session/service.py`，完成各 10 次故障注入（FR-023, FR-055，SC-012）
- [X] T102 [US4] 实现有真实 history manifest 的三轮 longitudinal 记忆/索引开关消融与质量—成本报告于 `src/panoptes/eval/investigation/memory.py`、`scripts/eval_investigation.py`；逐项校验 origin/artifact/七项指纹/answer_like/gold 隔离/审批/撤回，fresh 认证与 longitudinal 结果分报（FR-004, FR-005, FR-062，SC-011）
- [ ] T103 [US4] 运行 20 个真实同题/追问复用与缺目录集成验收，产物写 `specs/043-unified-investigation-session/validation.md`（FR-051, FR-054, FR-062，SC-010, SC-011, SC-013）

**Checkpoint**: SC-010, SC-011, SC-012 达标；复用不得靠降低正确性，未审批记忆不得改变行为。

---

## Phase 7: User Story 5 - 实际读取证据的内容复核 (Priority: P2)

**Goal**: 形式、内容、推理、独立四层验证与可追溯改判。

**Independent Test**: 注入像素描述错误、错实体、无效测量和推理越界，验证正文拒绝与重查。

- [X] T104 [P] [US5] 实现四层 VerificationRecord、方法、版本和局限模型，并按 occurrence/process/completion/outcome/boundary/actor aspect 分验，动作 completed 不自动 Claim confirmed 于 `src/panoptes/agent/roles/verifier.py`、`specs/043-unified-investigation-session/contracts/evidence-graph.schema.json`（FR-063）
- [X] T105 [P] [US5] 为内容复核提供受权帧/片段读取工具，支持前态/过程/后态相邻源帧与 PTS 定位，保持无历史对话/CoT 于 `src/panoptes/agent/roles/pixel_review.py`（FR-064）
- [X] T106 [P] [US5] 为复核提供原始轨迹、测量、OCR、ASR 与模型原话读取于 `src/panoptes/agent/roles/artifact_review.py`（FR-064）
- [X] T107 [US5] 将 verifier judge 改为实际多模态内容调用与结构化 supported/unsupported/undecidable，分别判断动作过程、结束、结果和 resolution，而非只判 Claim 文本 于 `src/panoptes/agent/loop/verifier_judge.py`（FR-064, FR-066）
- [X] T108 [US5] 将不支持正文过滤、改判 revision 和重入调查接入 Session，而非 `_finish` 一次性过滤于 `src/panoptes/agent/session/service.py`、`src/panoptes/agent/roles/verifier.py`（FR-029, FR-065）
- [X] T109 [P] [US5] 实现独立证据分类，禁止同模型同上下文二次回答计数于 `src/panoptes/evidence/independence.py`（FR-066）
- [X] T110 [P] [US5] 建立至少 20 个像素错述、错实体、无效测量、推理越界及 M25–M32 对应的外观/残留/接触/后态/结果/unknown/confidence 对抗 fixture，并配正对照和 unknown 对照 于 `tests/falsification/test_content_verifier.py`（FR-063, FR-064, FR-065, FR-066，SC-014）
- [X] T111 [P] [US5] 将复核模型、像素、原始产物和人工成本纳入 BudgetLedger 与正文复核政策于 `src/panoptes/agent/session/budget.py`（FR-022, FR-063，SC-019）
- [X] T112 [US5] 对候选 strict-success、adversarial 非 abstain、疑似 false-confidence 执行独立内容复核并 adjudicate，按 occurrence/process/completion/outcome aspect 分验；no_verifier 只关闭 content 层 于 `src/panoptes/eval/investigation/review.py`（FR-064, FR-065，SC-014）
- [X] T113 [P] [US5] 增加复核记录查询、双语理由与租户隔离契约于 `src/panoptes/platform/investigations_api.py`、`tests/contract/test_verification_api.py`（FR-063, FR-082, FR-083）
- [X] T114 [P] [US5] 写同模型同上下文不算独立、引用可访问但内容不符仍拒绝的回归于 `tests/regression/test_verifier_independence.py`（FR-066，SC-014）
- [ ] T115 [US5] 运行真实内容复核与成本验收，区分机制/真实/未测并写 `specs/043-unified-investigation-session/validation.md`（FR-063, FR-064, FR-065, FR-066，SC-014, SC-019）

**Checkpoint**: SC-014 达标；复核拒绝必须可重入，不支持结论进入正文为 0。

---

## Phase 8: User Story 6 - 长视频、多来源与音频联合调查 (Priority: P2)

**Goal**: 真实长时 QUERY、全局假设驱动多源和生产音视证据。

**Independent Test**: 每类有独立真实素材门；合成测试只验证机制。

- [ ] T116 [P] [US6] 标注至少 10 个真实 30–60 分钟任务，含短事件、跨块目标、遮挡、硬负样本与追问于 `specs/043-unified-investigation-session/eval/long-video.yaml`（FR-074，SC-013）
- [ ] T117 [P] [US6] 运行分阶段 BUILD、取消恢复、全模态缓存与成本基准于 `scripts/bench_catalog_30m.py`、`src/panoptes/catalog/stages.py`，BUILD 与 QUERY 分报（FR-052, FR-074，SC-013）
- [ ] T118 [US6] 完成长视频 QUERY、局部补算与逐秒覆盖验收于 `src/panoptes/catalog/incremental.py`、`src/panoptes/eval/investigation/long_video.py`（FR-060, FR-074，SC-013）
- [ ] T119 [P] [US6] 在真实跨块素材上验证实体拼接/断裂与错误拼接反例于 `tests/integration/test_catalog_cross_chunk_entities.py`（FR-059, FR-074）
- [X] T120 [P] [US6] 实现父 Session 的全局 SourceJointState、QuestionGraph 与 HypothesisSet 于 `src/panoptes/agent/session/joint.py`（FR-067）
- [X] T121 [US6] 将多视频改为 `investigate_source` 复合工具，子调用复用同一 ReAct/Session 协议于 `src/panoptes/agent/multi_video.py`、`src/panoptes/agent/session/compound.py`（FR-067, FR-068）
- [X] T122 [US6] 实现 A 源新证据驱动 B 源窗口/目标/工具变化的父级选择于 `src/panoptes/agent/session/joint.py`，记录结构依赖（FR-067，SC-015）
- [X] T123 [P] [US6] 让 child claim 由证据产生 confirmed/suspected/unreviewed，而非固定 unknown，父级保留冲突于 `src/panoptes/agent/multi_video.py`（FR-068）
- [X] T124 [P] [US6] 实现内容 hash 副本非独立佐证与独立证据计数守门于 `src/panoptes/evidence/independence.py`（FR-069）
- [ ] T125 [P] [US6] 将时钟偏移、拓扑、通行时间和匿名 ReID 候选接入生产联合调查于 `src/panoptes/agent/loop/camera_topology.py`、`src/panoptes/agent/session/joint.py`（FR-069）
- [ ] T126 [P] [US6] 实现单源失败/超时/超预算的父级覆盖、原因与结论影响于 `src/panoptes/agent/session/joint.py`（FR-070）
- [ ] T127 [P] [US6] 标注至少 10 个真实非副本多机位联合任务于 `specs/043-unified-investigation-session/eval/multi-source.yaml`，含必须跨源重规划标记（FR-074，SC-015）
- [X] T128 [P] [US6] 完成真实 ASR 后端/权重配置、版本探测与 doctor 状态于 `src/panoptes/agent/loop/asr_faster_whisper.py`、`src/panoptes/agent/doctor.py`（FR-071, FR-072）
- [X] T129 [P] [US6] 将 ASR 加入生产 `run_stage.STAGES`、质量门与增量 BUILD 于 `src/panoptes/agent/loop/platform_tools.py`、`src/panoptes/catalog/asr_stage.py`（FR-071）
- [X] T130 [P] [US6] 将 `search_speech` 从 missing 接为生产只读工具并声明覆盖/失败于 `src/panoptes/agent/tools/registry.py`、`src/panoptes/agent/loop/speech.py`（FR-071, FR-072）
- [X] T131 [P] [US6] 实现词/段时间戳、音频 CoverageObservation 与语音覆盖成本于 `src/panoptes/catalog/asr_stage.py`、`src/panoptes/evidence/coverage.py`（FR-071, FR-072）
- [X] T132 [P] [US6] 实现无音轨、无语音、后端缺失、转写失败、说话人未知五态与双语于 `src/panoptes/agent/loop/asr.py`、`src/panoptes/i18n/strings.py`（FR-072，SC-016）
- [X] T133 [P] [US6] 将说话人分离作为可选 Provider，不可用时 speaker=unknown/candidate 于 `src/panoptes/capabilities/providers/diarization.py`（FR-048, FR-072, FR-073）
- [X] T134 [US6] 实现音视时间对齐、匿名实体关联与双方引用，禁止按画面主角猜说话人于 `src/panoptes/evidence/av_alignment.py`（FR-073）
- [ ] T135 [P] [US6] 准备并运行至少 5 个真实有音轨素材及五态对照于 `specs/043-unified-investigation-session/eval/audio.yaml`，记录转写与时间戳结果（FR-074，SC-016）
- [ ] T136 [P] [US6] 输出长视频/多源/音频的模型、CPU、解码、存储、墙钟和恢复成本曲线于 `src/panoptes/eval/investigation/cost_report.py`（FR-011, FR-022, FR-052, FR-074）
- [ ] T137 [US6] 完成真实联合验收，核对跨源重规划、副本、child 状态、失败来源与音视归因并写 `specs/043-unified-investigation-session/validation.md`（FR-067, FR-068, FR-069, FR-070, FR-071, FR-072, FR-073, FR-074，SC-013, SC-015, SC-016）

**Checkpoint**: SC-013, SC-015, SC-016 达标；任何真实素材缺失都标 BLOCKED，不以 for-each、BUILD 或副本替代。

---

## Phase 9: User Story 7 - 知识与 Provider 扩展不改内核 (Priority: P3)

**Goal**: 两类扩展、一个 capability 事实源、可认证领域复制。

**Independent Test**: 一个声明式知识包和一个真实测量 Provider 分别端到端，内核指纹不变。

- [X] T138 [P] [US7] 收敛 capability id→provider→typed schema→tool card→UI/CLI 投影于 `src/panoptes/capabilities/registry.py`，旧注册表只作 adapter（FR-017, FR-078）
- [X] T139 [P] [US7] 限定 Knowledge Pack 为声明式知识/SOP/判据/模板/评测引用，超出返回 `pack_no_implementation` 于 `src/panoptes/packs/loader.py`（FR-075）
- [X] T140 [P] [US7] 实现 Provider manifest/ABI、输入输出、成本、覆盖、有效性、取消、健康与版本，增加 presence/contact/measurement/process/outcome claim_support、source frame/实际输入清单及 evaluation_only≠active于 `src/panoptes/capabilities/providers/manifest.py`、`specs/043-unified-investigation-session/contracts/provider-manifest.schema.json`（FR-076, FR-089，SC-025）
- [X] T141 [P] [US7] 实现签名、许可、沙箱子进程、最小环境、路径/资源限制与紧急撤回于 `src/panoptes/capabilities/providers/sandbox.py`（FR-077, FR-084）
- [X] T142 [P] [US7] 实现 Provider 健康、取消、超时、成本、覆盖和失败语义于 `src/panoptes/capabilities/providers/runtime.py`（FR-076, FR-077）
- [X] T143 [US7] 提供一个真实对象对交互/测量 Provider 示例及独立正反测量、持续过程和结果 fixture；真实调用 digest/输入/请求响应/provenance/用量齐全，evaluation_only 不冒充生产认证或受控基线 于 `src/panoptes/capabilities/providers/examples/`、`tests/integration/test_provider_new_measurement.py`（FR-076, FR-089，SC-018, SC-025）
- [X] T144 [US7] 连续注册知识包与新测量 Provider，断言循环/计划生成零变化于 `tests/unit/session/test_extension_zero_growth.py`、`scripts/check_session_architecture.py`（FR-024, FR-078，SC-004, SC-018）
- [ ] T145 [US7] 将交通报告收编为候选 compound skill，内部步骤进同一 Trace，既有事件/测量/报告 parity 零差异；certified 只能由 T147/T159 独立质量门授予，位于 `src/panoptes/agent/session/compound.py`、`skills/traffic_report/`（FR-018, FR-079, FR-080，SC-021）
- [X] T146 [P] [US7] 将领域词、阈值、判据和提示词限制在 Knowledge Pack，增加核心领域词扫描于 `scenario/packs/`、`scripts/check_session_architecture.py`（FR-079）
- [X] T147 [P] [US7] 实现 certified 所需的独立 GT、基线、双语、人审、灰度、回滚和证据清单于 `src/panoptes/capabilities/certification.py`、`specs/043-unified-investigation-session/eval/certification.md`（FR-080, FR-081，SC-022）
- [ ] T148 [US7] 在 G2 后完成一个非交通时序关系领域复制试点，只新增 Pack/Provider/评测于 `skills/`、`specs/043-unified-investigation-session/eval/domain-pilot/`，不得新建 pipeline/Planner（FR-080, FR-081，SC-022）
- [X] T149 [P] [US7] 完成扩展 API/UI 双语、租户隔离和同形 404 契约，包含 `GET /api/capability-providers/{capability_id}/manifest` 由同一 capability id 投影于 `src/panoptes/platform/capabilities_api.py`、`tests/contract/test_provider_security.py`、`tests/contract/test_provider_manifest_api.py`（FR-078, FR-082, FR-083）
- [X] T150 [P] [US7] 增加 Provider/外部内容提示注入、SSRF、凭证、写操作确认与最小权限测试于 `tests/security/test_session_provider.py`（FR-084，SC-020）
- [X] T151 [P] [US7] 更新能力边界与安装/运行区别文档于 `docs/agentic-video-platform/packs.md`、`docs/architecture.md`，禁止声明包=新算法（FR-075, FR-076, FR-077, FR-078, FR-079, FR-080，SC-018, SC-022）

**Checkpoint**: SC-018, SC-022 达标；G2 未过不得启动 T148 或任何新行业承诺。

---

## Phase 10: 生产接线与可完成性（2026-11-17 analyze 追加，Gate 前置）

**Purpose**: 关闭"库已写好但没有生产调用者"与"默认路径结构上无法正确结案"两个断层。
**Gate**: 本阶段 7 项全部关闭前，**不得**执行 T064 cutover、T158/T159 质量评分、T162 canary 演练。
**验收通则（适用于本阶段每一项）**: 「该能力在**指定生产入口**必须存在调用者」——只有纯函数、单测、
契约或离线 fixture **不构成完成**。每项必须附一条**会失败的**反例测试。

- [X] T170 [P] [US2] 建立唯一生产组合根：默认聊天与后台作业统一使用 `SessionRuntimeAdapter` 装配，禁止退回 legacy `_default_runner` 于 `src/panoptes/platform/agent_api.py`、`src/panoptes/platform/app.py`、`src/panoptes/agent/core.py`、`src/panoptes/agent/jobs/runner.py`（FR-013, FR-014, FR-017, FR-024，SC-004）。**验收**：`platform/agent_api.py` 必须传入 `session_turn_runner` 与 `session_tools`（当前只传 `observe_agent`，见 `agent_api.py:1153-1164`）；`SessionRuntimeAdapter` 必须在生产 `create_app` 中实例化（当前只出现在 tests/unit/session 下的单元测试中）；`core.py::_default_runner` 的 legacy ReAct 分支删除或降级为显式 `capability_gap`；新增反例断言默认聊天**不得**进入 `agent_runtime.answer_with_fallback` 的旧 ReAct 路径。
- [X] T171 [US2] 实现生产综合链的**可完成性部分**：`Observation → Citation → Claim → Verification`，并让首轮只创建一个 QuestionGraph 节点 于 `src/panoptes/agent/session/graph_builder.py`、`src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/session/invocation.py`、`src/panoptes/agent/core.py`、`src/panoptes/evidence/graph.py`（FR-025, FR-026, FR-027, FR-029, FR-033, FR-034, FR-035, FR-055，SC-005, SC-007, SC-019）。**验收**：① 首轮**只**创建一个 required 开放节点（`_session_graph` 改为复用仍然开放的 required 节点，不再每次追加——此前 `service.create` 与 `service.turn` 各建一次图，必需子问题永远闭合不了）；② 默认路径产出**真实**的 EvidenceGraph（typed Observation + Claim + Citation + 四层复核记录），停止门不再报 `evidence_graph_empty`；③ Claim 在内容复核之前**不得**进正文（`body_eligible=False`、`citation.content_support="not_checked"`、复核层 `execution_status="not_performed"`），停止门因此精确报 `body_claim_missing` 而不是笼统的 unknown；④ 新增反例：简单视觉问题 → 终态为 partial/unknown 且**原因码精确**；假前提 → 合理拒答；无解问题 → partial 而非永久 investigating；首轮不得出现两个 required 节点。**依赖（2026-11-17 实测确认）**：`EvidenceGraph.add_claim` 要求 `citation.content_support=="supported"` 才允许正文 Claim，因此**默认路径要达到 `answered` 还必须完成 T172 的已执行内容复核**——T171 之后默认路径的诚实终态是 `unknown`/`partial` 且原因码精确，而不是虚假的完整回答。
- [X] T172 [P] [US3] 把**四层复核**接进生产路径（类型化覆盖契约已由 T181 落地，剩余范围）于 `src/panoptes/agent/session/review_adjudication.py`、`src/panoptes/agent/session/verify.py`、`src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/session/graph_builder.py`、`src/panoptes/agent/session/stop.py`、`src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/roles/verifier.py`、`src/panoptes/agent/loop/verifier_judge.py`、`src/panoptes/agent/loop/runtime.py`、`src/panoptes/agent/roles/pixel_review.py`、`src/panoptes/agent/roles/artifact_review.py`（FR-063, FR-064, FR-065, FR-066，SC-014）。**实现（2026-11-17）**：`graph_builder.review_turn_evidence_graph` + `_TurnScopedEvidenceResolver`（严格按 `tenant_id + user_id` 解析本轮观测/像素帧/产物/覆盖）与 `SessionRuntimeAdapter._adjudicate_evidence_graph`（接独立 `verifier_judge.build_judge(..., model=...)` 与审计成本、`source_frame` 回填、`parameters_hash` 统一 `sha256:` 64-hex）；`agent_runtime._Scope.review_payloads` 将真实帧与检测/测量载荷送到内容复核；`tests/integration/test_session_typed_coverage_gap.py` 已摘除 `xfail` 并补测「独立多模态复核解锁 `body_eligible=True` 与 `StopDecision=answered`」、「同模型/无像素阻断正文晋升」与「`agent_runtime.inspect_video_window` 实帧经 `review_payloads` 送抵 `verifier_judge`」（均为离线 `LLMClient.call_vision` stub 机制验证，真实网关复核质量待后续真实 Run 校验）。
- [X] T182 [US2] 修**真实网关暴露的三个 P0 工具契约缺陷**（MINERVA 锚点冒烟抓出，fixture 永远测不到）于 `src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/session/invocation.py`、`src/panoptes/agent/agent_runtime.py`（FR-014, FR-016, FR-017, FR-033, FR-035，SC-007）。**验收**：① 模型报的预算估算（"还剩 24 次" / `{"calls": 1}`）被**归一**到规范维度而不是被拒绝——估算不是事实，认不出的键一律丢弃；② 覆盖意图由**工具与请求窗口推导**（041 的 CoverageIntent 是封闭 schema，模型无从知道要带 partition/window），计划只声明弱分区，真分区由执行后的 coverage delta 承担；③ **问题身份归会话所有**（模型编的 question_id 只有命中活图才被采纳），`coverage_intent.question_id` 由会话注入而非要求模型重复。回归测试 `tests/unit/session/test_real_model_tool_contract.py` 用**真实网关的原样输出**做夹具。**修复前**：真实模型下 16 次工具调用被 schema/语义校验全部拒绝，Agent 一个画面都看不到，答案只剩"未看/未细看区间"；**修复后**：同一道题上 Agent 真实分段细看并给出带证据窗口与未看声明的回答。
- [X] T181 [US3] 建立**「工具 → 会话」的类型化覆盖契约**，让会话的权威立方体不再是空的：真实工具提交类型化覆盖后随 041 schema 形状的 `coverage_delta` 发出；作用域的覆盖绑定到本次调查与本次子问题；会话把 delta 绑成 typed CoverageObservation 并还原源观测；会话 schema 的 `coverage_cube` 增加 `records` 与 `source_observations` 于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/session/graph_builder.py`、`specs/043-unified-investigation-session/contracts/investigation-session.schema.json`（FR-037, FR-038, FR-040，SC-006）。**验收**：活路径的工作集立方体带 `records` 与 `source_observations`，`CoverageCube.from_snapshot` 能还原出真实 CoverageObservation；强否定门读得到真实帧点与最大空洞——**101 秒只判读 12 帧必须被拒**、**密帧覆盖消除密度阻断**（`tests/unit/session/test_session_coverage_contract.py`）；类型化 Observation 的成功判读必须带采集事实（解码/模型输入/语义成功三个数分列）。
- [X] T180 [US3] 内容复核的裁判必须**真的看到像素**：从复核上下文的实际读取中取出帧，有帧走多模态调用、只有文本走文本调用、读不到任何内容则显式失败（不得记成已复核），成本条目记录真实帧数 于 `src/panoptes/agent/loop/verifier_judge.py`（FR-064, FR-066，SC-014）。**验收**：`tests/unit/session/test_verifier_judge_multimodal.py` ——有像素时必须走多模态调用（且不得退化成纯文本）、纯文本证据走文本调用、读不到内容时抛 `reviewer_content_not_readable`、成本条目 `image_count` 为真实帧数。
- [X] T173 [P] [US1] 退役旧的四个放水评测器并加"零调用不得写 measured"硬门 于 `src/panoptes/eval/deep_reasoning.py`、`src/panoptes/eval/retired_guards.py`、`scripts/eval_evidence_loop.py`、`scripts/eval_investigation_qa.py`、`src/panoptes/eval/bench.py`、`scripts/run_ablation.py`、`src/panoptes/cli.py`（FR-007, FR-012，SC-001, SC-003）。**实现（2026-11-17）**：新增共享 `eval/retired_guards.py`（`count_model_calls` / `normalize_evaluator_status` / `unverified_metrics`）；`deep_reasoning.py` / `eval_evidence_loop.py` / `eval_investigation_qa.py` / `bench.py` / `run_ablation.py` 默认返回 `status="retired"`（`eval_evidence_loop.py` 移出历史 `repo.list_tasks` 自动绑定并可 `--use-session` 走 043 会话），任何 `model_calls == 0` 运行强制写 `blocked(no_model_call)`、失败/超时/路由错保留在总分母，`run_ablation.py` `no_memory_null` 改标 `blocked(not_run)` 不再硬编码 0 分；反例测试 `tests/unit/session/test_eval_zero_call_and_retirement.py` 与 `tests/unit/test_ablation_stats.py` 通过。
- [X] T174 [P] [US4] 复用扣减必须按证据等级过滤，`indexed` 不得抵消语义缺口 于 `src/panoptes/evidence/policies.py`、`src/panoptes/catalog/incremental.py`、`src/panoptes/agent/session/incremental.py`、`src/panoptes/agent/session/build.py`、`src/panoptes/agent/loop/evidence_units.py`（FR-053, FR-054, FR-060，SC-010）。**实现（2026-11-17）**：抽取共享 `check_coverage_reuse_eligibility` 与 `REUSABLE_PARTITIONS`（按 `EvidencePolicy` + 模态判定：`visual` 模态的 `"indexed"` / `"indexed_only"` 一律不得满足语义/测量复用）；移除 `catalog/incremental.py` 与 `session/incremental.py` 中 `_SUCCESS_PARTITIONS` 的 `"indexed"`；`/long-video/query` 响应公开 `reused`、`reused_partitions`、`reused_evidence_levels`、`evidence_policy_ref`；新增 `tests/unit/session/test_catalog_incremental.py`、`tests/unit/session/test_long_video_catalog.py`、`tests/unit/session/test_long_video_api.py` 与 `tests/integration/test_session_catalog_build.py` 反例与契约断言通过。
- [X] T175 [US7] 增加"生产接线门禁"：公开能力在生产路径无调用者即判红 于 `scripts/check_session_architecture.py`、`.github/workflows/quality.yml`、`specs/043-unified-investigation-session/contracts/architecture-baseline.json`、`tests/unit/session/test_check_session_architecture.py`（FR-017, FR-024, FR-078，SC-004）。**实现（2026-11-17）**：在 `check_session_architecture.py` 增加工作树 AST 导入/符号到达图 `evaluate_production_wiring` 与 `--wiring-only` 严格门禁，覆盖 `update_question_graph`、`update_hypotheses`、`EntityRegistry`、`adjudicate_candidate`、`MultiSourceCoordinator`、`observation_from_frames`、`CoverageCube.assess_negative`、`gap_scan.v1` 及 `agent/session/` 与 `evidence/` 全量公开模块；默认 `--check` 执行只缩不增接线棘轮（当前 7/8 关键能力已接通，余留 `EntityRegistry` 显式归属 T186），`--wiring-only` 对剩余缺口判红并输出 JSON，CI（`.github/workflows/quality.yml`）已接入 `--tree WORKTREE` 接线、状态与追溯门禁；`tests/unit/session/test_check_session_architecture.py` 含未接线必失败基线反例与全接线通过正例。
- [X] T176 [P] 状态单一来源、分支隔离与指纹门对提交树生效 于 `scripts/check_session_architecture.py`、`specs/043-unified-investigation-session/tasks.md`、`specs/043-unified-investigation-session/spec.md`、`specs/043-unified-investigation-session/validation.md`、`specs/043-unified-investigation-session/plan.md`（FR-012, FR-024，SC-021）。**验收**：完成状态只以 `tasks.md` 勾选为准，`spec.md` 与 `validation.md` 的状态行改为引用 `tasks.md`，不得再内嵌独立计数（当前同一特性存在 139/169、133/36 两个官方数字）；架构指纹对**提交树**（`git archive` 或独立 worktree）计算，使并发工作区改动不再使门禁变红；每个开发会话使用独立分支或 worktree；任务清单不得要求 `git add -A`；新增脚本 `scripts/check_session_status.py` 生成 tasks 状态行并被 CI 调用。
- [X] T183 [US2] 让 **ROI 与对象对参数在模型侧真的可传**，并把长视频墙钟按时长伸缩 于 `src/panoptes/agent/agent_runtime.py`、`src/panoptes/platform/config.py`（FR-014, FR-016, FR-017，SC-007）。**验收**：① `roi`/`track_pair`/`entity_pair` 不得用 `Any` 注解——openjiuwen 据此生成的 schema **没有 type**，模型根本传不了，zoom 与对象对测量**永远不可执行**；② 墙钟不得固定 130s：超时在 `_make_tools` **之后**算（此前不知道视频时长），按 `60 + 1.2 × 时长` 伸缩、上限可配（`PANOPTES_AGENT_MAX_TURN_TIMEOUT_S`，默认 600）。**修复前**：锚点冒烟中 zoom 与对象对测量无法表达；**修复后**：schema 侧参数可见、长视频不再被固定墙钟砍掉。
- [X] T184 [US3] 把**子问题图与假设集接进唯一主循环链的生产工具带**：`update_question_graph` 与 `update_hypotheses` 成为模型可选工具；**模型提议、会话拥有身份并落地**——调查 id、子问题 id、假设 id 与结构样板（验收判据、证据政策、时间戳）由会话派生；引用的证据 id 必须已在本次会话被接受的观测里；工具只提议，会话在自己的 revision 通道里复核并写入下一个 WorkingSet revision 于 `src/panoptes/agent/session/object_tools.py`、`src/panoptes/agent/session/runtime.py`、`src/panoptes/agent/agent_runtime.py`、`src/panoptes/agent/harness/specs.py`（FR-017, FR-024, FR-078，SC-004）。**验收**：① 两个工具**只**注册在会话工具带（legacy 带不含），会话轮次之外调用返回 `session_state_unavailable`；② 引用未被接受的证据 id → `unknown_evidence_id`；③ 缺双语文本 → `missing_bilingual_text`；④ 非法状态迁移由领域状态机拒绝并回原因码，**不得留下半个改动**；⑤ 假设必须带着它的竞争解释一起进入会话，否则只能记为 `undetermined` + 可执行的下一步。回归 `tests/unit/session/test_session_object_tools.py`。
- [X] T185 [US2] 修 **ROI 取值路径**：dict ROI 被当成可迭代序列解包，**放大永久不可用** 于 `src/panoptes/agent/eyes.py`、`src/panoptes/agent/eyes_tools.py`、`src/panoptes/agent/agent_runtime.py`（FR-013, FR-014, FR-016，SC-007）。**验收**：① `eyes_tools` 入口的 `bbox=tuple(roi)` 对 dict ROI 会变成**键名元组**（`float("bbox")` 抛错 → 降级成裸 `tool_unavailable`），必须支持 `{"bbox":[x1,y1,x2,y2]}`、`{"x","y","w","h"}`、4 元 list 等形状与 `pixel`/`normalized`/`percent` 三个坐标系；② 越界**不得静默夹紧**（会裁到错误位置而不报错），完全越界与超容差越界分别给可判定原因码；③ ROI 契约错误是**模型自己写错了**，必须回 `reason_code` 并提示改正重试，不得统一写成"工具不可用"；④ 工具描述必须写清 ROI 的合法形状与坐标系。**修复前**：锚点空间题因 zoom 报 `tool_unavailable` 而只能整帧 OCR，答错（标注答案 "Shots Tracked by"，Agent 答成画面第一行）；**修复后**：同一输入裁出正确区域，原因码可判定。
- [X] T186 [US3] 把**实体台账（`EntityRegistry`）接进唯一主循环链**，并让计数由感知证据派生而非模型断言 于 `src/panoptes/agent/session/entity_tools.py`、`src/panoptes/agent/session/state.py`、`src/panoptes/agent/session/object_tools.py`、`src/panoptes/agent/session/reducer.py`（FR-017, FR-024, FR-078，SC-004）。**实现（2026-11-18，046 T020–T025）**：经 `reducer.py::reduce_observations_to_entity_graph` 在 `ToolObservationHook.observe` 确定性归约接入唯一主循环，几何仅由被接受的感知检测轨迹派生，`EntityRegistry` 仅消费经几何归约后的实体登记，`CountSemantics` 四口径严格分离（检测数/唯一轨迹数/候选实体数/唯一实体数），模型不得直写计数；`check_session_architecture.py --wiring-only --tree WORKTREE` 对 `EntityRegistry` 关键能力通过，回归 `tests/unit/session/test_working_set_reducer.py`、`tests/unit/session/test_target_handles.py` 与 `tests/integration/test_counterfactual_dynamic_workflow.py`（8/8 通过）。
- [X] T187 [P] [US3] 修复 P0 通用检测类别锁定、跨轮 `EvidenceUnit` 污染与无 `git-lfs` 提交树物化缺陷 于 `src/panoptes/agent/tools/detect.py`、`src/panoptes/agent/harness/specs.py`、`src/panoptes/agent/core.py`、`scripts/check_session_architecture.py`（FR-017, FR-033, FR-053，SC-004, SC-021）。**实现（2026-11-17）**：① `tools/detect.py` 与 `harness/specs.py` 解除 COCO-80 人工 6 类交通死锁（`CLOSED_CLASSES = COCO_NAMES`）；② `core.handle_turn` 对 `EvidenceUnit` 写入收窄为 `status == "answered"` 严格闸门，阻止未结案/降级/待确认轮次污染跨轮复用缓存；③ `check_session_architecture.py::materialize_tree` 在本机无 `git-lfs` 过滤器时基于 `.gitattributes` 排除 LFS 路径并保留提交树 `HEAD` 指纹，不再误落工作区。测试 `tests/unit/session/test_detect_tool.py`、`tests/unit/session/test_evidence_unit_reuse.py`、`tests/unit/session/test_check_session_architecture.py` 通过。

**Checkpoint**: T170–T176 全绿，且 T171 的反例证明"默认路径可以合法 `answered`"之后，才允许进入 T064 cutover。
**顺序约束**: T176 先于 T162/T165；T170 → T171 → T172/T174 → T175；T173 可并行。

---

## Phase 11: 门禁修复与认证前置（2026-11-17 analyze 追加）

**Purpose**: 修复三个**在动手之前就会挡住门禁**的缺陷：认证阈值在声明样本量下统计不可达、
影子对照路径永久降级、SC-021 没有可执行路径。这三项都不是新功能，是让既有门禁真的能跑。

- [X] T177 [P] [US1] 修正 SC-009 的认证口径，使其在声明的样本量下统计可达 于 `specs/043-unified-investigation-session/spec.md`、`specs/043-unified-investigation-session/eval/thresholds-v2.json`、`specs/043-unified-investigation-session/checklists/evaluator-trust.md`（FR-010, FR-012, SC-003, SC-009）。**验收**：在 held-out `test_general_30`（n=30）上，即使 0 例错误确认，单侧 95% 上界也约为 9.5%，**在数学上无法支撑"错误确认率不超过 5%"**；必须二选一并写进 spec 与 thresholds-v2：① 认证总体扩到 ≥60 个独立 `source_group_id`（并同步 v2 数据集组成、冻结 manifest 与成本预估）；② 判据改为"单侧 95% 上界低于 X%"，n=30 只作 provisional 诊断。**不得下调阈值迁就结果**（宪法 VI）。新增反例测试：n=30/0 错必须判"未达 5%"，n=60/0 错必须判"可达"。
- [X] T178 [US2] 修复 legacy 影子对照路径，使 FR-019 要求的"影子对照"真实可执行 于 `src/panoptes/platform/agent_api.py`、`src/panoptes/agent/loop/service.py`、`src/panoptes/agent/session/service.py`（FR-019, FR-021, FR-024, SC-004, SC-021）。**验收**：当前 `platform/agent_api.py` 的 `_investigation_reply` 调用 legacy `loop/service.py::run_once` 时既不传 `offline_replay` 也不传 `session_delegate`，而 `run_once` 在两者皆无时必抛 `LegacyLoopCapabilityGap` → `PANOPTES_INVESTIGATION_MODE=shadow` **永久降级**，影子对照从未真正产出对照结果，FR-019 的迁移期对照证据因此不存在。必须修复为：影子模式真实产出旧/新两份结果对照（`applied=false`），失败时如实记录原因而不是直接降级；新增反例测试断言 shadow 模式能返回一条真实对照记录。**T178 是 T064 cutover 与 T162 演练的前置**。
- [ ] T179 [US6] 为 SC-021 提供可执行的 REAL_RUN parity 执行器 于 `scripts/run_parity_real_run.py`、`scripts/run_unified_parity_attempt.py`、`specs/043-unified-investigation-session/contracts/parity-baseline.json`、`specs/043-unified-investigation-session/validation.md`（FR-019, FR-021, SC-021）。**验收**：两个脚本当前实跑只做门禁校验后返回 `blocked_real_run_result(gate)` 并 `return 4`，是**门禁骨架而不是执行器**；必须实现真实执行——固定素材与配置下跑旧/新两条路径，产出九维硬比较结果与同指纹校验，缺素材或缺成本批准时按 BLOCKED 口径如实记录（**不得写"0 差异"**）；新增反例测试断言"脚本能产出一次真实对照"。

**Checkpoint**: T177–T179 未完成前，T158/T159 的质量报告不得发布，T064/T162 不得开始。

---

## Phase 12: Polish & Cross-Cutting Concerns

**Purpose**: 全量追溯、真实质量门、安全、回归、恢复和发布收口。

- [X] T152 生成并校验新 FR→旧 FR/任务→新任务→测试→真实证据全量追溯矩阵于 `specs/043-unified-investigation-session/traceability.json`、`scripts/check_session_traceability.py`，91 FR/27 SC 不得有无主项，纳入 T166–T169 与 v1/v2 隔离（全部 FR/SC）
- [X] T153 [P] 运行 `ruff check src tests` 与 `pytest tests/unit -q`，修复本特性导致的失败并保存日志于 `specs/043-unified-investigation-session/validation.md`（SC-021）
- [ ] T154 [P] 运行 `pytest tests/integration tests/contract tests/property -q`，重点检查 V30、Session、Trace、撤回与恢复于 `tests/`（SC-012, SC-021）
- [ ] T155 [P] 运行 `python web/tools/smoke.py`、`scripts/check_i18n.py --check` 与真实浏览器 Session/交付/双语验收于 `web/tools/smoke.py`、`web/app/reasoning-workbench.js`（FR-021, FR-082，SC-017, SC-020）
- [X] T156 [P] 运行租户/用户、SSRF、提示注入、凭证、Provider 沙箱和秘密扫描于 `tests/security/`、`scripts/check_session_architecture.py`，越权与不存在同形（FR-083, FR-084，SC-020）
- [ ] T157 [P] 运行交通 `gt_v2`、统计、区域、电影 BUILD 与专用报告/HUD 回归，给出同素材对照于 `eval/`、`specs/043-unified-investigation-session/validation.md`（FR-018，SC-021）
- [ ] T158 在冻结 v2 held-out test 上按协议有效集合运行 Agent+七注册基线（fresh 不含 no_memory）、每题 5 次，real Provider 另组，并另行创建和运行 `specs/043-unified-investigation-session/eval/delivery-20.yaml` 的 20 个真实显式交付物案例，产物位于 `scripts/eval_investigation.py`、`var/eval/investigation-session/test-v2/`，所有 attempts 与交付缺失均保留（FR-005, FR-006, FR-007, FR-008, FR-009, FR-010, FR-011, FR-012, FR-032，SC-003, SC-008, SC-009, SC-017）
- [ ] T159 完成独立内容复核、逐例分类、pass@1/pass@3/pass^3、label macro-F1、matched+coverage-adjusted IoU、边界 MAE/p95、活动/结果分面、unsupported claims、risk–coverage、source_group 聚类 CI 与 go/no-go；v1/v2 不混报 于 `src/panoptes/eval/investigation/report.py`、`specs/043-unified-investigation-session/validation.md`（SC-003, SC-008, SC-009, SC-014）
- [ ] T160 完成长视频、多机位和音频真实 Gate 与负结果记录于 `specs/043-unified-investigation-session/validation.md`，缺素材/后端保持 BLOCKED（FR-074，SC-013, SC-015, SC-016）
- [X] T161 验证 match 复用、三轮记忆收益、直接 VLM 成本归因和性能预算于 `src/panoptes/eval/investigation/cost_report.py`（FR-022, FR-054, FR-062，SC-010, SC-011, SC-019）
- [ ] T162 演练 canary、取消重启、代码 revert、数据迁移回滚与旧生产入口不可达于 `tests/regression/test_session_cutover.py`、`specs/043-unified-investigation-session/quickstart.md`（FR-019, FR-023, FR-024）
- [ ] T163 按 `specs/043-unified-investigation-session/quickstart.md` 从干净环境执行全部适用离线 Gate，逐项记录命令、日志与未执行项于 `specs/043-unified-investigation-session/validation.md`（全部 SC）
- [X] T164 根据实际证据更新 `AGENTS.md`、`docs/architecture.md`、`docs/upgrade-v2/` 与 043 spec/plan/tasks 状态，严格区分机制、真实、独立 GT 和未测（FR-012, FR-080，SC-022）
- [ ] T165 审查最终 diff、并行工作区改动、追溯矩阵与发布清单，确认无无关文件/秘密/旧引擎旁路，作 assisted/provisional/certified/blocked 发布裁决于 `specs/043-unified-investigation-session/validation.md`（全部 FR/SC）

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup**: T001–T008；T003 是文档上游，**041 T004/T005/T011 是 T009 的直接实现上游**，041 T012/T013 是生产 cutover 上游；T004/T005/T008 是后续质量和迁移基线。T005 未关闭时只允许 offline-only 实现与机制测试，不得 canary/cutover。
- **Foundational**: T009–T024 阻塞所有故事；T009→T020，T010/T011→T012/T013/T020，T014/T015→T019，T017→T018。
- **US1 评测**: T025–T038 可与基础实现并行；T169 形成 v2/B0/匹配器后，T039–T042 并行采集，T043 提供 lint/freeze/API/报告工具，T044 冻结后才能正式评分；T032 B0 v1 与 T169 B0 v2 必须先于任何质量声明。
- **US2 统一循环**: 依赖 T009–T024；T045/T046 先失败，T047–T054 先统一执行，T055–T064 再交付/cutover。**T170–T171 是 T064 的直接前置**（默认路径必须先能合法 `answered`）。
- **US3 证据工具**: 与 US2 可并行开发库层，T166→T167→T069→T070→T071，T168→T077；T067/T084/T086 依赖对应 Session 接口，T090 复用 T166。**T172 是 T115 的直接前置**（四层复核与 typed 否定门必须先在生产路径存在）。
- **US4 复用恢复**: 依赖 T011–T020 与 US2 生产接线；T087 先失败，T091→T092，T093→T101/T102。**T174 是 T103 的直接前置**（复用不得用 indexed 抵消语义缺口）。
- **US5 内容复核**: T104–T107 可并行但需消费 T168 动作/结果分面，T108 依赖 US2 reopen，T110/T112 依赖 T169 与 US1/US3 评分。
- **US6 长时多源音频**: 依赖 US2–US5 G2；库层 T120–T134 可分组并行，T137 必须等真实素材与质量门。
- **US7 扩展**: T138–T147 可在 G2 后并行；T148 必须等 G2 和 Provider 安全门。**T175 是 T148 的直接前置**（接线门禁必须先能判红）。
- **生产接线与可完成性**: T170–T176 依赖 T009–T024 且不依赖真实素材，可与 US2–US7 并行；**但 T170–T176 未全绿前，T064/T158/T159/T162 一律不得开始**。
- **门禁修复与认证前置**: T177–T179 依赖 T043/T169 的冻结工具与既有脚本，可立即开始；**T177 是 T158/T159 前置，T178/T179 是 T064/T162 前置**。
- **Polish**: T152 可提前维护；T158/T159 必须等 US2–US5、T166–T169 与 v2 GT 冻结；T160 等 US6；T164/T165 最后。**T176 先行**，因为 T163"从干净环境执行全部离线 Gate"依赖它。

### Parallel Workstreams

```text
Stream A（评测）: T004(v1) → T025–T038 → T169(v2) → T039–T043 → T044
Stream B（内核）: T003/T009–T024 → T045–T064
Stream C（证据）: T014/T015 → T166/T167 → T069；T168 → T077；其余 T065–T086
Stream D（记忆）: T091/T093/T095 → T087–T103
Stream E（复核）: T104–T115
Stream F（长时/多源/音频）: G2 后 T116–T137
Stream G（扩展）: G2 后 T138–T151
Stream H（接线）: T176 → T170 → T171 → (T172 ∥ T174) → T175   ← 独立于真实素材，可立即开始
```

### 4–6 人建议分工

- Agent 后端 1–2 人：Stream B/D/E；
- CV/Provider 1 人：Stream C 与 T119/T128–T134/T140–T145；
- 数据评测 1–2 人：Stream A、真实 GT、内容 adjudication；
- 前端/产品 0.5–1 人：T062–T064/T113/T149/T155 与发布证据。

## Implementation Strategy

1. **MVP-0 可信尺子**: Setup + Foundation 契约 + US1 B0/GT/基线；没有它，不发布质量结论。
2. **MVP-0.5 生产接线与可完成性（2026-11-17 analyze 追加）**: T170–T176；**不依赖真实素材，可立即开始**。目的：让已写好的库真正接到生产路径，并让默认路径在严格门禁下**能够合法完成一次调查**。未完成前不进入 cutover 与质量评分。
3. **MVP-1 correctness**: US2 + US3 + US4，先让系统正确停止、引用、复用和恢复。
4. **MVP-2 可信单视频**: 加 US5，运行 T158/T159；未达 SC-008, SC-009 则停在修复。
5. **M3 后扩展**: US6 真实长时/多源/音频，再 US7 领域复制。
6. **任何阶段**: 旧 `[X]` 不直接继承，真实失败不删，provisional 阈值不事后下调，未测不写成通过。

## FR / SC Coverage Index

| 范围 | 承接任务 |
|---|---|
| FR-001, FR-002, FR-003, FR-004, FR-005, FR-006, FR-007, FR-008, FR-009, FR-010, FR-011, FR-012 独立评测 | T004, T025–T044, T158–T159, T173, T177 |
| FR-013, FR-014, FR-015, FR-016, FR-017, FR-018, FR-019, FR-020, FR-021, FR-022, FR-023, FR-024 统一会话与执行 | T002–T003, T006–T024, T045–T064, T138/T144, T170/T175/T176, T178/T179 |
| FR-025, FR-026, FR-027, FR-028, FR-029, FR-030, FR-031, FR-032 子目标/假设/停止 | T010–T011, T019, T046–T058, T108, T171 |
| FR-033, FR-034, FR-035, FR-036, FR-037, FR-038, FR-039, FR-040, FR-041, FR-042, FR-043, FR-044, FR-045, FR-046, FR-047, FR-048, FR-049, FR-050 证据/覆盖/工具 | T014–T015, T065–T086, T172 |
| FR-051, FR-052, FR-053, FR-054, FR-055, FR-056, FR-057, FR-058, FR-059, FR-060, FR-061, FR-062 预处理/复用/记忆 | T087–T103, T117–T119, T174 |
| FR-063, FR-064, FR-065, FR-066 分层复核 | T104–T115, T172 |
| FR-067, FR-068, FR-069, FR-070, FR-071, FR-072, FR-073, FR-074 多源与音频 | T116–T137 |
| FR-075, FR-076, FR-077, FR-078, FR-079, FR-080, FR-081, FR-082, FR-083, FR-084 扩展/安全/双语 | T023, T138–T151, T156 |
| FR-085–FR-086 源帧/边界；FR-087–FR-088 动作结果/分段；FR-089 Provider；FR-090–FR-091 GT/基线 | T036–T044, T166–T169, T069–T090, T104–T115, T140–T143, T158–T159 |
| SC-001, SC-002, SC-003 评测可信 | T004, T025–T044, T158–T159, T173, T177 |
| SC-004, SC-005, SC-006, SC-007 循环/停止/覆盖/工具 | T008, T024, T045–T086, T170/T171/T172/T175 |
| SC-008, SC-009 真实单视频质量 | T034, T043–T044, T084, T158–T159, T177 |
| SC-010, SC-011, SC-012, SC-013 复用/恢复/长视频 | T087–T103, T116–T119, T160–T161 |
| SC-014 内容复核 | T104–T115, T159 |
| SC-015, SC-016 多源/音频 | T120–T137, T160 |
| SC-017, SC-018, SC-019 交付/扩展/成本 | T016, T055, T059, T111, T138–T145, T158/T161 |
| SC-020, SC-021, SC-022 安全/回归/认证 | T145–T151, T153–T157, T164–T165, T178/T179 |
| SC-023 源时基/边界；SC-024 动作/结果/置信度；SC-025 Provider；SC-026 多段 GT/指标；SC-027 密帧/公平基线 | T034–T044, T166–T169, T069–T090, T104–T115, T140–T143, T158–T159 |

## Notes

- 每个任务必须附对应测试与证据；手工采集/标注任务完成不等于模型能力通过。
- 真实运行需要用户批准成本与素材；未运行写 BLOCKED/UNMEASURED。
- 同文件任务默认串行，即使标在不同工作流；集成者必须审查最终 diff 并运行相关测试。
- 不提交无关工作区改动，不读取或打印秘密，不用 `git add -A`。
