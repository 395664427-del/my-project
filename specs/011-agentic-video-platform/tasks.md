# Tasks: Agentic Video Platform（统一入口与 Agent 编排）

> **实现状态（2026-10-23）**：本表勾选项表示有代码与测试；未勾选表示未完成或仅有部分实现。
> 已实现/部分实现/未验证的边界见 [validation.md](validation.md)，不要把未勾选项当成已完成。
> 迁移为 v6–v10 加法；A3 仍提交既有 P0–P6，Recipe 尚未驱动引擎内部阶段。

**Input**: Design documents from `specs/011-agentic-video-platform/`

**Prerequisites**: [plan.md](plan.md)、[spec.md](spec.md)、[research.md](research.md)、[data-model.md](data-model.md)、[contracts/](contracts/)、[quickstart.md](quickstart.md)

**Tests**: 本任务表包含测试任务。理由：项目宪法要求证据链/双语/回归门禁，plan 的 Acceptance & Verification 也以 contract/unit/integration 为验收；不是可选 TDD，而是交付门禁。

**Organization**: 按用户故事分组；每个故事可独立实现、独立测试、独立演示。Phase 1–2 为共享基础，Phase 3–10 对应 US1–US8，Phase 11 为横切收口。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 仅用户故事阶段使用（US1–US8）
- 每个任务包含明确文件路径与验收动作

## Path Conventions

- 源码：`src/panoptes/`
- 测试：`tests/unit/`、`tests/integration/`、`tests/contract/`
- Web：`web/`
- 部署：`deploy/`
- 规格/契约：`specs/011-agentic-video-platform/`

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 建立新包骨架、配置、测试夹具与可选依赖；不改变运行行为。

- [X] T001 Create new package skeletons and `__init__.py` files for `src/panoptes/agent/intent.py`, `src/panoptes/agent/planning.py`, `src/panoptes/agent/composer.py`, `src/panoptes/agent/memory.py`, `src/panoptes/agent/recipes/`, `src/panoptes/capabilities/`, `src/panoptes/evidence/`, `src/panoptes/packs/`, `src/panoptes/interfaces/{mcp,a2a,cli}/`
- [X] T002 [P] Add optional `interop` extra (MCP/A2A) to `pyproject.toml`; keep base install unchanged and document missing-extra behavior
- [X] T003 [P] Add agent/capability/evidence config fields and feature flags in `src/panoptes/platform/config.py` (ladder thresholds, routing policy, MCP/A2A enable, retention)
- [X] T004 [P] Extend schema helpers in `src/panoptes/contracts.py` for loading/validating `contracts/*.schema.json`
- [X] T005 [P] Add mock model/retrieval/evidence fixtures in `tests/fixtures/agent.py` and pytest markers in `tests/conftest.py`
- [X] T006 [P] Add additive migration scaffolding and feature flags in `src/panoptes/platform/migrations.py`
- [X] T007 [P] Add i18n namespaces for agent/plan/evidence/alerts in `src/panoptes/i18n/strings.py` and `web/app/i18n.js`
- [X] T008 [P] Add contract-test base utilities in `tests/contract/conftest.py` (schema load, bilingual assertion, tenant-scope assertion)

**Checkpoint**: 包骨架、配置、测试夹具就绪；运行代码行为不变。

---

## Phase 2: Foundational（阻塞所有用户故事）

**Purpose**: 契约、模型、存储、策略与路由的最小公共底座。**任何用户故事开始前必须完成。**

