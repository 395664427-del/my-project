---
description: "Task list for 012-video-deep-reasoning"
---

# Tasks: 视频深度推理（Video Deep Reasoning）

**Input**: Design documents from `specs/012-video-deep-reasoning/`

**Prerequisites**: [plan.md](./plan.md)（必需）、[spec.md](./spec.md)（用户故事）、[research.md](./research.md)、[data-model.md](./data-model.md)、[contracts/](./contracts/)、[quickstart.md](./quickstart.md)

**Tests**: 初版任务按同阶段交付记录；T115 起改为测试先于对应实现，集成测试必须在对应故事标记完成前通过。真实网关与真实媒体评测不进入默认 CI。

**Organization**: T001–T114 是初版历史交付；T115–T128 是 remediation P0 地基；T129–T166 覆盖证据能力与 US7 异步基础；T167–T182 是 US9 开放推理内核与自定义规则；T183–T189 是 US7 四联动工作台扩展；T190–T196 是核心真实发布验证；T197–T206 是 US10 标注证据、同源报告、反馈改进与整体发布判定。实施依赖以本文顺序说明为准，不按编号机械串行。US1 是算法 MVP，US7、US9 与 US1/US2 同为 P1 用户价值。

> **完成语义**：`[X]` 只表示初版代码、文档或 fixture 级交付已有记录，不代表生产验收或真实效果通过。T115 起还必须满足对应测试与证据门；SC 是否达成只由 `validation.md` 的真实结果判定。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US10）；Setup/Foundational/Polish 无标签
- 每条任务都带精确文件路径；冒号后的验收条件是完成判据

## Path Conventions

- 单项目：`src/`、`tests/`、`web/`、`scripts/`、`eval/` 均在仓库根目录
- 规格与契约：`specs/012-video-deep-reasoning/`
- 不新增语言运行时；Python 3.11+

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建立目录、配置、CLI 与测试脚手架；不实现业务逻辑。

- [X] T001 [P] 创建深推理 fixture 目录与说明，定义 `expected.json` 字段（事件时刻、实体、假前提清单）在 `tests/fixtures/deep_reasoning/README.md`；二进制视频不入库。
- [X] T002 [P] 增加推理预算默认值（rounds=3、windows/round=3、frames=45、vision_calls=12、input_tokens=80000、wall_s=300）与环境变量覆盖，在 `src/panoptes/agent/reasoning/budget.py`、`src/panoptes/platform/config.py`。
- [X] T003 [P] 增加 T1–T8 题型名、覆盖模式（fine/index_only）、拒答/反证模板的中英文案，在 `src/panoptes/i18n/strings.py`；缺一视为回归。
- [X] T004 [P] 增加 CLI 解析入口：`index segments`、`agent trace`、`eval deep`、`agent ask --deep`、`--max-cost-usd`，在 `src/panoptes/cli.py`；先只解析、不执行。
- [X] T005 [P] 建立 6 个契约 schema 的校验测试骨架，在 `tests/contract/test_reasoning_contracts.py`；覆盖 `segment`、`memory-record`、`evidence-slot`、`coverage-report`、`reasoning-trace`、`eval-case`。
- [X] T006 [P] 建立 `eval/dr_v1.yaml` 骨架（5 条种子题）与 schema 校验测试，在 `eval/dr_v1.yaml`、`tests/contract/test_eval_case_schema.py`；后续 T097 扩到 ≥60 题。
- [X] T007 [P] 建立分段索引脚本骨架（argparse + `--dry-run`），在 `scripts/build_segment_index.py`；不写库。
- [X] T008 [P] 采集并记录 `gt_v2` 当前基线（调用数/token/事件召回/误报/时延），使用 `src/panoptes/eval/bench.py` 与 `scripts/freeze_agent_baseline.py`，输出 `eval/dr_baseline.json`。

**Checkpoint**: 脚手架就绪，可开始 Foundational。

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 修复五个接线缺陷、建 V13、建索引/记忆/契约/API 地基；任何用户故事开始前必须完成。

**⚠️ CRITICAL**: 本阶段不完成，US1–US6 都不可信（时间戳、证据、预算会错）。

### 2.1 接线修复

- [X] T009 修复 A2 任务内帧时间戳恒为 `0.0`：`src/panoptes/agent/core.py` 用实际抽帧时间写入 `timestamps`；新增 `tests/unit/test_agent_a2_timestamps.py` 断言每个 Observation 的 `time.start_s` 等于真实帧时刻。
- [X] T010 统一时间范围字段：`src/panoptes/agent/core.py` 与 `src/panoptes/retrieval/repo.py` 之间做 `start_s/end_s` ↔ `start/end` 显式映射；缺键报 `invalid_input` 而非静默不过滤；新增 `tests/unit/test_time_range_contract.py`。
- [X] T011 [P] 让 `get_task_events` 返回 `frames` 与 `t_contact_est`：`src/panoptes/agent/agent_runtime.py`；新增 `tests/contract/test_agent_tools.py` 断言字段与 `inspect_evidence_frame` 的输入契约一致。
- [X] T012 [P] 任务完成时生成 Event Claim：在 `src/panoptes/platform/tasks.py` 调用 `src/panoptes/evidence/binder.py::build_event_claim` 并写入 `create_claim`；新增 `tests/integration/test_task_claim.py` 断言 `claim_ids` 非空、证据可解析。
- [X] T013 [P] 强制预算：把 `HarnessBudget.before_tool()` / `begin_iteration()` 接入 `src/panoptes/agent/harness/runtime.py`、`policy.py`；新增 `tests/unit/test_harness_budget_enforced.py` 断言第 N 次工具调用被拒。
- [X] T014 [P] 写基线记录：把 T008 的数字整理为 `specs/012-video-deep-reasoning/baseline.md`，注明版本与日期；后续每次回归对照此表。

### 2.2 V13 存储

- [X] T015 新增 `temporal_segments` 表与索引：`src/panoptes/platform/migrations.py`；字段与约束按 data-model §3.1，必须保证 `t_start < t_end`、同 `video_id+level+version` 段互不重叠、`level=window` 并集覆盖 100% 时长或有缺口；新增 `tests/unit/test_migration_v13.py`。
- [X] T016 新增 `memory_summaries` 与 `negative_findings` 表与索引：`src/panoptes/platform/migrations.py`；`memory_summaries.evidence_ids_json` 至少 1 条、`content_zh/content_en` 均非空；`negative_findings.index_version` 必须与当前索引版本一致；新增 `tests/unit/test_memory_tables.py`。
- [X] T017 给 `index_records` 增加 `segment_id` 列并回填：`src/panoptes/platform/migrations.py`、`src/panoptes/retrieval/indexer.py`；旧记录的 `segment_id=''` 时深推理走固定窗回退并声明 `index_stale`。
- [X] T018 [P] 实现分段仓储：`src/panoptes/retrieval/segment_repo.py` 提供按 `tenant_id+user_id+video_id+time/level` 查询与写入；新增 `tests/unit/test_segment_repo.py`，含跨租户同形 404。
- [X] T019 [P] 扩展证据查询：`src/panoptes/evidence/store.py::list_observations` 支持时间、来源、类型、run/task/video 过滤；新增 `tests/unit/test_evidence_time_query.py`。
- [X] T020 实现记忆读模型：`src/panoptes/evidence/memory.py` 把 Observation/Claim/Segment/Summary/NegativeFinding 适配为 `MemoryRecord`；摘要不得作为证据；新增 `tests/unit/test_memory_record.py`（依赖 T018、T019）。

### 2.3 模型、契约与运行记录

- [X] T021 [P] 实现推理模型与端口：`src/panoptes/agent/reasoning/models.py`（EvidenceSlot/ReasoningState/Termination）、`ports.py`（MemoryPort/VisionPort/IndexPort）；槽位 `filled` 必须有证据，`insufficient/contradicted` 必须有双语 note；新增 `tests/unit/test_reasoning_models.py`。
- [X] T022 [P] 完成 6 个 schema 的契约测试：`tests/contract/test_reasoning_contracts.py` 用 Draft 2020-12 校验并通过 T005 骨架。
- [X] T023 [P] 扩展 RunRecord：`src/panoptes/agent/run_record.py` 增加 `question_type/slots/rounds/coverage/termination`，不存 prompt 原文与密钥；新增 `tests/unit/test_run_record_reasoning.py`。
- [X] T024 [P] 增加意图槽位：`src/panoptes/agent/intent.py`、`src/panoptes/agent/intent_rules.py` 增加 `question_type` 与 `deep_reasoning`；规则优先，无法判定时留空；新增 `tests/unit/test_intent_question_type.py`。
- [X] T025 [P] 模型意图兜底：`src/panoptes/agent/intent_model.py` 输出 `question_type` 与置信度；低置信不得强行分类；新增 `tests/unit/test_intent_model_question_type.py`。
- [X] T026 更新判档：`src/panoptes/agent/planning.py::select_ladder` 在 `deep_reasoning=true` 且单视频时选择 A2 深度观察；事件级问题仍升级 A3；新增 `tests/unit/test_planning_deep.py`（依赖 T024）。
- [X] T027 计划预算估算：`src/panoptes/agent/planning.py` 在 A3/A4 计划预览中加入轮数/调用/token/墙钟估算；新增 `tests/unit/test_plan_budget.py`。
- [X] T028 [P] 段读取接口：`src/panoptes/platform/agent_api.py` 增加 `GET /api/videos/{video_id}/segments`；只读、租户+用户隔离；新增 `tests/contract/test_segments_api.py`。
- [X] T029 记忆读取接口：`src/panoptes/platform/agent_api.py` 增加 `GET /api/videos/{video_id}/memory`；`stale` 必须返回；新增 `tests/contract/test_memory_api.py`。
- [X] T030 轨迹读取接口：`src/panoptes/platform/agent_api.py` 增加 `GET /api/agent/runs/{run_id}/trace`；越权 404；新增 `tests/contract/test_trace_api.py`。
- [X] T031 建索引接口：`src/panoptes/platform/agent_api.py` 增加 `POST /api/videos/{video_id}/segment-index`（`Idempotency-Key`、202/200）；新增 `tests/contract/test_segment_index_api.py`。
- [X] T032 [P] 新错误码与文案：`src/panoptes/i18n/strings.py` 增加 `reasoning_unavailable/index_stale/coverage_insufficient/premise_refuted/budget_exhausted/model_unavailable/citation_unresolvable`；新增 `tests/unit/test_i18n_reasoning.py`。
- [X] T033 [P] 双语审计：更新 `scripts/i18n_audit.py` 的枚举范围覆盖新字符串；跑通缺翻为 0。
- [X] T034 基础门禁：运行 `pytest tests/unit -q`、`pytest tests/contract -q`、`ruff check src tests`，修复 Phase 2 引入的问题；结果记录在 `specs/012-video-deep-reasoning/baseline.md`。

