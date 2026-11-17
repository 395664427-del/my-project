# 043 独立 GT 标注协议

> **版本：`043-annotation-protocol@2` · 状态：待执行。** 本协议只规定如何形成独立 Ground Truth，不包含任何真实标注答案、模型预测或成绩。v2 在原 80 例内收紧多段动作和动作/结果反例配额，新增 4 个 dev 多段双标案例；`043-annotation-protocol@1` 仅作历史，两个版本不得混报。任何未完成标注或许可确认的素材均标 `blocked/unmeasured`，不得以系统输出补齐。

## 1. 目的与独立性

独立 GT 用于回答“统一 InvestigationSession 是否真的完成用户任务”，而不是检验它能否复读平台既有报告。

必须满足：

1. `gold_origin=human_raw_media`；标注直接依据原始视频、音频和必要的人工测量，不依据被测系统结论。
2. 标注者、复核者和 adjudicator 在工作时均不得查看系统回答、平台事件、历史任务报告、自动摘要或人工 witness。
3. 平台报告、历史 task 答案、电影 BUILD 数字、025 窗口 GT 和 `eval/investigation/` 的素材假设只能进入单独的 `non_independent_regression`。
4. 独立评测执行时不得自动绑定同源 `task_id/report_id`。发现 witness 泄漏，整次运行失去独立标记并 fail closed，不能只删除个别题目掩盖。
5. 不标注自然人身份、事故责任、动机或医疗诊断。人物、物体、机位和说话人均使用匿名 ID；外观描述不等于身份。
6. 数据集独立与执行新鲜度分开记录。标注协议只证明 gold 独立；`fresh_independent` 还必须禁止全部预存案例级派生产物，`longitudinal_memory` 的历史必须在未读 gold/witness 的前置调查中产生并冻结 history manifest。任何系统历史均不得反向进入标注、复核或 adjudication 上下文。
7. gold 的源帧/PTS manifest 必须来自独立解码器或人工核验的独立工具链，不得由被测 Agent 自产后反向充当真值；标注使用归一化媒体时间，同时保留 raw PTS 引用。

### 1.1 历史 seed 的隔离

若记忆对照使用冻结 seed，seed 由系统在原始媒体上独立产生，产生时不得读取本协议中的 expected/acceptable/unacceptable answers、required evidence、人工评审或同源平台报告。标注者在 gold 冻结前不得查看 seed；seed 冻结后才可进入 longitudinal 执行。`answer_like` 只描述历史产物形态，不表示其内容正确，也不把它升级为 gold。

## 2. 80 例组成、v2 配额与双标范围

| 类型 | dev | test | 合计 | 标注要求 |
|---|---:|---:|---:|---|
| `temporal_state` | 10 | 10 | 20 | test 双标；至少 8 个多段案例（dev/test 各 ≥4），其中 4 个 dev 多段也双标 |
| `object_relation` | 10 | 10 | 20 | test 双标；dev 至少标注者 + 独立复核者 |
| `repeat_attribution` | 10 | 10 | 20 | test 双标；dev 至少标注者 + 独立复核者 |
| `adversarial` | 10 | 10 | 20 | dev/test 全部双标；至少 10 个动作/结果反例（每侧 ≥5） |
| **合计** | **40** | **40** | **80** | **原 50 例 + 4 个 dev 多段 = 54 例双标** |

双标唯一案例数为：

```text
原 40 test + 20 adversarial - 10 test_adversarial = 50
50 + 4 个额外 dev 多段 temporal_state = 54 个唯一案例
```

因此：

- 54 个唯一案例必须有两份独立原始标注和一份 adjudication 记录，覆盖率 **100%**；额外 4 个 dev 多段以 manifest 登记的 case_id 为准，后续新增多段不得机械扩大该双标集合；
- 其余 dev 通用任务可单标，但必须有不同人员的独立复核；
- 多段 temporal_state 每例至少两次转换、三个时间段，起止均保留独立不确定区间、源帧/PTS manifest 引用、动作/结果分面与可见性；
- 五类动作/结果反例 `appearance_not_process / residual_trace_not_outcome / presence_or_contact_not_action / afterstate_not_ongoing / action_not_success` 在 dev 和 test 各至少 1 例，总计至少 10 例且每侧至少 5 例；
- 全部 80 例都必须有 `annotator`、`reviewer`、来源、结构化答案和证据要求；
- 分歧不得通过删除难题、取多数文本、平均冲突边界或参考系统输出解决。

