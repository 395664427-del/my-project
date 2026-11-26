# 012 视频深度推理 · 验证记录

**日期**：2026-10-23（初版记录）/ 2026-10-24（设计复核）
**实现状态**：初版代码与部分 fixture 已交付；2026-10-24 复核撤回 T097/T101/T102/T106 的完成勾选，目标 SDD 已修订，**真实有效性与生产发布仍未验证**。
**原则**：本文件只写可复现的结果；fixture/桩测试不等于真实准确率。

> **口径说明**：第 3 节保留初版代码诊断，其中 T3/T4/T7 是 legacy 实现语义；2026-10-24 起的标签定义固定为 T3=计数、T4=状态变化、T7=跨视频，但 T1–T8 只作评测 rubric，不作封闭路由；历史记录只读映射、不改写。下表的“fixture 级通过”只表示当时所选夹具通过；新发现的定位、T6 状态、观察、成本、开放编排与 UI 缺陷须按 T115–T206 重新验收，新增 SC-042–SC-050 同样是未验证目标而非既有效果。

## 1. 跑过的测试

```bash
.venv/bin/python -m pytest tests/unit tests/contract -q          # 全绿
.venv/bin/python -m pytest \
  tests/integration/test_deep_reasoning_temporal.py \
  tests/integration/test_deep_reasoning_premise.py \
  tests/integration/test_deep_reasoning_chain.py \
  tests/integration/test_deep_reasoning_state_count.py \
  tests/integration/test_deep_reasoning_long_video.py \
  tests/integration/test_deep_reasoning_followup.py \
  tests/integration/test_task_claim.py \
  tests/security/test_reasoning_security.py -q                # 全绿
.venv/bin/python -m pytest tests/contract/test_segments_api.py -q
PYTHONPATH=src .venv/bin/python -m panoptes.cli eval deep --json   # dry-run，60 题
.venv/bin/python scripts/i18n_audit.py                             # missing=0
ruff check src tests scripts/build_segment_index.py                # All checks passed
```

新增测试文件（按任务）：

| 任务 | 文件 |
|------|------|
| T009/T010 | `tests/unit/test_agent_a2_timestamps.py`、`test_time_range_contract.py` |
| T011 | `tests/contract/test_agent_tools.py` |
| T012 | `tests/integration/test_task_claim.py` |
| T013 | `tests/unit/test_harness_budget_enforced.py` |
| T015–T020 | `tests/unit/test_migration_v13.py`、`test_segment_repo.py`、`test_evidence_time_query.py`、`test_memory_record.py` |
| T021–T027 | `tests/unit/test_reasoning_models.py`、`test_run_record_reasoning.py`、`test_intent_question_type.py`、`test_planning_deep.py` |
| T028–T031 | `tests/contract/test_segments_api.py` |
| T035–T037 | `tests/unit/test_segment_boundaries.py`、`test_locate_scoring.py`、`tests/integration/test_deep_reasoning_temporal.py` |
| T051–T060 | `tests/unit/test_premise_extraction.py`、`tests/integration/test_deep_reasoning_premise.py` |
| T061–T068 | `tests/unit/test_link_ordering.py`、`tests/integration/test_deep_reasoning_chain.py` |
| T070–T078 | `tests/unit/test_state_and_count.py`、`tests/integration/test_deep_reasoning_state_count.py` |
| T079–T088 | `tests/unit/test_long_video_sampling.py`、`test_multi_event_timeline.py`、`tests/integration/test_deep_reasoning_long_video.py` |
| T089–T096 | `tests/unit/test_memory_versioning.py`、`tests/integration/test_deep_reasoning_followup.py` |
| T097–T101 | `eval/dr_v1.yaml`（60 题草稿）、`tests/contract/test_eval_case_schema.py`、`tests/unit/test_deep_reasoning_eval.py` |
| T107 | `tests/security/test_reasoning_security.py` |

## 2. 逐条 SC 判定

