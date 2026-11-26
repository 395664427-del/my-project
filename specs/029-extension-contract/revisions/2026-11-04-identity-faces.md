# 029 修订提案 · 身份 / faces / 单一注册表 / 公开契约

**状态**：proposed · **post-implementation**（2026-11-04）· 不直接合并；需 v3 契约决策
**触发**：`/speckit-analyze` 第二轮（A1–A3、A15、A16）
**说明**：029 在 11:27–11:32 已并行实现（`packs/contract.py` + `pack_installations`/V20 + `kind`）。本文件是**后续 v3 提案**，记录 namespace / faces / 注册表合并的收益与迁移成本；当前 `data-model.md` 已按实现回写，`pack-manifest.schema.json` 由 `contract.py` 导出——**本提案未落代码**。

---

## 当前实现（先看这一节，避免把提案当现状）

| 事实 | 位置 | 现状 |
|---|---|---|
| 契约模型 | `src/panoptes/packs/contract.py` | `PackManifestV2`：`kind`、`analysis_mode`、`prompts: list[str]`、`entrypoint`、`content_hash`；无 namespace / faces / `playbook_ref` |
| 安装注册表 | `src/panoptes/platform/migrations.py` V20 | 新建 `pack_installations`，`UNIQUE(tenant_id, pack_id)`；未重建 `pack_versions` |
| 加载入口 | `src/panoptes/packs/loader.py` | `install_pack / load_pack / resolve_pack / list_installed / deprecate_pack / purge_pack`；旧 `publish/promote/rollback` 仍在 `pack_versions` |
| 内置包声明 | `src/panoptes/packs/builtin/manifests.py` | 6 个场景包映射为 `kind=execution`；`prompts=[]`；`tools` 固定为 `scan` + `motion_map` |
| 单测 | `tests/unit/test_pack_contract.py` 等 | 契约/收敛/门禁/哈希/兼容测试已存在 |
| 收敛状态 | `AGENTS.md` | 第二轮已补：`scenario/loader` 真正委托、`GET /api/capabilities/catalog|coverage` 上线；仍未完成「装包→跑分析」E2E、示例包、boundary 进 CI、`capability_gap` 接线 |

**结论**：A1（`traffic` 同名）与 A2（两张注册表）目前是**潜在债务**，不是已发生的运行故障；A3 的 `event_types=[]` 已被 `analysis_mode` 放宽解决，但 `prompts/label/core_type/gt_ref` 仍未迁移；A8 未修；A15/A16 未做。**不要在没有 v3 迁移计划时直接改 `contract.py` / V20。**

---

## D1 · pack 身份：`(namespace, pack_id)`

**问题（A1）**：`traffic` 同时是①场景包（`scenario/loader.py`）与②领域包（`packs/builtin/traffic.py`）。029 要求 `pack_id` 唯一 + 跨来源冲突失败；统一入口后内置包自身冲突。

**决策**：

- `PackManifestV2` 增加必填 `namespace`：`scenario` | `domain` | `external`（允许 `^[a-z][a-z0-9_]{1,31}$`）。
- 唯一键 `(tenant_id, namespace, pack_id, version)`；展示/引用 `pack_uid = namespace:pack_id`。
- **跨 namespace 同名允许**；**同 namespace 内跨来源冲突必须失败**。
- `load(pack_id, namespace=None)`：无 namespace 且命中多个候选 → `pack_ambiguous`（列出全部候选），不得按注册顺序静默择一。
- 6 个场景包：`namespace=scenario`；`traffic` / `water_level` 领域包：`namespace=domain`；外部包：`namespace=external`。

**落地**：`packs/loader.py` 的 `install/load/list/purge` 全部带 namespace；`scenario/loader.py` 委托时显式传 `scenario`；`capabilities/extensions.py` 委托时显式传 `external`。

**需要改的 spec 位置**：

- FR-005 改为：`同一 namespace 内的 pack_id 跨来源冲突 → 拒绝并列出来源；跨 namespace 同名不是冲突，但加载必须显式 namespace。`
- US2 AC-3 同上；Edge Cases 的“同一 pack_id 跨来源冲突”同上。
- 新增 FR-031：`manifest MUST 声明 namespace；唯一键 MUST 为 (tenant_id, namespace, pack_id, version)。`

---

## D2 · 注册表：重建 `pack_versions`，不建 `pack_installations`

**问题（A2）**：当前实现（V20）已新建 `pack_installations(UNIQUE(tenant_id, pack_id))`；现有 `pack_versions` 仍承载 publish/resolve/promote/rollback/canary，且被 `agent_api/intent/core/cli/mcp` 使用。结果是**两张注册表**：新包无版本历史/回滚，旧包仍走旧表。

