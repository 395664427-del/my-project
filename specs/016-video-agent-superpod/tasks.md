---
description: "Task list for 016-video-agent-superpod"
---

# Tasks: 视频/大图并行分析（Video Agent Superpod）

**Input**: 设计文档来自 `specs/016-video-agent-superpod/`

**Prerequisites**: [plan.md](./plan.md)（必需）、[spec.md](./spec.md)（含 2026-10-29 修订）、
[research.md](./research.md)、[data-model.md](./data-model.md)、[contracts/](./contracts/)、
[quickstart.md](./quickstart.md)

**Tests**: 包含。仓库宪法要求 L0/L4 确定性单测、契约测试与回归门禁；每个用户故事先写测试再实现。
真实网关与真实长视频不进默认 CI。

**Organization**: 按用户故事分组（US1–US6），阶段顺序对齐 plan 的 SP0–SP4：
Foundational = SP0，US1+US3 主干 = SP1，US2 = SP2，US4 = SP3，US5/US6 + Polish = SP4。
任务按用户故事优先级排序；US3 的估算/降档单元可在 US1 期间先行合并，端到端验收依赖 US1。

> **完成语义**：`[X]` 只表示代码、契约与 fixture 级交付已完成，**不代表**真实召回/精度/性能已验收。
> SC-001/013/014 是 provisional，必须由 SP0/SP3 基线回填后才可作为发布依据（FR-065、SC-016–021）。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事 US1–US6；Setup/Foundational/Polish 无标签
- 每条任务带精确文件路径；冒号后的验收条件是完成判据

## Path Conventions

- 单项目：`src/`、`tests/`、`web/`、`scripts/`、`eval/` 均在仓库根目录
- 规格与契约：`specs/016-video-agent-superpod/`
- 不新增语言运行时；不新增必需依赖（v1 不上 rasterio/vLLM）

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建包骨架、配置开关、双语键、fixture 目录与 CLI 解析；不实现业务逻辑。

- [x] T001 创建执行面包骨架与边界说明，在 `src/panoptes/agent/superpod/__init__.py`：允许依赖 `perception/`、`retrieval/`、`llm/`、`evidence/`、`geo/`，禁止 import `platform` 的 API/仓储模块。
- [x] T002 [P] 创建栅格原子包骨架，在 `src/panoptes/geo/__init__.py`：声明只依赖 numpy/Pillow/OpenCV，不 import agent 与 platform。
- [x] T003 [P] 增加配置项与 env 解析，在 `src/panoptes/platform/config.py` 的 `PlatformSettings`：`superpod_enabled`（默认 False）、`superpod_perception_workers`（默认 `min(8, cpu)`）、`superpod_vision_workers`（默认 4）、`superpod_queue_limit`（默认 2× 池）、`superpod_max_media_mp`（默认 200）。
- [x] T004 [P] 补齐双语键，在 `src/panoptes/i18n/strings.py`：运行状态、七类 worker 错误、降级码、覆盖三态、成本三态、能力边界文案；缺 zh/en 任一即回归（宪法 IV）。
- [x] T005 [P] 建 fixture 目录与确定性生成脚本，在 `tests/fixtures/superpod/README.md`、`scripts/make_superpod_fixtures.py`：合成 60s/10min 视频、4K/8K 栅格、无 CRS 栅格；生成可复现（固定种子/固定时间基），二进制不入库（写入 `.gitignore` 检查项）。
- [x] T006 [P] 增加 CLI 解析骨架，在 `src/panoptes/cli.py`：`superpod run|trace|baseline|eval|cancel` 五个子命令及参数（`--deadline-s`、`--budget-calls`、`--budget-tokens`、`--granularity`、`--index`、`--dry-run`、`--json`）；先只解析不执行。

**Checkpoint**: `panoptes superpod --help` 可用；配置与文案就位；无业务代码。

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 契约、存储索引、产物写入、图/计划/覆盖/成本、池与调度、编排骨架、平台接线与评测地基。
**⚠️ 关键**：本阶段完成前，任何用户故事都无法独立验收。

### 测试先行

- [x] T007 [P] 写契约测试，在 `tests/contract/test_superpod_contracts.py`：7 个 schema（run/plan/task/worker-result/coverage/tile/conflict）的正/负样例——`granularity=frame` 缺 `frame_justification`、`L3.frame_verify` 缺 `sub_question/roi/trigger`、vision `ok` 缺 `model_quotes` 或 `prompt_version`、`level=fine` 且 `frames_seen=0`、`negation_eligible=true` 无负发现、`affine=null` 却给 `geo` 坐标、`index_reuse=off` 缺理由、冲突 `measurement_wins` 用在非测量轴，全部必须被拒。
- [x] T008 [P] 写迁移测试，在 `tests/unit/test_superpod_migrations.py`：V16 三表存在、索引存在、重复 `apply()` 幂等。
- [x] T009 [P] 写覆盖代数测试，在 `tests/unit/test_superpod_coverage.py`：并集、最弱等级、逐机位不合并、`unscanned` 不计入 `fine`、否定与负发现一致性。
- [x] T010 [P] 写成本台账测试，在 `tests/unit/test_superpod_costs.py`：总额=明细求和、未知金额为 `null` 不为 0、`unavailable_status` 必须出现在降级列表。
- [x] T011 [P] 写图校验测试，在 `tests/unit/test_superpod_graph.py`：唯一 `L0.scan` 根且为所有 L1 祖先、L1 `fps≤2` 且单次 `frames≤30`、缺 trigger 的 L3 节点被拒、节点 scope 不得超出父 scope。
- [x] T012 [P] 写调度器测试，在 `tests/unit/test_superpod_scheduler.py`：准入超预算先降档、队列上限触发背压、deadline 到期停止派发、取消不派发新节点、无 hedge 时不做克隆。