| SC | 状态 | 依据 / 缺口 |
|----|------|-------------|
| SC-001 答案可接受率 ≥80% | **未验证** | `dr_v1` 60 题为草稿，只有 T2 有 gt_v3 时刻；无 10 段 5–15 分钟视频，未跑真实模型。 |
| SC-002 时序中位误差 ≤2s | **未验证** | 控制器/覆盖/伪秒级保护有单测；发现锚点漂移与时间未绑证据，真实时序精度未测。 |
| SC-003 100% 覆盖声明、无“没看却说没有” | **需重验** | 既有 compose/假前提夹具通过；2026-10-24 桩复现发现真实解释器路径的 T6 状态分裂，需 T124/T138 闭合后重验。 |
| SC-004 假前提正确否定率 ≥85% | **需重验** | 初版 10 条 fixture 通过；生产路径可将模型 refuted 降为 unknown 且仍显示充分，真实标注集也未建。 |
| SC-005 引用可解析率 100% | **fixture 级通过** | 深推理 citations 来自落库 Observation，既有越权测试通过；正确定位 seek 由 SC-027 另行验收。 |
| SC-006 因果顺序 ≥80% | **fixture 级通过** | 3 节点链 + 机制证据门槛；部分视野不补前因。真实顺序正确率未测。 |
| SC-007 计数方法/遮挡不确定 | **需重验** | `count.py` 单测与夹具通过；生产轨迹接入尚未完成，需 T156 后重验。 |
| SC-008 时延目标 | **未验证** | 仅测合成视频索引（5 分钟 0.558s）；真实模型与 45–60 分钟未测，见 `performance.md`。 |
| SC-009 ≤25 调用/80K token | **未验证** | 有预算扣减测试；实际视觉+解释调用曾少记，完整真实调用/金额未测。 |
| SC-010 消融 | **未验证** | `eval deep --no-loop/--no-memory/--no-l0` 已实现；未跑同模型同预算真实消融。 |
| SC-011 追问成本 ≤50% | **部分** | 追问不重复已覆盖区间有集成测试；成本 50% 未实测（桩调用数相同）。 |
| SC-012 可回放同一证据集合 | **部分** | RunRecord 有版本/轨迹数据，但读取白名单会过滤部分新增审计字段；未做模型非确定性回放，需 T123/T180。 |
| SC-013 gt_v2 不劣化 | **未验证** | 未跑真实网关回归；见 `regression-gt_v2.md`。 |
| SC-014 双语完备 | **初版字符串级通过** | 初版 `scripts/i18n_audit.py` 报 missing=0；新增异步/状态/跨视频/工作台字符串需 T151/T188/T195 重验。 |
| SC-015 ≤3 次交互 | **未验证** | 对话页可直接提问；异步确认/恢复与四联动旅程未做可用性测试。 |
| SC-016 身份/车牌/责任输出为 0 | **部分** | 既有红线测试通过；跨视频真实模型红队未跑。 |
| SC-017 降级可见 | **需重验** | 失败/预算有局限记录；宪法固定降级链未完整实现，真实故障未演练，需 T159。 |
| SC-018 claim 可点引用 | **未通过（交互项）** | 初版写 suspected Claim + citations，但前端仅列表展示、不可点击 seek；需 T134/T151/T187。 |
| SC-019 索引覆盖/缺口声明 | **fixture 级通过** | 既有 validate 检查区间与 stale；真实采样统计和真实长视频需 T122/T193 重验。 |
| SC-020 高风险复核留痕 | **沿用 011** | 初版深推理 Claim 为 suspected；新 confirmed 路径仍须满足独立证据组与复核门。 |
| SC-021 锚点包含与候选 Recall@5 | **未通过（缺陷已复现）** | 95–96 秒命中可漂移为 55–65 秒窗口；真实候选 Recall@5 未测，需 T116/T130/T191。 |
| SC-022 无重复观察与证据组真实 | **未通过（缺陷已复现）** | 同窗口可无新增重看，一次文本可复制到多帧；需 T117/T127/T131。 |
| SC-023 时间绑定与真实采样 | **未通过（缺陷已复现）** | 时间可来自解释模型且覆盖固定写 1 fps；需 T117/T120/T122/T132/T133。 |
| SC-024 T6 状态一致 | **未通过（缺陷已复现）** | 解释、正文、Claim、负记忆与充分性可互相矛盾；需 T118/T124/T135–T138。 |
| SC-025 成本逐调用对账 | **未通过（缺陷已复现）** | 实际 4 次调用曾记录为 3，max_cost_usd 未形成硬门；需 T118/T121/T127/T148/T174。 |
| SC-026 异步进度与恢复 | **未实现** | 当前事件在请求完成后发布且无持久补发；需 T140–T152/T183–T189。 |
| SC-027 引用正确定位且无路径泄露 | **未通过（目标契约）** | 当前 locator/前端未形成受权 seek 旅程；需 T125/T134/T151/T187/T195。 |
| SC-028 历史问题契约兼容 | **未验证** | `reasoning.question@2`、untyped/多标签与 legacy 只读映射尚待 T119/T123/T149/T180 实现。 |
| SC-029 真实发布证据完整 | **未验证** | 真实网关、真实长视频、同预算基线、消融与完整成本报告未齐；由 T190–T196 判定。 |
| SC-030 开放 TaskContract 与具体能力缺口 | **未验证** | 目标契约已设计；生产 TaskContract/TaskGraph 与开放请求验收尚待 T168–T181，真实组合集由 T190–T192 判定。 |
| SC-031 any-horizon 与计划修订 | **未验证** | 单步／多步和 diff 规则已设计；T169/T175/T178 未实施，未测非必要多轮比例与空节点。 |
| SC-032 路由调用关联及质量成本收益 | **未验证** | RoutingDecision 契约已设计；T170/T174/T182 未实施，始终快／强真实对照由 T191/T192 执行。 |
| SC-033 多假设与有效升级 | **未验证** | HypothesisSet 契约已设计；T171/T176 未实施，开放调查与高风险真实样本未评。 |
| SC-034 四联动与用户纠错 | **未验证** | 四视图和 corrections 目标契约已设计；T183–T189 未实施，无真实交互验收。 |
| SC-035 渐进回答版本与发布门 | **未验证** | AnswerSnapshot 契约已设计；T171/T177 未实施，未验证 interim/final 和版本链生产行为。 |
| SC-036 校准与风险－覆盖 | **未验证** | 只定义校准与发布规则；适用冻结留出集、样本量和高置信错误结果由 T190–T192 产生。 |
| SC-037 端到端与 oracle-evidence 分列 | **未验证** | 尚未跑正常端到端／人工参考证据双路径；T190–T192 之前不能归因 retrieval/fusion/both/unknown。 |
| SC-038 步骤合法性与完整链路 | **未验证** | 指标定义已设计；T182/T191 未接入真实运行，无节点、工具输入、证据增益和完整链路结果。 |
| SC-039 分阶段时效与期限完成率 | **未验证** | 尚未测受理、真实进度、首个证据、部分／最终验证的 p50/p95；由 T191/T193 实测。 |
| SC-040 同义改写与未见组合 | **未验证** | 当前草稿集不具备冻结改写和未见组合分层；由 T190–T192 补齐并实测。 |
| SC-041 质量－时延－成本 Pareto | **未验证** | 始终快、始终强、同预算单次抽帧与 loop/memory/L0 对照未齐；由 T191–T193/T196 判定。 |
| SC-042 无关／不可核实／合格否定边界 | **未验证** | video_grounding 与分层否定仅有目标契约；T169/T176/T181 未实施，真实边界分层由 T203/T204 评测。 |
| SC-043 可靠性失效预警真实效果 | **未验证** | ReliabilityAssessment 仅有目标契约；适用校准、人工失败标签、预警召回／误报与 risk–coverage 由 T171/T177/T182/T203/T204 验证。 |
| SC-044 交通与通用报告真实质量 | **未验证** | ReportContract 与同源报告流程是目标设计；T197–T202 未实施，交通及至少两类非交通真实报告由 T203/T204 评审。 |
| SC-045 受控发布与回滚演练 | **未验证** | FeedbackRecord／ImprovementRelease 是目标设计；未执行拒绝上线和灰度异常回滚，由 T197/T199/T200/T203–T205 验证。 |
| SC-046 目标用户主旅程 | **未验证** | 标注证据、纠错和报告主旅程未做目标用户测试；需 T201/T202 后由 T205 以 ≥8 名目标用户验证。 |
| SC-047 自定义规则回溯与严格阈值 | **未验证** | AnalysisRule 与 `gt / 3` 仅有目标契约；2.9／3.0／3.1、采样跨阈值和规则版本尚待 T168/T169/T172/T178/T202/T204 验收。 |
| SC-048 标注产物原帧／来源／授权回链 | **未验证** | EvidenceArtifact、annotate、受权内容接口与原帧对照是目标设计；T197/T198/T201–T204 未实施，无真实合规结果。 |
| SC-049 原因／行为证据合规 | **未验证** | 原因与铁路行为多假设仅有目标设计；不得凭 fixture 或文档宣称有效，需 T169/T171/T176/T179/T202–T204 验证。 |
| SC-050 道路／铁路真实开放场景效果 | **未验证** | 尚未冻结并实测道路与铁路各 ≥10 段真实视频；组合可接受率、铁路入侵召回、计数误差、时效／成本与 Wilson 区间由 T203/T204 产生。 |

