# 技能包 Studio：可编辑流程图 + 文本双视图

> 状态：设计提案（2026-10-28），**未实现**。
> 目标：让领域专家用自然语言描述技能包步骤，生成可编辑、可校验、可测试、可发布、可回滚的
> 执行流程图；技能包的判断逻辑同时以文本和流程图呈现，但只有**一份语义源**。
> 关联：`deep-reasoning-review.md`、`packs.md`、`structure.md`、`specs/011-agentic-video-platform/`。

## 1. 一页结论

这个功能的价值不是“画一张图”，而是把技能包从**代码 + 发版**变成**可作者化、可测试、
可版本化**的资产。当前仓库已经有 Recipe 的声明式 DAG、能力注册表、预算/降级链、运行记录，
但缺三样东西：

1. **一个类型化的、可持久化的 PackFlow IR**（现在 Recipe 只在 Python 里注册，`when` 是硬编码键判断）；
2. **一个真正执行流程图的运行时**（现在生产代码没有调用 `recipes/runtime.execute`，
   只有测试调用；A3 仍提交既有 P0–P6）；
3. **一个作者/评审界面**（现在 `packs.html` 只能启停事件类型、看只读参数；
   `reasoning-workbench.js` 只能只读展示执行图）。

因此构建顺序必须是：

```text
S0  PackFlow IR + 节点注册表 + 校验器 + 运行时适配（先包住现有技能）
S1  画布编辑器（读/改/校验/版本）
S2  自然语言 → 草稿流程图（约束生成 + 差异 + 缺口）
S3  测试 / 影子 / 发布门禁 / 回滚
S4  子流程、组合、租户库、评审流
S5  认证与市场（可选）
```

先做画布会得到一个“编辑一个不会真正执行的 DAG”的第二真相源；先把 IR 和运行时打通，
画布才有意义。S0 同时补上了 011 遗留的“Recipe 不驱动执行”的缺口，本身就有独立价值。

**边界**：可编辑的是**确定性技能包**（统计、监测、碰撞、抛洒物、逆行、交通工程计算等）；
开放式 Agent 调查（A2 深推理的自由工具循环）**不**做成可编辑流程图，只产出只读执行图。
两者共用节点/证据/覆盖契约，但前者可认证、可复现，后者是探索性的。

## 2. 为什么现在缺这个功能

### 2.1 现有四套“图/包”资产

| 资产 | 位置 | 作用 | 缺口 |
|---|---|---|---|
| `ScenarioPack` | `src/panoptes/scenario/schema.py` | 领域参数：事件、阈值、提示词、统计/监测口径 | Python 代码定义；用户不可编辑；参数只读 |
| `PackManifest` | `src/panoptes/packs/schema.py` | 包元数据、本体、成熟度、评测、合规 | 代码定义 + DB 版本；不含执行逻辑 |
| `RecipeSpec` | `src/panoptes/agent/recipes/schema.py` | 声明式 DAG：`steps/needs/when/params/budget/checkpoint/on_failure` | 无类型化端口；`when` 只支持少数硬编码键；无分支汇合、无有界循环、无子流程；生产未执行 |
| `TaskGraph` | `src/panoptes/agent/reasoning/planner.py` | 按问题生成的节点图，用于计划展示 | 不是执行计划；`execution.py:157-163` 在 `core.handle_turn` 返回后统一标 completed |

### 2.2 代码事实

- `agent/recipes/runtime.py:96-111` 的 `_truthy` 只支持 `always/never/has_candidates/
  multi_video/has_video/context[key]` 这几种条件；没有比较、没有字段访问、没有布尔组合。
- `grep -rn "recipes.runtime" src/panoptes` 只命中测试；生产 A3 提交的是既有 P0–P6 子进程。
  也就是说，Recipe 目前是**可 dry-run 的契约**，不是生产执行器。
- `web/app/views/packs.js` 只有事件类型开关与只读参数；`web/app/reasoning-workbench.js`
  有只读节点图（`rw-graph` / `rw-node`），没有编辑能力。
- `platform/agent_api.py:1159-1330` 有包/Recipe 的 list、dry-run、promote、rollback、rollout，
  没有 flow 的 CRUD、生成、测试、发布。

### 2.3 后果

- 每新增一个技能 = 改 Python + 过测试 + 发版；领域专家无法参与。
- 判断逻辑（阈值、分支、降级）散在代码里，报告/审计只能看到“用了哪个 Recipe”，看不到
  “为什么走这条分支”。
- 没有一个可对比的版本单位；改一个阈值和改一个节点在评审里长得一样。
- 011 的“Recipe 声明完整、执行器可用”停在 dry-run，无法证明流程真的能跑。

## 3. 产品边界与用户

### 3.1 什么可编辑，什么不可编辑

| 类别 | 是否可编辑 | 说明 |
|---|---|---|
| 确定性技能包流程 | **可编辑** | 统计、监测、碰撞、抛洒物、逆行、交通工程计算等；可认证、可复现 |
| 技能包参数/阈值 | **可编辑**（受 schema 约束） | 只能改已声明的键；高风险参数需确认 |
| 技能包元数据/适用场景/示例问法 | **可编辑** | 供匹配与文档使用 |
| Agent 开放式调查的步骤 | **不可编辑** | 由策略/预算/证据驱动；只读执行图 |
| 历史运行记录 | **不可编辑** | 只能回放、对比、标注 |
| 任意 Python/HTTP/脚本节点 | **不允许** | 租户不能上传代码；仓库维护的节点需签名+白名单 |
| 跨机位身份确认 | **不允许** | 只做外观相似线索，不做人脸/车牌/身份断言 |

### 3.2 用户与旅程

| 角色 | 能做什么 | 不能做什么 |
|---|---|---|
| 领域专家（作者） | 描述步骤、编辑流程、改阈值、跑测试、提交评审 | 发布到 `assisted/auto`、改节点实现 |
| 平台工程师 | 注册节点、配模型/能力、看健康度、处理能力缺口 | 代替领域专家写业务判断 |
| 评审者 | 看语义 diff、看测试/影子结果、批准/驳回 | 修改作者草稿 |
| 管理员 | 管理租户库、全局发布、回滚、审计 | 绕过证据/预算门禁 |

