# 视频领域 Claude Code：语义主链与 Dynamic Workflow 深度审计（第四轮增补）

> 日期：2026-11-17  
> 基线：HEAD `88d3de9`；043 为 **145/182**（由 `check_session_status.py --check` 实测）  
> 接续：[11-16 初审](./VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md)、[11-17 二审](./VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-17.md)、[第三轮差距分析](./VIDEO-CLAUDE-CODE-GAP-ANALYSIS-2026-11-17.md)  
> 方法：只读代码审计、规格/验证交叉核对、独立只读复审、纯本地探针与 scoped tests。**不重跑付费网关，不新造准确率。**  
> 本文重点不是重复“库有了但没接线”，而是回答三个更具体的问题：**线上语义状态是否真的闭合、动态工作流是否真的由观察驱动、下一步应该先做什么。**

---

## 0. 执行摘要

### 0.1 当前最准确的定位

> **项目已经具备真实的 openjiuwen 工具调查雏形和统一 InvestigationSession 外壳；M1“工具增强的视频观察”成立，M2“持续调查”已有大量机制资产，但生产语义闭环尚未成立；M3“可靠单视频深度推理”仍未建立，且质量为 UNMEASURED。**

不能再用“平台零件完成度 80%”推导“视频版 Claude Code 也完成了 80%”。Claude Code 的核心不是 ReAct 和工具数量，而是：

1. 模型根据工作环境反馈持续改变行动；
2. 工作状态可寻址、可压缩、可恢复；
3. 修改能被测试、diff 和权限系统验证；
4. 简单任务不绕路，复杂任务能拆解、回退、并行和正确停止；
5. 换一个代码仓库仍然有效。

对应到视频，本项目已经做好了不少 **工具、证据规范、预算、恢复和垂直产物**；当前真正缺的是中间三项：**动态语义状态、对象级调查策略、独立任务正确性。**

### 0.2 比昨天更重要的新判断

**不能直接按原计划“先接 T172 四层复核，然后让 answered 变可达”。** 当前至少还有以下复核/闭环前置问题：

1. 所有视频问题都初始化为 `scene_attribute`，没有按计数、交接、因果、否定等命题生成证据政策；
2. 当前生产证据图是“整段最终回答 → 一个 Claim → 挂上全部观测”，不是逐断言证据图；
3. 视觉工具产生的 VLM 描述没有完整进入 typed Observation，图中更接近“帧采集记录”，而不是“语义观察记录”；
4. ReAct 每次工具响应不回传最新的实体、假设、问题状态，观察无法可靠驱动调查级重规划；
5. 覆盖还原把每个 `source_frame` 写成 `None`，严格否定门会继续被 `source_frame_unverified` 阻断；
6. `adjudicate_candidate` 强制四层全部执行且要求独立复核，与默认 ClaimPolicy 的“独立复核非必需”不一致，直接接线仍可能无法合法结案；
7. StopPolicy 目前主要改变外层状态，Harness 原文仍可直接进入回答，门禁并未真正约束正文；
8. 用户侧覆盖投影与 typed CoverageCube 脱节，实际看过也可能显示 0 帧或全片未看；
9. ReAct 外层模型调用和 read 类 VLM 工具没有统一进入事前预算闸，账本并非单一事实源；
10. 未复核回答可自动写成 `approval_status=approved` 的长期 EvidenceUnit 并在下一轮直接复用。

因此正确的施工顺序应改为：

> **先修会话范围与语义图 → 回传调查状态并简化模型 ABI → 按 ClaimPolicy 接复核 → 再谈 answered、cutover 和独立质量。**

### 0.3 距离不是百分比，而是四道门

| 门 | 含义 | 当前判定 |
|---|---|---|
| G1 工具观察 | 模型能自主选窗、粗看/细看/检测/OCR/测量 | **基本通过，仍需真实契约硬化** |
| G2 调查闭环 | 能拆问题、持假设、追实体、改判、复核、合法结案 | **未通过；动态性主要停留在选窗和工具** |
| G3 独立质量 | 在独立任务上优于最强简单基线，且成本可接受 | **UNMEASURED；没有完整对照成绩** |
| G4 通用扩展 | 长时、多机位、音频和跨领域仍有质量—成本优势 | **未通过；主要为库和离线机制** |

**当前仍在 G2 前半段。** 距离“视频版 Claude Code”最近的一步不是加场景包，而是先让一次真实调查能够正确地改变方向并合法结案。

---

## 1. 昨日以后有哪些真实进展

### 1.1 主执行面与可复现性确实改善了

