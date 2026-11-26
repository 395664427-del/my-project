# Implementation Plan: 评测回归体系与场景包扩展（eval_harness + Scenario Packs）

**Branch**: `006-eval-and-scenario-packs` | **Date**: 2026-10-20 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/006-eval-and-scenario-packs/spec.md`

## Summary

把 M6 从"Draft spec"落成可执行的评测与扩展基础设施，交付两个互相支撑的子系统：

1. **`panoptes.eval`**：以种子集 `gt_v2` 为输入，驱动现有 P0–P6 引擎逐视频运行，读取 `events.json` / `run_log.json` / `llm_calls.jsonl`，产出确定性的六类指标、逐视频下钻、配置指纹、对照有效性与"基线 vs 候选"对比表。真实运行用子进程隔离；测试与 CI 用 fixture runner 回放已录制的运行目录，不消耗 token。
2. **场景包 v2**：把领域差异收口到可校验的 YAML/JSON 包参数；新增 9 类通用事件原语；包注册表支持内置包、外部包与 `extend, never rename` 守卫；交付扶梯/电梯与政务城市治理两个试点包，并允许"无 GT 冒烟"接入。

本 plan 不实现 P0–P6 管线逻辑，不改任何事件判定阈值。为让新领域事件可表达、让评测可归因，有三处**加法式跨规格改动**（均保留旧数据兼容）：

- 事件模型新增 `event_type_id` / `primitive`，`type` 保留为兼容别名；事件 JSON 升 v2。
- `run_log.json` 新增脱敏的 `config_snapshot`（窗长/步长/fps/宽度/并发/模型/提示词引用），供配置指纹使用。
- 场景包 loader 支持外部包目录；交通包 v1 保持可加载，新包走 v2。

## Technical Context

**Language/Version**: Python 3.11+（本机 3.13）

**Primary Dependencies**: 现有 `pydantic`、`PyYAML`、`numpy`、`jsonschema`、`pytest`；不引入数据库、任务队列或科学计算新依赖。评测命令复用 `panoptes.cli`，通过 `subprocess` 隔离凭证与崩溃。

**Storage**: 文件系统。评测运行 `eval/runs/<run_id>/`；基线 `eval/baselines/index.json`；GT `eval/seed/gt_*.yaml`；外部场景包 `var/packs/`；不新增平台数据库表。

**Testing**: `pytest`。指标、匹配、指纹、GT 校验、extend 守卫用确定性单测；端到端用 `FixtureRunner` 读取录制的 `events.json` / `run_log.json` / `llm_calls.jsonl`，默认零 token。真实种子回归由 `--allow-cost` 显式开启，不进入默认 CI。

**Target Platform**: macOS / Linux CLI 与 CI；无 GPU；与现有引擎相同的 ffmpeg/ffprobe 环境。

**Project Type**: Single project（Python 包 + CLI），沿用 `src/panoptes/` + `tests/`。

**Performance Goals**: 5 段种子集、2 次重复、默认并发下完整回归 ≤60 分钟（SC-001）；指标与对比计算 ≤5 秒；单次 `eval compare` 不重新分析视频。

**Constraints**:
- 匹配与指标必须确定性：同一输入重复计算逐位一致。
- 配置指纹不得包含任何密钥、token 或完整 base_url 凭证；只记录模型名、提示词版本、参数与环境标识。
- 真实评测必须显式 `--allow-cost`；默认 fixture 模式。
- 不修改 P0–P6 骨架、阈值与判定逻辑；场景包只提供参数、原语映射与提示词引用。
- 评测产物中的运行状态必须区分 `complete` / `incomplete` / `config_failure`，残缺指标不得进入对比结论。

**Scale/Scope**: 5 段交通种子视频；交通 v1 + 扶梯 + 政务共 3 个包；9 类通用原语；6 类指标（成本拆 calls/tokens 两式）；后续包按同格式扩展，不改管线。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本 plan 如何满足 | 门禁证据 |
|------|------------------|---------|
| **I. 证据链优先** (NON-NEGOTIABLE) | 评测主指标只把 `evidence.is_complete=true` 的预测计为有效预测；三元组不全的预测单列 `invalid_predictions`，不得静默当作 TP 或 FN；对比表披露无效预测数 | FR-029/SC-011；`normalize.py` 的 `valid` 字段；`eval_run.schema.json` 要求 `invalid_predictions` |
| **II. 免费信号先行** | 每次评测运行检查 `l0.first_model_call_offset_s` 与 L0 覆盖率；L0 未先行或覆盖率不足 → 运行标 `config_failure`，不得作为"无事件"证据 | FR-029；`run_log.l0`；`config_failure` 状态 |
| **III. 通用模型优先** | 评测不引入任何专用模型；只读取引擎既有的快/强模型与提示词版本 | 配置指纹；不新增模型依赖 |
| **IV. 双语完备** (NON-NEGOTIABLE) | 对比表与评测摘要的指标名、状态、警告均提供 zh/en；CLI 支持 `--lang zh|en`；GT 与场景包校验强制事件名/指引双语 | FR-011/FR-020/FR-024；`comparison-report.schema.json` 的 `label_zh/label_en` |
| **V. 诚实降级** | 运行中断、预算耗尽、解析失败、阳性对照未检出均保留为 `incomplete`/`config_failure`；对比表拒绝用残缺指标下结论，并显式列出原因 | FR-029/FR-032；SC-011 |
| **VI. 对照组与回归纪律** | 本特性就是该原则的执行器：配置指纹、基线、重复运行、噪声带、关键回归无条件标红、GT 版本归因 | FR-005~FR-008、FR-017、FR-029；SC-001~SC-003 |
| **VII. 场景包边界** | 管线骨架改动数 = 0；新领域只以包参数、原语映射、提示词引用进入；`extend, never rename` 注册守卫；反例自检（领域词不得写死） | FR-020~FR-028；`scenario-pack.v2.schema.json`；注册表守卫测试 |
| **VIII. 凭证与密钥纪律** | 子进程沿用现有运行时凭证注入；评测产物只写模型名/指纹，不写 key、base_url 凭证或环境变量值；fixture runner 不读凭证 | `config_snapshot` 字段白名单；密钥扫描测试 |

**结论：无违反项。** 唯一需要登记的是为支持通用原语而做的跨规格事件模型加法（见 Complexity Tracking）；它不改变 P0–P6 判定逻辑。

## Project Structure

### Documentation (this feature)

```text
specs/006-eval-and-scenario-packs/
├── plan.md              # 本文件
├── research.md          # 阶段 0：匹配/口径/存储/兼容性决策
├── data-model.md        # 阶段 1：GT、评测运行、指标、对比表、场景包、原语
├── quickstart.md        # 阶段 1：零 token fixture 验收 + 真实回归 + 新包接入
├── contracts/
│   ├── cli.md                          # eval / packs 子命令契约
│   ├── eval-run.schema.json            # 单次评测运行产物
│   ├── comparison-report.schema.json   # 基线与候选对比表
│   ├── gt.schema.json                  # GT v2/v3 版本化文件
│   ├── scenario-pack.v2.schema.json    # 场景包 v2（原语/双语/状态/扩展）
│   └── event-v2.md                     # 事件 JSON v2 加法字段与 v1 兼容读取
└── tasks.md             # 阶段 2（$speckit-tasks 产出，本命令不生成）
```

### Source Code (repository root)

```text
src/panoptes/
├── eval/
│   ├── __init__.py
│   ├── models.py          # EvalRun/VideoEval/MetricSet/ComparisonReport 等 pydantic 模型
│   ├── gt.py              # GT 加载、校验、版本/修订史、v2→v3 归一化
│   ├── normalize.py       # events.json / player_package.json → 统一 Prediction
│   ├── matching.py        # 一对一确定性匹配、定位判定、未匹配归属
│   ├── metrics.py         # 六类指标、事件/险情分离、逐视频与总体聚合
│   ├── fingerprint.py     # 配置指纹（canonical JSON + SHA-256，脱敏）
│   ├── runner.py          # SubprocessRunner / FixtureRunner
│   ├── run.py             # 一次评测运行编排 + 持久化
│   ├── baseline.py        # 基线登记/审批/查找
│   ├── compare.py         # 对比、回归/波动判定、归因
│   └── report.py          # comparison.md/json 渲染（zh/en）
├── scenario/
│   ├── primitives.py      # 9 类通用事件原语与双语定义
│   ├── schema.py          # 场景包 v2；保留 v1 交通包兼容
│   ├── registry.py        # 内置/外部包注册、版本索引、extend 守卫
│   └── packs/
│       ├── traffic.py     # 既有交通包（v1，不改语义）
│       └── pilots/
│           ├── elevator.yaml   # 扶梯/电梯安全包（v2）
│           └── gov.yaml        # 政务城市治理包（v2）
├── models/
│   └── event.py           # 加法：event_type_id / primitive；type 保留兼容别名
├── pipeline/
│   └── orchestrator.py    # 仅添加 run_log.config_snapshot，不改阶段逻辑
└── cli.py                 # 新增 eval / packs subcommands

