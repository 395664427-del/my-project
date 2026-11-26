# 设计分析（续 4）：对象中心分析 —— 提示词驱动的对象识别、个体区分与跨视频分辨

**日期**: 2026-11-24
**性质**: 设计分析。配套 [跨视频因果篇](cross-video-causal-reasoning.md) · [ReID/SR 篇](reid-verification-and-super-resolution.md)。
**诉求**: 「分析对象时，基于任务提示词识别出来，就要区分这些对象，跨视频也能分析和分辨。」

---

## 0. 范式：分析单位是「个体对象」，不是窗口/事件/类别

用户要的是**对象中心（object-centric）**：
- 不是「检测出 3 个人」（类别计数），而是「**这个人 A（黄衣拖行李）≠ 那个人 B（红衣）**」（个体区分）。
- 不是「cam1 有个事件、cam2 有个事件」，而是「**对象 A 从 cam1 走到 cam2，做了 X**」（跨视频同一个体）。
- 由**任务提示词**驱动：提示词定义要找的目标对象，系统识别、区分、跨视频追踪、推理。

**关键发现：repo 已有一套非常完整且诚实的「机位内」对象模型**（033/043）。缺的是把它**延伸到跨视频全局个体** + **判别式 ReID** + **提示词驱动的主动 targeting**。

---

## 1. repo 已有的对象中心地基（核实，非夸大）

### 1.1 四级分离的诚实计数（核心纪律）

[`session/entity_tools.py`](../../src/panoptes/agent/session/entity_tools.py)（043 T076）明确：

> **Detection count、tracklet count、candidate entities、unique entities 四者分离。Appearance/ReID 只能「提议」连续性，绝不能「证明」同一性。**

| 层级 | 含义 | 区分手段 |
|---|---|---|
| **Detection**（检测）| 某帧某框「有个 person」| 检测器（类别级）|
| **Tracklet**（轨迹段）| 时间上连续的一段框 | MOT 跟踪（机位内时间同一）|
| **Candidate entity**（候选实体）| 可能同一的轨迹段集合 | 外观/ReID 提议（候选级）|
| **Unique entity**（唯一实体）| 确认的个体 | 独立证据/人工（确认级）|

并有**反误合并守卫**：`IdSwitchMergeError`（ID 切换冒充连续）、`CrossTrackMergeError`（独立轨迹冒充一条）。

### 1.2 实例台账 + 实体时间线 + 关系

| 工件 | 落点 | 能力 |
|---|---|---|
| **InstanceLedger**（实例台账）| [`loop/ledger.py`](../../src/panoptes/agent/loop/ledger.py)（033）| Instance(instance_id) + ActionInstance；合并/拆分留痕（instance_id 跨合并保最早 id，FR-046）|
| **EntityTimeline**（实体时间线）| [`loop/timeline.py`](../../src/panoptes/agent/loop/timeline.py)| 每实体状态随时间迁移；**entity_id 必填，自由文本不能代替** |
| **Holding / Handover**（持有/交接）| entity_tools + ledger | 物体-持有者绑定（holder_entity_id 或 region_id）；交接需可见转移边界；撤回传播 |
| **对象→答案映射** | [`loop/object_answers.py`](../../src/panoptes/agent/loop/object_answers.py)| duration_answer（±3s、不连续声明 FR-048）、可见性六态、持有事件、ordinal_map |
| **目标模板** | [`tools/target.py`](../../src/panoptes/agent/tools/target.py)（033 T046）| **提示词线索（图片/文字/片段）→ 外观模板 → 候选匹配**；candidate_only、余弦非概率、空≠不存在、空间不一致不算 0 分 |
| **count_instances 工具** | agent_runtime.py:3285 | 实例清单 + 测量判据，无判据只给候选 |
| **行为者归因** | [`session/actions.py`](../../src/panoptes/agent/session/actions.py)| `actor_entity_id`（已解析）vs `actor_candidate_ids`（未解析候选）**互斥**；因果机制需行为者归因 |
| **合并/拆分裁决** | [`session/review_adjudication.py`](../../src/panoptes/agent/session/review_adjudication.py)| ≥2 源→1 实体（合并）/ 1→≥2（拆分）的复核裁决 |
| **实体定向复查** | [`session/incremental.py`](../../src/panoptes/agent/session/incremental.py)| ROI `target_entity_ids`/`target_tracklet_ids` 针对特定实体补证 |

> 这套机位内对象模型**已经非常完整且诚实**：四级计数分离、候选≠确认、反误合并守卫、持有/交接需显式绑定、撤回传播、目标模板候选级。你的诉求**不是从零建对象模型**，而是**把它跨视频化 + 判别式 ReID + 提示词主动驱动**。

---

## 2. 提示词驱动的对象中心管线

