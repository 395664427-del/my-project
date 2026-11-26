# Feature Specification: 通用视频勘查投入度（Effort Level）、智慧抽帧金字塔与主动取证引擎（`049-adaptive-investigation-effort`）

**Feature Branch**: `049-adaptive-investigation-effort`（实际开发基于 `kimi/agentic-video-deep-reasoning`）  
**Created**: 2026-11-19  
**Status**: Spec Complete · Ready for Plan  
**Migration Slot**: 不新增数据库迁移（复用 `043 V30` `WorkingSet` 与 `041 V31` `agent_run_events` 唯一追加轨迹）  
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[043 unified-investigation-session](../043-unified-investigation-session/spec.md)、[045 dynamic-visual-harness](../045-dynamic-visual-harness/spec.md)、[046 dossier-reducer-closure](../046-dossier-reducer-closure/spec.md)、[047 long-video-tiered-context](../047-long-video-tiered-context/spec.md)、[specs/_registry/README.md](../_registry/README.md)

---

## 0. 问题陈述与范围边界

基于 2026-11-19 对真实生产轨迹（`var/platform.db` 中 15 分钟 4K 十字路口监控 `inv_e25b1e64e83284a162f304a5`、30 分钟标清地铁站台监控 `inv_db7e61601c1fe23ca701197e` 与 `inv_bb1a65c4dbab07ced3e929fc`、15 秒 ESD 内镜手术视频 `inv_1cb107ea9887493ec8baac3f`）的完整 041 Trace 复盘，当前通用视频推理在“**高质量提示词 + 视频 → 稳定交付精准且有价值的发现**”目标下存在 **7 个系统性工程缺陷**：

1. **防早退完成门仅管 ≤45 秒短片**：超过 45 秒的视频覆盖缺口校验直接返回空集，导致 Agent 在仅消费 23%–50% 模型预算、细看不足 16% 视频时长的情况下以 `interception_count=0` 提前收工。
2. **免费 L0 发现雷达对长视频实质失明**：`motion_map` 默认硬写 `points=24` 且未映射 `max_frames`，30 分钟视频只解 24 帧（每 75 秒 1 点），且只有整画幅标量差值、无空间网格活性与候选波峰列表，20–35 秒关键事件（如列车开门上下客、突发摔倒）完全漏检。
3. **单次粗扫过于稀疏 + 细看静默 24s 截断制造盲洞 + 零主动 `zoom`**：900 秒只粗扫 24 帧（每 37.5–40 秒 1 帧）；请求 `dense_frames(60..120)` 或 `(290..320)` 被静默截断为 `24s` 却不回告剩余尾巴，制造 6–36 秒盲洞；低清远景（如 704×576 屏蔽门、高空红绿灯）全程 0 次局部 `zoom`。
4. **本地免费判别式测量被锁死在 2–8 帧（0.25 fps）**：`detect_window` 强制 `min(8, count)`，24 秒窗口只抽 6 帧（4.8 秒间隔），无法追踪越线车流或人员进出；且无条件附带交通碰撞 `pair_events`，干扰非碰撞场景。
5. **跨场景提示词污染与 223K Token 上下文二次爆炸**：通用视觉眼睛（`eyes.describe`）硬编码行车记录仪/引擎盖/车速/碰撞/体育记分牌检查项，导致高位固定监控出现“本车引擎盖”幻觉、地铁站台每轮浪费大量输出否认无关假设；同时每次 `inspect_video_window` 将累积 `coverage_cube` 与重复 `session_observations` 塞入 `ToolMessage`，叠加 `VisualWorkingMemoryProcessor` 的 `keep_recent_tool_messages=24` 锁死折叠闸门，仅 15 次调用上下文便飙升至 223,415 tokens。
6. **粗扫与细看冲突按等权否决**：复核器将 30–40 秒间隔的稀疏 `scan` 与 1.3fps 连续 `dense_frames` 视为同权矛盾直接退回正文结论，缺少基于证据分辨率阶梯的覆写与局部 `zoom` 仲裁机制。
7. **用户侧投入度不可控且聊天界面按钮冗余**：后台预算硬顶（`iterations=min(20, ...)`、`calls_cap=24`）无法适配 15–30 分钟多波次深挖；前端聊天栏堆砌 6 个旧模式按钮与前置场景包锁定按钮，违背“纯 Agent Harness + 显性投入度（Effort Level）”聚焦方向。

> **范围边界声明**：本规格聚焦**通用视频推理 Agent Harness 的勘查投入度、智慧抽帧、上下文控载、主动防早退、眼睛去污染与纯 Agent 聊天交互**（适用于任意领域视频 + 提示词）；不替代 `047` 的 MPEG-PS/VFR 三源时基与 300s 分片冷建档持久化底座，也不硬编码 `048` 车站客流或任何单一领域的专用状态机（严守宪法 VII / X）。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 显性勘查投入度（Effort Level：`Medium / High(默认) / Max`）与纯 Agent 聊天界面 (Priority: P1) 🎯 MVP

用户打开聊天页上传任意视频并写明分析要求时，界面不再出现“自动判档 / 视频分析 / 深度推理 / 交通流统计 / 区域监测 / 并行分析”六个割裂模式按钮，也不再要求前置点选“交通监控 v1.0”等场景包按钮；界面只呈现极简统一的 **Agent Harness 控制条**：视频附件 + 提示词输入 + 模型档案 + **投入度三档开关（`Medium` 快速 / `High` 默认·深度 / `Max` 极限）**。默认落位在 **`High`**，保证用户发来视频就能拿到经充分取证的高准确率结论；想省时可切 `Medium`，面对 15–30 分钟复杂长视频或绝不容漏检的高价值任务可切 `Max`。