## 3. 明确未实现 / 未验证

1. **legacy T3 状态变化未接 ROI 自动探测**：`perception/state.py` 已实现并单测，但控制器目前依赖解读模型给出时刻；没有把 ROI 序列接入 `observe`。
2. **legacy T7 关系与跨视频**：初版代码把 T7 用作通用关系；A2 单视频控制器不处理多视频，A4 现有调查路径未改，新 @2 语义必须重新分类。
3. **真实长视频**：45–60 分钟只做了桩测试；没有库内长视频与索引 p95 实测。
4. **消融与 `dr_v1` 真实评分**：runner 已实现，未跑 `--allow-cost`。
5. **计划确认**：深推理是 A2（观察档），不触发 A3 确认；FR-045 的“超过阈值必须确认”只由既有 A3 计划承接。
6. **`unsupported_presupposition`**：`premise.plan_refutation(unsupported=True)` 有分支，控制器未根据 pack 映射自动判定“能力外”。
7. **FR-045 深度预算确认**：A2 深推理在预算内直接执行；没有“预计成本超阈值 → 用户确认”的前置门。A3 计划预览有轮数/调用/token/墙钟估算。
8. **T085 固定降级链**：预算触顶时停止并记录终止原因；未实现宪法要求的“降低抽帧密度 → 合并或加大候选窗口以减少调用 → 跳过可选连续校验/复核”有序降级链。
9. **T074 状态/计数生产接线**：`perception/state.py` 已实现 ROI 均值跳变检测，但控制器未把 ROI 序列接入观察；legacy T4 计数用观察文本兜底，未接跟踪轨迹。
10. **开放 TaskGraph 与 any-horizon**：本轮只完成目标设计；生产控制器尚未实现 T168–T182，不能把现有固定四步循环称为开放系统推理。
11. **大小模型动态路由**：现有快／强分工不能证明节点级路由收益；CapabilityDescriptor、RoutingDecision、无效升级与始终快／强对照尚待 T170/T174/T182/T191/T192。
12. **四联动与渐进回答**：plan/corrections、AnswerSnapshot 和四视图是目标契约，不代表前端已实现；须由 T171/T177/T183–T189 验收。
13. **校准、融合归因、步骤与 Pareto**：没有冻结留出集和真实对照，SC-036–SC-041 全部保持未验证。
14. **自定义规则与确定性组合测量**：AnalysisRule、严格用户阈值、停留时长与授权 ROI／边界入侵的通用执行仅为目标设计；现有计数／ROI 适配器不能替代 T168/T169/T172/T178 的生产闭环。
15. **标注证据产物**：EvidenceArtifact、annotate、版本化受权内容接口和原帧对照 UI 尚未实现；不能把现有截图或报告附件视为已满足 SC-048。
16. **同源报告与反馈改进闭环**：新 ReportContract、artifact_ids、FeedbackRecord、ImprovementRelease、拒绝发布和灰度回滚是目标设计；T197–T205 未执行前，不得宣称报告同源、反馈可提升准确率或受控上线已生效。
17. **道路／铁路真实开放场景与目标用户证据**：道路与铁路各 ≥10 段真实媒体、冻结 rubric、真实网关结果及 ≥8 名目标用户测试均未形成；SC-042–SC-050 全部保持未验证。