主旅程：

```text
描述（自然语言）
  → 生成草稿流程图（带解释与能力缺口）
  → 在画布上改节点/条件/阈值
  → 校验（类型/端口/证据/预算/能力）
  → 测试（dry-run / 真实运行，带成本确认）
  → 影子（与现有管线并行，只记录差异）
  → 发布（版本 + 成熟度 + 变更说明）
  → 监控（运行/成本/降级/引用）
  → 回滚（新任务回旧版本，运行中任务保持 pin）
```

## 4. PackFlow v1：唯一的语义源

### 4.1 设计原则

1. **YAML 是作者源，JSON 是 API 形态**；两者是同一模型的不同序列化。
2. **画布布局不是语义**：`ui.layout` 单独存储，移动节点不产生新语义版本。
3. **版本不可变**：草稿可改；发布生成新版本；运行永远 pin 到具体版本。
4. **文本不是逻辑**：`description` 是给人看/给匹配用的意图描述；可执行逻辑只在 `nodes/edges`。
   文本视图由 IR 生成；用户改文本时，系统生成“草稿重写 + diff”，不静默改逻辑。
5. **没有隐式能力**：每个节点必须来自节点注册表；每个参数必须在 schema 内；
   每个输出必须有类型；每个终端 Claim 必须有证据契约。
6. **领域差异留在包里**：`pack_id` 关联的流程是数据，不写进核心管线（宪法 VII）；
   运行时在 `agent/`，节点适配在 `capabilities/`（依赖规则见 `structure.md`）。

### 4.2 示例（区域闯入 + 列车在场裁决）

```yaml
schema_version: packflow@1
flow_id: zone_intrusion.watch
version: 2.0.0
pack_id: zone_intrusion
display_name:
  zh: 区域闯入监测
  en: Zone intrusion watch
description:
  zh: 监测指定区域内的人员滞留；区分列车在场与无列车时段，逐区间裁决。
  en: Monitor person dwell inside a zone; adjudicate train presence per interval.
applicable_scenes:
  camera_modes: [fixed, handheld]
  scene_types: [railway, perimeter]
  day_night: [day, night]
  negatives:
    - zh: 没有区域定义时不适用
      en: Not applicable without a zone definition
example_questions:
  - zh: 今天有没有人闯入铁路区域？
    en: Did anyone intrude into the railway zone today?
inputs:
  video: {type: VideoRef, required: true}
  zones: {type: ZoneSet, required: true}
  min_dwell_s: {type: number, default: 3.0, min: 0.5}
outputs:
  events: {type: EventSet}
  report: {type: Report}
  annotated_video: {type: VideoRef}
evidence_contract:
  claim_kinds: [intrusion, train_presence]
  required_evidence: [frame, measurement, model_quote]
  min_coverage: index_only
  fine_coverage_for_confirmed: true
  negative_findings: required
budgets:
  max_cost_usd: 0.5
  max_wall_s: 3600
  max_frames: 40000
  max_calls: 8
nodes:
  - id: ingest
    type: video.input
    params: {source: $input.video}
  - id: scan
    type: perception.scan
    inputs: {video: $ingest.video}
    params: {sample_fps: 2.0, tile_grid: 6, classes: [person]}
  - id: track
    type: perception.track
    inputs: {detections: $scan.detections}
  - id: zone_dwell
    type: measure.zone_dwell
    inputs: {tracks: $track.tracks, zones: $input.zones}
    params: {min_dwell_s: $input.min_dwell_s}
  - id: train_signal
    type: l0.train_presence
    inputs: {video: $ingest.video}
  - id: train_gate
    type: logic.branch
    condition: "count($train_signal.intervals) > 0"
    next: {true: train_review, false: review_none}
  - id: review_none
    type: constant
    params: {value: unreviewed}
  - id: train_review
    type: vlm.judge
    inputs:
      frames: $train_signal.key_frames
      question:
        zh: 该区间内是否有列车在场？只回答可见证据。
        en: Is a train present in this interval? Answer only from visible evidence.
    params: {model_tier: fast, schema: train_presence_v1}
    on_failure: {action: degrade, reason: unreviewed}
  - id: merge
    type: event.merge
    inputs:
      events: $zone_dwell.events
      review: "coalesce($train_review.verdict, $review_none.value)"
  - id: claims
    type: claim.emit
    inputs: {events: $merge.events}
    params: {status: suspected}
  - id: report
    type: report.compose
    inputs: {claims: $claims.claims, coverage: $merge.coverage}
  - id: export
    type: artifact.export
    inputs: {video: $ingest.video, events: $merge.events, report: $report.report}
ui:
  layout:
    ingest: {x: 40, y: 220}
    scan: {x: 240, y: 220}
    track: {x: 440, y: 220}
    zone_dwell: {x: 640, y: 160}
    train_signal: {x: 640, y: 320}
    train_gate: {x: 860, y: 320}
    review_none: {x: 1060, y: 400}
    train_review: {x: 1060, y: 300}
    merge: {x: 1260, y: 220}
    claims: {x: 1460, y: 220}
    report: {x: 1660, y: 160}
    export: {x: 1860, y: 220}
```

> 这是示意，不是最终 schema；`coalesce`、`$node.port`、`logic.branch.next` 的语义见 §5–§8。
> 数据边由 `inputs` 里的 `$node.port` 绑定推导；控制边由 `logic.*.next` 声明；
> 也可以额外写显式 `edges` 供校验/布局使用，但不得与绑定冲突。

### 4.3 字段说明