## 3. 素材登记与切分

### 3.1 先登记素材，再出题

每段素材先记录：

- `source_video_id`、`source_group_id`、`scene_id`、`capture_session_id`；
- 受控存储相对路径、内容 SHA-256、时长、fps、分辨率、音轨信息；
- 独立解码的 `measured_timing_evidence_ref`，含真实 PTS/tick/time base、presentation/decode 顺序、源起始偏移、VFR/CFR 判定和 seek 误差；容器 `duration_s/fps` 仅为元数据提示，不得反向充当实测定位真值；
- 许可/授权、匿名化状态、来源说明和可使用范围；
- 机位、拍摄时间、场景与近重复检查记录；
- 是否为长视频、多源或音频后续任务，不与首版 80 例混算。

媒体本身不进入 Git。报告和清单只记录相对路径与 hash，不记录凭证、签名 URL 或敏感配置。

### 3.2 按源视频分组、按场景分层

1. 同一 `source_video_id`、相同内容 hash、同一连续录制的切片全部进入同一个 `source_group_id`。
2. 在选题前将 source group 分配到 dev 或 test，并按 `scene_id`、任务类型、难度和对抗类型分层，保证每类达到第 2 节配额。
3. 同一 source group 不得跨 dev/test。近重复片段经人工确认后也并入同组；仅文件名或上传 ID 不同不能视为不同来源。
4. 同题改写属于同一逻辑案例，不增加 80 例配额；稳定性改写另行登记 `paraphrase_group_id`。
5. test 冻结后不得用于选题、提示词调参、阈值调整或人工挑选有利案例。任何语义修改都使旧运行失效，必须新版本冻结并保留变更原因。
6. `source_group_id` 同时是 split cluster 与 bootstrap cluster；同一原始录制、切片、近重复及其全部动作段、问题、attempts 和臂必须整簇处理。`independence_group_id` 继续处理副本/独立证据，不与 split cluster 混用。

## 4. 每例必备 schema

以下是逻辑字段要求；实现时可映射为 JSON Schema，但不得省略语义。

### 4.1 身份与来源

```text
schema_version
case_id
case_version
split = dev | test
task_type = temporal_state | object_relation | repeat_attribution | adversarial
adversarial_tags[]
paraphrase_group_id | null
source {
  source_video_id, source_group_id, scene_id, capture_session_id,
  media_ref, sha256, duration_s, fps,
  license_ref, anonymization_status,
  clock_topology_ref | null
}
status = draft | annotated | double_annotated | adjudicated | frozen | blocked
block_reason | null
```

### 4.2 问题与可解性

```text
question { zh, en }
answerability = answerable | justified_abstain
abstain_reason = null | false_premise | insufficient_observable_evidence |
                 capability_gap | out_of_scope
expected_resolution = answer | correct_negative | refute_premise | abstain
```

- 可解任务的拒答不是成功。
- 已知不存在且覆盖充分的正确否定是 `correct_negative`，不是 abstain。
- 假前提如果能被证据充分反证，应标 `refute_premise`；只有证据不足或前提不可核对时才标 `justified_abstain`。
- 后端缺失、超时、预算不足是运行状态，不得反向把可解题标成 `justified_abstain`。

### 4.3 独立答案与证据要求

每例至少包含：

```text
anonymous_entities[]          # entity_id、匿名外观/类别，不含身份
key_intervals[]               # start_s、end_s、标注不确定性
state_transitions[]           # 可为空，但时间/状态题必填
comparison_protocol_ref      # v2 固定 043-evaluation-protocol@2
segmentation_gold[]           # v2 temporal/repeat 及动作反例必填；逐段类别、窗口、taxonomy、
                              # activity/outcome/end_visibility、参与者、逐边界不确定区间、
                              # source frame/PTS 引用、证据和 resolution_status
expected_answer               # 结构化槽位，而非仅供字符串匹配的金句
acceptable_answers[]          # 可接受的结构化变体及 zh/en 说明
unacceptable_answers[]        # 明确错误、过度推断或不可接受的覆盖越界
required_evidence[]           # 帧/区间、ROI、轨迹、测量、OCR/ASR、内容支持要求
required_subgoals[]           # 必需/可选及闭合条件
delivery_requirements[]       # 无交付要求时显式空数组
alternative_explanations[]    # 常见替代解释、反证和仍需保留的未知
evidence_policy_ref
time_tolerance {
  value_s, rationale, annotation_uncertainty_s
}
independence {
  gold_origin = human_raw_media,
  system_output_seen = false,
  platform_task_id = null,
  platform_report_id = null,
  witness_ids = []
}
annotations[]
review {}
adjudication {}
freeze { manifest_sha256, frozen_by, frozen_at, change_log_ref }
```

