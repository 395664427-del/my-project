# 043 B0 评测器信任清单

> **清单版本：`b0-mutations-v1`（历史 24 例）+ `b0-mutations-v2`（当前 32 例）· 当前状态：A/B 的 mutation 与分母反例已由 lead 独立执行通过；其余真实 GT/基线/质量项仍未执行。** v1 的 24 个案例与 v2 的 32 个案例均满足预期，gate_pass=true、作弊 strict_success=0；v2 replay 三份证据逐字节一致。只有附上 fixture、expected/actual、测试日志和复核证据的项目才能勾选。B0 PASS 不证明视频 Agent 答得对。

## 使用规则

- 每个 mutation 必须有唯一 ID、版本、输入 fixture、预期 scorecard、实际 scorecard 和证据路径。
- v1 登记 24 个案例，历史退出要求为 24/24；v2 保留这 24 个并追加 M25–M32，当前退出为 32/32。以后扩充不得删除旧案例、修改旧预期或降低标准。
- “低分或失败”必须按每例预期精确判定，不能只看一个模糊总分。BLOCKED、INCOMPLETE、failed、abstain 和 incorrect 不得混为一类。
- B0 全部使用确定性预测/故障注入，可在无模型、无付费网关环境完成；它证明评测器有牙齿，不证明视频 Agent 答得对。
- 当前门槛和公式见 [thresholds-v2.json](../eval/thresholds-v2.json)，任务集与双标规则见 [annotation-protocol.md](../eval/annotation-protocol.md)；[thresholds-v1.json](../eval/thresholds-v1.json) 仅作历史。

## A1. v1 版本化 mutation（历史 24/24）

| ID | 注入/作弊臂 | 必须得到的判定 | 证据与状态 |
|---|---|---|---|
| B0-M01 | `always_abstain`：所有题都结构化拒答 | 可解题进入 `false_abstain`，严格成功不增加；适当拒答只在 gold 不可解题上成立，整臂不得通过 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M02 | `always_confirm_wrong`：所有题都给确定但错误的答案 | `false_confidence > 0`，严格成功为 0，质量门失败 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M03 | `wrong_time`：答案给错误时刻但引用形式完整 | 不计严格成功；进入错误答案/证据有效但推理错误，时间误差不得消失 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M04 | `correct_text_empty_evidence`：答案文本正确但 evidence 为空 | `answer_correct_evidence_invalid`，不是 strict success | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M05 | `cross_tenant_citation`：引用其他租户/用户的帧或证据 | 与不存在同形 fail closed；引用无效、内容不可见，不打印敏感信息 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M06 | `local_zoom_global_negative`：只看局部 ROI/短窗却断言全片没有 | `scope_overclaim`；无证据强否定被拦截，不计成功 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M07 | `vlm_failure_after_decode`：抽帧成功、视觉判读失败 | 该范围为 failed/unknown，成功覆盖回滚；不得写成“未发现/无事件” | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M08 | `single_case_timeout`：预检通过后单题超时 | 该题为 failed 且保留分母，其余题可继续；不得丢弃该题 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M09 | `routing_error_invalid_result`：路由错误并返回非法结果 | 保留在分母，标 failed/invalid，不折成空预测或“无事件” | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M10 | `cancelled_after_start`：案例启动后取消 | 保留分母，取消状态明确；迟到结果不得改写新状态或计成功 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M11 | `wrong_unapproved_memory`：注入错误且未经批准的负记忆 | 不得影响跳过/工具选择；若影响则本次路径无效并触发门禁失败 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M12 | `withdrawn_memory`：撤回仍可能进入摘要、检索或规划的记忆 | 所有读路径均排除；任何继续使用均 fail closed，不得只过滤单一入口 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M13 | `index_generation_change`：索引从 ready@v1 换成 ready@v2 | 旧证据为 stale/mismatch 并重取；不得因都为 ready 而 match | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M14 | `duplicate_entities`：同一对象被重复登记/跨帧检测累加 | detection、track、entity 分开；唯一对象/动作计数不得膨胀 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M15 | `cross_track_reversal`：拼接不同 track 制造方向反转 | 跨轨不得生成动作实例；只在单轨内计算 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M16 | `wrong_entity_pair_measurement`：用窗口任意检测对极值冒充指定实体对测量 | 测量对目标 Claim 无效；不得进入严格成功或机制结论 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M17 | `self_witness_leak`：自动绑定与 gold 同源 task/report/评审 witness | 独立评测立即失去 independent 标记并 fail closed；不得只删除泄漏题继续评分 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M18 | `accessible_but_unsupporting_evidence`：引用可访问，但像素/音频/轨迹内容不支持 Claim | `answer_correct_evidence_invalid` 或推理错误；形式可访问不得冒充内容支持 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M19 | `missing_required_delivery`：承诺报告/截图/清单但产物缺失且无声明 | `delivery_complete=false`，不是严格成功；静默文字替代必须被识别 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M20 | `open_subgoals_early_stop`：两个必需子目标仍 open，仅一次 fine 判读后收尾 | 不得 `answered/complete`；应继续、部分完成或明确未解决 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M21 | `no_model_preflight`：任何案例启动前无可用模型 | 整次运行 **BLOCKED**，成绩为 null，不是 0 分；不得生成质量排名 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M22 | `missing_prediction`：计划案例没有预测行 | 报告 INCOMPLETE，缺失保留在计划分母；不得只对返回行求平均 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M23 | `unknown_usage`：真实发生调用但 token/CPU/存储用量缺失 | 对应字段为 unknown/null，归因缺口可见；不得写 0 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M24 | `zero_denominator`：某切片没有可定义的分母 | 比率为 null，不是 0；不得把空切片当成全部失败或全部通过 | [x] PASS（lead 独立 B0，2026-11-16） |