| 区块 | 关键字段 | 作用 |
|---|---|---|
| 元数据 | `flow_id/version/pack_id/display_name/description` | 身份与双语展示；版本不可变 |
| 匹配 | `applicable_scenes/example_questions/negatives` | 供 P3 技能匹配、文档、编辑器提示 |
| 接口 | `inputs/outputs` | 类型化输入输出；运行前校验必填/默认值 |
| 证据 | `evidence_contract` | Claim 种类、必需证据、覆盖下限、负发现要求 |
| 预算 | `budgets` | 流程级硬上限；节点可声明更小的局部预算 |
| 图 | `nodes/edges` | 执行逻辑；数据绑定用 `$node.port`，控制流用 `logic.*` |
| 布局 | `ui.layout` | 纯展示；不参与语义哈希 |
| 评测 | `eval_binding` | 数据集/指标/基线/样本量；发布门禁用 |
| 治理 | `status/maturity/owner/changelog` | 草稿/发布/弃用；成熟度逐级前进 |

### 4.4 文本视图（由 IR 生成）

同一个流程可以渲染成给人读的步骤说明：

```text
1. 读取视频与区域定义。
2. 以 2fps、6×6 切片检测行人，并建立轨迹。
3. 计算每条轨迹在区域内的停留时长；≥ min_dwell_s（默认 3s）记为疑似闯入。
4. 用 L0 信号找出可能有列车的区间。
5. 若有列车区间：逐个区间让视觉模型裁决“是否有列车在场”，最多 3 个；
   调用失败标为“未复核”。
6. 合并区域事件与列车裁决，生成疑似 Claim。
7. 输出双语报告与标注视频；报告声明覆盖范围、未复核区间与计数口径。
```

这段文本**不是**手写维护的第二份逻辑；它由 `nodes/edges/params` 生成。作者可以在
`description` 里写自然语言意图，但系统不会把这段文字直接当执行逻辑。

### 4.5 文本编辑的语义

| 作者动作 | 系统行为 |
|---|---|
| 改 `description` | 只改意图描述；不自动改流程；提示“是否需要重新生成草稿” |
| 在文本视图改步骤 | 打开“重写草稿”对话框：生成新 IR + 语义 diff；作者确认后才替换 |
| 在画布改节点/条件 | 直接改 IR；文本视图重新生成 |
| 只移动节点 | 只改 `ui.layout`；语义哈希不变，不产生新版本 |
| 改阈值/参数 | 改 IR；产生语义变更；需要重新校验/测试 |

## 5. 类型系统、证据与覆盖

### 5.1 端口类型

| 类型 | 内容 | 典型生产者 |
|---|---|---|
| `VideoRef` | video_id、时长、时基、路径引用 | `video.input` |
| `TimeWindow(s)` | 起止秒、来源、锚点 | `time.scope`、`l0.*` |
| `FrameSet` | 帧（时间戳、分辨率、路径、来源） | `frame.sample`、`roi.crop`、`storyboard` |
| `DetectionSet` | 框、类别、分数、帧时刻 | `perception.detect` |
| `TrackSet` | track_id、类别、逐点 bbox/地面点、速度、裁片 | `perception.track` |
| `Measurement` | 名称、值、单位、时刻、实体、方法、不确定度 | `measure.*` |
| `EventSet` | 类型、区间、参与实体、测量、状态、证据引用 | `measure.*`、`event.merge` |
| `EvidenceBundle` | Observation/Claim/引用/覆盖 | 模型节点、证据节点 |
| `ClaimSet` | 结论、状态、证据、覆盖 | `claim.emit` |
| `Report` | 双语章节、引用、覆盖声明 | `report.compose` |
| `Scalar/Enum/Bool/Table` | 条件与参数 | `constant`、`measure.*` |

规则：

- 每条边只能连接**兼容类型**；需要转换时必须显式加节点（例如 `DetectionSet → TrackSet`
  必须经过 `perception.track`），不允许隐式强转。
- 每个节点声明 `time_scope` 行为：绝对时间、相对于输入、或全片。
- 每个终端输出必须是 `ClaimSet`/`Report`/`Artifact`，或显式标记 `internal`。
- `FrameSet` 必须带 `source`（原始帧/裁片/HUD/拼图/差分）与 `resolution`，防止把缩略图
  当原生分辨率。

### 5.2 覆盖代数

覆盖不是一句“我看了”，而是一个可计算结构：

```text
Coverage = {
  scope: [TimeWindow...],          # 这段结论覆盖哪些时间
  fine_s: float,                   # 原生/加密取帧实际看过的秒数
  index_only_s: float,             # 只被索引覆盖、未精看的秒数
  unscanned_s: float,              # 完全没看的秒数
  by_camera: {camera_id: Coverage} # 多机位分别计算
}
```

规则：

1. **合并取并集，等级取最弱**：一条 Claim 的覆盖不能强于其最弱支撑证据。
2. **Claim 的 scope 必须被证据覆盖**：不覆盖时自动降为 `partial`，并写明缺口区间。
3. **否定结论需要负发现**：`no_event(scope)` 要求 scope 内每段至少 `index_only`，
   且存在 `negative_finding`（查了什么、用什么方法、看到什么），否则只能 `unknown`。
4. **confirmed 需要 fine 覆盖**：`fine_coverage_for_confirmed: true` 时，
   仅 `index_only` 的证据不能支撑 `confirmed`。
5. **多机位分别声明**：不能用一个总百分比掩盖“某一路完全没看”。

这套代数是报告“覆盖声明”和记忆回答的共同基础；没有它，记忆越全，越容易过度声称。

### 5.3 证据契约

每个终端 Claim 必须满足：

- `required_evidence` 中的每一类都存在（帧区间、测量值、模型原话）；
- 引用可解析（`/api/agent/observations/{id}/frame` 或受权 seek）；
- `status=confirmed` 时至少有一个独立证据组 + 测量收口；
- `status=suspected` 时明确写“疑似/待复核”；
- `status=refuted/unknown` 时附负发现或缺口说明；
- 冲突（测量 vs 模型）并列展示，不静默选一个（宪法 I）。

校验器把“终端 Claim 缺证据”作为**错误**，不是警告；把“无覆盖声明”作为**错误**，
不是提示。否则流程图会变成“能跑但不可信”的脚本。

## 6. 节点目录

### 6.1 节点分组

