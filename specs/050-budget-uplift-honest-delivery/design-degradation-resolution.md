# 050 设计提案：勘查交付可靠性（让"answered"可达，而不是把降级藏起来）

**状态**: 提案 / 未实现（2026-11-20）。本文是对 validation §5 审计的系统性求解设计，组织 T018–T024。
**性质**: 设计/研究产物。若批准实施，建议独立成 spec（暂定 051，需走 `specs/_registry` 分配），
因为它超出 050"预算翻倍"的范围，触及 043 停止门/交付/复核/记账整条管线。
**宪法对齐**: V（诚实降级，绝不把失败写成成功）、IX（effort 是投影不是闸门）、XII（041 单一事实源 + 证据可审计）。

---

## 1. 问题的正确 framing

### 1.1 不是"门太严"，是"门在坏事实上推理 + 义务不可履行 + 粒度太粗"

审计（validation §5）证明：上午三条 run 都**不是预算杀掉的**（331s/1248s/278s « 1800s/3000s），
而是模型主动停止后被 StopPolicy 打回。降级码的来源分三类：

1. **坏事实**（A 成本竞态 / B trace 限值 / E 不落库）：门消费的预算余额、证据、复核记录本身是 corrupted/missing。
   门 fail-closed 是**对的**——它在如实拒绝基于坏事实的"成功"。错的是喂给门的事实。
2. **不可履行的义务**（C 通用交付占位 / 单一通用问题）：契约创建了管线根本不去履行的 required 义务
   （通用 "List" 永远 pending；q_turn_1 闭合要求全部命题通过）。这类降级与答案质量无关，**结构上必然**。
3. **真实错误被正确拦截**（D 综合与已采证据矛盾）：复核拒得对。这是价值，不是噪声。

### 1.2 恶性循环（为什么"基本都降级"且无法自愈）

```
并行工具共享 scope.cost_entries
   → 成本错位 + unknown 回退条
   → ledger balance_state=unknown
   → StopPolicy: budget_balance_unknown (fail-closed)
   → can_continue=False（要求 not unknown_balance）
   → 补证重入被锁死（service.py:1533）
   → 复核拒绝生成的 hyp_reopen（带 next_actions）只记录、never 执行
   → 永久 partial/unknown
```

**关键洞察**：定向补证重入机制**已经建好且设计良好**（runtime.py:2690+ 的 `[VERIFICATION_REOPEN]`
反馈：只补查分歧窗、保留已验证时段、合并全片）。它不工作的唯一原因是上游记账 bug 把余额弄成 unknown。
**修好记账，自愈环就通电**——这是最高杠杆点。

### 1.3 被混淆的三件事（架构层面的根因）

当前把三个本应分离的维度揉在一个 turn 级 all-or-nothing 判定里：

| 维度 | 应然 | 实然 |
|---|---|---|
| **执行覆盖**（看够没有） | 如实报告 seen/unseen，与预算解耦 | 与预算余额耦合，余额 unknown 全盘 unknown |
| **命题认知态**（每条结论 verified/rejected/undetermined） | 逐命题独立判定、独立交付 | 单一 q_turn_1，一条被拒 → body 清空 + 问题永久 open |
| **交付履行**（要求的产物给没给） | 具体产物 + 真实校验 | 通用 "List" 占位，无人履行 |

**求解的核心 = 把这三件事解耦，各自做对，再组合出诚实的总状态。** 不是放宽门。

---

## 2. 设计原则（不可妥协）

- **P1 绝不放宽诚实门换取"answered"**。把门改松 = 违反宪法 V = 把失败包装成成功。降级率下降必须来自
  "消除结构性/bug 性降级"，不是来自"少报降级"。
- **P2 先修事实，再谈判定**。门是对的，喂坏事实进去得到的降级是"正确的降级"。先让事实正确（记账/传输/落库）。
- **P3 义务必须可履行且被履行**。required 交付/问题必须是管线能产出并真实校验的；履行不了就显式声明 missing（诚实），
  但目标是履行它，不是留个永远 pending 的占位。
- **P4 粒度到命题**。验证/交付/重开都以命题为单位；总状态是组合（answered / partial_verified / unknown / blocked），
  让"验证了 2/3 并如实隔离第 3 个"呈现为 partial_verified，而不是全盘 unknown。