**Why this priority**: 明确的用户意图表达与干净的纯 Agent 交互入口是让所有底层能力正确投影的前提；默认 `High` 直接兑现“让用户发视频绝不白等、能分析出真东西”的产品底线。

**Independent Test**: 打开聊天前端验证红框内 6 个旧模式按钮与底部前置场景包按钮已移除，默认选中 `High`；分别以 `effort=medium`、`effort=high`（缺省）、`effort=max` 发起请求，核对请求与 041 Trace 中的 `effort` 及投影后的预算/采样地板/完成门严格度完全一致；用旧 API 字段（`mode="deep"`、`preset="fast"`、`budget_tier="thorough"`）调用接口验证向后兼容映射不破契约，且三条档位共享同一套单执行循环、零能力拒答。

**Acceptance Scenarios**:

1. **Given** 用户进入聊天界面并上传一段视频，**When** 未手动修改投入度直接发送分析提示词，**Then** 请求默认携带 `effort="high"`，前端控制条仅展示视频选择、投入度三档（`Medium / High / Max`，默认高亮 `High`）与模型档案，无旧六模式与前置场景包锁定按钮。
2. **Given** 同一视频与同一提示词，**When** 分别以 `effort="medium"`、`effort="high"`、`effort="max"` 提交，**Then** 三次运行均进入同一单执行循环（宪法 X），但在 041 Trace 中可明确审计到不同的预算投影（调用/迭代/墙钟上限、L0 发现步长与 Top-K、单窗帧率地板、并发窗口数、完成门拦截上限与复核强度），且任何档位均不得拒绝调用只读观测工具。
3. **Given** 既有自动化客户端仍通过旧字段（如 `mode="deep"` 或 `preset="standard"`）调用 `/api/agent/chat`，**When** 后端受理请求，**Then** 自动按确定性兼容表映射到对应 `effort`（`fast → medium`、`standard / thorough / deep → high`、`max → max`）并记录映射来源，不返回 422 破坏既有契约。

---

### User Story 2 - 四层智慧抽帧金字塔（L0 空间网格免费雷达 + L1 接触表粗扫 + L2 无盲洞自适应精看 + L3 原生 ROI 放大） (Priority: P1) 🎯 MVP

当用户提交从 15 秒短片到 30 分钟长监控的任意视频时，Agent 不再靠“每 40 秒盲抽 1 帧”碰运气，而是依托按需组合的四层智慧抽帧能力高效精准发现并确认全部关键区间：
- **L0 免费空间网格发现雷达（0 Token）**：几秒内全片扫描（自适应 0.5–2.0 fps），按 4×3 空间网格（支持指定 ROI）输出运动/场景变化曲线、显著热点区域坐标与按强度排序的 Top-K 脉冲候选时间窗。
- **L1 2×2 网格接触表粗扫（Contact-Sheet `scan`）**：一次视觉调用传输 16–24 张 2×2 拼图网格（带每格绝对秒数水印），单次覆盖 **64–96 个变化加权/均匀时间点**，30 分钟长片仅需 2–3 次粗扫即可压到每 6–9 秒一帧，物理消除 20–30 秒短脉冲漏检（接触表仅作定位，严禁单独定性）。
- **L2 自适应无静默盲洞连续精看（`dense_frames` + 高密 `detect_window`）**：针对候选窗执行全分辨率连续帧（960–1280px，1–4 fps，配合保留首尾与最大间隙上限的自适应 SSIM 静帧压缩把帧预算集中在动作变化段）；若窗口超过单次上限，显式返回 `truncated=true` 与 `uncovered_tail=[t_end, t_req_end]` 引导续看而非静默丢弃；本地 `detect_window` 解除 6–8 帧死锁，按 `effort` 提供 1–2 fps 真实本地跟踪。
- **L3 原生像素局部放大（`zoom`）**：在远景小目标（如 704×576 地铁车门、远距信号灯倒计时、内镜出血点、撞击接缝、随身大件包）或粗细观测分歧处，按原始像素裁切放大（2–6 fps，≤24 帧）核实真相。

**Why this priority**: 抽帧覆盖与分辨率是视频理解准确率的物理上限；没有 L0 免费雷达 + L1 接触表 + 无盲洞 L2 + L3 放大，再强的模型也“看不见”而只能胡猜或摊手。

**Independent Test**:
1. 在 30 分钟地铁监控（`1799.9s`）上运行升级后的 L0 雷达：验证 ≤8 秒本地 CPU、0 Token 内扫描 ≥900 个采样点并输出多段真实进站/门区高活性候选窗，且 `max_frames`/`points` 不再静默退化为 24 点。
2. 对同一长片调用接触表模式 `scan`：验证 1 次调用生成 ≤24 张 2×2 网格图（总载荷 <4 MB）、包含 64–96 个带绝对秒数水印的时间点，且 CoverageCube 严守 `sampled` 分区不得冒充 `inspected`。
3. 请求 `dense_frames(60..120)`：验证超出单窗上限时返回明确 `truncated=true` 与 `uncovered_tail`，不再静默丢尾；调用 `detect_window(60..84)` 验证解码帧数随 `effort` 达 24–48 帧（1–2 fps）而非硬锁 6 帧。

**Acceptance Scenarios**:

1. **Given** 一段 30 分钟地铁站台或 15 分钟路口视频，**When** Agent 调用全片 `motion_map`（L0 雷达），**Then** 本地零 Token 解码自适应密度帧序列，返回空间网格热点位置与按峰值排序的候选区间列表（`candidate_windows`），不再固定只采 24 帧。
2. **Given** 需要快速概览长区间（如 0–600s），**When** 调用 `scan` 接触表模式，**Then** 系统生成带清晰绝对秒数与格序号的 2×2 拼图，单次载荷严格 ≤7 MB（目标 ≤3.5 MB），覆盖 64–96 个时间点并在工具返回中明示“仅作宏观定位，不得单独作为事件定性或否证依据”。
3. **Given** 模型请求一个跨度超过单窗最大时长的 `dense_frames` 区间，**When** 工具执行钳制，**Then** 工具在顶层返回 `truncated: true`、`actual_window: [t0, t1]` 与 `uncovered_tail: [t1, t_req_end]`，明确提示是否需要续看尾巴区间。
4. **Given** 窗口内前半段完全静止、后半段发生快速动作，**When** 执行自适应 SSIM 精看抽帧，**Then** 静止段自动降低重复帧密度（仍保证最大间隙 ≤ 阈值且保留首尾帧），将富余帧额分配给动作变化段，保证动作关键瞬间不漏帧。

---

### User Story 3 - 净化上下文管理与 O(N) 有界热上下文（消灭 223K Token 爆炸） (Priority: P1) 🎯 MVP

在长达 20–60 步工具调用的 `High` / `Max` 深度调查中，系统必须保持主循环 LLM 的上下文干净紧凑、注意力不衰减：工具返回给主循环的 `ToolMessage` 只包含精炼的结构化观测结果、实际窗口与覆盖增量摘要，**严禁内嵌累积全量 `coverage_cube` 快照、重复观测全文或批量帧 sha256 清单**（完整审计结构旁路写入 `WorkingSet` 与 041 Trace）；当上下文超过 Token 目标阈值（默认 32K–48K tokens，而非 120K）时，`VisualWorkingMemoryProcessor` **必须立即折叠较旧的工具消息**为紧凑时间线事实卡 + 证据指针（`obs_id`、时段、密度档、核心发现、未决疑点），绝不被 `keep_recent_tool_messages=24` 锁死；若主循环需要复读某条已折叠的完整细节，可按 `obs_id` 轻量按需展开。

**Why this priority**: 实测 15 步调用就膨胀到 223,415 tokens 是拖垮推理质量、触发模型急于收尾、且阻止 `High`/`Max` 扩展到 30–60 步的最大隐形瓶颈。

**Independent Test**: 构造包含 30 次连续 `inspect_video_window` + `detect_window` 调用的会话测试：验证每条 `ToolMessage` 字符数有严格上界且不含 `coverage_cube` / `session_observations` 嵌套快照；验证 `VisualWorkingMemoryProcessor` 在第 5–6 步起或超 Token 阈值时真正触发折叠（`folded_count > 0`），30 步后主循环输入上下文稳定控制在 ≤45K tokens，同时 041 Trace 与 `WorkingSet` 中的全量审计记录、帧哈希与证据指针零丢失。

**Acceptance Scenarios**:

1. **Given** `inspect_video_window` 完成一次 32 帧视觉观察，**When** 生成返回给主循环 LLM 的 `ToolMessage`，**Then** 该消息只包含本次精简观测字段与覆盖增量摘要（单条 ≤1,500 tokens），不包含累积 `coverage_cube` 快照或重复的 `session_observations` 列表，而完整观测信封仍原样写入 041 Trace 与 `WorkingSet`。
2. **Given** 会话执行到第 15 次或第 40 次工具调用且累计上下文接近/超过 Token 目标上限，**When** `VisualWorkingMemoryProcessor.apply_to_context_window` 在 `ON_GET_CONTEXT_WINDOW` 执行，**Then** 无论工具消息总数是否大于 24，系统均立即将热窗（最近 4–6 条）之外的旧工具消息折叠为 ≤120 tokens/条的带指针事实卡，确保 `tokens_after <= token_budget_target` 并产出可审计的 `FoldingDeclaration`。
3. **Given** 某条旧观测已被折叠，**When** 模型需要核对其中细节，**Then** 模型可通过只读回溯能力按 `observation_id` 调出原观测正文，且不会触发重复视频解码或重复视觉模型调用。

---

### User Story 4 - 通用视觉眼睛去污染（领域中立）与场景按需注入 (Priority: P1) 🎯 MVP

当用户分析地铁站台、医疗 ESD 内镜、商场通道、工地、体育或固定高位交通路口时，通用视觉眼睛（`eyes.describe`）与默认系统提示词不再夹带“行车记录仪/本车引擎盖/车速 km/h/四路分屏/第三方车辆碰撞/体育记分牌”等硬编码领域规则。通用眼睛只忠实完成通用客观取证（绝对秒数对齐、画面时钟/切镜/回放核对、按状态分段描述、小目标清晰度自评与 `zoom` 建议）；只有当场景探测确认匹配特定领域或用户提示词明确涉及对应领域时，才从声明式知识/场景规则中按需附加专项核验准则（严格对齐宪法 VII）。

**Why this priority**: 实测证明硬编码行车记录仪指令不仅把 4K 高位交通监控洗脑出“本车引擎盖”幻觉，还把地铁站台每次观察的 1/3 输出变成垃圾免责声明，直接污染观测与复核质量。

**Independent Test**: 分别用地铁站台、内镜手术、固定高位交通路口、车载行车记录仪 4 类视频触发 `eyes.describe` 与 `detect_window`：验证非车载场景的眼睛提示词中零出现“引擎盖/行车记录仪/km/h/四路分屏/记分牌”字样；非碰撞场景下 `detect_window` 不输出碰撞 `pair_events` 干扰提示；车载交通碰撞样本（如 `stream.mp4`）在识别为道路交通碰撞排查时依然完整保留同深度零间隙 seam `zoom` 核验能力且回归不退化。

**Acceptance Scenarios**:

1. **Given** 一段地铁站台或医疗内镜视频，**When** 调用 `inspect_video_window` 生成眼睛提示词，**Then** 通用提示词保持领域中立（≤250 字核心准则），不含任何行车记录仪、车速、引擎盖、斑马线或记分牌硬编码指令。
2. **Given** 一段固定高位路口车流统计视频（未涉及碰撞排查），**When** 调用 `detect_window`，**Then** 返回车辆检测、高密轨迹与位移/静止统计，不向红灯排队静止车辆注入“疑似碰撞交汇对，请 zoom 核验路面间隙”的干扰文案。
3. **Given** 一段车载行车记录仪交通事故视频（如 `stream.mp4`）且用户询问是否碰撞/责任，**When** 场景探测与提示词命中道路交通事故排查，**Then** 按需附加交通碰撞与切镜回放核验卡（中英文双语对等），完整保留既有 `stream.mp4` 零剧透碰撞确认精度。

---

### User Story 5 - 全片长防早退完成门、有界并发多窗取证与证据分辨率裁决阶梯 (Priority: P1)

无论视频是 15 秒还是 30 分钟，只要剩余预算充足且存在明确未闭环的勘查缺口，Agent 不得草率交卷：
1. **解除一刀切步数硬顶 + 支持有界并发**：按 `effort × 时长` 动态计算迭代与调用上限（彻底解除 `min(20, ...)` 与 `cap=24` 死顶）；允许单轮并行派发多个互不依赖的只读观察窗口（默认并发 3–4），并在 `Max` 长片场景下借助已有 `SubagentRail` 支持分段并行深挖，显著压低等待墙钟。
2. **全片长防早退完成门（升级 `TaskCompletionRail`）**：移除 `5.0 <= total <= 45.0` 的短片硬编码；短片检查连续精看覆盖率，中长片检查 **① 是否已完成 L0 全片雷达扫描；② Top-K 高活性候选峰是否已逐一精看；③ 是否存在因像素过小尚未 `zoom` 或粗细矛盾尚未仲裁的关键区间**。缺口存在且预算/进展允许时，注入带具体推荐窗口/ROI 的 steering 指令继续勘查（拦截上限随 `effort` 投影：`medium=1`、`high=3`、`max=5`，仍受 `NoProgressSignal` 防死循环保护）。
3. **证据分辨率裁决阶梯 + `Claim` 正常闭合**：建立确定性优先级 **`L4 测量 / L3 原生 zoom > L2 高密 dense_frames（≥1fps） > L1 接触表 / 稀疏 scan（<0.5fps）`**。高密度细看推翻 30–40 秒间隔粗扫时，自动在图谱中以 `superseded_by_higher_density` 标记粗扫而非当作等权矛盾否决正文；若高密度下依然看不清关键微小目标，自动引导一次局部 `zoom` 仲裁后再结案；同时修正正文 `Claim` 自动构图与验证衔接，消除合理回答因 `body_claim_missing` 退化为 `partial` 的普遍缺陷。

**Why this priority**: 这是把“高 Effort 预算”真正转化成“高召回 + 高准确度发现”的最后也是最关键一环，直接根治地铁 30 分钟“仅看 15% 且粗细互打架”与车流 15 分钟“仅用 8/34 步就停”的问题。

**Independent Test**:
1. 构造 15 分钟与 30 分钟测试会话：模拟模型在仅查 1 个窗口（预算剩余 >50%）时尝试提前结束，验证 `TaskCompletionRail` 拦截成功（`interception_count >= 1`）并推送包含 L0 未查高活性候选窗的 steering 指令；模拟连续 2 轮无进展时验证 `NoProgressSignal` 正常释放防止死循环。
2. 构造粗扫 `scan(200..900, gap=32s)` 与细看 `dense_frames(290..314, fps=1.3)` 结论相反的证据图：验证高密度细看自动覆写粗扫并记 `superseded_by_higher_density`，复核器不再误判为等权矛盾。
3. 模拟单轮 4 个独立时间窗并发调用：验证墙钟耗时显著低于串行之和且 041 Trace 事件序号与预算账本保持原子一致。

**Acceptance Scenarios**:

1. **Given** 一段 30 分钟视频在 `effort="high"` 下运行，L0 雷达发现 8 个高活性脉冲段，模型只精看了前 2 个就准备收工且剩余调用预算充足，**When** `TaskCompletionRail` 评估完成门，**Then** 拦截停止并推送包含剩余未查高活性候选段清单的 steering 指令，驱动 Agent 继续排查，而非以 `interception_count=0` 放行。
2. **Given** 同一时间窗内稀疏粗扫（gap > 10s）与连续细看（≥1fps）描述相悖，**When** 证据图规约与复核器执行校验，**Then** 依据证据分辨率裁决阶梯优先采信连续细看（或触发一次定向 ROI `zoom` 仲裁），并将粗扫标记为被更高密度证据覆写，不因粗扫噪声直接否决细看结论。
3. **Given** `effort="high"` 或 `"max"` 下模型在单轮需要精看 4 个独立候选脉冲窗，**When** 模型同时发起 4 个只读 `inspect_video_window` 调用，**Then** 运行时以有界并发（≤4）执行并按确定性顺序提交 041 Trace 与 `WorkingSet` 增量，总墙钟近似单次调用而非 4 倍串行。

---

### User Story 6 - 真实样本前后对照回归验收与双语完备 (Priority: P2)

在真实模型网关下，使用本次暴露问题的典型多领域视频集（15 分钟 4K 十字路口车流、30 分钟标清地铁站台、15 秒 ESD 内镜手术、31 秒车载交通事故 `stream.mp4`）执行上线前后同提示词对照验证：对比覆盖率、关键事件/波次发现数、上下文峰值 Token、端到端墙钟与复核通过率；同步保证前端 Effort 控件、提示文案、完成门反馈、工具截断说明及报告元数据 100% 中英双语完备。