- [X] T009 Create Observation model and validators in `src/panoptes/evidence/models.py` (FR-025/026/079; data-model §6; `contracts/observation.schema.json`)
- [X] T010 Create Claim model, state machine, and confirmed-evidence rules in `src/panoptes/evidence/models.py` (FR-027/080; `contracts/claim.schema.json`)
- [X] T011 Create evidence store/repo in `src/panoptes/evidence/store.py` and `src/panoptes/platform/repo.py` (FR-025/026/085; tenant+user filtering)
- [X] T012 [P] Create CapabilityDescriptor model + registry loader in `src/panoptes/capabilities/registry.py` (FR-017/018/024; `contracts/capability.schema.json`)
- [X] T013 [P] Create PackManifest schema/loader in `src/panoptes/packs/schema.py` and `src/panoptes/packs/loader.py` (FR-059/063/064; `contracts/pack-manifest.schema.json`)
- [X] T014 [P] Create RecipeSpec schema and validation in `src/panoptes/agent/recipes/schema.py` (FR-060/083; `contracts/recipe.schema.json`)
- [X] T015 Create RunRecord writer and replay bundle in `src/panoptes/agent/run_record.py` (FR-070/085; `contracts/run-record.schema.json`)
- [X] T016 Create Event v4 adapter (v3 read/write compatibility) in `src/panoptes/models/event_v4.py` (FR-025/032; `contracts/event-v4.md`)
- [X] T017 Add additive DB migrations for `agent_plans`, `observations`, `claims`, `claim_evidence`, `routing_decisions`, `pack_versions`, `recipe_runs`, `recipe_steps`, `benchmark_cards` in `src/panoptes/platform/migrations.py` (FR-025–032/070)
- [X] T018 Add stable error taxonomy constants/helpers in `src/panoptes/agent/errors.py` and map to API shape in `src/panoptes/platform/messages.py` (FR-075; `contracts/error-taxonomy.md`)
- [X] T019 Integrate agent/recipe calls with `HarnessBudget` in `src/panoptes/agent/harness/budget.py` and `src/panoptes/agent/harness/runtime.py` (FR-015; no bypass)
- [X] T020 Add tool specs/policy entries for intent/plan/evidence/capability/recipe tools in `src/panoptes/agent/harness/specs.py` and `policy.py` (FR-010/067/087)
- [X] T021 Add plan confirmation token service (one-time, scope/cost hash bound) in `src/panoptes/agent/planning.py` and `src/panoptes/platform/security.py` (FR-007/013/084)
- [X] T022 [P] Add SSE event bus for run lifecycle in `src/panoptes/platform/events.py` (FR-016/052)
- [X] T023 [P] Add API router skeleton and dependency wiring for `/api/v1/agent/*`, `/api/v1/evidence/*`, `/api/v1/claims/*` in `src/panoptes/platform/app.py` (FR-052/076)
- [X] T024 [P] Contract tests for Observation/Claim/Capability/Pack/Recipe/RunRecord/UISpec in `tests/contract/test_agent_contracts.py` (FR-017/025/026/059/060/083)
- [X] T025 [P] Event v3→v4→v3 compatibility tests in `tests/contract/test_event_v4.py` (FR-025/032)
- [X] T026 [P] Bilingual contract tests (missing zh/en fails) in `tests/contract/test_bilingual_contract.py` (FR-031/073)
- [X] T027 [P] Tenant/user isolation tests for new tables/APIs in `tests/integration/test_agent_tenant_isolation.py` (FR-051/057/074)
- [X] T028 [P] Claim state/binder unit tests in `tests/unit/test_claim_state.py` (FR-027/080)
- [X] T029 [P] Capability registry/router unit tests in `tests/unit/test_capability_router.py` (FR-017/018/024)
- [X] T030 [P] Recipe DAG validation unit tests (cycles, missing deps, budgets) in `tests/unit/test_recipe_dag.py` (FR-060/083)
- [X] T031 [P] Add baseline freeze script for SC-005/SC-015/SC-016 in `scripts/freeze_agent_baseline.py` (plan Phase 0; `gt_v2` alone insufficient)

**Checkpoint**: Foundation ready — 证据/能力/包/Recipe/运行记录/策略/SSE/迁移可被所有故事复用。

---

## Phase 3: User Story 1 — 统一视频问答（Priority: P1）🎯 MVP

**Goal**: 一个入口理解意图与槽位，选择 A0–A4 档位；A0–A2 直接回答，A3/A4 先给计划与确认；每个回答声明证据覆盖范围。

**Independent Test**: 用同一段视频分别问“画面里有没有人”“找白色面包车”“有没有交通事故”，验证系统选择不同档位、不把所有问题送入固定管线；A3 未确认前不创建任务。

### Tests for User Story 1

- [X] T032 [P] [US1] Contract test for `POST /api/v1/chat` request/response branches in `tests/contract/test_chat_api.py` (FR-001/052/076)
- [X] T033 [P] [US1] Integration test Answer Ladder A0–A3 + no-task-before-confirm in `tests/integration/test_answer_ladder.py` (FR-002/007/008/077/078)
- [X] T034 [P] [US1] Unit test three-layer intent + slot filling + constraints in `tests/unit/test_intent.py` (FR-002–005)

### Implementation for User Story 1