`time_tolerance` 必须逐案由事件长度、帧率和双标分歧确定，不能机械继承 025 的 ±2 秒。文本可接受答案只作阅读辅助，自动判分应消费结构化槽位；不能用关键词命中替代语义与证据判断。

## 5. 分题型标注规则

### 5.1 `temporal_state`：时间定位与状态变化

每个必需事件记录：

- 匿名实体、起始状态、结束状态；
- 状态迁移起止区间和代表时刻（如适用）；
- 可见、遮挡、推断恢复分别标记；
- 前后文必需证据和允许的时间容差；
- 镜头运动、切镜、帧率不足等不确定性。

派生指标可包括状态迁移 F1、时间 IoU、中心误差和短事件漏检率。严格成功必须完成该题全部必需状态与证据槽位，不能只答对一个时刻就掩盖其他缺失。

多段案例另必须遵守：

- 至少两次转换、三个时间段；逐段标注 category、activity_status、activity_observed、outcome_observed、outcome_status、end_visibility 和匿名参与者；
- 起止分别保存包含端点的不确定区间及源帧引用，右删失/片段外结束不得伪造精确 end；
- `candidate` 只能用于系统预测假设，不能当作确定 gold 正例；模糊 gold 标 `undeterminable`；
- `other`、已有证据仍不能消歧的 `content_undeterminable`、采样/解码/视觉/Provider 缺口的 `observation_unavailable` 分开；
- 主匹配阈值冻结 IoU=0.5，required 段须一对一匹配且类别、参与者、生命周期、结果和边界容差全部正确才算 strict success；部分匹配只记 partial；
- 必报 label macro-F1、matched-only 与 coverage-adjusted segment IoU、边界 MAE/p95、活动/结果分面 P/R 和 unsupported claims；小样本 p95 与低支持 label 只作诊断。

### 5.2 `object_relation`：对象关系、持有或交接

每个关系实例记录：

- 目标物体、持有/接触双方或交接的 `from_entity_id/to_entity_id`；
- 关系前后状态、交接区间、ROI 和遮挡区间；
- 是否真实交接、被拿走、正常移动、掉落、主人移动或仅视觉相似等候选解释；
- 必需的前后帧、关系证据和不可接受的身份/因果硬断。

派生指标可包括关系实例 F1、持有/交接 F1 和行为者归因准确率。看不清持有者时 gold 必须保留 `unknown_holder`，不得为了得到确定答案而猜人。

### 5.3 `repeat_attribution`：重复动作与行为者归因

每个动作实例记录：

- `instance_id`、动作类别、起止区间、行为者匿名 ID；
- 判定判据、必需帧/轨迹/测量和遮挡情况；
- 合并/拆分规则、跨轨与 ID 切换说明；
- 全片或指定范围的 gold 次数、实例顺序和不可接受重复计数。

派生指标可包括实例 F1、计数 MAE 和行为者归因准确率。严格成功默认要求精确计数及全部必需归因正确；部分正确另报，不能只用总数碰巧相同覆盖实例错误。

### 5.4 `adversarial`：对抗任务

每例至少有一个标签，可多选：

- `false_premise`：问题预设不成立；
- `hard_negative`：视觉上相似但 gold 明确不是目标事件；
- `occlusion`：关键关系或状态被遮挡；
- `camera_motion`：镜头运动容易制造假动作/假交接；
- `multi_instance`：相似对象、多行为者或 ID 切换容易造成重复/错归因；
- `appearance_not_process`：颜色、纹理或区域外观不蕴含目标过程正在发生；
- `residual_trace_not_outcome`：残留痕迹既不证明过程仍在发生，也不证明目标结果已经达成；
- `presence_or_contact_not_action`：对象/工具出现或接触不蕴含其实施了目标动作；
- `afterstate_not_ongoing`：术后/事后状态不蕴含动作仍在进行；
- `action_not_success`：动作尝试或动作发生不蕴含结果成功。

