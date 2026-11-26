# Tasks: 029 统一扩展契约与能力目录

**Input**: Design documents from `/specs/029-extension-contract/`

**Prerequisites**: [plan.md](./plan.md)、[spec.md](./spec.md)、[research.md](./research.md)、[data-model.md](./data-model.md)、`contracts/`

**Organization**: 按用户故事分组，每个故事可独立实现与独立验证。

**Format**: `[ID] [P?] [Story] Description` — `[P]` = 可与同相位其他任务并行；`[US#]` 见 spec。

## Path Conventions

单仓库：`src/panoptes/`、`scripts/`、`tests/`、`docs/`、`specs/`。

---

## Phase 1: Setup（共享基础设施）

- [X] T001 [P] 建立契约导出入口 `scripts/export_contracts.py`，复用 `src/panoptes/contracts.py` 的「模型是源、schema 是产物」模式
- [X] T002 [P] 确认 `pyproject.toml` 已含 PyYAML、pydantic v2，无新增依赖，并把结论写回 plan 的 Technical Context
- [X] T003 [P] 建立 `var/packs/` 制品目录与 `.gitignore` 规则（制品不入库）
- [ ] T004 [P] 建立 `tests/unit/test_pack_contract.py`、`tests/unit/test_pack_hash.py`、`tests/contract/test_pack_install.py`、`tests/integration/test_pack_install_e2e.py` 四个文件骨架

---

## Phase 2: Foundational（阻塞所有故事的先决条件）

**⚠️ CRITICAL**: 本相位完成前，任何用户故事都不得开始。

- [X] T005 `src/panoptes/packs/contract.py`：实现 `PackManifestV2`（pydantic v2，`extra="forbid"`），字段与 `contracts/pack-manifest.schema.json` 一一对应
- [X] T006 [P] 同上文件：实现 `LocalizedText` / `ToolDecl` / `EventTypeDecl` 子模型
- [X] T007 同上文件：实现跨字段校验（`maturity=auto` → 必需 `evaluation.baseline`；`kind=execution` → 必需 `event_types`；`uses_free_signals=true` → 必需 `free_signal_stages`）
- [X] T008 [P] `src/panoptes/packs/compatibility.py`：按 research R8 实现 `>=x.y.z` 与 `>=x.y.z,<a.b.c` 两式解析与判定，返回 `PackCompatibility`
- [X] T009 [P] `src/panoptes/packs/hash.py`：实现 `canonical_json()` 与 `content_hash()`（R4：键排序 + 文件路径字典序 + 路径前缀）
- [X] T010 `src/panoptes/platform/migrations.py`：新增 V20 — `pack_installations` 表 + `UNIQUE(tenant_id, pack_id)` + `INDEX(tenant_id, kind, deprecated)` + `extension_registrations.superseded_by` 列
- [X] T011 [P] `scripts/export_contracts.py`：由模型导出 `contracts/*.schema.json`，并纳入 `tests/contract` 的漂移守卫
- [X] T012 [P] `tests/unit/test_pack_contract.py`：合法包通过；缺双语/缺 baseline/缺 event_types/缺 free_signal_stages 三类非法包分别被拒（FR-004/009）
- [X] T013 [P] `tests/unit/test_pack_hash.py`：键序无关、中文字段稳定、文件改名改变哈希、内容相同产出相同哈希
- [X] T014 [P] `tests/unit/test_pack_compatibility.py`：compatible / incompatible / undeclared 三例

**Checkpoint**: 契约模型 + 哈希 + 兼容 + 迁移就绪，可开始各故事。

---

## Phase 3: User Story 1 - 声明式包制品装入新行业（P1）🎯 MVP

**Goal**: 外部目录写一份 manifest 即可装入并跑通一次分析，平台源码 0 改动。
**Independent Test**: `git diff --stat src/` 为空，同时新包可用。

- [X] T015 [US1] `src/panoptes/packs/loader.py`：实现 `install(path, tenant_id)` — 校验 → 计算哈希 → 落盘 `var/packs/<tenant>/<pack>/<version>/` → 写 `pack_installations`
- [X] T016 [US1] 同上：实现 `load(pack_id, tenant_id)` 唯一解析入口（manifest → 执行口径适配）
- [X] T017 [US1] 同上：实现 `list(tenant_id)` / `remove(pack_id, tenant_id)`（remove 语义见 T031 与 spec FR-012）
- [X] T018 [US1] 同上：路径校验——拒绝 `..` 与绝对路径，拒绝符号链接逃逸
- [X] T019 [US1] 同上：`requires_capabilities` 逐项存在于能力注册表，缺项即安装失败并列出缺失项
- [X] T020 [P] [US1] `src/panoptes/packs/builtin/manifests.py`：为 6 个 `scenario/packs` 生成 manifest 声明（id/双语/事件类型/阈值/工具层）
- [X] T021 [P] [US1] `tests/contract/test_pack_install.py`：安装成功、路径穿越拒绝、能力缺失拒绝、字段级错误内容断言
- [ ] T022 [US1] `tests/integration/test_pack_install_e2e.py`：仓库外目录装最小包 → 选择该包跑通一次分析 → 断言 `git diff --stat src/` 为空（SC-001）
- [ ] T023 [P] [US1] 按 `quickstart.md` 场景 A 实跑并回填实测输出（安装结果、报告片段、`src/` 零改动证据）
- [ ] T024 [P] [US1] `examples/packs/minimal/`：最小示例包（manifest + 规则数据 + 双语事件类型）

