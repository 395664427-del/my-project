# Research: 052 勘查工具链可靠性修复

**Date**: 2026-11-20 | **Status**: 完成（行号以当前工作树为准）

Phase 0 研究结论。每条 = 决策 + 证据 + 备选。所有结论已在本会话逐行核实（含外部 Gemini/Grok 报告的交叉验证）。

## R1 · D1（contact_sheet 引用重复）修复位置

**Decision**: 在观测信封构造侧（`session/invocation.py` `observation_envelope`）对 `raw_artifact_refs` 展开结果按 `(kind, artifact_id)` 去重、保留首次出现顺序；`agent_runtime._frame_coverage` 的"时间点→拼图工件"展开逻辑保持不变（映射信息由 `timestamps` + `layout=contact_sheet` + 每表面板数可重建，不需要重复引用承载）。

**Rationale**: 拒绝点在 [run_events.py:476]（jsonschema 校验失败 → `invalid_trace_event`，schema `EvidenceRefs.uniqueItems` 冻结不可改）；净化必须发生在写入前。信封是所有工件引用进入轨迹的唯一漏斗（`agent_runtime.py:1245-1257` 展开 → `invocation.py:218-224` 构造），单点修复覆盖 scan 与手动 `layout=contact_sheet` 两种入口。

**Alternatives**: 改 schema 允许重复（否决：041 契约冻结）；在展开处不复制引用（否决：丢失"每时间点对应哪张表"的对齐意图，且信封侧仍有其它重复来源的可能）。

## R2 · D2（coverage_cube 全量快照）安全剥离 —— **已移交 051/DSH（2026-11-20 17:30），本节仅存档决策，不作为实现指令；052 只保留 T019 验证判据**

**Decision**: `_session_outcome`（`agent_runtime.py:502-520`）从 working_set 中**整体剥离** `coverage_cube`（当前只剥 `source_observations`），finished 载荷不再携带累积 records；覆盖权威 = `observed.coverage_delta` 增量事件 + 进程内 `scope.coverage_cube`。

**Rationale**: 全部下游读者吃的都是**内存对象**：`runtime.py:3333/3720`（`self.working_set.coverage_cube`）、`service.py:1008`、`stop.py:467`、`graph_builder.py:1021`；`graph_builder.py:772-774` 的 `from_snapshot(Mapping)` 分支服务于显式传入的 snapshot（migrate/legacy 路径），不读 trace finished 载荷。session/ 下 grep 无任何代码从 `finished.payload.result.working_set.coverage_cube` 重建状态。045 已开先例（剥 `source_observations` 修 depth>12）。宪法 XI 明文禁止全量快照内嵌——本修复是落实而非变通。

**Alternatives**: 摘要化（counts-only）后保留（否决：无读者，纯增维护面）；提高 1MiB 上限（否决：上限是 fail-closed 安全线，且不解决随步数线性膨胀）。

**实现期校验点（进 tasks）**: 需跑一次"仅凭 trace 事件重建覆盖"的既有测试（041/043 有重建用例），确认 `coverage_delta` 路径自足；并确认断点恢复（V27 会话接续）不从 finished 载荷读 cube。

## R3 · D3（复核归一词表 + all-or-nothing 解析）

**Decision**: ① `roles/verifier.py:140-146` `_JUDGE_ALIASES` 扩词：`verified/confirmed/partially(partially supported)/yes` → supported；中文 `支持/部分支持` → supported(partially→仍 supported? 见下)、`不支持` → unsupported、`无法判定/不能判定` → undecidable；② `session/verify.py:1202-1260` `_parse_judge_response` 改逐 aspect 容错：单个 aspect 的 content/reasoning 解析失败 → 该 aspect 记 `undecidable`，**不再整次返回 None**；整体结构非法（非 Mapping/无 aspects）仍返回 None。

**Rationale**: 现状 `verify.py:1233/1241/1248/1253` 任一 None 即整次作废 → `judge_error` → `reviewer_unavailable` reopen。逐 aspect 容错与既有"模型失败一律落 undecidable"语义（`verifier.py:150` VerifierError 注释）一致。**部分支持的语义裁定**：`partially supported` 映射为 `supported` 会夸大——裁定为映射 `undecidable`？否：复核三态无 partial 档，且 review 层的 body_eligible 要求 content/reasoning 双 supported，把 partially 映射 undecidable 更诚实。**最终词表**：`partially supported`/`部分支持` → undecidable（宁不确定，宪法 V）；`verified/confirmed/yes/支持` → supported；`不支持` → unsupported；`无法判定` → undecidable。`loop/verdict_map.py` 的 UnknownState 抛错语义不动。