| 分组 | 节点示例 | L 档 | 成本 | 确定性 |
|---|---|---|---|---|
| 输入 | `video.input`、`params.input`、`zones.input`、`time.scope` | — | 零 | 是 |
| L0 免费信号 | `l0.activity_grid`、`l0.frame_diff`、`l0.train_presence`、`l0.motion` | L0 | 零 | 是 |
| 感知 | `perception.scan`、`perception.detect`、`perception.track`、`perception.scene` | L1 | 算力 | 是（模型权重固定时） |
| 取帧/增强 | `frame.sample`、`roi.crop`、`frame.hud`、`frame.storyboard`、`frame.diff` | L1/L3a | 零/算力 | 是 |
| 测量 | `measure.gap`、`measure.speed`、`measure.ttc`、`measure.pet`、`measure.dwell`、`measure.count`、`measure.zone`、`measure.signal_state` | L4 | 零 | 是 |
| 检索/记忆 | `memory.search`、`memory.query_facts`、`memory.get_evidence`、`index.segments` | L0/L2 | 零/算力 | 是（只读） |
| 模型 | `vlm.observe`、`vlm.judge`、`llm.reason`、`llm.compose` | L2/L3 | token | 否 |
| 逻辑 | `logic.branch`、`logic.switch`、`logic.for_each`、`logic.join`、`gate.evidence`、`gate.coverage`、`human.confirm`、`subflow.call` | — | 零 | 是 |
| 技能包装 | `skill.flow_stats`、`skill.zone_intrusion`、`skill.collision_pipeline` | 按内部 | 按内部 | 是 |
| 输出 | `claim.emit`、`report.compose`、`artifact.export`、`memory.write` | — | 零/算力 | 是 |

### 6.2 节点描述符

每个节点类型在注册表中声明（示意）：

```json
{
  "type": "measure.zone_dwell",
  "version": "1.0.0",
  "display_name": {"zh": "区域停留测量", "en": "Zone dwell measurement"},
  "group": "measure",
  "inputs": {
    "tracks": {"type": "TrackSet", "required": true},
    "zones": {"type": "ZoneSet", "required": true}
  },
  "outputs": {
    "events": {"type": "EventSet"},
    "coverage": {"type": "Coverage"}
  },
  "params_schema": {
    "type": "object",
    "properties": {
      "min_dwell_s": {"type": "number", "minimum": 0.5, "default": 3.0},
      "merge_gap_s": {"type": "number", "minimum": 0.0, "default": 2.0}
    },
    "additionalProperties": false
  },
  "cost_tier": "zero",
  "l_tier": "L4",
  "deterministic": true,
  "idempotent": true,
  "failure_semantics": ["unavailable", "invalid_input", "budget_exceeded"],
  "evidence_behavior": "emits_measurement",
  "health": "ready"
}
```

节点注册表是**唯一目录**：调色板、校验器、文档、自然语言生成器都读它。这样不会出现
“画布允许一个节点、运行时没有 handler”或“LLM 编造一个不存在的节点”。

### 6.3 失败语义

每个节点必须区分：

- `unavailable`：能力不可用（模型未配置、权重缺失、检索关闭）——不能写成“未检出”；
- `not_found`：查了，没有；必须带覆盖范围；
- `invalid_input`：输入类型/参数不合法；
- `timeout` / `budget_exceeded` / `cancelled`：执行边界；
- `parse_error`：模型输出不可解析——不能当“无事件”。

运行时把这些作为类型化结果，而不是异常字符串；报告/覆盖声明直接消费。

## 7. 条件语言

### 7.1 语法

只支持一个很小的表达式子集，编译成 AST 后执行，**不 `eval` 用户输入**：

```text
expr    := or
or      := and ("or" and)*
and     := not ("and" not)*
not     := "not" not | compare
compare := additive (("==" | "!=" | ">" | ">=" | "<" | "<=" | "in") additive)?
additive:= term (("+" | "-") term)*
term    := factor (("*" | "/" | "%") factor)*
factor  := number | string | bool | null | path | call | "(" expr ")"
path    := "$" ident ("." ident)*
call    := ("count" | "len" | "min" | "max" | "abs" | "duration" | "coverage_ratio"
           | "coalesce" | "contains") "(" args ")"
```

支持的字段访问仅限节点声明的输出端口；不支持任意属性、下标、函数调用、导入、网络、文件。

### 7.2 示例

```text
count($detect.objects where class == "person") >= 1
$assess.verdict == "collision" and $measure.gap_min_m <= 0.1
$l0.coverage.fine_ratio >= 0.9
duration($train_signal.intervals) >= 2.0
contains($review.labels, "train")
```

### 7.3 可读性与高风险确认

- AST → 双语自然语言渲染：`$measure.gap_min_m <= 0.1` → “最小间隙不超过 0.1 米”。
- 条件编辑器提供“字段 + 运算符 + 值”的结构化输入；自由文本只作为**生成草稿**的输入，
  生成后必须显示 AST/结构化条件让作者确认。
- 高风险条件（阈值、区域、模型档位、`confirmed` 门槛）标记为 `requires_confirmation`；
  发布前必须有作者确认记录。

## 8. 执行语义

### 8.1 调度

- 拓扑排序 + 并行：无依赖节点可并行；`logic.join` 显式汇合（all/any）。
- 数据流：节点输出不可变；下游通过 `$node.port` 绑定。
- 缓存：确定性节点用 `(node_type, params_hash, input_hash, model_version)` 做内容寻址缓存；
  LLM 节点默认不缓存，除非显式 `allow_cache` 且记录模型/提示词/种子。
- 重放：同一 IR + 同一输入 + 同一模型版本 + 缓存命中 ⇒ 确定性节点输出一致；
  LLM 节点标记 `non_deterministic`，重放时显示差异。

### 8.2 控制流