**Checkpoint**: 接线、V13、记忆/索引读口、契约、预算全部就绪；可以开始 US1。

---

## Phase 3: User Story 1 - 时序定位（Priority: P1）🎯 MVP

**Goal**: 对 8 分钟视频回答"第一次出现是几分几秒"，给出秒级时间、证据、误差与查看范围。

**Independent Test**: 用 `tests/fixtures/deep_reasoning/clip_8min.mp4` 提问，检查时间误差 ≤2 秒、引用可点回帧、覆盖声明完整；索引只覆盖前 5 分钟时，7:30 的问题必须回答"未查看"而不是"没有"。

### Tests for User Story 1

- [X] T035 [P] [US1] 分段算法单测：`tests/unit/test_segment_boundaries.py` 覆盖突变、渐变、静止、抖动、最短/最长段。
- [X] T036 [P] [US1] 候选打分单测：`tests/unit/test_locate_scoring.py` 断言语义/事件/L0/先验四项加权与 top-k 截断。
- [X] T037 [P] [US1] 时序定位集成测试：`tests/integration/test_deep_reasoning_temporal.py`，断言答案时刻、误差声明、引用、覆盖。

### Implementation for User Story 1

- [X] T038 [P] [US1] 实现免费信号分段：`src/panoptes/retrieval/segments.py`，2 fps 扫描、双阈值、最短 2 秒/最长 120 秒；版本 `free_segment_v1`；写库前校验 `t_start < t_end`。
- [X] T039 [US1] 实现关键帧选择与写入：`src/panoptes/retrieval/indexer.py`，段内自适应关键帧、写 `segment_id`、每段至少 1 帧/最多 30 帧（依赖 T038）。
- [X] T040 [US1] 实现覆盖计算：`src/panoptes/agent/reasoning/coverage.py`，scanned/unscanned 不相交、并集等于 scope、缺口显式；`sufficient` 规则按 data-model §6.1（依赖 T018、T038）。
- [X] T041 [P] [US1] 实现 T1/T2 题型与槽位：`src/panoptes/agent/reasoning/question.py`，规则优先、LLM 兜底；T2 必须产生 event/time 槽位。
- [X] T042 [US1] 实现候选定位：`src/panoptes/agent/reasoning/locate.py`，L0/段/事件 → 检索 → 视觉的顺序；打分 `0.45 semantic + 0.25 event_hit + 0.20 motion + 0.10 prior`（依赖 T038、T041）。
- [X] T043 [P] [US1] 实现观察：`src/panoptes/agent/reasoning/observe.py`，按窗口抽帧/短片段、真实时间戳、VLM/OCR、写 Observation；失败返回降级码（依赖 T009、T011、T013）。
- [X] T044 [P] [US1] 实现 T2 充分性：`src/panoptes/agent/reasoning/assess.py`，至少一个事件边界或两个时间点；伪秒级判为不足（依赖 T021）。
- [X] T045 [P] [US1] 实现回答契约：`src/panoptes/agent/reasoning/compose.py`，结论→证据链→覆盖；无 claim 的回答视为失败（依赖 T021、T023）。
- [X] T046 [US1] 实现有界控制器：`src/panoptes/agent/reasoning/controller.py`，3 轮上限、每轮 locate/observe/link/assess、终止原因记录（依赖 T040–T045）。
- [X] T047 [US1] 接入 A2 深度观察：`src/panoptes/agent/core.py`，`deep_reasoning=true` 时走控制器；A2 仍不做事件定性；事件级升级 A3（依赖 T026、T046）。
- [X] T048 [US1] 建索引 CLI/脚本：`src/panoptes/cli.py`、`scripts/build_segment_index.py`，支持 `--video-id`、`--rebuild`、`--json`；与 T031 API 共用服务层（依赖 T038、T039）。
- [X] T049 [US1] 轨迹 CLI：`src/panoptes/cli.py` 增加 `agent trace <run_id>`，打印 rounds/coverage/termination；越权返回 404（依赖 T030）。
- [X] T050 [US1] 验收与文档：更新 `specs/012-video-deep-reasoning/quickstart.md` 第 1–2 节；跑 `tests/integration/test_deep_reasoning_temporal.py` 并记录结果到 `specs/012-video-deep-reasoning/validation.md` 草稿。

**Checkpoint**: US1 独立可用；MVP 可演示"秒级定位 + 证据 + 覆盖"。

---

## Phase 4: User Story 2 - 假前提纠错（Priority: P1）

**Goal**: 用户问"警车开了几枪"时，能识别预设、核查证据，覆盖充分则否定并给反证，覆盖不足则说"无法确定"。

**Independent Test**: 10 条假前提 fixture（5 条完全不存在、3 条部分成立、2 条覆盖不足）；正确否定率 ≥85%，幻觉事件率 ≤5%，覆盖不足 100% 说"无法确定"。

### Tests for User Story 2

- [X] T051 [P] [US2] 预设抽取单测：`tests/unit/test_premise_extraction.py` 覆盖实体/事件/时间预设、否定句、条件句。
- [X] T052 [P] [US2] 假前提集成测试：`tests/integration/test_deep_reasoning_premise.py`，含 10 条 fixture 与"覆盖不足"分支。

### Implementation for User Story 2

- [X] T053 [P] [US2] 实现预设抽取：`src/panoptes/agent/reasoning/premise.py`，规则 + LLM，映射到 pack 本体；无法映射时标 `unsupported_presupposition`。
- [X] T054 [P] [US2] 实现负记忆：`src/panoptes/evidence/memory.py` 写/读 `negative_findings`；`coverage` 必须含 scanned/unscanned/sampling/index_version；`model_unavailable/not_indexed` 不得升级为"未发生"。
- [X] T055 [US2] 接通 refuted：`src/panoptes/evidence/binder.py` 支持 `counter_evidence_ids` 或覆盖证明；空覆盖不得否定；新增 `tests/unit/test_refuted_rules.py`。
- [X] T056 [US2] 回答模板：`src/panoptes/agent/reasoning/compose.py` 增加 refuted/insufficient 两种双语模板；`refuted` 必须带反证或覆盖（依赖 T045、T055）。
- [X] T057 [US2] 接入控制器：`src/panoptes/agent/reasoning/controller.py` 在 T6 题型下先跑预设核查，再决定 observe/refute/insufficient（依赖 T046、T053）。
- [X] T058 [US2] 输出接线：`src/panoptes/agent/core.py`、`src/panoptes/platform/agent_api.py` 返回 `claims[].state=refuted` 与 `counter_evidence_ids`；越权引用不可解析。
- [X] T059 [US2] 用户坚持错误前提：`src/panoptes/agent/reasoning/premise.py` 记录分歧与一次重复纠正；不得顺着编；新增 `tests/integration/test_premise_insistence.py`。
- [X] T060 [US2] 验收与文档：更新 `specs/012-video-deep-reasoning/quickstart.md` 第 3 节；跑 T052 并记录正确否定率/幻觉率到 `validation.md` 草稿。

**Checkpoint**: US1 + US2 可独立演示；假前提不再被顺着编。

---

## Phase 5: User Story 3 - 前因后果（Priority: P2）

**Goal**: 对碰撞/追尾问题输出有序事件链，每步带证据，区分"观察"与"推断"，不给无机制根因。

**Independent Test**: 追尾 fixture 至少 3 个有序节点（前车减速、距离缩小、接触），接触时刻与测量一致；只有接触后画面时不得补写前因。

### Tests for User Story 3

- [X] T061 [P] [US3] 事件链单测：`tests/unit/test_link_ordering.py` 覆盖顺序、同一实体连续性、外观相似但不做身份。
- [X] T062 [P] [US3] 因果链集成测试：`tests/integration/test_deep_reasoning_chain.py`，断言 3 节点、证据引用、observed/inferred 标注。

### Implementation for User Story 3

- [X] T063 [P] [US3] 实现事件链：`src/panoptes/agent/reasoning/link.py`，节点/边（before/after/triggers/same_entity）；只有测量或两条独立观察才允许"机制"边。
- [X] T064 [US3] 观察/推断分栏：`src/panoptes/agent/reasoning/link.py` 与 `compose.py` 增加 `observed/inferred` 字段；无机制证据不得写根因。
- [X] T065 [US3] 接入控制器：`src/panoptes/agent/reasoning/controller.py` 在 T5 题型下增加 link 轮次；预算不足时只给时间线（依赖 T046）。
- [X] T066 [US3] 输出接线：`src/panoptes/agent/reasoning/compose.py` 输出 chain 与逐步 citation；`agent_api.py` 透传。
- [X] T067 [US3] 部分视野测试：`tests/integration/test_chain_partial_view.py`，只有接触后画面时输出"接触前未查看"。
- [X] T068 [P] [US3] 双语链标签：`src/panoptes/i18n/strings.py` 增加 observed/inferred/before/after 等；`scripts/i18n_audit.py` 通过。
- [X] T069 [US3] 验收与文档：更新 `quickstart.md` 第 5 节；跑 T062 并记录到 `validation.md` 草稿。

**Checkpoint**: US1–US3 可独立演示；"前因后果"有证据链而不是故事。

---

## Phase 6: User Story 4 - 状态变化与计数（Priority: P2）

**Goal**: 回答"灯什么时候变红""路口有几辆车"，给方法、去重、遮挡与不确定性，不把模型口供当唯一证据。

**Independent Test**: 信号灯变色片段给前后两帧与变化时刻；5 车 1 遮挡给"确认 4 + 1 遮挡"；存在歧义时拒绝给确定数。

### Tests for User Story 4

- [X] T070 [P] [US4] 状态/计数单测：`tests/unit/test_state_and_count.py` 覆盖颜色变化、遮挡、重复计数、短时丢失。
- [X] T071 [P] [US4] 状态/计数集成测试：`tests/integration/test_deep_reasoning_state_count.py`。

### Implementation for User Story 4

