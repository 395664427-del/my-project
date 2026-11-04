# Feature Specification: 统一 ReAct 取证环（Unified ReAct Evidence Loop）

**Feature Branch**: `024-unified-react-loop`

**Created**: 2026-11-01

**Status**: Draft

**Input**: 「根不在'会不会识别'，而在'会不会自己决定怎么看'。」
「P0 把 `eyes` 工具注册进 openjiuwen ReAct，让 SDK 的循环也能调视频工具；
P1 工具集按场景裁剪；P2 `plan_tools` 升级为可产出多轮计划。」

## 背景与定位

022 把"看"拆成了四个确定性工具（`zoom` / `dense_frames` / `motion_map` / `pose`），
但只有 A2 单次观察和 deep 控制器在用。对话助手虽然跑在 **openjiuwen ReActAgent**
上，工具却全是"任务/事件/报告元数据"——**它能查"分析结果是什么"，不能自己"倒回去看画面"**。
结果是两套循环并存：

| 循环 | 执行者 | 能做的事 |
|---|---|---|
| 对话 ReAct | `openjiuwen.ReActAgent`（`agent_runtime.py`） | 查任务、事件、报告、能力；**看不了视频** |
| 深推理 | `agent/reasoning/controller.py` | 观察/取证/评估；**不在对话里** |

本规格把同一组 `eyes` 工具注册进 ReAct 运行时，让"看"成为模型可以自己决定调用的
**运行时工具**；并按场景收窄工具集与时间窗；多轮取证由 ReAct 循环本身产生，
不再依赖一次性写死的计划。目标不是换引擎，而是**让一个循环同时拥有"查"和"看"**。

**关键边界**：

- 工具只读、租户/用户收窄；模型不能传入路径、用户 id 或租户 id。
- 每次调用有硬上限（≤3 次/轮对话、≤12 帧/次）；超限如实拒绝。
- 没有视觉能力 / 没有视频 / 视频不属于当前用户 → **不注册**该工具，状态接口说明原因。
- 工具结论只覆盖"我看了哪一段"，不能外推成全片结论；回答必须带"看了什么"。

## 用户场景与验收

### User Story 1 - 对话里直接"倒回去看"（Priority: P1）

用户在对话里附了一段视频，问「第 21 秒左右到底发生了什么？」。
模型先判断"这需要看画面"，调用 `inspect_video_window(tool="dense_frames", start_s=19, end_s=24,
question="21 秒附近有没有接触？")`，拿到该窗口的逐帧观察后作答，并在回答里写出
「(dense_frames：21.8–24.5s，12 帧)」。

**Why this priority**: 这是"一个循环"的最小闭环；没有它，P1/P2 都无从谈起。

**Independent Test**: 登录用户在对话里附铁路/路口视频问一个**必须看画面**的问题，
回复的工具轨迹里出现 `inspect_video_window`，回答引用工具返回的时间窗与帧数。

**Acceptance Scenarios**:

1. **Given** 用户附了视频且模型档案声明视觉，**When** 问「第 X 秒发生了什么」，
   **Then** 模型调用 `inspect_video_window`，回答包含区间与帧数，且不出现全片结论。
2. **Given** 工具返回 `unavailable`（媒体缺失/视觉失败），**When** 模型作答，
   **Then** 回答如实说明"没看到"，不得用常识补画面。
3. **Given** 当前账号的视频不属于本人，**When** 模型请求该视频，**Then** 工具返回
   `not_found`，不泄露视频是否存在。

### User Story 2 - 按场景裁剪工具与窗口（Priority: P2）

同一条视频的场景判定（`videos.media_meta_json.scene_probe`）已知：
铁路横穿只有 1–5 秒、室内动作慢、道路接触是一瞬。工具据此给出**允许的工具集**与
**窗口上限/默认窗口**；`pose` 只在姿态模型真的可用时才出现。

**Why this priority**: 没有场景收窄，"动态匹配"就还是把所有工具一把塞给模型。

**Independent Test**: 对 `rail_transit` / `indoor_public` / `unknown` 三种场景分别构建工具，
检查允许集合、窗口上限与 `pose` 是否出现；`/api/agent/status` 如实列出。

**Acceptance Scenarios**:

1. **Given** 视频场景缓存为 `rail_transit`，**When** 构建工具，**Then** 允许
   `motion_map/dense_frames/zoom`，窗口上限 8s，默认优先 `dense_frames`。
2. **Given** 场景未知（未探过），**When** 构建工具，**Then** 使用保守窗口上限 6s，
   回答里不得声称"这是铁路/道路"。
3. **Given** 姿态模型不可用，**When** 枚举工具，**Then** `pose` 不出现，状态里给出原因。

### User Story 3 - 多轮取证（Priority: P3）

模型第一次 `zoom` 后仍看不清，于是**根据上一轮结果**再调 `dense_frames` 看同一区间；
第三次之后达到上限，工具返回 `budget_exceeded`，模型如实说"最多看三次"。