**提案（v3）**：V21 **重建 `pack_versions`**，主键改为 `(tenant_id, namespace, pack_id, version)`，新增：

```sql
content_hash      TEXT NOT NULL DEFAULT '',
source            TEXT NOT NULL DEFAULT 'external',
faces_json        TEXT NOT NULL DEFAULT '[]',
requires_platform TEXT NOT NULL DEFAULT '',
deprecated        INTEGER NOT NULL DEFAULT 0,
warnings_json     TEXT NOT NULL DEFAULT '[]',
updated_at        TEXT NOT NULL DEFAULT ''
```

保留既有 `status` / `maturity` / `manifest_json` / `channel` / `rollout_percent` / `created_by` / `created_at`。**不创建 `pack_installations`。**

**语义**：

- `install` = 插入或同版本幂等更新；`load` = 按 `(namespace, pack_id)` 解析 stable/canary；`remove` = `deprecated=1`（软移除）；`purge` = 删记录 + 删制品目录（硬清除）；`rollback` = 改 status，不删行。
- 内容哈希变化但版本号未变 → 拒绝（FR-011）。
- `maturity=auto` 且无 baseline → 拒绝（FR-009）。
- 旧行回填 `namespace='domain'`；6 个场景包以 `namespace='scenario'` 写入。

**需要改的 plan/tasks 位置**：

- `plan.md` Technical Context 的 “新增 `pack_installations` 表（V20）” → “重建 `pack_versions`（V21）”。
- `plan.md` Source Code `migrations.py` 注释、Phase 1 第一条、Complexity Tracking 最后一行。
- `tasks.md` T010 / T015；T010 改为 “V21 重建 pack_versions + 回填 + 索引”；T015 的 “写 `pack_installations`” → “写 `pack_versions`”。

---

## D3 · `kind` → `faces`（含 `agent` 面）

**问题（A15）**：当前实现的 `kind: execution | workflow | hybrid` 无法表达“技能包也是 agent 和 workflow”；`hybrid` 是兜底词，不是契约。

**提案（v3）**：

```yaml
faces: [pipeline, workflow, agent]   # 至少 1 项，去重
default_face: pipeline               # 必须在 faces 内
claim_ceiling: suspected             # confirmed | suspected | observation
```

- `pipeline` → 必须 `pipeline_ref` 或 `entrypoint`；
- `workflow` → 必须 `playbook_ref`；
- `agent` → 必须 `agent_policy_ref`，且 `tools` 非空；
- `agent` 面的 `claim_ceiling` 默认 `suspected`；`confirmed` 仅允许 `pipeline`/`workflow` 面（见 030 不变量 2）；
- 多面 = 原 `hybrid` 的语义，删除 `hybrid` 枚举。

**为什么现在加**：`playbook_ref` / `agent_policy_ref` 现在只是占位；等 030 落地再加会二次迁移。现在加不改变 029 的“不新增视频理解能力”边界，只是把执行面引用纳入契约。

**需要改的 spec 位置**：

- 术语表：`pack` 定义改为“统一扩展单元；`faces` 声明它可被当作 pipeline / workflow / agent 哪些面使用”。
- FR-001 加 `namespace` / `faces` / 三个 ref。
- 新增 FR-032：`manifest MUST 声明 faces 与 default_face；workflow 面 MUST 引用 playbook_ref；agent 面 MUST 引用 agent_policy_ref 且 tools 非空。`
- Key Entities 的 `PackManifest` 加 `namespace/faces/default_face/claim_ceiling/*_ref`。

---

## D4 · 公开契约 vs 引擎内部：SC-002 改为“公开字段 + golden 行为等价”

**问题（A3）**：当前实现已用 `analysis_mode=statistics|monitoring` 放宽 `event_types=[]`（`flow_stats` / `zone_intrusion` / `rail_intrusion` 合法）；但 `prompts`（6 包映射为 `[]`）、`label` / `core_type`、`gt_ref` 仍未迁移，SC-002 的“逐字段等价”仍不可断言。

**提案（v3）**：