### 契约与存储

- [x] T013 [P] 实现产物模型镜像，在 `src/panoptes/agent/superpod/contracts.py`：字段/枚举与 `specs/016-video-agent-superpod/contracts/*.schema.json` 逐字一致；`model_quotes` 的条件在 pydantic 层同样强制。
- [x] T014 [P] 新增 V16 迁移，在 `src/panoptes/platform/migrations.py`：`superpod_runs` / `superpod_workers` / `superpod_baselines` 三表 + 两个索引；只增不改，PG/SQLite 共用同一份语句。
- [x] T015 [P] 实现运行索引读写，在 `src/panoptes/platform/superpod.py`：创建/更新/查询、`tenant_id+user_id` 必带、跨租户与不存在同形 404、`index_stale` 判定。
- [x] T016 [P] 实现产物写入器，在 `src/panoptes/agent/superpod/artifacts.py`：目录布局、JSONL 追加、原子写 `summary.json`、收尾断言（总额=明细、`succeeded` 无缺口）、读取与回放接口。

### 计划、覆盖、成本

- [x] T017 [P] 实现任务图，在 `src/panoptes/agent/superpod/graph.py`：节点类型（`L0.scan`/`index_reuse`/`L1.segment`/`L2.window`/`L3.frame_verify`/`measure`/`tile.scan`/`tile.detect`/`merge`）、typed ports、依赖与全部校验规则（FR-002/004/007/015/065）。
- [x] T018 [P] 实现计划与估算，在 `src/panoptes/agent/superpod/plan.py`：问题契约 → 片段切分（默认 15s、±1s overlap）→ 节点列表 → `plan_hash`（不含时间戳/布局）→ 成本/墙钟估算（FR-003/009/010/032）。
- [x] T019 [P] 实现覆盖账本，在 `src/panoptes/agent/superpod/coverage.py`：复用 `agent/reasoning/coverage_v2.py` 的并集/最弱语义，增加逐机位、逐 tile 与负发现外键；禁止只输出总百分比（FR-026/FR-061/SC-004）。
- [x] T020 [P] 实现成本适配层，在 `src/panoptes/agent/superpod/costs.py`：复用 `reasoning/costs.CostLedger`，增加 `kind=perception|retrieval|memory` 与 `worker_id/node_id`；未知金额为 `null`（沿用 012 的成本台账口径、SC-008/020）。

### 执行面骨架

- [x] T021 [P] 实现 worker 协议与注册表，在 `src/panoptes/agent/superpod/workers/base.py`、`workers/registry.py`：七态结果、版本与确定性、成本档、延迟画像、健康、弃用标记（FR-011–014/018/019/055）。
- [x] T022 [P] 实现池与限流，在 `src/panoptes/agent/superpod/pools.py`：感知池（线程 + ffmpeg 子进程 + ONNX）、视觉池（HTTP）、每租户令牌桶、网关熔断、池大小上限（FR-029/030）。
- [x] T023 [P] 实现调度器，在 `src/panoptes/agent/superpod/scheduler.py`：准入、按 `activity×gain/cost` 的优先级、deadline、有界队列与背压、取消；hedge 留到 US5（FR-008/020/028/034）。
- [x] T024 [P] 实现协调器，在 `src/panoptes/agent/superpod/coordinator.py`：轮次循环、候选来源/预期增益/实际新增/成本/覆盖增量记录、五类停止条件、单协调器（FR-024/025/036）。
- [x] T025 [P] 实现内容寻址缓存，在 `src/panoptes/agent/superpod/cache.py`：复用 `llm/cache.py`，键含 `worker_version + input_digest`；命中必须可审计（FR-033/SC-020）。
- [x] T026 实现端到端骨架，在 `src/panoptes/agent/superpod/run.py`：S0 元数据 → S1 契约 → S2 计划 → S3 建图 → S4 调度 → S8 合并 → S9 汇总；`events.jsonl` 追加式进度 + `--progress-file` 桥接（FR-052/059/SC-021）。
- [x] T027 [P] 建假网关 fixture，在 `tests/fixtures/superpod/fake_gateway.py`：支持 `ok|slow|timeout|429|bad_json` 五种模式与请求计数。

### 平台接线

- [x] T028 [P] 注册阶段顺序，在 `src/panoptes/platform/derive.py`：`FLOW_STAGE_ORDER["superpod"] = ("l0","scan","focus","verify","merge","report")`；前端不得复制（FR-059）。
- [x] T029 [P] 增加任务分支，在 `src/panoptes/platform/tasks.py`：`mode == "superpod"` 时组装 `panoptes superpod run` argv（`--out`、`--pack`、`--lang`、`--progress-file`、`--call-log`、预算/时限参数）。
- [x] T030 [P] 增加对话入口，在 `src/panoptes/platform/agent_api.py`：`mode` 白名单加 `superpod`；先写 RunRecord（Recipe 步骤 + `task_id`）再提交队列；缺 pack/media 时返回具体缺口（宪法 IX）。
- [x] T031 [P] 实现运行 API（写路径），在 `src/panoptes/platform/app.py`：`POST /api/superpod/runs`（202 + 估算 + 幂等键）、`GET /api/superpod/runs/{id}`、`POST /api/superpod/runs/{id}/cancel`；统一错误形状与同形 404（FR-053/054）。
- [x] T032 实现运行 API（读路径），在 `src/panoptes/platform/app.py`、`src/panoptes/platform/superpod.py`：`/tasks`（分页 + `pool` 观测）、`/coverage`（`group_by`）、`/capabilities`（`batching` 如实声明）、`/baseline`（缺失时 404 + 具体缺口）；依赖 T015（索引读）与 T031（路由骨架），同文件串行。
- [x] T033 [P] 注册能力描述，在 `src/panoptes/capabilities/registry.py`：新增 `superpod.scan`/`superpod.focus` 的 modality/cost/latency/health/fallback。
- [x] T034 [P] 建前端骨架，在 `web/app/views/superpod.js`、`web/app/shell.js`：路由注册、运行详情空壳（状态/覆盖/成本三块），接入 `api.js` 既有封装。

