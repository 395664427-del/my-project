# 设计分析：30 分钟 × N 路视频的「细看」——算法、并行结构与多上下文

**日期**: 2026-11-24
**性质**: 设计分析（非已实现声明）。本文给出方案与取舍，落地需另立 feature（建议 058）走 speckit。
**触发诉求**: 「多路目前能看了，但只能粗看，30 分钟没办法细看。有什么算法/方案？多上下文、主 agent + 多 subagent 并行分析，或别的结构？」
**上游契约**: [Constitution v1.6.0](../../.specify/memory/constitution.md)、[047 长视频五级上下文](../../specs/047-long-video-tiered-context/spec.md)、[054 精准/提速/可扩展](../../specs/054-investigation-precision-speed-scale/spec.md)、[055 区域多源勘查](../../specs/055-region-multisource-investigation/spec.md)、[016 superpod](../../specs/016-video-agent-superpod/spec.md)

---

## 0. 一句话结论

「只能粗看」**不是 bug，是当前结构的物理上限**：单视频走一条串行 ReAct 环，远端视觉推理每次 10–35s，30 分钟细看需要数百个窗口，远超预算（long_30m max 档 280 调用 / 1680s 墙钟）。054 已把这条环做到「快、省、诚实」，但**没有提高细看覆盖率**——它自己的 30 分钟实测仍是 **192s 细看 / 1607.9s 粗采样 = 10.7%**，并如实标 `sufficient=False`。

要真正「细看 30 分钟 × N 路」，需要三件事叠加，且**全部已有合规积木、不需重建**：

1. **算法层**：把稀缺的视觉预算花在「对的 moments」上（免费信号雷达 → 判别式测量 → 有界语义复核 → 检索召回）。已大部分存在。
2. **结构层**：把「单视频串行环」升级为「主 agent 分解 → 多 subagent 并行细看分片 → 独立复核 → 融合」的 map-reduce。**关键缺口**：`allow_subagent_sharding` 标志已投影但从未被消费（单视频分片并行未接线）。
3. **上下文层**：建 047 五级分层上下文（L1 固化台账权威 / L2 宏观骨架常驻 / L4 瞬态视觉窗逐出），让主 agent 在紧凑骨架上推理、按需下钻，多轮追问不重解码。**047 尚未实施（39 任务全未勾选）**。

---

## 1. 现状诚实定位（已验证，非夸大）

### 1.1 已经能做的