**Alternatives**: 判定失败时自动重问一次（否决：本轮范围外，成本与提示词工程属 053 复核质量专题）。

## R4 · D4（planning_rail 假缺口）区间合并

**Decision**: `harness/rails/planning_rail.py:104-119` 判定前先对 `inspected_ranges` 做排序 + 相邻/重叠合并（阈值：区间端点相接即并，无容差——与覆盖账本口径一致），再用"任一合并后区间完整包含粗扫段"判定。

**Rationale**: 纯函数改动；实测失败场景（0–6/4–10/8–14/12–16.6 不含 0–16.6）即回归用例。测试加在既有 `tests/unit/session/test_harness_rails.py`（planning_rail 无独立测试文件）。

**Alternatives**: 覆盖账本侧重算（否决：账本按工具调用分区记账是正确口径，缺口判断是 rail 层的展示问题）。

## R5 · D5（同模型复核）三处协同 + 温和解锁 —— **已移交 051（DSH 豁免法 core.py:1747 已落地，2026-11-20 17:30），本节仅存档被否决的备选设计；052 只保留 T020 验证**

**Decision**（方案 C，交架构 baseline 评审拍板）:
1. **事实标注**：`session/runtime.py:3317/3323` — 同模型但复核真实在隔离上下文（独立 `v-verifier` 提示词 + 全新 `review_hash` + 真实重看像素）时，`context_hash` 保留真实 `review_hash`（不再覆盖成 producer_hash），`basis="same_model_isolated_context"`（新值）。`different_model` / `same_model_same_context`（真正同上下文复述）语义不变。
2. **独立性光谱**：`session/independence.py:420-429` — 同模型 + 不同上下文 + 复核方法(method_id)不同 → 新评估结果 `isolated_review`（不再是 reject `same_model`）；`same_model_same_context` 仍 reject；`independence.status` 枚举扩为 `independent | isolated_review | rejected`。
3. **要求接线**：`eval/investigation/review.py:451` — `independent_ok = status ∈ {independent, isolated_review} or not require_independent`；`core.py:1691-1716` `_session_contract` 的 `independent_verification_required` 改为读 `EffortProfile.require_independent_review`（`effort.py:152/271/300/329`：medium=False，high/max=True）而非无条件 True。
4. basis 枚举三处同步（`independence.py:44`、`verify.py:149`、`review.py:51/89`），持久化枚举只增不删（旧记录零迁移）。

**Rationale**: 关键证据链：`independence.py:425-426` 同模型即使上下文不同也 reject `same_model` → 只修标注不解锁；`review.py:451` 的 `require_independent` 已是参数、`effort.py` 已有档位开关但 `core.py:1716` 无视之（049 定义其为"严格度"四维投影之一，宪法 X）。`isolated_review` 如实表达"同权重同偏差、但隔离上下文+独立提示词+真实重看像素"——比 `independent` 弱、比 `same_model_same_context` 强；产物/审计继续暴露 basis，用户可见"这是同模型隔离复核"（诚实，宪法 V）。

**Alternatives**: 方案 A（isolated_review 直接等同 independent）——否决，抹平光谱不诚实；方案 B（只修标注不解锁）——否决，单模型档案下 answered 仍数学不可达，spec US5 验收场景 1 不满足。**若 baseline 评审否决方案 C，US5 按 spec Assumptions 独立降级出本 spec，其余七项不受影响。**

## R6 · D6（"count" 子串误判）词形收敛

**Decision**: `core.py:1634` 计数触发词从裸 `"count"` 收敛为短语级正则：`\bhow many\b`、`\bcount (of|the|number)\b`、`counting`（动名词）+ 既有中文词族（多少人/人数/数量/总数/几个…）。表头 `| Count |` 不再命中。

**Rationale**: 词边界 `\bcount\b` 不够——表头里 Count 本就是独立词。短语级匹配保真语义（问计数才触发），回归风险低（"how many" 路径不变）。测试覆盖：表头 Count 不误判、how many/多少人 命中不回归。