### 评测地基

- [x] T035 [P] 建冻结评测集骨架，在 `eval/sp_v1.yaml`、`tests/contract/test_superpod_eval_set.py`：≥6 段视频（含 1 段 ≥30 分钟）+ ≥4 幅栅格（含 1 幅无 CRS）；每条含题型、期望时间/区域、可否定性；schema 校验。
- [x] T036 [P] 实现基线采集，在 `scripts/superpod_baseline.py`、`src/panoptes/cli.py`：`serial_012` 与 `single_pass_12f` 两种基线，输出 `metrics.json`（Recall@k、时序误差、p50/p95、首证据时间、成本）。

**Checkpoint**: 契约/迁移/图/计划/覆盖/成本/池/调度/编排骨架全部有测试；平台能提交并读到一个"空跑"运行（所有节点 `skipped`，运行 `partial`）。

---

## Phase 3: User Story 1 - 一小时视频的快速粗扫 (Priority: P1) 🎯 MVP

**Goal**: 1 小时 25fps 视频在几分钟内给出按时间排序的候选片段，逐区间覆盖状态与本次成本；
没扫到的区间写"未覆盖"，不写"没有事件"。

**Independent Test**: 用 ≥30 分钟真实视频跑粗扫，检查候选时间线、覆盖声明、成本与端到端时间，
不依赖细看与报告。

### Tests for User Story 1 ⚠️

- [x] T037 [P] [US1] 单测：L0 覆盖 100% 且不可跳过，在 `tests/unit/test_superpod_l0.py`：预算=1 时 `L0.scan` 仍 `done`，`L1.segment` 为 `skipped(budget_exceeded)`（FR-061/SC-016）。
- [x] T038 [P] [US1] 单测：片段切分与重叠去重，在 `tests/unit/test_superpod_segments.py`：默认 15s ±1s、1fps 单次 ≤30 帧、边界事件不被重复计数（FR-003/004/SC-002）。
- [x] T039 [P] [US1] 单测：索引复用决策，在 `tests/unit/test_superpod_index_reuse.py`：有索引时不重解码；重解码必须带理由与实际耗时（FR-064/SC-017）。
- [x] T040 [US1] 集成：60s 与 10min 粗扫，在 `tests/integration/test_superpod_scan.py`：候选列表有序、覆盖率正确、`unscanned` 不写成"没有"、成本=明细（SC-004）。

### Implementation for User Story 1

- [x] T041 [P] [US1] 实现 L0 全片扫描，在 `src/panoptes/agent/superpod/workers/l0.py`：按 60s 分块、零模型调用、覆盖全片并记录 `frames_seen/max_gap_s`。
- [x] T042 [P] [US1] 实现索引复用 worker，在 `src/panoptes/agent/superpod/workers/index_reuse.py`：读 `temporal_segments`/索引状态，输出复用等级（`reuse|partial|off`）与理由。
- [x] T043 [P] [US1] 实现 L1 片段 worker，在 `src/panoptes/agent/superpod/workers/segment.py`：1fps 抽帧、检测/跟踪（复用 `perception/`）、活动分数、稳定 `track_id`、输入不足声明。
- [x] T044 [US1] 实现 S0/S5 编排，在 `src/panoptes/agent/superpod/run.py`：解码实测时长/帧率/分辨率（不猜、不信容器 duration）；粗扫只跑 L0+L1，不对全片跑细看（FR-001/009）。
- [x] T045 [US1] 实现粗扫优先级，在 `src/panoptes/agent/superpod/scheduler.py`：L0 硬前置；L1 按活动分数排序；预算不足时先扫高活动区间并声明其余未覆盖。
- [x] T046 [US1] 落覆盖与候选产物，在 `src/panoptes/agent/superpod/coverage.py`、`artifacts.py`：逐片段条目 + 汇总 + 未覆盖清单；候选带时间、分数、来源信号。
- [x] T047 [US1] 接通 CLI 粗扫，在 `src/panoptes/cli.py`：`superpod run` 执行、`--dry-run` 只出计划、`--progress-file` 逐阶段终态、`--call-log` 记账。
- [x] T048 [US1] 接通平台粗扫，在 `src/panoptes/platform/tasks.py`、`superpod.py`：任务完成回填索引、`partial` 如实呈现、运行详情可读到候选与覆盖。

**Checkpoint**: 一段 60s、一段 10min、一段 1h 视频（有真实数据时）均可跑通粗扫；
"未覆盖"与"未检出"在 UI 上可区分。

---

## Phase 4: User Story 2 - 高价值窗口的细看与帧级验证 (Priority: P1)

**Goal**: 对候选窗口做 3–5s、8–16 帧/次的多帧观察；只对明确子问题派帧级验证；
冲突保留、覆盖声明、结论必须带原话与测量。

**Independent Test**: 用带已知接触时刻的短视频，比较"单次 12 帧"与"多帧批 + 帧级验证"的
时序误差、证据完整率与成本，不依赖长视频粗扫。