- **P5 修复环必须通电**。复核拒绝 → 定向补证 → 再复核，必须能真跑（依赖 P2 的余额已知）。
- **P6 综合必须看证据**。最终答案从证据图 + 观察全文综合，不从折叠后的指针记忆综合。
- **P7 全程可审计**。claim/复核/成本入 041 + 证据存储（宪法 XII），降级码背后的原文事后可查。
- **P8 无 GT 不宣称准确率**。可宣称的是机制级、可测量的改善（降级码减少、覆盖率上升、重入跑通），不是"更准"。

---

## 3. 分层求解（L0–L5，按依赖与杠杆排序）

### L0 — 让事实正确（记账）【P0，一切的前提】

**L0.1 逐调用成本隔离（T018）**
- 根因：工具闭包共享单个 `scope.cost_entries`；Phase A 多线程并发 append，Phase B `_take_cost_entries`
  清空整个共享列表（agent_runtime.py:310 append / 353-356 drain）。
- 设计：用 **contextvar 持有"当前调用成本收集器"**。`asyncio.to_thread` 会复制 context（标准库行为），
  每个 Phase A worker 在调用 handler 前 set 一个**全新收集器**，兄弟线程互不可见；同步路径同样 set。
  `_record_model_call/_record_local_work` 改为 append 到 contextvar 收集器（无则回退 scope，兼容旧路径）；
  `_take_cost_entries` 只 drain 本调用收集器。Phase B 拿到的就是本调用自己的条目。
- 附带：invocation `started_at/ended_at` 覆盖 Phase A 实际执行段（当前只覆盖 Phase B 提交段，seq14 跨度 109ms vs 视觉 wall 7s）。
- 验收（确定性）：并发 N 个 mock 工具调用，断言每个 invocation 的成本条目数/归属正确、无 unknown 回退条、
  ledger 各维度 used 非 None；`balance_state` 在限额内为 within_limit。
- 风险：contextvar 在 SDK 内部若再开线程需确认传播；回退 scope 路径保证不破坏 plain ReAct。

**L0.2 主循环模型调用入账（T015）**
- 根因：ReAct 主循环 LLM 调用不入 ledger → wall/model_calls/tokens 维度 used=None → balance unknown；
  实测 ledger wall 199s vs 实际 331s。
- 设计：在 `completion_rail.after_model_call(ctx)`（已存在，每次主循环调用后触发，ctx.ai_message 可取）
  或模型 client 包装层，把主循环调用的 wall/tokens/call_count 作为 `direct_model` 条目注入 session ledger。
  **需先做小 spike 确认 ai_message 的 usage 可得性**（不可得则记 wall+call_count，tokens 显式 unknown 而非 0）。
- 验收：真实/模拟主循环后 ledger wall ≈ 实际墙钟（误差 < 工具并发重叠），model_calls.used 非 None。
- 诚实：usage 提取机制未完全 trace，标记需 spike；不得把未知 token 写成 0。

> L0 完成即打通恶性循环：余额已知 → `can_continue` 可为 True → 已建好的定向补证重入通电。

### L1 — 让证据传输稳健（trace 限值）【P0，独立高杠杆】

**L1.1 测量载荷摘要入 trace，全量入证据存储（T019）**
- 根因：`run_events.py:287` 数组上限 256；拥挤窗口 detections 304/614 → `unsafe_trace_payload` →
  视觉/检测工具中途失效 → 地铁 run 47% 时长未细看；失败不落日志（审计盲区）。
- 设计（符合 XII：trace=事实/指针，证据存储=全文）：在 工具→trace 边界把测量载荷**投影为有界摘要**
  （counts/track_ids/有界样本 + 指向 observations 全量的 artifact ref），全量 detections 留在证据存储。
  secrets/敏感键检查**仍 fail-closed**；仅对"已类型化的测量数组"做摘要，不放宽安全边界。
  拒绝 details 必须落日志（code+path+limit）。
- 备选：按类型参数化数组上限（次选，摘要更符合架构）。
- 验收：构造 614 条 detections 的载荷，断言 trace 写入成功（摘要）、全量可在证据存储读回、secrets 仍被拒、
  拒绝有日志。真实地铁视频重跑：视觉工具不再中途失效，覆盖率显著上升。

