# Research: 评测回归体系与场景包扩展

**Date**: 2026-10-20 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

本文件记录 006 的技术决策。所有决策都以"可确定性重算、可追溯到配置/GT、零 token 也能验证"为约束；不引入数据库、图算法库或新的模型依赖。

---

## D1. 评测执行模型：子进程 + fixture 双 runner

**Decision**

- 真实评测使用 `SubprocessRunner`：逐视频调用
  `python -m panoptes.cli analyze <video> --out <run_dir> --call-log <...> --progress-file <...>`，
  沿用现有凭证注入与预算断路器。
- 测试/CI 使用 `FixtureRunner`：从 `tests/fixtures/eval/<case>/` 读取已录制的
  `events.json`、`run_log.json`、`llm_calls.jsonl`，按同一 `EvalRun` 状态机走完指标与对比。
- 两个 runner 实现同一个 `Runner` 协议，评测核心不感知执行方式。

**Rationale**

- 子进程隔离凭证与崩溃，和平台任务执行语义一致（003 `TaskRunner`）；
- fixture runner 让核心指标可以零 token、毫秒级回归，避免"改指标必须花钱"；
- 不在评测器里重新实现引擎调用，避免两套执行路径。

**Alternatives considered**

- 进程内直接调用 `run_analysis()`：更快，但凭证/崩溃/取消与平台路径不一致；
- 只做离线指标脚本、不跑引擎：无法产出端到端时延和成本，也容易与真实产物脱节。

---

## D2. GT 加载与版本治理：不可变 YAML + 索引

**Decision**

- `gt_v2.yaml` 视为已批准的不可变基线，只读。
- 新版本写入 `eval/seed/gt_v3.yaml`、`gt_v4.yaml`……，文件头包含
  `gt_version`、`supersedes`、`ratified_at`、`status`、`revision_history`。
- `eval/seed/index.json` 记录版本 → 文件 → 状态（`draft|approved`）→ 审批人/时间；
  加载时以文件内容 + 索引双重校验，版本号与 `gt_version` 不一致即失败。
- 每条修订必须有四要素：`date`、`change`、`reason`、`evidence`；缺一即校验失败，
  只能保持 `draft`。**gt_v2 历史条目是例外**：现有 jilin 修订史只有 date/change，
  加载时标 `legacy_gap` 并在 HTML 审计报告提示；v3+ 起强制四要素。
- `jilin` 的"负转正"历史保留在 `gt_v2`/后续版本中，并标记为 GT 审计教学案例。

**Rationale**

- GT 是评测的根真值；文件版本化最符合现有仓库工作流（PR 评审可 diff）；
- 不引入数据库，避免评测依赖 003 平台进程；
- 索引解决"文件存在但未批准"的歧义。

**Alternatives considered**

- 直接覆盖 `gt_v2.yaml`：历史结论不可重算，违反 FR-015/FR-019；
- 存 SQLite：需要迁移、备份、并发控制，且评测 CLI 无法脱离平台运行。

---

## D3. 一对一匹配：两套阈值（匹配门限 5s / 定位门限 1s）

**Decision**

- 预测与 GT 的匹配门限：**时间区间重叠**，或 anchor 时刻差
  `|t_anchor_pred − t_anchor_gt| ≤ MATCH_GATE_S`（默认 `5.0s`，可配置）。
- anchor 优先 `t_contact_est`，否则区间中心；预测与 GT 使用同一规则。
- 对每个满足门限的 `(gt, pred)` 计算：
  - `dt = |anchor_pred − anchor_gt|`
  - `overlap = 区间有交集`
- 匹配顺序：所有候选对按 `(not overlap, dt, gt_index, pred_index)` 升序贪心分配；
  每个 GT 至多一个预测，每个预测至多一个 GT。排序键保证同一输入结果完全一致。
- **定位命中**：已匹配对中 `dt ≤ 1.0s`；`1.0s` 只用于定位指标，**不再决定是否匹配**。
- 未匹配的有效 GT → 漏检；未匹配的有效预测 → 误报候选（见 D4）。

**Rationale**

- 若匹配与定位都用 1.0s，定位命中率会退化成召回率，指标失去区分度；
- 5s 门限能识别"大致对、但定位偏了 1–5s"的预测，并让它进入定位指标而不是被当成凭空误报；
- 贪心 + 固定排序键满足 FR-012 的确定性一对一要求；jilin 双事件不会一预测双命中。

**Alternatives considered**