- [X] T035 [US1] Implement intent/slot models and JSON contract in `src/panoptes/agent/intent.py` (FR-002/003/005)
- [X] T036 [US1] Implement L1 deterministic rules (buttons/ids/continue/time/camera/pack) in `src/panoptes/agent/intent_rules.py` (FR-002)
- [X] T037 [US1] Implement L2/L3 model prompts, parsers, confidence and unsupported/unclear handling in `src/panoptes/agent/intent_model.py` (FR-002/006)
- [X] T038 [US1] Implement slot filling, hard/soft constraint persistence, clarification loop in `src/panoptes/agent/intent.py` (FR-003/004/005)
- [X] T039 [US1] Implement Answer Ladder selector and cost/evidence estimation in `src/panoptes/agent/planning.py` (FR-007/008/077)
- [X] T040 [US1] Implement G4C plan builder, plan preview and degradation risks in `src/panoptes/agent/planning.py` (FR-009/084)
- [X] T041 [US1] Implement plan confirmation/expiry/replan invalidation using T021 in `src/panoptes/agent/planning.py` (FR-007/013/084)
- [X] T042 [US1] Implement answer composer with evidence coverage (A0 no video, A2 observed frames) in `src/panoptes/agent/composer.py` (FR-028/078/029)
- [X] T043 [US1] Extend `POST /api/v1/chat` for attachments/context/intent/plan/answer/confirmation in `src/panoptes/platform/app.py` (FR-001/052/076)
- [X] T044 [US1] Add CLI `panoptes agent ask` and `panoptes agent plan` in `src/panoptes/cli.py` (FR-052/053)
- [X] T045 [US1] Wire conversation attachments and context into messages in `src/panoptes/platform/conversations.py` (FR-001/005)
- [X] T046 [US1] Add Web chat answer/plan/confirmation cards and bilingual strings in `web/app/views/chat.js` and `web/app/i18n.js` (FR-007/016/028/031)

**Checkpoint**: US1 独立可演示：A0–A2 回答、A3/A4 计划预览、确认前无任务。

---

## Phase 4: User Story 2 — 视频检索（Priority: P1）

**Goal**: 文/图/视频/任务内检索统一为 Agent 工具；返回来源、时刻、分档、依据与可执行动作；服务不可用与无结果严格区分。

**Independent Test**: 用文字、图片、视频各发起一次检索；结果包含来源/时刻/分档/citation；索引不可用时返回 `index_unavailable`。

### Tests for User Story 2

- [X] T047 [P] [US2] Contract test search modes/filters/result shape in `tests/contract/test_search_api.py` (FR-033–037)
- [X] T048 [P] [US2] Integration test text/image/video retrieval + similarity-not-identity in `tests/integration/test_agent_search.py` (FR-033/035/048)

### Implementation for User Story 2

- [X] T049 [US2] Add retrieval capability descriptors and active-profile declarations in `src/panoptes/retrieval/service.py` and `src/panoptes/capabilities/registry.py` (FR-017/024/036)
- [X] T050 [US2] Add agent `search_videos` tool wrapper in `src/panoptes/agent/search_tools.py` (FR-033/052)
- [X] T051 [US2] Add scope filters (tenant/library/video/task/time/camera/pack) in `src/panoptes/retrieval/service.py` (FR-034)
- [X] T052 [US2] Differentiate index unavailable vs zero results in retrieval service/API in `src/panoptes/retrieval/service.py` and `src/panoptes/platform/app.py` (FR-036; error-taxonomy)
- [X] T053 [US2] Bind search hits to Observation/Citation in `src/panoptes/evidence/binder.py` (FR-021/029/035)
- [X] T054 [US2] Add Web search modes/filter UI and "similar ≠ same" labels in `web/app/views/search.js` (FR-033/034/035)
- [X] T055 [US2] Add CLI `panoptes agent search` in `src/panoptes/cli.py` (FR-052/053)
- [X] T056 [US2] Integrate A1 retrieval answers into US1 composer in `src/panoptes/agent/composer.py` (FR-028/078)
- [X] T057 [US2] Add similarity/identity redline tests in `tests/contract/test_product_redlines.py` (FR-035/048)

**Checkpoint**: US2 独立可演示：三种查询、范围过滤、引用、不可用降级。

---

## Phase 5: User Story 3 — 深度分析与证据报告（Priority: P1）

**Goal**: A3/A4 走声明式 Recipe DAG；运行可见、证据可查、报告可引用；Event v3 兼容；测量优先；诚实降级。

**Independent Test**: 对交通视频确认 A3；运行中可见阶段/成本/降级；报告中每条 Claim 可点回 Observation/帧/测量；无模型时明确降级。

### Tests for User Story 3

- [X] T058 [P] [US3] Contract tests for evidence/claim/citation + confirmed threshold in `tests/contract/test_evidence_contract.py` (FR-025–027/080/086)
- [X] T059 [P] [US3] Integration test recipe run + checkpoints + SSE + budget in `tests/integration/test_recipe_run.py` (FR-009–016/083)
- [X] T060 [P] [US3] Integration test report/citation click-through + bilingual in `tests/integration/test_report_citation.py` (FR-028–032)

### Implementation for User Story 3