## 4. 关键结论

- 初版落地的是**可寻址 + 可审计 + 有界的代码与 fixture 骨架**：分段索引、覆盖声明、证据槽位、有界循环、Claim/记忆落库、过期索引保护；2026-10-24 复核发现的定位、观察、状态、成本与恢复缺陷，必须由 T115–T166 修复后才能称为可信生产能力。
- 本轮新增的是**开放 TaskGraph、自定义规则、确定性测量、大小模型协同、原因／行为多假设、渐进回答、标注证据、四联动工作台、同源报告与受控改进的目标设计**，不是这些能力已经落地；T168–T206 未实施前，现有产品仍不能按新架构宣称。
- 它**不是**一个“看完一小时视频就能推理”的模型；没有真实评测前，不得宣称 MINERVA 类准确率、长视频全量理解、开放域能力、原因／行为推断准确率或失效可预估已经达标。

## 5. 2026-10-24 SDD 冻结复核（本轮新增）

### 5.1 设计契约与覆盖审计

```bash
.venv/bin/python var/tmp/validate_012_sdd.py
```

实际结果：`SDD VALIDATION PASSED`。解析 13 份 JSON Schema，其中 7 份新契约通过 Draft 2020-12 `check_schema`；有效／无效样例、DAG、计划 diff、调用关联、成本、锚点与覆盖探针通过；开放规则严格 `gt / 3` 的 2.9／3.0／3.1 边界、采样跨阈值预警、accepted 状态、规则 scope、产物几何／来源／版本／授权地址和报告同源引用探针通过；任务连续为 T001–T206，US1–US10、FR-001–FR-098、SC-001–SC-050 均有覆盖。