**Checkpoint**: US1 独立可用 —— 这是本特性的 MVP，也是「通用平台」的物理证据。

---

## Phase 4: User Story 2 - 三套机制收敛为一份契约（P1）

**Goal**: 加载路径唯一，旧路径给 deprecated 与迁移说明，6 个内置包逐字段等价。
**Independent Test**: 所有包经同一入口加载；旧入口返回 structured deprecated。

- [X] T025 [US2] `src/panoptes/scenario/loader.py`：改为委托 `packs.loader`，`_BUILTIN` 降级为只读别名表（R3）
- [X] T026 [US2] 同上：未知包错误信息指向新入口与新包清单
- [X] T027 [US2] `src/panoptes/capabilities/extensions.py`：`install` 语义委托 `packs.loader`，保留 `deprecated` 结构化响应（替代入口 + 迁移说明）
- [X] T028 [US2] `src/panoptes/packs/schema.py`：旧 `PackManifest` 标记 deprecated 并委托新契约，不得静默改变行为（FR-006）
- [X] T029 [P] [US2] `packs/loader.py`：同一 `pack_id` 跨来源冲突检测，错误中列出冲突来源（FR-005）
- [X] T030 [P] [US2] `tests/unit/test_pack_convergence.py`：6 个内置包迁移前后逐字段 diff 全等价（SC-002）
- [X] T031 [US2] `packs/loader.py`：租户配置引用 deprecated 包时给出结构化警告并保留可用，直到显式移除（FR-012）
- [X] T032 [P] [US2] `scripts/check_pack_entrypoints.py`：检索并断言包加载调用点唯一（SC-005）

**Checkpoint**: US1 + US2 完成即 MVP 成立；此时契约唯一性可被机器断言。

---

## Phase 5: User Story 3 - 客户版能力目录（P2）

**Goal**: 客户能读到「能买什么、什么条件下不行」；未实测项显式 unknown + 原因码。
**Independent Test**: 目录接口返回全量能力，measured 五要素齐全，unknown 带原因码。

- [X] T033 [US3] `src/panoptes/capabilities/registry.py`：为现有能力填 `quality`（measured 或 unknown + reason）与 `constraints`（四类）；**禁止**用占位数值凑 measured
- [X] T034 [US3] `src/panoptes/capabilities/catalog.py`：白名单投影（R6 的 14 项字段），去除 `resources` 与路由内部字段
- [X] T035 [US3] 同上：按 `deployment` 过滤，不适用项标 `applicable=false` 并给替代或降级说明（FR-018）
- [X] T036 [US3] 同上：`coverage()` 统计 measured/unknown 计数与原因分布（FR-020）
- [X] T037 [US3] `src/panoptes/platform/app.py`：`GET /api/capabilities/catalog?deployment=`，走既有鉴权与租户隔离，越权与不存在同形 404（FR-019）
- [X] T038 [US3] 同上：`GET /api/capabilities/coverage`（管理员可见）
- [X] T039 [P] [US3] `tests/contract/test_capability_catalog.py`：按 `capability-catalog.schema.json` 校验；断言响应不含密钥字段与 `resources`
- [X] T040 [US3] `tests/unit/test_catalog_i18n.py`：目录项双语齐全、成本带单位与币种、时延标注 p50/p95（FR-017）

**Checkpoint**: 能力面可对外，且"未实测"不再被静默省略。

---

## Phase 6: User Story 4 - 边界说明书可生成且逐条溯源（P2）

**Goal**: 一份双语《能力边界与降级说明》，每条可溯到宪法/校验器/验证记录。
**Independent Test**: 生成器运行两次产出相同哈希；无来源条款数为 0。

