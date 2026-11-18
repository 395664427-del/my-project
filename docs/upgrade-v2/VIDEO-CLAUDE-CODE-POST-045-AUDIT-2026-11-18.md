# 距“视频分析领域的 Claude Code”还有多远 · 第五轮 post-045 深度审计

> 日期：2026-11-18  
> 基线：HEAD `f84c583`；相对第三轮审计基线 `90b9c3e` 新增 17 个提交  
> 接续：[第三轮差距分析](./VIDEO-CLAUDE-CODE-GAP-ANALYSIS-2026-11-17.md)、[第四轮语义主链增补](./VIDEO-CLAUDE-CODE-DEEP-AUDIT-ADDENDUM-2026-11-17.md)  
> 方法：实际代码与规格交叉审计、独立只读架构复审、纯本地探针、聚焦测试与架构门。**没有调用付费真实网关，没有跑完整 MINERVA、长视频、多机位、ASR 或真实浏览器，不新增任何准确率数字。**

---

## 0. 一句话结论

> **昨天之后，项目确实从“统一会话外壳 + 大量未接线库”前进到了“本地可演示的调查闭环”：四层复核、逐命题 Claim、复核后重入、动态 Rails、视觉工作记忆和开放感知 ABI 都已进入主代码线。**
>
> **但它仍不是可信的通用视频深度推理产品。当前最准确的定位是：G1 工具观察基本成立，G2 调查闭环进入“本地机制可演示、真实模型待验收”阶段，G3 独立质量仍为 UNMEASURED，G4 长时/多源/跨域仍未成立。**

今天最大的风险已经不只是“库有了但没接线”，而是：

1. **问题身份与素材作用域仍会串线；**
2. **部分新机制在契约上成立，在语义上却可能错误；**
3. **开放感知多数仍是 Provider 适配器或几何投影，不是默认可用的真实开放世界能力；**
4. **本地 HTTP 闭环测试证明 hook 和状态机运行过，不证明真实模型会调查；**
5. **独立 GT、强基线和真实三臂消融仍没有成绩单。**

因此，不建议沿用“平台零件 80%”推导目标完成度，也不建议因 045 的 45/45 勾选就上调“视频版 Claude Code 完成度”。**代码资产明显增加了，独立质量证据没有同步增加。**

**发布判定**：通用视频深度推理生产认证为 **NO-GO / UNMEASURED**；内部研究与受控演示可以继续，但只能标为 **assisted / provisional**，不得转写成生产质量认证。

---

## 1. 本轮实际验证与边界

### 1.1 已执行

```text
PYTHONPATH=src .venv/bin/python scripts/check_session_status.py --check
→ OK：043 = 154/187 tasks complete

PYTHONPATH=src .venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE
→ OK：155 files；wiring 7/8 critical；无未评审增长

NO_PROXY=127.0.0.1,localhost PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/session/test_harness_rails.py \
  tests/unit/session/test_visual_working_memory.py \
  tests/unit/session/test_proposition_verification_body.py \
  tests/unit/session/test_refer_tool.py \
  tests/unit/session/test_reid_tool.py \
  tests/unit/session/test_interaction_tool.py \
  tests/unit/session/test_segment_mask_tool.py \
  tests/integration/test_dynamic_workflow_backtrack.py \
  tests/integration/test_session_verification_reopen_e2e.py \
  tests/integration/test_045_ablation_harness.py -q
→ 23 passed
```

初次未设置 `NO_PROXY` 时，4 个本地 HTTP ReAct 用例收到 502；单例设置 `NO_PROXY=127.0.0.1,localhost` 后先独立通过，再以上述聚焦集合全部通过。**这说明初次失败来自本机代理路径，不应记成代码失败，也不应把代理绕过后的通过解读为真实云端模型质量。**

架构门当前只追踪 8 个关键能力，剩余 1 个是 `EntityRegistry`。它不能发现本报告列出的所有“符号存在但真实 I/O 不成立”的问题，例如生产 SubagentRail 未装配、ReID 没有 crop、负记忆语义错误。

### 1.2 三个纯本地反例探针

```text
scope_after_video_switch ('v_old',)
questions_after_new_goal [('q_turn_1', '包在第几秒消失？', ('scene_attribute',))]
positive_observation_becomes_negative_memory [('cov_positive_only', True)]
dynamic_subquestion_policy q_1 ('answer',)
policy_lookup ValueError unknown claim type: answer
```

分别证明：

- 换视频后 TaskContract 仍指旧视频；
- 新的独立问题覆盖旧问题，且 Claim 类型没有随问题改变；
- 一条普通成功观察会被误写成强否定记忆；
- 模型新增子问题时得到的 `answer` 不是注册 ClaimType。

### 1.3 lint 与测试口径

`ruff check src tests` 当前有 3 个 F841（未使用局部变量），位于：

- `tests/integration/test_session_production_wiring.py:217`
- `tests/integration/test_session_single_loop.py:217`
- `tests/unit/session/test_session_coverage_contract.py:154`

完整 `NO_PROXY=127.0.0.1,localhost PYTHONPATH=src .venv/bin/python -m pytest tests/unit -q` 已跑到 100%，结果为 **1 failed / 3 skipped**。唯一失败是 `tests/unit/test_no_secrets.py::test_no_literal_credentials_in_perception_code`，命中当前未跟踪的 `src/panoptes/eval/benchmark/runner.py` 中一个疑似凭证字面量模式。**不能仅凭模式命中断言真实泄密，但必须脱敏审查并清理；本报告不读取或展示该值。**

这些质量门问题不是核心推理正确性的直接证据，但意味着当前不能写“全量 ruff/unit 通过”。

### 1.4 未执行

- 真实云端模型闭环与四层复核质量；
- 真实开放指称、 calibrated ReID、SAM2 Provider；
- 真实 MINERVA 66 题完整运行、TempCompass、强基线与三臂消融；
- 30–60 分钟视频、非副本多机位、真实 ASR；
- PostgreSQL live、真实浏览器、生产 canary/cutover；
- 全量 integration/contract/property 认证（本轮只跑上述聚焦集合与完整 unit，未把旧验证中的挂起当作通过）。

---

## 2. 昨天之后到底进展了什么

### 2.1 已经实质前进、旧结论需要修正的部分