- 只按区间重叠匹配：对"区间不重叠但接触时刻接近"的预测过于苛刻；
- 全局最优分配（Hungarian）：需要额外依赖，且当前规模下贪心已确定、可解释；
  若未来种子集变大再评估。

---

## D4. 误报与险情：事件/险情分开，无效预测单列

**Decision**

- 只有 `evidence.is_complete=true` 的预测进入主指标；不完整预测写入
  `invalid_predictions`，不计 TP/FN/FP，但必须在对比表中披露数量与原因。
- 事件级误报率 `false_events_per_minute` = 未匹配的**事件级**有效预测数 ÷ 视频分钟数。
- 险情误报单独 `near_miss_false_per_minute`；险情预测不得计入事件误报率。
- 零事件视频：事件级召回为 `N/A`，不进入总体均值分母；误报率正常计入。
- 类型判定按 `event` vs `near_miss` 二分类；同时输出双向混淆计数；
  更细的 event-type 混淆作为附加表，不替代二分类指标。

**Rationale**

- 宪法「评测契约」要求两级标签分开；把险情误报混进事件误报会直接污染结论；
- 证据不完整的事件不能算"检出"（Principle I），但也不能悄悄消失，必须单列。

**Alternatives considered**

- 把不完整预测当作 FP：惩罚了"诚实标注局限"的事件，激励隐藏局限；
- 把不完整预测当作 TP：违反 Principle I。

---

## D5. 重复运行与"回归 vs 波动"

**Decision**

- 默认 `--repeats 2`（每个配置）；基线若只有 1 次，对比表标"基线无重复，显著性不可判定"。
- 每个指标主值 = 重复运行的中位数；同时保留 min/max 与每次运行的原始值。
- 关键回归无条件标红：
  - jilin 事件召回为 0；
  - 任一在基线中检出的 GT 事件在候选中全部漏检；
  - 事件级召回下降 ≥1 个事件。
- 非关键指标的回归判定：候选中位数同时满足
  1. 超出基线 [min,max] 与候选 [min,max] 的并集；
  2. 超过最小效应量：误报率 +0.5/min、定位命中率 −0.10、类型准确率 −0.10、
     调用数/输入 token/时延 +20%。
  否则标 `within_noise`，不阻塞合并。
- 重复次数、效应量写入配置指纹；跨运行不一致时对比表标"口径不可比"。

**Rationale**

- 模型输出非确定性；单次差异不能直接判回归，否则门禁会被噪声淹没；
- 关键回归（尤其 jilin）必须无条件暴露，不能被平均值或波动带掩盖；
- 先给可执行的 v1 口径，后续有更多重复数据再升级统计检验。

**Alternatives considered**

- 只跑一次：无法区分配置变化与随机波动；
- 立刻上显著性检验：样本量不足，且会引入统计依赖与解释成本。

---

## D6. 成本口径：非缓存调用、含重试、图像 token 计入输入

**Decision**

- 成本从 `llm_calls.jsonl` 读取：
  - `calls` = `cached=false` 的调用数（含重试、含解析失败调用）；
  - `input_tokens` = 所有非缓存调用的输入 token（含图像 token）；
  - `output_tokens` 单列展示；
  - 缓存调用单列 `cached`，不计入成本，但保留在台账。
- 若 `llm_calls.jsonl` 缺失，可回退到 `player_package.budget` 或 `run_log.budget`，
  但必须在 `cost_source` 标 `package`/`run_log` 并给出警告；不得静默混用。
- 成本指标按视频分钟归一：`calls/min`、`input_tokens/min`。

**Rationale**

- 缓存命中没有边际 token 成本；把它算进成本会低估真实收益、误导优化；
- 重试和解析失败确实产生费用，必须计入；
- 图像 token 是输入成本的一部分，不能漏。

**Alternatives considered**

- 只统计成功调用：会掩盖解析失败/重试的成本；
- 把缓存算作零成本且不展示：用户无法判断缓存命中率。

---

## D7. 配置指纹：canonical JSON + SHA-256，白名单字段

**Decision**

- 指纹输入（白名单）：
  - `pack_id@version`
  - `gt_version`
  - `plan`: window_s / stride_s / fps / width / focus_fps / focus_width /
    continuity_fps / continuity_max_frames
  - `models`: fast / strong（只记模型名，不记 base_url/key）
  - `prompts`: 实际使用的版本集合
  - `concurrency`
  - `strictness`
  - `repeat_count`、`match_gate_s`、效应量参数
  - 环境：`python_version`、`platform`、`git_commit`（若有）、`host_id_hash`
