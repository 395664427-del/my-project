# Feature Specification: 区域多路视频联合勘查与异常融合（`055-region-multisource-investigation`）

**Feature Branch**: `055-region-multisource-investigation`
**Created**: 2026-11-23
**Status**: Spec Complete · Ready for Plan
**Migration Slot**: `V35`（区域拓扑边 / 时钟标定记录 / 融合区域事件与来源佐证；相机/时钟元数据复用 V8 `videos.camera_id/site_id/capture_time/timezone`，不重复建列。`V33` 归 `047`，`V32` 预留 `045`，不占用）
**Upstream Contracts**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[043 unified-investigation-session](../043-unified-investigation-session/spec.md)、[046 dossier-reducer-closure](../046-dossier-reducer-closure/spec.md)、[047 long-video-tiered-context](../047-long-video-tiered-context/spec.md)（软依赖）、[033 agent-capability-system](../033-agent-capability-system/spec.md)（跨源时钟/拓扑/ReID 候选、三态合并）、[031 adjudication-contract](../031-adjudication-contract/spec.md)、[014 zone-intrusion](../014-zone-intrusion/spec.md)、[specs/_registry/README.md](../_registry/README.md)
**Input**: 用户描述："用户同时输入 N 段短/长视频（事件可能持续约半小时），来自同一区域的多路摄像头；希望结合视频一起分析，输出区域级异常。" 评估依据：[区域多路长视频联合分析系统性评估](../../deliverables/multi-camera-region-analysis-2026-11-23.md)（2026-11-23）。

## 0. 问题陈述与范围边界

用户场景是**同一区域的多路摄像头录像（N 段、短/长混合、单段可达 30 分钟、异常事件可能持续半小时级）被一次性提交，期望得到"区域级"的联合异常结论**，而不是 N 份互不相干的单路报告。截至 HEAD `e0333a6`（054 收口），系统性评估锁定六组结构性断层：

1. **入口割裂**：聊天 UI 每轮只发 1 段视频（`web/app/views/chat.js:1577-1588`），追问只继承最近单个 `context_video_id`（`platform/agent_api.py:165-186`）；statistics/monitoring/superpod 模式只消费首段（`agent_api.py:1248,1325,1386`）——最贴合多路区域场景的监测/统计管线恰恰不支持多路输入。真实多视频入口仅 `/api/agent/investigate` 与 dossier 页（子勘查 ≤8、串行）。
2. **统一会话跨源子执行是桩**：`investigate_source` 已注册且租约/隔离真实，但子执行 = 抽 4 帧 + 空证据图 lambda（`agent/agent_runtime.py:5099,5115-5120`）；带真实 child runner 的 `MultiSourceCoordinator`（`agent/session/multisource.py:590`）仅测试调用，`multi_reply` 无生产赋值（`agent/core.py:2612-2614`）。"父路发现线索 → 派子调查核查邻路对应时段"的动态协同尚未通电。
3. **无有界并行与长视频多路基线**：A4 for-each 串行（`agent/investigation.py:382`），平台任务并发默认 1（`platform/config.py:211`）；N×30min 从未实测；主循环工具并行未真正启用（054 `capability-analysis.md:89,117`）。
4. **区域与时钟元数据未闭环**：`videos.camera_id/site_id/capture_time/timezone` 列存在且可写（V8，`platform/repo.py:570`），但 ingest/memory 路径写空（`retrieval/indexer.py:310,588`）；检索无 camera/site 过滤（`retrieval/models.py:24-33`）；无相机组/拓扑登记；时钟偏移无标定，未知偏移只能 ±60s 扩窗。
5. **区域级事件融合/去重不存在**：Event v4 无 `camera_id/zone` 字段（`models/event_v4.py:87`）；无去重键（017 FR-017 仅规格）；无"同一事件多机位佐证 vs 独立事件"的融合判定；跨视频外观候选仅旧 dossier 路径有。
6. **多机位质量无证据**：真实验证仅"同一 42.58s 素材两份副本"（T-20261110-03，merge=insufficient_evidence）；T096 road+rail 混合源验收**不通过**（dossier 重复铁路事件、无公路子事件）且未重跑（033 `validation.md:381,458`）；无多机位独立 GT。

