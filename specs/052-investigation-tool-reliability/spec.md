# Feature Specification: 勘查工具链可靠性修复（Investigation Tool-Chain Reliability）

**Feature Branch**: `052-investigation-tool-reliability`

**Created**: 2026-11-20

**Status**: Draft

**Input**: 用户描述："长视频后半段大量未看、地铁人流统计大量不确定、车祸/打架输出时好时坏——预算翻倍后依旧；请系统性修复，按 speckit 规则来改。" 经三方代码级排查（本会话独立排查 + 两份外部报告交叉验证，全部结论落行号实证）锁定 8 项已生效缺陷。

## 背景与实证（2026-11-20）

050/051 已证明"普遍降级"与预算无直接因果（三条样片 331s/1248s/278s « 1800s/3000s 均主动停止）。本轮排查在统一会话链路（`handle_turn → InvestigationSession → ReAct 循环`，宪法 X）内定位到 8 项仍在生效的缺陷，均有代码行号与/或当日运行实证：

| # | 缺陷 | 实证 |
|---|------|------|
| D1 | ≥90s 的 contact_sheet 全局 scan：多时间点→拼图工件引用按 `idx // panels_per_sheet` 展开，同一 ArtifactRef 重复 4 份，写入轨迹时违反 041 schema `EvidenceRefs.uniqueItems` → 100% 被拒，模型被迫从 0s 慢爬 | 2026-11-20 地铁重跑 seq=19/21/23/25 四段 450s 扫描全拒 |
| D2 | 工具 `finished` 事件内嵌**累积全量** `coverage_cube.records`（每次调用塞全量、落轨迹前只剥 `source_observations`），约 35–40 步后撞 1MiB canonical 上限 → 此后所有工具结果被拒。T022 修的是检测数组，这是存活的第二膨胀路径 | 同日 16:50 重跑日志 76 次 `unsafe_trace_payload: canonical_bytes`；违宪 XI |
| D3 | 复核三态归一词表为封闭英文集（仅 supported/unsupported/rejected/undecidable 等 12 词），且单 aspect 解析失败使整次复核作废 → 措辞漂移即 `reviewer_unavailable` | `verifier.py _JUDGE_ALIASES`；051 暴力 run 复核失败路径之一 |
| D4 | 覆盖缺口判定用"单条已细看区间完整包含粗扫段"且不合并相邻区间 → 多段拼接覆盖整段仍判"未细看"，持续注入假缺口提示诱发重复观看 | 16.6s 事故片 4–6s 被反复细看 11 次、13–16.6s 7 次 |
| D5 | 单模型档案（fast==strong）下，复核实际使用隔离提示词+隔离上下文+真实重看像素，却被标 `basis="same_model_same_context"` 且独立性判不满足 → `answered` 数学不可达。**注**：这是 2026-11-17 的显式保守决策（注册表变更日志"诚实保持"），本轮属语义修订而非纯 bug 修复 | 051 暴力回归 6/6 命题三层全 supported 仍 `body_eligible=False` |
| D6 | 命题类型推断对英文 "count" 做子串匹配 → 提示词模板表头 `Table 2 | ... | Count` 使整轮全部命题被判 `unique_entity_count` | `core.py _infer_session_claim_types` |
| D7 | 完成门在"剩余调用次数不可知"时跳过覆盖检查直接判 `answered`（fail-open；与宪法 V 及 L0.2"usage 不可得不入账"存在恶性交互：余额越读不出，门越放行） | `session/runtime.py` 完成度评估分支 |
| D8 | 开放探索事件词表缺 车祸/暴力/持刀/伤人/打人/群殴/袭击/抢劫/坠落/人流/客流（zh 与 en 同缺）→ 同义问法走不同路径；只读视觉观察调用 `max_retries=0`，瞬时 5xx/429 即永久丢该窗口证据 | `question_facts.EVENT_TERMS`；`agent_runtime` 观察调用 RunConfig |

**范围边界**：本 spec 只修上表 8 项已实证缺陷。范式级改造（运行时排程的全片覆盖、计数/事件双交付、L4 证据驱动综合、46–119s 网格空洞、VWM 6000/110 截断重写、收尾观察尾丢、SubagentRail 做实）与控制台翻译闭环（T1–T4）**不在本 spec**，另行立项。

### 范围修订（2026-11-20 17:30 · 与 051/DSH 并行分工，避免同文件冲突）

