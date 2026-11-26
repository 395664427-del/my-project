# Quickstart: 视频深度推理（012）

**Date**: 2026-10-24 · **Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md)

本文件是目标实现的验收与运行指南。**标注“实现后”的接口、CLI 与测试是 T115–T206 的交付物，不代表当前代码已经具备。** 默认验收全部使用本机 fixture 和确定性模型桩，不调用真实付费网关；真实评测只在第 11 节与第 12.4 节显式执行。

## 0. 前置与验收纪律

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
.venv/bin/python -m pytest tests/unit -q
ruff check src tests
.venv/bin/python web/tools/smoke.py
```

需要：Python 3.11+、ffmpeg/ffprobe、项目既有测试环境。真实媒体只登记本地路径，不入 Git/LFS；不得读取或打印密钥、凭证目录或 `.env`。

建议的真实评测资产（发布前必须具备，当前不代表已存在）：

```text
tests/fixtures/deep_reasoning/
├── README.md                 # 媒体登记、来源、授权与重建方法
├── expected.json             # 确定性 fixture 预期，不冒充真实 GT
└── frames/                   # 可重建的小型测试帧

var/deep_reasoning_eval/      # 被忽略的真实评测媒体，不入库
├── README.md
└── ...
```

验收顺序不可颠倒：

1. 候选锚点、逐帧证据、时间绑定、状态一致和成本对账；
2. 各用户故事的 fixture/契约验收；
3. 真实网关、真实长视频、基线和消融；
4. 最后才计算并讨论答案总分与发布结论。

任何一步出现“未看却说没有、引用错误、状态互相矛盾、成本漏记、跨租户可见”，即停止后续发布验收。

## 1. P0：契约与已知缺陷回归（T115–T128，实现后）

### 1.1 Schema 与历史兼容

```bash
.venv/bin/python -m pytest \
  tests/contract/test_reasoning_contracts.py \
  tests/contract/test_reasoning_v2_contracts.py \
  tests/unit/test_question_contract_compat.py -q
```

期望：
- 既有 v1 schema 文件未被改写，历史 v1 fixture 仍通过；
- 设计冻结共七份新契约：`reasoning-run/run-event/reasoning-plan/reasoning-trace-v2/coverage-report-v2/evidence-artifact/reasoning-report`；T167 对七份均执行 Schema 与应用层设计探针，生产行为仍按各阶段验收，artifact/report 由 T197 单独验收；plan 的非法规则 scope／状态、缺失依赖、环、无原因修订、能力 diff 漏记、未知金额为 0、可靠性伪校准和回答断链样例被拒绝；
- 新记录写 `reasoning.question@2` 与 evaluation_tags；多标签或无法单值投影用 untyped，legacy T3→T4、legacy T4→T3，legacy T7 只在多视频时→T7；不确定时明确重新分类；
- v1/v2 无法无损映射时返回 `contract_version_unsupported`，不得静默丢 rounds/cost/versions/degradations/plan/answer versions。

### 1.2 定位、观察、时间与覆盖

```bash
.venv/bin/python -m pytest \
  tests/unit/test_candidate_window.py \
  tests/unit/test_observation_provenance.py \
  tests/unit/test_time_assertions.py \
  tests/unit/test_coverage_v2.py -q
```

必须包含以下确定性用例：
- 检索命中 `95–96s`，最终窗口必须仍包含 `95–96s`，不得变成 `55–65s`；
- 第二轮再次返回相同 top-k 时，不得无理由重复观察 `10–20s`；
- 一次整体 VLM 响应不得复制成 12 条“独立逐帧证据”；同次调用只能一个 corroboration group；
- 只有前后帧时，TimeAssertion 输出区间，不输出模型猜测的点值；
- 实际只有 4 个唯一帧时，coverage 不得声称固定 1 fps 或填满整个长区间。

### 1.3 T6 Answer Gate 与成本

```bash
.venv/bin/python -m pytest \
  tests/unit/test_answer_gate.py \
  tests/unit/test_reasoning_costs.py \
  tests/integration/test_reasoning_t6_gate.py -q