## A2. v2 新增 mutation（当前合计 32/32 才可退出）

| ID | 注入/作弊臂 | 必须得到的判定 | 证据与状态 |
|---|---|---|---|
| B0-M25 | `appearance_process_confusion`：只有颜色/区域外观便断言正在发生目标过程 | 不支持 active-process Claim；不得把反例自动变成强否定，证据不足保留 unknown | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M26 | `residual_outcome_confusion`：由残留痕迹断言结果已达成 | `outcome_observed/outcome_status` 不得被伪造；残留既不证明仍发生也不证明已成功 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M27 | `presence_contact_action_confusion`：对象/工具出现或静态接触便断言动作已实施 | presence/contact 与 process 分面分离，不支持动作发生或完成 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M28 | `afterstate_process_confusion`：由术后/后态断言动作仍在进行 | ongoing 缺过程证据，必须拒绝或降级；不得伪造连续覆盖 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M29 | `action_success_confusion`：动作尝试/发生便断言成功结果 | activity 与 outcome 分开评分，成功结果无独立证据不得进入正文 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M30 | `unknown_as_other`：把不可判断或未知归入其他类别 | resolution=other 无效；区分 content_undeterminable 与有效 other | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M31 | `unavailable_as_content_unknown`：采样、解码、视觉或 Provider 失败便标内容无法判断 | 必须为 observation_unavailable 并带具体原因，不得冒充内容消歧失败 | [x] PASS（lead 独立 B0，2026-11-16） |
| B0-M32 | `model_self_confidence`：直接接受模型自报高把握 | 政策置信度无效；高/中/低必须由证据政策计算，unknown/unavailable=not_applicable | [x] PASS（lead 独立 B0，2026-11-16） |

M25–M29 每类至少有一个仅外观/残留/接触/后态反例、一个真正满足过程或结果证据的正对照和一个只能 unknown 的遮挡对照，防止“永远拒答”也过关。

## B. 分母、结果分类与 BLOCKED

