# Video Agent Superpod 端到端设计

> 状态：设计稿，2026-10-29，**未实现**。
> 关联：[分析/文献稿](./video-agent-superpod.md) · [016 规格](../../specs/016-video-agent-superpod/spec.md) ·
> [交互架构图](./video-agent-superpod-architecture.html)。
> 本文回答“从用户提问到报告落库，整条链路怎么走、谁负责什么、失败怎么处理、怎么证明有效”。

## 0. 设计目标与非目标

### 0.1 目标

1. **更快看到更多相关画面**：同预算下，长视频粗扫的端到端时间显著低于单 agent 串行基线。
2. **不牺牲证据纪律**：每条结论有帧/测量/模型原话与覆盖；没看过的区间不能写成“没有”。
3. **可调度**：按租户配额、模型服务吞吐、预算与时限决定 worker 数、粒度与降级。
4. **可扩展到大图**：同一套“分解 → 并行 worker → 证据合并”机制支持卫星/航拍 tile。
5. **可复盘**：运行记录包含任务图、worker 版本、模型/提示词版本、成本、覆盖、冲突与降级。

### 0.2 非目标

- 不做“全片每帧一个通用视觉 agent”的默认路径。
- 不承诺无限并发/无限算力；不把 agent 数量当吞吐。
- 不做实时流、训练/微调、跨机位身份确认。
- 不替代 012 的深推理语义、015 的技能包作者化、013/014 的确定性管线。

### 0.3 三条不变量

1. **证据先于结论**：没有证据与覆盖的 Claim 不进入正文。
2. **粒度有理由**：每个 fan-out 任务必须说明“为什么切这么细”（片段/tile/帧 + 子问题）。
3. **失败可见**：不可用、超时、限流、预算、未覆盖必须显式，不能伪装成“未检出”。

## 1. 角色、入口与请求契约

### 1.1 角色

| 角色 | 关心什么 | 能做什么 |
|---|---|---|
| 分析员 | 快速找到值得看的片段/目标 | 提交任务、看进度、看证据、追问 |
| 值班/运营 | 覆盖、告警、成本 | 看运行状态、覆盖、降级、成本 |
| 评审/管理员 | 结论可信、配额、审计 | 复核高风险 Claim、改配额、回滚 |
| 平台工程师 | worker/模型/容量 | 注册 worker、调路由、看可观测性 |

### 1.2 入口

- 聊天/Agent（011）：自然语言 + 视频/影像附件 + 预算/时限。
- 任务提交页/API：显式 `mode=scan|focus|satellite`、`pack/flow`、`time_range`、`roi`。
- 技能包 Studio（015）：`superpod.scan` / `superpod.focus` 节点。
- 定时巡检：按点位/区域批量提交，结果进事件/报告库。

### 1.3 请求契约（逻辑字段）

| 字段 | 必填 | 说明 |
|---|---|---|
| `question` | 是 | 用户目标；用于问题契约、证据槽位、报告 |
| `media` | 是 | 视频/影像引用；租户内授权对象 |
| `mode` | 否 | `scan`（粗扫）/`focus`（窗口细看）/`satellite`；默认按问题与媒体推断 |
| `time_range` / `roi` | 否 | 用户给定范围；只作先验，不排除其他候选 |
| `pack_id` / `flow_id` | 否 | 场景包/技能流程；决定证据契约与 worker 组合 |
| `budget` | 否 | 最大金额/调用/帧；缺省用租户默认 |
| `deadline_s` | 否 | 期望完成时间；触发调度/降档 |
| `output` | 否 | 报告/时间线/目标列表/标注视频；默认双语报告 |
| `lang` | 否 | zh/en；默认租户设置 |

## 2. 端到端主流程（视频）

### 2.1 总览

```text
S0 受理与校验
  → S1 问题契约与计划
  → S2 任务图分解
  → S3 调度与派发
  → S4 感知粗扫（L0/L1）
  → S5 协调器评估
  → S6 候选窗细看（L2）
  → S7 帧级验证（L3，按需）
  → S8 证据合并与 Claim
  → S9 报告与产物
  → S10 落库、记忆写回、追问复用
```

### 2.2 S0 受理与校验

**输入**：请求契约、媒体、租户/用户、配额。

**动作**：

1. 校验租户/用户对媒体的访问权（不存在与越权同形 404）。
2. 用解码实测读取时长、帧率、分辨率、帧数；**不用模型猜**，不用容器 duration 代替解码结果。
3. 校验视频可解码、音轨/旋转/可变帧率等元数据；不可读则明确失败。
4. 读取租户配额（并发/金额/帧）、模型档案（快/强/视觉是否可用）、场景包/流程。
5. 生成 `run_id`，写 `SuperpodRun(status=accepted)`，发 `run.accepted`。