- canonical JSON：键排序、无空格、UTF-8；SHA-256 前 16 位作为 `fingerprint`，
  完整快照存入 `eval_run.json`。
- 任何白名单字段变化 → 指纹变化；对比表可归因。
- 不记录环境变量、API key、base_url 的凭证部分、文件系统绝对路径。

**Rationale**

- 没有指纹就无法区分"配置变了"还是"GT 变了"或"环境变了"；
- 白名单避免密钥/路径泄漏（Principle VIII）。

**Alternatives considered**

- 对 `RunConfig` 全量 `repr` 哈希：可能包含凭证或路径；
- 只 hash 模型名：窗长/步长/提示词变化会被漏掉。

---

## D8. 基线与对比：文件索引、按 pack+GT 约束

**Decision**

- `eval/baselines/index.json` 记录：
  `id`、`run_id`、`pack`、`pack_version`、`gt_version`、`fingerprint`、
  `metrics`、`approved_by`、`approved_at`、`note`。
- 基线审批命令：`panoptes eval baseline approve --run <id> --reviewer <name> --note <...>`。
- 对比默认选同一 `pack@version` + `gt_version` 的最新基线；允许 `--baseline <id|run_dir>`。
- 不同 GT 版本 / 不同 pack 版本 / 不同匹配口径的两次运行不得默认对比；
  必须 `--force-incomparable`，并在对比表顶部显示归因混淆警告。
- 对比产物：`comparison.json` + `comparison.md`，二者由同一结构化对象渲染。

**Rationale**

- 基线是评审决定，不是"最近一次运行"；必须显式批准；
- 按 pack+GT 约束避免把不同场景/不同真值的运行硬比。

**Alternatives considered**

- 自动把最近运行当基线：噪声和错误配置会被当成基线；
- 全局单一基线：无法支持多包与 GT 升版。

---

## D9. 场景包格式与注册：内置 + 外部 YAML/JSON，禁止执行外部代码

**Decision**

- 内置包：保留 `scenario/packs/traffic.py`（v1），新增试点包用 v2 YAML
  放在 `scenario/packs/pilots/`。
- 外部包：`PANOPTES_PACKS_DIR`（默认 `var/packs/`）下的 `*.yaml|*.yml|*.json`。
- 注册表 `var/packs/index.json` 记录每个 `id@version` 的文件、sha256、base、状态、
  事件 id 清单、参数键清单、GT 引用。
- `packs validate`：schema + 双语 + 悬空引用 + 原语 + 状态一致性，输出 JSON Pointer 定位。
- `packs register`：校验通过后原子写入外部目录与索引；同 id 同 version 已存在且内容
  不同 → 拒绝；同 id 新 version → 追加。
- 扩展既有包：`extends: <id>@<version>`；候选必须保留基包全部事件 id、参数键、
  GT 引用键；重命名/删除 → 拒绝，提示走显式版本迁移。
- 外部包只做数据加载，不 import Python，避免任意代码执行。

**Rationale**

- 半天接入的本质是"写参数、不写代码"；
- 禁止外部代码执行是安全底线（Principle VIII 的延伸）；
- 索引让平台、CLI、评测看到同一份包清单。

**Alternatives considered**

- 所有包都写 Python：接入门槛高，容易把领域逻辑写进代码，违反 Principle VII；
- 把包存数据库：评测 CLI 无法独立运行，且版本 diff 不直观。

---

## D10. 通用事件原语与事件模型兼容

**Decision**

新增 `EventPrimitive`（9 类，双语名/定义/L4 提示）：

| primitive | 含义 | 典型事件 |
|---|---|---|
| `contact` | 接触/碰撞 | 碰撞、刮蹭、贴靠 |
| `fall` | 跌倒/姿态突变 | 扶梯跌倒、老人摔倒 |
| `stationary` | 静止超时 | 违停、异常停车、大件行李滞留 |
| `intrusion` | 越界/闯入 | 周界越界、消防通道占用 |
| `direction` | 方向异常 | 逆行、逆向行走 |
| `density` | 密度异常 | 人群聚集、拥堵 |
| `object_appearance` | 新增/遗留物体 | 抛洒物、垃圾堆积、乱堆物料 |
| `fire_water` | 烟火/水渍 | 火情、冒烟、积水 |
| `occlusion_change` | 遮挡突变 | 镜头遮挡、篷布覆盖 |

事件模型采用**加法兼容**：