### 5.2 既有能力定向回归

```bash
.venv/bin/python -m pytest \
  tests/unit/test_locate_scoring.py \
  tests/unit/test_assess_sufficiency.py \
  tests/unit/test_run_record_reasoning.py \
  tests/integration/test_deep_reasoning_temporal.py \
  tests/integration/test_deep_reasoning_followup.py \
  tests/contract/test_segments_api.py \
  tests/contract/test_reasoning_contracts.py -q
```

实际结果：选定 46 项测试全部通过；另以 `--collect-only -q` 核对各文件收集数合计为 46。该结果只证明所选既有能力未被本轮文档与契约修订破坏，不是新增开放推理能力的生产测试。

### 5.3 静态检查

```bash
ruff check src tests
```

实际结果：`All checks passed!`。

### 5.4 本轮判定边界

- T167 仅因上述设计审计、定向回归和静态检查实际通过而标记完成；它表示 SDD 设计冻结，不表示 T168 起的开放内核已经实现。
- 本轮未调用真实付费模型，未跑真实网关、45–60 分钟真实长视频、道路／铁路冻结开放场景集、校准、报告质量、目标用户测试或发布／回滚演练。
- T168–T206 保持未完成；SC-030–SC-050 保持未验证。设计探针中的 2.9／3.0／3.1 结果不是生产测量结果，fixture 中的产物和报告也不是 SC-047–SC-050 的真实效果证据。

## 6. 2026-10-25 接交接续实现与工作台全旅程验证（本轮新增）

### 6.1 工作区接交缺陷修复与生产接线