- [X] T061 [US3] Implement recipe DAG runtime (topological order, parallel, checkpoints, retry, replan, budget) in `src/panoptes/agent/recipes/runtime.py` (FR-009–016/083/084)
- [X] T062 [US3] Implement recipe registry and built-in `deep_anomaly_v1` in `src/panoptes/agent/recipes/builtin.py` (FR-060/061/083)
- [X] T063 [US3] Create traffic pack manifest + `deep_anomaly_v1` recipe declaring existing event types/thresholds/prompts/measurements in `src/panoptes/packs/builtin/traffic.py` (FR-059–060; behavior unchanged)
- [X] T064 [US3] Implement evidence binder/fusion (support/counter, measurement priority) in `src/panoptes/evidence/binder.py` (FR-027/080)
- [X] T065 [US3] Implement report/dossier composer with citations/limitations/cost in `src/panoptes/agent/composer.py` (FR-028–030)
- [X] T066 [US3] Implement Event v4 writer and v3 read view in `src/panoptes/models/event_v4.py` (FR-025/032)
- [X] T067 [US3] Emit run/step/observation/claim events over SSE in `src/panoptes/platform/events.py` and `src/panoptes/platform/app.py` (FR-016/070)
- [X] T068 [US3] Persist plans/runs/steps/decisions/routing in `src/panoptes/platform/repo.py` (FR-014/070/085)
- [X] T069 [US3] Add evidence/claim/run API endpoints in `src/panoptes/platform/app.py` (FR-029/052/086)
- [X] T070 [US3] Add report/evidence drawer UI and citation navigation in `web/app/views/report.js` and `web/app/views/analysis.js` (FR-016/029/030)
- [X] T071 [US3] Add CLI `status --follow`, `evidence`, `claims`, `report` in `src/panoptes/cli.py` (FR-016/052)
- [X] T072 [US3] Wire budget/checkpoint/correction into recipe steps in `src/panoptes/agent/recipes/runtime.py` and `src/panoptes/agent/harness/budget.py` (FR-012/015)
- [X] T073 [US3] Map failures/timeouts/skips to error taxonomy and run record in `src/panoptes/agent/errors.py` and `src/panoptes/platform/repo.py` (FR-075)
- [X] T074 [US3] Add bilingual report templates and pack labels in `src/panoptes/packs/builtin/traffic.py` and `src/panoptes/i18n/strings.py` (FR-031)
- [X] T075 [US3] Run `gt_v2` migration comparison (old vs new traffic pack) in `eval/agent_harness.py` and record results (FR-032; plan VI)

**Checkpoint**: US3 独立可演示：A3 计划确认、Recipe 执行、证据/报告/引用、v3 兼容、降级。

---

## Phase 6: User Story 4 — 风险预警与建议闭环（Priority: P1）

**Goal**: 按 pack 定义生成预警、建议、责任队列与处置状态；写操作提议+确认；反馈进评测不改历史。

**Independent Test**: 用已知风险视频触发预警；完成确认→派发→复核→解决；高风险进人工复核；误报反馈进评测。

### Tests for User Story 4

- [X] T076 [P] [US4] Contract test alerts/actions/confirmation in `tests/contract/test_alerts_api.py` (FR-038–044)
- [X] T077 [P] [US4] Integration test alert lifecycle + high-risk review + feedback in `tests/integration/test_alert_lifecycle.py` (FR-038–044)

### Implementation for User Story 4

- [X] T078 [US4] Implement alert/recommendation/disposition models and store in `src/panoptes/platform/alerts.py` (FR-038–041)
- [X] T079 [US4] Add notification adapters (Web/Webhook/email/IM/SIEM) with redaction in `src/panoptes/platform/notifications.py` (FR-040)
- [X] T080 [US4] Add actions API with confirmation/idempotency in `src/panoptes/platform/app.py` (FR-042/069)
- [X] T081 [US4] Add alert/review UI and state transitions in `web/app/views/events.js` (FR-039/041/044)
- [X] T082 [US4] Route feedback to eval/memory without rewriting history in `src/panoptes/platform/alerts.py` and `src/panoptes/eval/feedback.py` (FR-043)
- [X] T083 [US4] Add high-risk/low-confidence review queue in `src/panoptes/platform/alerts.py` and `web/app/views/events.js` (FR-044)
- [X] T084 [US4] Add product redline tests (no identity/liability, no auto-conclusion) in `tests/contract/test_product_redlines.py` (FR-048; constitution)

**Checkpoint**: US4 独立可演示：预警→建议→确认→派发→复核→误报→评测。

---

## Phase 7: User Story 5 — 多视频/多摄像头调查（Priority: P2）