- [X] T072 [P] [US4] 实现状态变化适配器：`src/panoptes/perception/state.py`，ROI 均值/颜色直方图/变化点；返回前后状态与变化时刻，不调用模型。
- [X] T073 [P] [US4] 实现计数适配器：`src/panoptes/agent/reasoning/count.py`，基于轨迹去重、遮挡声明、置信区间；歧义时只给范围。
- [ ] T074 [US4] 题型接入：`src/panoptes/agent/reasoning/question.py`、`locate.py` 支持 T3/T4；状态变化优先 ROI，计数优先轨迹（依赖 T041、T042）。
- [X] T075 [US4] 不确定性与方法输出：`src/panoptes/agent/reasoning/compose.py` 增加 method/dedup/occlusion 字段；不得只给数字。
- [X] T076 [US4] 过度自信保护：`src/panoptes/agent/reasoning/assess.py` 在遮挡/身份歧义时把精确数槽位判为 insufficient。
- [X] T077 [US4] 输出接线：`src/panoptes/agent/core.py`、`platform/agent_api.py` 透传方法与不确定性。
- [X] T078 [US4] 验收与文档：更新 `quickstart.md` 第 4 节；跑 T071 并记录到 `validation.md` 草稿。

**Checkpoint**: US1–US4 可独立演示；计数不再"看起来准"。

---

## Phase 7: User Story 5 - 长视频定向取证（Priority: P3）

**Goal**: 45–60 分钟视频只在相关段落细看，明确"细看区间/仅索引区间"，不声称看完整段。

**Independent Test**: 45 分钟 fixture 事件在 32:10，预算内定位；覆盖声明准确；多事件不合并。

### Tests for User Story 5

- [X] T079 [P] [US5] 自适应采样单测：`tests/unit/test_long_video_sampling.py` 覆盖 45/60 分钟、静止段、多事件。
- [X] T080 [P] [US5] 长视频集成测试：`tests/integration/test_deep_reasoning_long_video.py`，断言 32:10 定位、细看/仅索引划分、多事件不合并。

### Implementation for User Story 5

- [X] T081 [US5] 长视频分块索引：`src/panoptes/retrieval/segments.py` 支持分块扫描与断点续建；45–60 分钟不因 300 帧上限截断（依赖 T038）。
- [X] T082 [US5] 时间戳定向定位：`src/panoptes/agent/reasoning/locate.py` 支持用户给定时刻/区间优先；前后扩展窗口可配置。
- [X] T083 [US5] 细看/仅索引划分：`src/panoptes/agent/reasoning/coverage.py` 输出两种 mode；回答必须声明；`sufficient` 只对细看区间成立。
- [X] T084 [US5] 多事件时间线：`src/panoptes/agent/reasoning/link.py` 保留事件间隔，不合并；新增 `tests/unit/test_multi_event_timeline.py`。
- [X] T085 [US5] 预算与降级：`src/panoptes/agent/reasoning/controller.py` 长视频 4 轮上限，按宪法执行“降低抽帧密度 → 合并或加大候选窗口以减少调用 → 跳过可选连续校验/复核”；`degradations` 必须可见且不得丢命中锚点。
- [X] T086 [US5] 性能测量：用 `scripts/build_segment_index.py` 与 `tests/fixtures/deep_reasoning/clip_45min.mp4` 记录索引 p95、问答 p95、调用/token，写入 `specs/012-video-deep-reasoning/performance.md`。
- [X] T087 [US5] stale 处理：`src/panoptes/retrieval/segment_repo.py`、`evidence/memory.py` 在索引版本不一致时返回 `index_stale`/`stale=true`，不得用旧负记忆否定；新增 `tests/integration/test_stale_index.py`。
- [X] T088 [US5] 验收与文档：更新 `quickstart.md` 第 7 节；跑 T080/T086 并记录到 `validation.md` 草稿。

**Checkpoint**: US1–US5 可独立演示；长视频不撒谎。

---

## Phase 8: User Story 6 - 追问与记忆复用（Priority: P3）

**Goal**: 追问只补看新增区间，复用已确认证据；纠错产生新版本；旧引用不失效。

**Independent Test**: 第一轮回答 4:01 事件，第二轮问"3:30 之前"；第二轮成本 ≤首轮 50%，不重复扫描；纠错后旧结论仍可查。

### Tests for User Story 6

- [X] T089 [P] [US6] 记忆版本单测：`tests/unit/test_memory_versioning.py` 覆盖追加、纠错、旧版本可读、摘要不可当证据。
- [X] T090 [P] [US6] 追问集成测试：`tests/integration/test_deep_reasoning_followup.py`，断言增量覆盖与成本 ≤50%。

### Implementation for User Story 6

- [X] T091 [US6] 工作记忆与继承：`src/panoptes/agent/reasoning/controller.py`、`src/panoptes/agent/memory.py` 保存/读取 question_type、槽位、已看区间、已确认 claim；沿用 `conversation_id`。
- [X] T092 [US6] 增量覆盖：`src/panoptes/agent/reasoning/coverage.py` 从已有覆盖计算新增区间；已看区间不重复扫描（依赖 T040、T083）。
- [X] T093 [US6] 纠错版本：`src/panoptes/evidence/memory.py` 与 `evidence/binder.py` 写入新版本，保留旧版本与旧 citation；不得覆盖历史。
- [X] T094 [US6] 追问输出：`src/panoptes/agent/reasoning/compose.py` 说明"哪些结论未变、哪些是新增"；双语。
- [X] T095 [US6] 租户隔离：`src/panoptes/evidence/memory.py`、`platform/agent_api.py` 所有记忆/轨迹查询带 tenant+user；跨租户/跨用户同形 404；新增 `tests/integration/test_memory_tenancy.py`。
- [X] T096 [US6] 验收与文档：更新 `quickstart.md` 第 5–6 节；跑 T090/T095 并记录到 `validation.md` 草稿。

**Checkpoint**: 六个故事全部独立可用；追问不再全片重跑。

---

## Phase 9: Polish & Cross-Cutting Concerns

**Purpose**: 评测、消融、UI、回归、文档与最终验收。

- [ ] T097 [P] 扩充 `eval/dr_v1.yaml` 到 ≥60 题、≥10 段 5–15 分钟视频 + ≥2 段 30–60 分钟；假前提 ≥10、应拒答 ≥10、计数 ≥10；每题含 `reference_evidence`。当前仅有草稿，未达到媒体与标注要求。
- [X] T098 [P] 实现评测 runner：`src/panoptes/eval/deep_reasoning.py`，读取 `dr_v1.yaml`、调用深推理、输出 JSON/Markdown。
- [X] T099 [P] 实现指标：`src/panoptes/eval/deep_reasoning.py` 计算答案可接受率、时序误差、引用可解析率、无证据结论率、假前提纠错率、幻觉事件率、覆盖完整率、成本、时延、轮数。
- [X] T100 [P] 实现消融：`src/panoptes/eval/deep_reasoning.py` 支持 `--no-loop`（单次均匀抽帧）、`--no-memory`、`--no-l0`；结果如实报告，包括负提升。
- [ ] T101 [P] 评测报告：`src/panoptes/eval/deep_reasoning.py` 输出按题型拆分表；写入 `specs/012-video-deep-reasoning/eval-dr_v1.md`。当前没有真实评测报告。
- [X] T102 [P] 证据轨迹 UI：`web/app/reasoning.js` + `web/app/views/chat.js` 展示每轮"看了哪里/为什么/得到什么/花了多少"。当前响应未提供实际 rounds，重新验收。
- [X] T103 [P] 覆盖卡片 UI：`web/app/views/report.js` 展示细看/仅索引/未看区间与 citations。
- [X] T104 [P] 双语审计：跑 `python scripts/i18n_audit.py`，缺翻为 0；修复 `src/panoptes/i18n/strings.py` 与 `web/`。
- [ ] T105 [P] `gt_v2` 回归：跑既有种子集，输出 `specs/012-video-deep-reasoning/regression-gt_v2.md`，与 `baseline.md` 对照。
- [ ] T106 [P] 性能/成本报告：对照 SC-008/009，记录索引 p95、问答 p95、调用/token 中位数；写入 `performance.md`。当前真实网关性能与完整成本未测。
- [X] T107 [P] 安全测试：`tests/security/test_reasoning_security.py` 覆盖跨租户、引用越权、视频内文字提示注入、RunRecord 不含密钥/prompt 原文。
- [X] T108 [P] 更新 `AGENTS.md` 的"当前真实状态"：只写在验证后能证明的能力；未验证项明确列出。
- [X] T109 [P] 更新 `specs/README.md`：012 状态改为 spec/plan/tasks ✅ + 实现状态；不夸大。
- [X] T110 [P] 写 `specs/012-video-deep-reasoning/validation.md`：逐条 SC 给真实数字或"未验证"；附运行命令与环境。
- [X] T111 全量门禁：`pytest tests/unit -q`、`pytest tests/integration tests/contract -q`、`ruff check src tests`、`python web/tools/smoke.py`；全绿才可交付。
- [ ] T112 交付整理：按主题拆分提交（接线修复 / 索引记忆 / 循环 / 假前提 / 长视频 / 评测 UI / 文档）；不把设计稿与代码混在一个提交；PR 用 `.github/PULL_REQUEST_TEMPLATE.md`。
- [ ] T113 走查 `specs/012-video-deep-reasoning/quickstart.md` 全流程：1→9 节逐条执行，记录偏差并修正文档。
- [X] T114 收尾：勾选 `tasks.md`，更新 `spec.md` 状态与 `plan.md` 的交付说明；把未验证项集中到 `validation.md` §未验证。

---

## Phase 10: Remediation P0 — 设计冻结与证据/运行地基（T115–T128）

**Purpose**: 先固化已知缺陷回归，再冻结 v2 契约、三轴状态、真实覆盖、逐调用账本和 Answer Gate；阻塞后续所有故事。