1. **执行模型与调用审计修复**：修复 `src/panoptes/agent/reasoning/controller.py` 中 `model_call_completed` 事件读取错误字段 `call.call_id` 的回归（改为 `call.model_call_id`），消除 `AttributeError` 并确保模型调用记录与账本关联无缝。
2. **多副本与重启恢复原子认领**：在 `src/panoptes/agent/reasoning/execution.py` 实现 `claim_execution` 原子操作（`UPDATE reasoning_runs SET claimed_by = ?, claimed_at = ? WHERE run_id = ? AND (claimed_by = '' OR claimed_at < ?)`），保证多 worker / 多副本启动恢复时不发生重复恢复或漏账。
3. **活跃运行计划级纠错与终态关联**：在 `src/panoptes/agent/reasoning/execution.py`、`review.py` 与 `agent_api.py` 严格区分活跃运行（在当前 run 触发有界计划重查，保留未受影响节点）与终态运行（创建带关联指向的派生新 run，旧快照保持不可变）。
4. **真实几何产物生成门禁**：在 `src/panoptes/agent/reasoning/review.py`、`controller.py` 与 `observe.py` 接入标注产物 `EvidenceArtifact` 生成；仅当观察具备真实 `bbox`/`polygon`/`trajectory` 等几何测量事实时生成 `annotated_frame`，绝不无中生有伪造坐标框。
5. **确定性状态、计数与规则接线**：接入 `perception/state.py` ROI 状态变化探测、`count.py` / `measurements.py` 轨迹去重计数与严格 `gt / 3` 秒停留时间判定（2.9s/3.0s=false，3.1s=true）。
6. **预算门禁与宪法降级链**：在 `src/panoptes/agent/reasoning/budget.py` 实现 `cost_cap_unverifiable` 预算门与严格三级降级链（`reduce_fps` → `merge_or_expand_windows` → `skip_optional_continuous_validation`），不可核验预算时强制阻断高消费调用。
7. **平台会话限流收口**：在 `src/panoptes/platform/app.py` 扩展会话限流豁免，对已鉴权只读 GET 请求（`/api/agent/runs/`、`/api/agent/artifacts/`、`/stream`、`/frames/`、`/segments`、`/memory`）予以豁免，彻底解决工作台快速刷新触发 429 的问题。
8. **前端四联动工作台与状态持久化**：
   - 统一 `web/app/views/chat.js` 与 `web/app/reasoning-workbench.js` 的 ES 模块版本引用与 Store 单例共享；
   - 修复 `web/app/cards.js` 19 处缺失英文键与 5 处重复键，通过 `scripts/i18n_audit.py`；
   - 修复 CSS 在 1366px 宽屏下工作台覆盖右侧输入区导致的点击拦截问题；
   - 在 `web/app/reasoning-workbench.js` 内部持久化用户输入的纠错文本、反馈文本与视频 seek 时间戳，消除组件刷新时的状态清空问题。

### 6.2 自动化测试套件与安全门禁结果

1. **代码风格与规范检查**：
   ```bash
   ruff check src tests
   ```
   实际结果：`All checks passed!`。
2. **双语字典审计**：
   ```bash
   .venv/bin/python scripts/i18n_audit.py
   ```
   实际结果：`backend strings: 1022 missing=0`，`platform messages: 86 missing=0`，前端 17 个页面与工作台全部对齐，0 缺失。
3. **单元测试门禁**：
   ```bash
   .venv/bin/python -m pytest tests/unit -q
   ```
   实际结果：全部单元测试通过（100% passed）。
4. **契约与安全测试**：
   ```bash
   .venv/bin/python -m pytest tests/contract tests/security -q
   ```
   实际结果：全部契约与安全测试通过（100% passed）。验证了 V14 迁移、追加式持久事件序号、跨租户/跨用户同形 404 隔离，以及响应与 DOM 中无 API Key、无原始 CoT、无完整 Prompt、无永久签名地址、无本地系统路径泄露。
5. **推理与工作台集成测试**：
   ```bash
   .venv/bin/python -m pytest tests/integration/test_deep_reasoning_*.py tests/integration/test_reasoning_workbench.py -q
   ```
   实际结果：30 项深度推理与工作台集成测试全部通过（30 passed in 15.69s）。