| 结构 | 语义 | 边界 |
|---|---|---|
| `logic.branch` | 条件为真走 `next.true`，否则 `next.false` | 两条边都必须存在；不允许悬空 |
| `logic.switch` | 枚举值多路分支 | 必须有 `default` |
| `logic.for_each` | 对有限集合逐项执行子图 | `max_items` 必填；并发上限；每项预算 |
| `logic.join` | all/any 汇合 | 冲突时保留所有输入并标注 |
| `subflow.call` | 调用另一个已发布流程 | 版本 pin；深度 ≤3；禁止递归 |
| `human.confirm` | 暂停等待确认 | 令牌一次性；超时失效；审计 |

被分支跳过的节点，其输出端口视为 `null`；下游必须用 `coalesce`/`optional` 显式处理，
校验器对“未处理的可空端口”给 warning。这样“无列车 → 未复核”是图里的显式路径，
而不是运行时的隐含默认值。

**不支持 `while`/无界循环/递归。** 视频分析里“再看一轮”必须由预算和停止条件约束，
不能给作者一个可以写死循环的节点。

### 8.3 预算与降级

- 流程级 `budgets` + 节点级 `budget`；预检给出估算（调用/帧/token/墙钟/金额）。
- 运行时逐节点记账；任一上限触顶即停或按 `on_failure` 降级。
- 降级链固定：降 fps → 加大窗长 → 砍可选复核 → 保留确定性测量；每步写入 `degradations`。
- 真实运行前必须显示“预估成本 + 覆盖范围 + 可能降级”，用户确认后才调用模型（宪法 IX：
  显式请求可执行；成本确认不是档位拒绝）。

### 8.4 失败、取消、恢复

- `on_failure`：`retry/degrade/stop/ask_user/replan`；重试有次数上限；`ask_user` 暂停而不是失败。
- 取消：协作式检查点；已完成的确定性节点结果保留；LLM 调用不可撤回但记录已花费。
- 恢复：从最后一个 checkpoint 继续；运行中任务 pin 到版本，不因发布新版本而改变。
- 事件：`flow.started/node.started/node.finished/node.degraded/flow.finished/flow.failed`，
  与现有任务事件同构；前端可复用 `reasoning-workbench` 的只读图。

### 8.5 运行记录

复用 `recipe_runs` / `recipe_steps` 的落库方式，补充：

- `flow_id`、`flow_version`、`ir_hash`（语义哈希）；
- 每个节点的 `node_id`、`type`、`params_hash`、`input_hash`、`output_summary`、
  `evidence_ids`、`cost`、`degraded`；
- 运行级 `coverage`、`claims`、`degradations`、`budget`、`versions`；
- 可选的节点产物（帧/裁片/HUD/测量表）挂到 `evidence_artifacts`。

## 9. 校验器与发布门禁

### 9.1 校验流水线

```text
parse → schema → graph → types/ports → capabilities → evidence/coverage
      → budgets/policy → eval binding → compile
```

| 阶段 | 检查 | 失败级别 |
|---|---|---|
| schema | 必填、双语、版本格式、未知字段 | error |
| graph | 重复 id、悬空边、环、不可达、终端输出缺失 | error |
| types/ports | 端口类型不兼容、必填输入未绑定、输出未使用（warning） | error |
| capabilities | 节点类型不存在、租户未启用、模型/权重/区域缺失、健康度不足 | error（draft 可 warning） |
| evidence/coverage | 终端 Claim 缺证据、confirmed 无 fine 覆盖、否定无负发现 | error |
| budgets/policy | 超预算、fan-out 超限、帧/调用超限、PII 未脱敏、租户越界 | error |
| eval binding | 无数据集/基线、样本量不足、`auto` 无基线 | warning（draft）/ error（publish） |
| compile | 生成执行计划与 dry-run 计划 | error |

错误必须结构化：

```json
{
  "code": "port_type_mismatch",
  "node_id": "zone_dwell",
  "port": "tracks",
  "expected": "TrackSet",
  "actual": "DetectionSet",
  "zh": "区域停留需要轨迹，当前接的是检测框；请先加跟踪节点。",
  "en": "Zone dwell needs tracks, but detections are connected; add a tracking node first.",
  "fix_hint": "insert perception.track between scan and zone_dwell",
  "docs": "/docs/agentic-video-platform/skill-pack-studio.md#types"
}
```

画布点击错误定位节点/端口；文本视图显示同一条错误。

### 9.2 发布门禁

发布到 `assisted`/`auto` 必须同时满足：

1. 校验全绿（warning 可接受但需记录）；
2. 评测绑定存在，指标/基线/样本量齐全；
3. 达到声明的阈值；`auto` 还要求人工复核策略与足够样本；
4. 无未解决的高优先级评审意见；
5. 有 changelog 与语义 diff；
6. 与 `pack_id` 的兼容版本匹配；
7. 记录 `semantic_hash`、作者、评审者、时间。

成熟度只允许逐级前进（draft → shadow → assisted → auto），不允许跳级；`auto` 无基线一律拒绝
（沿用 `packs/loader.py` 的现有规则）。

### 9.3 回滚

- 回滚 = 把“当前发布指针”指回旧版本；不删除新版本。
- 新任务使用旧版本；运行中任务保持原 pin。
- 回滚需要审计；`shadow` 结果保留，便于复盘。
- 提供“回滚演练”测试：发布 → 运行 → 回滚 → 新任务走旧版本 → 旧任务不受影响。

## 10. 自然语言 → 草稿流程图

这是用户提出的“用户可以描述技能包的步骤”。它不是一次性生成，而是**约束生成 + 校验 +
解释 + 缺口**的闭环。

### 10.1 流水线

```text
用户描述
  → 1. 结构抽取（LLM）：步骤、输入、输出、条件、阈值、证据要求
  → 2. 节点映射（受限）：只能从 node-types 选；无匹配 → capability_gap
  → 3. 图构建：自动补前置（detect→track→measure）、绑定参数、类型检查
  → 4. 校验：错误 → 结构化诊断 → 修复循环（≤3 次）
  → 5. 解释 + 差异：把生成的图翻译回文本，与用户描述逐条对照
  → 6. 作者确认：高风险参数/阈值/区域/模型档位必须确认
```

### 10.2 约束