> **架构红线（非目标声明）**：
> - **禁止**新建第二套执行器、第二份 RunStore、静态"区域调度器"或 `if domain ==` 执行分支（宪法 X/VII）。子勘查复用**同一** ReAct 内核与 InvestigationSession 机制；区域融合是**确定性平台归约器**（与 `WorkingSetReducer` 同范式），不调模型产事件、不产计数。
> - **不做在线 RTSP 实时链路**（017  territory）：本规格只覆盖**离线录像批处理**的多路联合勘查。
> - **不实施 047 五级上下文/冷建档底座**：047 是上游软依赖。本规格实现父侧"有界子案卷视图 + 每源隔离"，跨问题零重算复用待 047，不被其阻塞。
> - **不做跨机位身份确认**（宪法 III）：跨源外观关联恒 `candidate_only=True / identity_claim=False`；严禁人脸建库/比对与跨会话自然人身份绑定。
> - **不引入新 ReID 权重/标定**（045 Wing A 后续）：复用现有 SigLIP2 候选机制并如实声明 `calibrated=False`。
> - **禁止**在真实多机位独立 GT 跑出前宣称召回率/准确率/去重正确率达标（宪法 VI；所有质量 SC 保持 `[provisional]`）。

---

## User Scenarios & Testing *(mandatory)*

### User Story 1 - 多视频统一入口与会话继承 (Priority: P1 · MVP)

用户在聊天主界面一次附加 N 路（≤8）同区域视频并提出区域问题（"这个区域这几路画面里有没有异常/有没有人闯入/哪里拥堵"），N 路进入**同一个调查会话**的范围；后续追问无需重新上传即继承多视频集合；把范围缩到其中几路或换成另一组视频时，会话正确更新范围并失效旧绑定。选择监测/统计类深度分析时，N 路各自按本路区域参数执行，不再被静默截取首段。

**Why this priority**: 入口是一切后续价值的前提。今天用户在聊天里根本无法表达"把这 N 路一起分析"，多路能力被锁在独立 API/页面里，与"纯 Agent Harness 统一入口"（宪法 IX）的产品形态割裂。

**Independent Test**: 本地会话附加 4 路本人视频（2 短 + 2 长）问区域问题：断言会话范围含 4 源、回答逐源声明覆盖；追问"第 2 路再细看"继承 4 路并把子问题绑定第 2 路；缩到 2 路更新范围；换成无交集新视频清空失效帧覆盖（046 换片语义）。

**Acceptance Scenarios**:

1. **Given** 用户拥有 4 路视频，**When** 聊天一次附加 4 路并问区域问题，**Then** 同一会话范围含 4 个源，回答对每路给出覆盖与结论状态，不静默丢弃任何一路。
2. **Given** 上一轮会话绑定 4 路，**When** 用户不重新附加直接追问，**Then** 范围继承 4 路；显式缩窄到其中 2 路保留同一会话并更新范围；换成无交集新视频集时旧源绑定解除、失效帧覆盖清空。
3. **Given** 用户提交 10 路（>8），**When** 受理，**Then** 前 8 路进入执行，其余 2 路**显式声明**"因并发/预算上限未提交，计入未看覆盖"，不静默丢弃。
4. **Given** 用户选监测模式并附 N 路视频与各路区域参数，**When** 提交，**Then** 逐源分发执行（每源用本路区域预设）或对缺参数的源返回明确 `capability_gap`；**禁止**只取首段。
5. **Given** 附加中混入他人/不存在的视频 ID，**When** 受理，**Then** 跨用户/不存在同形 404，不泄露存在性。

---

### User Story 2 - 真实跨源子勘查（去桩）与线索驱动协同 (Priority: P1 · MVP)

父调查在第 1 路发现线索（例如有人离开画面边界、某物体被遗留），由**同一执行循环**动态签发子调查请求，去第 2 路的对应时段真实核查；子调查拥有独立的工作状态、预算租约与轨迹父子链接，其结论以"疑似/未复核"安全合入父案卷，经复核后才可晋升；父级据此合成跨路结论。越权源、预算不足、子调查失败都被诚实拦截或声明。

**Why this priority**: 这是"联合分析"区别于"逐路各跑再拼接"的核心机制——线索驱动的跨源假设检验。今天该工具是 4 帧空图桩，跨源核查是假的；机制/契约/隔离/预算已就绪，只差真实子执行器接线，是小改动大收益。

**Independent Test**: 本地 HTTP 模拟模型 + 2 路真实视频：父观察 A 路产出方向线索 → 调 `investigate_source(B, t±Δ, 子问题)` → 子调查产生 ≥1 条真实工具轨迹与覆盖增量 → 合入父图带来源归属与 suspected 态；越权源 404；子预算 ≤ 父剩余 × 租约比；子失败进覆盖缺口。