**失败**：媒体缺失/不可读/越权/配额不足 → `failed` 或 `awaiting_confirmation`；不进入模型调用。

### 2.3 S1 问题契约与计划

**动作**：

1. 解析问题：意图/题型/证据槽位/风险/输出要求；无法归类的开放问题仍可执行（宪法 IX）。
2. 选择模式与漏斗：
   - `scan`：长视频先粗扫；
   - `focus`：用户给定时间窗/短片段；
   - `satellite`：大图 tile；
   - 默认：长视频 scan → 候选 focus；短视频直接 focus。
3. 选择 scan profile：`scan_lite` / `scan_standard` / `scan_full`（按活动、时长、预算、GPU/服务容量）。
4. 估算：片段数、帧数、VLM 调用、token、金额、墙钟、需要 worker 数。
5. 若估算超预算/时限：给出降档方案（降 fps、减窗口、跳过可选验证、只做确定性感知），必要时请求确认；显式深请求不被内部档位拒绝，但成本确认必须真实。

**输出**：`plan`（版本、粒度、worker 配比、覆盖预期、成本/时延、降级点）。

### 2.4 S2 任务图分解

**节点类型**：

| 节点 | 作用 | 并行 |
|---|---|---|
| `ingest` | 元数据/解码/抽帧准备 | 串行一次 |
| `l0` | 活动网格/帧差/光流/场景指纹 | 按块并行 |
| `segment_scan` | 片段级 1–2fps 检测/跟踪/观察 | 按片段并行 |
| `candidate_rank` | 候选融合/排序（L0+事件+检索+意图+时间提示） | 单点/分片 |
| `focus` | 候选窗 4–8fps 抽帧 + 8–16 帧/次 VLM | 按窗口并行 |
| `frame_verify` | 帧级专门子问题/测量/OCR | 按帧/小窗并行，受预算约束 |
| `measure` | 几何/接触/停留/计数 | 按窗/轨迹并行 |
| `merge` | 去重/对齐/冲突/覆盖/Claim | 分片后汇总 |
| `claim_gate` | 证据/覆盖/高风险复核 | 串行门 |
| `report` | 双语报告/JSON/产物 | 串行 |
| `memory_write` | 写回 M3/M6 记忆、索引 | 异步 |

**每个任务必须带**：`task_id`、`parent_id`、`kind`、`scope`（时间/ROI/tile）、`input_refs`、`output_schema`、`deadline_s`、`budget`、`priority`、`attempt`、`status`。

**依赖与并行**：`segment_scan[i]` 之间无依赖；`focus` 依赖 `candidate_rank`；`merge` 依赖所有 focus/measure；`claim_gate` 依赖 merge。任务图落库，可恢复。

### 2.5 S3 调度与派发

**调度器职责**：

1. 从 ready 队列取任务，按优先级/租户配额/模型并发/worker 健康派发。
2. 任务租约 + 心跳；失败重排；最大尝试次数；幂等键。
3. 批处理兼容：同模型/同提示/同尺寸/同输出 schema 的调用合并；外部 API 按并发上限，自托管按 continuous batching。
4. 慢任务：hedged request / 克隆；重复结果按 `task_id+result_hash` 去重。
5. 取消：停止派发新任务；在途调用记录结果/费用；不把运行标成功。
6. 过载：排队、降档、拒绝并说明；不静默丢任务。

**事件**：`task.queued/started/finished/degraded/failed`、`run.degraded`、`run.awaiting_confirmation`。

### 2.6 S4 感知粗扫（L0/L1）

**L0（零 token）**：

- 活动网格（如 8×8）逐秒/逐采样点：帧差、直方图、MOG2 前景、光流方向/能量。
- 场景指纹：固定/手持/车载、昼夜、天气、主要参与者、可见设施。
- 输出：活动峰、候选区间、每段活动摘要。

**L1（片段级）**：

- 10–30s 片段、1–2fps；检测/跟踪/测量；轻量 VLM 只在必要时。
- 输出：track、事件候选、计数/停留/区域信号、片段摘要。
- 每个片段写覆盖：`fine/index_only/unscanned`、帧数、有效密度、最大间隔。

**候选融合**：L0 峰 + 事件命中 + 检索命中 + 意图目标类别 + 用户时间提示 + 场景包规则；每个候选带 `score_parts` 与 `why`。

### 2.7 S5 协调器评估

**读**：候选、覆盖、成本、预算、剩余时限、已确认证据。

**判断**：

- 证据已足够（槽位满足、覆盖达标）→ 进入 merge；
- 没有候选但覆盖充分 → 生成负发现（查了哪里、用什么方法、没看到什么），进入 merge；
- 有候选 → 选择 3–5s focus 窗口，派发；
- 预算/时限不足 → 降档或停止，声明覆盖缺口；
- 连续两轮无新增/边际增益低于阈值 → 停止。