本 spec 起草期间，另一会话（DSH）在 **051** 名下并行修复两项重叠缺陷，磁盘证据（最近 1 小时文件 mtime + 运行日志）确认：

- **D2 → 051 承接**：`tests/unit/session/test_cube_trace_projection_051.py` + `scripts/sc006_subway_cubefix.py` 重跑进行中（`var/regression_cube_fix.log`），架构 baseline 评审中。**052 撤销 US2/FR-002 的实现承诺**，仅保留验证判据（SC-001 的 `canonical_bytes=0` 复测在 051 修复落地后执行）。
- **D5 → 051 已落地"豁免法"变体**（`core.py:1747` `_SINGLE_MODEL_INDEPENDENCE_EXEMPT_CLAIM_TYPES`：单模型档案 + 7 类描述型命题豁免 `independent_verification_required`，negative/mechanism 仍保守要求独立性）。**052 撤销 US5/FR-005 的实现承诺**；本 spec R5 的"basis 如实标注 `same_model_isolated_context`"降级为后续精修建议（052 不再并行修改 runtime.py/independence.py/core.py 的该区域）。SC-003 改为验证项：确认豁免法在真实回归中解除单模型死锁。
- **实现分两批**（时序隔离，杜绝同文件并发编辑）：
  - **安全批**（DSH 未触碰文件，可先行）：D1（`session/invocation.py`）、D3a（`roles/verifier.py` 别名扩词）、D4（`harness/rails/planning_rail.py`）、D8a（`loop/question_facts.py`）+ D8b 中的 scene_guard probe 重试；
  - **排队批**（DSH 活跃文件，等 051 波次落地 + 架构门禁转绿 + 050/051 提交后进行）：D3b（`session/verify.py` 逐 aspect 容错）、D6（`core.py` 词形收敛）、D7（`session/runtime.py` 完成门收口）、D8b 观察调用重试（`agent_runtime.py`）。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 长视频全片分段粗扫不再被轨迹层拒绝 (Priority: P1)

业务人员上传 30 分钟地铁视频并提问客流情况。统一勘查循环按长视频策略并发发起分段 contact_sheet 粗扫（如 0–450s / 450–900s / 900–1350s / 1350–1800s）。今天这些调用全部因证据引用重复被轨迹校验拒绝，模型被迫退回 45 秒一段从 0s 慢爬，烧掉预算也到不了后半段。修复后，分段粗扫应全部成功落入轨迹并构成合法的"已采样"覆盖。

**Why this priority**: 长视频覆盖的第一道门。不修则一切覆盖策略（无论提示词还是将来的运行时排程）在第一步就被杀。

**Independent Test**: 构造 96 时间点/24 张拼图的 scan 结果，断言写入轨迹后证据引用集合无重复、时间点—工件映射仍可追溯、schema 校验通过；单测即可完整验证。

**Acceptance Scenarios**:

1. **Given** 任一 ≥90s 的 contact_sheet scan 调用（布局自动或手动指定），**When** 结果写入 041 轨迹，**Then** 事件通过 schema 校验（不再出现 `invalid_trace_event`），证据引用集合无重复元素。
2. **Given** 同一 30 分钟视频重跑，**When** 模型按策略分段粗扫，**Then** 各分段调用全部成功，不再出现"被迫从头慢爬"形态。

---

### User Story 2 - 长跑取证不再因轨迹载荷超限整段失效 (Priority: P1)（已移交 051 · 052 仅验证，见范围修订）

同一场 30 分钟调查进行到约 40 次工具调用后，每个 `finished` 事件携带的累积覆盖立方快照膨胀超过 1MiB 上限，此后**所有**工具结果（包括后半段全部精看）被轨迹层拒绝，模型明明看完了后半段，证据却一条都进不了账本，最终全被判"未看"。修复后，覆盖审计继续走既有增量通道与旁路 WorkingSet，`finished` 载荷不再内嵌全量快照（对齐宪法 XI）。

**Why this priority**: 与 US1 共同构成"后半段大量未看"的直接根因；且属违宪实现（XI 已明文禁止全量快照内嵌）。

**Independent Test**: 构造 100+ 次工具调用的长跑载荷，断言无一次 `unsafe_trace_payload: canonical_bytes` 拒绝，且覆盖状态可由增量事件完整重建（与全量快照等价）。

**Acceptance Scenarios**:

1. **Given** 任意长度的调查运行，**When** 每次工具完成事件写入轨迹，**Then** 载荷不包含累积全量覆盖立方快照，无 canonical 上限拒绝。
2. **Given** 修复后的轨迹，**When** 重建覆盖账本，**Then** 结果与修复前（合法时段内）等价——已看/未看/分区口径不变。

---

### User Story 3 - 复核判定不再因措辞漂移整体失败 (Priority: P2)

独立复核模型对某命题实际给出了肯定结论，但用词是 "verified"/"confirmed"/"支持" 等归一词表之外的表述，或 24 个 aspect 中 1 个解析失败——今天这会使**整次**复核作废并落 `reviewer_unavailable`，命题永远无法成为已验证结论。修复后，常见同义词正确归一，单 aspect 失败只影响该 aspect（如实 unreviewed），其余 aspect 判定保留。

**Why this priority**: 与 D5 并列的两条复核失败路径之一，直接解释"时好时坏"。

**Independent Test**: 单测逐一验证扩充词表归一正确、未识别词仍判 unreviewed（不猜测）、单 aspect 失败不影响其它 aspect 的整次解析。

**Acceptance Scenarios**:

1. **Given** 复核输出含扩充词表内的任一同义词（verified/confirmed/partially/yes 及中文对应），**When** 归一三态，**Then** 正确映射且该 aspect 判定成立。
2. **Given** 多 aspect 输出中 1 个 aspect 无法解析，**When** 解析整次复核，**Then** 其余 aspect 判定保留，仅失败项如实标 unreviewed。
3. **Given** 完全未识别的措辞，**When** 归一，**Then** 保持 unreviewed（宪法 V：宁可不确定，不可猜测）。

---

### User Story 4 - 已细看的区段不再被判为假缺口 (Priority: P2)

模型已对 0–6s、4–10s、8–14s、12–16.6s 分别细看（合并后覆盖全片），但规划提示层用"单条区间完整包含 0–16.6s"判定，永远得出"未细看"，持续向模型注入补看提示——模型反复重看同一段（实测 4–6s 看 11 遍），预算被无效消耗，汇总时与早期观察矛盾触发复核拒绝。修复后，判定前先合并相邻/重叠的已细看区间。

**Why this priority**: "时好时坏"的失忆死循环机制之一；修复是纯函数级小改。

**Independent Test**: 单测：给定四段部分重叠区间，断言合并后判定整段已覆盖、不再产生 `coarse_only` 假缺口。

**Acceptance Scenarios**:

1. **Given** 已细看区间集合 {0–6, 4–10, 8–14, 12–16.6}，**When** 评估粗扫段 0–16.6 是否已细看，**Then** 判定为已覆盖，不产生缺口提示。
2. **Given** 真实存在未覆盖的区段（如仅细看 0–10），**When** 评估 0–16.6，**Then** 仍如实产生缺口提示 10–16.6（不因合并而漏报）。

---

### User Story 5 - 单模型档案下复核通过的命题可达已验证 (Priority: P2)（已移交 051 豁免法 · 052 仅验证，见范围修订）

用户只配置了一个模型档案（fast==strong）。命题复核实际使用了独立复核提示词、全新隔离上下文并真实重看了像素，但身份标注强行写 `basis="same_model_same_context"`、独立性判不满足——即使全部复核层 supported，命题也永远不能成为正文结论，`answered` 数学不可达。修复后，basis 如实三值：`different_model` / `same_model_isolated_context`（隔离提示词+隔离上下文+真实重看像素）/ `same_model_same_context`（真正同上下文复述）；命题能否成为正文结论由复核层结果与投入度严格度投影决定，不再因"同模型"这一事实本身被系统性排除。

**Why this priority**: 单模型配置下 `answered` 不可达的直接根因。**设计注记**：现行行为是 2026-11-17 的显式保守决策（注册表变更日志"诚实保持"），本故事属**语义修订**：不伪造独立性、不放宽任何复核层（宪法 V），只把"事实标注"与"独立性要求"解耦；是否要求 `different_model` 由 effort 严格度投影（宪法 X）。实现须过架构 baseline 显式评审；若评审否决，本故事独立降级到后续 spec，不影响其余故事。

**Independent Test**: 单测：fast==strong 且四层复核全 supported 时，basis 为 `same_model_isolated_context`、命题可为 body；fast!=strong 时维持 `different_model` 现状；任一复核层失败仍不可为 body（不放宽）。