**Acceptance Scenarios**:

1. **Given** 双路会话且视觉可用，**When** 父调用 `investigate_source(B, 窗口, 子问题)`，**Then** 子调查执行真实观察工具（非 4 帧桩），轨迹含父子链接，子覆盖独立计入区域覆盖。
2. **Given** 子调查产出结论，**When** 合入父图，**Then** 初始 `suspected / body_eligible=False`，经四层复核方可晋升；合并态用 `agree/conflict/insufficient_evidence`，冲突双方保留不投票。
3. **Given** 请求的源不属于当前用户或不存在，**When** `investigate_source`，**Then** 同形 404，不执行、不泄露。
4. **Given** 父剩余预算不足以签发租约，**When** 创建租约，**Then** 执行前拒绝并诚实声明，不超支。
5. **Given** 子调查失败/超时，**When** 合并，**Then** 失败区间计入区域覆盖缺口与局限，不抵消其它路的覆盖与结论。

---

### User Story 3 - 有界并行执行与 N×30min 真实基线 (Priority: P1)

N 路子勘查在**有界并发**内并行执行（并发上限由投入度投影，不是硬编码意图分支）；每源预算隔离、合计不超父预算；短/长视频按各自时长分桶独立投影。完成后建立 N×30min（≥4 路、至少 1 路 ≥1800s）的真实网关基线：墙钟、调用、token、本地 CPU 秒、逐源覆盖分项建账，并与串行对照。

**Why this priority**: 串行 N×30min 的墙钟不可用（默认并发 1 时 4 路需 7–72 分钟）；并行必须有界、可审计、成本不串账（宪法 X 并发边界投影、051 成本隔离）。没有真实基线，"支持 N×30min"只是投影断言。

**Independent Test**: 4 路真实素材（含 ≥1 路 30min）effort=high 实跑：实际并发 ≤ 投影上限；逐源六分区覆盖声明完整；父+子成本双账无串账；墙钟 ≤ 投影预算；与串行对照提速 ≥1.5×（provisional）。

**Acceptance Scenarios**:

1. **Given** 4 路含 long_30m 桶视频，**When** high 档执行，**Then** 实际并发 ≤ 投入度投影的并发上限，无无界扇出；排队位置可审计。
2. **Given** 任一路失败/超时，**When** 整轮结束，**Then** 其它路不受影响，失败路计入"未看/取证失败"分区并如实声明。
3. **Given** 执行完成，**When** 查看成本账本，**Then** 父与每路的调用/token/CPU 秒/墙钟双记、逐调用隔离无串账；未知维度保持 null，不以 0 冒充。
4. **Given** 同素材重跑且指纹匹配，**When** 观察工具取帧，**Then** 既有帧缓存/分段索引复用命中并声明（跨问题零重解码的冷建档复用属 047，不在此宣称）。

---

### User Story 4 - 区域元数据登记与时钟对齐 (Priority: P2)

用户把 N 路登记为**一个区域**（站点/相机组），登记或修正每路的拍摄时间、时区与时钟偏移（人工登记或锚点实测），并登记相机间的通行时间拓扑。系统据此构建**墙钟对齐的区域时间线**：对齐状态三态（shared/measured/unknown）带不确定度；未知偏移不当 0；跨源"谁先谁后/能否接力"由拓扑门控判定并可追溯。

**Why this priority**: "同一区域"是物理事实，需要元数据表达；没有时钟对齐，跨路时间结论全部失真。这是区域级异常分析可信的地基，但依赖用户元数据，故列 P2。

**Independent Test**: 4 路带 capture_time → 墙钟时间线三口径误差 <0.1s；1 路缺元数据 → 该路 unknown ± 窗口显式声明；登记 A→B 通行 8s 拓扑边 → 跨源候选 reachability 输出 possible/rejected/unknown 带 trace；修正偏移 → 时间线/候选零重解码重算并版本更新。

**Acceptance Scenarios**:

1. **Given** 4 路均带 capture_time/timezone，**When** 构建区域时间线，**Then** 按墙钟对齐，每条带源相机、本路时刻与墙钟时刻。
2. **Given** 某路缺 capture_time，**When** 构建时间线，**Then** 该路 `alignment=unknown`、按不确定度扩窗，显式声明"未做墙钟对齐"，不伪造偏移 0。
3. **Given** 用户登记拓扑边（A→B 通行时间），**When** 判定跨源接力候选，**Then** reachability 输出 possible/rejected/unknown 且带偏移/边/窗口 trace；未登记拓扑不硬拒（unknown）。
4. **Given** 用户修正时钟偏移或拓扑，**When** 重算，**Then** 依赖结论版本更新、旧结论标 stale（撤回传播），零重解码。

---

### User Story 5 - 区域事件融合与区域案卷输出 (Priority: P2)

确定性融合归约器消费**两轨输入**——子勘查的语义结论（VLM 轨）与逐源确定性测量事件（监测/统计包的测量轨）——按去重键 `(camera_id, subject_key, event_type)` + 墙钟重叠 + 拓扑可达判定"同一事件多机位佐证"还是"独立事件"，按独立性计数佐证（副本/同独立组只作非独立佐证），输出**区域案卷**：墙钟时间线 + 融合事件（结论三态 + 证据三元组）+ 跨源候选关联 + 逐源六分区覆盖 + 区域覆盖缺口与未解释时段 + 已知局限 + 成本双账，双语。

**Why this priority**: 这是"输出区域级异常分析"的最终交付物。没有融合层，N 路只是 N 份独立报告；对半小时级长时状态异常（拥堵/滞留/持续闯入），测量轨全程覆盖 + 融合才是正确形态（宪法 II/III），VLM 轨负责开放问题与跨源假设检验。

**Independent Test**: 合成双路同事件（同 subject_key、墙钟重叠、拓扑可达）→ 1 个融合事件 + 2 独立佐证；双路独立事件 → 不合并；一路是另一路副本 → 佐证计数 1 + 非独立声明；缺证据三元组的事件 → 只进局限不进正文。

**Acceptance Scenarios**:

1. **Given** 两路观察到同一事件（去重键匹配 + 时间重叠 + 拓扑可达），**When** 融合，**Then** 产出 1 个融合事件、独立佐证计数=2；状态按证据门（confirmed 需测量或 ≥2 独立证据 + 模型原话 + 三元组，否则 suspected/unreviewed）。
2. **Given** 两路各观察到不同事件，**When** 融合，**Then** 保持独立，不强行合并。
3. **Given** 同事件两路但一路媒体是另一路副本（同内容哈希/同独立组），**When** 融合，**Then** 独立佐证计数=1 并附非独立声明。
4. **Given** 某融合事件缺证据三元组任一项，**When** 生成案卷，**Then** 该事件不进正文，只进"已知局限"。
5. **Given** 区域案卷生成，**When** 用户查看，**Then** 含逐源六分区覆盖、区域缺口、未解释时段、成本双账，中英双语完整。

---

### User Story 6 - 跨源候选关联与区域检索/记忆 (Priority: P3)

统一会话内可用跨源外观候选（`reid_compare`/候选关联，恒候选非身份）；检索支持按 camera/site 过滤与区域分组，入库路径写入相机元数据；跨视频记忆检索注册为会话工具（租户+属主收窄、撤回过滤、索引代际门），撤回传播到后续勘查与报告。

**Why this priority**: 区域级"跨路找同一目标/同一事件"需要检索与记忆支撑。今天 `memory_recall` 仅 GET API 未进会话、检索无 camera 过滤、ingest 写空元数据——这些是融合与协同的配套能力，机制已存在，列 P3 接线。

**Independent Test**: 双路外观记录+向量 → 余弦≥阈值且拓扑可达 → 候选（非身份），缺向量进 skipped（不当"不像"）；按 site_id 检索只返回本区域视频（租户+用户收窄）；撤回某跨源结论 → 后续检索/勘查标 stale。

**Acceptance Scenarios**:

1. **Given** 双路外观记录与向量，**When** 计算跨源候选，**Then** `candidate_only=True / identity_claim=False`；缺向量/维度不符进 skipped，不当"不像"。
2. **Given** 区域视频入库带 camera/site 元数据，**When** 按 site 过滤检索，**Then** 只返回本区域视频，ingest 路径不再写空元数据。
3. **Given** 某跨源结论被撤回，**When** 后续勘查/检索/报告引用它，**Then** 撤回传播、依赖结论标 stale，不改写历史审计。

---

### User Story 7 - 多机位独立 GT 与评测闭环 (Priority: P3)