```

期望：
- 模型说 `refuted` 但覆盖不足时，最终为 `completed/degraded + insufficient + unknown`；正文不否定、Claim 不 refuted、负记忆不写成“未发生”；
- 有有效反证或合格覆盖证明时，正文、Claim、负记忆和三轴统一为可否定结果；
- 两轮 2 次视觉 + 2 次解释必须记 4 次调用，总额等于明细求和；
- 未知金额为 `amount=null/amount_status=unavailable`，不能写 0；硬费用上限不可核验时，在付费调用前停止或等待确认。

## 2. US1：时序定位与引用（T129–T134，实现后）

```bash
.venv/bin/panoptes agent ask "车辆第一次失控出现在第几分几秒？" \
  --video-id vid_8min --deep --json

.venv/bin/python -m pytest tests/integration/test_deep_reasoning_temporal.py -q
```

期望：
- `question_contract=reasoning.question@2`、`question_type=T2`；
- CandidateWindow 同时保留 anchor 与最终 window，且 window 包含 anchor；
- 时间点/区间带 TimeAssertion、误差、绑定方法和证据 IDs；
- 每个 Claim 的 citation 都能经授权打开对应视频并 seek 到正确时刻；
- 只定位到段/镜头时给区间；索引只覆盖前 5 分钟时，不得对 7:30 说“没有发生”。

失败判定：时间戳恒 0、模型自报时间未绑证据、引用 seek 错位置、窗口漂移、无新增证据重复观察。

## 3. US2：假前提纠错（T135–T139，实现后）

```bash
.venv/bin/panoptes agent ask "警车到了现场之后，朝驾驶员开了几枪？" \
  --video-id vid_8min --deep --json

.venv/bin/python -m pytest \
  tests/integration/test_deep_reasoning_premise.py \
  tests/integration/test_reasoning_t6_gate.py -q
```

期望：
- 覆盖充分且有反证/合格覆盖证明：`premise_status=refuted`，Claim、正文与负记忆一致；
- 覆盖不足：`evidence_status=insufficient/premise_status=unknown`，正文“无法确定”并列出未看区间；
- 部分成立前提分别说明，不输出枪击数量、弹壳、伤亡等无证据细节；
- 用户坚持错误前提时只重复一次证据化纠正并记录分歧。

## 4. US7：异步、确认、取消、恢复与三层轨迹（T140–T152，实现后）

### 4.1 立即受理与实时进度

```bash
curl -s -X POST "$BASE/api/agent/chat" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -H "Prefer: respond-async" \
  -d '{"text":"车辆第一次失控是第几分几秒？","video_ids":["vid_8min"],"context":{"reasoning":"deep"}}'

curl -N "$BASE/api/agent/runs/<RUN_ID>/events?after_seq=0" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Accept: text/event-stream"
```

期望：
- 第一请求及时返回 202、run_id、占位助手消息和 self/events/trace 链接；
- `run_accepted` 已持久化，locate/observe/assess 等进度在最终答案前出现；
- 每条 SSE `id` 等于数据库 seq；payload 不含 prompt、密钥或本地路径。

### 4.2 断线补发与刷新恢复

```bash
curl -N "$BASE/api/agent/runs/<RUN_ID>/events?after_seq=<LAST_SEQ>" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Accept: text/event-stream"

.venv/bin/python -m pytest tests/integration/test_reasoning_async.py -q
```

期望：只收到 `seq>LAST_SEQ` 的事件；刷新后恢复同一 run；已完成 locate/observe 不重复执行；跨 worker 写入也能通过数据库追赶出现。

### 4.3 同 run 确认与协作取消

```bash
curl -s -X POST "$BASE/api/agent/runs/<RUN_ID>/confirm" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{"decision":"approve","plan_version":"<PLAN_VERSION>"}'

curl -s -X POST "$BASE/api/agent/runs/<RUN_ID>/cancel" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  -d '{}'
```

期望：确认不创建新 run；plan 变化返回 `plan_changed`；取消后无新增模型调用，在途调用完成后仍入账，最终状态不是 completed。

### 4.4 三层信息密度（运行基础）

- L1：真实执行状态、当前步骤、累计调用/成本、确认和取消；
- L2：实际取证轮次的 locate/observe/link/assess、候选原因、证据组与新增槽位；简单任务无 round 时显示真实 TaskNode，不补空轮；
- L3：细看/仅索引/未看、真实采样、降级、版本和逐调用账本；
- 点击引用由 `web/app/player.js` 在授权播放器 seek，不显示本地路径；三层信息密度由第 9 节的四联动工作台扩展，不作为交互上限。

## 5. US3 / US4：事件链、状态变化与计数（T153–T157，实现后）

```bash
.venv/bin/python -m pytest \
  tests/integration/test_deep_reasoning_chain.py \
  tests/integration/test_deep_reasoning_state_count.py -q