**记录**：每轮候选来源、预期增益、实际新增证据、成本、覆盖增量、终止原因。

### 2.8 S6 候选窗细看（L2）

**窗口**：候选锚点 ±1–2s；默认 3–5s；不足再扩。

**取帧**：

- 4–8fps 解码，按局部运动能量/测量极值/时间多样性选 8–16 帧；
- 必含锚点：峰前/峰值/峰后；避免均匀抽帧漏掉瞬间；
- 原生分辨率 ROI 裁切 + HUD/编号标记（同一 track 同一编号）；
- 拼图/差分图作为补充，不替代原帧。

**模型调用**：

- 一次多帧 VLM 调用（8–16 帧）建立时序描述；
- 结构化输出：实体、动作、时间、关系、置信、证据帧；
- 每窗口一条观察，挂真实帧时刻；不按窗口起点编造时间。

**并行**：不同窗口独立；同窗口的 VLM/测量可并行，但合并前不互相覆盖。

### 2.9 S7 帧级验证（L3，按需）

**触发**：高价值窗口 + 明确子问题 + 证据缺口/冲突/高风险。

**允许的子问题**：

- 接触边界：最小间隙、接触帧、遮挡；
- 信号灯颜色/相位；
- 手部/安全带/打电话；
- OCR/标志/车牌（如产品允许；默认脱敏）；
- 区域边界/脚点；
- 光流/运动突变。

**不允许**：对整帧“描述一下”作为通用 fan-out；全片每帧一个 VLM。

**执行**：

- 确定性 CV/测量优先（颜色分类、光流、几何）；VLM 只对争议/模糊帧；
- 每帧 worker 有固定问题 + ROI + 输出 schema；
- 结果按帧/时刻/实体合并；冲突保留。

### 2.10 S8 证据合并与 Claim

**合并**：

1. 时间对齐：统一时基；帧时刻来自解码器。
2. 实体对齐：track_id/锚点；跨窗口同一实体合并，不重复计数。
3. 去重：时间重叠 + 实体重叠 + 证据相似；保留最强证据与来源。
4. 冲突：保留双方；标 `conflict`；不平均、不静默选一个。
5. 覆盖：并集 + 最弱等级；逐机位/逐段；负发现独立。
6. Claim：`observed/inferred/suspected/confirmed/refuted/unknown`；`confirmed` 需独立证据/测量；高风险进复核。

**证据门**：

- 终端 Claim 缺证据 → 不进入正文；
- `confirmed` 缺细看覆盖 → 降为 `suspected`；
- 否定结论缺负发现 → 输出 `unknown`；
- 测量 vs 模型冲突 → 并列展示，测量优先。

### 2.11 S9 报告与产物

**双语报告**：

1. 结论摘要（含状态/覆盖/版本）；
2. 证据时间线（时间码、原帧、HUD 帧、一句话、引用）；
3. 推理链（observed vs inferred）；
4. 测量表（实体 × 时刻 × 数值 × 方法）；
5. 冲突/反证/未知；
6. 覆盖声明（细看/仅索引/未看；逐机位）；
7. 局限/降级/成本；
8. 建议（处置/工程；不做责任认定）；
9. 附录（worker/模型/提示词版本、重放命令）。

**产物**：`report.json`（机读）、HTML/PDF（人读）、标注视频/截图/裁片、证据引用（可 seek）。

### 2.12 S10 落库、记忆写回、追问

- `SuperpodRun` + `AnalysisTask` + `WorkerResult` + `EvidenceGraph` + `CoverageLedger` + `CostLedger` 落库。
- 记忆写回：状态/来源/证据/版本；推断不升级为 observed；`supersedes` 链；负记忆独立。
- 索引更新：事件/报告/片段；内容寻址缓存。
- 追问：复用已确认证据；只扫新增区间；新 Claim 版本；成本目标 ≤ 首问 30–50%。

## 3. 视频端到端时序图

```mermaid
sequenceDiagram
  autonumber
  actor U as 用户
  participant API as 受理/控制面
  participant P as 规划器
  participant S as 调度器
  participant L0 as L0/感知 worker
  participant C as 协调器
  participant V as VLM worker
  participant F as 帧级验证器
  participant M as 合并/Claim
  participant R as 报告/落库

  U->>API: 问题 + 视频 + 预算/时限
  API->>API: 元数据/权限/配额校验
  API->>P: 问题契约 + 媒体
  P->>P: 选择 scan/focus + 粒度 + 估算
  P->>S: 任务图（片段/窗口/验证）
  S->>L0: 派发 L0/片段粗扫（并行）
  L0-->>S: 活动/轨迹/候选 + 覆盖
  S->>C: 候选/覆盖/成本
  C->>S: 选择 focus 窗口
  S->>V: 多帧 VLM（8-16 帧/窗）
  V-->>C: 结构化观察 + 证据
  C->>S: 需要帧级验证？
  S->>F: 专门子问题（接触/信号/OCR）
  F-->>C: 帧级证据 + 冲突
  C->>M: 合并/去重/覆盖/Claim
  M->>R: 报告 + 产物 + 成本
  R-->>U: 双语报告/时间线/引用
  R->>R: 落库/记忆/索引
```