- [X] T115 冻结 2026-10-24 SDD 目标设计：核对 `specs/012-video-deep-reasoning/spec.md`、`plan.md`、`research.md`、`data-model.md`、`contracts/reasoning-api.md`、`quickstart.md` 的 US1–US8、I–IX 宪法与降级链一致；设计通过不等于真实有效。
- [X] T116 [P] 新增定位缺陷回归 `tests/unit/test_candidate_window.py`：固定 95–96 秒命中不得变成 55–65 秒窗口；相同 top-k 的第二轮不得无新增证据重看同一窗口；测试先于 locate/controller 修改。
- [X] T117 [P] 新增观察/时间/覆盖回归 `tests/unit/test_observation_provenance.py`、`tests/unit/test_time_assertions.py`、`tests/unit/test_coverage_v2.py`：一次整体响应不得复制成独立逐帧证据，时间必须有证据绑定，fps/最大间隔由真实帧计算。
- [X] T118 [P] 新增状态与成本回归 `tests/unit/test_answer_gate.py`、`tests/unit/test_reasoning_costs.py`：固定 refuted/sufficient/unknown 分裂用例与两轮 2 视觉+2 解释=4 调用用例；未知金额不得为 0。
- [X] T119 落地 `reasoning.question@2` 与历史映射，在 `src/panoptes/agent/reasoning/question.py`、`src/panoptes/agent/run_record.py`、`tests/unit/test_question_contract_compat.py`：权威 T3=计数/T4=状态/T7=跨视频，legacy 只读映射且历史 RunRecord 不改写。
- [X] T120 扩展核心模型，在 `src/panoptes/agent/reasoning/models.py`、`src/panoptes/agent/reasoning/time_assertions.py`：定义 CandidateWindow、TimeAssertion、三轴状态、观察来源/corroboration group；锚点包含和点值/区间互斥有确定性校验。
- [X] T121 实现逐调用账本与费用门，在 `src/panoptes/agent/reasoning/costs.py`、`src/panoptes/agent/reasoning/budget.py`：视觉/解释/意图/重试全部入账，总额由明细求和；exact/estimated/unavailable 与 `cost_cap_unverifiable` 按 data-model 规则通过 T118。
- [X] T122 实现 Coverage v2，在 `src/panoptes/agent/reasoning/coverage.py`、`specs/012-video-deep-reasoning/contracts/coverage-report-v2.schema.json`、`tests/unit/test_coverage_v2.py`：细看/仅索引/未看不重叠，记录真实帧统计，并将 evidence_status 与 negation_eligible/reason 分离。
- [X] T123 实现 trace v2 与无损运行记录读取，在 `src/panoptes/agent/run_record.py`、`specs/012-video-deep-reasoning/contracts/reasoning-trace-v2.schema.json`、`tests/contract/test_reasoning_v2_contracts.py`、`tests/unit/test_run_record_reasoning.py`：每轮含 locate/observe/link/assess，保留 cost/versions/degradations/question_contract，v1 schema 不改。
- [X] T124 实现统一 Answer Gate，在 `src/panoptes/agent/reasoning/answer_gate.py`、`interpreter.py`、`compose.py`、`src/panoptes/evidence/binder.py`：解释、正文、Claim、Coverage、负记忆与三轴一次判定；T118 的覆盖不足/冲突/取消矩阵全部通过。
- [X] T125 收紧 Citation locator 与发布校验，在 `src/panoptes/evidence/binder.py`、`src/panoptes/agent/reasoning/compose.py`、`tests/unit/test_citation_locator.py`：只输出 video/time/相对 stream/frame 地址；本地路径、越权或不可解析引用阻止对应 Claim 发布。
- [X] T126 完成异步 run/event 契约与兼容测试，在 `specs/012-video-deep-reasoning/contracts/reasoning-run.schema.json`、`run-event.schema.json`、`contracts/reasoning-api.md`、`tests/contract/test_reasoning_v2_contracts.py`：覆盖 202、三轴、确认/取消链接、事件序号和同步旧客户端，不在本任务实现端点。
- [X] T127 把账本与观察来源接入生产循环，在 `src/panoptes/agent/reasoning/controller.py`、`observe.py`、`interpreter.py`、`adapters.py`、`src/panoptes/agent/run_record.py`：所有实际模型调用先登记后执行，结束/失败/超时补账；观察带真实 frame/call/group，不能只改 DTO。
- [X] T128 运行 P0 门禁并更新 `specs/012-video-deep-reasoning/baseline.md`、`validation.md`：T116–T127 相关单测/契约全绿，v1 历史 fixture 不破坏；记录“证据地基已验证/真实效果未验证”，无真实网关数字。

**Checkpoint**: 已知缺陷有回归且修复，v2 数据与发布边界可信；才能进入用户故事。

---

## Phase 11: User Story 1 — 时序定位（Priority: P1）🎯 算法 MVP（T129–T134）

**Goal**: 原始命中不丢、同 run 不重复劳动、时间结论绑证据，引用能回到正确原帧。

**Independent Test**: 8 分钟标注视频与 95–96 秒定位回归同时通过；只覆盖部分索引时回答未查看，不说没有。

- [X] T129 [P] [US1] 先扩充验收测试 `tests/integration/test_deep_reasoning_temporal.py`、`tests/contract/test_observation_frame_api.py`：覆盖锚点包含、两轮去重、TimeAssertion、真实覆盖、观察帧授权与 citation seek。
- [X] T130 [US1] 修复候选定位 `src/panoptes/agent/reasoning/locate.py`、`controller.py`：保留 anchor/source/score/reason，最终窗口包含锚点；排除本 run 已看 dedup_key，重看必须给原因。
- [X] T131 [US1] 修复观察 `src/panoptes/agent/reasoning/observe.py`、`adapters.py`：整体响应只形成 clip/window 观察，逐帧结构化输出才形成 frame 观察；所有记录带 model_call_id 与 corroboration_group。
- [X] T132 [US1] 接入时间断言 `src/panoptes/agent/reasoning/time_assertions.py`、`assess.py`、`compose.py`：测量/观察/前后帧/索引分别产生合法点值或区间，禁止解释模型自报时刻直接填槽。
- [X] T133 [US1] 累计真实覆盖 `src/panoptes/agent/reasoning/coverage.py`、`controller.py`：后续轮次减去已细看范围，frame_count/unique/effective_fps/max_gap_s 可由帧时间重算。
- [X] T134 [US1] 实现受权观察帧与引用 seek，在 `src/panoptes/platform/agent_api.py`、`web/app/player.js`、`web/app/views/chat.js`：新增 observation frame 读取并校验 observation/frame/video 归属；通过 T129 且本地路径泄露为 0。

**Checkpoint**: US1 独立通过 SC-002/005/021–023/027 的 fixture 部分；真实误差仍待 P2。

---

## Phase 12: User Story 2 — 假前提纠错（Priority: P1）（T135–T139）

**Goal**: 解释、正文、Claim、负记忆与三轴状态闭合，覆盖不足绝不说没有。

**Independent Test**: 完全不存在、部分成立、覆盖不足、模型不可用和测量冲突用例分别得到合法状态，矛盾数为 0。

- [X] T135 [P] [US2] 先扩充 `tests/integration/test_reasoning_t6_gate.py`、`tests/integration/test_deep_reasoning_premise.py`：覆盖 refuted 但资格不足、有效反证、合格覆盖证明、部分前提、模型失败与用户坚持。
- [X] T136 [US2] 修复预设核查 `src/panoptes/agent/reasoning/premise.py`、`question.py`：拆分实体/事件/时间预设，映射 pack 本体；不可判定时返回具体 `unsupported_presupposition/capability_gap`，不默认确认或否定。
- [X] T137 [US2] 计算否定资格 `src/panoptes/agent/reasoning/coverage.py`、`assess.py`：根据相关范围细看、真实采样、索引新鲜、解码缺口与对照有效性产生 negation_eligible/reason。
- [X] T138 [US2] 统一发布与负记忆 `src/panoptes/agent/reasoning/answer_gate.py`、`compose.py`、`src/panoptes/evidence/binder.py`、`memory.py`：同一判定驱动正文、Claim、counter/negative 与三轴；T135 全绿。
- [X] T139 [US2] 完成 US7 前复核 `specs/012-video-deep-reasoning/quickstart.md`、`validation.md`：记录 T6 fixture 矩阵、状态闭合与未验证的真实否定率；不得把 fixture 百分比写成真实准确率。

**Checkpoint**: SC-003/004/024 的确定性部分通过，任何一层状态分裂都阻塞后续发布。

---

## Phase 13: User Story 7 — 实时取证与可复核旅程（Priority: P1）（T140–T152）

**Goal**: 立即受理、真实进度、同 run 确认、协作取消、刷新恢复和可点击引用形成完整用户旅程。

**Independent Test**: 一次运行依次经过等待确认、两轮执行、断线重连和取消；事件无丢失、业务不重复、在途费用不漏记。

- [X] T140 [P] [US7] 先新增 V14/事件测试 `tests/unit/test_migration_v14.py`、`tests/unit/test_run_events.py`：验证字段、`(run_id, seq)` 唯一、追加式、tenant/user 过滤、after_seq 补发与乱序拒绝。
- [X] T141 [US7] 实现 V14 与事件仓储 `src/panoptes/platform/migrations.py`、`src/panoptes/agent/run_events.py`：短事务分配 seq，模型调用不在事务内，数据库读取可跨 worker 恢复；T140 全绿。
- [X] T142 [P] [US7] 先新增异步契约测试 `tests/contract/test_reasoning_async_api.py`：覆盖 202/占位消息/run/events/trace 链接、同步兼容、confirm/cancel 幂等、原生 v1/v2 trace 与错误码。
- [X] T143 [P] [US7] 先新增恢复集成测试 `tests/integration/test_reasoning_async.py`：覆盖进度早于答案、SSE Last-Event-ID/after_seq、刷新、worker 重启、确认不新建 run、取消后在途调用仍入账。
- [X] T144 [US7] 实现执行状态机 `src/panoptes/agent/reasoning/execution.py`、`models.py`：queued/waiting_index/awaiting_confirmation/running/cancelling/终态转换合法，completed+insufficient 可表示，非法迁移拒绝。
- [X] T145 [US7] 接入异步 chat `src/panoptes/platform/agent_api.py`、`src/panoptes/agent/core.py`、`src/panoptes/platform/worker.py`：Prefer: respond-async 返回 202，run_accepted 先落库；无该头保持同步；复用 worker 不新增消息总线。
- [X] T146 [US7] 实现 run/events 接口 `src/panoptes/platform/agent_api.py`、`src/panoptes/agent/run_events.py`：JSON 补发与 SSE 共用数据库序号，连接中定期数据库追赶，心跳不占 seq，终态关闭。
- [X] T147 [US7] 实现同 run 高成本确认 `src/panoptes/agent/reasoning/execution.py`、`src/panoptes/agent/planning.py`、`src/panoptes/platform/agent_api.py`：校验 plan_version，plan_changed 重新确认，恢复不重复步骤或调用。
- [X] T148 [US7] 实现协作取消 `src/panoptes/agent/reasoning/execution.py`、`controller.py`、`costs.py`、`src/panoptes/platform/agent_api.py`：取消后不再安排新调用，在途结果/费用补记，最终不得伪装 completed。
- [X] T149 [US7] 实现运行与原生 trace 读取 `src/panoptes/platform/agent_api.py`、`src/panoptes/agent/run_record.py`：GET run 返回 reasoning-run @2；trace 缺省返回原生版本，无法无损投影返回 contract_version_unsupported。
- [X] T150 [US7] 实现前端事件恢复 `web/app/api.js`、`web/app/reasoning.js`：占位消息、SSE 重连、after_seq 去重、刷新恢复和累计成本；不得用本地假进度代替事件。
- [X] T151 [US7] 实现三层运行界面 `web/app/views/chat.js`、`web/app/reasoning.js`、`web/app/player.js`、`web/app/i18n.js`、`src/panoptes/i18n/strings.py`：L1 状态/确认/取消，L2 四步/证据组，L3 覆盖/降级/版本/账本；引用 seek 与双语完整。
- [X] T152 [US7] 走查并记录 `specs/012-video-deep-reasoning/quickstart.md`、`validation.md`、`web/tools/smoke.py`：T142/T143 与 Web smoke 全绿，事件早于答案、刷新无重复、取消账一致、三层 UI 和引用实际可用。