**Acceptance Scenarios**:

1. **Given** 仅配置一个模型档案，**When** 命题通过全部复核层（隔离上下文+独立提示词+真实重看像素），**Then** basis 如实标注 `same_model_isolated_context`，该命题可成为正文命题；终态不再**仅因同模型**而必然降级。
2. **Given** 配置了不同复核模型，**When** 复核，**Then** 维持 `different_model` 标注（现状不变）。
3. **Given** 任一复核层失败或未执行，**When** 评估命题，**Then** 仍不可成为正文命题（诚实门零放宽）。

---

### User Story 6 - 提示词模板词不再误判整轮命题类型 (Priority: P2)

用户的分析提示词自带英文表头（`Table 2 | Incident Type | Count`），"count" 子串命中使**整轮所有命题**被判为实体计数类型，连"按视频起点 0s 计"这类叙述句也被送去做计数复核。修复后使用词边界/结构化匹配，表头中的孤立单词不再触发；真正的计数问法（how many / 多少人）仍正确命中。

**Why this priority**: 复核取帧与命题切分失真的入口之一；小改。

**Independent Test**: 单测：含表头 Count 的非计数提示词不误判；"how many people"/"多少人"仍命中计数类型。

**Acceptance Scenarios**:

1. **Given** 提示词含表头 `... | Count` 且问题非计数，**When** 推断命题类型，**Then** 不因该表头产生任何计数类命题。
2. **Given** 问题为真实计数问法，**When** 推断，**Then** 计数类型正确命中（不回归）。

---

### User Story 7 - 完成门不再因预算读不出而放行 (Priority: P3)

调查还剩大量未看区间，但剩余调用次数读不出来（账本未知）时，完成门直接跳过覆盖检查判 `answered`——预算信息越缺失，门越放行，与宪法 V 相悖，且与"usage 不可得不入账"的诚实策略形成恶性互动。修复后：余额未知时保持覆盖检查（宁可拦截一次促使补看或如实收尾）；预算确已不足以继续时允许收尾，但终态如实（非 answered）且未看区间显式写入答案限制。

**Why this priority**: 诚实门的收口；频率低于 D1/D2 但属同类"假 answered"。

**Independent Test**: 单测：余额未知 + 存在未细看区间 → 不判 answered；余额已知且 <3 + 存在未看 → 终态 partial 且原因含未看声明。

**Acceptance Scenarios**:

1. **Given** 剩余调用次数不可知且存在未细看区间，**When** 完成门评估，**Then** 不判 `answered`。
2. **Given** 剩余调用不足以继续补看，**When** 结束本轮，**Then** 终态如实为 partial/降级并保留显式未看声明，不静默标 answered。

---

### User Story 8 - 常见公共安全事件词与瞬时失败恢复 (Priority: P3)

用户问"有没有车祸/暴力/持刀伤人"——"车祸""暴力""持刀"不在事件词表，同义问法走进与"有没有撞车/打架"完全不同的路径，输出形态不稳定；单次只读视觉观察遇网关瞬时 5xx/429 即永久丢失该窗口证据。修复后词表补齐（zh/en 同批），只读观察调用自动重试一次。

**Why this priority**: 直接的可感知改善；低风险小改。

**Independent Test**: 单测：新增词逐一中英命中开放探索判定；mock 一次 5xx 断言重试后成功、两次失败后如实 vision_failed。

**Acceptance Scenarios**:

1. **Given** 问句"有没有车祸/暴力/持刀伤人/群殴"（及英文对应），**When** 开放探索判定，**Then** 命中事件词（zh/en 同批生效）。
2. **Given** 只读视觉观察调用遭遇一次 5xx/429，**When** 执行，**Then** 自动重试一次；重试成功则证据保留，仍失败则如实标记失败原因（不伪造成功）。
3. **Given** 非幂等或写操作调用失败，**When** 执行，**Then** 不自动重试（范围仅限只读观察）。

### Edge Cases

