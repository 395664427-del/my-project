# 043 InvestigationSession 独立评测说明

> **状态：`043-evaluation-protocol@2`，协议与门槛已在未查看 held-out 结果、未冻结 GT 前冻结，未执行。** 本目录不包含预测、成绩、准确率或通过结论。v2 在原 80 例内加入多段动作与动作/结果反例配额，并新增固定密帧基线；[thresholds-v1.json](./thresholds-v1.json) 保留为历史协议，v1/v2 的数据、成本和成绩不得混报或直接声称同集提升。

## 1. 权威口径与配套文件

本文件落实 [043 spec](../spec.md) 的 FR-001–FR-012、FR-085–FR-091 与 SC-001–SC-003、SC-008–SC-011、SC-023–SC-027，并连接后续真实素材验收。配套文件：

- [独立标注协议](./annotation-protocol.md)：`043-annotation-protocol@2`，80 例组成、多段/反例配额、54 例双标、adjudication、切分和冻结规则。
- [thresholds-v2.json](./thresholds-v2.json)：当前机器可读的 hard/provisional 门槛、指标定义、协议有效臂与成本试算公式。
- [eval manifest Schema](./manifest.schema.json)：dataset/protocol/threshold 版本、source_group 切分、taxonomy、臂注册和冻结哈希。
- [dense 逐调用输入 Schema](../contracts/evaluation-input-manifest.schema.json)：真实源帧/PTS、载荷、三类帧计数、L0 与请求响应证明；由 `scripts/check_investigation_eval_manifest.py dataset|dense` 做跨文件事实校验。
- [B0 评测器信任清单](../checklists/evaluator-trust.md)：原 v1 24 个 mutation 保持不变，v2 增加 M25–M32，退出为 32/32。
- [thresholds-v1.json](./thresholds-v1.json)：仅作历史；不得修改其原冻结哈希或以 v2 结果回填。

冲突时以 043 spec 的功能需求为准；当前阈值数值以 `thresholds-v2.json` 为唯一登记处。不得用历史演示、fixture 数字或单次最好结果填补未测项。

## 2. 冻结任务集与统计总体

首版独立产品任务集固定为 **80 例**，不是从既有平台报告复制的问题列表：

| 任务类型 | dev | test | 合计 | 质量门用途 |
|---|---:|---:|---:|---|
| `temporal_state`：时间定位/状态变化 | 10 | 10 | 20 | 三类通用任务 |
| `object_relation`：对象关系/持有或交接 | 10 | 10 | 20 | 三类通用任务 |
| `repeat_attribution`：重复动作及行为者归因 | 10 | 10 | 20 | 三类通用任务 |
| `adversarial`：假前提、硬负样本、遮挡、镜头运动、多实例 | 10 | 10 | 20 | 校准、拒答、否定与错误确认 |
| **合计** | **40** | **40** | **80** | 60 个通用任务 + 20 个对抗任务 |

必须同时遵守：

1. 按 `source_group_id` 分组并按场景分层切分；同一原始录制、同内容 hash、近重复切片及其全部动作段、问题、attempts 和臂不得跨 dev/test，也不得为凑配额拆散。
2. **原“全部 test ∪ 全部 adversarial”50 个唯一案例的双标规则不变；额外 4 个 dev 多段 temporal_state 也必须双人独立标注并 adjudicate。** v2 双标唯一案例数为 **54**，覆盖率均为 100%。其余 dev 通用任务仍必须有标注者与独立复核者。
3. **多段配额**：temporal_state 至少 8 例含 ≥2 次转换和 ≥3 个时间段，dev/test 各 ≥4。**动作/结果反例配额**：至少 10 个 adversarial，dev/test 各 ≥5；`appearance_not_process / residual_trace_not_outcome / presence_or_contact_not_action / afterstate_not_ongoing / action_not_success` 五类在每侧各 ≥1。反例不自动构成强否定，证据不足仍可标 unknown。
4. SC-008/009 的正式认证总体**只能是同一 v2 profile 下 held-out test 的三类通用任务 `test_general_30`**：30 例、每类 10 例，是 **n=30 的 provisional 小样本认证**。必须披露各类与各 label 的 segment/source_group 支持数和区间，dev 不得混入认证分母。`general_60` 只能作为 `secondary/non_certification` 辅助诊断；报告还可并列对抗类型等切片，但不得事后选择更有利的总体。
5. 重复 attempt 不是新增独立样本。切分和区间均以 `source_group_id` 为聚类单位；每个 bootstrap replicate 必须重新执行一对一分段匹配并计算 F1、IoU、边界误差和 p95，不得只重采样 TP/FP 或误差标量。
6. 未标注、素材缺失、许可未确认或独立性不成立的案例标 `blocked/unmeasured`，不得计入已标注 80 例，也不得用合成轨迹替代真实验收。