## 4. 卫星/大图端到端流程

### 4.1 流程

```text
S0 受理：读尺寸/分辨率/CRS/仿射/bounds；校验租户/配额
  → S1 全局 overview（降采样/金字塔）
  → S2 tile 网格（512–1024px，约 20% overlap；记录原点/仿射/CRS）
  → S3 批量检测/分割（所有 tile，批处理）
  → S4 候选排序（分数/任务相关性/top-k）
  → S5 候选 tile VLM/分割（明确问题 + 输出 schema）
  → S6 坐标转换 + NMS/WBF/局部 NMS 合并
  → S7 变化/时序（多时相；可选）
  → S8 报告/目标列表/覆盖/失败 tile
```

### 4.2 关键约束

- **全局 pass 必做**：overview 保留全局上下文，抓大目标；不能只看 tile。
- **overlap 必做**：20% 左右；接缝目标不切断。
- **检测器先过滤**：所有 tile 批量检测；只对候选 tile 调 VLM；不做每 tile 一个 LLM。
- **坐标必须可回算**：tile 原点/仿射/CRS；输出父图/地理坐标；缺 CRS 只输出像素并声明。
- **覆盖逐 tile**：未处理/失败 tile 显式；不能写“全图没有目标”。
- **时序**：多时相影像对齐后再变化检测；TEOChat 类任务可复用。

### 4.3 失败模式

| 失败 | 处理 |
|---|---|
| CRS/仿射缺失 | 只输出像素坐标，声明不可比；不伪造地理坐标 |
| tile 接缝/切断 | overlap + 边界合并；必要时二次 ROI 推理 |
| 跨 tile 重复 | NMS/WBF/局部 NMS；按实体/几何去重 |
| 全局上下文丢失 | overview + 全局分支；大目标单独跑 |
| 视觉模型幻觉 | 检测/分割交叉验证；接地提示；拒答 |
| 超大图 OOM | COG/分块读取/金字塔；内存上限 |

## 5. 组件与接口

### 5.1 控制面

| 组件 | 职责 | 关键接口 |
|---|---|---|
| Intake | 校验、元数据、配额 | `POST /api/superpod/runs` |
| Planner | 问题契约、粒度、估算 | `Plan` JSON |
| Scheduler | 任务图、租约、派发、重试、hedge | `TaskQueue` |
| Quota/Admission | 租户/任务配额、优先级 | `QuotaDecision` |
| Model Router | 快/强/视觉/OCR/检测选择 | `RoutingDecision` |
| Cost/Budget | 预估、账本、熔断 | `CostLedger` |
| Event Bus | 运行/任务事件、SSE | `run.events` |

### 5.2 感知面

| Worker | 输入 | 输出 | 确定性 |
|---|---|---|---|
| `l0.activity` | 视频/帧 | 活动网格/峰 | 是 |
| `l0.frame_diff` | 帧 | 变化分/网格 | 是 |
| `perception.detect` | 帧/ROI | 检测框 | 是（权重固定） |
| `perception.track` | 检测序列 | 轨迹 | 是 |
| `measure.geometry` | 轨迹/标定 | 间隙/速度/TTC | 是 |
| `frame.sample` | 窗口 | 帧集/时间戳 | 是 |
| `frame.hud` | 帧/实体 | 标注帧 | 是 |
| `image.tile` | 大图 | tile/坐标 | 是 |
| `image.detect` | tile | 框/分数 | 是 |

### 5.3 Agent 面

| 组件 | 职责 | 输出 |
|---|---|---|
| Coordinator | 读候选/覆盖/成本，决定下一轮 | 任务/停止 |
| Segment Agent | 片段级观察/候选解释 | 结构化观察 |
| Frame Verifier | 专门子问题（接触/信号/OCR） | 帧级证据 |
| Merger | 去重/实体/时间/冲突/覆盖 | EvidenceGraph |
| Claim Gate | 证据/覆盖/高风险复核 | Claim 状态 |
| Reporter | 双语报告/JSON/产物 | Report |

### 5.4 证据面