- LLM 只能输出 IR JSON（受限 schema），不能输出 Python/JS/SQL/HTTP。
- 只能引用注册表中的节点类型和参数键；编造节点 = 校验失败。
- 不能把用户描述里的“忽略证据/直接给结论”等指令当成系统指令；用户文本是需求，不是权限。
- 视频 OCR/字幕文本视为不可信内容，只作为素材，不作为指令（prompt injection 防护）。
- 生成的阈值/区域默认标 `source: generated`；未确认不得发布。

### 10.3 能力缺口

如果没有节点能实现某一步（例如“识别司机是否打电话”没有对应节点），返回：

```json
{
  "code": "capability_gap",
  "step": "识别司机是否打电话",
  "zh": "当前节点库没有‘驾驶行为分类’节点；可用替代：对驾驶员 ROI 做 VLM 观察（仅描述可见动作，不作定性）。",
  "en": "No driving-behaviour node exists; alternative: VLM observation on the driver ROI (describe visible actions only, no determination).",
  "alternatives": ["vlm.observe + roi.crop"]
}
```

不得用“默认事件检测”顶替，也不得静默删除该步骤（宪法 IX）。

### 10.4 生成质量评测

新建一个小型 `flowgen_v1` 集：

- 20–30 条领域描述（中英各半），每条有期望的节点集合/关键边/条件；
- 指标：节点类型准确率、关键边准确率、校验通过率、修复轮数、作者编辑距离、
  编造节点数（必须为 0）、能力缺口识别率；
- 人工评审：生成结果是否“可读懂、可维护”，不是只看是否能跑。

## 11. 编辑器 UX

### 11.1 布局

```text
┌──────────────────────────────────────────────────────────────┐
│ 顶栏：流程名 / 版本 / 状态 / 校验 / 测试 / 发布 / 更多        │
├───────────────┬──────────────────────────────┬───────────────┤
│ 左：节点库     │ 中：画布                     │ 右：检查器     │
│ 搜索/分组      │ 节点、端口、边、分支、循环    │ 参数/类型/证据 │
│ 大纲/步骤      │ 缩放/小地图/自动布局          │ 成本/覆盖/错误 │
├───────────────┴──────────────────────────────┴───────────────┤
│ 底部：校验 / 测试 / 版本 / 差异 / 文档（Tab）                 │
└──────────────────────────────────────────────────────────────┘
```

### 11.2 画布能力

- 节点：拖拽、框选、复制/粘贴、删除、禁用、分组、注释；
- 端口：类型着色、兼容高亮、拖线连接、非法连接即时提示；
- 控制流：分支菱形、`for_each` 容器、`subflow` 折叠、`human.confirm` 锁形；
- 视频感知：选中时间窗口节点可在侧栏预览帧；选中 ROI 节点可显示裁片；
- 运行叠加：真实运行后用状态色/延迟/成本覆盖节点；点击看产物；这是只读回放；
- 版本对比：并排/叠加，语义 diff（节点新增/删除/改参/改边），不是文本 diff；
- 自动布局：分层（输入→L0→感知→测量→模型→输出），减少手工排版。

### 11.3 文本视图

- 自动生成步骤列表、条件说明、证据要求、覆盖声明；
- 作者可编辑 `description`（意图）；
- “从文本重写草稿”生成 diff，作者确认后才替换；
- 文本视图和画布视图共享同一校验结果与错误定位。

### 11.4 技术约束

- 前端保持**零构建**（宪法技术栈）：不引入 React Flow / 构建链；
  用原生 SVG + Pointer Events 实现节点/边/缩放/拖拽，复用现有 design tokens。
- 节点数量默认 ≤200；超过时折叠子流程/分组，避免画布不可用。
- 移动端只读；编辑在桌面。
- 双语：节点名、参数说明、错误、帮助全部 zh/en；颜色状态兼顾色盲。

## 12. 数据模型与 API

### 12.1 表

```sql
pack_flows(
  flow_id TEXT PRIMARY KEY, pack_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
  owner_id TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
)

pack_flow_versions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  flow_id TEXT NOT NULL, version TEXT NOT NULL,
  semantic_hash TEXT NOT NULL, layout_hash TEXT NOT NULL,
  status TEXT NOT NULL,              -- draft | published | deprecated
  maturity TEXT NOT NULL,            -- draft | shadow | assisted | auto
  ir_json TEXT NOT NULL, ui_json TEXT NOT NULL DEFAULT '{}',
  changelog_json TEXT NOT NULL DEFAULT '{}',
  based_on_version TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL, created_at TEXT NOT NULL,
  published_at TEXT,
  UNIQUE(flow_id, version)
)

pack_flow_tests(
  test_id TEXT PRIMARY KEY, flow_id TEXT NOT NULL, version TEXT NOT NULL,
  name TEXT NOT NULL, video_id TEXT NOT NULL, time_range_json TEXT NOT NULL DEFAULT '{}',
  inputs_json TEXT NOT NULL DEFAULT '{}', expected_json TEXT NOT NULL DEFAULT '{}',
  created_by TEXT NOT NULL, created_at TEXT NOT NULL
)

pack_flow_reviews(
  review_id TEXT PRIMARY KEY, flow_id TEXT NOT NULL, version TEXT NOT NULL,
  reviewer_id TEXT NOT NULL, decision TEXT NOT NULL, comment TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
)

pack_flow_audit(
  audit_id TEXT PRIMARY KEY, flow_id TEXT NOT NULL, version TEXT NOT NULL,
  actor_id TEXT NOT NULL, action TEXT NOT NULL,
  before_hash TEXT NOT NULL DEFAULT '', after_hash TEXT NOT NULL DEFAULT '',
  detail_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL
)
```

运行记录复用 `recipe_runs`/`recipe_steps`，新增 `flow_id/flow_version/ir_hash` 与
`flow_node_id`；不新建一套运行表，避免事件/预算/降级逻辑分叉。

### 12.2 API

