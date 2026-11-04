# Data Model · 029 统一扩展契约与能力目录

**状态**：v3（2026-11-04）— 按**已落地实现**回写（`packs/contract.py`、`packs/loader.py`、V20 `pack_installations`）。末尾 §8 的 v3 提案（namespace / faces / 注册表合并）**未实现**，见 [revisions/2026-11-04-identity-faces.md](./revisions/2026-11-04-identity-faces.md)。

---

## 1. PackManifestV2（包的唯一公开声明 · 实现）

模型：`src/panoptes/packs/contract.py`；schema 由 `PackManifestV2.model_json_schema()` 导出到 `contracts/pack-manifest.model.schema.json`，`pack-manifest.schema.json` 与之一致。

| 字段 | 类型 | 必填 | 约束 | 说明 |
|---|---|---|---|---|
| `manifest_version` | str | ❌ | 固定 `"2"`，默认 `"2"` | 契约版本 |
| `pack_id` | str | ✅ | `^[a-z][a-z0-9_]{2,31}$` | 当前**无 namespace**；租户内唯一 |
| `kind` | enum | ✅ | `execution` \| `workflow` \| `hybrid` | 执行口径 / 流程 / 混合 |
| `analysis_mode` | enum | ❌ | `analyze` \| `statistics` \| `monitoring` \| `""` | 统计/监测包允许无事件清单 |
| `name` | object | ✅ | `{zh,en}` 均非空 | 宪法 IV |
| `description` | object | ✅ | `{zh,en}` 均非空 | 宪法 IV |
| `version` | str | ✅ | `^\d+\.\d+\.\d+$` | — |
| `maturity` | enum | ✅ | `draft` \| `shadow` \| `assisted` \| `auto` | — |
| `requires_platform` | str | ❌ | `>=x.y.z` 或 `>=x.y.z,<a.b.c` | 缺省给警告 |
| `requires_capabilities` | list[str] | ❌ | 须存在于能力注册表 | 缺项安装失败 |
| `uses_free_signals` | bool | ✅ | — | 原则 II |
| `free_signal_stages` | list[str] | ❌ | `uses_free_signals=true` 时必填 | — |
| `tools` | list[ToolDecl] | ❌ | `name` / `layer` / `readonly` | 原则 III 的载体 |
| `event_types` | list[EventTypeDecl] | ❌ | `kind=execution` 且 `analysis_mode` 非 statistics/monitoring 时 ≥1 | 双语 |
| `thresholds` | dict[str,float] | ❌ | 数值 | 只读展示 + 租户收紧 |
| `measure_criteria` | dict[str,float] | ❌ | 数值 | 扁平化测量键 |
| `prompts` | list[str] | ❌ | `panoptes.*` | **当前只接受 `panoptes.*`**；6 个内置包映射为 `[]` |
| `evaluation.baseline` | object \| null | ❌ | `maturity=auto` 时必填 | — |
| `entrypoint` | str | ❌ | `panoptes.*`；**仅内置包** | 外部包带 entrypoint → 拒绝 |
| `content_hash` | str | 计算 | 64 hex | 安装时写入，不参与自身哈希 |

**ToolDecl**：`{name, layer: measurement|semantics, readonly: true}`。
**EventTypeDecl**：`{id, name:{zh,en}, severity, guidance:{zh,en}}`（**没有** `label` / `core_type`；与旧 `EventTypeSpec` 的差异见 §7）。
**EvaluationDecl**：`{baseline: object|null}`（**没有** `gt_ref`）。

**交叉校验（`_check`）**

1. `requires_platform` 非空时必须匹配 R8 的两式；
2. `uses_free_signals=true` ⟹ `free_signal_stages` 非空；
3. `maturity=auto` ⟹ `evaluation.baseline` 非空；
4. `kind=execution` 且 `analysis_mode` 非 `statistics|monitoring` ⟹ `event_types` 非空；
5. `event_types.id` 唯一；
6. `prompts` 每项匹配 `^panoptes\.[a-z0-9_.]+$`；
7. `entrypoint` 非空时必须 `panoptes.*`；外部包限制由 loader 施加。

**公开契约边界**