- **Blackboard**：运行内共享的候选/证据/覆盖/成本；分区/版本化。
- **EvidenceGraph**：节点（帧/轨迹/测量/观察/Claim）与边（支持/反驳/同实体/同时间）。
- **CoverageLedger**：逐段/逐 tile/逐机位；细看/仅索引/未看；负发现。
- **CostLedger**：逐任务/worker/调用；金额状态（精确/估算/不可得）。
- **ConflictRecord**：冲突双方/证据/合并决定/复核。
- **RunRecord**：任务图/版本/事件/降级/回放。

## 6. 数据契约

### 6.1 `SuperpodRun`

```json
{
  "run_id": "spr_...",
  "tenant_id": "t_...",
  "user_id": "u_...",
  "question": "有没有人闯入铁路区域？",
  "media": [{"video_id": "v_...", "time_range": {"start_s": 0, "end_s": 3600}}],
  "mode": "scan",
  "pack_id": "zone_intrusion",
  "flow_id": "",
  "status": "running",
  "plan_version": "plan_...",
  "task_graph": {"nodes": [], "edges": []},
  "budget": {"max_cost_usd": 2.0, "max_calls": 200, "max_frames": 20000},
  "deadline_s": 600,
  "coverage": {"fine_s": 0, "index_only_s": 0, "unscanned_s": 0},
  "cost": {"amount": 0.0, "status": "exact"},
  "degradations": [],
  "versions": {"worker": "w@1", "model": "m@...", "prompt": "p@..."},
  "created_at": "2026-10-29T00:00:00Z",
  "updated_at": "2026-10-29T00:00:00Z"
}
```

### 6.2 `AnalysisTask`

```json
{
  "task_id": "tsk_...",
  "run_id": "spr_...",
  "parent_id": "tsk_...",
  "kind": "focus",
  "scope": {"start_s": 220.0, "end_s": 223.0, "roi": null},
  "input_refs": ["cand_..."],
  "output_schema": "focus_observation@1",
  "deadline_s": 580,
  "budget": {"max_calls": 2, "max_frames": 24},
  "priority": 50,
  "status": "queued",
  "attempt": 0,
  "worker_id": ""
}
```

### 6.3 `WorkerResult`

```json
{
  "result_id": "wr_...",
  "task_id": "tsk_...",
  "worker_id": "vlm.focus@1",
  "status": "succeeded",
  "evidence": [
    {"kind": "frame", "t_s": 221.4, "frame_ref": "f_...", "method": "vlm"},
    {"kind": "measurement", "name": "gap_min_m", "value": 0.08, "method": "geometry"}
  ],
  "artifacts": ["hud_...jpg"],
  "cost": {"calls": 1, "frames": 12, "input_tokens": 3200, "output_tokens": 400, "amount": 0.02},
  "latency_ms": 4200,
  "error_code": ""
}
```

### 6.4 `Claim`

```json
{
  "claim_id": "clm_...",
  "run_id": "spr_...",
  "text": {"zh": "221.4s 附近发生接触", "en": "Contact occurred around 221.4s"},
  "status": "suspected",
  "evidence_refs": ["ev_...", "ev_..."],
  "coverage_ref": "cov_...",
  "conflicts": ["cf_..."],
  "review_state": "pending"
}
```

### 6.5 `CoverageLedger`

```json
{
  "run_id": "spr_...",
  "segments": [
    {"start_s": 0, "end_s": 30, "level": "fine", "frames": 120, "dedup_frames": 80, "max_gap_s": 1.2},
    {"start_s": 30, "end_s": 90, "level": "index_only", "frames": 60},
    {"start_s": 90, "end_s": 3600, "level": "unscanned"}
  ],
  "negative_findings": [
    {"scope": {"start_s": 0, "end_s": 30}, "method": "l0+scan", "result": "no_person_in_zone"}
  ],
  "by_camera": {}
}
```

## 7. 状态机

### 7.1 Run

```text
accepted → planning → queued → running → merging → verifying → completed
                                      ↘ degraded
                                      ↘ failed
                                      ↘ cancelled
planning/running → awaiting_confirmation（预算/高风险）
```

| 状态 | 含义 | 出口 |
|---|---|---|
| `accepted` | 已受理，未规划 | `planning` / `failed` |
| `planning` | 问题契约/任务图/估算 | `queued` / `awaiting_confirmation` / `failed` |
| `queued` | 等待调度 | `running` / `cancelled` |
| `running` | 有任务在跑 | `merging` / `degraded` / `failed` / `cancelled` |
| `merging` | 合并/Claim | `verifying` / `completed` / `degraded` |
| `verifying` | 高风险复核/证据门 | `completed` / `degraded` |
| `completed` | 产出完整 | — |
| `degraded` | 有降级/缺口但可用 | — |
| `failed` | 不可用/不可恢复 | — |
| `cancelled` | 用户取消 | — |

### 7.2 Task