### Tests for User Story 2 ⚠️

- [x] T049 [P] [US2] 单测：窗口与帧级约束，在 `tests/unit/test_superpod_windows.py`：8–16 帧/次、单次 ≤45 帧、L3 必须带 `sub_question/roi/trigger`、缺一即拒。
- [x] T050 [P] [US2] 单测：合并与 Claim，在 `tests/unit/test_superpod_merge.py`：时间/实体去重、冲突双方保留、`confirmed` 需 `fine` 覆盖 + 测量 + 原话、无测量不得确认。
- [x] T051 [US2] 集成：已知接触时刻误差，在 `tests/integration/test_superpod_focus.py`：误差 ≤0.2s 或 ≤1 采样帧；验证覆盖声明准确（SC-003）。
- [x] T052 [US2] 集成：时序绑定反事实，在 `tests/integration/test_superpod_temporal_binding.py`：正序/倒序/打乱三组输入，回答必须随顺序变化；否则标记"未验证时序敏感"（FR-048）。

### Implementation for User Story 2

- [x] T053 [P] [US2] 实现多帧窗口 worker，在 `src/panoptes/agent/superpod/workers/window.py`：3–5s、4–8fps 抽帧后按 8–16 帧/次分批；有序帧标记 + 时间码。
- [x] T054 [P] [US2] 实现帧级验证 worker，在 `src/panoptes/agent/superpod/workers/frame_verify.py`：绑定子问题与 ROI，每次 1–4 帧，输出结构化证据与原话。
- [x] T055 [US2] 实现证据合并，在 `src/panoptes/agent/superpod/merge.py`：证据图、去重键、`ConflictRecord`、冲突不平均不静默择一。
- [x] T056 [US2] 实现 Claim 组装，在 `src/panoptes/agent/superpod/merge.py`：Claim 关联证据/覆盖/worker，`model_quotes` 落库，`suspected` 与 `confirmed` 边界（FR-023/066）。
- [x] T057 [US2] 实现聚焦选择，在 `src/panoptes/agent/superpod/coordinator.py`：从候选里挑窗口、记录预期增益与实际新增、五类停止条件生效。
- [x] T058 [US2] 落窗口/帧级覆盖，在 `src/panoptes/agent/superpod/coverage.py`：`window`/`frame` 条目、验证覆盖声明、未验证帧不得当"没有"。
- [x] T059 [US2] 暴露结论与冲突，在 `src/panoptes/platform/app.py`：运行详情返回 Claims、`ConflictRecord`、逐条引用（受权地址）。
- [x] T060 [US2] 前端证据视图，在 `web/app/views/superpod.js`：窗口列表、冲突并列展示、引用可点击定位到帧。
- [x] T061 [US2] 持久化结果明细，在 `src/panoptes/agent/superpod/artifacts.py`：`results.jsonl` 写全 `model_quotes`/`measurement`/`cost`，回放可还原。
- [x] T062 [US2] 帧级默认关闭护栏，在 `src/panoptes/agent/superpod/plan.py`：未显式请求帧级时计划里不出现 L3；显式请求但缺能力时返回 `capability_gap` + 替代路径（FR-065/SC-002）。

**Checkpoint**: 单个 3s 窗口可独立跑通"多帧观察 → 帧级验证 → 合并 → Claim"，且冲突与缺口可见。

---

## Phase 5: User Story 3 - 预算/时限驱动的调度 (Priority: P2)

**Goal**: 受理时给计划与估算；执行中按实际进度降档；无法同时满足时限与预算时先给部分结果并声明缺口。

**Independent Test**: 同一视频分别设置宽松/紧张时限与不同预算，检查计划、实际耗时/成本、降级与覆盖声明。

### Tests for User Story 3 ⚠️

- [x] T063 [P] [US3] 单测：估算与降档链，在 `tests/unit/test_superpod_budget.py`：估算误差 ±20% 的判据、降档顺序固定（降 fps → 减窗口 → 跳可选 L3）、超预算不静默超支（SC-008）。
- [x] T064 [P] [US3] 集成：紧张时限，在 `tests/integration/test_superpod_deadline.py`：超时前给部分结果、`partial` + 缺口声明、不得静默超时。
- [x] T065 [US3] 集成：取消语义，在 `tests/integration/test_superpod_cancel.py`：停止派发、在飞结果保留并计费、运行不得为 `succeeded`（FR-034/SC-007）。

### Implementation for User Story 3

- [x] T066 [US3] 实现估算刷新，在 `src/panoptes/agent/superpod/plan.py`：用注册表 p50/p95 + 本租户最近 20 次 EWMA；预估与实际差异写 `summary.json`。
- [x] T067 [US3] 实现降档执行，在 `src/panoptes/agent/superpod/scheduler.py`：按固定顺序降档并记录 `degradations`；预算断路器与宪法默认阈值联动（≤40 次/分钟、≤400K token/分钟）。
- [x] T068 [US3] 实现部分结果终态，在 `src/panoptes/agent/superpod/run.py`：`partial` 判定、`summary.degradations`、缺口清单；禁止 `succeeded` 带未完成节点。
- [x] T069 [US3] 实现取消端点，在 `src/panoptes/platform/app.py`：幂等、已完成后调用返回 200 + 当前状态、取消中 202。
- [x] T070 [US3] 返回执行计划，在 `src/panoptes/platform/app.py`：`POST /runs` 响应含粒度/池大小/预计覆盖/预计成本/可能降级点。
- [x] T071 [US3] 配额与排队，在 `src/panoptes/agent/superpod/scheduler.py`、`platform/superpod.py`：租户配额耗尽时排队或拒绝并说明，不跨租户借算力（FR-054）。
- [x] T072 [US3] 前端降级展示，在 `web/app/views/superpod.js`：降级、缺口、预估 vs 实测同屏；排队状态带预计等待。