**Goal**: 统一时间线、候选关联、覆盖缺口、未解释时段；只做外观相似线索，不做身份确认。

**Independent Test**: 三段带时间元数据的视频发起调查；输出时间线/关联/缺口；无身份结论；拒绝“确认嫌疑人身份”。

### Tests for User Story 5

- [X] T085 [P] [US5] Contract test timeline/dossier/coverage-gap shape in `tests/contract/test_dossier_api.py` (FR-045–049)
- [X] T086 [P] [US5] Integration test multi-video redlines + time alignment in `tests/integration/test_multi_video.py` (FR-045–049)

### Implementation for User Story 5

- [X] T087 [US5] Add multi-video/time-range scope handling to planner in `src/panoptes/agent/planning.py` (FR-045)
- [X] T088 [US5] Implement timeline builder with timezone/clock/drift assumptions in `src/panoptes/agent/timeline.py` (FR-046)
- [X] T089 [US5] Implement appearance-similar candidate links + coverage gaps in `src/panoptes/agent/investigation.py` (FR-047/048/049)
- [X] T090 [US5] Implement dossier composer (timeline/links/gaps/next steps) in `src/panoptes/agent/composer.py` (FR-049)
- [X] T091 [US5] Add camera/site metadata queries and empty-map handling in `src/panoptes/platform/repo.py` and `web/app/views/search.js` (FR-047)
- [X] T092 [US5] Add dossier UI/timeline/candidate cards in `web/app/views/dossier.js` and `web/index.html` (FR-049/073)

**Checkpoint**: US5 独立可演示：多视频调查简报；红线可见。

---

## Phase 8: User Story 6 — 云端/本地/边缘多形态部署（Priority: P2）

**Goal**: cloud/on-prem/hybrid/edge/air-gapped profile；同一 pack/recipe 复用；断网、同步、冲突如实处理。

**Independent Test**: 本地部署完成一次分析且数据不出域；边缘断网继续分析并恢复同步；中心专属能力请求明确不可用。

### Tests for User Story 6

- [X] T093 [P] [US6] Contract test deployment profile capabilities/limitations in `tests/contract/test_deployment_profile.py` (FR-050/054/055)
- [X] T094 [P] [US6] Integration test edge offline/cache/sync/conflict in `tests/integration/test_edge_sync.py` (FR-054)

### Implementation for User Story 6

- [X] T095 [US6] Add `deploy/profiles/{cloud,on_prem,hybrid,edge,air_gapped}.yml` with capability/data-residency/model placement (FR-050)
- [X] T096 [US6] Implement edge sync/conflict handling (preserve both observations) in `src/panoptes/platform/edge.py` (FR-054)
- [X] T097 [US6] Add offline bundle build/sign/verify script in `scripts/build_offline_bundle.py` (FR-055)
- [X] T098 [US6] Add deployment guide and profile matrix in `docs/agentic-video-platform/deployment.md` (FR-050/055)
- [X] T099 [US6] Declare per-profile capability limits in registry/API/UI in `src/panoptes/capabilities/registry.py` and `web/app/views/models.js` (FR-019/024/050)
- [X] T100 [US6] Add profile/edge tests for retention/deletion/tenant scope in `tests/integration/test_edge_retention.py` (FR-057/074)

**Checkpoint**: US6 独立可演示：五种 profile 的声明与至少 edge 断网/恢复路径。

---

## Phase 9: User Story 7 — 开放接口与生态（Priority: P2）

**Goal**: Web/CLI/REST/MCP/A2A 同一 Agent Core；写操作确认；能力对等矩阵真实；A2UI 安全渲染。

**Independent Test**: 用 CLI/API/MCP 各完成提交→状态→证据/报告；MCP 写操作返回确认；A2A 需确认时 `input-required`；矩阵未实现项标不可用。

### Tests for User Story 7

- [X] T101 [P] [US7] Contract test MCP tools/resources/prompts + write confirmation in `tests/contract/test_mcp_tools.py` (FR-052/053/087)
- [X] T102 [P] [US7] Contract test A2A Agent Card/task states/input-required in `tests/contract/test_a2a.py` (FR-052)
- [X] T103 [P] [US7] Integration test parity matrix + SSE event ordering in `tests/integration/test_parity_sse.py` (FR-016/052/053)

### Implementation for User Story 7