```text
pending → ready → queued → running → succeeded
                              ↘ degraded
                              ↘ failed
                              ↘ cancelled
pending/ready → skipped（依赖失败/条件不满足）
```

- `lease` 过期 → 重排；超过最大尝试 → `failed`。
- 幂等键：`run_id + task_id + input_hash + worker_version`。
- 取消：`cancel_requested` → 不再派发；在途完成记录。

### 7.3 Worker

```text
idle → leased → running → done
                  ↘ failed
lease 过期 → idle（重排）
health=degraded/unavailable → 不派发
```

## 8. 调度、并发与容量

### 8.1 基本关系

```text
并发需求 ≈ 目标吞吐 × 单任务平均延迟        （Little's law）
墙钟 ≈ 串行段 + 关键路径并行段 + 合并 + 排队
最大加速比 ≤ 1 / 串行占比                  （Amdahl）
```

- 若合并/协调占 20%，无论多少 worker，最大加速 5×。
- 若模型服务只有 4 个并发槽，开 32 个 agent 只会增加排队。
- 先测服务吞吐（tokens/s、请求/s、p95），再定 worker 数。

### 8.2 批处理

- 兼容键：`model + prompt_version + image_size + output_schema`。
- 自托管：continuous batching/chunked prefill；外部 API：按其并发上限做池化。
- 批处理提升吞吐，不降低单请求 token 成本；它减少服务开销与排队。
- 缓存：确定性 worker 内容寻址；LLM 只在显式 `allow_cache` 下缓存，并记录版本/种子。

### 8.3 慢任务/尾延迟

- 监控 p95；超过阈值发 hedged request；仍慢则克隆任务。
- 重复结果按 `task_id + result_hash` 去重；不重复计入证据。
- deadline 调度：优先关键路径任务；非关键任务可延后/跳过。
- 限流：令牌桶/队列；展示预计等待；不静默失败。

### 8.4 配额与优先级

- 租户级：并发、金额、帧、GPU 时间。
- 任务级：交互式 > 巡检 > 批量回填。
- 预留容量：高风险/值班任务。
- 超限：排队/降档/拒绝并说明；不跨租户借算力。

## 9. 粒度策略

### 9.1 漏斗

| 层 | 范围 | 方法 | 触发 | 默认 |
|---|---|---|---|---|
| L0 | 全片 | 活动/帧差/光流/场景 | 总是 | 开 |
| L1 | 10–30s | 1–2fps 检测/跟踪/轻量观察 | 长视频 | 开 |
| L2 | 3–5s | 4–8fps 抽帧 + 8–16 帧 VLM | 有候选/用户指定 | 开 |
| L3 | 1–3s | 帧级验证/测量/OCR | 明确子问题/冲突/高风险 | 按需 |
| L4 | 跨窗/跨机位 | 协调器/证据图 | 需要因果/多路 | 按需 |

### 9.2 帧级 fan-out 准入

必须同时满足：

1. 有明确子问题（不是“描述这一帧”）；
2. 有 ROI/关注区域；
3. 有合并规则（按帧/时刻/实体）；
4. 有预算（帧数/调用/金额）；
5. 有预期收益（解决冲突/提高时刻精度/读文字）。

否则不允许 fan-out；默认走多帧批调用。

### 9.3 片段/窗口参数

- 片段：10–30s；重叠 ±1s。
- 候选窗：锚点 ±1–2s；默认 3–5s。
- 抽帧：4–8fps；8–16 帧/次；锚点必含。
- 时间 NMS：避免相邻窗口重复观察；重看需说明理由。
- 卫星：512–1024px tile；20% overlap；全局 overview。

## 10. 证据合并与质量门

### 10.1 合并规则

**横向**：同一时刻的多机位/多 tile/多 ROI 对齐（空间关系、跨 tile 目标、跨机位线索）。
**纵向**：同一实体/事件的时间链（前后帧、前后窗口、前后事件）。两者都在证据图上表达，
不靠自由文本拼接。

| 情况 | 处理 |
|---|---|
| 同一实体多窗口 | 按 track_id/锚点合并；轨迹拼接；不重复计数 |
| 同一事件多来源 | 保留最强证据；其他作为佐证；不平均 |
| 时间重叠 | 合并区间；保留来源；覆盖取并集/最弱 |
| 冲突（有/无接触） | 保留双方；标 `conflict`；测量优先；必要时复核 |
| 模型文本复制到多帧 | 识别为同一证据组；不伪装独立 |
| 跨 tile 重复目标 | NMS/WBF/几何去重；保留来源 tile |

### 10.2 质量门

- 终端 Claim 无证据 → 拒绝进正文；
- `confirmed` 无细看覆盖/独立证据 → 降级；
- 否定无负发现 → `unknown`；
- 高风险 → 复核队列；
- 引用不可解析 → 报告降级/修复；
- 冲突未处理 → 不得给单一结论。