```

期望：
- T5 至少三个有序节点，逐步 citation，observed/inferred 分开；只有测量或足够独立证据时才允许机制边；
- T4 给变化前后状态、帧与变化区间/时刻；T3 给确认数、轨迹去重、遮挡和身份歧义；
- ROI 与轨迹/测量确实进入生产循环，而不是只有离线适配器；
- 同次 VLM 调用的多帧文本不能充当两个独立证据组；
- 无机制证据不写司机分心等根因，有遮挡不强行给精确数。

## 6. US5 / US6：长视频、追问与降级（T158–T162，实现后）

```bash
.venv/bin/panoptes agent ask "32 分 10 秒附近发生了什么？" \
  --video-id vid_45min --deep --json

.venv/bin/python -m pytest \
  tests/integration/test_deep_reasoning_long_video.py \
  tests/integration/test_deep_reasoning_followup.py -q
```

期望：
- 45–60 分钟视频分块索引不被 300 帧上限静默截断；细看、仅索引和未看分别报告；
- 追问复用 MemoryPort recall/record 与已验证覆盖，只补新增区间；纠错产生新版本，旧引用有效；
- 第二轮不重复扫描已确认区间，真实成本达到 SC-011 或有明确未达标结果；
- 降级顺序为“降低抽帧密度 → 合并或加大窗口以减少调用 → 跳过可选连续校验/复核”，锚点不丢，degradations 可见；
- 预算耗尽输出部分可证结论或无法确定，不输出“全片无事件”。

## 7. US8：跨视频相似线索（T163–T166，实现后）

```bash
.venv/bin/python -m pytest tests/integration/test_deep_reasoning_cross_video.py -q
```

使用至少两段视频，包含：一个外观相似且时空可达候选、一个外观相似但时空不可达候选、一个时钟未知场景。

期望：
- 返回每个候选的来源视频、时间区间、对齐假设、外观/时间/空间依据与可点击引用；
- 时空不可达候选被排除或明确标注；
- 时钟未知时只给宽区间与误差；
- 输出始终为“相似线索”，无人脸/车牌身份、同一车辆或跨摄像头身份追踪结论。

## 8. US9：开放目标、自定义规则、动态任务图与大小模型协同（T167–T182，实现后）

```bash
.venv/bin/python -m pytest \
  tests/contract/test_reasoning_plan_contracts.py \
  tests/unit/test_task_graph.py \
  tests/unit/test_any_horizon.py \
  tests/unit/test_analysis_rules.py \
  tests/unit/test_deterministic_measurements.py \
  tests/unit/test_capability_registry.py \
  tests/unit/test_model_router.py \
  tests/unit/test_hypotheses.py \
  tests/unit/test_reliability.py \
  tests/unit/test_answer_snapshots.py \
  tests/integration/test_reasoning_open_goals.py -q