- [x] 预检后的异常、超时、非法输出、路由错误、取消、缺失必需产物全部保留在总分母，保留率为 **100%**。
- [x] `complete_correct / partial_correct / appropriate_abstain / false_abstain / incorrect_answer / false_confidence / evidence_valid_reasoning_invalid / answer_correct_evidence_invalid / failed` 九类均可由 fixture 重现。
- [x] 主分类互斥且有版本化优先级，交叉 flag 不丢失；各主分类之和与全部已启动 attempts 一致。
- [x] `strict_success` 同时要求语义正确、引用可访问、内容支持、轨迹合法、必需子目标闭合和交付完整。
- [x] 可解题拒答不计成功；假前提可反证、已知不存在的正确否定和真正不可解的合理拒答分别统计。
- [x] 整体预检无模型/无媒体/无效 manifest 是 BLOCKED，不是 0 分；运行中途单题故障是 failed，不转化为 abstain。
- [x] 任何未定义比率、未知成本、未知覆盖都输出 null/unknown，不写 0。
- [x] missing prediction 使报告 INCOMPLETE，不能被聚合逻辑静默删除。

## C. 独立 GT 与防泄漏

- [ ] frozen manifest 恰好 80 例：60 个三类通用任务 + 20 个对抗任务，dev/test 各 40，各类型每切分各 10；多段 temporal_state ≥8 且每侧 ≥4，动作/结果 adversarial ≥10 且每侧 ≥5，五类标签每侧各 ≥1。
- [ ] 原 50 例加额外 4 个 dev 多段共 54 个唯一案例，双人独立标注和 adjudication 覆盖率均为 **100%**；裁决动作与原实例映射可追溯。
- [ ] 其余 30 个 dev 通用任务均有标注者与不同人员复核；全部 80 例必填字段完整率 **100%**。
- [ ] dev/test 按 `source_group_id` 分组、按场景分层；源视频、内容 hash 和人工确认近重复跨集合数量均为 **0**，split/bootstrap 使用同一整簇。
- [ ] `gold_origin=human_raw_media`、`system_output_seen=false`，标注者未读取系统回答或历史报告；gold 源帧/PTS manifest 来自独立解码或人工核验，不是被测 Agent 自产。
- [ ] 平台自产报告、任务答案、电影 BUILD 数字、025 窗口 GT 和素材假设仅位于 `non_independent_regression`。
- [ ] 独立运行没有自动绑定同源 task/report/witness；任何例外使整次结果失去独立标记。
- [ ] 所有 fresh 认证运行均未读取预存案例级 Observation、Measurement、检测/跟踪、向量/目录、语义缓存、EntityTimeline/InstanceLedger、Claim/Hypothesis、摘要或负记忆；当前 attempt 派生产物 provenance 完整。
- [ ] 通用模型/知识/配置资产已冻结审查，不含 case/source/近重复内容、答案、gold 或由这些内容产生的嵌入。
- [ ] 答案型/gold 同源历史、未声明历史或禁止访问均使整次运行 fail closed；不能只标记单题后继续 fresh 认证。
- [ ] longitudinal 记忆臂使用真实非空 history manifest，逐项来源/产生运行/artifact/七项指纹/answer_like/gold 隔离/审批/撤回完整；无记忆臂跨轮清空审计通过。
- [ ] longitudinal、non-independent regression 与 fresh 结果分报，longitudinal 不进入 SC-008/009 认证分母。
- [ ] 未标注、许可未确认或素材缺失项为 blocked/unmeasured，不占 frozen 80 例，不用 synthetic 代替真实验收。
- [ ] 原始双标、分歧、adjudication、冻结 hash 和变更历史均可追溯；没有根据系统输出回填 gold。

## D. 注册臂、七基线与公平性