- 极长视频（>30 分钟）下增量覆盖事件本身的体积：本次不改增量通道语义；若增量仍超限，沿用既有拒绝并如实记录（不在本 spec 扩容）。
- 复核输出全新未识别措辞：仍判 unreviewed，不猜测（宪法 V）。
- US5 修复后 `answered` 案例增多：终态语义仍由 StopPolicy 全部门裁决，本修复只移除"错误标注"这一个假失败源；答案排版层的"未通过复核命题"并列展示保持不变。
- 手动指定 `layout=contact_sheet` 的非 scan 调用：同样去重。
- 并行多窗下多工具同时完成：`finished` 载荷净化必须在并行安全位置生效（不得引入新的共享可变状态）。
- 词表扩充后的误命中（如"人流"出现在否定语境）：开放探索判定本就要求"事件词 ∩ 开放问法"双命中，维持既有语义，不新增否定词处理。

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**（US1/D1）: 观测信封写入轨迹时，系统 MUST 保证证据引用集合无重复元素；多时间点映射到同一拼图工件时 MUST 去重或采用唯一映射表示，且 MUST NOT 破坏"时间点—工件"的可追溯对应关系。
- **FR-002**（US2/D2）（已移交 051 · 仅验证）: 工具完成事件的载荷 MUST NOT 内嵌累积全量覆盖立方快照；覆盖审计 MUST 继续通过既有增量通道与旁路 WorkingSet 维护，且任意一次运行 MUST 能仅凭轨迹事件重建等价覆盖状态（对齐宪法 XI/XII）。
- **FR-003**（US3/D3）: 复核三态归一 MUST 至少接受以下扩充同义词并正确映射：`verified`、`confirmed`、`partially supported`、`yes` 及中文 `支持`、`部分支持`、`不支持`、`无法判定`（既有英文词族全部保留）；**映射目标以 data-model.md §4 为准（partially supported/部分支持 → undecidable，宁不确定）**；完全未识别的措辞 MUST 保持 unreviewed（MUST NOT 猜测）；单个 aspect 解析失败 MUST NOT 使整次复核结果作废。
- **FR-004**（US4/D4）: 覆盖缺口判定 MUST 先合并相邻/重叠的已细看区间再判断包含关系；合并 MUST NOT 把真实未覆盖区段漏报为已覆盖。
- **FR-005**（US5/D5）（已移交 051 豁免法 · 仅验证）: 复核身份 MUST 如实区分三种 basis：`different_model` / `same_model_isolated_context`（独立复核提示词 + 隔离上下文 + 真实重看像素）/ `same_model_same_context`（真正同上下文复述）；MUST NOT 在实际为隔离复核时标注 same_context。命题能否成为正文命题 MUST 由各复核层结果与投入度严格度投影决定，MUST NOT 因"同模型"事实本身被系统性排除；任一复核层失败时仍 MUST NOT 成为正文命题（诚实门零放宽）。
- **FR-006**（US6/D6）: 计数类命题类型推断 MUST 使用词边界或结构化匹配；提示词模板中独立出现的英文单词（如表头 `Count`）MUST NOT 触发整轮命题类型误判；真实计数问法 MUST 保持命中（不回归）。
- **FR-007**（US7/D7）: 完成门在剩余调用次数不可知时 MUST NOT 跳过覆盖检查而直接判"已回答"；预算不足以继续时的收尾 MUST 保留显式未看声明与如实终态（非 answered）。
- **FR-008**（US8/D8 词表）: 开放探索事件词表 MUST 覆盖以下同义词（中英同批、一次提交）：车祸、暴力、持刀、伤人、打人、群殴、袭击、抢劫、坠落、人流、客流 及对应英文（car accident、violence、armed/knife、assault、brawl、attack、robbery、fall from height、crowd flow、passenger flow）；既有词 MUST 全部保留不变。
- **FR-009**（US8/D8 重试）: 只读视觉观察调用对瞬时 5xx/429 MUST 自动重试一次；重试仍失败 MUST 如实标记失败原因并保留既有降级语义；非幂等或写操作 MUST NOT 自动重试。
- **FR-010**（全局）: 本 spec 新增/变更的全部用户可见字符串 MUST 中英双份（宪法 IV）。
- **FR-011**（回归纪律）: 涉及提示词/词表/判定口径的变更 MUST 附既有种子回归（`gt_v2` 或 051 SC-006 脚本）的前后对比结论（宪法 VI）。
- **FR-012**（US7 补充 · 2026-11-20 17:35 采纳自外部 handoff W1-A4）: 复核重入墙钟预算 MUST 随合同墙钟预算缩放——未显式传参时取 `max(370.0, contract_wall_s × 0.85)`；显式传参（含单测注入小超时）MUST 严格优先；实现 MUST NOT 改动 `handle_turn`（指纹约束）。
- **FR-013**（US7 补充 · 2026-11-20 17:35 采纳自外部 handoff W1-B2）: 当模型仅输出过渡性确认话术（<80 字符、无时间戳、无工具调用）而本轮已采集 ≥2 条有效观察时，系统 MUST 触发既有收尾综合兜底，MUST NOT 将过渡话术作为最终答案交付。