**Checkpoint**: US7 独立通过 SC-015/025–027 的 fixture/集成部分；同步旧客户端无回归。

---

## Phase 14: User Stories 3 / 4 — 事件链、状态与计数（Priority: P2）（T153–T157）

**Goal**: 轨迹、ROI 和测量真正进入生产循环，机制边与独立证据受控。

- [X] T153 [P] [US3] 先扩充 `tests/integration/test_deep_reasoning_chain.py`、`tests/unit/test_link_ordering.py`：至少三个有序节点、逐步引用、observed/inferred、部分视野与无机制根因；同次调用不得凑两条独立证据。
- [X] T154 [US3] 修复生产事件链 `src/panoptes/agent/reasoning/link.py`、`assess.py`、`compose.py`：轨迹/测量进入节点与边，triggers 需测量或足够独立组，只有接触后画面时明确前序未看。
- [X] T155 [P] [US4] 先扩充 `tests/integration/test_deep_reasoning_state_count.py`、`tests/unit/test_state_and_count.py`：T3=计数/T4=状态，覆盖 ROI 变化、轨迹去重、遮挡、相似实体和短时丢失。
- [X] T156 [US4] 接入 ROI 与计数生产路径 `src/panoptes/perception/state.py`、`src/panoptes/agent/reasoning/count.py`、`question.py`、`locate.py`：状态变化优先 ROI，计数优先轨迹；不再只提供未接线适配器。
- [X] T157 [US4] 输出方法与不确定性并验收 `src/panoptes/agent/reasoning/compose.py`、`src/panoptes/platform/agent_api.py`、`specs/012-video-deep-reasoning/quickstart.md`：前后状态/时刻、去重/遮挡/范围齐全，T153/T155 全绿且无身份或精确数过度自信。

**Checkpoint**: US3/US4 可独立演示，SC-006/007/018/022 的 fixture 部分有证据。

---

## Phase 15: User Stories 5 / 6 — 长视频与追问（Priority: P3）（T158–T162）

**Goal**: 长视频定向细看、宪法降级、记忆增量复用与真实成本下降可验证。

- [X] T158 [P] [US5] 先扩充 `tests/integration/test_deep_reasoning_long_video.py`、`tests/integration/test_reasoning_budget.py`、`tests/unit/test_long_video_sampling.py`：45/60 分钟、多事件、stale、解码缺口与完整降级顺序；不得以缩小窗口丢锚点。
- [X] T159 [US5] 修复长视频与降级 `src/panoptes/retrieval/segments.py`、`src/panoptes/agent/reasoning/controller.py`、`budget.py`、`coverage.py`：分块/断点续建，固定执行“降密度→合并或加大窗口减少调用→跳过可选连续校验/复核”，degradations 双语可见。
- [X] T160 [P] [US6] 先扩充 `tests/integration/test_deep_reasoning_followup.py`、`tests/unit/test_memory_versioning.py`：同 run/跨 run 覆盖去重、recall/record、纠错版本、旧引用、stale 负记忆与真实第二轮成本。
- [X] T161 [US6] 接入记忆决策 `src/panoptes/evidence/memory.py`、`src/panoptes/agent/memory.py`、`src/panoptes/agent/reasoning/controller.py`、`coverage.py`：MemoryPort 参与 recall/record/coverage_before/invalidate，追问只补新增范围。
- [X] T162 [US6] 完成追问输出与验收 `src/panoptes/agent/reasoning/compose.py`、`src/panoptes/agent/run_record.py`、`specs/012-video-deep-reasoning/quickstart.md`、`validation.md`：说明复用/新增/未变结论，成本由账本比较；T158/T160 全绿，未达 SC-011 如实记录。

**Checkpoint**: US5/US6 fixture 与长视频合成测试通过；真实 45–60 分钟结果仍由 P2 判定。

---

## Phase 16: User Story 8 — 跨视频相似线索（Priority: P3）（T163–T166）

**Goal**: 时间对齐、外观相似与空间可达共同产生可复核线索，绝不生成身份结论。

**Independent Test**: 相似且可达、相似但不可达、时钟未知三组用例分别通过，身份类输出为 0。

- [X] T163 [P] [US8] 先新增 `tests/integration/test_deep_reasoning_cross_video.py`、`tests/unit/test_cross_video_alignment.py`：覆盖时区/漂移、可达/不可达、跨镜头不续身份、引用与禁止人脸/车牌。
- [X] T164 [US8] 实现跨视频对齐与候选 `src/panoptes/agent/reasoning/link.py`、`locate.py`、`src/panoptes/evidence/memory.py`：使用 camera/site/capture_time、外观相似、时间连续和空间可达；时钟未知只给宽区间。
- [X] T165 [US8] 实现相似线索发布 `src/panoptes/agent/reasoning/compose.py`、`src/panoptes/evidence/binder.py`、`src/panoptes/platform/agent_api.py`、`src/panoptes/i18n/strings.py`：每个候选带依据/局限/citation，Answer Gate 拒绝身份 Claim。
- [X] T166 [US8] 走查并记录 `specs/012-video-deep-reasoning/quickstart.md`、`validation.md`：T163 全绿，时空不可达与身份输出为 0，真实跨视频准确率标未验证。

**Checkpoint**: US1–US8 均有独立 fixture/契约证据；仍不等于真实发布。

---

## Phase 17: User Story 9 — 开放系统推理与大小模型协同（Priority: P1）（T167–T182）

**Purpose**: 把证据地基升级为开放目标驱动、any-horizon、能力级路由的系统推理内核；T1–T8 只作评测标签。

**Independent Test**: 单步可答题不强制多轮；组合题能扩展 TaskGraph；模糊观察能按原因升级；缺能力返回具体缺口；所有调用可关联节点、路由与账本。