**Checkpoint**: 同一视频在三种预算下均给出可解释的计划、降级与覆盖缺口。

---

## Phase 6: User Story 4 - 卫星/大图的并行搜索 (Priority: P2)

**Goal**: 4K/8K 影像走"全局 overview → 重叠 tile → 批量检测 → 候选 tile 视觉 → 坐标合并"，
输出目标列表、覆盖 tile 与未覆盖区域；无 CRS 只输出像素坐标。

**Independent Test**: 一张带已知目标的 4K/8K 图跑 tile 搜索，检查召回、跨 tile 重复、坐标误差、
覆盖声明与耗时，不依赖视频链路。

### Tests for User Story 4 ⚠️

- [x] T073 [P] [US4] 单测：切片几何，在 `tests/unit/test_geo_tiling.py`：512–1024px、20% 重叠、原点/仿射正确、tile 不越界、网格覆盖全图。
- [x] T074 [P] [US4] 单测：父图坐标合并，在 `tests/unit/test_geo_merge.py`：NMS/WBF、跨 tile 同一目标去重、`geo=null` 当 affine 或 CRS 缺失。
- [x] T075 [US4] 集成：4K 目标搜索，在 `tests/integration/test_superpod_satellite.py`：召回不低于单 tile 基线、重复率 ≤5%、坐标误差 ≤1 tile px（SC-006）。
- [x] T076 [US4] 集成：大图内存与拒绝，在 `tests/integration/test_superpod_satellite_memory.py`：8K 不 OOM；>200MP 或需 COG 时显式拒绝并说明（FR-067）。

### Implementation for User Story 4

- [x] T077 [P] [US4] 实现栅格读取，在 `src/panoptes/geo/raster.py`：尺寸/波段/GeoTIFF 标签、分块读取、内存上限、超限错误码。
- [x] T078 [P] [US4] 实现切片，在 `src/panoptes/geo/tiling.py`：网格 + overlap + 原点/仿射元数据，输出 `tile-spec` 形状。
- [x] T079 [P] [US4] 实现坐标变换，在 `src/panoptes/geo/crs.py`：仿射应用；无 CRS 只输出像素并声明不可比；**不做重投影**。
- [x] T080 [P] [US4] 实现合并，在 `src/panoptes/geo/merge.py`：父图坐标 NMS/WBF、跨 tile 去重键。
- [x] T081 [US4] 实现卫星编排，在 `src/panoptes/agent/superpod/sat.py`：overview → tiles → 批量检测 → 候选 tile 视觉（带明确问题）→ 合并。
- [x] T082 [US4] 注册 tile worker，在 `src/panoptes/agent/superpod/workers/registry.py`、`workers/base.py`：`tile.scan`/`tile.detect` 类型化端口与成本档。
- [x] T083 [US4] 落 tile 覆盖，在 `src/panoptes/agent/superpod/coverage.py`：逐 tile 覆盖、失败/跳过、未覆盖 tile 显式声明。
- [x] T084 [US4] 前端 tile 视图，在 `web/app/views/superpod.js`：tile 网格覆盖热区、目标列表、无 CRS 声明条。

**Checkpoint**: 4K/8K 影像可独立跑通；跨 tile 重复与坐标误差达标或如实未达标。

---

## Phase 7: User Story 5 - 故障、慢 worker 与部分结果 (Priority: P3)

**Goal**: 单 worker 超时/限流/失败不拖住整体；hedged 克隆只在有空闲容量时启用；
失败片段标缺口，已完成结果照常可用。

**Independent Test**: 注入慢 worker、超时、限流，检查完成时间、部分结果、缺口声明与重试/克隆记录。

### Tests for User Story 5 ⚠️

- [x] T085 [P] [US5] 单测：hedge 条件，在 `tests/unit/test_superpod_hedge.py`：仅 p95 触发且池空闲 ≥50%；去重键含 worker 版本与输入哈希；饱和区间不克隆。
- [x] T086 [US5] 集成：8× 慢 worker，在 `tests/integration/test_superpod_straggler.py`：利用率 ≤70% 时 p95 ≤1.5× 中位数；重复结果 0（SC-005）。
- [x] T087 [US5] 集成：限流与熔断，在 `tests/integration/test_superpod_ratelimit.py`：退避重排、继续降档、不静默丢任务。

### Implementation for User Story 5

- [x] T088 [US5] 实现 hedge，在 `src/panoptes/agent/superpod/scheduler.py`：阈值、空闲判定、单次克隆、去重。
- [x] T089 [US5] 实现重试与熔断，在 `src/panoptes/agent/superpod/pools.py`：抖动退避、每网关熔断、恢复探测。
- [x] T090 [US5] 实现失败降级链，在 `src/panoptes/agent/superpod/workers/base.py`、`coverage.py`：失败→`skipped(reason)` + 覆盖降级，不写"未检出"。
- [x] T091 [US5] 暴露池指标，在 `src/panoptes/platform/app.py`：队列深度、在飞、利用率、straggler 比例、p50/p95（FR-035/SC-021）。
- [x] T092 [US5] 前端故障视图，在 `web/app/views/superpod.js`：排队/限流/重试/克隆状态与缺口同屏，文案双语。

**Checkpoint**: 三类故障注入下运行均给出部分结果与可读缺口，绝不显示为完全成功。

---

## Phase 8: User Story 6 - 可复现、可审计、可对比 (Priority: P3)

