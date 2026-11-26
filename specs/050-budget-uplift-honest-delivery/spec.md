# Feature Specification: 勘查预算翻倍与诚实交付（Budget Uplift & Honest Delivery）

**Feature Branch**: `050-budget-uplift-honest-delivery`

**Created**: 2026-11-20

**Status**: Implemented（补录 SDD：实现先于文档，按用户要求依 Spec Kit 规则补录；真实网关复测待跑）

**Input**: User description: "整体方案迭代次数分析这些视频，有 30 分钟的也有几十秒的，都涉及细致入微的查看，上限肯定要但能不能再翻倍提升上限；窗口切分后不是可以并行分析么，是不是 VPN 带宽传帧不够快，看日志；总之超时、迭代次数都要至少翻倍提升整体分析效果。另外分析完一般先说结论再按逻辑/事件顺序娓娓道来，现在输出一半的内容逻辑性不强，而且表格和卡片里还有 ** markdown 格式残留。"

**修订关系**: 本特性是对 [`049-adaptive-investigation-effort`](../049-adaptive-investigation-effort/spec.md) 预算投影契约与超时收尾保底的**修订**（预算表整体翻倍、收尾汇总健壮化），以及对 [`043-unified-investigation-session`](../043-unified-investigation-session/spec.md) 唯一执行器触顶识别的修复。不新建第二执行器、不新增 DB 迁移槽（复用既有表）。

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 细看不再被预算拦腰砍断 (Priority: P1)

用户对几十秒到 30 分钟的视频提出"细致入微"的逐段核查（如走廊斗殴逐段标注、站台上下车计数）。勘查循环的墙钟、迭代次数、调用次数上限至少翻倍，使全片覆盖 + 多轮精看在默认档位下有时间跑完，而不是看到一半被强制收尾。

**Why this priority**: 真实 162s 走廊视频实测（`run_9beb3d772aeaf974`）：12 次视觉调用耗 ~250s + 22 轮主循环 ~230s，high 档 480s 墙钟在第 480s 整被杀；另一 run（`run_537338a5f09cfc65`，max 档）36 轮迭代耗尽。预算不足是当前"只能输出部分结果"的第一根因。

**Independent Test**: 纯函数投影断言（无需网关）：对 162s/1800s 视频 × medium/high/max 三档，投影出的 (调用, 迭代, 墙钟) 均 ≥ 2026-11-19 基线的 2 倍，且平台 cap 不低于 effort 表最大墙钟。

**Acceptance Scenarios**:

1. **Given** 162s 视频与默认 high 档，**When** 投影预算，**Then** 墙钟 ≥960s、迭代 ≥48、调用 ≥64（旧值 480/24/32 的 2 倍）。
2. **Given** 1800s（30min）视频与 max 档，**When** 投影预算并计算 run_timeout，**Then** 墙钟 ≥3000s，且时长伸缩目标 180+1.2×1800=2340s 不被平台 cap 腰斩。
3. **Given** 复核退回需要补证重入，**When** 单轮已耗时 >185s 但 <370s，**Then** 重入仍被允许（旧 185s 重入墙钟翻倍为 370s）。

---

### User Story 2 - 触顶时诚实收尾：结论先行、不半句、不泄漏错误串 (Priority: P2)

即使触顶，用户看到的也应是"先给核心结论，再按时间/逻辑顺序展开，最后如实列未看区间"的完整可读回答；而不是半句截断的观察碎片，更不是把引擎错误串当成"未通过复核的命题"展示。

**Why this priority**: 实测两条坏输出：① `timeout` 后兜底清单把每条观察硬切 900 字符（12 条全部恰好 900、断在词中间），且 45s 汇总调用失败被静默吞掉；② 迭代触顶时 SDK 返回 "Max iterations reached without completion"，旧判断只匹配 "maximum iterations" 子串失配，错误串被当正常答案流入 claim/独立复核管线，用户看到"No proposition passed independent verification … - Max iterations reached without completion"。

**Independent Test**: 离线可测：构造迭代触顶的 SDK 返回（两种措辞 + result_type=error），断言执行器不把它当答案；构造汇总失败，断言留痕并重试；构造超长观察文本，断言摘录按句边界截断且无落单 `**`。

**Acceptance Scenarios**:

1. **Given** SDK 返回 `{"output":"Max iterations reached without completion","result_type":"error"}` 且无 last_content，**When** 执行器处理，**Then** 抛 BudgetExceeded 走诚实收尾，错误串不进入 claim/复核管线。
2. **Given** 已采集 12 条观察后触顶，**When** 收尾汇总成功，**Then** 回答顺序为 核心结论 → 时间/逻辑叙述 → 汇总表 → 已知局限（双语提示词强制）。
3. **Given** 收尾汇总调用失败，**When** 重试一次仍失败，**Then** 日志记录失败原因（不再静默 pass），退回确定性清单且每条摘录按句/行边界截断并带省略号。
4. **Given** 观察文本含跨行 `**粗体**` 或落单 `**`，**When** 生成摘录，**Then** 先折叠跨行粗体对、清除落单标记，再截断。

---

### User Story 3 - 表格与卡片无 markdown 残留 (Priority: P3)

回答卡片、报告 markdown、证据纯文本展示位不出现字面 `**`/`==`/反引号残留；模型跨行书写的粗体对能正确渲染为粗体而不是星号。

**Why this priority**: 用户明确反馈"表格和卡片里面还有 ** markdown 的格式残留"。根因：行级渲染器无法跨行配对粗体 + 截断/笔误留下落单标记 + 纯文本展示位未清理标记。

**Independent Test**: 前端纯函数断言：含跨行粗体/落单 `**` 的样本文本经渲染后无字面 `**`，跨行粗体成为 `<strong>`/`<b>`。

**Acceptance Scenarios**:

1. **Given** 回答文本含 `**t=0.0s\nto t=2.0s\n** 描述`，**When** 渲染回答卡，**Then** 粗体对折叠配对，无字面星号。
2. **Given** 表格单元格含落单 `**`，**When** 渲染，**Then** 落单标记被清除，不显示字面星号。
3. **Given** 证据项纯文本摘要含 `**`/`==`/反引号，**When** 展示，**Then** 标记被剥离。

---

### Edge Cases

- 预算翻倍不等于质量承诺：未看区间仍不得写成"没有"（宪法 I/V）；覆盖与复核纪律不变。
- 翻倍后单轮成本上升：`effort` 仍是投影而非闸门（宪法 IX/X），medium 档同步翻倍但绝对值仍最低；显式 `timeout_s` 覆盖语义保留。
- 收尾汇总重试仍失败：确定性清单必须保留全部已采集窗口（不得丢证据），并显式说明摘录有界、全文仍在证据记录。
- 30min 视频异步执行：前端同步超时（330s）与后台作业路径不变，长墙钟走既有异步受理（043 T098）。

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: 三档 × 三时长预算表（调用/迭代/墙钟）必须 ≥ 2026-11-19 基线（049 初值）的 2 倍。新值：medium short(20,20,240s)/medium(32,28,480s)/long(40,32,600s)；high short(36,28,480s)/medium(64,48,960s)/long(96,64,1440s)；max short(56,40,840s)/medium(112,72,1800s)/long(176,96,3000s)。
- **FR-002**: 平台默认值同步翻倍且不得腰斩 effort 投影：迭代地板 10→20、基础墙钟 40→80s、单轮墙钟 cap 600→3600s（须 ≥ max/long 3000s 与时长伸缩目标）、工具调用地板 12→24、取证硬顶 24→48、每分钟取证率 16→32、取证下限 8→16、取证 cap 24→48。环境变量覆盖语义不变。
- **FR-003**: 会话复核重入墙钟 185s→370s（翻倍）；重入次数上限不变（1）。
- **FR-004**: 唯一执行器必须识别 SDK 迭代触顶：匹配 "max iterations" 与 "maximum iterations" 双措辞及 `result_type=="error"`；优先抢救 `last_content`/`last_reasoning`，否则抛 `BudgetExceeded("iterations"/"incomplete")` 进入诚实收尾；引擎错误串不得作为答案进入 claim/独立复核管线。
- **FR-005**: 收尾汇总提示词（zh/en 对等）必须强制输出顺序：① 核心结论（直接回答 + 置信度 + 关键时间点）② 时间/逻辑顺序叙述（引用精确 t=X.Xs）③ 用户要求的汇总表（单元格纯文本，禁单元格内 markup）④ 已知局限（未看区间如实列出）。
- **FR-006**: 收尾汇总调用必须可重试一次（共 2 次），每次失败写 warning 日志含原因；超时 45→90s、输出上限 4096→8192 tokens；不得静默吞异常。
- **FR-007**: 确定性兜底摘录配额 20k/900 → 60k/3000（每条下限 480）；先规范 markdown（折叠 ≤3 行无空行的跨行粗体对、清除落单 `**`）再按句/行边界截断，截断显式加省略号；兜底头部说明摘录有界、全文可回溯。
- **FR-008**: 前端回答卡（`_renderInlineMd`/`formatAnswerMarkdown`/`answerCard`）、报告 markdown（`mdToHtml`）必须清除落单 `**` 并折叠跨行粗体对；证据纯文本展示位剥离 `**`/`==`/反引号。改动模块的缓存版本号同步更新。
- **FR-009**: 本修订不得引入第二执行器、不得改 041 trace 契约；架构门禁 `count_growth` 与 `domain_boundary_findings` 保持为零；执行器指纹变化必须走 baseline 显式评审记录（日期/理由/before/after）。
- **FR-010**: 诚实边界不变：预算上调是上限放宽而非准确率承诺；未看区间不得写成"没有"；不得把 fixture/投影断言说成真实网关质量结论。