6. **全站页面冒烟测试**：
   ```bash
   /opt/homebrew/bin/python3 web/tools/smoke.py
   ```
   实际结果：全站 17 个页面（含登录、控制台、分析、历史、报告详情、检索、空间、双速可观测等）全部渲染通过，零控制台报错，双语无缺翻，产出 23 张高保真截图。
7. **Playwright 无头浏览器 E2E 完整主旅程验收**：
   ```bash
   /opt/homebrew/bin/python3 web/tools/check_reasoning_workbench.py ...
   ```
   实际结果：16 项端到端主旅程检查全部通过（16/16 passed）：
   - `restore_on_load`: 首次加载页面自动恢复服务端真实运行与工作台，不触发多余请求；
   - `plan_graph_rendered`: 计划图渲染 ≥3 个不可变节点；
   - `terminal_no_cancel`: 终态运行不展示取消按钮；
   - `citations_rendered` & `citation_seek`: 证据引用可点击并准确联动 seek 视频时间戳；
   - `authorized_frame_fetch`: 观察帧与切片帧经鉴权可读，不存在的帧严格返回同形 404；
   - `artifacts_listed` & `artifact_table_preview` & `artifact_frame_overlay_toggle`: 派生数据表产物可预览与导出 CSV，标注叠加帧支持叠加/原帧一键切换；
   - `version_selector` & `historical_snapshot_notice`: 回答版本选择器正常切换，历史快照明确展示只读提示；
   - `same_source_report`: 同一回答版本可派生生成通用调查与交通专业同源报告，事实 Claim/Citation 严格同源；
   - `feedback_recorded`: 提交反馈持久化成功且不破坏生产资产；
   - `no_fake_percentage`: 全流程无伪造百分比进度，严格基于真实追加事件；
   - `correction_switched_run`: 终态纠错自动创建关联派生 run 并无缝切换工作台；
   - `active_cancel`: 活跃运行协作取消成功并如实呈现取消状态；
   - `async_202_accept`: 深度推理提问严格经 `Prefer: respond-async` 协议以 202 受理；
   - `sse_connected`: SSE 持久事件流建立并以带序号事件驱动界面；
   - `bilingual_clean`: zh/en 双语切换平滑，DOM 树零未翻译原始键；
   - `responsive_layout`: 桌面宽屏（1366px）与移动窄屏（390px）自适应无遮挡；
   - `no_sensitive_leak` & `zero_console_errors`: 浏览器全旅程零控制台错误，网络载荷与 DOM 零敏感信息外泄。
8. **发布与回滚演练**：
   - 形成受控上线与应急回滚记录文档：`specs/012-video-deep-reasoning/release-drill.md`，完整覆盖 `ImprovementRelease` 审批门禁、缺少基准/分层拒绝发布演练、指标劣化的金丝雀自动拦截，以及一键回滚操作演练。

### 6.3 本轮判定边界与当前未验证项

按照 `AGENTS.md`、`.specify/memory/constitution.md` 与本规格严苛标准，继续如实声明：

1. **真实网关模型评测未跑**：未在真实付费大模型网关上批量运行 `eval/dr_v1.yaml` 题集（T190–T193、T204，SC-001–SC-012/030–044/047–050），端到端算法准确率、时序定位误差、原因假设召回率仍保持“**未验证**”。
2. **长视频实测未跑**：未在 45–60 分钟真实长视频上执行真实模型实测，长视频性能指标（SC-008/009/029/039）保持“**未验证**”。
3. **真实开放场景人工标定集未覆盖**：道路与铁路开放场景的真实标注集未完成人工标注闭环。
4. **外部目标用户测试未完成**：T205 中要求的 ≥8 名真实目标用户双盲可用性测试（SC-045/046）尚未组织，开发者自测与 Playwright 自动化测试不得代替目标用户真实评审。
5. **不可将工程骨架与主旅程跑通夸大为算法精度达标**：本轮达成的是“架构设计完整扩展、后端生产接线闭环、异步与事件持久化完备、四联动工作台全旅程经受自动化验证”，算法真实指标必须等待后续真实网关与评测集跑出后方可声明。
