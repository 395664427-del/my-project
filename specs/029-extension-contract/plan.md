# Implementation Plan: 统一扩展契约与能力目录

**Branch**: `029-extension-contract` | **Date**: 2026-11-04 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/029-extension-contract/spec.md`

## Summary

把「新增一个行业」从**改平台源码**变成**安装一份制品**，并把能力目录与能力边界变成可对外验收的商品面。

技术路径三步：

1. **立契约**：新增 `packs/contract.py`，定义 `PackManifestV2`（pydantic v2，`extra="forbid"`），把①场景包与②领域包的公共字段收敛；manifest 导出 JSON Schema 作为制品随包分发。
2. **收路径**：`packs/loader.py` 成为唯一加载入口；`scenario/loader.py` 的 `_BUILTIN` 常量与 `capabilities/extensions.py` 的安装语义改为委托 + `deprecated` 响应；6 个内置包改写成 manifest，行为逐字段等价。
3. **开商品面**：`capabilities/catalog.py` 投影出客户版目录（去内部字段、去密钥、按 deployment 过滤）；`scripts/gen_boundary_doc.py` 从宪法 + 校验器 + "不得宣称"条目生成双语边界说明书，逐条带来源。

**不做**：不新增视频理解能力；不改 P0–P6；不引入动态执行外部代码；不做定价与成本对账。

## Technical Context

**Language/Version**: Python 3.11（`requires-python = ">=3.11"`）

**Primary Dependencies**: pydantic v2、PyYAML、FastAPI（目录接口）、既有 SQLite/PostgreSQL 迁移框架。**不新增第三方依赖。**

**Storage**: 复用 `migrations.py` 的 `schema_meta` 版本化迁移；新增 `pack_installations` 表（V20）。包内容落文件系统制品目录，库内只存元数据与哈希。

**Testing**: pytest（`tests/unit` / `tests/integration` / `tests/contract`）；新增契约测试守卫 manifest schema 与模型的一致性（沿用 `contracts.py` 的"模型是源、schema 是产物"做法）。

**Target Platform**: 5 个部署 profile 一致（cloud / edge / hybrid / on_prem / air_gapped）；边缘形态下目录须如实标不可用项。

**Project Type**: 单仓库多模块（引擎 + 平台后端 + Web）。

**Performance Goals**: 包加载（含 manifest 校验）P95 ≤ 50 ms；客户版目录生成 P95 ≤ 200 ms（≤ 60 个能力、无 IO 重活）。

**Constraints**: 加载必须确定性——同一 manifest + 同一平台版本 = 同一结果；不得依赖注册顺序或文件系统遍历顺序。目录与边界文档必须幂等（可进 CI 比对）。**外部包不得声明 `entrypoint`**（仅内置包可用），以保证 SC-001（平台源码零改动）与「不动态执行外部代码」的安全边界不冲突。

**Scale/Scope**: 现有 6 内置包 + 2 领域包 + 0 扩展条目；目标支持 ≥ 30 个外部包（按租户可装）。

## Constitution Check

*GATE: 必须在 Phase 0 前通过；Phase 1 后复检。*

| 原则 | 本特性的落实 | 结论 |
|---|---|---|
| **I 证据链优先** | FR-015：`measured` 必须带 benchmark/metric/value/sample_size/version，缺项则该能力不得以 measured 输出。把宪法「证据」要求下沉到目录层。 | ✅ 强化 |
| **II 免费信号先行** | **FR-028**：manifest MUST 声明 `uses_free_signals`，为 `true` 时 MUST 带 `free_signal_stages`；为 `false` 时安装成功但产出结构化警告 `free_signal_undeclared` 并计入覆盖度报表（FR-020）。警告不阻断的理由见 research R1。 | ✅ 已进 spec |
| **III 判别式做测量、通用模型做语义** | **FR-027**：每个工具 MUST 标注 `layer: measurement \| semantics`，缺失即安装失败。 | ✅ 已进 spec |
| **IV 双语完备** | FR-004：双语缺一即拒绝安装；FR-017/FR-024：目录与边界文档双语且集合一致。 | ✅ 强化 |
| **IX 不以档位拒绝用户** | **FR-029**：包不适配时走既有 `capability_gap`（双语说明 + alternatives），不静默降级到默认包，且不消耗确认令牌（SC-009）。 | ✅ 已进 spec |
| **诚实降级** | FR-016：未实测必须 `unknown` + 原因码，不得留空或写 ready；FR-018：不可用项必须给原因与替代候选；边界文档把降级条款外显。 | ✅ 强化 |

**门禁结论**：无 CRITICAL 冲突。原则 II 的"警告不阻断"已由 **FR-028 + research R1** 定稿：
理由是该原则的验收门针对**引擎管线**（L0 未调用即不合规），而 `workflow` 类包可能不存在 L0 概念；阻断会把它误读成"每个包都必须有运动检测"。警告必须结构化进入 `warnings[]` 并可被 FR-020 的覆盖度报表统计，因此"不阻断"不等于"可忽略"。

## Project Structure

### Documentation (this feature)

```
specs/029-extension-contract/
├── spec.md
├── plan.md              # 本文件
├── research.md          # R1–R8 决策记录
├── data-model.md        # PackManifestV2 / PackRegistration / CatalogEntry / BoundaryClause
├── contracts/
│   ├── pack-manifest.schema.json
│   ├── capability-catalog.schema.json
│   └── boundary-clause.schema.json
├── quickstart.md        # Phase 1 产物：可运行验收剧本（场景 A–F）
└── tasks.md
```

### Source Code (repository root)

```
src/panoptes/
├── packs/
│   ├── contract.py           # 新增：PackManifestV2 + 校验（唯一契约）
│   ├── loader.py             # 改造：唯一加载入口（install/load/list/remove）
│   ├── compatibility.py      # 新增：requires_platform 版本兼容判定
│   ├── builtin/
│   │   ├── traffic.py        # 改造：导出 MANIFEST（保留实现）
│   │   ├── water_level.py    # 改造：同上（仍为 draft）
│   │   └── manifests.py      # 新增：把 6 个 scenario 包包装为 manifest
│   └── schema.py             # 保留：旧 PackManifest（标记 deprecated，委托新契约）
├── scenario/
│   ├── loader.py             # 改造：委托 packs.loader；_BUILTIN 保留为 deprecated 别名
│   └── packs/                # 不变：6 个执行口径实现（PACK 对象）
├── capabilities/
│   ├── registry.py           # 小改：补 measured/constraints 填表；不改变路由语义
│   ├── catalog.py            # 新增：客户版目录投影 + coverage 自检
│   └── extensions.py         # 改造：install 语义委托 packs.loader，保留 deprecated 响应
└── platform/
    ├── migrations.py         # 新增 V20：pack_installations
    └── app.py                # 新增 /api/capabilities/catalog 与 /api/packs/*