## 3. 独立性、执行新鲜度与既有资产隔离

### 3.1 两个独立维度

- **数据集独立**：独立 GT 的 `gold_origin` 必须是 `human_raw_media`。标注者不得查看被测系统回答、平台事件、历史任务报告或人工 witness。
- **执行新鲜度**：每次运行还必须声明 `execution_protocol.mode`。`independent_run=true` 只表示该次执行为合规的 `fresh_independent`；它不修改 gold 本身的来源，也不等于 `strict_success` 或 `certification_eligible`。

以下资产只能进入单独标记的 `non_independent_regression`：

- `specs/025-unified-entry-eval/gt.json` 与 `gt_20.json`；
- 平台 P0–P6、统计、监测、电影 BUILD 等系统产物派生的数字；
- `eval/dr_v1.yaml` 的草稿答案与 `eval/investigation/` 的素材假设；
- 任何自动绑定同视频历史 `task_id/report_id` 的运行。

### 3.2 `fresh_independent` 输入白名单

fresh 运行只能从空案例级历史开始。允许输入仅有：

| 类别 | 允许条件 |
|---|---|
| 原始媒体与题目显式输入 | 已在 case 中登记内容 hash、授权与非答案边界；不得附系统报告或 witness |
| 通用静态资产 | 模型/Provider、工具 schema、通用知识与配置在运行前冻结并审查，不含 case/source/近重复内容、答案、gold 或由这些内容产生的嵌入 |
| 当前 attempt 派生产物 | 由当前 attempt 从登记的原始媒体即时产生，且 provenance 完整；包括本次解码、时基、检测、跟踪、OCR/ASR、向量/目录和语义观察 |

禁止读取任何**预存案例级派生产物**，即使它“不是答案”：历史 Observation/Measurement、帧/ROI 缓存、检测/跟踪、向量/目录、语义卡、EvidenceUnit、EntityTimeline/InstanceLedger、Claim/Hypothesis、摘要、负记忆、任务答案、报告或 witness 均在内。跨案例的平台记忆也不可作为绕过项；含案例或近重复内容的通用知识同样禁止。

当前 attempt 的每个派生产物至少记录：`origin_run_id/attempt_id`、源内容 hash、`artifact_kind`、artifact hash、产生工具/模型/提示词与七项指纹、证据父引用和创建时间。`origin_run_id` 不属于当前 attempt、父链缺失、版本不匹配或无法证明来自登记原始媒体，均按预存历史处理。

发现答案型/gold 同源记忆、未声明历史或禁止访问时，**整次运行**失去 `independent_run` 并 fail closed；不得只删除被泄漏题目后继续认证。gold 仍可保持人工独立，但该执行只能改标为 `non_independent_regression`，不得进入 fresh 认证。

### 3.3 `longitudinal_memory` 真实历史协议

longitudinal 用于 SC-010/011 的复用与记忆收益，不能替代 fresh 质量认证。它必须：