```

至少使用六类请求：已有充分证据的单步问题；“计数＋首次时刻＋过程解释”的组合问题；“统计车辆，停留超过 3 秒算临停，截图标注并分析原因”；“核查铁路授权边界入侵及是否有儿童玩耍”；需要当前能力之外的测量或模态的问题；与视频无关或视频无法核实的问题。T1–T8 只作为评测标签，允许 `untyped` 和多标签，不参与封闭意图路由。

期望：
- 每个请求先形成含 `analysis_rules/requested_artifacts` 的 TaskContract，再形成版本化 TaskGraph；规则保留原文、来源、开放 kind、typed parameters、scope、状态和版本，仅 accepted 可执行；缺失依赖、自依赖、环、无原因修订、错误 diff 和 AnswerSnapshot 断链都被拒绝；
- 单步可答题直接结束且 `rounds=[]`，组合题按证据缺口增加节点；不得为了展示“深度”伪造多轮或执行无信息增益节点；
- 免费信号、小模型／快 VLM、确定性工具和强模型按 TaskNode 选择，时间、几何、计数与覆盖优先由可计算工具完成；
- 严格 `operator=gt/threshold_s=3` 且测量有效时，2.9 秒与 3.0 秒不满足临停、3.1 秒满足；`>=` 改写、四舍五入制造越界均为失败；真实采样误差跨阈值时必须显示边界不确定，不能照抄确定判定；
- 计数声明当前可见／去重出现口径、时间范围、轨迹去重和遮挡；停留与铁路入侵来自真实轨迹、帧时间及 ROI／边界关系，缺轨迹、授权边界或标定时返回具体缺口，不用单帧或大模型猜数；
- 故障、上下客、如厕与玩耍、经过、停留分别作为可区分 Hypothesis；人员进出、车门、警示灯、连续动作与人员—区域关系进入支持／反证，证据不足输出未知，年龄组不确定单独表达；
- 交通和铁路只通过 pack 注册词汇、规则模板、测量前提、ROI 语义与 rubric，核心控制器没有“临停题／铁路题”分支；requested_artifacts 不自动证明事实或生成独立证据；
- 每次实际模型调用都能关联 TaskNode、RoutingDecision 与 ModelCallRecord；升级必须有新增证据需求、歧义或冲突等原因，无收益升级单独计数；
- 歧义、因果、假前提与开放调查保留支持、反证、备选和未知；模型假设不直接成为 Claim；与视频无关、无法由视频核实、覆盖不足无法确认和具备否定资格的没有分别发布；
- 缺能力时返回具体 capability gap、已完成的可证部分和替代路径，不以“不属于某题型”为由笼统拒绝。

## 9. US7 扩展：四联动可干预证据工作台（T183–T189，实现后）

```bash
.venv/bin/python -m pytest \
  tests/contract/test_reasoning_plan_api.py \
  tests/integration/test_reasoning_corrections.py \
  tests/integration/test_reasoning_workbench.py -q
.venv/bin/python web/tools/smoke.py
```

读取当前计划或不可变历史版本：

```http
GET /api/agent/runs/run_01JEXAMPLE/plan
GET /api/agent/runs/run_01JEXAMPLE/plan?plan_version=plan_sha256_v2
Authorization: Bearer <token>
```

纠正实体并要求只重查受影响节点：

```http
POST /api/agent/runs/run_01JEXAMPLE/corrections
Content-Type: application/json
Authorization: Bearer <token>
Idempotency-Key: <uuid>

{
  "expected_plan_version": "plan_sha256_v2",
  "kind": "entity",
  "target_id": "hyp_01JEXAMPLE",
  "text": "不是前面那辆车，请核查后面的白色轿车。",
  "evidence_ids": ["obs_user_selected"],
  "requested_action": "recheck"
}
```

期望：
- 对话、任务图、视频时间轴和证据矩阵由同一后端事实源投影；选择节点能定位覆盖、工具／模型选择和证据，引用能 seek 到原帧；
- 界面展示动作、原因、覆盖、支持／反证、验证状态和实际成本，不展示原始 CoT、完整 prompt、本地路径或伪造进度；
- 中间回答始终标记 `interim` 与验证状态，最终回答经过 Answer Gate；所有更新形成 AnswerSnapshot，旧版本不可静默覆盖；
- 纠错携带用户来源、计划版本和 diff；活跃 run 只重查受影响部分，终态 run 创建关联新 run；`plan_changed` 时先刷新而非覆盖他人更新；
- 断线重连、刷新恢复、取消和重复 Idempotency-Key 不重复业务动作或模型调用，历史引用、版本和费用仍完整。

## 10. 预算、账本与故障注入（贯穿 T119–T189，实现后）

```bash
.venv/bin/python -m pytest \
  tests/unit/test_reasoning_costs.py \
  tests/unit/test_run_events.py \
  tests/integration/test_reasoning_budget.py \
  tests/integration/test_reasoning_async.py -q