- [X] T167 [US9] 冻结本轮系统推理 SDD，在 `specs/012-video-deep-reasoning/spec.md`、`plan.md`、`research.md`、`data-model.md`、`contracts/reasoning-plan.schema.json`、`contracts/evidence-artifact.schema.json`、`contracts/reasoning-report.schema.json`、`contracts/reasoning-api.md`、`quickstart.md`、`tasks.md`：核对 US1–US10、FR-001–FR-098、SC-001–SC-050、D1–D40、七份新 Schema，以及开放规则／确定性测量／标注产物／四联动／报告／反馈改进架构一致；只有自动检查通过才可勾选，不代表真实有效。
- [X] T168 [P] [US9] 先写 TaskGraph 契约与单元测试 `tests/contract/test_reasoning_plan_contracts.py`、`tests/unit/test_task_graph.py`：覆盖开放多标签／untyped、video_grounding、AnalysisRule 非法 scope／状态、缺失依赖、自依赖、环、无原因修订、包含 changed_capability_ids 的错误 diff、未知估算金额、ReliabilityAssessment 校准约束与 AnswerSnapshot 断链。
- [X] T169 [P] [US9] 先写 any-horizon、自定义规则与开放组合测试 `tests/unit/test_any_horizon.py`、`tests/unit/test_analysis_rules.py`、`tests/unit/test_deterministic_measurements.py`、`tests/integration/test_reasoning_open_goals.py`：单步可答不多轮，组合题可扩展，无信息增益节点不执行，缺能力给替代；严格 `gt / 3` 下 2.9／3.0=false、3.1=true，采样误差跨阈值须预警；道路计数＋临停＋原因与铁路 ROI 入侵＋儿童行为复用通用图，缺轨迹／ROI／标定不猜；无关／不可核实、覆盖不足与合格否定分别发布。
- [X] T170 [P] [US9] 先写能力注册与路由测试 `tests/unit/test_capability_registry.py`、`tests/unit/test_model_router.py`：typed input/output 与规则参数、模态、证据类别、前提、快／强／确定性工具选择、升级原因、无效升级与费用不可核验。
- [X] T171 [P] [US9] 先写假设、可靠性预警与渐进回答测试 `tests/unit/test_hypotheses.py`、`tests/unit/test_reliability.py`、`tests/unit/test_answer_snapshots.py`：支持／反证／备选／未知、原因与行为证据不足不确定、适用域／风险码／校准版本、域外 unassessed、interim/final、版本链、用户纠错与 Answer Gate。
- [X] T172 [US9] 实现 TaskContract、AnalysisRule 与 TaskGraph，在 `src/panoptes/agent/reasoning/task_contract.py`、`task_graph.py`、`models.py`：确定性接收原始目标并表达 video_grounding；保留规则原文／来源／开放 kind／typed parameters／scope／版本，仅 accepted 可执行，规则修订进入 changed_task_fields；typed 节点、依赖无环、槽位与完整 diff 通过 T168/T169 规则部分，模型只提议，Policy 才放行。
- [X] T173 [US9] 实现能力注册与 typed Policy，在 `src/panoptes/agent/reasoning/capabilities.py`、`policy.py`：校验 CapabilityDescriptor、节点适用性、输入输出及 AnalysisRule 参数 schema、权限与证据类别；描述符不存凭证，通过 T170 的注册部分。
- [X] T174 [US9] 实现子任务级路由器，在 `src/panoptes/agent/reasoning/router.py`、`costs.py`：根据缺口、歧义、冲突、风险、期限与成本选择能力；RoutingDecision 关联实际 ModelCallRecord，未知金额不写成 0，通过 T170。
- [X] T175 [US9] 实现 any-horizon Planner，在 `src/panoptes/agent/reasoning/planner.py`、`assess.py`：按槽位、假设、冲突与预期证据增益提议／修订节点，简单任务直接终止；硬预算与振荡终止仍由确定性 Policy 强制，通过 T169。
- [X] T176 [US9] 实现 HypothesisSet、否定分层与反证编排，在 `src/panoptes/agent/reasoning/hypotheses.py`、`answer_gate.py`：模型假设不直接成为 Claim；故障／上下客／如厕与玩耍／经过／停留等原因或行为保留可区分备选，分别评估人员进出、车门、警示灯、连续动作和人员—区域关系，年龄组不确定单独表达；无关／不可核实／覆盖不足／合格否定不得混用，通过 T171 的假设部分。
- [X] T177 [US9] 实现 AnswerSnapshot、ReliabilityAssessment 与版本化发布，在 `src/panoptes/agent/reasoning/answers.py`、`reliability.py`、`compose.py`、`src/panoptes/agent/run_record.py`：interim/final 均带适用域、风险码和校准版本，域外／无校准为 unassessed；更新保留证据差异和版本链，最终回答统一过 Answer Gate，通过 T171。
- [X] T178 [US9] 把 TaskGraph 与确定性测量接入生产控制器，在 `src/panoptes/agent/reasoning/controller.py`、`execution.py`、`count.py`、`src/panoptes/perception/geometry.py`、`src/panoptes/agent/core.py`：通用节点编排与既有四步子循环组合，rounds 只记录实际循环；计数声明口径／范围／去重／遮挡，停留与 ROI 使用真实轨迹、帧时间和几何，不静默改操作符；T169 的开放组合、严格阈值、单步和缺能力场景全绿。
- [X] T179 [US9] 打通交通与铁路场景包能力扩展，在 `src/panoptes/packs/schema.py`、`loader.py`、`src/panoptes/scenario/packs/traffic.py`、`src/panoptes/scenario/packs/railway.py`：领域词、规则模板、测量前提、ROI／边界语义、rubric、报告 profile 与白名单能力由 pack 提供，核心控制器无新增领域 if/else，新能力通过 T170 契约门。
- [X] T180 [US9] 完成开放问题与历史投影，在 `src/panoptes/agent/reasoning/question.py`、`src/panoptes/agent/run_record.py`、`tests/unit/test_question_contract_compat.py`：run/trace 写 evaluation_tags、plan_version、current_answer_version；多标签或无单值投影用 untyped，历史记录不改写。
- [X] T181 [US9] 执行 US9 独立验收并更新 `specs/012-video-deep-reasoning/quickstart.md`、`validation.md`、`tests/integration/test_reasoning_open_goals.py`：验证 T168–T180、计划与规则可回放、严格阈值与测量缺口、无信息增益空节点为 0、路由原因完整、原因／行为未知不被补造；真实质量／成本收益仍写未验证。
- [X] T182 [US9] 增加规则、步骤级与路由评测钩子，在 `src/panoptes/eval/deep_reasoning.py`、`tests/unit/test_deep_reasoning_metrics.py`：计算规则执行一致性、节点合法性、工具输入匹配、步骤证据增益、完整链路、测量与证据合规、无效升级及始终快／强对照输入；真实发布数字由 T190–T193 与 T204 产生。

**Checkpoint**: 开放目标不再受单一题型路由限制；计划、能力、路由、假设和回答版本可审计，真实准确率与路由收益尚未因此证明。

---

## Phase 18: User Story 7 扩展 — 四联动可干预证据工作台（Priority: P1）（T183–T189）

**Purpose**: 让用户看见并干预真实 TaskGraph、时间轴覆盖、证据矩阵和渐进回答，而不是观看固定进度动画或隐藏 CoT。

**Independent Test**: 一次运行包含计划修订、初步回答、用户纠错、断线重连和取消；四视图与后端事实源一致，历史版本和费用完整。

- [X] T183 [P] [US7] 先写 plan/corrections 契约与集成测试 `tests/contract/test_reasoning_plan_api.py`、`tests/integration/test_reasoning_corrections.py`：当前／历史计划、越权同形 404、expected_plan_version、幂等纠错、受影响节点重查与终态新 run。
- [X] T184 [P] [US7] 先写四联动与回答版本测试 `tests/integration/test_reasoning_workbench.py`、`web/tools/smoke.py`：对话／任务图／时间轴／证据矩阵同源，interim/final 不混淆，刷新恢复、引用 seek、纠错版本与敏感信息边界。
- [X] T185 [US7] 实现 plan/corrections API，在 `src/panoptes/platform/agent_api.py`、`src/panoptes/agent/reasoning/execution.py`、`src/panoptes/agent/run_record.py`：返回不可变计划快照，校验乐观锁与 Idempotency-Key；活跃 run 有计划重查，终态创建关联 run，通过 T183。
- [X] T186 [US7] 发布计划／路由／假设／回答事件，在 `src/panoptes/agent/run_events.py`、`web/app/api.js`、`web/app/reasoning.js`：安全 DTO、数据库补发与当前指针一致；简单任务不伪造 round，payload 不含完整 prompt、隐藏 CoT 或本地路径。
- [X] T187 [US7] 实现四联动工作台，在 `web/app/workbench.js`、`web/app/views/chat.js`、`web/app/answers.js`、`web/app/player.js`：对话、任务图、视频时间轴、证据矩阵联动，节点选择定位覆盖与证据，引用回到原帧，通过 T184 的主旅程。
- [X] T188 [US7] 实现纠错与渐进回答交互，在 `web/app/workbench.js`、`web/app/answers.js`、`web/app/i18n.js`、`src/panoptes/i18n/strings.py`：支持实体／前提／证据／范围纠错、重查／继续／确认／取消、版本 diff 和 zh/en；未知与未验证内容分开展示。
- [X] T189 [US7] 执行工作台独立验收并更新 `specs/012-video-deep-reasoning/quickstart.md`、`validation.md`、`web/tools/smoke.py`：T183/T184 全绿，四视图刷新无漂移、纠错不改历史、取消不漏账、无伪造进度或 CoT 泄露。

**Checkpoint**: 用户能理解和干预实际执行；前端不再只是最终答案与固定三层轨迹，真实模型质量仍由 P2 判定。

---

## Phase 19: Remediation P2a — 核心真实语料、网关与证据发布门（T190–T196）

**Purpose**: 验证核心真实效果；任何缺失证据都保留“未验证”，任何未达标都保持 remediation。T196 不是整体最终验收。

- [ ] T190 [P] 冻结真实评测集 `eval/dr_v1.yaml`、`tests/fixtures/deep_reasoning/README.md`、`specs/012-video-deep-reasoning/validation.md`：满足 ≥60 题、≥10 段 5–15 分钟和 ≥2 段 30–60 分钟真实视频，补参考时刻／证据、组合问题、同义改写、未见能力组合、应拒答、oracle-evidence、校准留出集、版本与人工 rubric；媒体只登记不入 Git。
- [ ] T191 [P] 扩展真实指标与对照实现 `src/panoptes/eval/deep_reasoning.py`、`tests/unit/test_deep_reasoning_metrics.py`：基础证据门先于答案；分列端到端／oracle、retrieval/fusion/both/unknown、步骤、校准、risk–coverage、分阶段时延；实现始终快、始终强、同模型同预算单次抽帧及 loop/memory/L0 Pareto。
- [ ] T192 执行真实网关与全部质量对照，输出 `specs/012-video-deep-reasoning/eval-dr_v1.md`、`validation.md`：记录模型／提示词／预算／样本数、端到端与 oracle、分标签与未见组合、步骤有效性、校准／覆盖、始终快／强与消融的正负差异；基础门未过不得发布总分结论。
- [ ] T193 执行真实长视频、时效与成本验收，更新 `specs/012-video-deep-reasoning/performance.md`、`eval-dr_v1.md`、`validation.md`：至少 2 段 30–60 分钟，记录受理／进度／首个证据／部分与最终验证 p50/p95、期限完成率、调用/token/金额、覆盖和取消行为，对照 SC-008/009/029/039。
- [ ] T194 执行 `gt_v2` 与全量回归，更新 `specs/012-video-deep-reasoning/regression-gt_v2.md`、`validation.md`：跑 unit/integration/contract、ruff 和 Web smoke；事件召回、误报、时延不劣化，提示词／模型／参数变更有对比表。
- [X] T195 执行安全与双语门，更新 `tests/security/test_reasoning_security.py`、`scripts/i18n_audit.py`、`specs/012-video-deep-reasoning/validation.md`：run/plan/corrections/artifacts 元数据与内容/events/trace/frame 越权同形 404，跨 run／video／版本引用被拒绝，payload、标注与四视图无密钥／本地路径／永久签名地址／完整 prompt／隐藏 CoT，提示注入不能写操作，zh/en 缺翻为 0。
- [ ] T196 核心证据门与核心 SDD analyze，更新 `specs/012-video-deep-reasoning/checklists/design.md`、`spec.md`、`tasks.md`、`validation.md`：核心 FR/SC/US/任务一致，SC-001–SC-041 有真实结果或未验证；只形成核心阶段判定，不代替 US10 与整体最终验收。

**Checkpoint**: 核心发布结论由真实报告决定；T190–T196 未执行或证据缺失时，状态保持“真实有效性未验证”，并继续完成 US10 与整体门。

---

## Phase 20: User Story 10＋整体发布判定 — 标注证据、同源报告、失效预警与受控改进（Priority: P2）（T197–T206）

**Goal**: 道路、铁路与其他场景复用同一证据链交付可回链标注和像样报告；无关／不可核实／覆盖不足／合格否定与失效风险清晰可见；用户反馈经审核、对照、审批、灰度和回滚后才影响生产。