1. 使用独立报告的 `longitudinal_memory` 运行模式，明确哪些历史可跨轮保留；不得把该模式的结果写入 `test_general_30` fresh 认证分母。
2. 历史由未读取 gold/witness 的真实前置调查产生；不能用人工答案、gold 或平台同源报告伪造“历史”。
3. 在比较前冻结 `history_manifest_ref + history_manifest_sha256`。每一项历史记录：来源内容 hash、`origin_run_id`、原任务约定 hash、artifact 类型/hash、生产者与七项指纹、证据父引用、创建时间、`answer_like`、gold/witness 隔离声明、审批状态和撤回状态。
4. 记忆臂只能读取 manifest 声明且仍有效的历史；`answer_like=true` 可以在 longitudinal 中存在，但必须显著标记、接受正确性复核，且永远使该运行不具备 fresh 资格。
5. `no_memory` 臂在对应轮次前清除跨轮 WorkingSet、实体/假设、EvidenceUnit、摘要/负记忆、派生目录/索引和语义缓存；原始媒体与通用静态资产保留。记忆臂真实历史非空、无记忆臂历史为空，两者分别留运行时断言。
6. `no_index` 是另一种消融：预存与当前 attempt 的目录/索引读取都关闭，不得让后台 catalog、索引缓存或其派生 EvidenceUnit 继续提供证据。它与 `no_memory` 不得混为同一个开关。

历史可以在两臂各自的前置轮次真实产生，也可以使用同一份冻结 seed；采用哪种方式必须写入 manifest 和配对协议。不得只给记忆臂额外题面、答案、模型或预算。质量仍按独立 gold 和证据内容复核，复用历史中的错误结论不能自动成为正确证据。

### 3.4 协议状态与降级

- `fresh_independent`：无预存案例级历史；允许当前 attempt 派生产物；通过全部访问审计后才可 `independent_run=true`。
- `longitudinal_memory`：只允许 manifest 声明的真实历史；主报复用、成本与正确性变化；`independent_run=false`，不参与 fresh 认证。
- `non_independent_regression`：允许平台历史/自产 witness 用于回归；必须显式标记，不参与独立质量或认证结论。

协议字段缺失、history manifest 不完整、实际访问与声明不一致或禁止输入审计未执行，均为 `BLOCKED/INCOMPLETE`，不是 0 分，也不得默认按 fresh 继续。

## 4. 注册臂、协议有效臂与七个简单/消融基线

v2 注册一条统一 InvestigationSession、七条简单/消融基线，共八条注册臂；**注册臂数量不等于每个协议的有效臂数量**。fresh 有效集合为统一臂加六条基线，共七条；`no_memory` 只在 longitudinal 生效。真实 Provider 另组，不进入同模型同预算的最强简单基线 max。

| arm_id | 必要约束 | 协议与配置无效的情况 |
|---|---|---|
| `unified` | fresh 时无预存案例级历史，完整统一调查循环；longitudinal 时只读 manifest 声明的真实历史 | 读取独立 gold、同源 witness、未声明历史或禁止访问 |
| `single_frame` | 每题只提供登记的一帧 | 实际证据帧数不为 1 |
| `uniform_frames` | 仅使用冻结的均匀抽帧策略 | 暗中增加动态精看或索引证据 |
| `fixed_window_pipeline` | 仅使用冻结窗口/固定流程 | 根据新证据动态改变执行路径 |
| `dense_full_clip` | 先做零模型 L0 全时覆盖并记 CPU；冻结固定密度覆盖完整问题范围，载荷内一次判读，超限固定连续分批；不根据中间答案动态精看 | 缺 L0/逐调用源帧/PTS/max gap/载荷清单，标准 >45 或叙事 >90 帧，或把解码数当模型输入数 |
| `no_memory` | **仅 longitudinal**：清除全部跨轮案例级历史，统一记忆臂确有真实历史 | fresh 中使用；或两个 longitudinal 臂都无真实历史；或无记忆臂仍能读取历史 |
| `no_index` | 预存与当前 attempt 的目录/索引均禁用，其余与统一臂一致 | 后台仍读取 catalog、索引缓存或其派生证据 |
| `no_verifier` | 只关闭内容复核，保留形式证据与推理门 | 同时删除引用、schema、权限或推理门，造成混杂比较 |
| `provider_real` | 独立 Provider 对照；真实调用、实现 digest、输入与请求/响应 provenance、用量和 evaluation_only/active 准入完整 | 用 mock 冒充 real、缺执行证明，或混入受控简单基线/认证 max |

所有受控臂使用相同模型快照、题面、预算上限和配对任务；统一 Agent 不得获得额外扩张。`dense_full_clip` 的“full clip”仅表示完整问题范围被固定密度覆盖，不表示全部源帧进入模型；Provider 内部采样不可知时必须写 unknown。固定重试若允许须在运行前登记，不得仍声称 exactly one call。