**Why this priority**: 这就是 P2 要的"边看边改"；在 ReAct 里它是自然产物，但必须有界。

**Independent Test**: 用脚本化模型（或真实模型 + 提示词诱导）触发两次不同工具的调用，
第三次被拒绝；`agent_steps` 里能看到三次调用与各自参数。

**Acceptance Scenarios**:

1. **Given** 首次调用返回"看不清"，**When** 模型再次调用同区间另一种工具，
   **Then** 第二次正常执行，回答并列两段观察。
2. **Given** 已调用 3 次，**When** 再调用，**Then** 返回 `budget_exceeded` 与提示，
   不执行解码/视觉调用。
3. **Given** 第二次结论与第一次冲突，**When** 作答，**Then** 两段都保留并注明冲突。

## 功能需求

- **FR-001 工具声明**：`inspect_video_window` 必须先在 `harness/specs.py` 的 `TOOL_SPECS`
  声明（含 `boundary`），并加入 `ROLE_TOOLS["assistant"]`；启动自检失败即报错。
- **FR-002 注册条件**：仅当"有视频附件 + 视频属于当前用户 + 模型档案声明视觉"三者同时成立
  才注册；否则不注册，并在 `/api/agent/status` 给出 `eyes` 段说明（缺哪一项）。
- **FR-003 场景策略**：`agent/eyes_tools.py` 提供 `scene_policy(domain)`，返回
  允许工具、窗口上限、默认窗口、优先工具；`pose` 由 `pose_available()` 能力门控。
- **FR-004 窗口钳制**：请求窗口必须落在 `[0, duration]`，超过场景上限时以请求起点为准截断，
  并在返回里写 `window_note`；`end_s <= start_s` 时按默认窗长补齐。
- **FR-005 证据载荷**：返回 JSON 至少含 `tool / video_id / window / frames /
  timestamps / observation / coverage / meta / note`；`motion_map` 返回曲线与峰值（零 token）。
- **FR-006 回答可追溯**：工具描述与结果都要求模型在回答里写"看了哪一段/多少帧"；
  不得把单窗口观察说成全片结论。
- **FR-007 有界**：一次对话运行最多 3 次取证调用；每次 ≤12 帧；每次视觉调用有超时；
  超限返回 `budget_exceeded`，不静默继续。
- **FR-008 诚实降级**：媒体缺失/解码失败/视觉失败/场景未知全部转成结构化 `unavailable`，
  不抛异常；工具调用失败不得让整轮对话 500。
- **FR-009 租户隔离**：视频只按 `tenant_id + user_id + video_id` 解析；模型不能传路径；
  不存在与不属于同形（`not_found`）。
- **FR-010 提示词规则**：系统提示词在工具可用时增加一条：涉及画面细节/某秒发生了什么，
  先取证再回答；工具不可用时如实说明。
- **FR-011 状态可见**：`/api/agent/status` 的 `agent.tools` 含 `inspect_video_window`（可用时），
  并给出 `agent.eyes`（场景、允许工具、pose 原因、最近降级）。
- **FR-012 复用同一双眼睛**：工具执行必须调用 `agent/eyes.py` 的 `run()`，不得另写一套抽帧逻辑。

## 验收标准

- **SC-001**：真实网关 + 真实视频，对话问「第 21 秒发生了什么」，工具轨迹出现
  `inspect_video_window`，回答引用区间与帧数，端到端 ≤60s。
- **SC-002**：未附视频的对话不注册该工具（单测 + 状态接口双重确认）。
- **SC-003**：文本模型档案（`vision=False`）下不注册；询问画面时回答如实说"看不了"。
- **SC-004**：连续 3 次调用全部执行，第 4 次返回 `budget_exceeded` 且无解码/视觉开销。
- **SC-005**：`pytest tests/unit tests/contract -q` 与 `ruff check src tests` 全绿。
- **SC-006**：`/api/agent/status` 在视觉可用时列出该工具与场景策略；不可用时给出原因码。

## 非目标

- 不替换 deep 控制器（批量全片取证仍走 `controller.py`），本次只统一"工具"。
- 不新增姿态模型；`pose` 继续如实地不可用。
- 不做跨摄像头、实时流、轨迹预测（017 的边界）。
- 不改变 A2/A3 的档位决策与 P0–P6 管线。
- 不做"模型自由拼工作流"（Recipe 仍是显式 DAG，见 023）。

## 术语

| 术语 | 含义 |
|---|---|
| 取证窗口 | 本次工具真正解码的 `[start_s, end_s]`，不是模型请求的原始区间 |
| 场景策略 | 由 `scene_probe.domain` 推导的工具集合与窗口上限 |
| 多轮取证 | ReAct 循环内模型基于上一轮结果再次调用工具，受 3 次上限约束 |