### Key Entities

- **轨迹事件（041 append-only）**: `observed` / `invocation-finished` 载荷契约不变（schema 冻结），净化发生在写入前的信封构造侧。
- **覆盖立方（CoverageCube）与覆盖增量（coverage_delta）**: 覆盖唯一权威走增量事件与旁路 WorkingSet；`finished` 载荷中的全量快照移除。
- **复核身份（ReviewerIdentity）**: `basis` 枚举由二值扩为三值（`different_model` / `same_model_isolated_context` / `same_model_same_context`），历史记录不迁移、只读兼容。
- **会话终态（SessionStopStatus / StopDecision）**: 取值与判定语义不变；本 spec 只移除错误失败源，不放宽任何门。
- **事件词表（EVENT_TERMS）**: 开放探索判定输入之一，zh/en 成对扩充。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 同一 30 分钟地铁视频、同提示词、同投入度重跑：≥90s 分段 contact_sheet 扫描全部成功（`invalid_trace_event` 计数为 0），全跑程 `unsafe_trace_payload: canonical_bytes` 拒绝次数为 0（对照 2026-11-20 基线 76 次）。
- **SC-002**: 上述重跑的未细看时长占比不高于 051 SC-006 基线（23%）；若仍存在未看区间，必须能归因于模型选择或预算（真实原因），而非工具被拒。
- **SC-003**: 单模型档案下，若命题通过全部复核层，不再出现"原因仅为同模型标注"的 `body_eligible=False` 记录；终态可达非降级（answered 或 partial_verified，视其它门而定）。**范围限定**：适用于 051 豁免清单（`_SINGLE_MODEL_INDEPENDENCE_EXEMPT_CLAIM_TYPES`）覆盖的命题型；`negative`/`mechanism` 类仍要求独立复核属**通过项**（保守行为保持），不是失败。
- **SC-004**: 复核归一单测全绿：扩充词全部正确归一、未识别词仍 unreviewed、单 aspect 失败不影响其余 aspect；假缺口单测：拼接覆盖不再触发补看提示、真实缺口仍触发。
- **SC-005**: 16.6s 事故样片重跑：假缺口提示归零；同窗重复细看次数较基线（4–6s 11 次 / 13–16.6s 7 次）下降（阈值 provisional，如实报告）。
- **SC-006**: 离线门禁全绿：`ruff check src tests`、`pytest tests/unit tests/contract -q`、i18n 双语 missing=0、033 分发指纹不变或按流程显式评审、043 架构 baseline 指纹变化显式登记评审。
- **SC-007**: 真实网关回归（地铁/暴力/交通三样片，051 SC-006 同脚本）完成后：本 spec 所列 8 类缺陷对应的错误形态（D1–D8）不再出现；剩余降级必须可归因为内容质量或真实复核拒绝（如实报告，不宣称准确率——无 GT）。

## Assumptions

- 本 spec 只修"已实证缺陷"（D1–D8）；范式级改造（运行时排程全片覆盖、计数/事件双交付、L4 证据驱动综合、46–119s 网格、VWM 折叠重写、收尾尾丢、SubagentRail 做实）与控制台翻译闭环（T1–T4）另立后续 spec。
- 复用 `V30/V31`，零新增迁移槽、零 041 schema 变更（净化在写入前的构造侧完成）、无第二账本、无第二执行器（宪法 X/XII）。
- US5 属语义修订：现行行为为 2026-11-17 显式保守决策；实现须过架构 baseline 显式评审，评审否决则该故事独立降级出本 spec，其余故事不受影响。
- 真实网关回归（SC-001/002/005/007）依赖网关可用与平台重启加载新代码；离线单测先行，真实回归结果如实记录（不得以离线投影冒充）。
- 不训练、不引入新模型；词表与口径修复不改变宪法 VII 场景包边界（词表是平台层既有资产的本轮补齐，领域词外置到场景包属后续范式 spec）。
- 工作区存在多会话未提交改动（050/051/翻译等）：本 spec 实现按主题分组提交，禁止 `git add -A`。