- [X] T104 [US7] Implement MCP server transport/auth in `src/panoptes/interfaces/mcp/server.py` (FR-052/067/087)
- [X] T105 [US7] Implement MCP tools (`search_videos`, `get_video`, `get_task`, `get_report`, `get_evidence`, `get_capabilities`, `list_packs`, `start_analysis`, `confirm_analysis`) in `src/panoptes/interfaces/mcp/tools.py` (FR-052/087)
- [X] T106 [US7] Implement A2A adapter (Agent Card, task lifecycle, streaming) in `src/panoptes/interfaces/a2a/agent.py` (FR-052)
- [X] T107 [US7] Generate parity matrix from real capability state in `src/panoptes/interfaces/parity.py` and expose `/api/v1/agent/parity` in `src/panoptes/platform/app.py` (FR-053)
- [X] T108 [US7] Add CLI parity commands and `--json` output in `src/panoptes/cli.py` (FR-052/053)
- [X] T109 [US7] Implement A2UI component registry/safe renderer in `web/app/a2ui.js` (FR-052/073)
- [X] T110 [US7] Implement Chat + Canvas plan/progress/evidence cards in `web/app/views/chat.js` and `web/app/views/analysis.js` (FR-016/028/052)
- [X] T111 [US7] Implement action confirmation/interrupt UI for write operations in `web/app/views/chat.js` and `web/app/views/events.js` (FR-013/042/069)
- [X] T112 [US7] Add interop-extra fallback tests (`capability_unavailable`) in `tests/contract/test_interop_fallback.py` (FR-024/052)
- [X] T113 [US7] Add MCP poisoning/rug-pull/over-agency red-team tests in `tests/security/test_mcp_redteam.py` (FR-066–069/087)

**Checkpoint**: US7 独立可演示：五入口核心操作对等；写操作确认；矩阵真实。

---

## Phase 10: User Story 8 — 领域包与算法扩展（Priority: P2）

**Goal**: 新增领域只加 pack+recipe+eval；manifest/版本/成熟度/租户覆盖/灰度/回滚；核心零领域词。

**Independent Test**: 新增 water_level 或 crowd pack，不改 `agent/`/`evidence/`/`platform/` 核心；pack 校验/评测/灰度/回滚通过。

### Tests for User Story 8

- [X] T114 [P] [US8] Contract test pack boundary + zero-core-change rule in `tests/contract/test_pack_boundary.py` (FR-062/063)
- [X] T115 [P] [US8] Integration test second pack (water_level/crowd) end-to-end in `tests/integration/test_second_pack.py` (FR-059–064)

### Implementation for User Story 8

- [X] T116 [US8] Implement pack loader with tenant overrides/version pinning/maturity in `src/panoptes/packs/loader.py` (FR-063/064)
- [X] T117 [US8] Move remaining traffic-specific branches/templates from `src/panoptes/pipeline/` and `src/panoptes/models/` into pack hooks; keep `src/panoptes/scenario/` as compat loader (FR-059/062)
- [X] T118 [US8] Add second pack `src/panoptes/packs/builtin/water_level.py` (or `crowd.py`) with manifest/recipe/prompts/eval (FR-059–062)
- [X] T119 [US8] Implement maturity gates/gray release/rollback in `src/panoptes/packs/loader.py` and `src/panoptes/platform/repo.py` (FR-063/064)
- [X] T120 [US8] Add extension registration for algorithms/rules/report snippets/UI components in `src/panoptes/capabilities/registry.py` and `src/panoptes/packs/loader.py` (FR-065)
- [X] T121 [US8] Add pack CLI (`packs`, `recipes`, `pack validate`) in `src/panoptes/cli.py` (FR-052/063)
- [X] T122 [US8] Add pack authoring/eval docs in `docs/agentic-video-platform/packs.md` (FR-059–063)
- [X] T123 [US8] Add per-pack eval gate/benchmark card in `eval/agent_harness.py` and `src/panoptes/packs/loader.py` (FR-071)

**Checkpoint**: US8 独立可演示：第二个领域零核心改动；包可校验/评测/灰度/回滚。

---

## Phase 11: Polish & Cross-Cutting Concerns

**Purpose**: 评测、安全、可访问性、性能、文档与最终回归；影响多个故事。