**Why this priority**: 对齐宪法 Principle VI（对照组与回归纪律）与 IV（双语完备），确保改进可证伪、不退化、不吹嘘未经 GT 验证的准确率。

**Independent Test**: 运行全套单测/契约测试 + `scripts/check_i18n.py --check` + `scripts/dispatch_fingerprint.py --check` + `scripts/check_session_architecture.py --check --tree WORKTREE` + 真实网关 4 视频前后对照脚本，产出客观指标对比表（标注 `provisional` 直到独立人工双标 GT 完成）。

**Acceptance Scenarios**:

1. **Given** 所有新增前端 Effort 控件、工具截断提示、完成门引导语与报告字段，**When** 运行 `scripts/check_i18n.py --check` 并切换中英文界面，**Then** `missing=0`，中英切换无缺翻与硬编码文案。
2. **Given** 同一组 4 段真实视频与相同提示词，**When** 分别以重构前基线与 `049` 默认 `effort="high"` 运行，**Then** 产出包含 `calls_used`、`peak_context_tokens`、`l0_candidates_found`、`l0_candidates_inspected`、`zoom_calls`、`wall_s`、`stop_status` 的真实可复现对比报告，且 `stream.mp4` 碰撞与责任判断零退化。

---

### Edge Cases

- **极长视频（>60 分钟）或低动态静态监控（全片几乎无变化）**：L0 免费雷达无显著高活性波峰时，MUST NOT 无限拦截死循环；应转为按 `effort` 抽取均匀分布的接触表宏观验证 + 少量对照细看窗，如实申报“全片呈低动态基线、已抽查对照窗未见显著异常”并正常收敛。
- **网关单次载荷超限或部分窗口解码失败**：生成 2×2 接触表或高密 `dense_frames` 若估算字节数逼近网关红线（>5.5 MB 安全线 / 7 MB 硬线），必须自动降网格数或降 JPEG 质量，绝不放大载荷引发超时；若某局部窗口解码失败，记入 `failed` 分区并跳过继续查下一候选窗，不阻塞整轮任务。
- **高 Effort 下连续无新发现（模型陷入原地打转）**：`NoProgressSignal`（连续 2 轮无新有效覆盖/无新事实增益）优先于完成门拦截权，触发恢复策略（换窗/换方法）或安全释放停止，严禁烧干全部预算死循环。
- **用户主动在聊天中要求特定分析（如“做一份完整交通流台账/查区域闯入”）**：聊天界面虽移除旧 6 模式按钮，但 Agent 仍可通过工具调用链或明确建议桥接既有确定性统计/监测能力（宪法 IX），不得因为按钮精简而丢失底层能力或静默拒绝。
- **旧客户端/历史会话回放兼容性**：历史 041 Trace、运行记录或旧 API 请求中出现的 `preset="fast|standard|thorough"`、`mode="auto|deep|analysis"` 或 `legacy_label` 仍可完整只读展示与兼容映射，零破坏既有会话记录。

---

## Requirements *(mandatory)*

### Functional Requirements

#### 一、Effort Level 显性投影契约（宪法 IX / X）
- **FR-001**: 系统 MUST 支持统一的投入度枚举 `effort ∈ {"medium", "high", "max"}`，且所有入口（Web 聊天、`/api/agent/chat`、CLI、会话运行时）在未显式指定时的默认值 MUST 为 **`"high"`**。
- **FR-002**: `effort` MUST 严格以纯函数投影为可审计运行时配置 `EffortProfile`（落入 041 Trace 首事件与工作台展示），包含四个正交维度：① 按视频时长自适应缩放的预算上限（`max_model_calls`、`max_iterations`、`max_wall_s`、`max_local_cpu_s`）；② 免费发现与采样地板（L0 步长/网格/Top-K、L1 接触表启用与网格上限、L2 窗口上限与目标 fps、`detect_window` 帧率地板）；③ 有界并发与子调查策略（`max_parallel_windows`、是否允许 `SubagentRail` 长片分块）；④ 完成门与复核严格度（短片覆盖门槛、长片 Top-K 必查率、`max_steering_interceptions`、是否强制 ROI `zoom` 仲裁与独立复核）。
- **FR-003**: 解除既有 [`agent_runtime.py`](../../src/panoptes/agent/agent_runtime.py) 中硬编码的 `min(20, ...)` 迭代死顶与 [`loop/runtime.py`](../../src/panoptes/agent/loop/runtime.py) 中 `DEFAULT_CALLS_CAP=24` 的一刀切上限；三档按时长（短片 ≤60s / 中片 1–10min / 长片 10–30min+）投影参考基线如下（支持配置覆写，所有数字可单测可审计）：
  - **`medium`（快速）**：短片 ≤10 次调用 / ≤10 轮 / ≤120s；中片 ≤16 次 / ≤14 轮 / ≤240s；长片 ≤20 次 / ≤16 轮 / ≤300s；并发 ≤2；拦截上限 1 次；L0 Top-4 候选峰。
  - **`high`（默认·深度）**：短片 ≤18 次调用 / ≤14 轮 / ≤240s；中片 ≤32 次 / ≤24 轮 / ≤480s；长片 ≤48 次 / ≤32 轮 / ≤720s；并发 ≤4；拦截上限 3 次；L0 Top-10 候选峰；开启接触表粗扫与冲突 `zoom` 仲裁。
  - **`max`（极限·彻底）**：短片 ≤28 次调用 / ≤20 轮 / ≤420s；中片 ≤56 次 / ≤36 轮 / ≤900s；长片 ≤88 次 / ≤48 轮 / ≤1500s；并发 ≤4 且允许长片 `SubagentRail` 分块并行；拦截上限 5 次；L0 Top-20 候选峰 + 对照窗校验 + 强制独立复核。