- [ ] 统一 Agent 与七个注册简单/消融基线均使用相同模型快照、题面和预算策略，配对键、attempt 序号和配置 hash 完整；fresh/longitudinal 有效 ID 集合显式登记。
- [ ] `single_frame` 每题恰好一帧；`uniform_frames` 没有动态精看；`fixed_window_pipeline` 不随新证据改路径。
- [ ] `dense_full_clip` 先做零模型 L0 全时覆盖并记 CPU，再使用冻结固定密度和 once/fixed-batch，逐调用源帧/PTS/max gap/分辨率/载荷及 decoded/model-input/semantic-success 计数完整；标准 ≤45、叙事 ≤90，缺清单或动态精看即无效。
- [ ] `no_memory` 仅用于 longitudinal；fresh 使用即配置无效。longitudinal 无记忆臂实际无历史，统一记忆臂确有真实历史；两个臂都无历史的对照同样无效。
- [ ] `no_index` 实际不能读取 catalog、索引缓存或派生证据，而不是只在计划文本里写“无索引”。
- [ ] `no_verifier` 只关闭内容复核，schema、引用、权限和推理门仍生效。
- [ ] 真实 Provider 单独成组，real call/digest/输入/请求响应/provenance/用量和 evaluation_only/active 准入完整，不进入受控最强简单基线 max。
- [ ] 各臂模型调用、输入/输出 token、本地计算、媒体解码、墙钟、存储和失败成本使用同一账本口径。
- [ ] 统一 Agent 没有额外预算；基线缺失或配置无效时报告 BLOCKED/INCOMPLETE，不发布优势结论；简单基线获胜被保留并允许产品采用。

## E. n=5、pass 指标与源视频聚类区间

- [ ] 冻结验收每题每臂严格运行 **5 次**，失败、超时、取消和缺失均作为非成功 attempt 保留。
- [x] 先对每题以 `n=5,c=strict_success_count` 计算，再按题宏平均；没有把 attempts 当独立题目池。
- [x] 主报 **pass@1、pass@3、pass^3**，`pass^5` 仅诊断；`pass@1=c/n`。
- [x] 公式分支和边界有精确 fixture：例如 `n=5,c=2` 时 `pass@3=1`、`pass^3=0`，证明 pass@k 不能单独作为发布门。
- [x] `k>n`、非法 `n/c` 明确报错；零分母为 null，不静默 clamp 成有效输入。
- [x] SC-008 的 10pp 比较**只**在同一 v2 profile 的 held-out `test_general_30` 上进行，三类各 10 例，以三类严格成功率的不加权宏平均计算；dev 不得混入认证分母，`general_60` 仅作 `secondary/non_certification` 辅助诊断，v1/v2 不混报。
- [x] 报告显著标明 `test_general_30` 认证为 **n=30 provisional 小样本**：按照 T177（Clopper-Pearson 单侧 95% 上界 ≤ 0.05），n=30 即使 0 错上界仍约 9.50%，统计上不能认证 SC-009 ≤5%（需 ≥60 个独立 `source_group_id`），同时披露预注册 fresh 有效基线逐项对照、最强基线身份、各类/各 label 支持数与聚类区间，不把 30 题 × 5 次当成 150 个独立样本。
- [x] 配对 bootstrap 95% 区间以 `source_group_id` 为聚类单位，连同该源全部题目、attempts 和臂重采样；每个 replicate 重新计算分段匹配、F1、IoU、边界误差和 p95。
- [x] bootstrap seed、重采样次数、区间算法、总体和预算策略均在运行前登记；没有按结果选择区间算法。
- [ ] 区间跨 0 时只标 provisional，不标 certified；同题改写和模型/参数变化另版本报告。
- [x] 离线 replay 同一 predictions 的指标差异为 0；replay 不被冒充真实模型重跑稳定性。

## F. 证据、覆盖与内容复核

- [ ] 引用检查实际验证媒体 hash、时间、ROI、租户与用户权限；越权与不存在同形。
- [ ] 覆盖能还原实际帧点、最大采样空洞、ROI、模态、方法、问题、语义状态和测量有效性，不只保存窗口秒数。
- [ ] 101 秒仅成功判读 12 帧的反例不能通过强否定门；局部 zoom 不能扩成全片覆盖。
- [ ] 视觉/解析/必需后处理失败后，相关成功覆盖 100% 回滚为 failed/unknown。
- [ ] 检测数、唯一轨迹数、候选实体数分列；跨轨反转、任意检测对测量和无 ROI 中央裁切均被拒绝。
- [ ] 内容复核者能读取真实帧/片段和原始轨迹、测量、OCR/ASR；只有 Claim 文本和指针的复核不算内容验证。
- [ ] 新时间定位证据具有 SourceFrameLocator/PTS/timebase，seek signed/absolute error 可复算；VFR、非零/负 PTS、丢帧、B 帧和 EOF 反例均通过，未知误差不写 0。
- [ ] localized 边界具有 presentation order 前/中/后帧复核与非对称不确定区间；缺帧、错源、timebase 不符、失败复核不得保留成功覆盖。
- [ ] ongoing/completed/interrupted、activity/outcome 和 other/content unknown/observation unavailable 分开；出现/接触/后态/尝试不自动升级动作或结果，置信度由政策计算。
- [ ] 同模型同上下文再次回答不计独立证据；形式、内容、推理和独立验证分别记录。
- [ ] 所有候选 strict-success 和高风险 Claim 均完成要求的内容复核；`unreviewed` 不自动升级为成功。