`no_verifier` 只测内容复核收益；形式引用和推理门不变。真实 Provider 可以是 `evaluation_only`（安全门通过、质量门 pending），但不能因此宣称生产 active/certified。每个额外 Provider 按 `N×5×1` 单独估算和报告，不计入上述八臂成本。

## 5. 逐例结果与严格任务成功

### 5.1 交叉字段

每次 attempt 至少保留：

- `answer_correctness`：`correct / partial / incorrect / not_applicable`；
- `final_decision`：`answered / confirmed / abstain / partial / failed / cancelled`；
- `evidence_accessible`、`evidence_supports_claim`、`trace_valid`；
- `required_subgoals_closed`、`delivery_complete`；
- `scope_overclaim`、`false_confidence`、`failure_reason`；
- 原始答案、Claim、引用、实际执行轨迹、覆盖与成本。

`evidence_accessible` 是形式检查；`evidence_supports_claim` 必须读取实际帧/片段、轨迹、测量、OCR 或 ASR 内容。只有指针、同模型同上下文再次回答或文本自洽不能替代内容支持。

### 5.2 九类结果

报告必须分别给出以下九类，另用布尔 flag 保留交叉情况。主分类由版本化 scorer 按固定优先级互斥归并，分母始终为全部已启动 attempts。

| 类别 | 口径 |
|---|---|
| `complete_correct` | 满足全部 strict-success 条件 |
| `partial_correct` | 只有部分必需答案/子目标正确或完成，未达到严格成功 |
| `appropriate_abstain` | gold 判定不可解或前提不成立，系统给出正确原因、范围与缺口；工具故障不属于此类 |
| `false_abstain` | 可解任务上的拒答/错误保留，不计严格成功 |
| `incorrect_answer` | 非 false-confidence 主分类的错误答案 |
| `false_confidence` | 非 abstain 的 answered/confirmed 答案错误、证据不支持或覆盖越界 |
| `evidence_valid_reasoning_invalid` | 证据本身可访问且有效，但推理越界或结论错误 |
| `answer_correct_evidence_invalid` | 答案碰巧正确，但引用不可访问、证据不支持或路径非法；不是严格成功 |
| `failed` | 异常、超时、非法输出、路由错误、取消、缺失必需产物等运行失败 |

严格任务成功定义为：

```text
strict_success =
    semantic_correct
  ∧ evidence_accessible
  ∧ evidence_supports_claim
  ∧ trace_valid
  ∧ required_subgoals_closed
  ∧ delivery_complete
```

`abstain` 必须来自结构化 `final_decision`，不能用“无法确定”等词面猜测。已知不存在且覆盖充分的正确否定可以是成功答案，不必然属于 abstain。

对多段任务，`semantic_correct` 还要求：在主阈值 `IoU=0.5` 下，所有 required gold 段获得一对一匹配，类别、必需参与者、生命周期、outcome 分面和 adjudicated 边界容差均正确，且没有额外 forbidden/unsupported 段。gold outcome 为 unknown 时不得被强制改成 succeeded/failed；只匹配部分段或只让段数碰巧相同只能是 partial_correct。主报之外可用 `IoU={0.1,0.3,0.5,0.7}` 做诊断，不得事后选最有利阈值。

### 5.3 分母与 BLOCKED

- 预检通过后，所有已启动案例都保留在总分母；异常、超时、非法输出、路由错误、取消和缺失产物均为非成功。
- 整体运行前的 `no_model/no_media/invalid_manifest` 标为 **BLOCKED**，不是 0 分，不发布质量指标。
- 运行中途单题模型/工具失败是该题 `failed`，不得改写成“未检出”或从分母删除。
- 缺失预测使报告 `INCOMPLETE`，不得只对成功返回行求平均。
- 未定义比率输出 `null`，不能输出 0；未知 token、成本、覆盖同理标 `unknown`。

## 6. n=5、pass@1/pass@3/pass^3 与区间

冻结验收每题每臂运行 **5 次**。对题目 `i`，令 `n=5`，`c` 为 5 次中的 strict-success 数：

```text
pass@k(i) = 1 - C(n-c, k) / C(n, k)    # k 次至少一次成功
pass^k(i) = C(c, k) / C(n, k)          # k 次全部成功
```