### L2 — 让义务可履行（契约）【P1，消除结构性必降级】

**L2.1 交付解析 + 履行校验（T020）**
- 根因：core.py:1500-1525 关键词 "table"→通用 required "List"，会话路径无履行逻辑 → 永远 pending。
- 设计：把结构化提示词解析为**具体交付项**（Table 1=事件时间线表、Table 2=汇总表），各带校验策略
  （答案是否含该类型良构表格、列是否齐、是否有证据引用）。turn 末新增**履行步骤**：校验答案中的表格 →
  置 delivered + validation 通过；履行不了 → 显式 missing_reason（诚实）。通用 "List" 不再作为 required 占位。
- 验收：含 Table 1/2 的提示词 → 生成 2 个具体交付项；答案含良构表 → delivered；缺表 → 显式 missing 而非静默 pending。

**L2.2 问题分解 + 终态协议（T021）**
- 根因：单一通用 q_turn_1（statement=None）；闭合要求全部命题通过；模型不知合法终态枚举
  （用 "answered" 被拒 ×2、缺中文 reason ×1）。
- 设计：结构化任务分解为子问题（时间线/汇总/最难时段…），各自独立闭合；工具 schema + 提示词**暴露合法终态枚举**
  （satisfied/falsified/undeterminable/capability_blocked/cancelled）与双语 reason 要求；
  子问题闭合基于**其自身已验证命题子集**，被拒命题单独跟踪（接 L3）。
- 验收：模型不再产生非法终态/缺双语错误；一条命题被拒只重开其所属子问题，不污染其它子问题。

### L3 — 让判定有粒度、可修复（组合状态 + 重入）【P1，依赖 L0/L2】

**L3.1 部分可信交付状态（T022）**
- 设计：StopPolicy 输出区分 `partial_verified`（存在已验证并交付的命题子集，其余显式 unverified/rejected）
  与 `unknown`（无任何已验证命题）。答案**已经**并列"verified / [Unverified·Reopened]"——状态机镜像它。
  这不是放宽诚实：是把真相报得更细。`answered` 仍要求全部 required 子问题 satisfied + 全部 required 交付 delivered + 余额已知。
- 验收：2/3 命题通过的场景 → partial_verified（非 unknown）；全通过 → answered；全拒 → unknown。

**L3.2 补证重入通电验证（依赖 L0.1/L0.2）**
- 设计：余额已知后，`continue_investigation` 在有 reopen 指令 + 可执行动作 + 预算时为 True；
  验证已建好的 `[VERIFICATION_REOPEN]` 反馈真跑（只补查分歧窗、保留已验证时段、再复核）。
  评估 max_reentries=1 / 370s 对 30min 视频定向补证是否够用（定向补证便宜， likely 够；不够再调，属 tuning）。
- 验收：构造"复核拒绝→重入补证→再复核通过"的端到端用例，断言重入实际执行且最终状态改善。

### L4 — 让综合看证据（模型质量）【P2，最难，依赖 L1/L5，需消融】

**L4.1 答案从证据图综合，而非折叠记忆（T024）**
- 根因：ReAct 为适配窗口折叠上下文（地铁 47 次 fold；暴力 148k→10k tokens 后 20s 出答案），
  模型用折叠指针写最终答案 → 与已采证据矛盾（D）。
- 设计：分离"迭代上下文"（折叠，用于选工具）与"答案综合"（看证据）。把现有 `_synthesize_partial_wrapup`
  （超时兜底已做独立综合调用）**泛化**：最终答案统一从**证据图的已验证 claim + 其引用观察全文**综合，
  不论循环是否触顶。每条命题必须引用具体观察，复核对照这些观察。
- 取舍：多一次有界模型调用；改变收尾流。需评估成本/延迟。
- 验收 + 诚实：做**折叠→矛盾率消融**（同一视频，综合看全文 vs 看折叠指针，比较被拒命题数）。
  因果未消融证实前，不得宣称"折叠导致矛盾"为定论（当前仅相关）。