- 新增 `Event.event_type_id`（包内稳定 id）与 `Event.primitive`（枚举）。
- 既有 `type` 保留为兼容别名：读取 v1 时 `event_type_id = type`，并按
  `collision/scratch → contact`、`abnormal_stop → stationary` 推导 primitive；
  `near_miss` 无法可靠推导原语，留 `primitive=null`（险情语义由 `label` 保留），
  不得猜成 `contact`，否则会被接触类测量门禁误伤。
- 新包事件写入 `event_type_id` 与 primitive；`name_zh/en` 来自包，UI/报告优先显示名称。
- 事件 JSON 升 v2；旧 v1 事件 JSON 仍可被 normalizer 读取。
- P5 的"接触类必须测量收口"改为按 `label=event` + `primitive=contact` 判断，
  不再依赖 4 值枚举；`near_miss` 不进入接触类门禁。P0–P6 阶段顺序、阈值、预算逻辑不变。

**Rationale**

- 原语是跨包复用、类型判定与评测归一的稳定层；领域事件名只是显示层；
- `type` 保留别名可避免一次性打断 001/005 的所有消费者；
- 只改判定入口的字段来源，不改判定逻辑，符合 006 的范围边界。

**Alternatives considered**

- 继续用 4 个核心类型硬塞新领域：指标无法区分跌倒/静止/密度，违反 FR-023；
- 立即删除 `type`：破坏既有前端与产物，迁移成本与本特性无关。

---

## D11. 跨包回归与无 GT 包

**Decision**

- `pack.status`：`draft|pilot|evaluated|unevaluated|deprecated`。
- 只有 `evaluated` 包产生指标结论；`unevaluated`（无 GT）只允许 smoke：
  产出事件产物、记录人工抽查，不得写 `metrics` 或"达标"。
- 跨包回归：对每个 `evaluated` 包运行其 GT；新增/修改包后，交通包关键指标
  （事件召回、jilin ≥1、误报率）必须重跑；劣化作为回归项。
- `unevaluated` 包补齐 GT → 状态自动/显式升级为 `evaluated`，并触发一次回归。

**Rationale**

- 没有 GT 就没有分母，不能伪造指标；
- 跨包隔离必须用同一套指标口径，不能只看新包自己。

**Alternatives considered**

- 无 GT 包默认零分：会误伤新包；
- 无 GT 包默认满分：虚假宣称。

---

## D12. 双语与报告

**Decision**

- `eval run/compare` 支持 `--lang zh|en`；对比表列名、指标名、状态、警告均双份。
- `comparison.md` 默认按 `--lang` 输出；`comparison.json` 同时保存 `label_zh`/`label_en`。
- GT 与场景包校验错误信息至少包含中文与英文摘要；详细 JSON Pointer 不分语言。
- 评测产物属于开发者/评审产物，不进入产品 UI；但任何会被复制的表格文本必须双语完备。

**Rationale**

- 宪法 Principle IV 是平台级硬约束；评测报告会被评审/客户看到；
- JSON 双字段使前端或后续报告渲染不需要再翻译。

**Alternatives considered**

- 只做中文：英文评审无法使用；只做英文：中文团队无法评审。

---

## Resolved clarifications (spec ⇄ research)

| Spec 位置 | 原澄清 | 决策 |
|---|---|---|
| FR-008 | 重复次数与显著性口径 | 默认 2 次，中位数 + min/max；关键回归无条件标红；其余按 D5 的噪声带 + 最小效应量 |
| Assumptions | 半天接入是否含 GT | 不含；注册 + 1 段样本冒烟 ≤4h；GT 通过另计，无 GT 按 FR-028 标 `unevaluated` |
| Assumptions | 假事件容差 | 匹配门限 5s（区间重叠或 anchor ≤5s）；`≤1.0s` 只用于定位命中率；未匹配有效预测计误报 |
| Assumptions | 回归 vs 波动 | 同 FR-008/D5；重复次数与效应量写入指纹 |
| Assumptions | 成本 token 范围与险情误报 | 非缓存调用（含重试/解析失败）计入；图像 token 计入输入；缓存单列；险情误报单列 |

---

## Non-blocking open questions (implementation may refine)

1. `MATCH_GATE_S` 是否应按视频时长自适应（当前固定 5s，配置可覆盖）。
2. 多包同时回归的并行度与成本上限（当前建议串行包、包内按引擎并发）。
3. 显著性检验是否在积累 ≥5 次重复后升级为 bootstrap/置信区间（v1 不做）。
4. 外部包的签名/来源校验（v1 只做 sha256 与路径约束，不做 PKI）。
5. `event.type` 兼容别名的弃用时间（v2 读取器稳定后，由 001 决策）。
