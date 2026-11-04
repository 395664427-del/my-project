# Research · 029 统一扩展契约与能力目录

本文件记录 Phase 0 必须定稿的决策。**R1 与 R7 是门禁项**，未定稿不得进入实现。

---

## R1 · 原则 II「免费信号先行」在包层怎么表达

**决策**：manifest 声明 `uses_free_signals: bool` 与 `free_signal_stages: list[str]`（如 `["l0_motion"]`）。
未声明或声明 `false` 时，**安装期给出警告**（`free_signal_undeclared`），不阻断。

**理由**：原则 II 的原意是"免费信号必须先于模型调用执行"，且其验收门针对**引擎管线**（"L0 未被调用即进入模型阶段 → 不合规"）。
对**包**而言，外部包可能是纯检索或纯报告类，不存在 L0 概念。用阻断会把原则 II 误读成"每个包都必须有运动检测"，反而稀释宪法。

**替代方案与为何不选**：
- 阻断：会误伤 `kind=workflow` 的流程包，且无宪法依据。
- 完全不记录：安装期无从提示，原则 II 在扩展面上失效。

**落地约束**：警告必须进入安装结果的 `warnings` 数组（结构化），不得只写日志。
**落地约束（v2 定稿）**：警告必须进入安装结果的 `warnings[]` 数组，并计入 **FR-020** 覆盖度报表的 `free_signal_undeclared` 计数——因此"不阻断"不等于"可忽略"，也不需要在实现后再回指分析命令复检。本决策已在 spec **FR-028** 落地。

---

## R2 · ①场景包与②领域包是一层还是两层

**决策**：**两层，共用一份 manifest 外壳**，用 `kind` 区分：`execution`（执行口径，对应 ①）/ `workflow`（流程/Recipe，对应 ②）/ `hybrid`。

**理由**：两者的语义确实不同——①决定"怎么分析一段视频"（采样率、切片、事件类型、阈值），②决定"分析的步骤编排"（工具序列、确认点）。
硬合成一层会迫使流程包放弃编排声明。但两者需要的**元数据**高度重合（id、双语、版本、成熟度、所需能力、评测基线、哈希），所以外壳共用、`kind` 分流。

**替代方案**：只保留一层并把编排挪进 ①的 `thresholds`——会污染执行口径的 schema（宪法 III 要求测量/语义分离，编排不属于任一层）。

---

## R3 · 旧 `scenario/loader.py` 的 `_BUILTIN` 是否物理删除

**决策**：**保留为只读别名表**，标注 `deprecated`，所有解析委托 `packs.loader`。

**理由**：`_BUILTIN` 的值是 `module:PACK` 路径，已部署实例与脚本（`panoptes cli`、`--pack` 参数）可能仍在用；物理删除会破坏包名解析且无法给迁移期。
保留但只读，等于保留"名字→契约"的映射，不保留"名字→实现"的第二条加载路径——**满足 SC-005（加载路径唯一）**。

**替代方案**：物理删除。不可行：无法在不破坏已部署实例的前提下完成 SC-002 的等价性验证期。

---

## R4 · 包内容哈希算法

**决策**：`sha256( canonical_json(manifest_without_hash) || "\n" || concat(sorted(rule_file_content)) )`

- `canonical_json`：键递归排序、分隔符 `(",", ":")`、`ensure_ascii=False`、无多余空白。
- 规则文件按**相对路径字典序**拼接，每个文件前写入 `path + "\n"` 再写内容，防止改名不改变哈希。

**理由**：只哈希 manifest 会漏掉规则数据变更（最常见的不一致来源）；只哈希文件会漏掉声明变更。
`ensure_ascii=False` 保证中文字段在哈希中稳定（避免不同 Python 版本的转义差异影响——虽然 `json.dumps` 转义是稳定的，但显式更好读）。

**替代方案**：直接 `tar` 后哈希。不可行——归档的 mtime/顺序会让同一内容产出不同哈希，违背"同内容同哈希"。

---

## R5 · 制品存放位置

**决策**：`var/packs/<tenant_id>/<pack_id>/<version>/`，库内只存元数据与哈希。

**理由**：宪法要求租户隔离；制品按租户可分（不同客户装不同行业包）。库内不存内容，避免大对象进 DB 与备份膨胀。

**替代方案**：全局共享目录 `var/packs/<pack_id>/`。不可行——无法表达"A 客户有、B 客户没有"，会被租户隔离审查判为越权面。

---

## R6 · 客户版目录：白名单还是黑名单

**决策**：**白名单**。在 `catalog.py` 中显式列出可对外字段。