- 配套减空转：zoom ROI 契约提示、同窗重复 track 去重、合法终态提示（接 L2.2）。

### L5 — 让全程可审计（落库）【P1，基础，宜早】

**L5.1 证据图落库（T023，宪法 XII）**
- 根因：会话路径 graph_loader 只读内存（core.py:3095-3100）；三 investigation 的 edges/findings 均 0 行；
  复核原文进程后不可恢复。
- 设计：会话路径接 `EvidenceGraphStore.save_graph`，claim/四层复核/成本入
  `investigation_evidence_edges`/`investigation_findings`；与 041 trace 对账。
- 验收：run 结束后 DB 可查回 claim 与逐层复核 verdict/原文；降级码可溯源到具体复核记录。

---

## 4. 依赖与排序

```
L0.1 成本隔离 ─┐
L0.2 主循环入账 ┼─→ 余额已知 ─→ L3.2 重入通电 ─┐
L1.1 证据传输 ─┤                              ├─→ 真实回归（降级率/覆盖率）
L5.1 落库 ────┤                              │
L2.1 交付履行 ─┼─→ L3.1 部分可信状态 ─────────┘
L2.2 问题分解 ─┘
L4.1 综合看证据（依赖 L1/L5；需消融；最后迭代）
```

- **第一波（P0）**：L0.1 + L0.2 + L1.1。修完事实层，恶性循环断开、视觉工具不再中途失效、重入通电。
  预期：budget_balance_unknown 消失、覆盖率上升、复核拒绝能自愈。**这是降级率下降的主因。**
- **第二波（P1）**：L5.1 + L2.1 + L2.2 + L3.1。消除结构性必降级，呈现部分可信。
- **第三波（P2）**：L4.1 + 消融。提升内容正确性（最难，迭代）。
- L0/L1/L5 彼此独立可并行；L3 依赖 L0+L2；L4 依赖 L1+L5。

## 5. 验证策略（三层，不宣称无 GT 的准确率）

1. **确定性单元/契约测试**（每层都有，见各层验收）：并发成本隔离、trace 摘要投影、交付履行、
   部分可信停止策略、重入端到端、落库可查回。这些是机制正确性，可离线证明。
2. **真实网关回归**（T013 扩展）：对**同样 3 条上午视频 + 同样提示词**重跑，前后对比：
   降级码集合、覆盖率（seen/unseen）、verified vs rejected 命题数、重入是否执行、答案结构。
   这是机制级、可测量的改善证据。
3. **消融**（L4）：折叠 vs 全文综合的矛盾率对照，证实/证伪因果。
- **可宣称**：结构性降级消除、覆盖率上升、重入跑通、可审计性恢复（均有测量）。
- **不得宣称**：准确率/召回提升（无独立 GT）；折叠→矛盾因果（消融前）；复核本身准确（无 GT）。

## 6. 风险与取舍

- **成本/延迟上升**：L4 多一次综合调用；L0.2 主循环入账可能暴露真实预算消耗更快（这是诚实，不是退步）。
- **contextvar 传播**：SDK 内部若再开线程需验证；回退 scope 路径兜底。
- **主循环 usage 可得性**：需 spike；不可得则 tokens 显式 unknown，不写 0。
- **契约解析鲁棒性**：结构化提示词多样，解析需保守（解析不出 → 退回 answer-only，不造不可履行义务）。
- **部分可信状态被误读为"成功"**：前端必须清晰区分 partial_verified 与 answered（徽章/文案），
  否则用户把"部分验证"当"全部验证"——违反 V。需配套前端文案（双语）。
- **范围蔓延**：本设计触及 043 核心管线，建议独立 spec + 架构 baseline 评审 + 分波 PR，不 big-bang。

## 7. 待用户决策

1. 是否批准按 L0→L1→L2/L5→L3→L4 分波实施？第一波（L0.1/L0.2/L1.1）是否先行？
2. 是否独立成 spec 051（走 registry 分配 + 架构门禁），还是继续在 050 下推进？
3. L4"答案统一从证据图综合"是较大流程改动，是否纳入本期，还是先做 L0–L3 看降级率下降再定？
4. 部分可信状态的前端呈现口径（partial_verified 徽章/文案）需产品确认，避免被误读为完全成功。