1. `PackManifestV2` 是**公开契约 + 执行面引用**，不是 `ScenarioPack` 的完整序列化。
2. 公开字段：身份、双语名/描述、事件类型（含可选 `label` / `core_type`）、阈值、测量键（扁平化）、提示词引用（规范化 `key@version`）、`analysis_mode`、`uses_free_signals`/`free_signal_stages`、评测、工具 `layer`。
3. 引擎内部字段（`smallmodel` / `perception` / `calibration` / `taxonomy` / `scene_routes` / `stats` / `zone` / `free_signals` 细节 / 领域词表 / `anchor_terms`）保留在 Python 实现，通过 `pipeline_ref` 引用。
4. 交叉校验改为：`pipeline` 面且 `analysis_mode in ("analyze", "")` → `event_types ≥ 1`；`statistics` / `monitoring` → 允许 `event_types=[]`。
5. SC-002 改为：**公开字段等价率 100%（按 data-model §7 的规范化口径）+ 6 个内置包在 golden 视频上的输出 diff 为空**。

**需要改的 spec 位置**：

- SC-002 全文替换。
- 新增 FR-033：`manifest 是公开契约；引擎内部参数 MAY 保留在 Python 实现中，但 MUST 通过 pipeline_ref/entrypoint 可追溯；不得把内部参数复制进 manifest 作为第二真相源。`
- Assumptions 最后一条补一句：“公开契约不等同于引擎内部配置的完整序列化。”
- `data-model.md` §7 已给出逐字段处置表。

---

## D5 · 迁移：按版本集合应用，V20 不再依赖 V18/V19

**问题（A8）**：`migrations.apply()` 用 `MAX(version)` + `if _version < N`；029 已落 V20，若 017 之后补 V18/V19，这两个版本块会被永久跳过。

**决策**：把 `apply()` 改为**逐版本检查 `schema_meta` 是否已记录**（集合语义），每个版本块独立执行。V18/V19 保留给 017；未实现时不得记为已应用。

**落地**：新增测试：空库 → V20；V17 库 → V20；已 V20 库补 V18/V19 → 仍能应用；重复 apply 幂等。
**需要改的 tasks 位置**：T010 增加这条；新增 T066。

---

## A16 · 029 只管“装”，030 管“造”

**问题**：US1 是“写 manifest 然后装”，用户要的是“输入视频/文档/提示词，让 agent 自己造 workflow”。029 全表没有“造”。

**决策**：

- 029 保持“装/载/目录/边界”；**不把“造”塞进 029**。
- 029 只加 `playbook_ref` / `agent_policy_ref` 两个引用字段，作为 030 的挂载点。
- “造”的三种模式（文本/文档 → 草稿 IR；示例视频 → 归纳 IR；现有包 → 变体）放进 `030-scenario-playbook`。
- 视频归纳只做内部作者化助手：候选 IR + 能力缺口 + 留出视频 dry-run，人审 + shadow 才发布；不承诺自动上线。

---

## 合并清单（仅在决定做 v3 时执行）

> 当前**不要**按上表改代码/契约：029 刚落地，`contract.py`、V20、6 个内置包映射、单测都在跑。先决定“是否值得为 `traffic` 同名与 agent 面做一次 v3 契约迁移”。

| 文件 | 改什么 |
|---|---|
| `spec.md` | FR-005 / FR-007 / SC-002 / 术语表 / Key Entities；新增 FR-031/032/033；修订记录 v3 |
| `plan.md` | Storage / Structure / Phase 1 / Complexity 的 `pack_installations` → `pack_versions`；R2 的 `kind` → `faces`；修订记录 v4 |
| `tasks.md` | T005 / T007 / T010 / T015 / T016 / T020 / T029 / T030；新增 T066–T069；总览 65 → 69 |
| `research.md` | 追加 R11–R15；修正 R6 的“10 项”为“14 项”；“未决”里 030/031 让位给 playbook（成本对账 → 032，能力回收 → 033） |
| `contract.py` | 新增 `namespace` / `faces` / `default_face` / `claim_ceiling` / `playbook_ref` / `agent_policy_ref` / `pipeline_ref`；`kind` 保留为 deprecated 别名或删除（需 manifest_version 升 2.1/3） |
| `migrations.py` | V21：重建 `pack_versions`（§2 DDL）并迁入 `pack_installations`；`apply()` 改集合式 |
| `loader.py` | `install_pack/load_pack` 带 namespace；旧 `publish/promote/rollback` 迁到新表或标 deprecated |
| `quickstart.md` | 场景 A/B 的 `kind` 改 `faces`，补 `namespace` / `pipeline_ref`；场景 B 说明规范化等价 |

**建议**：除非客户明确要求“一个包同时是 agent skill”，否则把 A15/A16 放进 030 的 `playbook_ref`/`agent_policy_ref` 增量字段（manifest 仍 `kind`），不要现在动 029 的 `kind`/注册表。