## R7 · D7（完成门 fail-open）收口

**Decision**: `session/runtime.py:2627-2667` `_live_completion_evaluator`：剩余调用次数**不可知**（`known_rems` 空）时不再跳过覆盖检查——照常评估缺口并返回 partial + 理由；剩余已知且 `<3` 时仍评估缺口，若有缺口返回 partial（理由注明预算不足以补看，交给外层收尾/StopPolicy 如实落 `resource_limited`/partial），**任何存在缺口的分支都不得返回 `answered`**。

**Rationale**: 现状 `if known_rems and min(known_rems) >= 3:` 的 else 落到 `answered`（2667）——余额未知 ⇒ 放行，与宪法 V fail-closed 相悖，且与 L0.2"usage 不可得不入账"形成"越读不出越放行"的恶性互动。消费方仅 `runtime.py:2879` `stop_evaluator`，改动面封闭。

## R8 · D8（词表 + 重试）

**Decision**: ① `loop/question_facts.py:121-127` `EVENT_TERMS` 追加（zh）：车祸、暴力、持刀、伤人、打人、群殴、袭击、抢劫、坠落、人流、客流；（en）：car accident、violence、armed with、knife、assault、attack、robbery、fall from height、crowd flow、passenger flow、brawl（fight 已有）。既有词零改动（extend-never-rename，宪法 VII 精神）。② `agent_runtime.py:2042-2047` 观察 `RunConfig(max_retries=0→1)`；`scene_guard.py:99` probe 同改 1（只读闭集问题）。其余调用点（VQA retries=2、assistant 1）不动。

**Rationale**: 只读幂等调用重试一次无副作用风险；LLMClient `max_attempts=max(1, retries)` 已有正确语义（4xx 不重试、5xx/429 重试）。probe 失败仍"判不出来≠不适用"放行，重试只是降低误放行率。

## R9 · 外部 handoff 采纳与拒绝清单（2026-11-20 17:35）

外部 handoff（Gemini）Wave1-3 方案与本 spec 对账结果：

**采纳（进 052）**：T003 全链路验收增强（append_trace_event 真实 schema 校验 + refs==24/timestamps==96/partition=="sampled"）；T009 差集法（合并容差 0.25s、残余 ≥1.5s 才计缺口、输出精准残余子区间）；T015 模板区剥离；FR-012 重入墙钟缩放（`max(370, wall_s×0.85)`，显式传参优先，不动 handle_turn）；FR-013 纯文本早退兜底（<80 字过渡话术 + ≥2 有效观察 → 必走收尾综合）。

**拒绝/移交（不进 052）**：W1-A2 cube 剥离（051/DSH 在做，其"80 次调用 finished <32KiB 恒定"验收线并入 T019 判据）；W1-B1 单模型复核变体（051 豁免法已落地；该变体还引用了本仓不存在的 `high_risk_event` 命题型与 `not_independent` 状态——**词汇错误，执行前须核对枚举**）；Track C 翻译五项（DSH 正在改，执行即冲突）；W1-A3 VWM 重写 / W1-B2 命题切分与复核取帧 / W1-B3 并发隔离（→ 053 复核质量与记忆专题）；Wave 2-3（→ 053+ 路线图，四原语+台账计算器设计质量高，值得整段继承）。

**保留态度**：KV Cache 失效归因（"每轮改写 system_messages[0]"）未证实（planning_rail 实际走 prompt_builder section、VWM 有 rev 抗抖注释）——"无实质变化不注入"作为 053 实现原则采纳，"逐字节不变"不写死为验收。

## 交叉确认（非本 spec 修复，防误伤）

- **不动**：`loop/dispatch.py`（033 分发指纹 dbc4c5f9 必须不变）、`session/stop.py` 判定语义（只经 R5 影响 independence 输入）、`harness/visual_working_memory.py`（6000/110 截断属 053）、收尾 `items[:48]`（053）、系统提示词（窗口数自适应属 053）。
- **门禁预期**：`core.py` `_session_contract`/`_infer_session_claim_types` 为模块级函数（非 handle_turn 本体，if 数不变预期）；`runtime.py` `_adjudicate_evidence_graph`/`_live_completion_evaluator` 若受 043 架构指纹覆盖则需显式评审登记（tasks 里单列门禁任务）。
- 多会话工作区：实现按主题分组提交，禁 `git add -A`。