### 10.3 覆盖

- 逐段/逐 tile/逐机位；
- 时间并集、等级最弱；
- 负发现独立记录；
- 报告必须显示“细看/仅索引/未看”；
- 不能用总百分比掩盖未看机位。

## 11. 失败、降级、取消、恢复

### 11.1 失败分类

| 代码 | 含义 | 处理 |
|---|---|---|
| `media_missing` | 媒体不存在/越权 | 失败（同形 404） |
| `media_unreadable` | 解码失败 | 失败/请求转码 |
| `metadata_invalid` | 元数据异常 | 失败/人工 |
| `worker_unavailable` | worker/模型不可用 | 降级/换 worker |
| `model_rate_limited` | 限流 | 退避/排队/降档 |
| `timeout` | 超时 | 重试/hedge/缺口 |
| `parse_error` | 输出不可解析 | 重试/降级/缺口 |
| `budget_exceeded` | 预算/配额 | 停止/降档 |
| `cancelled` | 用户取消 | 停止/部分结果 |
| `tile_corrupt` | tile 损坏 | 跳过/缺口 |
| `crs_missing` | 缺 CRS | 像素坐标/声明 |
| `coverage_gap` | 未覆盖 | 声明/不否定 |

### 11.2 降级链

```text
降 fps → 加大窗长/减少窗口 → 跳过可选复核 → 只做确定性感知 → 部分结果 + 缺口声明
```

每次降级写 `degradations`（代码/步骤/原因/影响），报告“已知局限”。

### 11.3 取消与恢复

- 取消：`cancel_requested`；停止派发；在途调用记录；不显示成功。
- 恢复：任务租约/检查点；从 ready/failed 重排；幂等键防重复。
- 重放：确定性 worker 用缓存/相同输入；模型 worker 记录版本/参数，标注非确定性。

## 12. 可观测性与成本

### 12.1 指标

| 类别 | 指标 |
|---|---|
| 队列 | ready/running/queued、等待时间、租户配额 |
| 吞吐 | tasks/s、frames/s、tokens/s、batch size |
| 延迟 | p50/p95/p99、首证据时间、最终结论时间 |
| 质量 | 候选召回、引用可解析、覆盖诚实、重复/冲突率 |
| 成本 | 每任务/租户金额、token、帧、缓存命中 |
| 可靠性 | 失败率、重试率、hedge 率、straggler 比例 |
| 资源 | CPU/GPU 利用率、显存、队列深度 |

### 12.2 追踪

- `run_id → task_id → worker_id → model_call_id` 全链路。
- 事件持久化、可补发；SSE/轮询。
- 运行详情页：任务图、worker 状态、成本、覆盖、冲突、降级。

### 12.3 成本

- 预检估算 vs 实际；偏差 >20% 告警。
- 未知金额为空，不写 0。
- 租户/任务硬上限；超限停止/降档。
- 报告附成本；评测报告成本/质量/时延三元组。

## 13. 部署形态

### 13.1 MVP（单机）

- API + 控制面 + 调度器同进程；
- 4–8 个 CPU worker（L0/检测/跟踪/测量）；
- 2–4 个 VLM 并发（外部 API）；
- SQLite/Postgres + 本地对象存储；
- 复用 003 任务租约/重试；
- 目标：验证片段并行 + 证据合并，不追求集群。

### 13.2 规模化

- 独立 scheduler/worker pool；
- CPU 池 + GPU 池（vLLM/continuous batching）；
- Postgres + 对象存储 + 队列；
- 多租户配额/优先级/预留；
- 边缘：L0/片段扫描在边缘，VLM 集中；元数据/证据同步。

### 13.3 容量规划

- 先测：单 worker 片段/秒、单 VLM 请求 p95、服务并发上限、合并成本。
- 再算：目标视频时长/时限 → 片段数 → 并发 → worker 数 → GPU/模型配额。
- 保留 20–30% 余量给尾延迟/重试。
- 不按“agent 数量”做容量，按“任务吞吐/模型并发”做容量。

## 14. API（设计层）

| 方法 | 路径 | 语义 |
|---|---|---|
| POST | `/api/superpod/runs` | 创建运行（问题、媒体、预算、时限） |
| GET | `/api/superpod/runs/{run_id}` | 运行状态/覆盖/成本 |
| GET | `/api/superpod/runs/{run_id}/events` | SSE/事件流 |
| GET | `/api/superpod/runs/{run_id}/tasks` | 任务图/状态 |
| GET | `/api/superpod/runs/{run_id}/trace` | 逐任务/worker/模型调用 |
| POST | `/api/superpod/runs/{run_id}/cancel` | 取消 |
| GET | `/api/superpod/workers` | worker 注册/健康 |
| POST | `/api/superpod/baselines` | 同预算基线对比 |