建立多机位区域级**独立双标 GT** 协议与登记表（事件级 P/R、每分钟误报率、时间对齐误差、去重正确率、跨源关联命中），重跑 T096 混合源验收；GT 采标完成前所有质量指标 `provisional`，gold 必须独立（自产只作回归）。

**Why this priority**: 宪法 VI——没有独立 GT，"区域异常分析"的质量无法举证；T096 失败是未偿还的验收债。机制（US1–US6）可先交付，质量认证待 GT，故列 P3 但不可省略。

**Independent Test**: GT 登记表（blocked 槽位诚实）；评测跑者产出"区域融合 vs 逐源独立 vs 无融合基线"对照表；T096 road+rail 重跑通过（无重复事件、无缺失子事件）。

**Acceptance Scenarios**:

1. **Given** GT 未采标，**When** 生成评测报告，**Then** 所有准确率指标标 `provisional`，无达标宣称。
2. **Given** T096 混合源素材重跑，**When** 生成 dossier，**Then** 公路子事件存在、铁路事件不重复、合并态正确。
3. **Given** 独立双标 GT 达最小样本量，**When** 评测，**Then** 事件级 P/R、每分钟误报、时间对齐误差、去重正确率分项报告并并列成本。

---

### Edge Cases

- **N>8**：显式声明未提交部分并计入未看覆盖（沿用 MAX_CHILDREN 语义），不静默丢弃。
- **短/长混合**：每源独立 effort 分桶（short/medium/long/long_30m），父预算 = Σ 子租约 + 父合成余量；不按源数平均摊派。
- **重复媒体（同 SHA256/同独立组）**：非独立佐证，融合与复核均声明（043 T124）。
- **全部子勘查失败**：父 status=degraded，区域案卷显式"没有已分析产物；时间线为空不代表没有异常"。
- **时钟元数据全缺**：时间线仅 camera-relative，alignment=unknown，跨源时间结论降级为候选。
- **拓扑未登记**：reachability=unknown（非 rejected），候选保留但声明"无拓扑门控"。
- **子调查迟到/取消**：租约 fencing，迟到写回隔离（late_rejected）；已完成部分的观测/覆盖/成本不丢（宪法 XII）。
- **跨源借框**：用 A 路 track_id 裁 B 路 → `handle_source_mismatch` 拒绝（046 边界）。
- **同会话并发区域问题**：WorkingSet CAS 单写者，融合归约器只写 expected_revision，迟到并发不污染活图。
- **监测模式某路场景不适配**：scene_guard 逐源判定，不适配路返回 capability_gap，不拖垮其它路。
- **长视频父上下文膨胀**：父只消费有界子案卷视图（固定 token 上限）；原始帧、全量 WorkingSet/CoverageCube 快照禁入父上下文（宪法 XI）。
- **半小时级长时状态事件**：抽样覆盖不足以定性全程；测量轨（zone/station 状态机）全程覆盖为主判据，VLM 抽样只作候选定位，不得以抽样段说"没有"。

## Requirements *(mandatory)*

### Functional Requirements

#### 入口与会话范围
- **FR-001**: 聊天入口 MUST 支持单轮附加 N（≤8）路视频并进入同一 InvestigationSession 范围；UI 与 API 口径一致，不得 UI 单路/API 多路割裂。
- **FR-002**: 多视频集合 MUST 跨轮继承；缩窄保留同一会话并更新范围；换成无交集新集 MUST 解除旧源绑定并清空失效帧覆盖（046 FR-006 语义）。
- **FR-003**: N>8 MUST 显式声明未提交源并计入未看覆盖；禁止静默丢弃。
- **FR-004**: statistics/monitoring/superpod 模式的多视频输入 MUST 逐源分发（每源用本路参数）或返回明确 `capability_gap`；禁止只取首段。
- **FR-005**: 所有多源查询与子勘查 MUST `tenant_id + user_id` 双收窄；跨用户/不存在同形 404。

#### 真实跨源子勘查
- **FR-006**: `investigate_source` MUST 执行真实子调查（同一 ReAct 内核 + 独立 WorkingSet + 预算租约 + 041 父子轨迹链接）；禁止 4 帧空图桩。
- **FR-007**: 子调查预算 MUST ≤ 父剩余预算 × 租约比（默认 0.5），超支执行前拒绝；父子成本逐调用隔离入账，不串账。
- **FR-008**: 子结论 MUST 以 `suspected / body_eligible=False` 合入父图，经四层复核方可晋升；合并态用 `agree/conflict/insufficient_evidence`，冲突双方保留不投票。
- **FR-009**: 子失败/超时 MUST 产出失败区间并计入区域覆盖缺口与局限；不抵消其它源覆盖。
- **FR-010**: 子调查工具集 MUST 按源场景收窄（scene_policy）；跨源借框/句柄源不匹配 MUST 拒绝（`handle_source_mismatch`）。