**Goal**: 每次运行可回放；确定性 worker 产出同一证据集；同预算基线与 superpod 的
时间/成本/质量/尾延迟可对比；每个结论可点回帧/tile 与来源 worker。

**Independent Test**: 重放一次运行检查确定性证据一致；用同一视频跑单 agent 基线，
检查报告中的加速比/成本/质量对比。

### Tests for User Story 6 ⚠️

- [x] T093 [P] [US6] 单测：回放一致性，在 `tests/unit/test_superpod_replay.py`：确定性 worker 同输入/版本产出同一证据集；模型 worker 标非确定性并记录参数。
- [x] T094 [P] [US6] 单测：缓存审计，在 `tests/unit/test_superpod_cache_audit.py`：命中键/版本/来源运行可读；命中不计为新证据、不重复计费。
- [x] T095 [US6] 集成：基线对比，在 `tests/integration/test_superpod_baseline.py`：同视频同预算下返回时间/成本/质量/尾延迟；缺基线时 404 + 具体缺口（FR-045/SC-011）。

### Implementation for User Story 6

- [x] T096 [US6] 实现回放，在 `src/panoptes/agent/superpod/artifacts.py`、`run.py`：按 `plan_hash` + 产物重建证据集；模型调用标非确定性。
- [x] T097 [US6] 实现基线对比存储，在 `src/panoptes/platform/superpod.py`、`migrations.py`：写 `superpod_baselines` 并在运行详情暴露。
- [x] T098 [US6] 实现 trace CLI，在 `src/panoptes/cli.py`：`superpod trace <run_id>` 输出任务图、worker、成本、降级、覆盖。
- [x] T099 [US6] 补齐运行记录，在 `src/panoptes/agent/superpod/run.py`：worker/prompt/model 版本、种子/参数、首证据时间、最终结论时间（FR-037/059）。
- [x] T100 [US6] 前端运行详情，在 `web/app/views/superpod.js`：任务图、逐 worker 成本/耗时、覆盖热区、降级、引用定位。
- [x] T101 [US6] 能力边界声明，在 `src/panoptes/capabilities/registry.py`、`web/app/views/superpod.js`：受吞吐/配额约束、非无限并发、不承诺全场景准确率（FR-060）。
- [x] T102 [US6] 回放与对比测试补全，在 `tests/integration/test_superpod_replay_e2e.py`：一次运行 → 回放 → 证据集一致；基线与 superpod 并列。

**Checkpoint**: 任一运行可解释"为什么是这个结论 + 花了多少 + 哪些没看"。

---

## Phase 9: Polish & Cross-Cutting Concerns

- [x] T103 [P] 实现消融入口，在 `scripts/superpod_ablate.py`、`src/panoptes/cli.py`：粒度（segment/3s/1s/frame）、池大小、批处理开/关、协调器开/关四组，同预算对比（FR-046/SC-011/019）。
- [x] T104 [P] 实现指标报告，在 `scripts/superpod_report.py`：Recall@k、时序误差、可接受率、引用可解析率、覆盖诚实率、重复/冲突率、p50/p95、首证据时间、成本（FR-047）。
- [x] T105 [P] 接入 gt_v2 门禁，在 `scripts/superpod_baseline.py`、`.github/PULL_REQUEST_TEMPLATE.md`：worker/提示词/模型/参数变更必须附对比表（FR-062/SC-018）。
- [x] T106 [P] 领域词 lint，在 `tests/unit/test_superpod_pack_boundary.py`：`src/panoptes/agent/superpod/` 出现领域词表/阈值即失败（FR-063）。
- [x] T107 安全与红线测试，在 `tests/integration/test_superpod_security.py`：跨租户同形 404、无任意代码/HTTP worker、视频内文字不可执行、拒绝人脸/车牌/步态（FR-053–057/SC-010）。
- [x] T108 产物保留与清理，在 `src/panoptes/platform/retention.py`：按租户/保留策略清理裁片与 tile，审计可查（FR-058）。
- [x] T109 [P] 文档更新，在 `docs/agentic-video-platform/README.md`、`AGENTS.md`：把 016 的"计划完成/未实现"与能力边界写进当前真实状态，避免夸大。
- [x] T110 [P] 验证记录骨架，在 `specs/016-video-agent-superpod/validation.md`：SP0 基线、SP1–SP3 出口、未验证项清单。
- [x] T111 全量质量门，在仓库根目录：`ruff check src tests`、`pytest tests/unit tests/contract tests/integration -q`、`python web/tools/smoke.py`。
- [x] T112 执行 quickstart，在 `specs/016-video-agent-superpod/quickstart.md`：逐节跑通并记录实际输出；失败项写成"未验证"，不改写为通过。
- [x] T113 池扩展实测，在 `scripts/superpod_pool_bench.py`：1/2/4/8 线程的 L1 墙钟与 CPU 利用率，决定默认池大小并写入 `validation.md`。
- [x] T114 发布闸门，在 `specs/016-video-agent-superpod/validation.md`：SP0 基线已登记、`gt_v2` 未回归、provisional SC 已回填；缺任一项时结论只能是"未验证"。

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 Setup**：无依赖，可立即开始。
- **Phase 2 Foundational**：依赖 Setup；**阻塞所有用户故事**。
- **Phase 3 US1**：依赖 Foundational。MVP。
- **Phase 4 US2**：依赖 US1（候选窗口来自粗扫）。
- **Phase 5 US3**：估算与降档单元可并行；端到端验收依赖 US1。
- **Phase 6 US4**：可与 US1/US2 并行（不同模块 `geo/` + `sat.py`），共享调度器与覆盖账本。
- **Phase 7 US5**：依赖 US1（有池与调度才有故障语义）。
- **Phase 8 US6**：依赖 US1–US5（要能回放全部 worker）。
- **Phase 9 Polish**：依赖所有需要的用户故事完成。