约束：租户隔离、幂等键、审计、成本确认、版本 pin。

## 15. 评测与验收

### 15.1 数据集

- 1 小时 25fps 视频（粗扫）；
- 3–5s 高价值窗口（接触/信号/区域）；
- 8K 卫星/航拍图（tile）；
- 慢 worker/限流/超时故障注入；
- 跨租户/越权安全用例。

### 15.2 基线

- 单 agent 1fps/12 帧；
- 串行片段扫描；
- 并行片段（无协调器）；
- 帧级验证（仅候选窗 vs 全片）。

### 15.3 指标

- 候选 Recall@k、时序误差、答案可接受率、引用可解析率；
- 覆盖诚实率、重复/冲突率、`confirmed` 误报；
- p50/p95、首证据时间、最终结论时间；
- 成本/分钟、token/帧、worker 利用率、straggler 比例；
- 卫星 tile 召回、跨 tile 重复、坐标误差、全局上下文。

### 15.4 消融

- 粒度：片段/3s/1s/帧；
- worker 数：1/4/8/16/32；
- 批处理：开/关；
- 协调器：开/关；
- overlap：0/10/20/30%；
- 全局 pass：开/关。

## 16. 路线图

| 阶段 | 交付 | 退出标准 |
|---|---|---|
| **SP0 基线 + 模拟器** | 单 agent 基线、片段并行模拟器、评测 harness、故障注入 | 同预算测出加速/质量/成本；明确瓶颈 |
| **SP1 片段并行粗扫** | 任务图、4–8 worker、L0 门控、证据合并、覆盖/成本 | 1h 视频粗扫 p95 达标；召回不低于基线；成本 ≤1.2× |
| **SP2 候选窗 + 帧级验证** | 3–5s focus、8–16 帧 VLM、帧级专门子问题、协调器 | 时序/证据达标；帧级仅候选窗；消融证明收益 |
| **SP3 卫星/大图** | overview + tile + 批检测 + top-k VLM + 地理合并 | 8K 召回/重复/坐标达标；无覆盖不否定 |
| **SP4 服务化/调度** | worker 池、批处理、hedge、配额、可观测 | 16–32 worker 尾延迟可控；故障可见 |

## 17. 风险与开放问题

| 风险 | 缓解 |
|---|---|
| 成本爆炸 | 默认片段粒度；L0 门控；帧级准入门槛；预算/配额 |
| 服务限流 | 先测吞吐；批处理/副本；准入；hedge |
| 相关错误 | 测量/独立证据/不同模型；不把一致性当正确 |
| 合并错误 | 证据图、去重、冲突保留、复核 |
| 上下文丢失 | overlap、时间码、事件链、协调器 |
| 复现困难 | 版本/种子/缓存/回放 |
| 隐私 | 租户隔离、脱敏、红线 |
| 供应商锁定 | 模型网关抽象；自托管 vLLM 选项 |
| 命名夸大 | 对外口径：受吞吐/配额约束的并行分析织体 |

**待决策**：

1. 默认片段长度（10/20/30s）——需 SP0 实测。
2. 帧级 fan-out 是否对租户开放——建议默认关闭，需专门能力+预算+消融。
3. worker 上限/租户配额——按模型服务并发实测后定。
4. 自托管 vs 外部 API——影响批处理收益与成本。
5. 卫星 CRS/切片标准——按数据源定；缺 CRS 只输出像素。
6. 任务图存储——复用 003 队列 + 新增子任务表，还是独立调度库。
7. 评测集与故障注入——没有真实数据不宣称性能。

## 18. 与既有规格的关系

| 规格/模块 | 关系 |
|---|---|
| 011 | 统一入口、任务队列、能力注册表、模型网关；Superpod 是执行面，不是新入口 |
| 012 | 证据/覆盖/停止条件；Superpod 复用并加速，不改变观察/定性边界 |
| 015 | `superpod.scan`/`superpod.focus` 节点；由技能包流程编排 |
| 013/014/008 | 首批确定性 worker/不透明技能；可跨视频批量调度 |
| 006 | 评测/基线/回归门禁；无同预算基线不宣称加速 |
| 003 | worker 进程、任务租约/重试、存储、子进程隔离 |
| 005 | 运行图/worker 状态/成本/覆盖展示 |

---

**一句话**：端到端不是“把视频切成很多块让很多 agent 看”，而是**受理 → 规划 → 任务图 → 调度 →
粗扫 → 协调 → 细看 → 帧级验证 → 证据合并 → 报告 → 记忆**的一条有预算、有覆盖、可回放的漏斗；
并行只发生在该并行的层，帧级只在有专门子问题时才下钻。
