# Quickstart Validation: 统一调查会话（043）

> 本文件是**实施后的验收运行指南**。所列脚本、测试和命令由 `tasks.md` 创建；在对应任务完成前，它们不存在或不可运行。五项 SDD 修订与 G0 Setup 不代表下列端到端命令均已执行，也不产生真实质量成绩。

## 1. 验证原则

1. **先 B0，后模型成绩**：作弊臂未全部失败/低分，不得运行或发布 Agent 质量结论。
2. **机制与真实分开**：fixture/property 证明契约；真实网关、真实媒体、独立 GT 才支持任务质量结论。
3. **所有尝试留分母**：崩溃、超时、取消、非法输出和缺失预测均保留；整体预检失败为 `BLOCKED`，不是 0 分。
4. **答案与证据同时正确**：严格成功需要语义、引用内容、轨迹、子目标和交付全部通过。
5. **真实素材边界**：长视频、多机位和 ASR 不得用副本、合成轨迹或 BUILD 产物替代。
6. **无秘密入产物**：模型凭证只由既有运行时配置注入；输出只保留模型标签、版本与非敏感参数。

## 2. 前置条件

- Python 3.11+ 与项目测试环境已准备；ffmpeg/ffprobe 可用。
- 默认离线验证不需要模型、真实媒体或额外权重。
- 真实 Gate 需要：已授权的模型档案、合法素材、检测/ASR 等所需 Provider，以及明确的成本批准。
- 独立 GT 原始媒体与双人标注保存在受控运行目录，不进入 Git；仓库只保存 schema、协议、hash、必要文本 fixture 和汇总。
- 041 最小 Trace 契约/writer 已就绪；043 不得为通过验证另建第二套事件账。

## 3. Phase A：静态契约与 B0 评测器信任

### A1. Schema 与迁移边界

```bash
.venv/bin/pytest \
  tests/contract/test_investigation_session_contracts.py \
  tests/contract/test_evidence_graph_contracts.py \
  tests/contract/test_coverage_observation_contracts.py \
  tests/contract/test_evaluation_contracts.py \
  tests/contract/test_evaluation_api.py \
  tests/contract/test_investigation_session_api.py \
  tests/contract/test_provider_manifest.py \
  tests/contract/session/test_temporal_action_contracts.py -q
```

预期：

- 所有 contracts 可校验正反 fixture；未知额外字段被拒绝。
- 六分区保持 `inspected/measured/sampled/indexed/failed/unknown`。
- WorkingSet 引用 041 Trace，不包含第二套执行事件表。
- V25–V30 登记唯一，旧数据只读迁移可回滚。

### A2. B0 mutation tests

```bash
.venv/bin/python scripts/eval_investigation.py b0 \
  --fixtures specs/043-unified-investigation-session/eval/mutations-v2 \
  --out var/eval/investigation-session/b0-v2
.venv/bin/pytest tests/falsification/test_investigation_b0.py -q
```

预期（SC-001）：

- v1 的 24 个旧 mutation 不退化；v2 追加 M25–M32 后 **32 个全部**得到各自预期的低分/失败，后续只增不减。
- 永远拒答、错时刻、空证据、无权限引用、局部 zoom 否定、视觉失败、超时、错误记忆、索引换代、自产 witness 均不能通过。
- `planned_attempts == recorded_attempts`；missing/duplicate prediction 阻塞发布。
- `correct+invalid` 不计严格成功；`BLOCKED` 不显示为 0 分；未定义比率为 `null`。
- 同一 predictions 离线 replay 指标差异为 0；`k>n` 明确报错。

**B0 不通过则停止，不得继续解释 Agent 质量。**

## 4. Phase B：统一循环与 correctness 机制门

### B1. 纯函数、属性和架构门

```bash
.venv/bin/pytest tests/unit/session tests/property/test_session_* -q
.venv/bin/python scripts/check_session_architecture.py --check
```

预期：