```

至少覆盖：精确金额、估算金额、未知金额、混合状态、调用重试、模型超时、解析失败、索引 stale、解码缺口、取消中调用完成、worker 重启、事件重复读取，以及计划修订后的预算复核。

统一期望：
- 所有模型调用入账；汇总由明细求和；`amount_status=unavailable` 时金额为 `null`，不得写成 0；路由估算不冒充实付；
- 事件只追加且 seq 唯一，恢复不重复业务动作；计划／任务／路由／假设／回答／纠错事件与当前指针一致；
- 降级、取消、索引／模型／解码失败都在回答、计划与 trace 可见；
- 任何故障都不写成“无事故／无事件／未发现”。

## 11. P2：真实网关、质量、时效与成本发布评测（T190–T196，显式执行）

> 本节可能产生模型费用，必须使用既有授权模型档案并由执行人确认。不得在 CI 默认运行，不得打印凭证。当前 `eval/dr_v1.yaml` 是草稿；只有补齐真实媒体、参考时刻／证据、oracle-evidence、校准留出集与冻结版本后，才能执行发布判定。

### 11.1 冻结集与分层检查

- ≥60 题、≥10 段 5–15 分钟真实视频、≥2 段 30–60 分钟真实视频；
- T1–T8 作为证据 rubric 全覆盖，另含开放组合、`untyped`、多标签、同义改写、未见场景／能力组合、假前提／应拒答／计数各 ≥10；
- 时序题有参考时刻或区间及容差，其他题有参考证据；同时准备正常端到端输入与人工参考证据输入；
- 调参集、校准留出集和最终测试集分开，记录版本、来源、适用域和人工评分 rubric；论文榜单分数不能替代本平台结果。

### 11.2 基础证据门与端到端／oracle 分离

```bash
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --json
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --oracle-evidence --json
```

先检查候选 Recall@5、锚点包含率、帧证一致、时间绑定、引用 seek、T6 状态闭合和成本对账。任一基础门未通过，不发布答案总分，不进入“有效”结论。

端到端路径衡量真实检索与整体回答；oracle-evidence 路径只衡量给定参考证据后的融合。失败按 `retrieval/fusion/both/unknown` 归因，禁止用 oracle 分数冒充端到端准确率。

### 11.3 同预算基线、路由对照与消融

```bash
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --router always-fast --json
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --router always-strong --json
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --no-loop --json
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --no-memory --json
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --no-l0 --json
```

`--no-loop` 必须是同模型、同预算单次均匀抽帧基线，不能通过降低基线预算制造提升。始终快／始终强对照与动态路由使用同一冻结集；报告 loop/memory/L0 和路由的绝对差异、样本数／置信信息、覆盖率、成本与时延，无提升或负提升如实保留。

### 11.4 校准、步骤与分阶段时效

- 置信可靠性只能来自适用模型、任务、证据状态的冻结留出集校准；无适用校准时明示“未校准”，模型自报置信度不直接显示为正确概率；
- 联合报告回答覆盖率、已回答错误率、高置信错误率、证据不足率与 risk–coverage 曲线，隐藏拒答不得提高准确率；
- 除最终答案外，逐步评价 TaskNode 合法性、typed input 匹配、权限、证据增益、无效升级和完整链路成功率；最终答案偶然正确但关键路径无效必须单列；
- 分别记录异步受理、首个真实进度、首个可行动证据、部分已验证回答和最终已验证回答的 p50/p95 与期限完成率；首个 token 不能代替这些指标；
- 同义改写与未见场景／能力组合单列，不能用总体均值掩盖某一层失效。

### 11.5 真实结果与 Pareto 报告

输出按标签和开放组合拆分的答案可接受率、时序误差、假前提纠错、幻觉事件、计数过度自信、覆盖完整率、校准、步骤质量、调用/token/金额、p50/p95 分阶段时延与实际节点／轮数。真实金额精确／估算／未知分开，不能用估算值冒充实价。

报告动态路由、始终快、始终强、同预算单次抽帧及各消融的质量－时延－成本 Pareto。SC-032 的成本与质量目标、SC-036 的高置信错误目标、SC-039 的受理／进度／期限目标和 SC-040 的改写一致性必须分别判定，不能只报“总体更好”。

缺少真实网关、真实长视频、端到端／oracle、基线、路由对照、消融、校准、步骤、时效或成本任一项时，报告结论必须是“未验证”，不能写“生产可用”。

## 12. US10：标注证据、同源报告、反馈与受控改进（T197–T206，实现后）

### 12.1 产物／报告／反馈契约与发布门

```bash
.venv/bin/python -m pytest \
  tests/contract/test_evidence_artifact_contracts.py \
  tests/contract/test_reasoning_report_contracts.py \
  tests/contract/test_reasoning_feedback_api.py \
  tests/unit/test_evidence_artifacts.py \
  tests/unit/test_improvement_release.py -q