- **FR-004**: 后端 API MUST 保持向后兼容：若请求未传 `effort` 但传入历史参数（`preset`、`budget_tier`、`mode`/`reasoning`），按确定性规则映射（`fast/off → medium`、`standard/auto/analysis/deep/thorough → high`、`max/unlimited → max`），且 `effort` 严禁派生出第二套执行循环或按意图拒绝只读能力。

#### 二、四层智慧抽帧金字塔（宪法 II / III）
- **FR-005**: 升级 `tool_motion_map`（L0 免费空间网格发现雷达）：① 正确接收 `points` / `max_frames` 别名，且默认按视频时长与 `effort` 自适应采样（短片 1–2 fps，10–30 分钟长片 0.5–1.0 fps，至少 120 点、上限 2,400 点，本地缩略灰度计算耗时控制在数秒内、0 Token）；② 支持 `4×3` 空间网格（及可选 ROI 掩码）帧差与直方图切变检测；③ 确定性聚类并输出按峰值显著度排序的 `candidate_windows`（含 `[t_start, t_end]`、`peak_t`、`peak_score`、`hot_grid_cells` 与对应近似归一化 `hotspot_roi`），以及静态基线区间摘要。
- **FR-006**: 升级 `tool_scan` 支持 **L1 2×2 网格接触表模式（`layout="contact_sheet"`，长区间默认启用）**与**禁止无意义放大低清源帧**：① 单帧宽度不得超过视频源原生宽度（如 `704×576` 标清源不得强拉至 `800px`，避免白多消耗 ~33% 视觉 Token）；② 接触表模式将 4 帧（单格宽度 `min(480, source_w)`，烧录清晰 `t=XXX.Xs` 绝对秒数与格序号）拼合为 1 张 ≤960px 网格图，单次调用发送 12–24 张网格图（覆盖 **48–96 个时间点**，单次 HTTP 图像字节载荷严格 ≤5.5 MB / 绝对红线 ≤7 MB，视觉 Token 仅约 6K–10K）；③ 支持结合 L0 变化曲线执行**重要性加权抽帧**（变化梯度大处加密、纯静态区稀疏）；④ 接触表观测在 `CoverageCube` 中严格落入 `sampled` 分区，工具返回与提示词 MUST 声明“接触表仅用于宏观定位，不得单独作为事件定性或否证依据”。
- **FR-007**: 升级 `tool_dense_frames` 与 `clamp_window`：① 单窗时长上限随 `effort` 投影（`medium: 24s`、`high: 32s`、`max: 45s`，帧上限 ≤45 帧、载荷 ≤5.5 MB）；② 支持**自适应 SSIM 静帧压缩**（保留首尾帧与可配置最大间隙上限，把富余帧预算动态分配给帧间变化最大的子区间）；③ 当请求窗口超出单窗上限发生钳制时，工具返回 MUST 显式包含 `truncated: true`、`requested_window`、`actual_window`、`uncovered_tail: [actual_end, requested_end]`，彻底消灭静默截断盲洞。
- **FR-008**: 升级 `detect_window` 本地零 Token 检测跟踪：解除 `max(2, min(8, count))` 硬上限，按窗口时长与 `effort` 采样 **1.0–2.0 fps**（单窗最高 60 帧，零 Token 本地 CPU），以支持真实车辆/行人越线与短时驻留跟踪；`analyze_track_pairs` 碰撞交汇提示 MUST 仅在道路交通碰撞相关任务或显式请求时生成，禁止污染非碰撞统计/监控场景。
- **FR-009**: 升级 `tool_zoom` 引导与自动触发机制：通用视觉眼睛在观察到关键目标像素偏小、文字/门缝/手部接触/姿态模糊时，MUST 输出结构化 `needs_zoom` 提示与粗略位置；系统在 `high/max` 档下鼓励并由完成门检查关键歧义点的 `zoom` 核验。

#### 三、分层上下文管理、载荷净化与 Prefix KV Cache 友好设计（宪法 XI）
- **FR-010**: 净化所有返回给主循环 LLM 的 `ToolMessage` 载荷：`inspect_video_window`、`detect_window` 等工具返回给 LLM 对话历史的 JSON MUST 剥离累积全量 `working_set.coverage_cube`、重复的 `working_set.session_observations` 与批量帧 sha256 列表，仅保留紧凑的本次结果（`observation`、`actual_window`、`truncated`/`uncovered_tail`、`density_tier`、`coverage_delta_summary`、`observation_id`、`artifact_summary`）；完整审计信封继续通过旁路写入 `WorkingSet` 与 041 Trace（零审计损失）。
- **FR-011**: 在 [`VisualWorkingMemoryProcessor`](../../src/panoptes/agent/harness/visual_working_memory.py) 与会话主循环中落地**五级分层上下文 + 静态前缀保缓存机制**：
  - **C0 冷存底库（041 Trace / ArtifactStore）**：原始帧图像、全量检测框、sha256、完整观测原文与全量 `CoverageCube`，永不直接灌入主循环，只暴露短 ID 指针。
  - **C1 全局时空骨架层（~1–2K tokens）**：全片 L0 变化热点/候选波峰表 + L1 覆盖地图（已细看/仅粗扫/未看/失败），保持全局视野。
  - **C2 滚动案卷汇总层（~3–6K tokens）**：已查完的较早工具步骤按时间线/波次确定性归约为结构化事实卡 + 实体台账指针 + 未决冲突清单（单条 ≤120 tokens，严禁覆盖底层定量数字）。
  - **C3 热工作窗（~4–12K tokens）**：仅保留最近 `4`–`6` 条精炼工具原文（超 `token_budget_target`（默认 `36K–48K` tokens）时立即触发折叠，不再被 `keep_recent=24` 锁死，最低保留最近 2 条原文）。
  - **C4 瞬态视觉通道（仅存在于眼睛子调用内）**：图片帧只在独立视觉调用请求里发送（不带主循环历史），返回文本+指针后图片天然逐出，永不滞留主循环对话历史。
  - **Prefix KV Cache 友好注入**：主循环的静态 `SystemMessage`（角色、工具规范、领域中立准则）在整个会话轮次内 MUST 保持逐字不可变；动态变化的 C1/C2 案卷与规划提示 MUST 追加至尾部消息而非每步改写 `SystemMessage` 前缀，避免每轮打穿服务端 Prefix KV Cache 导致 $O(K^2)$ Prefill 等待。