| 昨天的问题 | 当前代码事实 | 本轮判定 |
|---|---|---|
| 四层复核无生产调用者 | `SessionRuntimeAdapter.run()` 调 `_adjudicate_evidence_graph()`，后者调用 `review_turn_evidence_graph()` 与 `adjudicate_candidate()`；[runtime.py:1657-1678](../../src/panoptes/agent/session/runtime.py#L1657-L1678)、[graph_builder.py:721-824](../../src/panoptes/agent/session/graph_builder.py#L721-L824) | **已接线；真实质量未验** |
| 默认路径结构上无法 answered | 复核通过后可关闭问题；service 再有界重入；[runtime.py:1852-1923](../../src/panoptes/agent/session/runtime.py#L1852-L1923)、[service.py:1345-1425](../../src/panoptes/agent/session/service.py#L1345-L1425) | **本地机制可达；仍有政策/成本阻断** |
| 整段回答包装成一个 Claim | 已改成拆句后的 proposition-level Claim；[graph_builder.py:278-343](../../src/panoptes/agent/session/graph_builder.py#L278-L343) | **部分改善；仍是事后拆句，不是增量 Claim** |
| VLM 语义输出丢失 | `_frame_coverage` 现在把 `payload["observation"]` 写入 `payload_fields["observation"]`；[agent_runtime.py:1066-1069](../../src/panoptes/agent/agent_runtime.py#L1066-L1069)、[agent_runtime.py:1647-1662](../../src/panoptes/agent/agent_runtime.py#L1647-L1662) | **主要缺口已补** |
| SourceFrameLocator 还原丢失 | `_typed_coverage_record` 从源 Observation 按 `(t, observation_id)` 回填；[runtime.py:557-585](../../src/panoptes/agent/session/runtime.py#L557-L585) | **已修机制** |
| indexed-only 可抵消语义缺口 | T174 已排除 visual `indexed` 的语义复用；[policies.py:109-120](../../src/panoptes/evidence/policies.py#L109-L120) | **已修机制** |
| 未复核回答自动 approved 并复用 | 只有 StopPolicy 外层状态为 `answered` 才允许写 EvidenceUnit；[core.py:1253-1255](../../src/panoptes/agent/core.py#L1253-L1255)、[core.py:2592-2606](../../src/panoptes/agent/core.py#L2592-L2606) | **已修主要污染链** |
| 问题图/假设工具完全不可见 | `update_question_graph/update_hypotheses` 已在 Session 工具带；[agent_runtime.py:3332-3465](../../src/panoptes/agent/agent_runtime.py#L3332-L3465) | **已接；动态政策仍有缺陷** |
| 无动态 Rails / 工作记忆 | 默认解析为 `wing_ab_full`；[harness/runtime.py:48-51](../../src/panoptes/agent/harness/runtime.py#L48-L51) | **本地机制上线；真实收益未证** |
| 开放指称/ReID/交互/掩码不存在 | 四类工具、Provider ABI 与反例已落地 | **ABI/失败语义进步；真实开放能力未交付** |
| 外部锚点只有题表 | MINERVA 冒烟已暴露并修复工具契约；17 个新提交包含数据与工具修复 | **有真实 smoke；仍无完整成绩单** |

### 2.2 不能误读为“昨天所有问题都解决了”

- 逐命题 Claim 是**最终回答之后**拆句并回绑证据，不是调查过程中形成的命题。
- 动态 Rails 目前主要提供提示与完成拦截，不是独立智能规划器；真正的动态决策仍需模型完成。
- 默认开启 `wing_ab_full` 只代表默认配置，不代表全翼通过真实验收。045 validation 明确真实云端消融、独立 GT 和开放权重仍 pending；[045 validation:46-63](../../specs/045-dynamic-visual-harness/validation.md#L46-L63)。
- 045 `tasks.md` 的 45/45 表示实现任务勾选，不表示开放世界能力或质量指标完成。

---

## 3. 距离应该用四道门，而不是一个百分比

| 门 | 目标 | 当前状态 | 离门还差什么 |
|---|---|---|---|
| **G1 工具观察** | 模型能选窗、粗看/细看/检测/OCR/测量并诚实降级 | **基本成立，契约仍需硬化** | 真实 descriptor→execute 全链、更多真实模型样例、统一预算、简化 ABI |
| **G2 调查闭环** | 能拆问题、持假设、追实体、改道、复核、改判、合法结案 | **本地机制可演示；真实模型未验收** | 问题/scope 正确性、增量 Claim、实体台账、真实反事实、真实四层复核 |
| **G3 独立质量** | 同模型同预算下优于最强简单基线，成本可接受 | **UNMEASURED** | 独立 GT、外部 runner、强基线、全 attempts、失败进分母、三臂消融 |
| **G4 通用扩展** | 长时、多机位、音频和跨领域保持质量—成本优势 | **未成立** | 真实开放 Provider、长时状态扩展、非副本多机位、ASR、第二领域 GT |

**当前处于 G2 中段：闭环骨架已在本地跑通，但语义正确性与真实模型调查能力尚未被证明。**

“做出一个能演示的深度调查 Demo”可能只需数天到数周；“可信的单视频调查”更像 1–3 个月的工程与数据战役；“跨领域达到 Claude Code 在 Coding 的通用性”应按 6–18 个月级别规划，并且取决于真实模型策略、数据与独立评测，而不是继续堆机制。

---

## 4. 当前生产执行链到底是什么

默认同步单视频路径大致是：

```text
core.handle_turn
  → InvestigationSession.create/turn
  → SessionRuntimeAdapter
  → HarnessRuntime / openjiuwen ReActAgent
  → 模型选择工具与参数
  → ToolInvocationWrapper（权限、计划、执行、幂等、Trace）
  → 实际视频/CV/检索/交付工具
  → Observation + Coverage + Cost 回写 WorkingSet
  → ReAct 生成候选回答
  → 结束后拆句形成 proposition Claim
  → 四层复核
  → StopPolicy
  → 必要时同一 Session 有界重入
  → 正文 reconciliation / answered / partial / unknown / blocked
```

这条链是实质进步，但有三个必须看清的事实：

1. **完整四层复核发生在 ReAct 结束之后**，而不是每次模型准备收尾前都已完成；[runtime.py:1651-1678](../../src/panoptes/agent/session/runtime.py#L1651-L1678)。
2. **QuestionGraph / HypothesisSet 是模型可修改的调查状态，DAG 不是预先固定的执行剧本。**这是正确方向，但当前仍有目标覆盖和政策错误。
3. **同步单视频统一程度高于其他入口。**多视频仍有显式旧 `observe_agent` 旁路；[core.py:2246-2273](../../src/panoptes/agent/core.py#L2246-L2273)。resume 仍主要是 replay 后置 queued，而不是 worker 接管执行；[service.py:1948-2005](../../src/panoptes/agent/session/service.py#L1948-L2005)。

---

## 5. 新确认的 P0：先修语义正确性，再谈真实质量

### P0-1　换视频仍沿用旧 scope，新目标覆盖旧问题

代码事实：

- 已有会话直接 `scope = previous["scope"]`，并沿用旧证据政策；[core.py:1437-1452](../../src/panoptes/agent/core.py#L1437-L1452)。
- 未闭合 required 节点被复用后，文本改成最新用户目标；[core.py:1547-1579](../../src/panoptes/agent/core.py#L1547-L1579)。
- 本地探针得到：新视频 `v_new` 后 scope 仍是 `('v_old',)`；“谁拿了包”被改成“包在第几秒消失”，ID 和 Claim 类型都没变。
- 模型给未知 question ID 时仍回退第一个 required，而非 binding error；[runtime.py:972-995](../../src/panoptes/agent/session/runtime.py#L972-L995)。
- 历史交付要求做并集，一次性“要报告”可能持续污染后续普通追问；[core.py:1439-1442](../../src/panoptes/agent/core.py#L1439-L1442)。

**影响**：覆盖、证据、复核和回答可能分别指向不同素材/问题。动态图越复杂，错误传播越快。

**必须先做**：

- source set 改变时新建 investigation branch，或显式使旧 scope 失效；
- 独立新目标创建新 root；只有明确追问才设 parent，不覆盖原目标；
- 一次性交付与持久硬约束分离；
- 未知 ID 返回 `binding_error`，不得猜测绑定。

### P0-2　Claim 类型仍基本是静态的，动态子问题甚至得到非法 `answer`

- 初次推断只有 `holding_handover` 和默认 `scene_attribute`，多视频是 `cross_source_association`；[core.py:1400-1411](../../src/panoptes/agent/core.py#L1400-L1411)。
- 模型新增子问题时，适配器写死 `claim_types=("answer",)`；[object_tools.py:245-261](../../src/panoptes/agent/session/object_tools.py#L245-L261)。
- 注册政策只有 `scene_attribute/temporal_localization/unique_entity_count/action_count_attribution/holding_handover/mechanism/cross_source_association/negative/high_risk_event/other`；[policies.py:51-62](../../src/panoptes/evidence/policies.py#L51-L62)。本地探针确认 `policy_for("answer")` 抛 `ValueError`。
- 图构建对每个命题仍取问题声明的第一个 Claim 类型；[graph_builder.py:394-438](../../src/panoptes/agent/session/graph_builder.py#L394-L438)。

**影响**：时间定位、行为者归因、计数、强否定、机制因果不能获得各自正确的测量和覆盖政策。所谓“动态细化 QuestionGraph”可能只是在制造更多同类 `scene_attribute/other` 节点。

**必须先做**：让模型在状态工具中选择注册的 ClaimType 与验收政策，平台校验；初始 NLU 只提供候选，最终由同一 ReAct 按需细化。

### P0-3　成功细看被误写成强否定记忆

`VisualWorkingMemoryProcessor.sync_working_set()` 对任何满足以下条件的记录：

```text
partition=inspected
semantic_status=succeeded
record_status=committed
```

都创建 `NegativeMemorySpan(negative_ready=True)`；[visual_working_memory.py:396-409](../../src/panoptes/agent/harness/visual_working_memory.py#L396-L409)。

本地仅含一条普通成功观察的探针也得到 `negative_ready=True`。

**影响**：看过不等于能排除；2fps、局部 ROI、遮挡、小目标和不同命题的检测能力完全不同。该标记会被注入模型上下文，可能诱导模型把“看过”误当“已经可以排除”，从而减少本必要的复查。权威 StopPolicy 对 `negative` Claim 仍会重新执行 CoverageCube 否定评估，因此这里首先污染的是**模型提示与资源分配**，不能简单说成最终停止门被直接绕过，也没有代码证明它会硬性阻止所有复查。

同时，`_on_observation_accepted` 对每条观察默认 `pin=True`；[runtime.py:1395-1408](../../src/panoptes/agent/session/runtime.py#L1395-L1408)。这意味着“高证据钉扎”尚未按证据等级筛选，长会话可能出现指针与上下文持续增长。

**必须先做**：NegativeMemorySpan 只能来自真正通过 `CoverageCube.assess_negative` 的、绑定 question/ROI/modality/detection-power 的否定评估。普通成功观察只能进入 coverage，不得自动成为负记忆；pin 应按 Claim/假设/边界/用户引用选择性保留。增加“正样本存在、不同问题、不同 ROI、稀疏采样、遮挡”反例。

### P0-4　复核评分输入预写“正确”，严格质量门不能作为独立证据

`review_turn_evidence_graph()` 构造 `ScoreInput` 时写死：

- `run_status="completed"`
- `answer_correctness="correct"`
- `final_decision="answered"`
- `semantic_correct=True`
- `delivery_complete=True`

见 [graph_builder.py:786-807](../../src/panoptes/agent/session/graph_builder.py#L786-L807)。

**影响**：这是占位脚手架伪造评测输入，污染 `strict_gate` 与后续质量审计。当前 Claim 晋升主要依据实际 `verify_claim/apply_verification` 结果，且 `required_subgoals_closed=False` 本身就会使 strict success 不可达，因此不能把它说成“当前错误 Claim 会因此直接 answered”。但这份 strict score 绝不能拿来证明答案正确或用于认证。

**必须先做**：生产内容复核与任务严格评分拆开。生产复核只消费真实验证结果；`ScoreInput` 只在评测链拥有真实 run、真实 Claim、真实验证结果与真实 GT（若适用）时生成。没有可裁决事实时不输出 strict gate，不把布尔字段填成 unknown，更不预写 correct。

### P0-5　完成门的运行中语义与最终 StopPolicy 不一致，预算分支还默认永真

- `_live_completion_evaluator` 在无证据时拦截，但已有证据后，除少数否证/重入情况外可直接返回 `answered`；[runtime.py:1412-1477](../../src/panoptes/agent/session/runtime.py#L1412-L1477)。
- 完整 StopPolicy 要等 ReAct 返回后由 service 执行；[service.py:1384-1402](../../src/panoptes/agent/session/service.py#L1384-L1402)。
- CompletionRail 预算回调调用 `self.working_set.budget_ledger.can_afford_model_call()`；[runtime.py:1606-1617](../../src/panoptes/agent/session/runtime.py#L1606-L1617)。但 WorkingSet 的该字段是 `dict`；[state.py:598-600](../../src/panoptes/agent/session/state.py#L598-L600)，所以通常走 `else True`。
- 实际 BudgetLedger 已在 `self.invocations.ledger` / `self.observations.ledger` 可用，应使用同一对象，而不是字典投影。

**影响**：本地测试能证明 steering hook 存在，但不能证明“所有未复核命题都被完整 StopPolicy 拦到复核通过”，也不能保证预算耗尽时正确停止。

### P0-6　子代理 Rail 没有进入生产装配

Session 生产装配是：

```python
rails = (planning_rail, skill_rail, completion_rail)
```

见 [runtime.py:1593-1621](../../src/panoptes/agent/session/runtime.py#L1593-L1621)。

`SubagentRail` 虽定义 lease/merge helper，但在 `src` 中除自身定义外没有生产调用者；[subagent_rail.py:35-195](../../src/panoptes/agent/harness/rails/subagent_rail.py#L35-L195)。集成测试直接调用 helper 不等于 openjiuwen 主循环可自主派生子代理。

**影响**：不能宣称“子代理协同已经生产可用”，更不能把它当成多机位联合调查完成证据。

### P0-7　统一 Session 首个模型调用前没有真正的全时长 L0 preflight

当前 `core.handle_turn` 从合同/会话创建直接进入 ReAct；[core.py:2178-2385](../../src/panoptes/agent/core.py#L2178-L2385)。Session 内只有工具被调用后才产生 motion/index/coverage，未见在首个 producer 模型调用前强制执行的全时长免费信号 preflight。

**影响**：通用聊天路径仍可能“先问模型，再由模型决定要不要看”，而不是“先有全片免费目录，再分配注意力”。这既不符合用户提出的预处理减少重复计算，也无法保证宪法 L0 全覆盖在通用链路上成立。

**必须补的三层预处理**：

1. 同步轻量 preflight：实测时基、完整时长免费信号、镜头、画质、音轨、粗运动目录；
2. 按需增量 BUILD：当前问题需要检测/跟踪/OCR/ASR/向量时再算相应窗口与 ROI；
3. 后台深化：首问后继续建可复用目录，后续追问读取 ready 部分，缺目录明确 queued/building/blocked。

---

## 6. 045 Wing A：接口落地不等于开放感知已经交付

### 6.1 开放指称：默认是 fail-closed 适配器，生产没有真实后端

`OpenReferringProvider` 是否可用完全取决于注入 `backend_fn`；[open_referring.py:38-64](../../src/panoptes/providers/open_referring.py#L38-L64)。生产 `refer_window` 未注入 Provider，因此默认返回 `referring_expression_unavailable`；[agent_runtime.py:2268-2309](../../src/panoptes/agent/agent_runtime.py#L2268-L2309)。

同时，生产工具签名只有 `query/start_s/end_s/video_id`，没有规格中的 reference crop 输入。

**正确表述**：开放指称的 ABI、输出结构与失败语义已落地；默认环境没有开放词汇定位能力。

### 6.2 ReID：生产路径目前没有 crop，且两个窗口被写成同一个

生产调用：

```python
reid_tool.reid_compare(None, None, ...)
```

见 [agent_runtime.py:2313-2330](../../src/panoptes/agent/agent_runtime.py#L2313-L2330)。

当前生产没有传 embeddings、crops 或自定义 Provider；默认视觉 backbone 在缺少现成 embedding 时通过 `item.get("crops")` 做提取；[open_reid.py:101-113](../../src/panoptes/providers/open_reid.py#L101-L113)、[open_reid.py:130-143](../../src/panoptes/providers/open_reid.py#L130-L143)。因此这条默认生产路径没有真实提取输入，不能工作；单测中显式注入 embeddings/embed_fn 的成功不能证明生产可用。这里不泛化为“所有 Provider 在任何接入方式下都必须由本工具传 crop”。

此外，subject/object window 都由同一个 `start_s/end_s` 构造；[agent_runtime.py:2324-2329](../../src/panoptes/agent/agent_runtime.py#L2324-L2329)。同源窗口重叠会使候选状态变成 `below_threshold`；[reid.py:120-143](../../src/panoptes/agent/tools/reid.py#L120-L143)。

**正确表述**：ReID 数学比较和候选契约存在；生产实体关联链尚未打通。

### 6.3 `interact_attribute` 是显式轨迹对的几何/关系投影，不是自主行为者识别

工具要求调用者先给 `subject_track_id/object_track_id` 和 predicate；[interaction.py:72-84](../../src/panoptes/agent/tools/interaction.py#L72-L84)。关系方向由 predicate 决定，非遮挡候选分数固定为未校准 `0.78`；[interaction.py:246-274](../../src/panoptes/agent/tools/interaction.py#L246-L274)。

**它不能证明系统从视频里发现了“谁拿了包”。**可保留为几何测量候选工具，但真实人—物持有/交接需要前后状态、接触/遮挡、共动、转移边界和竞争行为者证据。

### 6.4 `segment_mask` 空 prompts 时会用默认假框，违反“必须显式提示”的工具边界

工具说明要求 explicit ROI/tracklet prompts；[specs.py:437-447](../../src/panoptes/agent/harness/specs.py#L437-L447)。实现却在空 prompts 时使用 `[10,10,64,64]` 默认框；[mask.py:133-148](../../src/panoptes/agent/tools/mask.py#L133-L148)。

**正确改法**：无有效 prompt 直接返回 `target_prompt_required`，不得分割一个与用户目标无关的默认区域。

### 6.5 EntityRegistry 仍是主链明确缺口

043 T186 未勾，原因写得准确：EntityRegistry 在 WorkingSet 没有归属，且实体图需要真实几何，模型不得凭空造框；[043 tasks:298](../../specs/043-unified-investigation-session/tasks.md#L298)。

这意味着“看 → 测 → 追 → 归因”中的“追”和“归因”仍未形成完整生产闭环。

---

## 7. 证据与复核：从形式完整走向语义可信还差三层

### 7.1 Claim 仍是结束后拆句回绑，而非调查中增量形成

`_decompose_propositions()` 先拆最终回答，再按时间锚点、词汇重叠匹配 Observation；找不到匹配时绑定全部 supporting observations；[graph_builder.py:278-343](../../src/panoptes/agent/session/graph_builder.py#L278-L343)。

风险：

- 一个回答中的时间、行为者、因果、限制说明仍可能共享错误 ClaimType；
- 词汇重叠不是证据支持；
- fallback 到全部观测会制造“形式上引用齐全、语义上支持不明”的 Claim；
- 超过 6 个命题后尾部被合并，无法独立验证。

**目标应是**：工具观察发生后，模型通过 `claim.propose` 明确 statement/scope/evidence/counter-evidence，平台验证后形成 Claim；最终回答只消费可交付 Claim，原文只作为候选输入。

### 7.2 默认所有 Claim 都要求独立复核，可能把简单任务系统性推向 unknown

默认 `independent_verification_required=True`；[core.py:1466-1473](../../src/panoptes/agent/core.py#L1466-L1473)。`adjudicate_candidate` 又要求四层全部 performed 才生成 revised Claim；[review_adjudication.py:287-296](../../src/panoptes/agent/session/review_adjudication.py#L287-L296)。

昨天“政策不一致”已修成一致，但现在走向了另一个极端：**所有普通描述也与高风险事件一样要求独立层。**

Claude Code 不会在每次 Read 后跑完整测试套件。视频侧也应按 Claim 风险与类型分级：

| Claim 类型 | 建议验证 |
|---|---|
| 普通场景/局部属性 | formal + 实际内容复核；按需要 reasoning |
| 时间/关系/计数/动作归因 | 加命题分面、测量与覆盖检查 |
| 强因果/跨源关联/高风险事件 | 加真正独立证据、不同方法或人工复核 |
| no-verifier 消融 | 只关闭指定层，其他缺口显式降级 |

“不同 model_id”可以作为一种复核独立性证据，但不等于独立视频证据，也不自动证明回答正确。

### 7.3 成本可能按“问题 × 命题 × 复核层”放大

图构建最多 6 个命题，并对每个 required question 生成命题；[graph_builder.py:394-475](../../src/panoptes/agent/session/graph_builder.py#L394-L475)。每个 Claim 再执行多层复核。

如果不在此阶段做风险分层与预算统一，复杂问题很容易出现：

```text
ReAct 外层模型调用
+ 每个观察窗口的 VLM
+ 每个问题的多个命题
+ 每个命题的多层 reviewer
+ 复核失败后的重入
```

这与 Claude Code 的简单任务不绕路、复杂任务按反馈升级背道而驰，也会让真实成本不可经营。

### 7.4 测量口径仍未真正收口

生产 `measure_gap_window` 仍明确返回 `method="bbox_gap_pixel_heuristic"`，并把同一方法写入 Measurement；[agent_runtime.py:2203-2258](../../src/panoptes/agent/agent_runtime.py#L2203-L2258)。032 T068 仍要求换用 `gap_scan.v1` 真引擎；[032 tasks:160](../../specs/032-analyst-agent-core/tasks.md#L160)。

因此，新增掩码与交互工具不能被说成“L4 测量已经统一”。像素框间隙可以用于局部候选，但未标定、遮挡和框重叠都可能导致 0，不能当物理接触结论。下一阶段必须让一个测量概念只有一个生产口径，并记录方法、有效性、ROI、目标对和适用范围。

---

## 8. Dynamic Workflow：什么是真动态，什么还只是动态外观

### 8.1 当前六层判定

| 层 | 当前状态 | 判断 |
|---|---|---|
| D1 单轮工具循环 | 模型根据工具结果选下一工具和窗口 | **真实成立** |
| D2 计划修订 | 有状态工具与 PlanningRail 提示；旧目标仍会覆盖，动态子问题政策错误 | **部分成立，未真实验收** |
| D3 假设分叉/回退 | 可新增竞争假设、支持/否证；PlanningRail 给提示 | **机制有，真实策略未证** |
| D4 证据驱动资源分配 | 有覆盖缺口、motion/ROI；负记忆存在 P0 语义错误 | **部分且可能被污染** |
| D5 跨轮接续 | WorkingSet/EvidenceUnit 有基础；换视频 scope、目标覆盖、实体缺口仍在 | **未闭环** |
| D6 失败自适应 | 工具失败可降级、复核后可重入；预算与 worker 接管不完整 | **部分成立** |

本地 `test_dynamic_workflow_backtrack` 的 HTTP 模型按 `call_idx/_tool_step` 预设 scan→detect→回答；[test_dynamic_workflow_backtrack.py:167-210](../../tests/integration/test_dynamic_workflow_backtrack.py#L167-L210)。后续断言主要验证 steering、prompt、folding 和 rail event 存在；[同文件:435-480](../../tests/integration/test_dynamic_workflow_backtrack.py#L435-L480)。

**它证明控制面 hook 真的运行，不证明不同观察会让真实模型合理改道。**

### 8.2 动态性的唯一硬验收应是反事实行为

同一初始问题，注入不同观察后，必须出现合理且可解释的差异：

1. 包在 42 秒消失 → 下一动作转向 42 秒前倒追，而非继续正序全扫；
2. 主假设被否 → 备选假设成为资源分配中心；
3. 复核拒绝 → 对应 Claim/问题重开并产生新取证，而非只改外层状态；
4. 工具不可用 → 换方法或 Provider，降低覆盖与措辞；
5. A 路新证据 → 改变 B 路下一动作；
6. 连续无新增证据 → 回粗、换法或诚实 partial，不空转；
7. 每次计划变化都引用触发它的 observation/state revision；
8. 与同模型同预算 dense 基线相比，动态策略确实有质量—成本收益。

### 8.3 推荐的目标模型：一个语义决策面，多个受管执行器

```text
持久 CaseState / MediaCatalog
          ↓ bounded GapView
未闭合问题 / 假设 / 实体 / Claim / 覆盖 / 预算 / 交付
          ↓
同一个 openjiuwen ReAct
选择 call_tool / revise_scratchpad / propose_claim / propose_stop
          ↓
确定性准入：scope / schema / 权限 / 预算 / 版本 / 幂等
          ↓
ToolInvocation（planned ≠ approved ≠ executed）
          ↓
同步工具或异步确定性执行器
          ↓
StateDelta：Observation + Measurement + Coverage + ActualCost + 语义原话
          ↓
Reducer：更新实体/假设/问题/Claim，传播反证与撤回
          ↓
新的 bounded InvestigationView + progress/no-progress
          ↓
继续、换窗、换法、回退、复核或诚实停止
```

**DAG 只是 scratchpad**：可新增、拆分、闭合、重开、撤回；不得用 topological sort 决定调查顺序。P0–P6、统计、监测、电影 BUILD 可以有确定性执行 DAG，但它们不拥有第二语义 Planner、预算或回答面。

### 8.4 每次工具响应都应返回 bounded InvestigationView

当前 `_tool_response` 返回 observation、coverage、cost、progress 和 revision；[runtime.py:1126-1173](../../src/panoptes/agent/session/runtime.py#L1126-L1173)，但不直接返回完整的问题/假设/实体/Claim 缺口。PlanningRail 在下一次模型调用前提供部分投影是进步，但仍主要是 ID 和缺口数量；[planning_rail.py:168-189](../../src/panoptes/agent/harness/rails/planning_rail.py#L168-L189)。

建议每次响应附带一个有界视图：

```json
{
  "revision": 17,
  "active_questions": [{"id":"q_2","status":"investigating","acceptance":"..."}],
  "hypotheses": [{"id":"hyp_1","status":"falsified","next_actions":["..."]}],
  "entity_updates": [{"id":"ent_4","state":"holder_unknown -> candidate_holder"}],
  "claim_updates": [{"id":"clm_2","status":"review_rejected","reason":"..."}],
  "evidence_gaps": [{"question_id":"q_2","kind":"entity|time|verification"}],
  "delivery_gaps": [],
  "budget": {}
}
```

完整历史通过 ref 读取，不把大 JSON 塞回模型。

---

## 9. 对标 Claude Code：真正该学什么，不能机械类比什么

| Claude Code 机制 | 视频侧正确对应 | 当前差距 |
|---|---|---|
| 常驻主循环 | CaseState→模型动作→工具→StateDelta→下一动作 | D1 有；调查级状态闭环未稳 |
| Read/Grep/Glob | scan/detect/locate/read artifact | 工具有，但模型 ABI 过重、真实 I/O 仍有断点 |
| 项目记忆 | 实体、时间线、已看/未看、反证、Claim 版本 | 负记忆语义错误，实体台账未接 |
| Plan/todo | 可修订 AND/OR 问题草稿 | 新问题覆盖旧目标，图政策不完整 |
| 上下文压缩 | 保留证据指针的折叠与按需 recall | 有本地机制；所有观察默认 pin、负记忆错误、真实长程未验 |
| 测试与 diff | 确定性测量、引用解析、反例、独立 GT、内容复核 | VLM 再看一遍不是测试；043 自有独立人工 GT 未采集/冻结，MINERVA 外部标注题表已有但无完整运行与对照成绩 |
| 权限确认 | 同一 ToolInvocation 哈希确认并执行 | pending 确认到后台执行的完整链未收口 |
| 子代理 | 独立窗口/素材/假设的受限并行 | Rail 未生产装配，子证据不天然独立 |
| 取消恢复 | journal、lease、checkpoint、迟到隔离 | 机制较强；worker 真接管与同步调用中断未闭合 |
| 换仓库仍有效 | 换视频/领域只换 Pack/Provider/评测 | 没有第二领域独立质量证据 |
| 端到端完成工作 | 从提问到证据包/裁片/报告/可回放交付 | 垂直报告强，通用调查交付未验收 |

最重要的非类比点：**代码文件是持久、精确、可寻址的；视频观察是有损采样、方法相关、可能遮挡和断轨的。**所以视频 Agent 比 Coding Agent 更依赖检测能力、时间不确定性、实体同一性和否定证据强度，不能只复制 ReAct 外壳。

另一个根本差距是模型策略：Claude Code 的底层模型经过大量代码与工具使用任务优化。通用 VLM 不会因为套上 Rails 就自动获得调查智能。需要保留 DecisionRecord（state_view_ref、candidate actions、实际选择、实际增益、下一步 revision），用于提示优化、离线策略学习或蒸馏；先证明策略价值，再谈训练。

---

## 10. 当前未开发完的工作清单

### 10.1 043：33 项未勾，按主链重新分组

当前权威状态：154/187；[043 tasks:12](../../specs/043-unified-investigation-session/tasks.md#L12)。

| 组 | 任务 | 当前意义 |
|---|---|---|
| 真实 parity / cutover | T005、T064、T179 | 还不能证明旧/新同指纹结果一致，不能 session-only 认证 |
| 独立 GT | T039–T042、T044 | 80 例与 54 双标仍未采集/冻结 |
| 真实复用与复核 | T103、T115 | 20 个复用案例、真实内容复核与成本未验 |
| 长视频 | T116–T119 | 10 个 30–60 分钟任务、BUILD/QUERY、跨块实体未做 |
| 多源 | T125–T127 | 时钟/拓扑/失败父级、10 个非副本任务未做 |
| 音频 | T135–T137 | 真实 ASR、成本曲线与联合验收未做 |
| 领域复制 | T145、T148 | 交通 compound parity、第二时序领域试点未做 |
| 生产与发布 | T154、T155、T157–T160、T162、T163、T165 | 全量 integration、浏览器、真实回归、质量评分、canary、干净环境与发布裁决 |
| 统计可达性 | T177 | n=30 即使 0 错也无法支撑错误确认率≤5%的 95% 上界 |
| 实体主链 | T186 | EntityRegistry 与真实几何/计数语义未接 |

注意：T172–T176、T178、T180–T185、T187 已在最新任务中勾选，不能继续沿用昨天的开放列表。

### 10.2 045：45/45 是代码/机制任务完成，仍缺以下真实工作

- 真实开放指称后端与 reference crop；
- ReID 实际 crop 提取、跨窗参数与校准评测；
- 真正人—物状态变化与行为者归因；
- 无默认假框的真实 prompt 掩码；
- SubagentRail 生产装配与父子预算/恢复；
- 真实云端三层/三臂消融；
- 独立 GT 与反事实动态评测；
- 本报告列出的负记忆、预算、scope、Claim 类型等语义修复。

### 10.3 042：11/53，只有数据侧与边界，完整评测为 0

- MINERVA 已有 1269 题规范化、66 题/22 视频选集与本地素材；[042 tasks:141-170](../../specs/042-eval-external-anchor/tasks.md#L141-L170)。
- `validation.md` 尚不存在；判分器、runner、报告和 66 题真实运行仍待做；[042 tasks:166-173](../../specs/042-eval-external-anchor/tasks.md#L166-L173)。
- TempCompass 主体判分与运行器仍未实现。
- 不能出现任何 MINERVA 成绩数字。

### 10.4 044：44/45，真实 VLX-VR 仍 BLOCKED

152 项离线测试通过是良好评测资产；真实调用缺 endpoint、轮换凭证、预算、素材批准、临时存储与 L0 attestation；[044 validation:82-91](../../specs/044-benchmark-vlx-harness/validation.md#L82-L91)。它不应占用当前主链资源，也不能证明双方质量优势。**当前 044 spec 与 `src/panoptes/eval/benchmark/` 仍以未跟踪文件存在，且其 runner 触发了上述 secrets 单测失败，不能按已发布、已验收能力计算。**

### 10.5 032/033：不要按旧架构再实现一遍

- 032 保留 60 个未勾，但大量已标 `SUPERSEDED/ABSORBED`；[032 tasks:11](../../specs/032-analyst-agent-core/tasks.md#L11)。
- 真正需要独立核对的是：真实复用测试、压缩效果、向量召回、真实 track、`gap_scan.v1`、预算/UI、作业取消重启、worker 启动恢复、冲突学习队列。
- 033 当前未勾 T129、T131、T132、T138、T142，分别是 30 分钟目录基准、抽检、迁移登记、FR 追溯和旧任务裁定；[033 tasks:272-288](../../specs/033-agent-capability-system/tasks.md#L272-L288)。

### 10.6 其他规格不要混成当前主任务

- 017 在线运行时后端未动，继续冻结；
- 040 电影支线不阻塞通用内核，也不构成通用电影理解准确率证据；
- 030 Playbook 不得成为第二 Planner；
- 012 的旧未勾评测应迁移到 043/042，不重启旧 ReasoningController；
- 016 任务虽全勾，真实长视频、GT 与真实模型消融仍未完成；[016 validation:157-206](../../specs/016-video-agent-superpod/validation.md#L157-L206)。

---

## 11. 重排后的下一步计划

总原则：**冻结新 spec、新 Rail、新场景包、新专用 pipeline、新 Planner 和新 UI；先修语义，再跑真实最小闭环；开放 Provider 与独立评测并行，长时多源后置。**

### Phase 0｜立即 2–3 天：真实性与发布止损

1. 修 scope 串视频、目标覆盖、未知 question ID 猜绑定、一次性交付污染。
2. 修动态子问题非法 `answer` ClaimType，建立注册类型与政策校验。
3. 修普通观察自动 `negative_ready=True`；增加五类反例。
4. 删除复核 ScoreInput 的预写 correct/semantic_correct。
5. CompletionRail 使用真实 BudgetLedger 与统一 StopPolicy 投影，不再字典上找方法并默认 True。
6. `segment_mask` 空 prompt 改明确拒绝；SubagentRail 从“已完成”表述降为未生产装配。
7. 045 全翼标为实验能力。若要做生产发布决策，在真实消融前将缺省回退 `baseline_no_rails`，`wing_ab_full` 仅显式实验开启；研究演示可保留但不得宣称认证。
8. 同步 045 spec“代码未动”、AGENTS 缺 045、validation 与当前 HEAD；ruff 三个 F841 清理。
9. 将 Subagent、ReID 实际 I/O、负记忆语义、动态 ClaimType 加入生产接线/反例门，不能只查符号名称。

**退出门**：本报告 P0 探针全部变反绿；默认生产、规格与 validation 一致；没有“45/45 所以开放感知完成”的表述。

### Phase 1｜第 1–2 周：最小语义垂直切片

1. 简化模型 ABI：模型只给业务参数、可选 question/hypothesis 引用与简短 why；平台推导成本、覆盖、幂等、权限和 Trace。双语展示由平台生成，不要求模型每次重复。
2. 新增 `claim.propose`，在调查过程中形成具体命题与证据绑定；旧拆句 builder 只用于 legacy replay。
3. 每次工具响应返回 bounded InvestigationView，包含问题、假设、实体、Claim、覆盖和交付缺口。
4. 完成风险分层 ReviewProfile，不再默认所有 Claim 四层+第二模型。
5. 正文只消费通过政策的 Claim 与明确 unknown/partial，不直接消费 Harness 原文。
6. ReAct 外层、工具内 VLM、reviewer、交付模型统一事前预算与 041 实际成本；墙钟只保留一个生命周期。
7. 接入同步 L0 preflight 与 MediaCatalog，再让模型选择按需 BUILD。
8. T186：感知几何→tracklet→EntityRegistry→EntityGraph，检测数/轨迹数/候选实体/唯一实体分离。

**退出门**：

- 简单问题可 answered，复杂问题可 partial/unknown；
- 换视频不继承旧 scope，新问题不覆盖旧问题；
- 两条 Claim 可分别通过、拒绝和重开；
- 正样本不再产生负记忆；
- 同一初始问题注入两种观察，下一动作不同且理由指向对应 observation revision；
- 一条真实模型运行保存完整 041、媒体 hash、模型 ID、全部 attempts 与成本。

### Phase 2E｜与 Phase 1 并行，2–6 周：小而可信的独立尺子

1. 先实现 MINERVA 最小 scorer、逐题记录、失败保留与 replay，不先追求 042 全 53 项。
2. 先跑 12 个覆盖三类题型和三档时长的 pilot；再扩 66 题。
3. 同模型同预算比较 single-frame / uniform / dense-full-clip / fixed-window / Agent；随后补 no-memory/no-index/no-verifier 与 Rails 三臂。
4. 选项 shuffle，失败、超时、路由错误和拒答都进分母。
5. 独立自有 GT 先做 20 例双标，覆盖时间/状态、持有交接、重复动作归因、假前提/硬负/遮挡/多实例；再扩 80/54。
6. 结果七分类：完整正确、部分正确、合理拒答、错误拒答、错误答案、错误确认、证据对但推理错。
7. 保留所有 attempts、原始模型输出、媒体 hash、git revision、成本与失败，不生成自产 gold。

**退出门**：有第一份 Agent vs 最强简单基线的逐题答案×证据×成本报告，哪怕结论是 Agent 不如 dense。若不优于基线，删除或简化复杂控制面，不继续加机制。

### Phase 2｜第 3–8 周：对象级推理与真实 Provider

1. 只根据失败最多的一类优先补 Provider：通常是开放指称或人—物关系，不同时上全部 ReID/SAM/pose/ASR。
2. 开放指称接真实后端与 reference crop；记录权重、IoU、硬负与无匹配。
3. ReID 从真实 tracklet crop 提取，subject/object 使用各自窗口；只做候选，不做身份确认。
4. 人—物关系建立前态→接触/持有→遮挡→交接→后态与竞争行为者，不把请求 predicate 当观察结果。
5. tracklet 跨块连续性和断裂保留，ReID 只作候选。
6. 派生产物缓存按内容/时基/Provider/参数/权重/问题与判据分代；三轮追问比较正确性和成本。
7. 记录 DecisionRecord，比较模型策略、固定策略和最强 dense 基线。
8. 收口 `gap_scan.v1` 等测量唯一口径，清理生产 heuristic/多套并存；检测器类别表与工具描述同源。

**退出门**：时间/状态、持有交接、重复动作归因三类独立开发集成立；动态反事实全过；策略有明确增益或诚实得出当前不值得用 Agent。

### Phase 3｜第 6–12 周：可持续产品化

- 10–15 分钟真实素材与三轮追问，先做状态压力，不宣称 30–60 分钟通用能力；
- resume 由 worker 真接管；取消、重启、迟到、版本变化不重复计费、不污染状态；
- pending ToolInvocation→同参数 hash 确认→approved revision→后台执行→同 Session 回写；
- 增量 Trace projection，做 1K/10K/100K 事件压力测试，消除每工具全量 replay 的近似 O(N²) 风险；[runtime.py:277-297](../../src/panoptes/agent/session/runtime.py#L277-L297)；
- 完成 T005/T179 REAL_RUN parity 与 T177 统计可达性，再决定 canary/cutover；
- 只有独立支路确有助益时才装配 SubagentRail；
- 完成真实浏览器与交付物验收。

### Phase 4｜证据后再扩张：约 3–18 个月

按顺序推进：

1. 30–60 分钟真实调查；
2. 非副本多机位与父级证据驱动重规划；
3. 真实 ASR 与音视关联；
4. 交通 certified compound skill；
5. 第二个非交通时序领域，只加 Pack/Provider/评测；
6. 017 在线值守；
7. 医疗、公共治安等高风险领域最后，另做合规与人审 SOP。

每一层都需要独立 GT、成本曲线、负样本和回滚，不继承单视频结论。

---

## 12. 以后用什么指标判断“像不像 Claude Code”

不要再用 spec 数、任务勾选率、工具数量、库文件数或测试数衡量。至少看八组：

1. **任务结果**：完整正确、部分正确、合理/错误拒答、错误答案、错误确认；
2. **证据有效性**：引用可访问率、实际内容支持率、逐 Claim 政策满足率、测量有效率；
3. **覆盖诚实**：声明与实际帧点/ROI/模态一致率、未声明空洞、错误强否定；
4. **动态策略**：观察依赖率、错定位恢复@2、改判延迟、无效/重复动作率、反证后资源转向率；
5. **停止质量**：可完成 answered recall、answered 中门禁真满足率、partial 忠实度、永久 investigating 率；
6. **记忆与成本**：同题/追问质量保持下的模型/CPU/解码节省、错误复用率、撤回传播率；
7. **扩展性**：事件量墙钟与内存、长会话是否增量、取消恢复一致性；
8. **相对价值**：Agent vs 最强简单基线的严格成功率、错误自信、token/墙钟/人审分钟数。

**如果动态 Agent 不能在同模型、同预算、同独立复核下稳定优于最强简单基线，就不应为了“像 Claude Code”而保留复杂控制面。**

---

## 13. 明确保留、修复、降级与冻结

### 保留

- 统一 Session、ToolInvocation、041 Trace、WorkingSet 与迟到隔离；
- 视频取证工具、确定性测量、证据三元组与覆盖声明；
- 复核后重入、正文 reconciliation、EvidenceUnit answered 门；
- 问题/假设状态工具与 Rails 的“投影而非选择”方向；
- 交通等垂直管线作为受管 compound executor，而非第二 Planner。

### 立即修复

- scope/问题身份/动态 ClaimType；
- 负记忆、ScoreInput、CompletionRail 预算；
- ReID crop/窗口、mask 空 prompt、Subagent 装配与真实 Provider I/O；
- 同步 L0 preflight、统一预算与 worker 接管；
- 文档/规格/验证漂移和 ruff 红门。

### 降级为实验而非生产认证

- 045 全翼；
- 四层独立复核；
- 开放指称/ReID/交互/掩码；
- Visual Working Memory；
- 本地 HTTP 三臂消融。

### 冻结

- 新 spec、新 Rail、新 Planner、新 run store；
- 新场景包、专用 pipeline、新 UI、跨行业承诺；
- 30–60 分钟、多机位、ASR、在线与医疗扩张，直到 G2 独立质量过门。

---

## 14. 当前允许与禁止的对外表述

### 可以说

> 平台已具备真实 openjiuwen 工具调查循环、统一 InvestigationSession、类型化证据与覆盖、四层复核及复核后重入的本地机制；045 进一步加入动态 Rails、视觉工作记忆和开放感知 ABI。聚焦的 23 项本地机制测试已通过。当前正在修复问题身份、实体与记忆语义，并补真实开放 Provider、独立 GT 和真实模型对照。

### 不应说

- “已经是视频分析领域的 Claude Code”；
- “动态工作流/子代理/开放感知已生产验证”；
- “四层复核证明答案正确”；
- “45/45 说明 045 已完成”；
- “长视频、多机位、电影理解、跨域能力已经验证”；
- “本地 HTTP 三臂消融证明质量或成本收益”；
- “装一个 Pack 就能进入新行业”；
- 任何无独立 GT 的准确率、召回率或错误确认率数字。

---

## 最后一句判断

**你们现在离目标最近的路线，不是再证明“系统里什么都有”，而是第一次证明：**

> **在一段真实视频上，模型看见异常后形成或否定假设，确实改变下一步；随后追到正确实体和时刻，复核后改判，交付可回放结果；并且在独立任务上比最强简单抽帧基线更可靠、更划算。**

这条链成立之前，**规格完成度不是能力完成度，hook 运行不是动态智能，Provider ABI 不是开放感知，模型复核不是独立真值。**