manifest 是**公开声明 + 执行入口引用**，不是 `ScenarioPack` 的完整序列化。`smallmodel` / `perception` / `calibration` / `taxonomy` / `scene_routes` / `stats` / `zone` / `domain_terms` / `anchor_terms` 等仍留在 `scenario/packs/*.py`，经 `entrypoint` 引用；不复制进 manifest。

---

## 2. 注册表：`pack_installations`（V20）+ `pack_versions`（legacy）

### 2.1 `pack_installations`（V20 新建）

| 列 | 类型 | 约束 | 说明 |
|---|---|---|---|
| `id` | TEXT | PK | `pk_` + gen_id |
| `tenant_id` | TEXT | NOT NULL | 租户隔离 |
| `pack_id` | TEXT | NOT NULL，`UNIQUE(tenant_id, pack_id)` | **一个租户一个包只有一行** |
| `version` | TEXT | NOT NULL | 当前版本 |
| `content_hash` | TEXT | NOT NULL | R4 |
| `source` | TEXT | NOT NULL | `builtin` \| `external` |
| `maturity` | TEXT | NOT NULL | — |
| `kind` | TEXT | NOT NULL | — |
| `requires_platform` | TEXT | NOT NULL DEFAULT '' | — |
| `deprecated` | INTEGER | NOT NULL DEFAULT 0 | 软移除 |
| `warnings_json` | TEXT | NOT NULL DEFAULT '[]' | 安装期警告 |
| `installed_at` / `updated_at` | TEXT | NOT NULL | — |

**入口（`packs/loader.py`）**

- `install_pack(source, tenant_id, db, source_kind, platform_version)`：校验 → 哈希 → 落盘 `var/packs/<tenant>/<pack_id>/<version>/` → upsert；
- `load_pack(pack_id, tenant_id, db)`：读 manifest + 重算哈希，篡改报 `pack_tampered`；
- `resolve_pack(...)`：返回 manifest + 元信息 + `deprecated` 警告；
- `list_installed(tenant_id, include_deprecated)`；
- `deprecate_pack(pack_id)`：`deprecated=1`，仍可加载；
- `purge_pack(pack_id)`：删记录 + 删制品目录。

**限制**

- `UNIQUE(tenant_id, pack_id)` 意味着**只能保留当前版本一行**；旧版本目录保留但无库内记录，**新包不支持按版本回滚/灰度**。
- 与 `pack_versions` 并存：`pack_versions` 继续承载旧领域包的 `publish/resolve/promote/rollback/set_rollout`（`packs/loader.py` 前半部分，被 `agent_api/intent/core/cli/mcp` 使用）。**当前是两张注册表**，AGENTS.md 也明确“收敛只完成了契约与加载入口”。

### 2.2 `pack_versions`（legacy，未删）

保留 `pack_id/version/tenant_id/status/maturity/manifest_json/created_by/created_at/channel/rollout_percent`；继续服务旧领域包（`packs/builtin/traffic.py`、`water_level.py`）的 canary/rollback。**不承载** v2 manifest 的 `content_hash` / `kind` / `warnings`。

### 2.3 状态机（`pack_installations`）

```
未安装 --install--> installed
installed --install(新版本)--> 更新 version/content_hash（旧目录保留，无历史行）
installed --install(同版本, hash 变)--> 拒绝 pack_hash_conflict
installed --install(不同 source)--> 拒绝 pack_source_conflict
installed --deprecate--> deprecated=1，仍可 load，resolve 追加 pack_deprecated
deprecated --purge--> 删记录 + 删目录
```

---

## 3. CapabilityCatalogEntry（`capabilities/catalog.py`）

来源：`CapabilityDescriptor` 白名单投影；字段：`capability_id` / `display_name` / `kind` / `modalities` / `tasks` / `deployment` / `cost` / `latency` / `quality` / `constraints` / `fallback` / `license` / `health` / `unknown_reason`（实测 14 项）。

**不变量**：`measured` 五要素（benchmark/metric/value/sample_size/version）齐全；`unknown` 带原因码；不输出 `resources`、权重路径、路由内部字段、密钥；`applicable=false` 时给 `unavailable_reason` 与 `alternatives`。

---

## 4. BoundaryClause（`scripts/gen_boundary_doc.py`）