**理由**：`CapabilityDescriptor` 带 `resources: dict[str, Any]`（`extra="allow"` 在 `CapabilityConstraints` 上），黑名单一旦漏字段就可能把内部信息（如权重相对路径、路由评分口径）带出去。白名单让"新增字段默认不对外"，与宪法"绝不外泄"一致。

**对外字段白名单**（10 项）：`capability_id`、`display_name`、`modalities`、`tasks`、`deployment`、`cost`、`latency`、`quality`、`constraints`、`fallback`、`license`、`version`、`health`、`unknown_reason`。

---

## R7 · 边界文档的来源如何解析

**决策**：**结构化注记**，不做自然语言解析。在源文件用注释标记：

```python
# boundary: 宪法-I
# boundary: 文件:fingerprint.py
BOUNDARY_SUMMARY = "..."
```

生成器扫描 `src/`、`.specify/memory/constitution.md`、`AGENTS.md`，收集注记，要求每个注记块有 `id` + 双语正文。

**理由**：自然语言解析（正则找"不得宣称"）会随措辞变动而失效，且无法断言覆盖率。结构化注记让"条款缺失"变成**构建失败**而不是"文档少了一段"。

**替代方案**：手写 Markdown 文档 + 人工复核。不可行——必然再次脱节，这正是本特性要解决的问题。

**注记键映射（v2 补充）**：`宪法-<罗马数字>` → `binding=constitution, ref=<罗马数字>`；`文件:<path>` → `binding=file, ref=<path>`；`校验器:<module>.<symbol>` → `binding=validator, ref=<module>.<symbol>`。映射表由生成器内置并由单测守卫，新增来源类型必须先扩表。

**落地约束**：注记缺失或双语缺一，生成器返回非零退出码。

---

## R8 · 版本兼容表达式

**决策**：只支持两种形式：`>=x.y.z` 与 `>=x.y.z,<a.b.c`。不引入 `packaging` 依赖。

**理由**：manifest 的 `requires_platform` 只需要表达"至少哪个版本"。全量 PEP 440 会引入依赖（违反"不新增第三方库"的假设），且解析复杂度与收益不匹配。

**替代方案**：用 `packaging.specifiers`。不可行——新增依赖；且本项目版本语义简单（`0.1.0`），不需要区间并集。

---

## R9 · deprecated 的范围：到底废弃哪两套（关闭 spec 残余 R1）

**决策**：`deprecated` 适用于 **② `src/panoptes/packs/`（流程包旧契约）** 与 **③ `capabilities/extensions.py`（扩展注册入口）**；
**① `scenario/packs/` 是迁移对象，不是废弃对象**——它的 6 个实现继续存在，只是**声明与加载**改由新契约承接。

**理由**：① 是唯一在用且承载真实业务口径的实现，废弃它等于停掉产品；②③ 是"另一条平行路径"，
留着它们才是"三套契约"的根源。所以收敛方向是：①的**实现**保留、①的**声明**并入新契约；②③的**入口**弃用。

**落地**：`deprecated` 响应必须给出 `replacement` 指向新入口，且不得改变既有行为（FR-006）。

---

## R10 · `extension` 的四类在收敛后的去向（关闭 spec 残余 R2）

**决策**：按 `extensions.py` 的 `KINDS` 逐类映射，**不整体废弃能力，只废弃入口**：

| `extension.kind` | 收敛后归属 | 说明 |
|---|---|---|
| `algorithm` | `pack.tools[]`（须标 `layer`） | 算法是工具，受原则 III 约束 |
| `rule` | `pack.thresholds` / `pack.measure_criteria` | 规则是口径参数，属执行包 |
| `report_snippet` | `workflow pack` 的报告节点 | 属编排，不进执行口径 |
| `ui_component` | **保留在 `extension_registrations`**，不并入 pack | UI 组件不是分析口径，强行并入会污染契约 |

**理由**：前三类在语义上分别属于"工具 / 口径 / 编排"，正好对应新契约的既有字段；第四类是前端资产，
与视频分析口径无关，并入会让 `pack` 变成大杂烩（违反宪法 III 的分层意图）。

**落地**：`extension_registrations` 表保留，`superseded_by` 列记录前三类迁往的 `pack_id`；`ui_component` 行不受影响。

---

## 未决（不阻塞本特性，登记为后续）

- **成本对账**：`CapabilityCost.estimate` 与实际 token/时长对账属 030。
- **评测基线供给**：`measured` 的填表依赖 G-01/G-02 的评测集，本特性只提供承载与门禁，不提供真实数值。
- **能力回收（deprecate）流程**：N-26，属 031。