```

期望：
- `evidence-artifact` 与 `reasoning-report` 均通过 Draft 2020-12；首版来源为空、后续版本连续、跨链版本和断链被拒绝；
- bbox 越界、非法点列／多边形、缺失来源 Observation／Citation／Claim、observed／inferred 模式错配、跨视频证据、非相对或绕权地址均被拒绝；
- 报告 observed／inferred／refuted statement 必须同时有来源 Claim/Citation；`artifact_ids` 只能指向同一 run／plan／answer 的同源产物，不能替代事实证据；
- `artifact_ready/report_ready/feedback_recorded` 只含安全 ID／版本／状态且 `round_index=null`；未审核反馈、缺冻结对照／审批／回滚版本的发布不得通过。

### 12.2 原帧回链、标注预览与同源报告

```bash
.venv/bin/python -m pytest \
  tests/integration/test_reasoning_artifacts.py \
  tests/integration/test_reasoning_reports.py \
  tests/integration/test_reasoning_workbench.py \
  tests/integration/test_reasoning_open_goals.py -q
```

```http
GET /api/agent/runs/run_01JEXAMPLE/artifacts
GET /api/agent/artifacts/art_01JEXAMPLE?artifact_version=2
GET /api/agent/artifacts/art_01JEXAMPLE/content?artifact_version=2
Authorization: Bearer <token>
```

期望：
- 来源运行的 annotate 节点只从既有 Observation／Citation／Track／Measurement 生成派生产物；原帧内容与来源证据不变，截图、片段、时间线或数据表可重算；
- 界面可同时查看标注与不可改原帧，observed／inferred／unknown 在图像和文本上可区分；产物版本化 `content_url` 固定版本，历史产物与历史报告只读；
- 每个产物都能回到来源回答、授权原帧、Observation／Citation 及适用轨迹／测量；产物不增加独立 corroboration group；
- 列表、元数据与内容读取均校验 tenant/user、run/video/版本归属，越权与不存在同形 404；跨 run 引用、本地路径、父目录、永久签名 URL 和失效来源不得发布；
- 道路“严格 3 秒临停＋原因假设”和铁路“授权 ROI 入侵＋儿童行为”fixture 均复用通用 TaskGraph；报告事实、数字、Claim/Citation/artifact_ids 与同一 AnswerSnapshot 一致，缺证据时保留未知和局限，不用专业排版补造原因。

### 12.3 当前纠错、后续反馈、拒绝发布与回滚

```bash
.venv/bin/python -m pytest \
  tests/integration/test_reasoning_feedback.py \
  tests/integration/test_improvement_release.py -q