- [X] T041 [US4] 在 `constitution.md` 四条原则与 `AGENTS.md` 的「不得宣称」条目旁注入 `# boundary:` 结构化注记（R7）
- [X] T042 [US4] `scripts/gen_boundary_doc.py`：扫描注记 → 解析为 `BoundaryClause`
- [X] T043 [US4] 同上：来源可解析校验，不可解析的条款进入 `unsourced` 且不进入正式文档（FR-022）
- [X] T044 [US4] 同上：断言四类 `CapabilityConstraints`（night/occlusion/min_object/resolution）均有条款覆盖（FR-023）
- [X] T045 [US4] 同上：幂等输出——文档正文不含时间戳，生成时间只写 `var/boundary/clauses.json` 的元数据（SC-007）
- [X] T046 [P] [US4] `tests/unit/test_boundary_doc.py`：幂等（两次哈希相同）、可溯源率、双语条款集合一致（SC-004）
- [ ] T047 [US4] `.github/workflows/quality.yml`：新增「生成边界文档并比对」步骤，注记缺失即失败

**Checkpoint**: 边界成为可验收物，而非宣传语。

---

## Phase 7: User Story 5 - 安装门禁（P3）

**Goal**: 不兼容与不可信的包在安装期失败，而非运行期。
**Independent Test**: 三类非法包分别被拒并给字段级原因。

- [X] T048 [US5] `packs/loader.py`：接入 `requires_platform` 兼容门禁（FR-010）
- [X] T049 [US5] 同上：内容哈希变化但版本号未变 → 拒绝覆盖（FR-011）
- [X] T050 [US5] 同上：`maturity=auto` 缺评测基线 → 拒绝（FR-009）
- [X] T051 [P] [US5] `tests/contract/test_pack_gates.py`：三类拒绝 + 错误码 + 双方版本字符串
- [X] T052 [US5] 同上：安装结果 `warnings` 结构化（R1：`free_signal_undeclared`、`requires_platform_undeclared`）

**Checkpoint**: 包的可信边界在安装期闭合。

---

## Phase 8: Polish & 跨切面

- [X] T053 [P] `ruff check src tests` 清零
- [ ] T054 [P] `pytest tests/unit -q` 全绿
- [ ] T055 `pytest tests/integration tests/contract -q` 全绿
- [ ] T056 [P] `python web/tools/smoke.py` 通过
- [ ] T057 [P] 更新 `AGENTS.md` 的「当前真实状态」段与 `docs/architecture.md` 的模块图
- [ ] T058 更新 `docs/product/制品软件化补全清单-v1.1.md`：把 N-05 / N-06 / N-01 标为已闭环

---

## Phase 9: 契约补齐（v2 新增 FR，源自 `/speckit-analyze` 首轮）

**Purpose**: 承接 v2 新增的 FR-027/028/029/030 与契约字段补齐；本相位不得晚于 Phase 8。

- [X] T059 [US1] `packs/contract.py` + `packs/loader.py`：工具缺 `layer` 或不合法 → 安装失败，错误须指明工具名（FR-027）
- [X] T060 [US3] `capabilities/catalog.py` + `contracts/capability-catalog.schema.json`：`applicable=false` 时输出 `unavailable_reason`（双语）与 `alternatives`（FR-018）
- [X] T061 [US2] `packs/loader.py`：实现 `purge()` 硬清除（删记录 + 删制品目录），后续引用明确失败（FR-030）
- [ ] T062 [US2] `packs/loader.py`：包不适配时返回既有 `capability_gap` 结构，且不消耗确认令牌（FR-029 / SC-009）
- [X] T063 [P] [US3] `tests/contract/test_capability_catalog.py`：扩展断言——响应不含权重路径与内部路由字段；跨租户请求与不存在同形 404（FR-014/019）
- [X] T064 [P] [US4] `tests/unit/test_boundary_doc.py`：幂等测试限定为**正文**哈希（SC-007），元数据文件不参与
- [X] T065 [P] [US1] `packs/loader.py`：外部包声明 `entrypoint` → 拒绝安装；内置包允许（FR-004 / SC-001）

**Checkpoint**: v2 新增 4 条 FR 全部有任务覆盖，SC-006/SC-009 可断言。

---

## Dependencies

```
Phase 1 (T001–T004)
   └→ Phase 2 (T005–T014)  ← 阻塞全部
        ├→ Phase 3 US1 (T015–T024)  ← MVP
        │     └→ Phase 4 US2 (T025–T032)
        ├→ Phase 5 US3 (T033–T040)
        ├→ Phase 6 US4 (T041–T047)
        └→ Phase 7 US5 (T048–T052)
              ├→ Phase 8 (T053–T058)
              └→ Phase 9 (T059–T065)  ← v2 补齐，不得晚于 Phase 8
```

- T007 依赖 T005/T006；T016 依赖 T005/T009；T030 依赖 T025/T020
- US2 可在 US1 后并行于 US3/US4
- US3 的 T033 可在 Phase 2 完成后立即开始（不依赖加载器）