- 两个 open 子目标 + 一次 fine 观察不得 `answered`；空计划、缺交付、复核拒绝、证据撤回均不得完整结案。
- 101 秒仅 12 帧不得 `negative_ready=true`；VLM 失败后覆盖回滚。
- zoom 支持 ROI；无定位不默认中央；检测数与唯一实体分离；反转按 track；测量要求实体对。
- VFR/非零或负 PTS/丢帧/seek 都有实测 SourceFrameLocator；localized 边界具备前/中/后帧复核和非对称区间。
- ongoing/completed/interrupted 与 outcome 分离；other/content unknown/observation unavailable 不混用，置信度由政策计算。
- track/measure 能进入 QuestionGraph 修订、HypothesisSet、综合和 Claim。
- 生产代码无 intent/shape/题型→执行器映射；新增两种能力时循环/计划生成指纹不变。
- planned 不被展示为 executed；直接工具内视觉调用进入 BudgetLedger。

### B2. 假模型 ReAct 端到端

```bash
.venv/bin/pytest \
  tests/integration/test_session_react.py \
  tests/integration/test_session_stop_reopen.py \
  tests/integration/test_session_recovery.py \
  tests/integration/test_session_compound_tools.py -q
```

预期：

- 五类请求共享 Session facade、ReAct runtime、工具目录和 041 Trace，但实际工具参数随观察变化。
- 复核 unsupported 与证据撤回重新打开子目标；预算耗尽为 partial/unknown，不是完整成功。
- 取消、重启、重复提交、迟到响应各 10 次，不重复副作用、不丢成本、不覆盖新状态（SC-012）。
- P0–P6/统计/监测/电影等复合调用的内部实际步骤进入同一 Trace 和 WorkingSet。

## 5. Phase C：独立 GT、基线与可信单视频

### C1. 标注与冻结

按 [eval/annotation-protocol.md](./eval/annotation-protocol.md) 准备：

- 20 时间定位/状态变化；
- 20 对象关系/持有或交接；
- 20 重复动作及行为者归因；
- 20 假前提/硬负样本/遮挡/镜头运动/多实例。

按 `source_group_id` 与场景切分 40 dev / 40 test；原 50 例加额外 4 个 dev 多段共 54 例双标并 adjudicate。多段 temporal_state ≥8（每侧 ≥4）；动作/结果 adversarial ≥10（每侧 ≥5），五类标签每侧各 ≥1。

```bash
.venv/bin/python scripts/eval_investigation.py gt lint \
  --manifest specs/043-unified-investigation-session/eval/manifest.yaml
.venv/bin/python scripts/eval_investigation.py gt freeze \
  --manifest specs/043-unified-investigation-session/eval/manifest.yaml \
  --thresholds specs/043-unified-investigation-session/eval/thresholds-v2.json
.venv/bin/python scripts/check_investigation_eval_manifest.py dataset \
  --manifest specs/043-unified-investigation-session/eval/manifest.yaml
```

预期（SC-002）：

- 必要字段、媒体 hash、匿名实体、可接受/不可接受答案、必需证据和替代解释完整；多段 lifecycle/outcome/end_visibility/边界区间/独立 PTS manifest 完整。
- dev/test source_group 与内容 hash 重叠为 0；平台自产 gold/timing 为 0；unannotated 进入评分为 0；v1/v2 不混报。
- 阈值和协议在查看 held-out test 结果前冻结。

### C2. 开发集小样本与成本预演

```bash
.venv/bin/python scripts/eval_investigation.py run \
  --split dev --sample 12 --attempts 3 --arms unified,single_frame,uniform_frames,fixed_window_pipeline,dense_full_clip,no_index,no_verifier \
  --out var/eval/investigation-session/dev-pilot-v2
```