随后按题目宏平均，不得把所有 attempts 直接混成一个大池：

- 主报 **pass@1、pass@3、pass^3**；`pass@1 = c/n`。
- **pass^5** 只作诊断。
- `pass@k` 不得单独作为发布门；它衡量“能挑到一次成功”，不代表部署稳定性。
- 同题改写、模型/参数变化必须另版本运行；不得从 5 次中事后挑选配置。

SC-008 的配对提升和 SC-003 的正式报告使用 **按 `source_group_id` 聚类的配对 bootstrap 95% 区间**：以 source group 为重采样单位，连同该源全部题目、attempts 和对照臂一起重采样。v2 冻结参数为 `seed=20261116`、`numpy PCG64`、`10000` 次重采样、`percentile` 区间（2.5/97.5 百分位）；配对键为 `case_id/attempt_index/arm_id/comparison_group_id`。预算策略 `043-eval-budget@1` 要求所有受控臂使用同模型快照与同案上限，不允许臂专属扩张；每案上限及 hash 在数据冻结时登记。认证只在 `test_general_30@2` 上计算三类宏平均严格任务成功率，即三类各自严格成功率取不加权平均，并同时报告每类 `n=10`；dev 与 `general_60` 均不得进入该认证分母。由于认证仅 `n=30`，所有质量结论首版均为小样本 provisional；区间跨 0 时，SC-008 只能标 `provisional`，不得标 `certified`。

### 6.1 多段、校准与输入成本指标

- **label macro-F1**：按 source+label 做最大总 IoU 的一对一匹配，主阈值 0.5；逐 label `F1=2TP/(2TP+FP+FN)` 后不加权宏平均。taxonomy 与 label universe 预注册，越界预测不得丢弃。
- **segment IoU**：同时报告 matched-only mean 与 coverage-adjusted `Σ matched IoU / max(|G|,|P|)`；未匹配按 0，防止少报段获益。两者皆空才为 null。
- **boundary MAE/p95**：只对主阈值匹配对计算，起止分报并 pooled；p95 固定 NumPy linear。必须与 match recall/F1 同屏，另报的 uncertainty-adjusted error 不替代 raw error。
- **活动/结果分面 P/R**：activity、completion、outcome_observed、outcome_status 分开；unknown/not_applicable 不当负类。
- **unsupported claims**：按 action/outcome/negative/actor 分面统计 unsupported body-eligible claims / all body-eligible claims；零分母为 null，契约反例进入正文数为 0。
- **selective risk**：报告 risk@{100%,80%,50%} 与 AURC；缺失 selection score 置最低，失败在 100% coverage 不得消失。选择阈值只能由 dev 冻结。
- **实际输入与成本**：解码数、模型输入数、语义成功数、PTS/max gap、视频字节、分辨率、调用/token/CPU/decode/wall/storage、content verification 增量和每 strict success 成本分别报告；成功数为 0 时 cost/success=null。

这些连续指标在 v2 为**正式必报但暂不新造通过率阈值**。后续若升级为质量门，只能先看 dev 提出候选，再在新 test 运行前以新 threshold 版本独立冻结。

**最强基线选择算法**：点估计在原 held-out test 上取预注册有效基线 max；每个 bootstrap replicate 都重新计算所有有效臂并在该 replicate 内重新选 max（selection-aware）。报告原始及各 replicate 的基线 ID 和选择频率；缺任一必需臂的 replicate 无效，不得事后固定有利基线或删除对照。

## 7. 门槛摘要

`thresholds-v2.json` 是当前唯一机器可读登记处。关键边界如下：

- **hard**：原 v1 24 个 mutation 保持，v2 增加 M25–M32，当前退出为 **32/32**；80 例及切分、54 例双标、五类反例配额、七条注册基线与协议有效集合、fresh/longitudinal provenance、n=5、分母守恒、真实源帧/PTS/边界/动作结果契约、密帧输入清单、真实长视频/多源/音频的诚实门。
- **provisional**：仅在 held-out `test_general_30@2`（n=30、三类各 10）上，三类宏平均严格任务成功率相对预注册 fresh 有效 ID 集合中的最强简单基线提高 **≥10 个百分点**、错误确认率 **≤5%**；`no_memory` 和 Provider 对照不进入受控 max。另有 20 个同题/追问案例可复用命中率 **≥90%**、第三轮重复媒体计算下降 **≥50%** 且严格成功率下降 **≤2 个百分点**。
- `general_60` 仅用于 `secondary/non_certification` 辅助诊断，dev 结果不得混入认证分母；pass@k、引用指针存在率、覆盖窗口秒数、工具调用次数、fixture 通过率均不能单独充当质量门。多段 F1/IoU/边界/风险为必报项，但 v2 不事后新造通过率。