| 能力 | 落点 | 状态 |
|---|---|---|
| N 路视频并行子勘查 | [`investigation.py:_run_children_bounded`](../../src/panoptes/agent/investigation.py#L389)：`asyncio.Semaphore(max_parallel_children)` + `gather` + `to_thread` 桥接；medium=1/high=2/max=4 | **已实现**（055）|
| 分片并发粗扫地图工具 | [`agent_runtime.py:scan_video_segments`](../../src/panoptes/agent/agent_runtime.py#L2852)：复用 `superpod.plan.segment_ranges` + `temporal_segments`，4 worker 并发，041/BudgetLedger 记账 | **已实现**（054 US5）|
| 并行视觉/感知线程池 | [`superpod/pools.py:ResourcePools`](../../src/panoptes/agent/superpod/pools.py#L161)：`vision_workers=4` / `perception_workers=min(8,cpu)` 独立 ThreadPool + 限流 + 熔断 | **已实现**（016，独立 `/api/superpod` 路径）|
| 合规 fan-out 原语 | [`session/compound.py`](../../src/panoptes/agent/session/compound.py#L1)：compound skill = 已编目工具的确定性适配器；每个 child 由**同一个** `ToolInvocationWrapper` 规划执行，041 `parent_invocation_id` 嵌套；child 自写观察/覆盖/成本，parent 只持引用与回执（不双合并/双计） | **已实现**（043 T022），`compound.superpod` 已声明 |
| 分层努力投影 | [`effort.py:EffortProfile`](../../src/panoptes/agent/effort.py#L126)：L0 候选峰 / L1 接触表 / L2 精看窗参数、`context_token_budget`、`keep_recent_tool_messages`、`max_parallel_windows=6`、`allow_subagent_sharding`、`max_parallel_children`、LPT makespan 投影 | **已实现**（049/054）|
| 精准/提速/诚实底座 | 054：零空转收尾、无失忆工作记忆、WorkingSet 瘦身（-98.5%）、高清小目标（≤12 帧分片并发 ≤7MB）、KV Cache 静态前缀、工具裁剪 ≤16、并发四层裁判（top-4 绑定）、分时段 L0 局部阈值、顺序解码 | **已实现并真实网关验证** |
| 跨机位融合 | 055：三元组门（帧+测量+原话）、confirmed 门、墙钟对齐、跨机位 ReID `candidate_only`、区域案卷 | **已实现** |

### 1.2 精确瓶颈（用 054 自己的实测说话）

[`054/validation.md §3`](../../specs/054-investigation-precision-speed-scale/validation.md) `subway_30m`（1799.94s）修复后：

- 墙钟 **812.4s → 103.21s（-87.3%，7.87×）**；主循环输入 **1.49M → 167K（-88.7%）**；WorkingSet **121.92MB → 1.80MB（-98.5%）**。
- **但覆盖**：`192.0s inspected`（Q2–Q4 的 6 个高活动窗）+ `1607.9s sampled`（四个 quarter 粗扫），519 帧，**`sufficient=False`**，coverage footer 如实列出未细看区间。

> 即：054 解决了「慢、贵、失忆、空转、假满足」，**没有解决「细看覆盖率」**。30 分钟里只有 ~10.7% 被真正精看，其余是粗采样。这正是用户说的「只能粗看」。

### 1.3 为什么细看覆盖率上不去（四条根因，证据级）

1. **单视频串行 ReAct 环**：模型每轮约发 1–2 个窗口调用，每次视觉调用墙钟 10–35.5s（远端推理主导；本地解码 20–34 帧仅 0.25–0.63s，见 050 审计）。30 分钟按 5s 精看窗需 ~360 窗 ≫ max 档 280 调用。**串行 + 有界预算 ⇒ 只能精看一小段**。
2. **单视频分片并行未接线**：[`effort.py:334`](../../src/panoptes/agent/effort.py#L334) 对 high/max 的 long/long_30m 投影 `allow_subagent_sharding=True`，但**全仓无任何代码消费该标志**（grep 仅见 effort.py 赋值）。唯一的并行是「跨视频」（055）与「粗扫工具内部」（scan_video_segments）；**精看窗在子勘查内仍是串行**。
3. **047 固化台账/分层上下文未建**：每次追问重解码重扫；没有持久 L1 轨迹台账 + L2 宏观骨架供紧凑推理与按需下钻。054 用 KV Cache + 去重缓解了上下文 O(N²) 膨胀，但「所有观察挤在一个上下文」的根本限制仍在，多轮深追问受限。
4. **候选选择是闸门**：精看只命中 L0 top-K 峰。054 分时段局部阈值已修「中后段稀疏小目标被前段噪声挤出」，但**仍只有 K 个窗获得精看**——覆盖率天然受 K 限制。

---

## 2. 算法层：注意力预算分配（把稀缺视觉花在对的地方）

「细看 30 分钟」**不等于「对每一帧调 VLM」**（那在物理上不可行：1800s × 1fps = 1800 帧 × N 路 × 10–35s）。正确的算法目标是**分层注意力**：用零成本信号覆盖 100%，把稀缺的语义预算集中到「值得细看」的 moments，并可被检索召回。

```
L0 免费信号雷达（零 token，100% 时长）
   帧差/变化面积占比曲线、光流-lite、检测占用曲线、（可选）音频能量
   └─ 分时段局部 MAD/中位数阈值 + 每桶保底配额（054 已实现，破全局 Top-8）
        │  产出：候选突发窗清单（按时间排序，前/中/后全覆盖）
        ▼
L1 判别式测量（零 token，YOLOX 检测/跟踪/间隙测量）
   整帧 person 占用曲线、轨迹缝合（stitch）、count_instances、measure_gap
   └─ 定量权威：计数/时长/间隙由确定性台账冻结，VLM 不得改写（宪法 III）
        │  产出：实例台账 + 测量证据（三元组的「测量」腿）
        ▼
L2 有界语义复核（稀缺 VLM，只送 top-K 候选窗）
   每窗 3–16 帧问闭集问题；高清小目标 ≤12 帧分片并发（054）
   └─ 产出：模型原话（三元组的「原话」腿）+ 截图指针（「帧」腿）
        ▼
L3 检索召回下钻（omni_v1 向量，跨 30min × N 路）
   「找出所有符合 X 的 moments」→ 命中片段再精看，补 L0 漏检
        │  复用 004 retrieval：embeddinggemma-2 文/图/帧同空间 + RRF
        ▼
融合 + 独立复核（055 三元组门 + 054 并发四层裁判）
```

**已验证的算法范式**（直接复用，不要新造）：
- `station_congestion`（22 段 LTA 实测）：免费信号（**变化面积占比**，非平均灰度差）→ 整帧 YOLOX 占用（**切片检测在 SD 站台机位虚增人数**，故 `tile_grid=1`）→ top-K 最挤窗 3 帧语义复核；分级**相对本机位自身分布**（p40/p85/p97），跨机位绝对阈值无效。
- `eyes` 工具环（021/022）：`motion_map`（零 token 找峰）→ `zoom`/`dense_frames`（峰值 ±2s 精看）。
- 027 只读测量工具：`detect_window` / `measure_gap_window`（零 token）/ `read_frame_text`（OCR）。

**算法层结论**：这一层**大部分已存在且验证过**。提升细看覆盖率的算法杠杆是 ① 分时段保底配额（已有）② 检索召回补漏（004 已有，需接勘查下钻）③ **把更多候选窗真正送进 VLM**——这最后一步靠的是**结构层并行**，不是新算法。

---

## 3. 结构层：三种并行轴 + 主 agent / 多 subagent（用户核心诉求）

### 3.1 三种正交并行轴

| 轴 | 含义 | 现状 | 积木 |
|---|---|---|---|
| **A 跨机位** | N 路视频 → N 个并行子勘查 | **已实现**（055，max 4）| `investigation._run_children_bounded` |
| **B 单视频分片** | 30min → M 个时间分片 → M 个并行 sub-worker 各细看一片 | **未接线**（标志已投影）| `allow_subagent_sharding` + `superpod.pools` + `segment_ranges` + compound |
| **C 单轮窗口批** | 一个工具调用内 fan-out 多个精看窗并发 VLM | **部分**（054 高清 ≤12 帧分片并发；superpod vision_workers=4）| `superpod.pools` / compound |

> 用户要的「主 agent + 多 subagent 并行」= **轴 A × 轴 B 的嵌套 map-reduce**，轴 C 是 sub-worker 内部的吞吐优化。

### 3.2 推荐结构：分层 Planner–Executor–Verifier–Reducer

```
                          ┌─────────────────────────────────────────┐
                          │  主 Agent（Planner + Reducer，唯一会话）   │
                          │  · 分解问题 → 子问题 × 机位 × 分片          │
                          │  · 分配预算/并发上限（effort 投影）         │
                          │  · 在 L2 宏观骨架上推理，按需下钻 L4        │
                          │  · 融合/去重/跨机位佐证 → 区域案卷          │
                          └───────────────┬─────────────────────────┘
                                          │ compound fan-out（同一 ToolInvocationWrapper）
                                          │ 041 parent_invocation_id 嵌套 · 单一 BudgetLedger
              ┌───────────────────────────┼───────────────────────────┐
              ▼                           ▼                           ▼
     ┌─────────────────┐        ┌─────────────────┐         ┌─────────────────┐
     │ 机位 1 子勘查     │        │ 机位 2 子勘查     │  ...    │ 机位 N 子勘查     │   ← 轴 A（055 已有）
     │ (同一会话内核)    │        │                 │         │                 │
     └────────┬────────┘        └────────┬────────┘         └────────┬────────┘
              │ 轴 B：单视频分片 fan-out（待接线）
     ┌────────┼────────┐
     ▼        ▼        ▼
  ┌──────┐┌──────┐┌──────┐
  │分片 1 ││分片 2 ││分片 M │  每个 sub-worker：有界上下文 + 有界预算
  │0–5min││5–10m ││...   │  跑同一会话环：L0 雷达 → L1 测量 → L2 精看 top-K
  └──┬───┘└──┬───┘└──┬───┘  产出：结构化观察 + claim（三元组证据）+ 覆盖声明
     │       │       │
     └───────┴───────┘
              ▼
     ┌─────────────────┐
     │ 独立 Verifier     │  并发四层复核（054 已有，ThreadPool min(4,N)）
     │ (诚实门不放宽)    │  top-4 命题绑定 + 帧配额；诚实模糊句不罚重入
     └────────┬────────┘
              ▼
     ┌─────────────────┐
     │ Reducer / 融合    │  覆盖并集 + 跨分片轨迹缝合 + 跨机位墙钟对齐
     │ (055 fusion)     │  ReID candidate_only + 佐证 → confirmed 门
     └─────────────────┘
```

### 3.3 合规性：为什么这不是「第二执行循环」（宪法 X / XII）

这是本设计**最重要的约束**，也是 repo 已经给出答案的地方：

- **宪法 X（唯一执行循环）**：禁止新增 `handle_turn` 分支或第二引擎。[`compound.py`  docstring](../../src/panoptes/agent/session/compound.py#L1) 明确：compound skill 是「已编目工具的确定性适配器，**不选 agent、不建 planner、不起 run、不持事件/成本库**；每个 child 由**同一个** `ToolInvocationWrapper` 规划执行」。055 的 `_run_children_bounded` 同样声明「子执行器仍是注入的同一循环，**不新建第二执行引擎**；并发是投影维度，不是第二执行循环」。
  → **sub-agent 并行 = compound fan-out 工具 / 信号量下有界 gather，挂在唯一会话环下**，dispatch 指纹 `dbc4c5f9` 零漂移。
- **宪法 XII（单一 041 append-only trace）**：所有 worker 的观察/覆盖/成本由**自己的 invocation 写一次**，041 `parent_invocation_id` 表达嵌套；parent 只持引用与回执，**绝不双合并证据/双计 token**。单一 `BudgetLedger`。
- **宪法 I / VI（三元组 + 独立 GT）**：并行**不放宽** confirmed 门（帧+测量+原话；confirmed 需测量或 ≥2 独立证据 + 对齐非 unknown）。无独立人工 GT 前不宣称准确率。
- **宪法 V（诚实降级）**：覆盖 footer 必须如实区分「细看 inspected / 粗采样 sampled / 未查看」；分片失败/超时该片诚实降级，不伪造「未检出」。
- **宪法 III（判别式测量 vs 语义）**：免费信号 + YOLOX 做测量（零 token），VLM 做语义（稀缺）。
- **054 红线（token 无硬上限）**：提速只能靠去空转/去冗余/保 KV Cache/并发，**严禁 token 截断中止高精度推理**。并行增加的是并发与墙钟效率，不是 token 上限。

> 结论：用户要的「主 agent + 多 subagent」**完全可以在现有合规框架内实现**——它就是 `compound.superpod` 原语 + 055 信号量 gather 的组合，不需要、也不允许造第二套引擎。

---

## 4. 多上下文：047 五级分层（持久底座，尚未建）

单靠并行还不够：30min × N 路 × 多轮追问，若所有观察挤在一个上下文，仍会 O(N²) 膨胀。047 设计的五级分层是**让「细看」可持续多轮**的底座：

| 层 | 内容 | 存放 | 上下文角色 |
|---|---|---|---|
| **L0 物理时基锚点** | 三源校准 TimeBase（PTS 表+流时长+解码帧数）| 外部冻结 | 所有时间换算唯一权威 |
| **L1 分片固化台账** | 匿名轨迹、缝合候选、截尾标注、裁片向量、确定性事件事实 | **外部存储**（300s 分片+重叠）| **计数/时长唯一修改权**；VLM 不得改写 |
| **L2 宏观骨架** | 按波次/5min 桶压缩的结构索引行（边界+量化快照+质量旗标+下钻指针）| 常驻上下文 | **30min 全片骨架 ≤3000 tokens**（次线性）|
| **L3 会话案卷工作记忆** | 当前未决问题 DossierView | 会话 | 主 agent 推理工作集 |
| **L4 瞬态视觉窗** | 单次有界关键帧/ROI 裁片 | 瞬态 | **写入观察+指针后立即从历史逐出**，只留引用 |

**关键机制**（047 FR-009~013）：
- **定量权威分离**：L1 台账拥有计数/时长唯一计算权；L2/L3 文本摘要不得覆盖底层统计数（杜绝「压缩后数字乱编」）。
- **L4 逐出**：原图写入证据图+生成指针后，下一轮组装历史时逐出该批图片，只留脱敏观察结构+可访问指针 ⇒ 多轮历史载荷不随观察帧数线性增长。
- **冷建档固化复用**：七项生成指纹 + 来源哈希；追问只增量补算缺失能力/区间，**零重解码**（规则级纠错直接在 L1 轨迹上重跑状态机，秒级）。
- **多源隔离 + 父协调**（FR-013，**正是用户要的多上下文**）：每路源各自隔离维护 L0–L4 上下文与预算配额；**父协调视图只汇总各路 L2 宏观指标 + 跨视角候选线索**。这就是「主 agent 持紧凑全局视图、sub-agent 持各自隔离上下文」的持久化形态。

> 047 与 054 正交：054 修单环精准/速度（已建），047 建分层上下文/冷建档（未建）。**两者叠加才能支撑 30min × N 路的多轮细看**。

---

## 5. 并行能 / 不能解决什么（诚实取舍）

**能**：
- 降墙钟：fan-out 窗口/分片/机位，把串行 360 窗压到并发批次。
- 提细看覆盖率：同一墙钟预算内，并行让更多候选窗真正进 VLM（10.7% → 目标显著提升）。
- 支撑多轮深追问：047 分层上下文 + 冷建档复用。

**不能 / 代价**：
- **不减总推理工作量/token 成本**：并行是用「并发 + 成本」换「墙钟」。N 路 × M 分片 × K 窗 × VLM 的总 token 可能很大；054 禁 token 硬上限，但预算仍是调用数/墙钟 ⇒ 需**成本预览 + 有界并发**。
- **远端单次延迟是地板**：每调用 10–35s 远端推理无法靠本地并行消除；网关限流（superpod 已有 rate limiter + 熔断）。
- **KV Cache 是分 worker 的**：分片后跨片前缀缓存失效，但每个 worker 自身前缀仍稳定（054 静态前缀红利保留在 worker 内）。
- **跨分片/跨机位同一性**：分片边界轨迹须缝合（`continuity_uncertain` 不强拼）；跨机位 ReID 只给 `candidate_only`，不硬认同一人（宪法 V）。
- **准确率不因此自动提升**：无独立 GT 前，并行/分层只是执行与覆盖改善，**不构成召回/准确率结论**（宪法 VI）。

---

## 6. 推荐分阶段路线（复用既有，不重建）

| 阶段 | 内容 | 复用积木 | 杠杆 |
|---|---|---|---|
| **P0 已完成** | 054 精准/提速/诚实覆盖 + 055 跨机位并行 + scan_video_segments 粗扫地图 | — | 底座 |
| **P1 最高杠杆·缺失** | **接线单视频分片并行**：消费 `allow_subagent_sharding`，把 30min → M 分片做成 compound fan-out 工具，挂在唯一会话环下；每分片有界 sub-worker 细看 → 覆盖并集 + 观察合并 → 主 agent 综合 | `compound.superpod` + `superpod.pools(vision_workers)` + `segment_ranges` + 055 信号量 gather | **直接把细看覆盖率从 ~10% 拉高**，宪法 X 合规 |
| **P2 持久底座** | **建 047 五级上下文 + 冷建档**：L1 固化台账 + L2 骨架 ≤3000tok + L4 逐出 + 多源隔离/父汇总 + 七指纹复用 | 047 spec（39 任务）+ 004 向量 + temporal_segments | 多轮深追问不重解码、上下文有界 |
| **P3 开放问题增强** | 主 agent planner 分解 + 独立 verifier + 融合硬化；检索召回下钻（omni_v1「找出所有 X」）补 L0 漏检 | 055 fusion + 054 并发裁判 + 004 retrieval | 开放多机位问题 |
| **P4 诚实评测** | 独立 GT 标注 + 真实网关消融（串行 vs 分片 vs 分层），测细看覆盖率/墙钟/成本/准确率 | 042 锚点 + 044 benchmark | 无 GT 不宣称准确率 |

**MVP 建议 = P1**：它用最小改动（接线一个已投影标志 + 一个 compound 工具）直接命中用户痛点「30 分钟只能粗看」，且完全复用已验证的并行/合规积木。P2 是让能力可持续的底座，工程量大但 spec 已就绪。

---

## 7. 具体算例：4 路 × 30min，「找出所有异常事件」

```
主 agent 分解：4 机位 × 各 6 个 5min 分片 = 24 个 sub-worker 任务
并发上限：effort max → max_parallel_children=4（机位级）× 分片级 vision_workers=4
          实际有界并发受网关限流约束（superpod rate limiter）

每个 sub-worker（5min 分片，有界上下文+预算）：
  L0 免费信号雷达（分时段局部阈值）→ 候选窗
  L1 YOLOX 占用/轨迹测量（零 token）→ 台账
  L2 top-K 候选窗精看（≤12 帧高清分片并发）→ 观察+原话+截图
  产出：结构化观察 + claim（三元组）+ 覆盖声明（inspected/sampled）

机位级合并：跨分片轨迹缝合 + 覆盖并集
独立 verifier：并发四层复核（top-4 绑定，诚实门）
跨机位融合（055）：墙钟对齐（222 PC6 早 3s）+ ReID candidate_only + 佐证 → confirmed
主 agent：在 L2 骨架（4 路 × ≤3000tok）上综合 → 区域案卷 + 诚实覆盖 footer

墙钟 ≈ ceil(24 / 有效并发) × 单分片墙钟；成本有界、可预览
覆盖 footer：如实标每路细看占比；不足处 sufficient=False，不伪造
```

对比当前：4 路并行（055）但每路只粗看 ~10% → 升级后每路分片并行细看，覆盖率显著提升，墙钟可控，成本/覆盖诚实可审计。

---

## 8. 验证计划（宪法 VI：无 GT 不宣称准确率）

- **机制级**（可离线）：分片 fan-out 的 041 嵌套/单一账本不双计；覆盖并集正确；跨分片缝合 `continuity_uncertain`；compound 不双合并。
- **执行级**（真实网关，provisional）：同 30min 素材串行 vs 分片对照——细看覆盖率（inspected 占比）、墙钟、总 token、KV Cache 命中、网关限流降级。复用 054 §3 对照范式。
- **质量级**（需独立人工 GT）：事件级 P/R、跨机位同一性精度——**GT 标注前一律 provisional，不宣称准确率**。
- **门禁**：dispatch `dbc4c5f9` 零漂移；架构指纹显式评审；i18n missing=0；secrets 0；token 无硬上限保持。

---

## 9. 给用户的决策点

1. **是否立项 058 走 speckit**（spec→plan→tasks→implement）落地本设计？建议 MVP=P1（单视频分片并行接线）。
2. **P1 与 P2 顺序**：先 P1 快速提覆盖率（小改动、高杠杆），还是先 P2 建 047 底座（大工程、可持续）？建议 P1 先行、P2 紧随。
3. **并发/成本口径**：分片粒度（5min?）、并发上限、成本预览阈值——需用户拍板（涉及真实 token 花费）。
4. **GT 标注**：是否投入独立人工标注以支撑准确率结论（否则只能给执行/覆盖改善，不给准确率）。

> 本文所有「已实现」均经代码/验证报告核实；所有「未建/未接线」均如实标注（047 未实施、`allow_subagent_sharding` 未消费）。并行与分层是执行与覆盖改善，**不构成准确率声明**。