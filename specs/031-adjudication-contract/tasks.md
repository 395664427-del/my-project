# Tasks: 裁决契约（三态结论 / 可证伪判据 / 输出分档）

**Input**: Design documents from `/specs/031-adjudication-contract/`

**Prerequisites**: plan.md (required), spec.md (required for user stories), research.md, data-model.md, contracts/, quickstart.md

**Tests**: 本仓库宪法「质量门」要求单测与回归，故测试任务保留；无 GT 的准确率评测仍不在本轮范围（见 quickstart「验收口径提醒」）。

**Organization**: 按用户故事分组，每个故事可独立实现与独立验证。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、无未完成依赖）
- **[Story]**: 所属用户故事（US1–US5）
- 每条任务带确切文件路径

## Path Conventions

- 单仓库：`src/panoptes/`、`tests/`、`specs/`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: 建立基线，避免把存量问题算进本轮

- [X] T001 校验基线：运行 `ruff check src tests` 与 `.venv/bin/python -m pytest tests/unit -q`，记录结果（当前 1136 通过 / 1 存量失败 `tests/unit/test_player_package.py::test_schema_on_disk_matches_model`），确认该失败已是存量、不作为本轮门槛
- [X] T002 [P] 建立契约测试骨架 `tests/contract/test_verdict_contract.py`：从 `specs/031-adjudication-contract/contracts/` 读取 3 份 JSON Schema，用 `Draft202012Validator.check_schema` 验证并断言关键约束（`negative.minItems=1`、`reason_code` 条件必填）
- [X] T003 [P] 在 `src/panoptes/agent/verdict.py` 导出封闭枚举 `STATES` / `PARSE_MODES` / `REASON_CODES`，供 i18n 与契约测试共用

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: 契约数据结构改造，所有用户故事都依赖

**⚠️ CRITICAL**: 本阶段完成前，任何用户故事都不能开工

- [X] T004 拆分 `Verdict.how` 为 `parse_mode`（json/bare/substring/none）+ `reason_code`（7 值封闭集），旧 `how` 保留为只读兼容属性，位置 `src/panoptes/agent/verdict.py`
- [X] T005 [P] 新增 `VerdictRecord`（`attempts` / `consistency` / `final_state` / `evidence_complete`）于 `src/panoptes/agent/verdict.py`，实现 `single|consistent|inconsistent` 推导规则（见 data-model §4）
- [X] T006 [P] 判据数据类补 `criteria_id` / `version` / `subject_en` / `text_en` / `question_en` / `quote_hint_en`，并在 `__post_init__` 强制双语与"反例非空"，位置 `src/panoptes/prompts/criteria.py`
- [X] T007 渲染结果带出 `criteria_ref` 与 `prompt_ref`：`render_prompt` 返回值改为含引用信息的结果对象，调用点 `src/panoptes/agent/zone_adjudication.py` 同步
- [X] T008 [P] `src/panoptes/i18n/strings.py` 增 `verdict.state.{confirmed,rejected,unreviewed}` 与 `verdict.reason.{truncated,timeout,empty,unparsable,insufficient_evidence,criteria_conflict,budget_exhausted}` 中英双语键

**Checkpoint**: 契约结构与双语标签就绪，用户故事可并行

---

## Phase 3: User Story 1 - 值班复核员：看到"未复核"而不是"没问题" (Priority: P1) 🎯 MVP

**Goal**: 任何失败都落"未复核 + 原因"，且不被统计成"已排除"；同一候选多次裁决不一致时全部保留

**Independent Test**: 注入超时/截断/空响应/无法解析/证据不足/冲突，逐一检查状态、原因与统计口径（quickstart 场景 2、3）

- [X] T009 [US1] 在 `src/panoptes/agent/verdict.py` 实现 7 个 `reason_code` 的判定优先级（截断 > 超时/空 > 解析失败 > 显式 null > 冲突 > 预算），并写 `parse_mode`
- [X] T010 [P] [US1] 新建故障注入测试 `tests/integration/test_verdict_failures.py`：六类故障各一例，断言"未复核 ≠ 否决"、原因分类正确、半截 JSON 不采信
- [X] T011 [US1] 统计与展示口径：未复核不得计入"已排除"，标签走 i18n，位置 `src/panoptes/pipeline/zone_pipeline.py` 的巡检记录渲染处
- [X] T012 [US1] 不一致保留：同一候选第二次裁决追加到 `attempts`、计算 `consistency`、展示层标"不一致"且不显示 `final_state`，位置 `src/panoptes/agent/zone_adjudication.py`
- [X] T013 [US1] 扩展 `tests/unit/agent/test_verdict.py`：覆盖拆分后的 `parse_mode`/`reason_code`、`VerdictRecord` 一致性推导