- T170：默认单视频聊天由 `SessionRuntimeAdapter` 组合根执行，未装配时显式 `capability_gap`，不再静默回退旧 ReAct；[agent_runtime.py:482-545](../../src/panoptes/agent/agent_runtime.py#L482-L545)、[core.py:2095-2134](../../src/panoptes/agent/core.py#L2095-L2134)。
- T171：首轮 required 节点不再重复创建；默认路径开始生成 typed EvidenceGraph，并能给出 `body_claim_missing` 等精确原因；[graph_builder.py:164-276](../../src/panoptes/agent/session/graph_builder.py#L164-L276)。
- T180：复核裁判支持真实多模态输入，读不到内容不再伪装成已复核。
- T181：工具可以把类型化 CoverageObservation 和源观测写回会话；[runtime.py:395-460](../../src/panoptes/agent/session/runtime.py#L395-L460)。
- T182：真实 MINERVA 冒烟抓出模型估算、覆盖意图和问题身份三类契约错误；修复前记录为 16 次工具调用全被拒、零观测，修复后能实际分段观察。[043 tasks:289](../../specs/043-unified-investigation-session/tasks.md#L289)
- 最新 `c22c7db` 又修复 ROI/对象对参数在模型 schema 中不可见，以及长视频固定墙钟过短；`88d3de9` 更新对应架构基线。
- 核心 session/evidence 代码已进版本库，昨日“主干大规模未提交”的风险明显降低。

这些是实质进步，不能用“完全没做”概括。

### 1.2 外部锚点已从零资产变成可跑 smoke 的资产，但仍不是成绩单

当前本地已有：

- MINERVA 规范化题目 **1269** 条；[SOURCE.json](../../var/anchors/minerva/SOURCE.json)
- 开发抽样 **66 题 / 22 个视频**，覆盖 Reading、Counting、Temporal Reasoning、Cause and Effect、Spatial Perception、State Changes 等 13 类题型和三档时长；[selection.json](../../var/anchors/minerva/selection.json)
- 本地探针确认这 22 个选中视频文件均存在；已有真实网关 smoke 用于暴露工具契约问题。

但要严格区分：

- 这证明“第三方题面、答案和部分 reasoning 轨迹可用于回归”；
- 这**不证明**已跑完 66 题，更不证明全量 1269 题；
- 目前没有统一 Agent 与单帧/均匀抽帧/固定密帧等基线的完整对照报告；
- MINERVA 是五选一 MCQ，不能当产品准确率、开放域召回或“已看懂视频”。

042 在本轮审计期间仍在被并行补充：T001–T003 及后续 MINERVA 数据准备任务已陆续落地，不能再沿用“0/41、零代码”的旧说法；但 `validation.md` 尚未创建，批量 runner、评分与基线仍未闭环。规格中的真实 runner 仍写旧 `loop.service.run_once`，必须先改成 Session 生产执行面，不能再接回已退役控制器。[042 tasks:68-99](../../specs/042-eval-external-anchor/tasks.md#L68-L99)

### 1.3 044 是良好的后台评测资产，不是生产能力证明

044 已完成 44/45，152 项离线测试通过；真实 VLX-VR 仍 BLOCKED，缺新凭证、endpoint、预算、素材批准、存储和 L0 attestation。[044 validation:65-91](../../specs/044-benchmark-vlx-harness/validation.md#L65-L91)

它适合继续做 Harness 审计和后续对照，但**不应抢占当前主链资源，也不能用相似度或自比对 parity 代替正确性。**

### 1.4 审计收尾时发现的并行修复（未提交，不计为正式完成）

在本文初稿后，工作区另一会话新增 T184 实现：

- `update_question_graph` / `update_hypotheses` 已进入 Session 工具带；[agent_runtime.py 的新增状态工具](../../src/panoptes/agent/agent_runtime.py)
- `object_tools.py` 让会话派生 ID、验收样板并校验已接受证据，不再允许模型凭空造证；[object_tools.py:1-25](../../src/panoptes/agent/session/object_tools.py#L1-L25)
- `ToolObservationHook` 能把成功状态工具的 proposal 重新校验并合入下一个 WorkingSet revision；[runtime.py 的 `_session_state_update`](../../src/panoptes/agent/session/runtime.py)
- 本地执行 `tests/unit/session/test_session_object_tools.py tests/unit/test_eyes_tools.py`：**54 passed**。

这修正了“问题/假设工具完全没有生产接线”的旧判断，但应严格限定为：

1. 代码仍 **untracked/uncommitted**，不是正式版本能力；
2. 单元测试通过不等于真实模型会正确使用这些工具；
3. 普通观察工具的响应仍不自动携带完整 InvestigationView，模型主要在调用状态工具后才看到更新；
4. `object_tools.py` 明确没有 EntityRegistry 生产桥，实体/关系/行为者归因仍缺；
5. 静态 `scene_attribute` 初始化、最终回答包装 Claim、正文门、复核、SourceFrameLocator、预算和独立 GT 都没有因这两个工具而自动解决。

因此后续计划应把 T184 视为**待集成、待真实模型验收的修复**，而不是再重复开发同类工具。

---

## 2. 当前成熟度：机制、生产、质量必须分开

| 能力域 | 机制/库 | 生产接线 | 独立质量证据 | 当前结论 |
|---|---|---|---|---|
| 统一 Session + 单 ReAct | 已有 | 单视频已接；多视频仍有显式旁路 | 机制测试 | **M2 原型** |
| 视频观察工具 | scan/dense/zoom/motion/detect/track/measure/OCR 较丰富 | 真实 smoke 已跑通若干案例 | 小样本、非完整基准 | **M1 成立** |
| QuestionGraph / HypothesisSet / EntityGraph | 类型和纯函数较完整；T184 未提交工具带已出现 | 问题/假设有待验收接线；实体与自动状态回传未形成 | fixture 为主，真实模型未验 | **调查层动态仍未闭环** |
| EvidenceGraph / Claim / Citation | 类型完整 | 默认图语义过粗，视觉原话丢失 | 无独立内容支持率 | **形式领先于语义** |
| StopPolicy / Reopen / Recovery | 确定性规则丰富 | 默认普通 Claim 仍难 `answered` | xfail 明确存在 | **未闭合** |
| 四层复核 | 库和多模态 judge 已有 | `adjudicate_candidate` 无生产调用者 | 无真实复核结果 | **未接线** |
| 预处理 / 缓存 / 记忆 | 指纹、BUILD、复用、撤回资产多 | 派生缓存与完整 WorkingSet 未形成经济闭环 | 无真实消融 | **局部 M2** |
| 长视频 / 多源 / ASR | 大量库与骨架 | 联合生产未收口 | 真实 30–60 分钟、非副本多机位、真实 ASR 均未验收 | **M4 未成立** |
| 独立评测 | B0 有牙齿；MINERVA 可 smoke | 缺统一 runner 与基线报告 | 自有独立 GT=0；外部锚点无完整成绩 | **UNMEASURED** |
| 扩展生态 | Pack/Provider/Skill 契约较多 | 真实开放感知 Provider 和新领域复制不足 | 无跨域认证 | **距 M5 最远** |

所以当前不是“差一点就完成”，而是：

> **底层平台比核心智能成熟得多；类型系统比真实语义成熟得多；机制测试比独立质量成熟得多。**

---

## 3. 本轮新确认的 P0 语义问题

## 3.1 任务合同与问题身份：所有问题都被当成场景属性，追问会覆盖旧目标

### 代码事实

- 初次 TaskContract 只声明一种 `scene_attribute` 政策；[core.py:1423-1450](../../src/panoptes/agent/core.py#L1423-L1450)
- 每个新问题节点的 `required_evidence.claim_types` 也固定为 `scene_attribute`，测量固定 `not_applicable`；[core.py:1558-1564](../../src/panoptes/agent/core.py#L1558-L1564)
- `_session_graph` 找到未闭合 required 节点后，复用它的 ID 并把文本改为最新用户目标；[core.py:1502-1537](../../src/panoptes/agent/core.py#L1502-L1537)

本地探针实际输出：

```text
first  [('q_turn_1', '谁拿了包？', ('scene_attribute',))]
second [('q_turn_1', '包是在第几秒消失的？', ('scene_attribute',))]
```

这意味着“谁拿了包”与“第几秒消失”被当成同一个问题节点和同一种证据政策。它既不支持真正的动态 QuestionGraph，也无法正确应用时间定位、持有/交接、行为者归因和否定门的不同证据要求。

### 换视频时 scope 也没有同步

`_session_contract` 在已有会话上直接沿用旧 scope；[core.py:1423-1427](../../src/panoptes/agent/core.py#L1423-L1427)。但工具会按新附件解析视频。探针结果：

```text
old_scope ('v_old',)
new_scope_after_video_switch ('v_old',)
new_goal_bound_to_question [('q_turn_1', '分析新视频')]
```

这会造成 **TaskContract、覆盖、证据和实际观看素材不一致**。它与“聊天页可下拉切换会话内视频”的产品需求直接冲突，不是普通边界问题。

### 正确改法

- 每个独立新目标创建新的 root Question；只有明确指向旧问题的追问才设置 `parent_question_id`；
- 不覆盖未闭合问题的原始目标，新增 `turn_goal` 或 `QuestionRevision`；
- source set 改变时新建 investigation branch，或显式使旧 scope 失效并重新确认，不得直接沿用；
- 一次性交付要求和持久硬约束分离，避免“曾经要过报告”让所有后续问题都被报告交付阻断；
- 由同一 ReAct 通过 `update_question_graph` 按需细化 Claim 类型和验收政策，而不是平台预先写死一种类型。

---

## 3.2 当前证据图不是逐断言图，而是最终回答的包装

### 代码事实

`build_turn_evidence_graph` 对每个 required 问题只创建一个 Claim：

- `statement = 整段 answer_text`；
- 所有 observations 都进入同一个 `evidence_ids`；
- 所有 observations 都进入同一个 citation；
- `claim_type` 取问题声明的第一个类型；
- `measurement_requirement = not_applicable`；
- `body_eligible=False` 留待复核。[graph_builder.py:197-273](../../src/panoptes/agent/session/graph_builder.py#L197-L273)

这对“图非空”是进步，但对“每条结论只由支持它的证据支撑”仍不够。一个回答里若同时有：

- A：正确的时间段；
- B：错误的行为者；
- C：保守的限制说明；

当前结构无法分别验证 A/B/C，也无法只让 A 进正文、让 B 重开。它会退化成“整段回答总体像不像”的评审。

### 更隐蔽的问题：VLM 的语义输出没有完整进入 Observation

视觉工具 `_frame_coverage` 构造 Observation 时只传工具名和参数；[agent_runtime.py:854-919](../../src/panoptes/agent/agent_runtime.py#L854-L919)。底层 `observation_from_frames` 将 `summary=None`，quotes 只取显式参数；[loop/runtime.py:489-535](../../src/panoptes/agent/loop/runtime.py#L489-L535)。

因此，当前 graph 中的视觉 Observation 主要回答：

> “哪些帧被解码、送给模型、语义标记成功？”

而不是完整回答：

> “视觉模型到底从这些帧里看到了什么、原话是什么、与哪个实体/关系/动作有关？”

**这把 Observation → Claim 实际变成了 Frame acquisition → Final answer，中间丢掉了 Visual semantic observation。** 对检测/测量适配器情况较好，但对普通 scan/dense/zoom 的视觉判读尤其关键。

### 正确改法

把生产链改为**调查过程中增量形成 Claim**，而不是结束后包装全文：

```text
ToolObservation(
  acquisition facts + raw artifact refs
  + producer text / structured semantics / model quotes
  + entity / relation / action candidates
)
        ↓
claim.propose(
  statement, claim_type, subject/predicate/object,
  scope, evidence_refs, counter_evidence_refs
)
        ↓
按 ClaimPolicy 验证该 Claim 自己的证据与覆盖
        ↓
answered / suspected / refuted / unknown / reopen
```

每条 Claim 必须有独立的证据绑定、覆盖范围、验证记录和版本；最终回答只能消费 `body_eligible` 的 Claim 与明确保留的 unknown，不得再创造新事实。

---

## 3.3 动态状态没有回到模型，D2/D3 动态调查仍断着

### 当前已经成立的 D1

ReAct 能在每次工具返回后决定下一工具和参数，这是真实的模型工具循环，不是静态 DAG。[runtime.py:1242-1283](../../src/panoptes/agent/session/runtime.py#L1242-L1283)

### 但调查级状态没有完整返回

`_tool_response` 返回 observation、coverage、cost、progress、working_set_revision 等；[runtime.py:1009-1056](../../src/panoptes/agent/session/runtime.py#L1009-L1056)。它没有返回：

- 当前 QuestionGraph 哪些子问题开放/闭合、为什么；
- 当前主假设、备选、反证、next_actions；
- 当前实体、tracklet、持有/交接和状态迁移；
- 当前 Claim 哪个被支持、哪个被拒、哪个需要复核。

系统提示中的工作集主要来自旧 `prior_coverage`，且承接时只比较视频时长，而非当前 WorkingSet 的完整七指纹；[agent_runtime.py:3155-3170](../../src/panoptes/agent/agent_runtime.py#L3155-3170)。

收尾时的 T184 已允许模型显式调用 `update_question_graph/update_hypotheses` 并看到更新后的状态，这是重要补口；但它仍要求模型主动发起状态工具调用，普通观察工具的结果本身并不自动形成上面这份完整调查视图，实体图也没有接入。因此“完全没有任何状态工具”已过时，而“每次观察都自动驱动态调查状态并回传”仍未成立。

因此当前的实际闭环更像：

```text
模型 → 工具 → 新视觉文本/覆盖 → 模型再选窗口
```

而不是：

```text
模型 → 工具 → 实体/假设/问题/Claim 更新 → 模型基于新调查状态改方向
```

**这就是“观察层动态”和“调查层动态”的本质差别。**

### 必须增加 bounded InvestigationView

每次工具响应都应带一个受预算约束、可恢复引用的状态视图，而不是整份历史 JSON：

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

模型据此决定下一个动作；平台只负责投影视图、校验和预算，不再增加第二个 Planner。

---

## 3.4 四层复核与默认证据政策不一致

`adjudicate_candidate` 当前硬编码：

- `independent_required=True`；
- formal/content/reasoning/independent 四层全部 `performed` 才生成 revised Claim；
- strict gate 同样要求独立复核。[review_adjudication.py:247-278](../../src/panoptes/agent/session/review_adjudication.py#L247-L278)

但默认 TaskContract 明确 `independent_verification_required=False`；[core.py:1442-1449](../../src/panoptes/agent/core.py#L1442-L1449)。

**如果只做“把 adjudicate_candidate 接进生产”，普通场景属性问题仍可能永远拿不到 revised/body-eligible Claim。**

正确做法是由 ClaimPolicy 派生 `ReviewProfile`：

| Claim 类型/风险 | 必须执行的验证 |
|---|---|
| 普通场景/属性 | formal + content；按政策加 reasoning |
| 时间/关系/计数/动作归因 | formal + content + reasoning，按命题分面 |
| 高风险事件/强因果/跨源关联 | 上述 + 真正独立证据或人工复核 |
| no_verifier 消融 | 只关闭 content；其他政策要求仍保留并显式降级 |

独立验证不是“同模型再说一遍”，而是不同方法、不同上下文/模型、传感器或人工实际读取。[independence 规则](../../src/panoptes/agent/session/independence.py)

---

## 3.5 类型化覆盖已接入，但 SourceFrameLocator 在还原时丢失

`_typed_coverage_record` 当前把每个 timestamp 的 `source_frame` 固定为 `None`；[runtime.py:521-524](../../src/panoptes/agent/session/runtime.py#L521-L524)。严格否定门会因此加入 `source_frame_unverified`；[coverage.py:897-929](../../src/panoptes/evidence/coverage.py#L897-L929)。

所以：

> **T181 勾选证明“类型化记录能进 WorkingSet”，不证明“真实强否定已经可用”。**

必须补一条真实端到端反例：

```text
实测 SourceFrameLocator
→ 工具 041 coverage_delta
→ WorkingSet CoverageObservation
→ CoverageCube.from_snapshot
→ assess_negative
```

同时覆盖：有效实测帧、legacy/unverified、VFR、负 PTS、稀疏帧、局部 ROI 和模型输入≠解码六类情况。不能再用同一份 fixture 的 `source_frame=null` 反例替代生产还原验证。

---

## 3.6 模型 ABI 仍然过度官僚，且会“帮忙猜”问题身份

当前模型每次调用需要填写 `question_id / why / expected_gain / gap_kind / estimated_usage / coverage_intent` 等；[runtime.py:59-77](../../src/panoptes/agent/session/runtime.py#L59-L77)。T182 已证明真实模型很容易被这些平台字段卡死。

而且未知 `question_id` 目前回退到第一个 required 问题；[runtime.py:855-878](../../src/panoptes/agent/session/runtime.py#L855-878)。这可能把本来属于新问题或无法绑定的证据，错误挂到旧问题上。另一个一致性风险是：PlanRequest 使用归一化后的问题/覆盖意图，外层 `bind_invocation` 与 progress 却仍读原始 envelope；[runtime.py:885-906](../../src/panoptes/agent/session/runtime.py#L885-906)、[runtime.py:1072-1095](../../src/panoptes/agent/session/runtime.py#L1072-1095)。Session 内层执行前会重新绑定归一化值，因此不能简单说 Provider 一定收到错值，但这正说明必须用端到端契约测试统一所有读写路径，不能只测 `_request()` 的返回值。

### 建议分成两层 ABI

**模型侧只负责语义：**

```json
{
  "arguments": {"tool":"zoom","start_s":12,"end_s":16,"roi":{...}},
  "question_id": "q_optional_existing_id",
  "hypothesis_id": "hyp_optional_existing_id",
  "why": "核对包消失前后谁接触了它"
}
```

**平台侧负责：**

- 幂等键、成本和预算估算；
- 覆盖形状、时基、ROI、模态和分区；
- 权限、确认、Trace、WorkingSet revision；
- 未知 ID 的 `unbound/binding_error`，不得猜成第一个 required；
- 实际执行后的 coverage_delta、actual_cost 和真实成本。

宪法要求“每次工具调用可解释、留账”，并不要求模型自己填写平台全部簿记字段。把平台责任还给平台，动态性才会提高。

---

## 3.7 长任务状态实现有 O(N²) 风险，不能等到一小时视频才处理

当前 `_events()` 每次从 `after_seq=0` 读完整 Trace；[runtime.py:262-282](../../src/panoptes/agent/session/runtime.py#L262-L282)。一次工具调用又会多次 projection：执行前快照、观察、进度和响应构造；[runtime.py:1009-1064](../../src/panoptes/agent/session/runtime.py#L1009-L1064)。覆盖更新还会 deepcopy 整个 CoverageCube；[runtime.py:395-460](../../src/panoptes/agent/session/runtime.py#L395-L460)。

随着事件、帧点和实体增加，这会形成近似：

```text
每次工具调用 O(N) → 整次调查累计 O(N²)
```

长视频还没输给模型，就可能先输给状态管理。

**前置改法：**

- Trace 增量消费者 + 持久游标；
- 当前 projection 物化，事件只提交 delta；
- tracklet/point、帧清单、覆盖记录分域存储；
- WorkingSet 只保存小型决策视图，完整历史通过引用读取；
- 将 1K/10K/100K TraceEvent 压力测试列为主链门，而不是等 30–60 分钟验收才暴露。

## 3.8 最新真实样例仍暴露 schema 与端到端测试缺口

T182 的真实模型样例 `REAL_MODEL_ENVELOPE` 仍包含 `video_id`；[test_real_model_tool_contract.py:31-45](../../tests/unit/session/test_real_model_tool_contract.py#L31-L45)。但 `inspect_video_window` 的真实签名没有 `video_id`，descriptor 直接采用 SDK 生成的 `additionalProperties=false` schema；[agent_runtime.py:449-457](../../src/panoptes/agent/agent_runtime.py#L449-L457)、[agent_runtime.py:1271-1274](../../src/panoptes/agent/agent_runtime.py#L1271-L1274)。因此该样例会在 `_validate_arguments` 被拒绝；[invocation.py:527-532](../../src/panoptes/agent/session/invocation.py#L527-L532)。

现有回归只测试 normalize/helper 和空 descriptor，没有覆盖：

```text
真实 SDK schema
→ descriptor
→ PlanRequest
→ 参数校验
→ 实际工具 handler
→ 最终用户覆盖与成本
```

所以 T182/T183 证明的是“真实 smoke 暴露了问题并做了修复”，**不能替代完整的真实 descriptor→execute 证明**。需要把真实模型输出原样送入这条链，并分别覆盖 scan、dense、zoom、measure 和 OCR。

## 3.9 StopPolicy 不拦正文，用户侧覆盖也可能与真实记录相反

### 停止门主要改状态，不直接过滤 Harness 原文

`core.handle_turn` 无论 EvidenceGraph 是否有 body-eligible Claim，都会把 Harness 文本交给 `_a2_answer_from_react`；[core.py:2273-2302](../../src/panoptes/agent/core.py#L2273-L2302)。随后只是根据 `stop_status` 把外层状态标为 degraded；[core.py:2377-2395](../../src/panoptes/agent/core.py#L2377-L2395)。

这意味着当前系统可能出现：

> “StopPolicy 认为没有可进正文的 Claim，但用户仍看到一段完整、甚至很确定的回答。”

**门禁只改变状态标签，没有约束回答内容，就不算证据门。** 正确行为应是：正文只能由通过政策的 Claim 和明确 unknown/partial 说明组成；原始 Harness 文本只能作为候选输入，而不是直接交付。

### 用户看到的覆盖还可能完全错误

`_reply_from_runtime` 没有填 `coverage/unseen/evidence_budget`；[core.py:1723-1745](../../src/panoptes/agent/core.py#L1723-L1745)。`_a2_answer_from_react` 因而新建 empty coverage；[core.py:708-724](../../src/panoptes/agent/core.py#L708-L724)。`watched_frames` 又只从 trace summary 的正则提取；[core.py:682-696](../../src/panoptes/agent/core.py#L682-L696)，而 Session 的实际结果嵌在 `result` 中，Harness summary 不会按这个嵌套解析。

所以即使 typed CoverageCube 已有真实帧点，用户侧 `observed_windows/watched_frames/unseen` 仍可能出现“看过但 0 帧、全片未看”的反向失真。覆盖必须从同一权威 WorkingSet/041 投影，不再从摘要字符串二次猜测。

## 3.10 预算并非单一事实源，EvidenceUnit 还能绕过复核自我批准

### 模型调用没有统一事前预算闸

- Session 明确 `run_log=None`；[runtime.py:1273-1278](../../src/panoptes/agent/session/runtime.py#L1273-L1278)
- Harness 只在结束时汇总 usage 并 `observe_model`，没有为 ReAct 外层规划/最终回答生成 direct_model ToolInvocation 成本事件；[harness/runtime.py:475-503](../../src/panoptes/agent/harness/runtime.py#L475-503)
- 非 write 工具全部标 `permission=read`，而执行前授权只检查 `permission=spend`；[invocation.py:1419-1426](../../src/panoptes/agent/session/invocation.py#L1419-1426)

因此，**read 类 VLM 工具可以绕过统一的 model_calls/token 事前限额**，ReAct 外层调用也没有完整进入 041 直接模型成本账。事后记录一部分费用不等于统一预算。

墙钟同样存在多口径：最新运行时按 `60s + 1.2×视频时长`、上限默认 600 秒；[agent_runtime.py:3171-3185](../../src/panoptes/agent/agent_runtime.py#L3171-L3185)，Session contract 却仍固定 70/140/300 秒；[dispatch.py:28-58](../../src/panoptes/agent/loop/dispatch.py#L28-58)。用户成本还会以 `len(trace)+1` 估算；[core.py:775-779](../../src/panoptes/agent/core.py#L775-779)。这些必须归一到同一预算生命周期，而不是再补一张报表。

### 未复核回答能自动成为 approved 长期记忆

`_remember_evidence_unit` 对 `reply.ok` 的结果直接写 `valid=True/status=match/approval_status=approved`；[core.py:1289-1297](../../src/panoptes/agent/core.py#L1289-1297)。调用条件不检查 StopDecision；[core.py:2440-2456](../../src/panoptes/agent/core.py#L2440-2456)。下一轮会在 ReAct 前直接复用；[core.py:2136-2177](../../src/panoptes/agent/core.py#L2136-2177)。

这形成一个危险闭环：

```text
未复核回答
→ approved EvidenceUnit
→ 下一轮直接返回，不再看帧/模型
→ 长期自我强化
```

应改为 `pending_review` 默认，只有满足当前 ClaimPolicy、引用可访问且必要的内容复核完成后才允许晋升；简单缓存可以作为 cache，但绝不能标成 approved semantic evidence。

## 3.11 “唯一 Session”目前只覆盖默认同步单视频，确认也无法闭环

### 仍有其他执行面

- 多视频 `_default_runner` 直接调用旧 `observe_agent` 和 `_legacy_runner_updates`，不走 ToolInvocation/041；[core.py:2105-2122](../../src/panoptes/agent/core.py#L2105-2122)
- async deep 走另一套 `execution.accept/execute`；
- statistics/monitoring/superpod 在 Session 前直接建任务；
- Session API 默认装配没有可靠传入生产 `session_turn_runner/session_tools`，直接 turn 会 `provider_unavailable`。

所以“唯一组合根”应准确表述为 **默认同步单视频聊天已统一**，不是所有入口、所有模式都已统一。

### 写工具确认不能执行原调用

core 只生成 pending plan/confirmation；旧 `/api/agent/plans/{id}` 通常只能读 `agent_plans`，没有对应持久化时就是 404。即使走旧确认端点，最终也可能固定 `submit_task(mode=analyze)`，并非执行原 ToolInvocation。Session `/confirmations` 则只创建 approved revision，不自动执行它。

这正是 Claude Code 式“按工具确认”必须具备但当前未完成的闭环：

```text
pending ToolInvocation
→ 用户确认同一个 hash/revision
→ 创建 approved revision
→ 后台执行同一个 invocation
→ 状态/成本/证据回到同一 Session
```

没有这条链，生产类工具只能停留在计划展示。

## 3.12 取消与恢复仍有同步边界

取消 fence 和 late-result audit-only 机制是存在的；[service.py:1608-1700](../../src/panoptes/agent/session/service.py#L1608-1700)。但正在执行的同步 Provider handler 不能被硬中断。`resume` 目前主要 replay 后置 queued，不调用 runner；[service.py:1848-1910](../../src/panoptes/agent/session/service.py#L1848-1910)，API 也不会自动启动后台任务。

所以当前应说“有一致快照、迟到隔离和手动恢复机制”，不能说“长任务已经可无条件取消并无损续跑”。长视频之前必须补 worker 接管与协作式/强制超时策略。

---

## 4. Dynamic Workflow：现在到底是什么，目标应该是什么

### 4.1 当前六层动态性判定

| 层 | 当前状态 | 判断 |
|---|---|---|
| D1 单轮工具循环 | 模型按观察选窗口和工具 | **成立** |
| D2 计划修订 | 新目标覆盖旧节点；最新问题/假设状态不自动回传；旧 revise 已离线；T184 待验收 | **未形成完整闭环** |
| D3 假设分叉/回退 | T184 已有待验收工具与合并；实体/自动反馈链和真实模型使用仍未形成 | **机制修复中，未验证** |
| D4 证据驱动资源分配 | motion/ROI 有；但 indexed-only 复用风险、source_frame 丢失、覆盖与命题未完整绑定 | **部分成立** |
| D5 跨轮接续 | 有部分 WorkingSet/复用；实体状态未稳定回传，换视频 scope 错 | **部分且存在污染风险** |
| D6 失败自适应 | 工具失败可降级；复核重入和按政策换法未进生产 | **部分成立** |

结论：**当前是“会选择观察动作”的 Agent，不是“会维护案卷并改变调查方向”的 Agent。**

### 4.2 目标：一个语义决策循环，多个受管执行器

不应把“一个循环”理解成“所有工作必须在一个扁平 ReAct 里串行执行”。正确统一的是：

- 一个 TaskContract / Session；
- 一个 append-only Trace；
- 一个 EvidenceGraph / WorkingSet；
- 一个 BudgetLedger；
- 一个语义决策所有权。

允许存在多个**不做语义路径选择的确定性执行器**：异步 BUILD、局部窗口调查、检测跟踪、P0–P6、统计、监测、superpod、媒体渲染和多源子调查。它们只执行工具，不另建 Planner、Run Store 或回答面。

### 4.3 每一轮的完整闭环

```text
持久 WorkingSet / MediaCatalog
            ↓
      GapView（有界）
  未闭合问题 / 假设 / 实体 / 证据空洞 / 预算 / 交付
            ↓
   同一个 openjiuwen ReAct
  选择工具与业务参数，说明要消除的 gap
            ↓
  确定性准入：权限 / ID / schema / 预算 / 版本 / 重复
            ↓
 ToolInvocation（planned ≠ executed）
            ↓
 实际工具/异步子执行器
            ↓
 StateDelta：Observation + Measurement + Coverage + Cost
            ↓
 Reducer：更新实体/假设/问题/Claim，传播反证与撤回
            ↓
 新 InvestigationView + progress / no-progress
            ↓
 同一 ReAct 继续、换窗、换法、回退、请求复核或 propose_stop
            ↓
 StopPolicy：answered / partial / unknown / blocked
```

DAG 只用于表达依赖与审计，不是预先决定执行顺序的权威。

### 4.4 QuestionGraph 应是 AND/OR 调查图

- **AND**：结案必须同时满足哪些子问题；
- **OR**：同一子问题可以由哪些替代证据路径闭合；
- 节点可新增、拆分、撤回、重开；
- 每次改变引用触发它的 observation/state revision；
- 不要求每个简单问题都制造复杂图或多个假设；复杂命题才按政策要求替代解释。

### 4.5 防止“静态 DAG + ReAct 装饰”的反事实验收

1. 同一初始问题注入不同观察，下一工具、窗口或假设必须不同；
2. 复核拒绝后，相关子问题重开并产生新动作，不能直接收尾；
3. 主假设被否后，备选成为资源分配中心；
4. 工具不可用后换方法/Provider，并降低对应覆盖与措辞；
5. A 来源的新证据能改变 B 来源的下一动作；
6. 追问能继承实体、反证、未覆盖和 Claim 版本；
7. 计划变化必须引用触发它的 observation/state revision；
8. 同模型同预算下，若 dense/fixed 基线更好，允许产品采用基线，而不是强行证明 Agent 更复杂。

---

## 5. 视频推理真正需要的一等工作状态

### 5.1 时间、实体与动作

| 数据 | 必须表达的语义 |
|---|---|
| SourceTimebase / SourceFrameLocator | raw PTS、规范化媒体时间、presentation 顺序、seek 误差、clock source、boundary eligibility |
| IntervalUncertainty | 起止分别的非对称不确定区间，不用一个伪精确时刻掩盖采样误差 |
| Entity / Tracklet / EntityLinkHypothesis | tracklet 是源内观察；Entity 是调查级匿名对象假设；跨轨/跨镜关联先成候选，不静默 merge |
| RelationInterval | 主体、客体、关系、有效区间、前后状态、observed/inferred、证据与反证 |
| ActionInstance | 行为者候选、过程、完成/中断、结果是否可见、生命周期、结束可见性、计数口径 |

“没有预置特征值”不能理解为“不需要感知”。正确含义是：

> 不为每个任务预训练闭集检测器，而是任务驱动地使用开放词汇指称、检测、分割、跟踪、OCR/ASR、几何和语义模型组合证据。

“谁移动了物体”必须能表示目标前后状态、同一性、人与物的接触/持有/遮挡/交接和替代解释；仅靠 VLM 长描述无法可靠完成。

### 5.2 覆盖与否定

保留六分区作为 UI/平账投影，但权威事实需要正交记录：

- decoded；
- model-input；
- semantic-success；
- measured；
- reviewed；
- ROI / entity / modality / method / validity。

否定能力不能只靠“窗口秒数 + fps”：

- 2 秒目标与 200 毫秒动作需要不同采样；
- 小目标、遮挡、夜间、模糊会改变 Provider 的检出能力；
- 看到帧不等于该帧足以排除这个命题。

应引入 `DetectionPowerProfile`：按事件时长、目标尺寸、遮挡、画质、Provider 和配置记录正负对照，不用一个通用 2fps 阈值包打所有问题，也不要引入无校准的“遮挡 ×0.6、跨镜 ×0.5”这类伪精确置信乘数。

### 5.3 证据、假设和改判

- `EvidenceLink` 区分 supports / refutes / context / invalidates；
- `ConflictSet` 保留双方，不做文字投票；
- `IndependenceGroup` 防止同模型、同上下文、同视频副本被重复计为独立证据；
- `InvalidationDAG` 让撤回和版本变化传播到相关 Claim、实体、假设、报告和后续检索；
- `ClaimRevision` 记录为什么改判，而不是覆盖旧答案。

### 5.4 决策与成本

增加 `DecisionRecord`，但不暴露原始思维链：

```text
state_view_ref
candidate_action_set
chosen_tool + args + why + expected gap
actual observation / coverage / cost
actual gain / no-gain
next state revision
```

它既用于审计，也用于后续评估“模型策略是否真的优于固定策略”。如果通用 VLM 套 ReAct 后仍重复取证、忘记状态或过早停止，不能假定 harness 自动赋予它调查智能。90 天不必训练基础模型，但必须为提示优化、离线策略学习或蒸馏积累这类数据。

---

## 6. 预处理与“少重复计算”应该怎样形成经济闭环

### 6.1 不是一律全量重预处理，也不是没有目录就假装 direct

推荐三级：

1. **同步轻量 preflight**：完整时长的免费信号、时基、镜头、画质、音轨、粗运动目录；满足宪法 L0 全覆盖，明确只产候选不做定性；
2. **按需增量 BUILD**：当前问题需要 OCR/ASR/检测/跟踪/向量时才计算相应窗口和 ROI；长任务可异步、取消、恢复；
3. **后台深化**：首问或上传后按策略继续构建可复用目录，后续追问直接读取 ready 部分，缺目录返回 queued/building/blocked，不得静默 direct。

运动目录需要多尺度，而不是长视频固定 24 点；事件越短，局部加密越强。

### 6.2 缓存必须区分四类对象

| 缓存 | 可否跨问题复用 | 指纹重点 |
|---|---|---|
| 确定性媒体产物：抽帧、镜头、检测、轨迹、OCR、ASR | 可以，按窗口/ROI | 内容、时基、Provider、参数、权重、索引代际 |
| 语义 Observation | 仅相同问题/判据兼容时 | 上述 + 问题、ClaimPolicy、模型、提示词 |
| 调查 WorkingSet | 同一调查/明确继承时 | 上述 + 实体/假设/Claim 依赖与撤回 |
| 最终回答/报告 | 只在完整问题与交付政策一致时 | 上述 + 输出形态、语言、判据、版本 |

`indexed-only` 只能减少未来检索成本，**不能抵消当前问题的语义观察缺口**。T174 必须落实这一点。

### 6.3 派生产物缓存与状态扩展性要一起验收

不仅看“命中是否零模型调用”，还要看：

- 相同正确性是否保持；
- 是否错误复用到不同 Claim 类型；
- 撤回是否覆盖所有读路径；
- 长会话是否仍保持增量投影而非全量重放；
- BUILD 与 QUERY 的模型、CPU、解码、存储、墙钟分别多少。

---

## 7. 未开发完的真实清单（按主链归属，而非按 spec 勾选率）

### 7.1 043：37 项未完成，分七组

1. **基线与 cutover**：T005、T064；
2. **独立 GT**：T039–T042、T044；
3. **真实复用与复核**：T103、T115；
4. **长视频**：T116–T119；
5. **多源与音频**：T125–T127、T135–T137；
6. **领域复制**：T145、T148；
7. **生产与发布门**：T154、T155、T157–T160、T162、T163、T165；
8. **本轮追加关键接线**：T172–T175、T177–T179。

最新 ROI/schema/墙钟修复已经进 commit，但 043 `tasks.md` 尚无对应任务条目；T180–T182 的最新生产证据也没有完整进入 validation。需先对齐任务与真实证据，不要继续靠 commit message 追踪能力。

详见 [043 tasks.md](../../specs/043-unified-investigation-session/tasks.md)。

### 7.2 032：60 项未勾，但不能按旧架构再实现一遍

- 复核角色与隔离：T048–T057；
- 记忆仓储与真引擎：T058–T069；
- 预算治理：T070–T079；
- 回粗、自我纠正：T080–T087；
- 作业恢复：T088–T096；
- 回归与收尾：T097–T106。

043 已覆盖其中不少机制。正确动作是逐项标记 `retain / migrate-revalidate / superseded / retire`，共享唯一 WorkingSet、Trace 和 Provider，不建第二套 memory、run store 或旧 loop。[032 tasks.md](../../specs/032-analyst-agent-core/tasks.md)

### 7.3 033：当前 5 项未勾

T129 30 分钟目录基准、T131 人工抽检、T132 迁移登记、T138 per-FR 追溯、T142 与 032/M-3 的对账。它们重要，但大多不是当前语义主链的第一阻塞。[033 tasks.md](../../specs/033-agent-capability-system/tasks.md)

### 7.4 042：外部锚点 runner、判分与基线未形成

尽管 MINERVA 资产和 smoke 已有进展，当前仍缺：

- 接 Session 的批量 runner 与断点续跑；
- 确定性 answer parsing、失败保留和 replay；
- 单帧/均匀/密帧/固定流程/无记忆/无索引/无复核对照；
- 选项 shuffle、分维度、成本和报告；
- 真实 validation。

**T016/T024 仍指向已退役 `run_once`，需要先修规格再实施。**[042 tasks.md](../../specs/042-eval-external-anchor/tasks.md)

### 7.5 044：只剩真实 VLX-VR 对照阻塞

T044 未跑。离线资产可用，真实对比保持 BLOCKED，不应影响当前主线优先级。

### 7.6 其他规格不要混成主任务

- 017：144 项后端未动，继续冻结；
- 040：43 项未动 + 12 项部分完成，是电影支线，不阻塞通用内核；
- 030：42 项未动，Playbook/画布不应成为第二 Planner；
- 012：17 项未动需按 043 迁移映射处理，不能重启旧 ReasoningController；
- 016：任务虽全勾，真实长视频、GT、消融仍未完成，不能当通用能力完成证明；
- 013/014：垂直 GT 仍缺，只用于各领域自身质量门，不替代通用 Agent GT。

---

## 8. 重排后的下一步计划

> 原则：**不再开新架构规格、不再加场景包；先修语义状态，再接复核；先有小而可信的独立对照，再谈长时多源。**

## Phase 0｜立即 2–3 天：冻结与止损

1. 冻结新 spec、新场景包、新专用 pipeline、新 Planner、新 UI 和新领域承诺；
2. 将最新 ROI/schema/墙钟修复补进 043 任务与 validation；
3. T173：退役四个放水评测器；`model_calls=0` 不得写 measured，未跑臂写 blocked(not_run)；
4. 对齐 043、032、042 的执行边界：任何 runner 不得接回退役控制器；
5. 将本报告中的语义问题登记为 043 的剩余工作，不另立“第四代统一架构”；
6. 先修真实 descriptor→execute 参数契约（含样例中的 `video_id`），禁止只做 helper 测试就宣布工具链全通；
7. 用户覆盖立即改为从 WorkingSet/041 投影，停止从 trace summary 猜帧数；
8. EvidenceUnit 默认改为 `pending_review`，未满足 ClaimPolicy 与内容复核前不得 `approved` 或直接短路；
9. 盘点 ReAct 外层、read 类 VLM、reviewer 和交付模型的全部调用，先堵住事前预算绕过。

**退出门**：任务、代码、validation 对当前 HEAD 一致；旧评测器不能再产生假绿结果。

## Phase 1｜第 1–2 周：先修语义状态，而不是先接复核

### A. 会话与 QuestionGraph

- 独立新目标创建新 root；追问显式 parent；禁止覆盖旧目标；
- source set 改变创建新 branch 或显式失效重建；
- 一次性交付与持久约束分离；
- 同一 ReAct 可细化 Claim 类型和证据政策。

### B. 增量语义 EvidenceGraph

- Observation 同时保存采集事实与 VLM 原文/结构化语义；
- `claim.propose` 在调查过程中逐断言产生；
- 不再把整段回答和全部观测打成一个 Claim；
- 支持、反证、上下文和失效分别建边；
- 不同 Claim 独立验证、改判和重开。

### C. InvestigationView 回传

- 先集成并真实验收现有 T184，不重复写一套 question/hypothesis 工具；
- 每次工具响应返回有界的问题/假设/实体/Claim/覆盖状态，而不是只在状态工具调用后才能看到局部更新；
- 完整历史通过 ref 读取，不把大 JSON 塞给模型；
- 未知 question/entity ID 返回 binding_error，不猜第一个 required。

### D. SourceFrameLocator、模型 ABI 与正文门

- source_frame 全链保留，严格否定端到端反例通过；
- 模型只给业务参数、可选问题/假设引用和简短理由；
- 平台推导成本、覆盖、幂等、权限与 Trace 元数据；
- Harness 原文只作为候选，最终正文必须由通过政策的 Claim 与明确 unknown/partial 组成；
- ReAct 外层和工具内所有模型调用统一进事前预算、041 成本与实际用量；墙钟不再各算一套。

**退出门**：

- 换视频不再出现旧 scope；
- 新目标不再覆盖旧 question；
- 两条不同 Claim 能分别通过/拒绝；
- VLM 原文可从 Observation 回溯；
- 模型工具响应中包含最新调查状态；
- SourceFrameLocator → Coverage → 否定门真实反例通过。

## Phase 2｜第 3–4 周：按政策接复核，真正完成一次调查

1. T172：由 ClaimPolicy 派生 ReviewProfile，接 formal/content/reasoning/independent 按需层；
2. 内容复核实际读取像素和原始产物；同模型同上下文不算独立；
3. 复核拒绝 → Claim revision + 子问题 reopen + 有预算重入；
4. T174：indexed-only 不得抵消语义缺口；
5. T175：生产接线门，但按**用户可达调用图**检查，不能只静态搜索函数名；
6. answered/partial/unknown/blocked 四态真实可达，回答只消费 body-eligible Claim；
7. 增量 Trace projection 和 1K/10K 事件压力门，避免主链刚通就二次方退化；
8. 收编多视频、async deep、statistics/monitoring/superpod 与 Session API 的生产 runner；
9. 打通 pending ToolInvocation → 同 hash 确认 → approved revision → 后台执行 → 同 Session 回写；
10. `resume` 必须能由 worker 接管，不再只置 queued。

**退出门**：一个简单问题可合法 answered；一个复杂问题可 partial；假前提正确拒答；复核不支持能重查，而不是永久 unknown。

## Phase 2E｜与 Phase 1–2 并行：小而可信的独立尺子

1. 先把 MINERVA runner 接到 Session，不实现旧 `run_once`；
2. 先跑 12 个覆盖三类题型和三档时长的 pilot，验证逐题记录、失败保留、判分、replay；
3. 同模型同预算跑 single-frame / uniform / dense-full-clip / fixed-window；随后补 no-memory / no-index / no-verifier；
4. 选项 shuffle，防止“看选项猜答案”被误当视频理解；
5. 自有 GT 先完成 20 例双标，再扩 80 例/54 双标，不要先追求“80×5×7”的大矩阵而实际 GT 仍为 0；
6. n=30 只作 provisional；要讨论错误确认率 ≤5%，至少 60 个独立 source groups 并报告 CI 上界。

**退出门**：有第一份 Agent vs 最强简单基线的逐题、逐证据、逐成本对照，哪怕结果是 Agent 不如基线。

## Phase 3｜第 5–8 周：对象级推理与动态策略增量

1. 开放词汇指称 Provider（文本/参考图 → 候选框 + 依据；失败不猜闭集类别）；
2. tracklet/entity 跨块连续性和断裂保留；ReID 只做候选；
3. 人—物关系、持有/交接、动作实例与行为者候选；
4. AND/OR 问题图和反证驱动重排；
5. 派生产物缓存与三轮追问质量—成本对照；
6. 记录 DecisionRecord，比较模型策略、固定策略和最强 dense 基线。

**退出门**：

- 时间/状态、持有/交接、重复动作/行为者三类题都有独立开发集；
- 反事实动态测试全过；
- 模型策略相对简单基线有明确增益，或诚实得出“当前不值得用 Agent”。

045 对象级感知可在这个阶段按既有路线立项；不要在主链语义尚未稳定时再开一轮新感知大建设。

## Phase 4｜第 9–13 周：独立 held-out、压力与 cutover 决策

- 跑独立 held-out，n=5 只做真正需要的核心臂；
- 做取消、恢复、撤回和跨轮记忆；
- 做少量 10–15 分钟状态压力测试，不宣称 30–60 分钟通用能力；
- 形成逐例答案 × 证据 × 成本报告和失败分类；
- 只有当严格任务成功、证据有效、错误自信和成本/人审收益同时成立时才 session-only；否则保持 assisted/provisional，甚至采用简单基线。

**90 天只应交四件东西：**

1. 能合法结案和改判的真实单视频闭环；
2. 三类题型的独立数据集；
3. Agent vs 最强简单基线的质量—成本报告；
4. 动态反事实与状态扩展性报告。

不要再交一份新架构规格。

---

## 9. 后续更大目标应怎样排队

| 目标 | 建议时点 | 前置条件 |
|---|---|---|
| 真实 30–60 分钟调查 | G2 后，约 4–9 个月 | 增量 projection、缓存、独立 GT、取消恢复、长时素材 |
| 真正多机位联合调查 | 单源可靠后 | 非副本素材、时钟/拓扑/ReID 候选、父级假设驱动调度 |
| 真实 ASR 与音视联合 | 单源视觉稳定后 | ≥5 段有音轨素材、词级时间戳、五态与音视关联 |
| 交通 certified compound skill | 有独立质量门后 | 交通 GT、基线、parity、灰度/回滚、人审 |
| 第二个非交通时序领域 | 上述三类题可信后 | 只加 Pack/Provider/评测，不写新 pipeline/Planner |
| 017 在线值守 | 离线调查稳定后 | 不另建 Agent，复用同一 Session/工具/证据 |
| 医疗、公共治安高风险扩展 | 最后 | 专用数据、合规、人审 SOP、隐私和风险边界 |

“交通、医疗、教学、体育、治安、影视都能用”不是一次模型升级能完成的。每领域都需要独立 GT、判据、测量、负样本和成本曲线；通用内核只能减少重写，不能免除领域验证。

---

## 10. 以后用什么指标判断“像不像 Claude Code”

不要再以 spec 数量、任务勾选率、工具数量、库文件数或测试数量衡量。至少看以下八组：

1. **任务结果**：完整正确、部分正确、合理/错误拒答、错误答案、错误确认；
2. **证据有效性**：引用可访问率、内容支持率、逐 Claim 政策满足率、测量有效率；
3. **覆盖诚实**：声明与实际帧点/ROI/模态一致率、未声明空洞、错误强否定；
4. **动态策略**：观察依赖率、错定位恢复@2、改判延迟、无效/重复动作率、反证后资源转向率；
5. **停止质量**：可完成任务 answered recall、 answered 中门禁真满足率、partial 是否忠实；
6. **记忆与成本**：同题/追问质量保持下的模型/CPU/解码节省、错误复用率、撤回传播率；
7. **扩展性**：1K/10K/100K 事件墙钟与内存、长会话是否增量、取消恢复一致性；
8. **相对价值**：Agent vs 最强简单基线的严格成功率、错误自信、token/墙钟/人审分钟数。

如果动态 Agent 不能在**同模型、同预算、同独立复核**下稳定优于最强简单基线，就不应为了“像 Claude Code”而保留复杂控制面。

---

## 11. 当前允许与禁止的对外表述

### 可以说

> 平台已具备真实模型驱动的视频取证工具循环、统一 InvestigationSession 和较完整的证据/预算/恢复机制；已用外部 MINERVA 冒烟发现并修复真实工具契约问题。当前正在补齐对象级语义状态、内容复核与合法结案，通用深度推理质量仍待独立对照验证。

### 不应说

- “已经是视频分析领域的 Claude Code”；
- “统一调查闭环/四层复核/强否定已生产可用”；
- “任意视频都能通用深度推理”；
- “长视频、多机位、电影理解已经验证”；
- “外部 smoke、fixture、parity 或任务勾选证明准确率”；
- “装一个 Pack 就能进入新行业”。

---

## 12. 本轮实际验证与边界

### 本地执行

```text
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/session/test_graph_builder.py \
  tests/unit/session/test_real_model_tool_contract.py \
  tests/unit/session/test_session_coverage_contract.py \
  tests/integration/test_session_typed_coverage_gap.py -q

结果：13 passed, 1 xfailed
```

xfail 正是 `test_production_path_actually_runs_the_content_review`：生产路径仍不调用 `adjudicate_candidate`。

```text
PYTHONPATH=src .venv/bin/python -m pytest \
  tests/unit/session/test_session_object_tools.py tests/unit/test_eyes_tools.py -q

结果：54 passed（仅证明当前未提交 T184/ROI 修复的本地机制，不是生产或真实模型验收）

```text
check_session_status.py --check  → 145/182 tasks complete
check_session_architecture.py --check --json → ok=true
```

架构门当前是 committed-tree 的 legacy-no-growth + reviewed-fingerprints，**不等于生产 session-only 已全部收口**。

三个本地纯函数探针分别确认：

- 新问题复用 `q_turn_1` 并覆盖旧目标，类型仍为 `scene_attribute`；
- 切换视频后 scope 仍是旧视频；
- 选中 MINERVA 66 题对应的 22 个视频文件均在本机存在。

### 未做

- 未重跑真实付费网关、完整 MINERVA 基线、长视频、多机位、ASR 或浏览器；
- 未提出任何新的准确率、召回率、成本下降或竞品优势数字；
- 旧真实运行只按原 validation/commit 的证据口径引用；
- 本报告评估的是通用视频深度推理目标，不否定交通专用管线、电影 BUILD、平台安全与离线契约资产。

---

## 最后一句判断

**你们现在最缺的不是“更多视频工具”，而是让已有工具产生的证据真正改变调查状态，并让改变后的状态再决定下一步。**

当系统能够做到：

> 看见异常 → 形成或否定假设 → 换窗口/换方法追对象 → 复核后改判 → 在独立任务上证明自己比简单抽帧更可靠且更划算，

才算真正开始接近“视频分析领域的 Claude Code”。