eval/
├── seed/
│   ├── gt_v2.yaml         # 既有基线，只读
│   └── index.json         # GT 版本索引与批准状态（v3+ 追加）
├── baselines/index.json   # 已批准基线（按 pack@version + gt_version 键）
└── runs/                  # 评测运行产物（gitignore）
var/packs/                 # 外部场景包（运行时数据，gitignore）

tests/
├── unit/
│   ├── test_eval_gt.py
│   ├── test_eval_matching.py
│   ├── test_eval_metrics.py
│   ├── test_eval_fingerprint.py
│   ├── test_eval_compare.py
│   ├── test_scenario_primitives.py
│   └── test_scenario_registry.py
├── integration/
│   ├── test_eval_fixture_run.py
│   ├── test_eval_compare_flow.py
│   └── test_pack_onboarding.py
└── fixtures/eval/          # 录制的 events.json / run_log.json / llm_calls.jsonl
```

**Structure Decision**: 单项目结构。评测是引擎的消费者，不是第二个服务：它通过 CLI/子进程复用同一套 P0–P6 与凭证隔离；fixture runner 让指标逻辑可以零 token 回归。场景包注册表放在 `scenario/` 而不是平台数据库，因为评测与 CLI 必须在没有 003 平台进程时也能跑；平台侧只通过 `loader.available()` 读取同一注册表。

## Cross-Spec Changes (additive, compatibility-preserving)

| 变更 | 位置 | 为什么必须做 | 兼容策略 |
|------|------|--------------|----------|
| 事件新增 `event_type_id` / `primitive`，`type` 保留 | `models/event.py`、`specs/001.../contracts/event.schema.json` → v2 | 扶梯/政务事件无法映射到既有 4 个传输层类型；原语是 006 复用单元 | v2 读取器可由旧 `type` 推导 primitive；v1 事件 JSON 仍可读；P0–P6 判定逻辑不变 |
| `run_log.config_snapshot` | `pipeline/orchestrator.py` | 配置指纹不能靠评测器猜；窗长/步长/并发/模型必须自包含 | 追加字段；旧 run_log 仍可读，缺失字段标 `unknown` 并使对比不可归因 |
| 外部场景包目录 | `scenario/loader.py` / `registry.py` | 半天接入不应改代码；平台与 CLI 共享同一注册表 | 默认 `var/packs/`；内置包优先；同名同版本冲突明确失败 |

## Phases

### Phase A — 模型与契约（阻塞）

- 固化 v2 事件字段与 v1 兼容读取规则；更新/新增 JSON Schema。
- 新增场景包 v2 schema、9 类原语、注册表索引与 `extend, never rename` 守卫。
- 在 `run_log` 增加脱敏 `config_snapshot`；补兼容测试。

**Checkpoint**: 旧交通包与旧事件 JSON 仍通过现有测试；新 schema 可校验两版。

### Phase B — 评测核心（可独立验收）

- `gt.py`：加载 gt_v2，校验版本/视频/两级标签/修订史；输出统一 `GTEntry`。
- `normalize.py`：从 `events.json`/`player_package.json` 读取预测，标记 `evidence_complete` 与 `valid`。
- `matching.py`：一对一确定性匹配；实现匹配门限、anchor 时刻、定位命中。
- `metrics.py`：六类指标、事件/险情分离、零事件 N/A、逐视频与总体。

**Checkpoint**: 构造用例（≥3 类边界）逐条对齐 SC-005/SC-006/SC-007。

### Phase C — 运行、基线与对比

- `runner.py`：子进程 runner（真实运行，`--allow-cost`）与 fixture runner（测试/CI）。
- `run.py`：逐视频运行、重复次数、状态机、配置指纹、产物持久化。
- `baseline.py`：基线登记/审批/按 pack+GT 查找。
- `compare.py` + `report.py`：对比表、回归/波动判定、GT 版本归因、zh/en 渲染。
- `cli.py`：`eval run/compare/baseline/gt` 子命令。

**Checkpoint**: 用两份 fixture 运行产出对比表；回归项被标红、波动项不被误报；残缺运行被拒绝。

### Phase D — 两个试点包

- 用 v2 包格式实现扶梯/电梯与政务城市治理包；事件类型映射到 9 类原语；中英双语齐全。
- 为每类事件的 L0/L4/提示词引用登记"待建"或具体值；无 GT 时状态 `unevaluated`。
- `packs validate/register/list` + 半天接入 quickstart；注册守卫测试。

**Checkpoint**: 两个包通过校验并能加载；至少一个包在样本视频上产出带证据链的产物；交通包回归不受影响。

### Phase E — 验证与收尾

- 单元/集成测试；fixture 全链；真实种子回归（显式授权、记录成本）。
- 更新 `specs/README.md` 状态与 006 quickstart 的实测记录。
- 与 002/004/005 的接口对齐：评测产物可被后续 agent/检索/前台消费，不反向依赖它们。

## Risks & Mitigations

| 风险 | 影响 | 缓解 |
|------|------|------|
| 匹配规则一旦含糊，召回/定位会被重复计算 | 指标失真 | 本 plan 固定"匹配门限 5s / 定位门限 1s"两套阈值，构造用例覆盖 jilin 双事件与空档 |
| 模型非确定性导致回归误报 | 合并门禁不可信 | 默认 2 次重复 + min/max + 最小效应量；关键回归无条件标红 |
| 事件模型 v2 破坏既有前端/产物 | 兼容性回归 | `type` 保留兼容别名；v1 读取器；新增字段全部可选；旧测试必须全绿 |
| 新包无 GT 被当作"通过" | 虚假指标 | `unevaluated` 状态硬约束；无 GT 包不得输出指标结论 |
| 真实评测成本失控 | 费用 | 默认 fixture；真实运行需 `--allow-cost`；引擎预算断路器仍生效；评测记录成本 |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| 事件模型 v2（新增 `event_type_id`/`primitive`，`type` 变兼容别名） | 现有 4 个传输层类型无法表达扶梯跌倒、人群聚集等 006 事件；原语是跨包复用与类型判定的唯一稳定口径 | 只在新包里把领域事件硬塞进 `abnormal_stop`/`near_miss` 会污染指标与报告语义，且违反 Principle VII 的"原语"要求 |
| 评测数据使用文件而非数据库 | CLI/CI 必须可在没有 003 平台进程时独立运行；评测产物天然是版本化文件 | 引入 SQLite 表会把评测绑死在平台进程，且不利于 fixture 回放与 PR 附件 |

## Phase 0 / Phase 1 Outputs

- 阶段 0：[research.md](research.md) — 匹配/定位/噪声/成本/GT/包格式/指纹/兼容性决策与被否决方案。
- 阶段 1：[data-model.md](data-model.md) · [contracts/](contracts/) · [quickstart.md](quickstart.md)。
- 阶段 2：`tasks.md` 由 `$speckit-tasks` 生成；本命令不创建。