- fresh 试算：`12 题 × 3 次 × 7 有效臂 = 252 attempts`；加入 longitudinal `no_memory` 的注册上限为 288。
- 正式 held-out fresh：`40 题 × 5 次 × 7 有效臂 = 1400 attempts`，注册上限 1600；其中 `test_general_30@2` fresh 为 1050、注册上限 1200，test adversarial fresh 350、上限 400；全量 fresh 2800、上限 3200。real Provider 另按 N×5×1。
- 开跑前记录 token、墙钟、本地计算与存储预估；未批准成本不得直接运行全量。
- dev 只用于错误分析和阈值评审，不得用 test 结果回调阈值。

### C3. 冻结 v2 test 与协议有效基线

```bash
.venv/bin/python scripts/eval_investigation.py run \
  --split test --attempts 5 --arms unified,single_frame,uniform_frames,fixed_window_pipeline,dense_full_clip,no_index,no_verifier \
  --out var/eval/investigation-session/test-v2
.venv/bin/python scripts/check_investigation_eval_manifest.py dense \
  --manifest var/eval/investigation-session/test-v2/dense-input.json \
  --attestation var/eval/investigation-session/test-v2/dense-attestation.json
.venv/bin/python scripts/eval_investigation.py review \
  --run var/eval/investigation-session/test-v2 --independent-content-review
.venv/bin/python scripts/eval_investigation.py report \
  --run var/eval/investigation-session/test-v2 --cluster-by source_group
```

预期（SC-003/008/009/014/017）：

- 单帧臂恰好 1 帧；dense 先做零模型 L0 全时覆盖并记 CPU，再保存逐调用源帧/PTS/max_gap/载荷与 decoded/model-input/semantic-success，标准≤45/叙事≤90；fresh 不使用 no_memory。
- fresh 各臂均未读取预存案例级派生产物，当前 attempt 派生产物 provenance 完整；无索引臂未读任何预存或当前目录/索引；无复核臂仍保留形式与推理门。
- longitudinal 记忆臂有真实 history manifest，无记忆臂跨轮历史为空；两种结果与 fresh 认证分报，互不混入。
- 报告包含逐例分类、答案×证据交叉表、pass@1/pass@3/pass^3、label macro-F1、matched+coverage-adjusted IoU、边界 MAE/p95、活动/结果分面、risk–coverage、真实成本和 source_group 聚类 bootstrap 95% CI。
- SC-008/009 的认证分母只含 held-out `test_general_30@2`（三类各 10，n=30 provisional 小样本）；dev 与 `general_60` 只作非认证诊断，test adversarial 单列。
- 所有候选 strict-success、adversarial 非 abstain 和疑似 false-confidence 均经独立内容复核；未复核不得进入最终成功数。
- SC-008/009 未达时标 provisional/assisted，停止领域扩张，不用最佳一次或自产报告补救。

### C4. 复用与记忆消融

```bash
.venv/bin/python scripts/eval_investigation.py history lint \
  --manifest var/eval/investigation-session/memory-v2/history-manifest.json
.venv/bin/python scripts/eval_investigation.py memory-ablation \
  --run var/eval/investigation-session/test-v2 --rounds 3 --arms unified,no_memory
```

预期（SC-010/011）：

- match 的媒体计算与模型判读跳过率 100%；mismatch/stale 全重取。
- history manifest 的来源内容 hash、产生运行/任务约定、artifact/七项指纹、answer_like、gold/witness 隔离、审批与撤回状态完整；历史产生过程未读取 gold。
- 第 2/3 轮不必要重复媒体计算相对无记忆臂下降 ≥50%，严格成功率下降 ≤2pp；longitudinal 结果不得写入 fresh 认证分母。
- 未审批负记忆不影响跳过；撤回后摘要、负结论、检索、规划、追问和报告均不可读。

### C5. 真实显式交付物

```bash
.venv/bin/python scripts/eval_investigation.py delivery \
  --cases specs/043-unified-investigation-session/eval/delivery-20.yaml \
  --out var/eval/investigation-session/delivery-v1
```