- [X] T124 [P] Implement per-pack eval harness and baseline comparison in `eval/agent_harness.py` (FR-071; SC-003/005/015)
- [X] T125 [P] Implement trajectory evaluation (intent/plan/tool/evidence) in `eval/trajectory.py` (FR-070/071)
- [X] T126 [P] Implement pass^k stability metric in `eval/metrics.py` (FR-071)
- [X] T127 [P] Add agent security red-team suite (injection, tool poisoning, excessive agency, cross-tenant) in `tests/security/test_agent_redteam.py` (FR-066–069)
- [X] T128 [P] Add accessibility audit (keyboard/reader/contrast) in `web/tools/a11y_audit.py` and tests (FR-073)
- [X] T129 [P] Add bilingual completeness audit for new strings in `scripts/i18n_audit.py` (FR-031/073)
- [X] T130 [P] Add budget/latency/cost attribution tests in `tests/integration/test_budget_gate.py` (FR-015/056; SC-014)
- [X] T131 [P] Add full tenant isolation regression in `tests/integration/test_tenant_isolation.py` (FR-051/057/074; SC-010)
- [X] T132 [P] Update README/architecture/quickstart with implemented vs not implemented in `README.md`, `docs/architecture.md`, `specs/011-agentic-video-platform/quickstart.md` (FR-075)
- [X] T133 Run Web smoke and bilingual checks in `web/tools/smoke.py` (FR-031/073)
- [X] T134 Remove dead code/duplicate paths introduced during migration in `src/panoptes/` (FR-075)
- [X] T135 Run full regression (`pytest tests/unit tests/integration tests/contract -q`) and record results in `specs/011-agentic-video-platform/validation.md` (all SC)
- [X] T136 Run performance/cost benchmark and record baseline in `eval/agent_baseline.json` (SC-001/005/014/015)
- [X] T137 Write release checklist and rollback plan in `docs/agentic-video-platform/release.md` (FR-055/069/074)

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖，可立即开始。
- **Foundational (Phase 2)**: 依赖 Setup；阻塞所有用户故事。
- **User Stories (Phase 3–10)**: 依赖 Foundational；按优先级顺序或并行执行。
- **Polish (Phase 11)**: 依赖目标用户故事完成。

### User Story Dependencies

- **US1 (P1)**: Foundational 后开始；无其他故事依赖。MVP。
- **US2 (P1)**: Foundational 后开始；可独立；与 US1 composer 集成。
- **US3 (P1)**: 依赖 US1 的 plan/composer（T039–T042）；Recipe/证据可并行准备。
- **US4 (P1)**: 依赖 US3 的 Claim/Report；预警状态机可先做。
- **US5 (P2)**: 依赖 US1/US2 的检索与计划；US3 的证据模型。
- **US6 (P2)**: 依赖 US3 的 run/证据；可与 US7 并行。
- **US7 (P2)**: 依赖 US1/US2/US3 的 API/证据；MCP/A2A adapter 可与 UI 并行。
- **US8 (P2)**: 依赖 Foundational 的 pack/recipe；US3 的 traffic 迁移；第二个 pack 可与 US7 并行。

### Within Each User Story

- 测试先行（本表已列）；测试失败后再实现。
- 模型 → 服务 → 端点 → UI/CLI → 集成。
- 每个故事在 Checkpoint 处独立验收，再进入下一个优先级。

### Parallel Opportunities

- Setup 的 [P] 任务可并行。
- Foundational 中不同文件的任务可并行；T009→T010→T011 串行（同文件/依赖）。
- US1 的 T032–T034 测试可并行；T035–T038 意图相关串行；T039–T042 计划/合成串行。
- US2 的 T047–T048 测试并行；T049/T051/T052 检索服务相关串行。
- US3 的 T058–T060 测试并行；T061–T065 核心执行串行；T066/T067/T068 可并行。
- US7 的 T104–T106 三个 adapter 可并行（不同文件）；T109–T111 UI 可并行。
- US8 的 T116/T118/T120 可并行（不同包/文件）。

---

## Parallel Example: User Story 1

```bash
# 测试并行
Task: "Contract test for POST /api/v1/chat in tests/contract/test_chat_api.py"
Task: "Integration test Answer Ladder A0–A3 in tests/integration/test_answer_ladder.py"
Task: "Unit test three-layer intent in tests/unit/test_intent.py"

# 意图相关（同文件/依赖，串行）
T035 → T036 → T037 → T038

# 计划/合成（同文件/依赖，串行）
T039 → T040 → T041 → T042
```

## Parallel Example: User Story 2

```bash
# 测试并行
Task: "Contract test search modes in tests/contract/test_search_api.py"
Task: "Integration test text/image/video retrieval in tests/integration/test_agent_search.py"

# 检索实现中不同文件可并行；服务层串行
T049 (capability) ∥ T050 (agent tool) ∥ T054 (web UI)
T051 → T052 → T053
```

## Parallel Example: User Story 3

```bash
# 测试并行
Task: "Contract test evidence/citation in tests/contract/test_evidence_contract.py"
Task: "Integration test recipe run in tests/integration/test_recipe_run.py"
Task: "Integration test report/citation in tests/integration/test_report_citation.py"

# 核心执行串行；SSE/Persistence/Event writer 可并行
T061 → T062 → T063 → T064 → T065
T066 ∥ T067 ∥ T068
```