scripts/
└── gen_boundary_doc.py       # 新增：边界说明书生成器（幂等）

docs/product/
└── 能力边界与降级说明.generated.md   # 生成产物（入库以便 CI 比对）

tests/
├── unit/test_pack_contract.py
├── contract/test_capability_catalog.py
├── contract/test_pack_install.py
└── integration/test_pack_install_e2e.py
```

**Structure Decision**: 沿用既有分层（`packs/` 为契约与加载，`scenario/packs/` 为执行口径实现，`capabilities/` 为能力面）。**不为本特性新建顶层目录**，避免第四次分叉。

## Phase 0：契约定稿（research.md）

需要定稿的决策（均写入 research.md，附理由与替代方案）：

- **R1** 原则 II「免费信号」在包层的表达：警告 vs 阻断。
- **R2** ②领域包（Recipe 层）与①场景包（执行口径）是同层还是两层：结论是两层，但**共用一份 manifest 外壳**，`kind: execution | workflow | hybrid`。
- **R3** 旧 `scenario/loader.py` 的 `_BUILTIN` 是否物理删除：结论是保留为只读别名表，标注 deprecated，运行期走新入口。
- **R4** 包内容哈希算法：`sha256(canonical_json(manifest) + 规则文件内容)`，canonical = 键排序、无空白。
- **R5** 制品存放：`var/packs/<tenant>/<pack_id>/<version>/`（租户级隔离，符合宪法）。
- **R6** 目录投影白名单 vs 黑名单：结论是白名单（新增字段默认不对外）。
- **R7** 边界文档来源解析方式：结构化注记（`# boundary: 宪法-I`）而非自然语言解析。
- **R8** 版本兼容表达式：只支持 `>=x.y.z` 与 `>=x.y.z,<a.b.c`，不引入 PEP 440 全量解析（避免新依赖）。