预期（SC-017）：至少 20 个真实案例覆盖截图、片段、清单、报告、标注和卷宗；每项均为真实交付或明确缺失声明，缺文件、错误 hash、越权引用和静默文字替代均不能通过。

## 6. Phase D：长视频、多来源与音频真实 Gate

### D1. 长视频 BUILD + QUERY

```bash
.venv/bin/python scripts/eval_investigation.py long-video \
  --manifest specs/043-unified-investigation-session/eval/long-video.yaml \
  --out var/eval/investigation-session/long-v1
```

预期（SC-013）：

- 至少 10 个真实 30–60 分钟任务；缺目录时状态为 queued/building/ready/degraded/blocked，静默 direct 为 0。
- 分阶段取消/恢复、跨块实体拼接/断裂、局部补算和逐秒覆盖可审计。
- 同时报告 BUILD 与 QUERY 质量和成本；BUILD 成功不等于任务成功。

### D2. 非副本多机位联合调查

```bash
.venv/bin/python scripts/eval_investigation.py multi-source \
  --manifest specs/043-unified-investigation-session/eval/multi-source.yaml \
  --out var/eval/investigation-session/multi-v1
```

预期（SC-015）：

- 至少 10 个真实任务，媒体内容 hash 不同，含未知时钟、拓扑、冲突和单源失败。
- 标记需要跨源重规划的任务，Trace 100% 存在“A 源证据 → B 源下一动作”的依赖。
- 副本不计独立证据；冲突不投票；child claim 不固定 unknown；失败来源全部列出。

### D3. ASR 与音视关联

```bash
.venv/bin/python scripts/eval_investigation.py audio \
  --manifest specs/043-unified-investigation-session/eval/audio.yaml \
  --out var/eval/investigation-session/audio-v1
```

预期（SC-016）：

- 至少 5 个真实有音轨素材完成转写与时间戳验收；WER/时间误差若报告必须分语言与噪声且标 provisional。
- 无音轨、无语音、后端缺失、转写失败、说话人未知五态全部正确。
- 无 diarization 或音视关联证据时，不出现“某人说了某句话”的正文断言。

## 7. Phase E：Provider、知识包与领域复制

```bash
.venv/bin/pytest \
  tests/integration/test_provider_knowledge_pack.py \
  tests/integration/test_provider_new_measurement.py \
  tests/contract/test_provider_security.py -q
.venv/bin/python scripts/check_session_architecture.py --check
```

预期（SC-018/020/022）：

- 一个声明式 Knowledge Pack 可组合现有工具，但请求新算法时返回 `pack_no_implementation` 或具体 capability gap。
- 一个真实测量 Provider 完成签名、沙箱、健康、取消、成本、覆盖和撤回验收；循环与计划生成指纹不变。
- 非签名、许可不允许、越界环境或跨租户 Provider 默认禁用。
- 新领域只有在自身独立 GT 与等价质量门通过后才标 certified；交通既有回归硬门零差异。

## 8. 全量回归与发布材料

```bash
ruff check src tests
.venv/bin/pytest tests/unit -q
.venv/bin/pytest tests/integration tests/contract -q
.venv/bin/python web/tools/smoke.py
.venv/bin/python scripts/check_i18n.py --check
.venv/bin/python scripts/check_claims.py --check --allowlist
```

发布材料必须包含：

1. 机制测试与真实 Gate 的分开结果；
2. GT/协议/阈值/模型/提示词/工具/代码版本和 hash；
3. 逐例 predictions、失败、成本、人工内容复核与聚类置信区间；
4. 旧专用能力 parity 和回归对比；
5. 未测、阻塞、降级、已知局限与回滚方式；
6. `validation.md` 只记录实际运行，未运行写 `BLOCKED/UNMEASURED`，不得用任务勾选替代。

任何真实质量、性能或成本数字不满足目标时，保留负结果；不得修改分母、删除失败、事后降低阈值或改做另一套演示来宣称通过。