## Parallel Example: User Story 7

```bash
# adapter 可并行（不同文件）
Task: "MCP server in src/panoptes/interfaces/mcp/server.py"
Task: "A2A adapter in src/panoptes/interfaces/a2a/agent.py"
Task: "Parity API in src/panoptes/interfaces/parity.py"

# UI 可并行
T109 (A2UI) ∥ T110 (Chat+Canvas) ∥ T111 (confirmation)
```

## Parallel Example: User Story 8

```bash
# 不同包/文件可并行
T116 (loader) ∥ T118 (second pack) ∥ T120 (extension hooks)
T119 (maturity) depends on T116
T121 (CLI) can run after T116/T118
```

## Parallel Example: User Story 4

```bash
# 测试并行
Task: "Contract test alerts/actions in tests/contract/test_alerts_api.py"
Task: "Integration test alert lifecycle in tests/integration/test_alert_lifecycle.py"

# 实现：模型/通知/UI 可并行，动作 API 依赖模型
T078 (models) ∥ T079 (notifications) ∥ T081 (UI)
T080 (actions API) depends on T078
```

## Parallel Example: User Story 5

```bash
# 测试并行
Task: "Contract test dossier shape in tests/contract/test_dossier_api.py"
Task: "Integration test multi-video in tests/integration/test_multi_video.py"

# 时间线/候选关联/点位元数据可并行；Dossier 依赖前两者
T088 (timeline) ∥ T089 (links/gaps) ∥ T091 (camera metadata)
T090 (dossier composer) depends on T088/T089
```

## Parallel Example: User Story 6

```bash
# 不同文件可并行
T095 (profiles) ∥ T097 (offline bundle) ∥ T098 (docs)
T096 (edge sync) depends on T095
T099/T100 depend on T095/T096
```

## Implementation Strategy

### MVP First (US1)

1. 完成 Phase 1 + Phase 2。
2. 完成 US1：A0–A2 直答、A3/A4 计划预览、确认前不建任务。
3. 在 `quickstart.md` 场景 2–4 验证；A3 执行暂用现有 P0–P6（US3 再接 Recipe/证据）。
4. 通过后再进入 US2/US3。

### Incremental Delivery

1. Foundation → US1（MVP）→ 验证 → 演示。
2. US2 检索 → 验证 → 演示。
3. US3 深度分析/证据/报告 → 验证 → 演示。
4. US4 预警 → US5 多视频 → US6 部署 → US7 接口 → US8 领域包。
5. 每个故事单独过 Checkpoint；不把未实现能力写成已实现。

### Parallel Team Strategy

- 团队先共同完成 Setup + Foundational。
- 之后：A 组 US1（入口/计划），B 组 US2（检索），C 组 US3（Recipe/证据）。
- US4–US8 在 P1 稳定后按依赖并行；US6/US7 可并行，US8 与 US7 可并行。

---

## Requirement Coverage

| Spec 簇 | 任务 |
|---|---|
| FR-001–008 统一入口与意图 | T032–T046 |
| FR-009–016 计划、执行与恢复 | T019–T022、T039–T041、T061–T062、T067–T068、T072–T073 |
| FR-017–024 能力、模型与算法 | T012、T018、T029、T049、T052、T099 |
| FR-025–032 证据、答案与报告 | T009–T011、T015–T017、T024–T028、T042、T058–T060、T064–T066、T069–T070、T074 |
| FR-033–037 检索 | T047–T057 |
| FR-038–044 风险预警与行动 | T076–T084 |
| FR-045–049 多视频、多摄像头与时空 | T085–T092 |
| FR-050–058 部署、接口与集成 | T093–T100、T101–T113 |
| FR-059–065 领域包、技能与扩展 | T013–T014、T030、T062–T063、T114–T123 |
| FR-066–075 安全、治理与质量 | T018–T020、T023–T026、T073、T113、T124–T131、T135–T137 |
| FR-076–087 统一 Agent 核心、证据覆盖与可复现 | T009–T011、T015、T020–T021、T032–T046、T058–T070、T107–T113、T124–T131 |

## Notes

- `[P]` 只标不同文件且无未完成依赖的任务；同文件任务串行。
- 每个用户故事必须在 Checkpoint 独立验收；未过 Checkpoint 不进入下一优先级。
- 每个新用户可见字符串同批补 zh/en；缺翻阻止发布。
- 任何 prompt/model/参数变更附 `gt_v2` 对比表；任何 pack/recipe 变更过 pack eval 门。
- 不把不可用/未实现/未评测写成“没有/未检出/准确率达标”。
- 任务完成后在 `tasks.md` 勾选；最终验证记录写 `validation.md`。