### Key Entities

- **EffortProfile 预算表**：`(effort, duration_bucket) → (max_model_calls, max_iterations, max_wall_s)` 纯函数投影（049 契约，本特性修订数值）。
- **HarnessBudget**：执行期止损（墙钟/迭代/工具调用），默认值翻倍；视频轮由 EffortProfile 覆盖。
- **收尾汇总（wrap-up）**：触顶后单次有界纯文本合成 + 确定性兜底清单；本特性修订其提示词结构、配额、截断与可观测性。
- **回答渲染**：行级 markdown 渲染器（回答卡/报告）与纯文本展示位（证据项）。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 162s 视频 high 档投影墙钟 ≥960s、迭代 ≥48、调用 ≥64（离线投影断言，旧值 2 倍）。
- **SC-002**: 1800s 视频 max 档墙钟 ≥3000s；high 档时长伸缩目标 2340s 不被 cap 腰斩（离线断言）。
- **SC-003**: 迭代触顶且无 last_content 时，用户可见回答不含 "Max iterations reached without completion" 错误串；有观察时产生收尾回答（离线契约断言）。
- **SC-004**: 兜底摘录不在词中间硬切（句/行边界 + 省略号），渲染后无落单 `**`（离线断言 + 前端样本人工核对）。
- **SC-005**: 离线回归不引入归因于本变更的新失败；架构门禁 WORKTREE 模式通过、count_growth=0。
- **SC-006** *(pending_real_gateway)*: 变更后真实网关重跑同一 162s 走廊视频提示词：观察数 ≥12、回答结论先行、无半句截断；30min 视频全片覆盖完成。未跑前不得宣称质量提升。

## Assumptions & Boundaries

- **并行未启用（如实记录）**：SDK `ability_manager.execute` 用 `asyncio.gather` 并行执行同一轮多个工具调用，但本仓工具是同步函数（`LocalFunction.invoke` 直接在事件循环调用），并行调用实际被串行化；且实测两轮模型均每轮只发 1 个窗口调用。真正的并行需要工具异步化 + SQLite 线程亲和处理，列为后续任务，不在本轮宣称。
- **VPN 带宽假设无日志证据**：trace 成本条目显示本地解码 20–34 帧仅 0.25–0.63s；视觉调用 wall 10–35.5s vs 本地 cpu 0.2–0.6s（99% 在远端）；单调用载荷 ≈1.0–1.7MB（base64，960×540 JPEG 中位 37.9KB/帧）。现有日志无 TTFB 拆分、无连接错误/重试记录，不能把慢归因于 VPN 上传；主要耗时是远端推理 + 主循环迭代（上下文随观察增长，每轮 10–45s）。
- **ledger 口径缺口（后续）**：043 BudgetLedger 的 `wall_s` 只记工具调用墙钟，漏记主循环模型时间（实测 ledger 204s/250s vs 实际单轮 436s/638s），导致 `budget_balance_unknown`；本轮不改记账口径。
- 不新增 DB 迁移槽；不改前端协议；双语字符串同批补齐（宪法 IV）。