**Checkpoint**: US1 独立可交付——"系统坏了"永远不会显示成"没事"

---

## Phase 4: User Story 2 - 报告复核人：每条结论都能追到判据、时间点与原话 (Priority: P1)

**Goal**: 记录带版本与证据；报告可追溯到判据编号、时间点、原话；缺原话只进"已知局限"

**Independent Test**: 抽三条报告结论，逐条核对三条追溯信息（quickstart 场景 6）

- [X] T014 [P] [US2] 每条裁决记录落 `criteria_ref` / `prompt_ref` / `model` / `at`，位置 `src/panoptes/agent/zone_adjudication.py`
- [X] T015 [US2] 报告渲染引用判据编号 + 时间点 + 原话，缺原话的结论移入"已知局限"，位置 `src/panoptes/pipeline/p6_report.py` 与 zone 报告渲染
- [X] T016 [P] [US2] 历史读取路径按记录内嵌版本展示，不按当前版本重算，位置 `src/panoptes/agent/verdict.py` 的读取封装
- [X] T017 [US2] 追溯率测试 `tests/integration/test_report_traceability.py`：构造缺原话的记录，断言其不进正文

---

## Phase 5: User Story 3 - 领域专家：声明判据就能接入一种新事件 (Priority: P2)

**Goal**: 判据双语完备；正反例冲突可见；新增事件类型不改管线

**Independent Test**: 新增一个真实事件类型，只写判据；统计管线改动为 0（quickstart 场景 5）

- [X] T018 [US3] 列车判据补英文（`subject_en` / `text_en` / `question_en` / `yes_en` / `no_en` / `quote_hint_en`），位置 `src/panoptes/scenario/packs/train_verdict.py`
- [X] T019 [P] [US3] 冲突检测：`checks` 全真且 `negative_hit` 非空 → `unreviewed(criteria_conflict)`，位置 `src/panoptes/agent/verdict.py`
- [X] T020 [US3] 新增第二个事件类型判据（如扶梯大件携带）到 `src/panoptes/scenario/packs/`，验证"只加判据、不改管线"
- [X] T021 [P] [US3] 扩展 `tests/unit/test_verdict_criteria.py`：缺反例/缺英文/编号重复三类构造失败 + 冲突用例

---

## Phase 6: User Story 4 - 成本负责人：初筛与复核的钱分开算 (Priority: P2)

**Goal**: 每次裁决标注档位；成本台账按档位分列；初筛输出显著短于裁决

**Independent Test**: 跑一段视频，台账能按 tier 汇总输出长度与调用次数（quickstart 成本口径）

- [X] T022 [US4] 每次裁决记录 `tier`，位置 `src/panoptes/prompts/criteria.py`（渲染结果携带）与 `src/panoptes/agent/zone_adjudication.py`（写入记录）
- [X] T023 [P] [US4] 成本台账按 tier 分列（**实现调整**：裁决链路不走 `CostLedger`，改在 `src/panoptes/agent/verdict.py` 提供 `tier_summary`，按档位汇总次数/输出字符/未复核数；未改 `reasoning/costs.py`）
- [X] T024 [US4] 对照测试 `tests/integration/test_verdict_tiers.py`：同一素材下 gate 档单次输出长度 ≤ verdict 档 1/3（SC-005）
  - **真实网关实测已补**：3 帧 × 2 档，gate 平均 5.0 字符 / verdict 192.3 字符，**比值 0.026 ≤ 0.333（余量 12.8×）**；证据见 [validation.md](./validation.md) §2。

---

## Phase 7: User Story 5 - 包作者：判据不完整在安装期就被拦下 (Priority: P3)

**Goal**: `verdict` 块进入包契约；不完整判据安装失败并指出缺项

**Independent Test**: 三份故意不完整的包分别安装，三次都失败且错误指到具体缺项（quickstart 场景 5 反例）

- [X] T025 [P] [US5] `PackManifestV2` 增 `verdict` 块（`criteria_ref[]` + `tiers[]` + `require_evidence`），位置 `src/panoptes/packs/contract.py`
- [X] T026 [US5] `install_pack` 增加判据完整性校验（缺反例/空正例/缺英文/档位不一致 → 拒绝），位置 `src/panoptes/packs/loader.py`
- [X] T027 [US5] 契约测试 `tests/contract/test_pack_verdict.py`：三类不完整包必失败，完整包必成功