#### 有界并行与基线
- **FR-011**: N 路子勘查 MUST 在有界并发内并行，并发上限由 effort 投影（非硬编码意图分支）；实际并发与排队位置可审计。
- **FR-012**: 每源 effort 分桶独立；父预算投影 = Σ 子租约 + 父合成余量，分项建账。
- **FR-013**: N×30min（≥4 路、≥1 路 ≥1800s）MUST 建立真实网关基线（墙钟/调用/token/CPU 秒/覆盖分项），标 `provisional`。
- **FR-014**: 成本双记（模型调用 + 本地计算）MUST 覆盖父与每子；未知维度保持 null，不以 0 冒充。

#### 区域元数据与时钟
- **FR-015**: 平台 MUST 支持把 N 路登记为一个区域（站点/相机组）；`camera_id/site_id/capture_time/timezone` 入库可编辑，ingest/memory 路径 MUST NOT 写空。
- **FR-016**: 时钟偏移 MUST 支持人工登记与锚点实测两来源；未知偏移 MUST NOT 当 0，按不确定度扩窗（默认 ±60s）；对齐三态 `shared/measured/unknown`。
- **FR-017**: 区域时间线 MUST 在 capture_time 存在时投影墙钟；缺失显式声明"未做墙钟对齐"；时间换算经各源唯一 TimeBase，禁止跨源混用彼此时基。
- **FR-018**: 相机拓扑（通行时间边）MUST 可登记；reachability 门控输出 possible/rejected/unknown 带 trace；未登记拓扑 MUST NOT 硬拒（unknown）。
- **FR-019**: 时钟/拓扑元数据修正 MUST 触发依赖结论版本更新与 stale 标记（撤回传播），零重解码。

#### 区域融合与案卷
- **FR-020**: 区域事件融合 MUST 为确定性平台归约器（零模型调用），消费子勘查结论与逐源测量事件两轨输入。
- **FR-021**: 去重键 MUST 为 `(camera_id, subject_key, event_type)` + 墙钟重叠 + 拓扑可达；仅键匹配而时间/拓扑不可达 MUST NOT 合并。
- **FR-022**: 同事件多机位佐证 MUST 按独立性计数（content_hash/independence_group）；副本/同独立组只作非独立佐证。
- **FR-023**: 融合事件状态 MUST 遵循结论三态；`confirmed` 需（测量或 ≥2 独立证据）+ 模型原话 + 证据三元组；证据不足 suspected/unreviewed，不硬凑。
- **FR-024**: 事件模型 MUST 加法扩展 camera_id/zone/region 归属字段（旧消费者按未知枚举降级）；区域案卷 MUST 含墙钟时间线、融合事件、跨源候选、逐源六分区覆盖、区域缺口、未解释时段、局限、成本双账，双语。
- **FR-025**: 区域融合 MUST NOT 产身份结论；跨源外观关联恒 `candidate_only=True / identity_claim=False`。
- **FR-026**: 父上下文 MUST 只消费有界子案卷视图（固定 token 上限）；原始帧与全量 WorkingSet/CoverageCube 快照禁入父上下文（宪法 XI）。

#### 检索与记忆
- **FR-027**: 检索 MUST 支持 camera_id/site_id 过滤与区域分组；入库路径写入相机元数据。
- **FR-028**: 跨视频记忆检索 MUST 注册为会话工具（租户+属主收窄、撤回过滤、索引代际门）；撤回传播到后续勘查与报告。

#### 评测与门禁
- **FR-029**: MUST 建立多机位区域级独立双标 GT 协议（事件 P/R、每分钟误报、时间对齐误差、去重正确率）；GT 前所有质量指标 provisional；gold 必须独立（自产只作回归）。
- **FR-030**: T096 混合源验收 MUST 重跑并通过（无重复事件、无缺失子事件）。
- **FR-031**: 实现 MUST 保持分发指纹/架构门禁/双语/密钥扫描全绿；新能力以工具/策略/知识进入，执行循环与计划生成零改动（宪法 X）。
- **FR-032**: 所有新增用户可见字符串 MUST 同批补 zh/en。