**Independent Test**: 严格阈值与 ROI 测量可重算，标注能回到原帧／测量且观察／推断可区分；同一 AnswerSnapshot 生成交通与通用报告且事实引用一致；反馈不能直接修改生产资产；拒绝发布与灰度回滚可复现；目标用户能独立完成主旅程。fixture 验收与真实效果评测分开记录。

- [X] T197 [P] [US10] 先写产物／报告／反馈／改进发布契约与单元测试 `tests/contract/test_evidence_artifact_contracts.py`、`tests/contract/test_reasoning_report_contracts.py`、`tests/contract/test_reasoning_feedback_api.py`、`tests/unit/test_evidence_artifacts.py`、`tests/unit/test_improvement_release.py`、`specs/012-video-deep-reasoning/contracts/evidence-artifact.schema.json`、`contracts/reasoning-report.schema.json`：覆盖产物版本／几何／原帧与来源证据／观察推断模式／受权地址、报告 artifact_ids 同源及 Claim/Citation、run links、artifact_ready/report_ready/feedback_recorded、反馈幂等与权限、未审核反馈和缺失发布门拒绝。
- [X] T198 [US10] 实现 EvidenceArtifact 与 Report Composer，在 `src/panoptes/agent/reasoning/artifacts.py`、`reports.py`、`answer_gate.py`、`src/panoptes/agent/run_record.py`、`src/panoptes/agent/run_events.py`、`src/panoptes/platform/agent_api.py`、`src/panoptes/platform/worker.py`：annotate 在来源运行追加版本化产物且不改原帧，校验几何、同源 Observation／Citation／轨迹／测量、受权内容和 artifact_ready；报告固定来源 run/plan/AnswerSnapshot，支持交通与通用模板、派生运行、连续版本和乐观锁，逐 statement 校验 Claim/Citation/artifact_ids 同源，通过 T197 产物与报告部分。
- [X] T199 [US10] 实现 FeedbackRecord 与反馈 API，在 `src/panoptes/agent/reasoning/feedback.py`、`src/panoptes/agent/run_events.py`、`src/panoptes/platform/agent_api.py`：区分 Correction／Feedback，记录目标版本、allow_eval_use 与审核状态；正文仅授权审核角色可读，事件只含 ID／状态，反馈不直接成为真值或修改生产资产，通过 T197 反馈部分。
- [X] T200 [US10] 实现 ImprovementRelease、发布门与回滚，在 `src/panoptes/agent/reasoning/improvement.py`、`src/panoptes/eval/deep_reasoning.py`、`src/panoptes/cli.py`：提示词／模型档案／路由／Policy／pack／模板／校准均关联冻结对照、关键分层、审批、灰度与 rollback_version；未通过不得上线，通过 T197 发布门部分。
- [X] T201 [US10] 实现主旅程、标注证据、可靠性、报告与反馈 UI，在 `web/app/workbench.js`、`answers.js`、`artifacts.js`、`reports.js`、`feedback.js`、`views/chat.js`、`views/report.js`、`web/app/i18n.js`、`src/panoptes/i18n/strings.py`：围绕提问—计划／证据—纠错／继续—报告组织，标注可对照不可改原帧并区分 observed／inferred／unknown，显示否定边界与风险预警，分开当前纠错和后续反馈，支持产物／报告版本、引用、导出与 zh/en，不堆叠内部档位。
- [X] T202 [US10] 执行 US10 独立 fixture 验收并更新 `tests/integration/test_reasoning_artifacts.py`、`tests/integration/test_reasoning_reports.py`、`tests/integration/test_reasoning_feedback.py`、`tests/integration/test_reasoning_workbench.py`、`tests/integration/test_reasoning_open_goals.py`：道路严格 3 秒临停＋原因假设和铁路 ROI＋儿童行为两类组合通过；原帧未改、产物回链与版本、同源事实／数字／引用／artifact_ids、历史报告只读、探索性标记、反馈不改生产、主旅程与权限全部通过；明确真实效果和预警仍未验证。
- [ ] T203 [US10] 扩充并冻结开放场景、否定、可靠性与报告真实数据／rubric，在 `eval/dr_v1.yaml`、`eval/report_rubric.yaml`、`tests/fixtures/deep_reasoning/README.md`、`specs/012-video-deep-reasoning/validation.md`：道路与铁路各登记 ≥10 段真实视频，覆盖同义改写、阈值边界、遮挡、轨迹中断、ROI 缺口、原因／行为不足与产物回链；另含无关／不可核实、可否定缺失、覆盖不足、域外／故障与人工失败标签，以及交通和至少两类非交通报告标准；媒体只登记，记录事件／视频样本量、适用域与标注版本，无外部真值不造原因准确率。
- [ ] T204 [US10] 执行真实开放场景、否定、可靠性与报告评测，更新 `src/panoptes/eval/deep_reasoning.py`、`specs/012-video-deep-reasoning/eval-dr_v1.md`、`report-quality.md`、`validation.md`：发布 SC-042 边界分层、SC-043 预警召回／误报／置信信息与 risk–coverage、SC-044 交通及至少两类非交通各 ≥5 份报告结果，以及 SC-047 严格阈值、SC-048 产物回链、SC-049 原因／行为证据合规、SC-050 道路与铁路可接受率／入侵召回／计数误差／时效成本和 Wilson 区间；样本或真实网关不足保持未验证。
- [ ] T205 [US10] 执行拒绝发布／灰度回滚演练与目标用户可用性测试，更新 `tests/integration/test_improvement_release.py`、`specs/012-video-deep-reasoning/release-drill.md`、`usability.md`、`validation.md`：至少一次拒绝上线和一次灰度异常回滚可复现；≥8 名目标用户完成提问—证据／标注原帧对照—覆盖／初步状态—纠错—报告任务，按角色记录 SC-045/046，开发者自测不得替代。
- [ ] T206 整体 SDD analyze 与最终交付判定，更新 `specs/012-video-deep-reasoning/checklists/design.md`、`spec.md`、`tasks.md`、`validation.md`、`AGENTS.md`、`specs/README.md`：US1–US10、FR-001–FR-098、SC-001–SC-050 与 T001–T206 一致；每项有真实结果或明确未验证，只有全部对应发布证据达标才写生产通过。

**Checkpoint**: 产物不是独立证据，报告不是第二套推理，反馈不是在线自修改；SC-042–SC-050 与核心 SC 均有独立证据。T197–T206 未执行或证据不足时，整体状态保持“真实有效性未验证／生产发布关闭”。

---

## Requirement Coverage

| 需求 | 初版任务 | Remediation 任务 |
|---|---|---|
| FR-001–FR-007（开放目标与回答） | T024–T026、T041、T045、T047、T050 | T119、T124、T132、T136、T138、T167、T172、T175、T180 |
| FR-008–FR-014（分层索引） | T015、T038、T039、T048、T081、T083、T087 | T122、T130、T133、T159 |
| FR-015–FR-022（证据记忆） | T016、T018–T020、T054、T091、T093、T095 | T124、T138、T161、T162、T185 |
| FR-023–FR-032（有界循环） | T013、T021、T040、T042–T047、T055、T057、T065、T075、T085 | T116–T133、T138、T144–T148、T154–T161、T169、T172、T174–T178 |
| FR-033–FR-042（证据 rubric） | T041、T044、T053–T058、T063–T068、T072–T077、T082、T084 | T119、T129–T139、T153–T166、T176 |
| FR-043–FR-047（长视频/预算） | T002、T027、T081–T087 | T121、T147、T158–T162、T174–T175、T193 |
| FR-048–FR-054（观测/评测） | T023、T028–T031、T049、T097–T106、T110 | T123、T126–T128、T140–T152、T167、T177、T180–T182、T190–T197、T203–T206 |
| FR-055–FR-058（安全边界） | T032、T095、T107–T109 | T125、T151、T163–T166、T186–T189、T195、T197–T202、T205 |
| FR-059–FR-062（异步/状态） | — | T126、T140–T152、T177、T183–T189、T198–T199 |
| FR-063–FR-067（证据保真） | — | T116–T138、T153–T162、T176、T197–T198 |
| FR-068（逐调用成本） | — | T118、T121、T127、T147–T148、T160–T162、T174、T182、T191–T193、T198 |
| FR-069（问题契约版本） | — | T119、T123、T149、T180 |
| FR-070（授权引用） | — | T125、T129、T134、T151、T165、T187–T189、T195、T197–T198、T201–T204 |
| FR-071–FR-074（TaskContract/TaskGraph/能力） | — | T167–T175、T178–T180 |
| FR-075–FR-076（能力路由/大小模型协同） | — | T170、T173–T175、T178–T179、T182、T191–T192 |
| FR-077（多假设） | — | T171、T176、T178、T181 |
| FR-078（渐进回答版本） | — | T171、T177、T181、T183–T189、T198 |
| FR-079–FR-080（四联动与用户纠错） | — | T183–T189、T195、T201–T202、T205 |
| FR-081–FR-086（校准/归因/步骤/时效/Pareto） | — | T182、T190–T193、T196、T203–T204、T206 |
| FR-087（视频关联与否定边界） | — | T169、T172、T176、T181、T197、T203–T204 |
| FR-088（可靠性与失效预警） | — | T171、T177、T182、T191、T197、T201、T203–T204 |
| FR-089（同源交通／通用报告） | — | T197–T198、T201–T204 |
| FR-090（Correction／Feedback 分离） | — | T197、T199、T201–T202、T205 |
| FR-091（受控 ImprovementRelease） | — | T197、T200、T203–T205 |
| FR-092（主旅程与目标用户可用性） | — | T201–T202、T205–T206 |
| FR-093（版本化自定义规则） | — | T167–T175、T178–T182、T202–T204 |
| FR-094（确定性计数／停留／ROI 测量） | T070–T077 | T155–T156、T169、T172–T175、T178–T179、T181–T182、T202–T204 |
| FR-095（版本化标注证据产物） | — | T195、T197–T198、T201–T204 |
| FR-096（原因与行为多假设） | — | T169、T171、T176、T178–T179、T181–T182、T202–T204 |
| FR-097（交通／铁路场景包边界） | — | T167、T172–T173、T179、T202–T204 |
| FR-098（真实开放场景评测） | — | T182、T197–T198、T202–T204、T206 |
| SC-001–SC-007（答案/时序/假前提/过程/计数） | T097–T104 | T129–T139、T153–T157、T190–T192 |
| SC-008–SC-012（长视频/成本/消融/追问/回放） | T097–T106 | T158–T162、T190–T193 |
| SC-013–SC-020（回归/双语/边界/引用/索引/复核） | T103–T110 | T125、T134、T151、T159、T163–T166、T190、T194–T197、T201–T206 |
| SC-021–SC-025（锚点/证据/时间/状态/成本） | — | T116–T139、T153–T162、T191–T192 |
| SC-026–SC-027（恢复/引用定位） | — | T129、T134、T140–T152、T183–T189、T198、T201–T202 |
| SC-028（历史问题契约兼容） | — | T119、T123、T149、T180、T194 |
| SC-029（真实发布证据） | — | T190–T206 |
| SC-030–SC-033（开放任务/any-horizon/路由/假设） | — | T167–T182、T190–T192 |
| SC-034–SC-035（工作台/回答版本） | — | T171、T177、T183–T189、T195、T201–T202、T205 |
| SC-036–SC-038（校准/检索融合/步骤） | — | T182、T190–T192、T196、T203–T204 |
| SC-039（分阶段时效） | — | T183–T189、T191、T193 |
| SC-040（改写与未见组合） | — | T190–T192 |
| SC-041（质量－时延－成本 Pareto） | — | T191–T193、T196、T206 |
| SC-042（无关／不可核实／合格否定） | — | T169、T176、T181、T203–T204、T206 |
| SC-043（可靠性预警真实效果） | — | T171、T177、T182、T191、T203–T204、T206 |
| SC-044（交通与通用报告真实质量） | — | T197–T198、T201–T204、T206 |
| SC-045（受控发布与回滚演练） | — | T197、T199–T200、T203–T206 |
| SC-046（目标用户主旅程） | — | T201–T202、T205–T206 |
| SC-047（规则回溯与严格阈值） | — | T168–T169、T172–T175、T178–T182、T202–T204、T206 |
| SC-048（产物原帧／来源／授权回链） | — | T195、T197–T198、T201–T204、T206 |
| SC-049（原因／行为证据合规） | — | T169、T171、T176、T179、T181–T182、T202–T204、T206 |
| SC-050（道路／铁路真实开放场景） | — | T169、T178–T179、T182、T202–T204、T206 |