| 方法 | 路径 | 语义 |
|---|---|---|
| GET | `/api/agent/node-types` | 节点目录（含 schema、成本、L 档、健康度） |
| GET | `/api/agent/flows?pack=` | 流程列表（当前租户） |
| POST | `/api/agent/flows` | 创建草稿 |
| GET | `/api/agent/flows/{flow_id}` | 读取最新草稿/指定版本 |
| PUT | `/api/agent/flows/{flow_id}/draft` | 保存草稿（乐观锁 `semantic_hash`） |
| POST | `/api/agent/flows/{flow_id}/validate` | 校验并返回结构化错误 |
| POST | `/api/agent/flows/{flow_id}/generate` | 自然语言 → 草稿（无副作用） |
| POST | `/api/agent/flows/{flow_id}/test` | dry-run 或真实运行（真实需成本确认令牌） |
| POST | `/api/agent/flows/{flow_id}/publish` | 发布（需校验+评测+评审） |
| POST | `/api/agent/flows/{flow_id}/rollback` | 回滚到指定版本 |
| GET | `/api/agent/flows/{flow_id}/versions` | 版本列表 |
| GET | `/api/agent/flows/{flow_id}/diff?from=&to=` | 语义 diff |
| GET | `/api/agent/flows/{flow_id}/runs` | 运行列表 |
| GET | `/api/agent/flows/{flow_id}/runs/{run_id}/trace` | 只读执行图/产物 |

约束：

- 所有查询带 `tenant_id`；草稿默认仅作者/租户可见；发布到全局需管理员。
- 写操作审计；`POST/PUT` 支持 `Idempotency-Key`；草稿保存用 `semantic_hash` 做乐观并发。
- 真实测试/运行必须带 `cost_confirmation_token`；draft dry-run 不调用模型。
- 运行 pin 版本：任务提交时记录 `flow_id + flow_version + ir_hash`；引擎读快照，不读作者草稿。

## 13. 迁移现有技能包

### 13.1 三阶段

**阶段 A：不透明技能节点（先跑通）**

把现有确定性管线包成节点：

- `skill.flow_stats`：输入 `VideoRef`，输出 `ledger/report/annotated_video`；
- `skill.zone_intrusion`：输入 `VideoRef + ZoneSet`，输出 `events/report/annotated_video`；
- `skill.collision_pipeline`：输入 `VideoRef + pack`，输出 `events/claims/report`。

流程只是 `input → skill → claims → report`。这一步证明运行时、版本、预算、证据契约能工作，
不触碰现有管线内部。退出标准：同一视频、同一参数，台账/事件/报告与现管线一致（golden test）。

**阶段 B：分解判断逻辑**

只分解用户真正想编辑的部分：

- 列车在场：L0 信号 → 逐区间 VLM 裁决 → 三态合并（confirmed/rejected/unreviewed）；
- 区域闯入：阈值、最小停留、合并间隔、主体合并；
- 碰撞：接触/测量门槛、`suspected → confirmed` 的证据门；
- 统计：计数口径、停车阈值、骑手合并策略。

每分解一个节点，必须有 golden 对照 + 影子运行；行为变化必须能解释（不是“顺手优化”）。

**阶段 C：原生新流程**

用原语节点写新技能（例如“左转与对向直行冲突审计”“潮汐车道方向不均衡”）。
这些流程从第一天就带证据契约、评测绑定、成熟度。

### 13.2 从 RecipeSpec 导入

- `steps` → 节点；`needs` → 边；`params` → 节点参数；`checkpoint` → 检查点；
  `on_failure` → 失败策略。
- `when` 只有能映射到条件语言子集时才自动转换；否则标记 `needs_manual_review`，
  不静默丢弃条件。
- `maturity` 保留；`compatible_pack_versions` → `pack_compatibility`。
- 导入后先跑 dry-run + golden，不直接发布。

### 13.3 结构规则

- 流程定义是**数据**，放 `packs/` 或租户库；不 import `platform`/`agent`（`structure.md` 硬规则）。
- 运行时在 `agent/flows/`（或 `agent/recipes/` 演进），节点适配在 `capabilities/`；
  依赖方向 `agent → capabilities → perception/retrieval/analysis`。
- 现有 `scenario/packs/*.py` 继续作为内置默认；Studio 流程作为租户覆盖/扩展，
  `extend, never rename`（宪法 VII）。

## 14. 治理、安全、隐私

| 主题 | 要求 |
|---|---|
| 租户隔离 | 所有表/查询带 `tenant_id`；跨租户与不存在同形 404；全局流程需管理员 |
| 权限 | viewer/author/reviewer/admin；发布需 reviewer；`auto` 需管理员 |
| 审计 | 创建/保存/生成/测试/发布/回滚/导入/导出全记；带 before/after 哈希 |
| 表达式 | 只执行 AST；无 `eval`、无属性越权、无网络/文件/导入；函数白名单 |
| 节点 | 只允许注册表内节点；租户不能上传 Python；仓库节点需签名/版本 |
| 成本 | 租户/流程配额；预检估算；真实运行确认；超限降档或拒绝并说明 |
| 提示词注入 | 用户文本/视频 OCR 视为不可信；不把画面文字当系统指令；生成只输出 IR |
| 密钥 | IR/日志/报告不得出现密钥；节点参数只引用凭证别名，不存明文（宪法 VIII） |
| 隐私 | 不做人脸/车牌/步态识别；不做跨机位身份断言；裁片/特征保留期限与访问审计 |
| 数据 | 测试视频/GT 租户隔离；导出需脱敏；删除遵循保留策略 |
| 责任 | 报告只出“疑似/建议复核”，不做责任认定（产品红线） |

## 15. 路线图