```
任务提示词
  │  「找出穿黄衣拖大件行李的人，看他去了哪、有没有异常」
  ▼
① 目标对象规格（target template，tools/target.py 已有）
  │  解析提示词 → 目标描述（类别 person + 属性 黄衣/拖行李）
  │  登记外观模板（文字/图片/片段线索）→ embedder_profile
  ▼
② 检测 + 个体区分（entity_tools 四级，已有）
  │  检测器出框 → MOT 建轨 → 外观嵌入区分个体
  │  「person A 黄衣行李」≠「person B 红衣」≠「person C 蓝衣」
  │  属性提取（颜色/衣物/配饰）+ 判别式 ReID（待接专用空间）
  ▼
③ 实例台账 + 实体时间线（ledger/timeline，已有）
  │  每实体：轨迹 [(cam,t,bbox)] + 状态迁移 + 持有/交接 + 行为
  ▼
④ 跨视频全局个体解析（缺口：全局实体台账 + DBN）
  │  跨机位 tracklet → 判别式 ReID × 时空可达 → 全局实体假设
  │  candidate_only（无连续轨迹/重叠视野不硬认同一）
  ▼
⑤ 对象中心推理 + 搜索（object_answers机位内已有；跨视频搜索待建）
     「跟着 A 从 cam1→cam3」「A 做了什么」「A 与 B 的因果」
     信念地图/DBN 以「目标实体」为焦点主动选窗（EIG）
```

**提示词的作用**：① 定义目标模板（找什么）② 给信念地图先验（目标实体相关区域注意力高）③ 驱动主动规划（为消解关于目标实体的假设去选机位×时刻）。

---

## 3. 「区分对象」的三级分辨（每级方法 + 诚实 grade）

| 分辨级 | 问题 | 方法 | 诚实 grade |
|---|---|---|---|
| **类别级** | 是不是 person/车 | 检测器（YOLOX）| 检测计数 |
| **机位内个体级** | 这台里 A≠B | MOT 跟踪 + 外观嵌入 + 属性 | tracklet/candidate（四级分离）|
| **跨视频全局个体级** | cam1 的 A 是不是 cam2 的 A | **判别式 ReID × 时空可达 × 体态** | **candidate_only**（需独立证据才 unique）|

**数学**：
- 机位内个体区分 = **多目标跟踪（MOT）数据关联**（检测→轨迹，Hungarian/ IoU + 外观）。
- 跨视频全局个体 = **多目标多机位跟踪（MTMCT）+ 实体解析**：外观 ReID 余弦 × 时空兼容 → 全局分配（Hungarian / 最小费用流）；聚类成全局实体假设。
- 全局实体状态 = **DBN**（[跨视频因果篇](cross-video-causal-reasoning.md) §3.3）：拓扑驱动转移、多机位发射、filtering/smoothing。
- 判别式 ReID = **度量学习**（[ReID/SR 篇](reid-verification-and-super-resolution.md) §1）：omni_v1 非 ReID 空间，需 OSNet/TransReID/CLIP-ReID。

**诚实纪律（已有，不可放宽）**：
- 四级计数分离；ReID 提议连续不证明同一；`IdSwitchMergeError`/`CrossTrackMergeError` 拒误合并。
- `actor_entity_id`（已解析）vs `actor_candidate_ids`（候选）互斥；不确定行为者留候选，不硬归因。
- 跨视频全局个体恒 candidate_only（无连续轨迹/重叠视野）；ambiguous 保留双方不合并。
- 目标匹配空≠不存在；余弦非概率；无 GT 不宣称区分准确率。

---

## 4. 缺口与落地

**已有（复用）**：四级实体模型、InstanceLedger、EntityTimeline、Holding/Handover、目标模板、count_instances、行为者归因、合并拆分裁决、实体定向复查、对象→答案映射、拓扑通行时间门控、ReID 候选脚手架。

**缺口（建议 058 核心）**：
1. **跨视频全局实体台账**：把 entity_tools/ledger 的机位内实体延伸为**全局实体假设**（跨机位 tracklet 聚类，candidate_only），由 DBN 信念状态驱动。复用四级分离 + 反误合并守卫。
2. **判别式 ReID 后端**：接 OSNet/TransReID/CLIP-ReID 作 OpenReIDProvider 后端（omni_v1 仅作语义检索，不作身份判别）。
3. **提示词→目标→主动 targeting**：提示词解析目标模板 → 信念地图以目标实体为焦点 → EIG 主动选「下一机位×时刻」追踪目标。
4. **跨视频对象搜索**：「跟着实体 E 跨机位」「E 做了什么」「E 与 F 因果」——融合事件图 + 全局实体台账上的查询。
5. **细粒度属性区分**：颜色/衣物/配饰/体态属性提取，辅助「黄衣 A vs 黄衣 B」区分（属性 + 判别嵌入，不只颜色）。
6. **SR 辅助**（[ReID/SR 篇](reid-verification-and-super-resolution.md) §2）：低清裁片增强助 ReID/识别，标 enhanced、原始帧权威。

---

## 5. 一句话总结

> 对象中心分析 = **提示词定义目标 → 检测+区分个体（四级分离）→ 实例台账/实体时间线 → 跨视频全局个体解析（判别式 ReID × 时空可达，candidate_only）→ 对象中心推理/搜索**。
> repo 已有**完整且诚实的机位内对象模型**（四级计数分离、反误合并守卫、持有/交接、目标模板、行为者归因）；缺的是**跨视频全局实体台账 + 判别式 ReID 空间 + 提示词驱动主动 targeting + 跨视频对象搜索**。
> 「区分对象」分三级：类别（检测）→ 机位内个体（MOT+外观+属性）→ 跨视频全局个体（ReID×时空，恒候选）。全程受「候选≠确认、ReID 提议不证明、空≠不存在、无 GT 不宣称准确率」诚实纪律约束。