> FR 与 SC 的逐条判定在 `validation.md`；任务覆盖不等于验收通过，初版 `[X]` 更不等于真实效果。未跑对应真实评测前不得标记 SC 达成。

## Dependencies & Execution Order

### Phase Dependencies

- **初版 Phase 1–9（T001–T114）**：历史交付记录，按原有依赖阅读；其中撤回的 T097/T101/T102/T106 由 remediation 重新验收。
- **Remediation P0（T115–T128）**：T115/T167 设计冻结 → T116–T118 缺陷测试 → T119–T127 地基实现 → T128 门禁；阻塞全部新实现验收。
- **证据主线（T129–T139）**：先完成 US1/US2，保证锚点、时间、引用、否定资格和 Answer Gate 可信。
- **开放推理内核（T167–T182）**：T167 只冻结设计；T168–T171 测试先行，T172–T180 实现，T181/T182 验收与评测钩子。自定义规则、确定性测量和交通／铁路 pack 复用同一 TaskGraph；依赖 P0 与 US1/US2，先于新领域能力扩张。
- **异步与工作台（T140–T152、T183–T189）**：V14／异步地基依赖 P0 与 US2；四联动扩展还依赖 US9 的 Plan／Snapshot，共享 API/execution/run_record 时串行。
- **其余证据能力（T153–T166）**：US3/US4、US5/US6、US8 在开放内核后注册或接入相应能力，避免再写一套固定控制器。
- **Remediation P2a（T190–T196）**：依赖待发布故事与真实标注集；T190/T191 可并行，T192/T193 依赖二者，T194–T196 最后执行核心阶段判定。
- **US10 与整体 P2b（T197–T206）**：T197 产物／报告／反馈／发布门测试先行，T198–T201 按共享 run_record/API/workbench 串行，T202 依赖 T198–T201 做独立 fixture 验收；T203 依赖核心冻结集并扩充道路／铁路等真实分层，可与 T202 并行登记；T204 依赖 T198–T203，T205 依赖 T200–T202，T206 最后汇总全部证据。

### User Story Dependencies

- **US1（P1）**：依赖 P0；先证明锚点、去重、逐帧观察、时间绑定和引用，是其他取证能力的基础。
- **US2（P1）**：依赖 US1 与 P0 Answer Gate；补预设核查、否定资格和负记忆闭合。
- **US9（P1）**：依赖 P0 与 US1/US2；把已有证据能力纳入开放 TaskGraph，实现 video_grounding、AnalysisRule、确定性测量、原因／行为假设、否定分层与 ReliabilityAssessment，再通过 pack 扩展场景而非新增固定题型。
- **US7（P1）**：基础异步依赖 P0 与 US2；四联动工作台依赖 US9，复用同一 Plan／Run／Event 事实源。
- **US3/US4（P2）**：依赖 US1 的证据／时间与 US9 的能力注册；在共享 API/compose 上串行修改。
- **US5/US6（P3）**：依赖 US1 覆盖、P0 账本、US2 负记忆与 US9 增量计划；扩展长视频和跨 run 复用。
- **US8（P3）**：依赖 US1 引用、US3 link、US9 多假设与 Answer Gate；只增加跨视频相似线索。
- **US10（P2）**：依赖 US9 的规则／测量／AnswerSnapshot／Reliability、US7 工作台和核心证据门；EvidenceArtifact 只派生展示，报告与反馈不新建事实源，真实开放场景、报告质量与发布／可用性门分别在 T204/T205 验证。

### Within Each User Story

- 测试任务先于对应实现任务；集成测试必须在故事完成前通过。
- 模型/协议 → 服务/适配器 → 控制器/接线 → UI/文档验收。
- 同一文件的任务不并行，尤其 `platform/migrations.py`、`platform/agent_api.py`、`agent/reasoning/controller.py`、`compose.py`、`coverage.py`、`agent/core.py`、`agent/run_record.py`、`web/app/workbench.js`。
- [P] 仅用于不同文件且无未完成依赖的任务；测试可并行写，不代表可以跳过实现依赖。

### Parallel Opportunities

- T116、T117、T118 是不同测试文件，可并行建立缺陷回归。
- T140 的 V14 测试与 T142/T143 的异步契约/集成测试可并行设计；实现仍按 T141→T144–T149 串行接线。
- T168、T169、T170、T171 是不同测试集合，可并行；T172–T180 按共享模型、Policy、controller 与 run_record 串行。
- T183 的 API 测试与 T184 的工作台测试可并行；T185–T188 按共享 execution、reasoning.js 与 workbench.js 串行。
- T153 与 T155 是不同故事测试，可并行；T154 与 T156 修改共享 question/locate 时不得并行。
- T158 与 T160 是不同测试集合，可并行；T159 与 T161 修改共享 controller/coverage 时串行。
- T190 的真实标注与 T191 的指标实现可并行；真实运行必须等两者完成。
- T197 的产物／报告／反馈／发布门测试可并行编写；T198–T201 因共享 run_record、API 和 UI 文件串行，T203 的真实媒体登记可与 T202 fixture 验收并行，但 T204 必须等二者完成。

---

## Parallel Example: P0 缺陷回归

```bash
Task: "tests/unit/test_candidate_window.py"
Task: "tests/unit/test_observation_provenance.py + test_time_assertions.py + test_coverage_v2.py"
Task: "tests/unit/test_answer_gate.py + test_reasoning_costs.py"
```

## Implementation Strategy

### 先证据地基，再开放内核，再工作台与真实发布

1. 完成 T115 与 T167 设计冻结；不修改产品代码来迎合设计文档。
2. 先写 T116–T118 并保留缺陷复现证据，再完成 T119–T128。
3. 完成 US1 T129–T134 与 US2 T135–T139，独立验收锚点、时间、覆盖、引用和发布状态。
4. 完成 US9 T168–T182，把开放 TaskGraph、AnalysisRule、确定性测量、能力路由、原因／行为多假设、否定分层、可靠性和渐进回答接入生产控制器，交通与铁路只经 pack 扩展。
5. 完成 US7 T140–T152 与 T183–T189，形成可恢复、可干预的四联动工作台。
6. 扩展 US3/US4、US5/US6、US8，再执行 T190–T196 核心真实门；真实指标缺失或未达标时不更新为生产可用。
7. 完成 US10 T197–T205 的标注证据、同源报告、反馈、受控发布、真实开放场景／预警／报告评测与目标用户测试，最后由 T206 做整体判定；任何一层缺失都不能用总任务完成率替代。

### 提交纪律

- SDD 设计与代码修复分组提交；每个 Phase 至少一个可回滚提交，不 `git add -A`。
- 提示词/模型/参数变更必须附 `gt_v2` 对比；评测集变更必须升版本。
- 未通过 T194/T195、T204/T205 与整体真实发布门，不得把 `AGENTS.md` 或规格状态改成“真实有效/生产可用”；用户反馈不得绕过 ImprovementRelease 直接进入提交或生产配置。

---

## Notes

- 每条任务的文件路径就是交付边界；不要顺手改无关文件，不读取密钥或敏感目录。
- 集成测试使用 fixture + VLM 桩；真实网关与媒体评测只在 T192/T193/T204 显式执行，不进入默认 CI。
- 所有新字符串同批补 zh/en；所有内容查询带 tenant+user；所有降级、取消和成本在 RunRecord 可见。
- v1 schema 和历史 RunRecord 不改写；无法无损映射时明确返回契约错误，不静默丢字段。
- 未验证的 SC 只能写“未验证”；fixture、synthetic 或文档检查不能冒充真实召回、准确率、失效预警、报告质量、性能或成本。

## Format Validation

- 全部任务以 `- [ ] Txxx` 或 `- [X] Txxx` 开头，ID 连续（T001–T206），无重复。
- Setup/Foundational/Polish 无 `[USx]`；US1–US10 任务均带对应标签，整体判定任务可不挂单一故事。
- 每条任务含至少一个精确文件路径。
- [P] 仅用于不同文件且无未完成依赖的任务。
- 测试任务包含测试文件路径；实现任务包含源文件路径；文档任务包含规格/文档路径。
- T115 起测试先于对应实现；FR-001–FR-098 与 SC-001–SC-050 均有任务映射，真实验收状态另由 validation 判定。