---

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T028 [P] 更新 `AGENTS.md` 当前状态段与 `docs/general-video-agent/11-nvidia-vss-borrowings.md` §9，记录 031 落地与未验证项
- [ ] T029 全量回归：`ruff check src tests` + `pytest tests/unit` + `tests/contract` + `tests/integration`，确认除存量 `player-package` 外全绿
  - 已跑完（2026-11-04，1719s）：**1711 用例 / 3 失败 / 7 跳过**；`ruff` 全绿。
  - 失败 1：`test_player_package::test_schema_on_disk_matches_model` —— 存量 schema 漂移（10-25 起）。
  - 失败 2/3：`test_perception_pipeline::test_motorcycle_crash_is_confirmed_with_valid_measurement`（依赖本机测试视频）、
    `test_reasoning_workbench::test_reasoning_workbench_browser_e2e`（依赖 Playwright 浏览器）—— 均为环境/夹具依赖，
    所在模块本轮未改动。
  - **已处理（同日）**：
    ① `player-package` → `python -m panoptes.contracts` 重新生成，14/14 通过；
    ② `reasoning_workbench` → 浏览器装到工作区（`PLAYWRIGHT_BROWSERS_PATH=var/tmp/pw-browsers`），2/2 通过；
    ③ `perception_pipeline` 摩托车正样本 → **真实断言失败**（判成 `near_miss`，非环境问题），与 031 无关，需单独排查。
  - 复跑：`tests/unit + tests/contract` = **1500 用例 / 0 失败 / 2 跳过**；受影响集成面 35/35 通过。
  - 结论：仅剩 1 条与 031 无关的真实失败（见 ③），故本条保持未勾选。

- [X] T030 真实网关冒烟（铁路样本）：按 `specs/031-adjudication-contract/quickstart.md` 场景 4 执行，确认 `src/panoptes/agent/zone_adjudication.py` 产出的记录含 `state`/`reason_code`/`evidence`/`criteria_ref`；**不得**据此宣称准确率提升

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: 无依赖
- **Foundational (Phase 2)**: 依赖 Phase 1；**阻塞所有用户故事**
- **US1 (Phase 3)**: 依赖 Phase 2；MVP
- **US2 (Phase 4)**: 依赖 Phase 2（T004/T005/T007）
- **US3 (Phase 5)**: 依赖 Phase 2（T006 双语字段）
- **US4 (Phase 6)**: 依赖 Phase 2（T007 引用信息）+ T022 自身
- **US5 (Phase 7)**: 依赖 US3（判据 schema 稳定）
- **Polish (Phase 8)**: 依赖全部

### User Story Dependencies

| 故事 | 依赖 | 可并行 |
|---|---|---|
| US1 | Phase 2 | 与 US2/US3/US4 并行 |
| US2 | Phase 2 | 与 US1/US3/US4 并行 |
| US3 | Phase 2 | 与 US1/US2 并行 |
| US4 | Phase 2 | 与 US1/US2/US3 并行 |
| US5 | US3 | 最后 |

---

## Parallel Execution Examples

```text
# Phase 1
T002（契约测试骨架）与 T003（枚举导出）可同时做

# Phase 2
T005（VerdictRecord）| T006（判据双语字段）| T008（i18n 键）三件互不冲突

# US1 + US2 + US3（Phase 2 完成后）
T010（故障注入测试）| T014（记录字段）| T019（冲突检测）可并行
注意：T011 与 T012 都改 zone_pipeline/zone_adjudication，顺序执行

# US5
T025（契约字段）与 T026（校验收紧）必须先后：先加字段再收紧
```

---

## Implementation Strategy

### MVP First (US1 only)

1. Phase 1 → Phase 2 → Phase 3（T001–T013）
2. 验证 quickstart 场景 1/2/3 全过
3. 此时已能回答："系统坏了会不会看起来像没事？"——不会

### Incremental Delivery

1. MVP（US1）→ 可演示"未复核 ≠ 没问题"
2. 加 US2 → 报告可追溯，可以给质控/法务看
3. 加 US3 → 领域专家可自助接入新事件
4. 加 US4 → 可以谈"每路每小时多少钱"
5. 加 US5 → 外部包不会稀释证据质量

### 执行前提醒

- 当前分支是 `kimi/agentic-video-deep-reasoning`，工作区有大量未提交改动；执行时先 `git switch -c 031-adjudication-contract`（或按团队分支约定），不要在脏工作区上直接动 `packs/contract.py` 这类被多方引用的文件。
- 改动 `packs/contract.py` / `loader.py` 会触发契约测试，提交前必须跑 `tests/contract`。

---

## Notes

- 测试任务为**宪法质量门**要求，非 TDD 强绑定；可与实现同批提交。
- 本轮**不**验证准确率（无 GT），任何"降误报"说法都不得写进报告或对外材料。
- FR-001~004 已有实现（`agent/verdict.py` 初版），T004/T009 是**重构而非新建**，注意保留现有测试语义。
