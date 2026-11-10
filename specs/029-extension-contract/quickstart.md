# Quickstart · 029 统一扩展契约与能力目录

**用途**：本特性的**可运行验收剧本**。每个场景对应 spec 的成功标准，用于实现期自检与提测前复核。
细节字段以 [data-model.md](./data-model.md) 为准，结构约束以 [contracts/](./contracts/) 为准；本文件不重复定义。

**前置**

- Python 3.11 环境（`uv sync` 或既有 `.venv`）
- 数据库迁移已到 V20：启动平台时自动执行，或显式跑一次迁移
- 一个可用的样例视频（`var/demo_corpus/` 内任一，或自备 10–60s 片段）
- 一个**可写**的仓库外目录，例如 `/tmp/pack-work/`（用于证明「源码零改动」）

> 所有命令都在仓库根执行；`panoptes` 指本项目 CLI。

---

## 场景 A · 外部目录装包并跑通一次分析（SC-001）

**目的**：证明「新增一个行业 = 装一份制品」，而不是改平台代码。

1. 记录基线：

   ```bash
   git status --porcelain src/ | tee /tmp/src-before.txt
   ```

2. 在 `/tmp/pack-work/minimal/` 下准备最小制品：一份 `manifest.yaml` + 一份规则数据文件。
   字段照 [contracts/pack-manifest.schema.json](./contracts/pack-manifest.schema.json) 填写，最少需要
   `manifest_version / pack_id / kind / name / description / version / maturity / uses_free_signals`，
   `kind=execution` 时必须带 `event_types`，每个工具必须带 `layer`。

3. 安装并确认登记：

   ```bash
   panoptes pack install /tmp/pack-work/minimal --tenant demo
   panoptes pack list --tenant demo
   ```

   **期望**：安装返回 `ok`，`list` 中出现该 `pack_id`、版本与 64 位 `content_hash`；
   若包未声明 `requires_platform`，`warnings` 含 `requires_platform_undeclared`，
   若 `uses_free_signals=false`，`warnings` 含 `free_signal_undeclared`。

4. 用该包跑一次分析（显式选择包，不依赖默认包）：

   ```bash
   panoptes analyze <样例视频> --pack <pack_id> --lang zh
   ```

   **期望**：任务成功，产出报告含该包声明的事件类型（双语字段齐全）。

5. 证明源码零改动：

   ```bash
   git status --porcelain src/ | diff /tmp/src-before.txt - && echo "SC-001 PASS"
   ```

   **期望**：无输出差异，打印 `SC-001 PASS`。

---

## 场景 B · 内置包等价性（SC-002；029 时为 6 个，040 起为 7 个）

```bash
panoptes pack list --tenant demo --source builtin
panoptes pack diff-builtin --tenant demo        # 输出迁移前后逐字段对比
```

**期望**：全部内置包（029 时 6 个 + 040 的 `film_index`）都出现；`diff-builtin` 对**可观测数据字段**（事件类型、阈值、测量口径、双语名称、采样参数）
报告 0 差异；新增契约字段（`uses_free_signals`、`tools[].layer`）不计入差异。

---

## 场景 C · 客户版能力目录（SC-003 / FR-015 / FR-016 / FR-018）

```bash
curl -s "$BASE/api/capabilities/catalog?deployment=central" -H "Authorization: Bearer $TOKEN" \
  | python -m json.tool
```

**期望**：

- 每个 `quality.status=measured` 的项都带 `benchmark / metric / value / sample_size / version` 五项；
- 每个 `quality.status=unknown` 的项都带 `unknown_reason`（四值之一）；
- 不带 `resources`、权重路径、任何密钥字段；
- 响应可被 [contracts/capability-catalog.schema.json](./contracts/capability-catalog.schema.json) 校验通过；
- 以 `deployment=edge` 再请求一次，不适用的项 `applicable=false`，且**同时**带 `unavailable_reason` 与 `alternatives`。

覆盖度自检：

```bash
panoptes capabilities coverage
```

**期望**：输出 `total / measured / unknown / unknown_reasons{}`，且 `measured + unknown == total`。

---

## 场景 D · 边界说明书生成与幂等（SC-004 / SC-007 / SC-008）

```bash
panoptes boundary gen --out docs/product/能力边界与降级说明.generated.md
sha256sum docs/product/能力边界与降级说明.generated.md | tee /tmp/boundary-1.txt
panoptes boundary gen --out docs/product/能力边界与降级说明.generated.md
sha256sum docs/product/能力边界与降级说明.generated.md | diff /tmp/boundary-1.txt - && echo "SC-007 PASS"
```

**期望**：

- 两次生成的**正文**哈希相同（时间戳只在 `var/boundary/clauses.json` 的元数据里）；
- `var/boundary/clauses.json` 中 `unsourced` 为空数组（SC-004 可溯源率 100%）；
- 条款 `category` 覆盖 `night / occlusion / min_object / resolution` 四类（SC-008）；
- 中文与英文条款集合逐条对应（FR-024）。

---

## 场景 E · 非法包拒绝与能力缺口（SC-006 / SC-009）

逐项构造并安装，**每一项都必须被拒绝且错误含字段级原因**：

```bash
panoptes pack install /tmp/pack-work/bad-zh-missing --tenant demo     # 缺英文名
panoptes pack install /tmp/pack-work/bad-layer --tenant demo          # 工具缺 layer
panoptes pack install /tmp/pack-work/bad-auto --tenant demo           # maturity=auto 无基线
panoptes pack install /tmp/pack-work/bad-version --tenant demo        # requires_platform: >=9.0.0
panoptes pack install /tmp/pack-work/bad-entrypoint --tenant demo     # 外部包带 entrypoint
panoptes pack install /tmp/pack-work/bad-traversal --tenant demo      # 路径含 ../
```

**期望**：全部非零退出；每条错误指向具体字段/文件，不得出现「用默认包继续跑」。

能力缺口：

```bash
panoptes agent chat "用交通包分析这段铁路视频" --video <铁路样例>
```

**期望**：返回 `capability_gap`（含 `detail_zh/detail_en` 与 `alternatives`）；
再次确认同一计划时**仍可确认**（令牌未被消耗，SC-009）。

---

## 场景 F · 旧路径的 deprecated 响应（FR-006）

```bash
panoptes pack legacy-list          # 走 ② 的旧入口
curl -s "$BASE/api/extensions" -H "Authorization: Bearer $TOKEN"
```

**期望**：响应体含 `deprecated: true`、`replacement`（指向新入口）与迁移说明；
行为与迁移前一致（不静默改变）。

---

## 通过判据汇总

| 场景 | 对应判据 | 落地证据 |
|---|---|---|
| A | SC-001 | `src/` 零改动 diff + 报告产物 |
| B | SC-002 | `pack diff-builtin` 0 差异 |
| C | SC-003 / FR-015–018 | 目录 schema 校验通过 + 覆盖度计数自洽 |
| D | SC-004 / SC-007 / SC-008 | 两次哈希一致 + `unsourced` 为空 + 四类 category |
| E | SC-006 / SC-009 | 6 类拒绝 + `capability_gap` 且令牌未消耗 |
| F | FR-006 | `deprecated` 结构化响应 |

> 未通过任一项即视为本特性未完成；**不得**以「fixture 通过」替代场景 A/E 的真实端到端验证。