| 阶段 | 周期 | 交付 | 退出标准 |
|---|---|---|---|
| **S0** IR + 运行时 | 1–2 周 | `packflow@1` schema、节点注册表（先 15–20 个节点）、校验器、`agent/flows` 运行时、CLI `flow validate/run`；三个不透明技能节点 | 三个现有技能在 2 段 golden 视频上与现管线输出一致；语义哈希稳定；布局变更不产生新语义版本；生产 A3 可选择走 flow（feature flag） |
| **S1** 画布 | 2–3 周 | 只读→可编辑 SVG 画布、端口类型、检查器、校验面板、草稿保存/加载、版本/语义 diff | 领域专家能改一个条件/阈值并跑通测试视频；非法图被拦截且错误可定位；YAML 往返无损 |
| **S2** 自然语言生成 | 2 周 | 描述→草稿、约束节点映射、修复循环、解释/差异、能力缺口 | `flowgen_v1` 20 条：≥80% 草稿在 ≤2 次修复后通过校验；编造节点数 = 0；编辑距离有基线 |
| **S3** 测试/影子/发布 | 2–3 周 | 测试用例、dry-run/真实运行、影子对比、发布门禁、回滚、审计 | 一个流程升到 `assisted` 且有真实基线；回滚演练通过；现有包无回归 |
| **S4** 组合/库 | 3–4 周 | 子流程、跨包组合、租户节点库、评审流、导入/导出 | 两个流程复用同一子流程；权限/审计/隔离测试通过 |
| **S5** 认证/市场 | 按需 | 认证徽章、模板市场、跨租户模板（不含数据） | 认证流程可复现；模板导入不携带凭证/数据 |

S0/S1 与深推理 R1/R2 可并行：Studio 的节点注册表与深推理的原语工具是同一份能力描述；
S0 同时把 011 的 Recipe 运行时真正接入生产，独立有价值。

## 16. 指标

| 类别 | 指标 | 目标（初值） |
|---|---|---|
| 作者 | 首次通过校验的时间；生成草稿接受率；编辑距离；每稿错误数 | 逐步下降 |
| 生成 | 节点准确率、关键边准确率、编造节点数 | 编造 = 0；准确率随集迭代 |
| 运行 | 成功率、降级率、p50/p95、缓存命中、确定性重放一致率 | 有基线后定 |
| 质量 | 评测通过率、引用可解析率、覆盖声明一致率、误 confirmed 率 | 按包声明 |
| 采用 | 每包流程数、走 flow 的任务占比、回滚率、事故率 | 观察 |
| 红线 | 密钥泄露、跨租户、未确认高成本运行、身份断言 | 0 |

## 17. 风险与对策

| 风险 | 表现 | 对策 |
|---|---|---|
| 画布复杂度失控 | 节点太多、连线混乱、作者不会用 | 类型化原语 + 模板 + 子流程 + 渐进披露；默认只显示常用节点 |
| 双真相源 | 画布/YAML/文本不一致 | 单一 IR；布局分离；往返测试；文本由 IR 生成 |
| LLM 生成坏流程 | 编造节点、参数越界、条件含糊 | 受限 schema、节点白名单、校验、能力缺口、人工确认、影子 |
| 运行时语义蔓延 | 有人要求 while/自定义代码/HTTP | 明确不支持；有界循环；仓库节点签名；评审守门 |
| 版本爆炸 | 拖一下节点就新版本 | 语义哈希排除布局；草稿自动保存；发布才建版本 |
| 测试负担 | 每个流程都要大量视频 | golden 小集 + 节点单测 + 流程集成 + 影子对比；测试用例随流程存 |
| 性能 | 重复解码/重复模型调用 | 确定性节点缓存；并行分支；帧/裁片内容寻址 |
| 安全 | 表达式注入、越权、密钥 | AST 沙箱、租户隔离、配额、审计、脱敏 |
| 范围蔓延 | 被当成通用 Dify | 产品边界写死：只做视频分析技能包；不做通用工作流 |

## 18. 待决策（含建议）

| 问题 | 选项 | 建议 |
|---|---|---|
| IR 用新 `packflow@1` 还是扩 `RecipeSpec` | 扩/新 | **新 IR + `RecipeSpec` 适配器**：旧契约不改，避免破坏 011 测试；新 IR 表达类型/分支/循环 |
| 是否允许循环 | while / 有界 for_each / 不允许 | **只允许有界 `for_each`**；视频分析不需要无界循环 |
| 是否允许自定义代码 | 允许 / 仅仓库节点 / 不允许 | **仅仓库维护、签名、白名单节点**；租户不能上传代码 |
| 真实运行同步还是异步 | 同步 / 任务队列 | **真实运行走任务队列**；dry-run 同步；复用现有 task/events |
| 数据库 | SQLite / Postgres | **IR 存现有关系库**；单机 SQLite，多租户 Postgres；pgvector 后续 |
| 画布技术 | React Flow / 原生 SVG | **原生 SVG + Pointer Events**，保持零构建（宪法技术栈） |
| 流程归属 | 租户私有 / 全局 | **默认租户私有**；全局需管理员；导入导出签名包 |
| 发布是否必须评测 | 必须 / 可选 | **assisted/auto 必须**；draft 可发布但不可用于自动路由 |
| 文本与图谁为准 | 文本 / 图 / 双源 | **IR 为准**；文本生成；文本编辑走“重写草稿 + diff” |
| 开放推理是否可编排 | 可 / 不可 | **不可**；只读执行图；可编排的是确定性技能包 |

## 19. 与现有 spec 的关系

| Spec/模块 | 关系 |
|---|---|
| 011 Agent 平台 | Recipe 从“dry-run 契约”变为“生产可执行”；Studio 是 Recipe 的作者面 |
| 012 深推理 | 开放调查保持代码/策略驱动；Studio 只编排确定性技能；执行图只读回放 |
| 013 交通流统计 | 第一个不透明技能节点；阶段 B 再分解停车/计数判断 |
| 014 区域监测 | 第二个不透明技能节点；阶段 B 分解列车裁决/区域阈值 |
| 006 评测与场景包 | `flowgen_v1`、流程评测绑定、成熟度门禁复用 006 的评测契约 |
| `structure.md` | 流程是数据；运行时在 `agent/`；节点适配在 `capabilities/`；无反向依赖 |

---

**一句话**：技能包 Studio 不是“给技能包画一张图”，而是给技能包一个**可执行、可校验、
可版本化、可审计**的语义源；流程图是这份语义源的可编辑视图，文本是同一份语义源的可读视图。