## Phase 1：数据模型与契约（data-model.md + contracts/）

- V20 迁移：`pack_installations(id, tenant_id, pack_id, version, content_hash, source, maturity, requires_platform, deprecated, installed_at)`，唯一约束 `(tenant_id, pack_id)`。
- 三份 JSON Schema 制品：manifest / catalog / boundary-clause，由 pydantic 模型导出，并由契约测试守卫一致性。
- 复用 `extension_registrations` 表做 ③ 的迁移映射（不删表，写入 `superseded_by`）。

## Phase 2：US1 + US2（P1，MVP 核心）

按 tasks.md 顺序：契约模型 → 加载器统一 → 6 内置包 manifest 化 → deprecated 委托 → 安装端到端（SC-001 验收）。

**MVP 出口**：外部目录写一份 manifest 装入 → 跑通一次分析 → `git diff --stat src/` 为空（SC-001）。

## Phase 3：US3 能力目录（P2）

registry 填表（measured/unknown + 原因码）→ catalog 投影 → 目录接口 → 覆盖度自检。

## Phase 4：US4 边界文档（P2）

结构化注记 → 生成器 → 幂等校验 → 入 CI。

## Phase 5：US5 门禁（P3）+ 回归

版本兼容、哈希冲突、auto 缺基线三类门禁；`ruff check src tests`、`pytest tests/unit`、`tests/integration`、`tests/contract` 全绿。

## Risks & Mitigations

| 风险 | 影响 | 缓解 |
|---|---|---|
| 6 个内置包 manifest 化引入行为漂移 | 高（引擎行为改变） | SC-002 逐字段 diff 作为硬门禁；先写 diff 测试再改代码 |
| 三套收敛引发大面积调用点改动 | 中 | 保留 deprecated 别名表；分两批：先委托、后清理 |
| `measured` 填表缺乏真实基线 | 高（会诱导虚报） | 允许保留 `unknown` + 原因码；**禁止**用占位数值凑 measured（宪法 I） |
| 边界文档与代码再次脱节 | 中 | 生成器 + 幂等 + CI 比对；注记缺失即构建失败 |
| 外部包引入安全面 | 中 | 不动态执行外部 Python；路径校验；哈希锁定；租户级目录 |

## Complexity Tracking

| 违反项 | 为什么需要 | 更简单的替代为何不可行 |
|---|---|---|
| 保留 `_BUILTIN` 别名表（非删除） | 遗留调用点与客户现场配置仍引用 | 物理删除会破坏已部署实例的包名解析，且无法给出迁移期 |
| manifest 内外壳 `kind` 三分 | ①执行口径与②流程层语义不同，硬合一会丢语义 | 只做一层会让 Recipe 包被迫放弃流程声明 |
| 新增 `pack_installations` 表而非复用扩展表 | 扩展表语义是"算法/规则/UI 注册"，无版本兼容与哈希 | 复用会污染 ③ 的语义，且无法表达版本冲突 |