### Key Entities

- **RegionScope（区域范围）**: 站点/相机组 + 源集合 + 拓扑边 + 共享时基引用；父会话范围的投影，不另建平行计数。
- **CameraClockAlignment（时钟对齐）**: 偏移来源（人工/锚点实测/未知）+ 不确定度 + 对齐三态 + 墙钟投影；未知≠0。
- **CameraTopologyEdge（拓扑通行边）**: from/to 相机 + 通行时间 + 容差；reachability 门控输入，拒绝可追溯。
- **FusedRegionEvent（融合区域事件）**: 去重键 + 源事件引用集 + 独立佐证计数 + 结论三态 + 证据三元组 + 双语；由确定性归约器产出。
- **RegionDossier（区域案卷）**: 墙钟时间线 + 融合事件 + 跨源候选 + 逐源覆盖 + 区域缺口/未解释时段 + 局限 + 成本双账；父会话只读投影。
- **ChildInvestigationLease（子调查租约）**: 源 + 窗口 + 子问题 + 预算比 + 父子轨迹链接 + fencing；复用 SubagentRail 契约。

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001（入口统一）**: 用户聊天附加 ≤8 路问区域问题，100% 进入同一会话；追问继承/缩窄/换片行为契约测试 100% 通过；监测/统计多路不再静默取首段。
- **SC-002（真实子勘查）**: 跨源子调查真实执行率 100%（无桩）；子轨迹/覆盖/预算独立可审计；越权访问拦截率 100%；子结论初始 suspected 率 100%。
- **SC-003（有界并行基线）**: 4×30min 真实基线建立，实际并发 ≤ 投影上限、墙钟 ≤ 投影预算、逐源六分区覆盖声明完整；对串行提速 ≥1.5× `[provisional，真实网关实测]`。
- **SC-004（时钟对齐）**: 带 capture_time 素材墙钟对齐三口径误差 <0.1s；缺元数据 100% 显式 unknown 声明，零伪造偏移 0。
- **SC-005（融合正确性）**: 合成+真实素材门禁——同事件去重正确率、独立事件不合并率、副本非独立声明率 100%（fixture 门）；真实素材事件级 P/R `[provisional，待独立 GT]`。
- **SC-006（证据可追溯）**: 区域案卷每条融合事件可回溯源相机+帧区间+测量/原话，可追溯率 100%；缺三元组事件进正文率 0%。
- **SC-007（父上下文有界）**: N=8×30min 连续 ≥5 轮追问，父上下文常驻载荷不随源数×时长线性膨胀（固定上限内），历史原始帧残留 0。
- **SC-008（评测闭环）**: T096 混合源重跑通过；多机位 GT 登记表建立（blocked 槽位诚实）；GT 前所有准确率指标 provisional，无达标宣称。
- **SC-009（门禁）**: 分发指纹不变、架构 count_growth=0、双语 missing=0、密钥扫描 0 命中。

## Assumptions

- **离线录像批处理**场景；在线 RTSP 实时值守属 017，不在本规格。
- N 默认上限 8（沿用 MAX_CHILDREN 语义），>8 显式声明；并发默认 2–4，由 effort 投影。
- **047 为上游软依赖**：本规格实现父侧有界子案卷视图与每源隔离；跨问题零重算冷建档复用待 047，不被其阻塞。
- 复用既有资产：043/046 统一会话、SubagentRail 租约、MultiSourceCoordinator 契约、033 camera_topology 原语、031 三态、014/station 测量包、054 长视频分桶与并发裁判。
- ReID 用现有 SigLIP2（`calibrated=False`）候选机制；专用权重/标定属 045 Wing A 后续，不在本规格。
- 时钟元数据由用户提供或锚点实测；**自动偏移估计（同步事件检测）不在 v1**。
- 基线素材可用用户 `videoTest` 22 路 LTA 30min + 15min 4K；多机位独立 GT 需独立采标（blocked 诚实）。
- 迁移槽 `V35`（区域拓扑/时钟标定/融合事件）；相机/时钟元数据复用 V8，不重复建列。
- 异构双模型档案（fast≠strong）使真实独立复核可用；单模型档案诚实 partial（宪法 V）。
- 半小时级长时状态异常以测量轨全程覆盖为主判据；VLM 抽样只作候选定位（宪法 II/III）。