- **FR-012**: 提供轻量只读工具/能力 `recall_observation(observation_id)`（零视觉模型调用、零解码），允许主循环在需要复核早期被折叠进 C2 的观测细节时按指针即时回读 C0 原文。

#### 四、通用视觉眼睛去污染（宪法 VII）
- **FR-013**: 重构 [`eyes.describe`](../../src/panoptes/agent/eyes.py) 与 [`_prepare`](../../src/panoptes/agent/agent_runtime.py) 的视觉与系统提示词，拆分为**领域中立核心提示词**（适用全部视频，≤250 字，约束时间戳引用、时钟/切镜核对、客观可见事实、按状态合并时段、小目标模糊自报）与**按需附加的领域核验卡**（道路交通/行车记录仪碰撞、体育比分等仅在场景匹配或提示词涉及时动态注入，且中英文严格对等）。
- **FR-014**: 通用眼睛单次视觉观察输出 SHOULD 采用紧凑结构化段落（默认目标 ≤800 字，杜绝无关场景的“非行车记录仪/无记分牌”冗余免责声明），既减少视觉模型延迟与输出 Token，又减轻主循环上下文压力。

#### 五、全片长防早退完成门、有界并发与证据分辨率仲裁（宪法 I / V / X）
- **FR-015**: 升级 [`_live_completion_evaluator`](../../src/panoptes/agent/session/runtime.py) 与 [`TaskCompletionRail`](../../src/panoptes/agent/harness/rails/completion_rail.py)，移除 `5.0 <= total <= 45.0` 的短片限定，实现全片长完成门评估：
  - 短片（≤60s）：检查连续精看覆盖比例是否达到当前 `effort` 门槛（`medium ≥50%`、`high ≥85%`、`max ≥95%`）。
  - 中长片（>60s）：检查 ① 是否已运行全片 L0 雷达或覆盖率达标的 L1 接触表粗扫；② L0 发现的 Top-K 高活性候选峰是否已有对应 `effort` 要求比例被 `dense_frames`/`zoom` 细看；③ 是否存在未解决的粗细矛盾或像素模糊待 `zoom` 项；④ 若剩余预算充足且未触发 `NoProgressSignal`，推送包含**具体未看候选窗/热点 ROI** 的中英双语 steering 指令拦截早退。
- **FR-016**: 支持单轮有界并发工具执行（`max_parallel_windows` 由 `effort` 投影，默认 `high/max=4`）：当模型在单轮输出多个互不依赖的只读观测工具调用（如同时精看 4 个独立时间窗）时，并发执行解码与视觉调用，并按原始调用序确定性写入 041 Trace、预算账本与 `WorkingSet`，保持结果可回放。
- **FR-017**: 在 `max` 档长视频（≥10 分钟）场景下，允许主循环通过既有 `SubagentRail` 对多个大时段/波次分片派发预算受控的只读子调查并回收结构化观测卡（不污染主循环上下文、严格继承 `tenant_id + user_id`）。
- **FR-018**: 在 `EvidenceGraph` 规约与复核器中落地**证据分辨率裁决阶梯**：`L4 确定性测量 / L3 原生像素 zoom` > `L2 高密全帧 dense_frames (≥1fps)` > `L1 接触表 / 稀疏 scan (<0.5fps)`。当高分辨率/高密度观测与同一时段的稀疏粗扫存在语义分歧时，高密度观测自动覆写粗扫（Trace 记录 `superseded_by_higher_density`），复核器 MUST NOT 再以 30–40 秒粗扫否决连续细看结论；若同级观测冲突，完成门/复核器引导一次针对冲突区的局部 `zoom` 仲裁。
- **FR-019**: 修复常规回答因未形成可进入正文的 `Claim` 而普遍落入 `status=partial (body_claim_missing)` 的问题，确保经过真实观测并满足引用门的综合结论能够正确构图、接受复核并达成可审计终态。

#### 六、纯 Agent Harness 聊天界面简化与双语完备（宪法 IV / IX）
- **FR-020**: 简化聊天主界面（[`web/chat.html`](../../web/chat.html) 与 [`web/app/views/chat.js`](../../web/app/views/chat.js)）：移除顶部 6 个模式切换按钮（`自动判档 / 视频分析 / 深度推理 / 交通流统计 / 区域监测 / 并行分析`）与右侧旧模式提示文案，同时移除输入框底部的场景包按钮（如 `交通监控 v1.0`）。
- **FR-021**: 在聊天控制条中新增简洁的 **Effort 投入度三档选择器**（中文：`轻量 / 深度(默认) / 极限` 或 `Medium / High(默认) / Max`；英文：`Medium / High (Default) / Max`，附简明双语提示说明每档取证深度与预计耗时，且记住用户最近选择并在新会话默认 `High`）。
- **FR-022**: 所有新增 UI 字符串、工具提示、完成门引导与报告元数据 MUST 同批补齐中英双语并通过 `scripts/check_i18n.py --check`。

### Key Entities