### 用户故事依赖

```text
US1 (P1, MVP) ──┬── US2 (P1)
                ├── US3 (P2, 端到端)
                ├── US5 (P3)
                └── US6 (P3) ← 还需 US2/US4 的 worker 才完整
US4 (P2) ───────┘（可与 US1/US2 并行；US6 依赖它才能回放 tile 结果）
```

### 阶段内顺序

1. 测试先写并确认失败（T007–T012、各故事的测试任务）；
2. 模型/契约 → 服务/调度 → 端点/CLI → 集成；
3. 同一文件的任务不得并行（如 `run.py`、`scheduler.py`、`superpod.js`）。

### Parallel Opportunities

- Setup：T002–T006 可并行（不同文件）。
- Foundational：T007–T025、T028–T036 中标记 [P] 的可并行；T026（run.py）只串行。
- US1：T041/T042/T043 可并行（不同 worker 文件）；T044–T048 串行。
- US2：T053/T054 并行；T055/T056 同文件需串行。
- US4：T077–T080 四个 geo 模块可并行。
- Polish：T103–T106、T109–T110 可并行。

---

## Parallel Example: User Story 1

```bash
# 三个 worker 文件互不重叠，可同时开工
Task: "T041 实现 L0 全片扫描 in src/panoptes/agent/superpod/workers/l0.py"
Task: "T042 实现索引复用 worker in src/panoptes/agent/superpod/workers/index_reuse.py"
Task: "T043 实现 L1 片段 worker in src/panoptes/agent/superpod/workers/segment.py"

# 三个单测文件互不重叠
Task: "T037 单测 L0 覆盖 100%"
Task: "T038 单测片段切分与重叠"
Task: "T039 单测索引复用决策"
```

---

## Implementation Strategy

### MVP First（US1）

1. Phase 1 + Phase 2（SP0 地基，含基线与契约）；
2. Phase 3（US1 粗扫）；
3. **STOP and VALIDATE**：用 60s/10min 视频验证候选、覆盖、成本；
4. 没有真实 1h 视频时，把 SC-001 标"未校准"，不得写具体加速比。

### Incremental Delivery

1. SP0（Foundational）→ 基线与契约可交付；
2. + US1 → 粗扫可用（MVP）；
3. + US2 → 细看与证据可用；
4. + US3/US5 → 预算与韧性可用；
5. + US4 → 卫星可用；
6. + US6 + Polish → 可审计、可对比、可发布。

### 并行团队建议

- 2 人：A 做 Foundational + US1；B 做 `geo/` + US4。
- 3 人：A 做 US1/US3；B 做 US2/US6；C 做 US4/US5。
- 任何情况下 `run.py`、`scheduler.py`、`superpod.js` 同一时刻只允许一个所有者。

---

## Traceability（FR/SC → 任务）

| 需求 | 任务 |
|---|---|
| FR-001（真实元数据） | T044 |
| FR-002（任务图/稳定 ID/依赖） | T011, T017 |
| FR-003（重叠与去重） | T017, T018, T038 |
| FR-004（默认片段粒度） | T017, T018 |
| FR-005（帧级显式能力） | T062 |
| FR-006（tile/仿射/CRS） | T073, T074, T077, T078, T079, T080 |
| FR-007（只声明自己范围） | T011, T019 |
| FR-008（各类上限） | T003, T023 |
| FR-009（漏斗：全片不跑细看） | T018, T044 |
| FR-010（受理时给计划） | T018, T070 |
| FR-011（worker 注册表） | T021, T082 |
| FR-012（结构化证据） | T013, T021, T053 |
| FR-013（非确定性/版本） | T013, T021 |
| FR-014（七态错误） | T021, T090 |
| FR-015（帧级绑子问题） | T011, T049, T054 |
| FR-016（结果可追溯） | T013, T016, T061 |
| FR-017（稳定实体编号） | T043 |
| FR-018（输入不足声明） | T043, T054 |
| FR-019（版本弃用） | T021 |
| FR-020（协调器维护状态） | T023, T024 |
| FR-021（证据黑板） | T016, T055 |
| FR-022（去重/冲突保留） | T055 |
| FR-023（Claim 关联证据） | T055, T056 |
| FR-024（每轮增益记录） | T024, T057 |
| FR-025（停止条件） | T024, T057 |
| FR-026（覆盖合并/否定） | T019 |
| FR-027（部分结果） | T026, T064, T068 |
| FR-028（不可用/限流降档） | T023, T067, T087 |
| FR-029（池/背压） | T022, T023 |
| FR-030（批处理/池化） | T022, T103 |
| FR-031（hedge/重试） | T088, T089 |
| FR-032（预估算） | T018, T070 |
| FR-033（缓存） | T025, T094 |
| FR-034（取消） | T065, T069 |
| FR-035（水平扩展/指标） | T032, T091 |
| FR-036（单协调器/队列上限） | T024, T091 |
| FR-037（首证据 vs 最终） | T026, T099 |
| FR-038（尺寸/CRS/仿射） | T077 |
| FR-039（overview + 重叠 tile） | T078, T081 |
| FR-040（批量检测，不逐 tile 调 VLM） | T080, T081 |
| FR-041（候选 tile 带问题） | T081 |
| FR-042（父图坐标合并） | T074, T080 |
| FR-043（逐 tile 覆盖/失败） | T082, T083 |
| FR-044（分块读取/内存上限） | T077, T076 |
| FR-045（同预算基线） | T036, T097, T095 |
| FR-046（消融） | T103 |
| FR-047（指标集合） | T104 |
| FR-048（时序绑定） | T052 |
| FR-049（卫星测试） | T075, T076 |
| FR-050（一致性/冲突指标） | T104 |
| FR-051（加速声明门禁） | T105, T114 |
| FR-052（四态区分） | T026, T032, T090 |
| FR-053（租户隔离/同形 404） | T015, T031 |
| FR-054（配额/不借算力） | T071 |
| FR-055（worker 白名单） | T021, T107 |
| FR-056（不可信输入） | T107 |
| FR-057（身份红线） | T107 |
| FR-058（产物保留/脱敏） | T108 |
| FR-059（运行记录完整） | T099, T100 |
| FR-060（能力边界） | T101 |
| FR-061（L0 100%） | T037, T041 |
| FR-062（gt_v2 门禁） | T105 |
| FR-063（领域无关） | T106 |
| FR-064（索引复用） | T039, T042 |
| FR-065（帧级升档/不拒绝） | T011, T062 |
| FR-066（model_quotes） | T013, T056, T061 |
| FR-067（卫星不重投影/200MP） | T076, T079 |
| SC-001（1h 粗扫，provisional） | T036, T113, T114 |
| SC-002（帧级默认 0） | T038, T062 |
| SC-003（窗口误差） | T051 |
| SC-004（覆盖声明） | T040, T046, T083 |
| SC-005（尾延迟） | T085, T086 |
| SC-006（tile 召回/重复/坐标） | T075 |
| SC-007（失败部分结果） | T065, T090, T092, T064 |
| SC-008（估算/配额） | T063, T071 |
| SC-009（重放） | T093, T096, T102 |
| SC-010（安全） | T107 |
| SC-011（消融/基线） | T095, T103, T114, T102 |
| SC-012（协调开销） | T103, T104 |
| SC-013（首证据 p95，provisional） | T036, T113, T114 |
| SC-014（tile p95，provisional） | T036, T113, T114 |
| SC-015（双语） | T004, T092 |
| SC-016（L0 覆盖） | T037 |
| SC-017（索引复用） | T039, T040 |
| SC-018（回归表） | T105 |
| SC-019（池化消融） | T103 |
| SC-020（缓存审计） | T025, T094 |
| SC-021（队列可观测） | T091, T032 |