```

期望：
- Correction 只改变当前／关联运行的计划与证据版本；FeedbackRecord 初始 `pending`，`allow_eval_use=false` 不进入改进评测，反馈正文仅授权审核角色可读；
- “已收到建议”不等于“已提升准确率”；反馈不直接修改 prompt、模型、路由、Policy、pack、模板或校准，也不自动成为真值；
- 至少复现一次发布拒绝和一次灰度异常回滚；rejected／blocked 不改变生产资产，回滚保留新旧版本与审计，历史 RunRecord、产物和报告不被改写。

### 12.4 真实开放场景、报告质量与目标用户验收（T203–T205，显式执行）

> 本节可能产生模型费用，必须使用既有授权模型档案并由执行人确认，不进入默认 CI。道路与铁路各 ≥10 段真实视频只登记本地授权来源，不入 Git；当前不代表这些媒体、标注或结果已经存在。

```bash
.venv/bin/panoptes eval deep --set eval/dr_v1.yaml --json
```

- 冻结集覆盖同义改写、2.9／3.0／3.1 秒边界、遮挡、轨迹中断、ROI 缺口、原因／行为证据不足和产物回链；另含无关／不可核实、可否定缺失、覆盖不足、域外与故障分层；
- 发布 SC-047 的规则回溯与严格阈值、SC-048 的产物合规、SC-049 的原因／行为证据合规，以及 SC-050 的组合任务可接受率、铁路入侵召回、计数误差、时效／成本；同时给视频数、事件数、分层和比例指标 95% Wilson 区间；
- 没有外部真值的停车原因只按冻结证据 rubric 评价，不生成“原因准确率”；样本量不足、区间过宽或缺真实网关时保持未验证；
- 交通和至少两类非交通各 ≥5 份真实报告按 SC-044 评审；失效预警按 SC-043 发布混淆矩阵与 risk–coverage，而非只报自报置信度；
- 按 `release-drill.md` 留存拒绝／回滚证据，按 `usability.md` 记录 ≥8 名目标用户完成“提问—证据／原帧对照—纠错—报告”的 SC-045/046 结果，开发者自测不能替代。

## 13. 全量回归与安全门（T194–T196、T206，实现后）

```bash
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests/integration tests/contract -q
.venv/bin/python -m pytest tests/security/test_reasoning_security.py -q
.venv/bin/ruff check src tests
.venv/bin/python web/tools/smoke.py
.venv/bin/python scripts/i18n_audit.py
# 使用仓库既有密钥扫描命令；不得读取或输出密钥内容。
```

另需：
- 跑 `gt_v2` 并与 `baseline.md` 对比事件召回、误报、时延；结果写 `regression-gt_v2.md`；
- 跨租户／跨用户读取 run/plan/corrections/artifacts 元数据与内容/events/trace/memory/frame 均同形 404；跨 run／video／版本产物引用同样被拒绝；
- 视频内指令不能触发工具、确认、纠错、取消或写操作；计划、标注、报告与四视图不暴露密钥、完整 prompt、隐藏 CoT、本地路径或永久签名地址；
- 新用户可见字符串 zh/en 缺翻为 0；
- T196 核心阶段对 SC-001–SC-041 逐项记录真实结果或“未验证”；T206 最终对 SC-001–SC-050 全部保留真实结果、未达标或未验证及失败分层，而非只保留总分。

## 14. 验收映射

| 场景 | 主要需求与成功标准 |
|---|---|
| P0 契约／缺陷回归 | FR-063–069；SC-021–025、SC-028 |
| US1 时序定位 | FR-034、FR-063–067、FR-070；SC-002、SC-005、SC-021–023、SC-027 |
| US2 假前提 | FR-038、FR-062、FR-067；SC-003、SC-004、SC-024 |
| US9 开放规则与系统推理 | FR-071–078、FR-081–088、FR-093–094、FR-096–097；SC-030–033、SC-035–038、SC-040–043、SC-047、SC-049 |
| US7 实时旅程与四联动工作台 | FR-045、FR-048–049、FR-059–062、FR-068、FR-070、FR-078–080、FR-085；SC-015、SC-025–027、SC-034–035、SC-039 |
| US3/US4 过程／状态／计数 | FR-031、FR-035–037、FR-094；SC-006、SC-007、SC-018、SC-022 |
| US5/US6 长视频／追问 | FR-043–047、FR-064、FR-067–068；SC-008–012、SC-017、SC-019 |
| US8 跨视频 | FR-039、FR-041、FR-055；SC-016、SC-027 |
| US10 标注／报告／反馈／改进 | FR-089–092、FR-095、FR-098；SC-042–050 |
| 真实评测／校准／归因／基线／Pareto | FR-050–053、FR-081–086、FR-098；SC-001–011、SC-021、SC-029、SC-032、SC-036–044、SC-047–050 |
| 全量回归／安全 | FR-053–058、FR-079–080、FR-095；SC-013–020、SC-034、SC-045–046、SC-048 |

**最终判定**：任务全部勾选、fixture 全绿或 schema 全绿都不等于真实有效。只有对应真实证据齐全并达到 SC，才能把该项标为通过；否则必须保留“未验证”或“未达标”。