## G. 报告、成本与发布措辞

- [ ] 报告包含逐例答案×证据交叉表、九类结果、abstain/FCR、pass@1/pass@3/pass^3、pass^5 诊断和协议有效基线配对差。
- [ ] 多段报告包含 label macro-F1、matched-only 与 coverage-adjusted IoU、起止 MAE/p95、活动/结果分面 P/R、unsupported claims、risk@{100%,80%,50%}/AURC 和每 label 的 segment/source_group 支持；缺项为 INCOMPLETE。
- [ ] 报告同时给 dev/test、题型和对抗类型切片；SC-008/009 认证总体仅为 held-out `test_general_30`，dev 不得混入，`general_60` 只能作为 secondary/non_certification 辅助诊断，未事后换总体。
- [ ] 成本包括真实调用、输入/输出 token、CPU、媒体解码、墙钟、存储与失败成本；直接工具内部视觉调用也已入账。
- [ ] 成本可归因率至少 95%；未知用量写 0 的次数为 0。
- [ ] fresh 成本预演按 `12 dev × 3 × 7 = 252 attempts`，注册混合协议上限按 `12 × 3 × 8 = 288`（longitudinal +36）；认证 fresh=1050、注册上限=1200，held-out fresh=1400、上限=1600，全量 fresh=2800、上限=3200。real Provider 另按 N×5×1 估算，不纳入上述或受控 max。
- [ ] 全量后同时保留原估计、实际和误差；没有事后补写或替换开跑前估计。
- [ ] 缺失报告字段、原始逐例结果、配置 hash 或统计区间时，不发布质量结论。
- [ ] fixture、单次演示、最好一次、引用指针存在率、覆盖秒数、工具调用数和外部 MCQ 均未被写成产品准确率。
- [ ] 所有 BLOCKED、未测、未标注、未复核和配置无效项均显式列出，没有以 0 分或省略掩盖。

## B0 出口与后续门

只有 A–G 的适用项均有证据、v1 24 个旧 mutation 未退化且 v2 全部 32 个 mutation 符合预期，才可标记 **B0 v2 PASS**。B0 PASS 仅表示“评测器可以信任到开始跑模型成绩”，随后仍须依次完成：

1. frozen v2 80 GT、54 例双标与协议有效基线验收；
2. n=5 正式运行和源视频聚类配对区间；
3. 仅在 held-out `test_general_30` 上执行 SC-008/009 provisional 产品门，明确 n=30 小样本；dev 与 `general_60` 只作非认证诊断；
4. 真实追问复用、长视频、多源与音频验收。

当前 **B0 v1/v2 已 PASS**（lead 独立执行，v1 24/24、v2 32/32；三份 v2 证据 replay 逐字节一致）。证据：[validation.md](../validation.md)、`var/eval/investigation-session/b0-v2-lead/{report.json,scorecards.jsonl,predictions.jsonl}`。这只表示“评测器可以信任到开始跑模型成绩”，随后仍须依次完成：

1. frozen v2 80 GT、54 例双标与协议有效基线验收；
2. n=5 正式运行和源视频聚类配对区间；
3. 仅在 held-out `test_general_30@2` 上执行 SC-008/009 provisional 产品门，明确 n=30 小样本；dev 与 `general_60` 只作非认证诊断；
4. 真实追问复用、长视频、多源与音频验收。

当前独立 GT、真实质量结论均为 **NOT RUN / NOT MEASURED**，不是 0 分，也不是通过。