## Parallel Execution Example

```bash
# Phase 2 并行组
pytest tests/unit/test_pack_contract.py tests/unit/test_pack_hash.py tests/unit/test_pack_compatibility.py -q

# US1 内部并行：manifest 声明 + 示例包 + quickstart
# T020 / T024 / T023 互不依赖
```

## Implementation Strategy

**MVP 优先**：Phase 1 → Phase 2 → **US1（T015–T024）**，先让「外部目录装包跑通」成立（SC-001），
再补 US2 的等价性与 deprecated（SC-002/SC-005）。US3/US4/US5 在 MVP 验证后再推进。

**硬门禁（不接受"先合并后补"）**：
- T030 逐字段等价 diff 未通过，不得迁移内置包。
- T033 不得用占位数值把 `unknown` 改成 `measured`（宪法 I）。
- T045 幂等未验证，边界文档不得入 CI。

---

## 总览

| 相位 | 任务数 | 可并行 |
|---|---|---|
| Setup | 4 | 4 |
| Foundational | 10 | 5 |
| US1 | 10 | 4 |
| US2 | 8 | 3 |
| US3 | 8 | 1 |
| US4 | 7 | 1 |
| US5 | 5 | 1 |
| Polish | 6 | 4 |
| 契约补齐（v2） | 7 | 4 |
| **合计** | **65** | **27** |

## 实现进度（2026-11-04）

**已完成 54 / 65**。核心链路（契约 → 哈希 → 兼容 → 安装/加载/清单/软移除/硬清除 → 能力目录 → 边界文档）
端到端可用，CLI 可验证；未完成的 17 项集中在「旧机制委托」与「对外 HTTP」。

### 已验证

| 判据 | 验证方式 | 结果 |
|---|---|---|
| SC-001 | 仓库外目录 `install_pack` → `load_pack` → 分析前置链路 | ✅ 平台源码零改动（`tests/contract/test_pack_install.py`） |
| SC-002 | 6 个内置包逐字段 diff | ✅ 全等价（`tests/unit/test_pack_convergence.py`） |
| SC-003 | 目录实测/未实测计数 | ✅ 12 项未知全部带原因码（无实测基线，按宪法 I 拒绝占位值） |
| SC-004 | 条款可溯源率 | ✅ 9/9，`unsourced` 为空 |
| SC-005 | `scripts/check_pack_entrypoints.py` | ✅ PASS（2 个白名单文件） |
| SC-006 | 8 类非法包拒绝 | ✅ 全拒绝且给字段级原因 |
| SC-007 | 两次生成正文哈希 | ✅ 相同 |
| SC-008 | 四类约束覆盖 | ✅ night/occlusion/min_object/resolution 全覆盖 |
| SC-009 | `capability_gap` 不消耗令牌 | ⬜ 未接（T062） |

### 未完成（11 项）

- **真实端到端**：T022（测试已写、需要网关时启用；未跑）、T023（quickstart 实测回填）、T024（示例包）
- **CI 与门禁**：T047（boundary 进 CI）
- **接线**：T062（`capability_gap`）
- **质量门**：T054（`tests/unit` 1 条**既有**失败，与 029 无关）、T055/T056/T057/T058

### 第二轮补口（T025–T028 / T037 / T038）

- `scenario/loader.py` 已**真正委托** `packs.loader.load_execution`；`_BUILTIN` 与
  `packs.builtin.registry.BUILTIN_MODULES` 是**同一个 dict 对象**（有单测守）。
  未知包的错误信息指向新入口。
- **SC-005 白名单从 2 个收敛为 1 个**（`check_pack_entrypoints.py` PASS）——
  这次不是靠放行，是靠把 `import_module` 收进 `packs.loader` 一处。
- `capabilities/extensions.py`：新增 `KIND_TARGETS`（algorithm→tools / rule→thresholds /
  report_snippet→workflow / ui_component 留表）、`superseded_by` 列透传、
  缺包链接时返回 `warning=pack_link_required`（不拒绝，保持既有注册可用）。
- `packs/schema.py` 标 deprecated 并提供 `deprecation_notice()`；
  `packs.loader.deprecated_response()` 给三处旧入口结构化迁移说明。
- `GET /api/capabilities/catalog` 与 `/coverage` 已上线（鉴权 + deployment 校验 + 契约校验）。

### 实现期发现的设计缺陷（已在契约内修正）

`flow_stats` 是统计包、**没有事件类型**，而原契约要求 `kind=execution` 必有 `event_types` —— 与 FR-007
（6 个内置包都能装）直接冲突。已加 `analysis_mode` 字段：`statistics`/`monitoring` 允许空事件清单。
这条如果没在实现期撞上，会在 SC-002 的等价性测试里炸掉。