- **`EffortLevel`**: 规范枚举 `"medium" | "high" | "max"`（默认 `"high"`），与历史值 `fast / standard / thorough / deep` 的单向兼容映射表。
- **`EffortProfile`**: 由 `(effort, video_duration_s)` 纯函数投影生成的不可变配置对象，记录预算上限、L0/L1/L2/L3 抽帧与发现参数、有界并发度、完成门拦截上限与复核强度，写入 041 Trace。
- **`L0DiscoveryResult`**: 全片零 Token 空间网格雷达输出，包含采样点数、网格尺寸、时间-活性曲线、按峰值排序的 `candidate_windows`（含 `hotspot_roi`）与静态基线区间。
- **`ContactSheetEvidence`**: L1 2×2 接触表粗扫产物，记录每张网格图包含的 4 帧绝对时间戳映射、缩放尺寸与总载荷字节数，覆盖分区固定为 `sampled`。
- **`EvidenceDensityTier`**: 规范四级证据强度枚举（`l1_coarse` < `l2_dense` < `l3_zoom` ≤ `l4_measure`），驱动冲突覆写与复核仲裁。

---

## Success Criteria *(mandatory)*

> **诚实标注**：涉及真实多模态模型质量与端到端召回的指标在完成独立人工双标 GT 评测前一律标注 `[provisional]`，不得用离线单测或单视频定性结果对外宣称正式准确率认证。

### Measurable Outcomes

- **SC-001（上下文控载）**: 在包含 ≥25 次工具调用（混合 `scan`/`dense_frames`/`detect_window`/`zoom`）的会话中，主循环单轮峰值输入上下文 MUST 稳定控制在 **`≤50,000 tokens`**（相较 2026-11-19 实测 15 步 `223,415 tokens` 降低 ≥75%），且 041 Trace 完整证据零丢失。
- **SC-002（L0 免费发现覆盖）**: 在 15–30 分钟长视频上，升级后的 L0 免费雷达 MUST 在 **≤10 秒本地 CPU、0 Token** 内完成 ≥0.5 fps（≥900 点）全片空间网格扫描并产出排序候选脉冲窗口（相较当前 1800s 仅 24 点提升 ≥35× 时间分辨率）。
- **SC-003（单次 L1 粗扫密度与载荷安全）**: L1 2×2 接触表 `scan` 单次调用覆盖 **64–96 个时间点** 且总 HTTP 视觉载荷严格 **≤5.5 MB**（距离 7 MB 网关硬线保留 ≥20% 安全余量）；30 分钟视频 ≤3 次 `scan` 即可达到 ≤10 秒最大抽样间隔。
- **SC-004（零静默截断与高密本地检测）**: `dense_frames` 超窗请求 100% 返回显式 `truncated=true` 与 `uncovered_tail`；`detect_window` 在 `high` 档 24 秒窗口实测解码并跟踪 **≥24 帧（≥1.0 fps）**（相较当前 6 帧提升 ≥4×）。
- **SC-005（零跨场景提示词污染）**: 在非车载/非交通测试集（地铁站台、内镜医疗、室内通道）上，通用视觉眼睛提示词中行车记录仪/碰撞/记分牌污染词出现率为 **0%**；非碰撞场景 `detect_window` 误报碰撞提示为 **0 条**。
- **SC-006（防早退有效拦截）**: 对 >45 秒中长视频，若模型在预算充足且仍有未查高活性 L0 候选峰时尝试提前结束，完成门拦截率达到 **100%**（修复当前 `interception_count=0` 放行缺陷）；同时在连续 2 轮无进展时 100% 正常释放，零死循环。
- **SC-007（证据分辨率仲裁正确率）**: 粗扫（gap ≥ 10s）与高密细看（≥1fps）语义冲突的合成及真实回放用例中，100% 由高密度证据覆写或触发定向 `zoom` 仲裁，不再因粗扫噪声错误否决已验证细看结论。
- **SC-008（纯 Agent 界面与门禁零回归）**: 聊天前端移除全部 6 个旧模式按钮与底部场景包按钮并上线三档 Effort 控件（默认 `High`）；`ruff check src tests`、`pytest tests/unit -q`、`scripts/check_i18n.py --check`、`scripts/dispatch_fingerprint.py --check`、`scripts/check_session_architecture.py --check --tree WORKTREE` 全部 0 错误通过。
- **SC-009（真实多领域样本前后对照 `[provisional]`）**: 在真实模型网关下重跑 2026-11-19 四段真实视频（15m 宁波车流、30m 地铁站台、15s ESD 内镜、31s `stream.mp4`）：
  - 30m 地铁站台（`high` 档）检出的真实列车开门乘降波次数与有效细看/放大覆盖较当前基线显著提升，且不再出现粗细互否导致核心结论作废；
  - 15m 宁波车流（`high` 档）零“本车引擎盖”视角错乱，核心相位/排队/瓶颈与本地高密追踪证据显著丰富；
  - 31s `stream.mp4` 碰撞确认、第三方肇事定位与回放识别保持 100% 无退化。

---

## Assumptions

- 外部多模态网关维持 OpenAI 兼容视觉接口与约 7 MB 单请求载荷软/硬红线，支持 16–45 张中等分辨率 JPEG 图像并发输入。
- 本地运行环境已安装 `ffmpeg`/`ffprobe`、OpenCV、Pillow 及可选 `yolox_s.onnx`（缺检测器权重时按宪法 V 诚实降级，不影响 L0 帧差雷达与 L1–L3 视觉链路）。
- 本规格复用既有 `043 V30` `WorkingSet`、`041 V31` 唯一追加 Trace 与 `045` Live Rails 骨架，不新增数据库表或迁移版本；与 `047`（长视频三源时基与 300s 分片冷建档）正交兼容，待 `047` 落地后，`049` 的 `Max` 档可直接无缝复用 `047` 固化缓存。