生成产物：`docs/product/能力边界与降级说明.generated.md`；结构化 `var/boundary/clauses.json`。字段：`clause_id` / `source{binding, ref}` / `category` / `text{zh,en}` / `constraint_ref`。当前 9 条，正文幂等、可溯源率 100%。

---

## 5. PackCompatibility（`packs/compatibility.py`）

`status`：`compatible` \| `incompatible` \| `undeclared`；`required` / `current` / `reason_zh` / `reason_en`。只支持 `>=x.y.z` 与 `>=x.y.z,<a.b.c`。

---

## 6. V20 迁移（已实现）

- 建 `pack_installations`（§2.1）+ `idx_pack_installations_tenant(tenant_id, kind, deprecated)`；
- `_record(db, 20, "unified pack contract: pack_installations, extension superseded_by")`；
- 未重建 `pack_versions`；未加 `namespace`。
- `apply()` 仍是 `MAX(version)` + `if _version < N`（A8 未修）；若 017 的 V18/V19 后补，需改为集合式应用。

---

## 7. 内置包映射（`packs/builtin/manifests.py`，已实现）

`from_scenario_pack(name)` 把 6 个 `scenario/packs` 转为 `PackManifestV2`：

| 旧字段 | 新字段 | 现状 |
|---|---|---|
| `id` | `pack_id` | 直接映射（`traffic` 与领域包同名，见 §8） |
| `name_zh/en` / `description_zh/en` | `name` / `description` | 直接映射 |
| `event_types[].name_zh/en` / `guidance_zh/en` | `name` / `guidance` | 直接映射；**`label` / `core_type` 丢失** |
| `severity` | `severity` | 直接映射 |
| `analysis_mode` | `analysis_mode` | `statistics`/`monitoring` 保留，其余归一为 `analyze` |
| `thresholds` / `measure_criteria` | 同名 dict | 只保留数值 |
| `free_signals[].id` | `uses_free_signals` + `free_signal_stages` | 派生 |
| `prompts` | `prompts=[]` | **未迁移**（契约只接受 `panoptes.*`，旧值是 dict） |
| `gt_ref` | 无 | **未迁移**（`EvaluationDecl` 无 `gt_ref`） |
| `smallmodel` / `perception` / `calibration` / `taxonomy` / `scene_routes` / `stats` / `zone` / 领域词表 | 无 | engine-internal，经 `entrypoint` 引用 |
| `tools` | 固定 `scan` + `motion_map`（measurement） | 统一声明，不是每包实际工具集 |
| `entrypoint` | `panoptes.scenario.packs.<id>` | 直接映射 |
| `maturity` | `assisted` | 固定 |

**SC-002 现状**：`tests/unit/test_pack_convergence.py` 对可观测字段做等价断言；`prompts` / `label` / `core_type` / `gt_ref` 是已知未迁移项。**不能宣称“逐字段 100% 等价”**；正确口径是“已映射字段等价 + golden 行为等价”。

---

## 8. 已知缺口与 v3 提案（未实现）

| 缺口 | 影响 | 提案 |
|---|---|---|
| **A1** `scenario:traffic` 与 `domain:traffic` 同名 | 统一入口时歧义；当前靠两张注册表暂时避开 | `namespace` + `(namespace, pack_id)`，见 revision D1 |
| **A2** `pack_installations` 与 `pack_versions` 并存 | 两张注册表、两套版本/回滚语义；新包无版本历史 | 合并为一张 `pack_versions`（重建，见 D2） |
| **A3** `prompts` / `label` / `core_type` / `gt_ref` 未迁移 | “逐字段等价”不可断言 | 补字段或明确“公开字段 + golden”口径（D4） |
| **A8** `apply()` 仍是 MAX 语义 | 017 的 V18/V19 后补会被跳过 | 改为集合式应用（D5） |
| **A15** `kind` 无 `agent` 面 | “技能包也是 agent 和 workflow”不可表达 | `faces` + `*_ref`（D3） |
| **A16** 029 只管“装” | “输入视频/文档/提示词造 workflow”无落点 | 030 承载（见 [030 spec](../030-scenario-playbook/spec.md)） |

> 以上是**后续 v3 契约提案**，不是当前实现。当前实现以 `contract.py` / `loader.py` / V20 为准。
