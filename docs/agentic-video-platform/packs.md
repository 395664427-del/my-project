# 领域包与 Recipe 作者指南（011）

> 核心原则：领域词、阈值、提示词、报告模板、评测集只进 `src/panoptes/packs/`；
> `agent/`、`evidence/`、`platform/` 不出现交通/水位等领域词。

## 1. 一个包有什么

`PackManifest`（`contracts/pack-manifest.schema.json`）至少声明：

- `pack_id` / `version` / `display_name`（zh/en）
- `ontology.entities/events/primitives`（事件含双语名、级别、严重度、原语、别名）
- `measurements[]`（id/unit/method）
- `severity.levels`
- `prompts`（阶段 → 提示词版本引用）
- `report_templates`
- `evaluation`（数据集/指标/基线；未评测写 `none`）
- `maturity`（draft/shadow/assisted/auto）
- `compliance`（保留天数、人工复核策略、数据驻留）
- `compatible_event_schema`（3.x/4.x）

别名（`aliases`）是领域同义词/口语说法；意图层从 manifest 读取，所以新增领域
不需要改 `agent/intent_rules.py`。

## 2. Recipe 是声明式 DAG

`contracts/recipe.schema.json`；步骤含 `id/use/needs/when/params/budget/checkpoint/on_failure`。
执行器（`agent/recipes/runtime.py`）只调用已注册 handler，强制：

- 拓扑顺序与无环校验；
- 调用/成本/帧/墙钟预算；
- 重试上限与失败策略（retry/degrade/stop/replan/ask_user）；
- 检查点与步骤级降级记录。

`agent/recipes/builtin.py` 只是内置声明；选择哪个 Recipe 由 `pack_id` 与档位在
`agent/planning.py` 中按输入声明匹配，不写 `if pack == ...`。

## 3. 新增一个领域

1. 在 `src/panoptes/packs/builtin/<domain>.py` 写 `manifest()`；
2. 在 `agent/recipes/builtin.py` 注册 Recipe（声明 inputs/outputs/steps/budgets）；
3. 在 `packs/loader.py` 的 `BUILTIN` 注册模块；
4. 加评测集（`evaluation.set`）与 benchmark card；
5. 加契约/边界测试：`tests/contract/test_pack_boundary.py` 会检查核心文件没有
   硬编码领域包 id；
6. 先以 `draft` 发布，逐级 promote 到 `shadow/assisted/auto`；`auto` 必须有基线。

第二个领域样例：`src/panoptes/packs/builtin/water_level.py` + `water_level.probe.v1`。
它是 **draft**，没有真实标注集，不得宣称水位识别准确率。

## 4. 校验与发布

```bash
panoptes agent pack validate src/panoptes/packs/builtin/water_level.py  # 文件方式需 YAML/JSON
panoptes agent packs
panoptes agent recipes --pack water_level

curl -X POST /api/agent/packs/water_level/dry-run -d '{"recipe_id":"water_level.probe.v1"}'
curl -X POST /api/agent/packs/water_level/promote -d '{"target":"shadow"}'
curl -X POST /api/agent/packs/water_level/rollback -d '{"to_version":"0.1.0"}'
```

`dry-run` 只验证 manifest/Recipe/预算，不调用模型，不代表识别质量。

## 5. 扩展注册

`POST /api/agent/extensions` 只登记元数据（算法/规则/报告片段/UI 组件）：
`extension_id/kind/name_zh/name_en/version/entrypoint/maturity/evaluation`。
`entrypoint` 必须是 `panoptes.*` dotted module；平台**不动态执行**注册的代码，
启用仍需把模块装进镜像并过 contract/eval 门禁。