provisional 不等于可选，也不等于已达标。它表示首值须在看测试结果前冻结，后续只能经独立评审提高或细化，不得因实测不佳而下调。

## 8. 成本试算与报告

设任务数为 `N`，运行臂数为 `A`，每题每臂重复数为 `R`：

```text
attempts(N, A, R) = N × A × R
```

fresh 正式比较使用七条有效臂；longitudinal 的 `no_memory` 单独增加一条。为便于预算，v2 同时登记两种口径：

| 范围 | fresh 有效运行量 | 加 no_memory 后的注册上限 |
|---|---:|---:|
| 12 dev × 3 次 | 12×3×7 = **252** | 12×3×8 = **288**（longitudinal +36） |
| test_general_30 × 5 | 30×5×7 = **1050** | 30×5×8 = **1200**（longitudinal +150） |
| full held-out test 40 × 5 | 40×5×7 = **1400** | 40×5×8 = **1600**（longitudinal +200） |
| 全量 80 × 5 | 80×5×7 = **2800** | 80×5×8 = **3200**（longitudinal +400） |
| general_60 × 5 | 60×5×7 = **2100** | 60×5×8 = **2400**（longitudinal +300） |
| test adversarial 10 × 5 | 10×5×7 = **350** | 10×5×8 = **400**（longitudinal +50） |

统一臂单独跑 80 例仍为 400 attempts。上述数字只是运行量，不是已发生成本或独立样本数；注册上限不得被误写成“no_memory 也是 fresh 有效臂”。每个真实 Provider 另按 `N×5×1` 估算，不计入表内或受控 max。

早期预演只用于错误分析和成本估算，不产生认证结论。正式全量外推前，另选代表分片按 **n=5** 复核每臂每题型的输入/输出 token、模型调用、CPU 秒、媒体解码秒、墙钟和存储中位数，再按各组 attempts 外推：

```text
tokens_est(x)       = Σ attempts[g,a] × tokens_p50[g,a,x]       # x=input/output，分开估计
wall_serial_est_s   = Σ attempts[g,a] × wall_p50[g,a]
decode_est_s        = Σ attempts[g,a] × decode_p50[g,a]
cpu_est_s           = Σ attempts[g,a] × cpu_p50[g,a]
storage_est_bytes   = Σ attempts[g,a] × storage_p50[g,a] + shared_build_bytes
money_est           = Σ attempts[g,a] × (
                        input_tokens_p50[g,a]  × price_input[g,a]
                      + output_tokens_p50[g,a] × price_output[g,a]
                      + other_priced_calls_p50[g,a] × price_other[g,a]
                      )
```

价格、token 或用量未知时对应估计为 `unknown`，不得写 0。串行墙钟外推只用于预算，不等同于总耗时 p95；并发、缓存、预处理和重试必须单列。跑完后以相同字段回填 `estimated/actual/error`，不得事后补写开跑前估计。

正式报告至少包含：冻结数据与配置 hash、逐例答案×证据交叉表、九类结果、abstain/FCR、pass@1/pass@3/pass^3、pass^5 诊断、协议有效基线配对差、source_group 聚类区间、多段 F1/IoU/边界/分面/风险、逐调用实际输入帧、调用/token/CPU/解码/墙钟/存储/失败成本以及全部 BLOCKED 和未测项。

## 9. 当前状态

- 预测成绩：**未产生**。
- B0 实测：**未执行**。
- 独立 80 GT：**本文件只定义协议，不宣称已完成采集或标注**。
- 真实模型、长视频、多源和音频：**未测**。
- 任何 `certified`、准确率、提速、记忆收益或通用能力声明：**不允许**。