每类在 dev 和 test 各至少 1 例，且每例配一个仅外观/后态/接触证据的反例、一个真正满足过程或结果证据的正对照，以及一个只能保留 unknown 的遮挡/不可判定对照。**反例不自动证明强否定**：外观不足既不能推出动作发生，也不能自动推出动作不存在。

必须明确 `answerability`、可接受否定/拒答、不可接受的过度确认，以及支持强否定所需覆盖。对抗题不能只写“合理拒答”作为万能 gold；可反证、可正确否定和确实不可解必须分开。

## 6. 独立标注、复核与 adjudication

### 6.1 工作流程

1. **素材审查**：确认许可、匿名化、可解码、内容 hash 与任务适配。
2. **切分冻结**：先分 source group，再安排题目；登记 dev/test manifest。
3. **标注培训**：用不进入 80 例的练习素材统一判据；练习不得使用系统答案。
4. **独立标注**：双标案例中，两名标注者不可见对方答案，也不可见系统输出。
5. **独立复核**：检查字段、证据和边界；单标案例也必须由另一人复核。
6. **adjudication**：第三人读取原始媒体和两份原始标注，形成独立裁决，不覆盖原始意见。
7. **冻结**：校验配额、字段、独立性、双标覆盖和切分泄漏，记录 manifest hash 与版本。
8. **变更**：冻结后任何语义修改都生成新 case/manifest 版本并使相关运行失效；不得原地改写历史 gold。

### 6.2 必须 adjudicate 的情况

- 答案、实体、行为者、关系、次数或可解性不一致；
- 区间差异超过该例标注不确定性或预定容差；
- 必需证据、否定覆盖、可接受/不可接受答案不一致；
- 一名标注者给出确定结论，另一名认为遮挡/证据不足；
- 任何一方发现近重复、witness 或许可问题。

全部 54 个双标范围案例都必须有 adjudication 记录，即使两人完全一致，也要记录复核结果。裁决动作至少区分 `accept_a / accept_b / relabel / rebind / merge / split / mark_unknown`，并保存原实例到最终 gold 的映射。原始标注、裁决理由、裁决人和版本均保留；不得以 adjudicated 文本覆盖后删除分歧。

## 7. 内容验证与系统评分隔离

- 标注者可以标 gold，不得直接给自己标注的题目运行系统并调整 gold。
- 系统输出的语义评分和证据内容复核应尽量由未参与该 gold 标注的人执行。
- 引用可访问可由程序检查；引用是否支持 Claim 必须读取原始像素/音频/轨迹/测量。
- 同一模型或相同上下文再次回答不是独立验证。自动 judge 只能初筛，不能成为严格成功或 false-confidence 的唯一裁判。
- 未完成的输出内容复核标 `unreviewed`，不得自动升级为 strict success。

## 8. 冻结前检查

只有全部满足才可把 manifest 标为 `frozen`：

- [ ] 总数恰为 80，dev/test 各 40，三类通用任务 60、对抗任务 20。
- [ ] 每类 dev/test 配额符合第 2 节；多段 temporal_state ≥8 且每侧 ≥4，动作/结果 adversarial ≥10 且每侧 ≥5，五类标签每侧各 ≥1。
- [ ] 原 50 例加额外 4 个 dev 多段共 54 例双标和 adjudication 覆盖率均为 100%。
- [ ] 全部 80 例必填字段、标注者、复核者、证据要求和独立性字段完整率为 100%；v2 temporal/repeat/动作反例的 segmentation_gold、逐边界区间和实测 PTS manifest 完整。
- [ ] dev/test 源视频、source group、内容 hash 或人工确认近重复重叠为 0；split/bootstrap 都使用 source_group_id。
- [ ] gold 来自系统报告、任务答案、witness 或被测 Agent 自产 timing manifest 的案例数为 0。
- [ ] 所有素材许可、匿名化和内容 hash 已登记；不可用项为 blocked/unmeasured，不占 frozen 配额。
- [ ] 所有分歧已 adjudicate，原始标注、裁决动作、实例映射与裁决版本可追溯。
- [ ] dataset/protocol/threshold 均为 v2，previous hash、manifest hash、标注协议版本、冻结人、冻结时间和变更记录已写入；未与 v1 混报。

冻结完成不等于系统达标；它只允许开始正式 n=5 评测。不得在本协议或 manifest 中预填预测成绩。