---

## 2026-10-30 真实卫星实测后的修复（T115–T120）

- [x] T115 `geo/raster.py` 新增 `RasterReader`：一次 `load()`、多次裁块；修复 N 个 tile 重复解码整图（320 tiles 267s→0.1s），并统一 200MP/Pillow 解码保护口径。
- [x] T116 `worker/base.build_result` 按别名序列化：修复内存结果 `entity_class` 与 `results.jsonl` `class` 不一致，导致合并后所有目标变成 `object`。
- [x] T117 卫星扫描接入感知池、候选视觉接入视觉池，`--pools` 生效；新增 `tile_zh/tile_en` 提示词与 `--no-vision`、`--detector yolox` CLI。
- [x] T118 新增 `detector_unverified` 降级：非卫星/俯视检测器配置标 `partial`，`versions.models.detector` 落盘，0 命中不得当无目标。
- [x] T119 用 Maxar Open Data 两幅真实 GeoTIFF（Adıyaman 112.9MP / Lahaina 11.5MP）实测扫描与找船延迟；结果与限制见 `validation.md` §2.1。
- [x] T120 刷新 4A 现状图：`architecture-4a.html` 增加 016 能力/技能/数据/IA 节点与 015/016 Spec 行；重建 zh/en PPTX 与 `shots-4a` 截图。

## 2026-10-30 平台图像入口与前端提交（T121–T125）

- [x] T121 V17 迁移：`videos.media_kind` / `videos.media_meta_json` + 索引；`repo.create_video`/`list_videos` 支持媒体类型，`/api/videos` 默认只列视频，`?media_kind=image` 列影像。
- [x] T122 `POST /api/superpod/images`：上传 GeoTIFF/TIFF/PNG/JPEG/WebP/BMP，读取尺寸/仿射/CRS，写 `images/` 对象键与 `original_image` 存储记录；错误码 `unsupported_image` / `image_unreadable` / `upload_too_large`。
- [x] T123 `POST /api/superpod/runs` 受理 `media_kind=image`：校验媒体类型、detector/vision 组合、YOLOX 权重与多模态档案；返回 `granularity=tile`、`estimated.tiles`、`detector`/`vision`。
- [x] T124 `tasks.py` 图像 argv：传 `--image --image-max-mp --detector ... --no-vision`；`vision=false` 时不向子进程注入模型凭证；缺失媒体用 `task_media_missing`。
- [x] T125 前端：`superpod.html` 新增"新建并行分析"表单（视频选择/影像上传、问题、检测器、视觉开关、并发池）；聊天页新增 `superpod` 模式与 `spr_*` 运行直链；`api.js` 增加 `uploadImage`/`createSuperpodRun`。

---

## Notes

- `[P]` = 不同文件、无未完成依赖；同文件任务一律串行。
- 每个故事必须能独立验收；跨故事共享的代码只放 Foundational。
- 测试必须先失败再实现；fixture 结果只能证明契约与降级，不能作为召回/精度结论。
- 提交按主题分组；涉及提示词/模型/管线参数的提交必须附 `gt_v2` 对比表。
- 任何"更快/更准"的对外表述必须同时有同预算基线 + 消融（FR-051）。