## Phase 0 / Phase 1 完成状态（`/speckit-plan` 执行结果）

**Phase 0 · research.md**：R1–R10 全部定稿，**无 NEEDS CLARIFICATION 残留**。

| 决策 | 结论 |
|---|---|
| R1 免费信号在包层 | 结构化警告 + 计入覆盖度报表；不阻断（理由：该原则的验收门针对引擎管线） |
| R2 两层还是三层 | 两层，共用一份 manifest 外壳，`kind` 三分 |
| R3 `_BUILTIN` | 保留为只读别名表，解析委托新入口 |
| R4 内容哈希 | `sha256(canonical_json(manifest_without_hash) + 路径前缀后的规则文件内容)` |
| R5 制品存放 | `var/packs/<tenant>/<pack_id>/<version>/` |
| R6 目录投影 | 白名单（新增字段默认不对外） |
| R7 边界来源 | 结构化注记 + 内置键映射表，缺失即构建失败 |
| R8 版本表达式 | 仅 `>=x.y.z` 与 `>=x.y.z,<a.b.c` |
| **R9 deprecated 范围** | **② `packs/` 与 ③ `extensions.py` 的入口弃用；① `scenario/packs/` 是迁移对象**（关闭 analyze 残余 R1） |
| **R10 `extension` 去向** | algorithm→`tools[]`、rule→`thresholds`/`measure_criteria`、report_snippet→workflow 报告节点、**ui_component 保留不并入**（关闭残余 R2） |

**Phase 1 · 设计产物**

| 产物 | 路径 | 状态 |
|---|---|---|
| 数据模型（4 实体 + V20 迁移 + 状态机） | `data-model.md` | ✅ |
| 包契约 schema | `contracts/pack-manifest.schema.json` | ✅（requires_platform 正则已修正） |
| 能力目录 schema | `contracts/capability-catalog.schema.json` | ✅（含 unavailable_reason / alternatives 条件必填） |
| 边界条款 schema | `contracts/boundary-clause.schema.json` | ✅ |
| **可运行验收剧本** | `quickstart.md` | ✅（场景 A–F，逐条对 SC-001~009） |

**设计后宪法复检（post-design gate）**

| 原则 | 设计层落点 | 结论 |
|---|---|---|
| I 证据链 | `capability-catalog.schema.json` 的 measured 分支强制五字段；`auto` 成熟度强制 baseline | ✅ 无冲突 |
| II 免费信号 | manifest 必填 `uses_free_signals`；`warnings[]` + 覆盖度计数 | ✅ |
| III 测量/语义 | `tools[].layer` 必填；`extension.algorithm` 迁入时同样受约束（R10） | ✅ |
| IV 双语 | manifest `name/description/event_types/guidance` 双语必填；目录与边界文档双语集合一致 | ✅ |
| IX 不以档位拒绝 | FR-029 `capability_gap` + 不消耗令牌 | ✅ |
| 诚实降级 | 未实测 `unknown` + 原因码；不可用项给原因与替代 | ✅ |

**门禁结论**：Phase 0 与 Phase 1 均无未决项，可进入 `/speckit-tasks` 复跑或直接 `/speckit-implement`。

## 修订记录

| 版本 | 变更 | 依据 |
|---|---|---|
| v1 | 初稿 | — |
| v3 | Phase 0 research 增 R9/R10（关闭 analyze 残余 R1/R2）；Phase 1 产出 quickstart.md；追加「Phase 0/Phase 1 完成状态」与设计后宪法复检 | `/speckit-plan` |
| v2 | 宪法表：原则 II/III/IX 改为引用 FR-028 / FR-027 / FR-029（原先只有 plan 声明，spec 无 FR）；门禁结论定稿「警告不阻断」的理由；Constraints 增「外部包不得声明 entrypoint」；Documentation 结构标注 quickstart.md 为实现期产物（T023） | `/speckit-analyze` 首轮 C1 / H3 / M8 |
