# Implementation Plan: 统一 ReAct 取证环（024）

## 技术路线

```
用户问题 + 视频附件
  → [注册期] 视频归属校验 + 视觉能力校验 + 场景缓存 → 构建 inspect_video_window
  → openjiuwen ReActAgent 循环
        Think: 这个问题要不要看画面？
        Act:   inspect_video_window(tool, start_s, end_s, question)
        Observe: 结构化证据（窗口/帧/曲线/观察原文）
        → 看不清？换工具再看（≤3 次）
  → 回答：结论 + 「我看了哪一段」+ 不可用/超限如实说明
```

与 deep 控制器的关系：两者都调 `agent/eyes.py`，但**循环不同**——
对话由 openjiuwen ReAct 驱动，批量深推理仍由 `controller.py` 驱动。
本规格只统一"工具"，不改 deep 的轮次与预算。

## 模块

| 模块 | 职责 | 复用 |
|---|---|---|
| `agent/eyes_tools.py`（新） | 场景策略、窗口钳制、工具执行、证据载荷 | `agent/eyes.py`、`perception/pose.py` |
| `agent/harness/specs.py` | 声明 `inspect_video_window` + 加入 assistant 装配表 | 002 harness |
| `agent/agent_runtime.py` | 注册闭包（归属/场景/预算/视觉调用）、状态 | `repo`、`scene_guard`、`LLMClient` |
| `platform/app.py` | 状态接口原样透传（无需新增字段逻辑） | 既有 `/api/agent/status` |
| `tests/unit/test_eyes_tools.py`（新） | 场景策略/窗口/预算/降级 | — |

## 关键决定

- **D1 工具做完整取证，不只是给帧**：ReAct 模型看不到图片，所以工具内部
  "本地取帧 → 一次视觉调用 → 返回文字观察"，模型拿到的是可引用的事实，
  而不是一串它读不懂的 base64。
- **D2 `motion_map` 零 token**：先给模型一条"哪里在动"的曲线与峰值；
  它据此决定要不要花一次视觉调用。这与 022 的"免费信号先行"一致。
- **D3 场景只调参，不换管线**：`scene_policy` 只改允许集合与窗口上限，
  不让对话去推断"这是铁路/道路"再改判——场景判定仍由 `scene_guard` 负责并缓存。
- **D4 预算在注册期分配**：每次对话运行一个新闭包，计数在闭包里，跨轮不共享；
  第 4 次调用直接返回 `budget_exceeded`，不做解码。
- **D5 失败一律 `unavailable`**：媒体缺失、解码异常、视觉超时、场景未探，
  全部结构化返回；不抛异常、不伪造观察、不写"未检出"。
- **D6 不暴露路径/身份**：模型只能传 `tool/start_s/end_s/question`；
  `video_id` 来自会话上下文，路径由平台解析。

## Constitution Check

| 原则 | 本规格如何满足 |
|---|---|
| I 证据链优先 | 每次观察返回 `window/timestamps/frames/observation`，回答必须带"看了哪一段"（FR-006） |
| II 免费信号先行 | `motion_map` 零 token 先跑，视觉调用只在其后（D2） |
| III 判别式测量 / 通用模型语义 | 抽帧/裁切/帧差由确定性代码做；模型只负责"这块画面是什么"（D1/FR-012） |
| IV 双语完备 | 工具描述、返回 `hint/note`、状态说明同批补 zh/en |
| V 诚实降级 | 媒体/解码/视觉/场景四类失败都返回 `unavailable` + 原因（FR-008/SC-003） |
| VI 对照与回归 | `pytest tests/unit tests/contract` + `ruff`；真实网关单条实测（SC-001） |
| VII 场景包边界 | 场景策略只放 `agent/eyes_tools.py`，不进 P0–P6；未新增领域词到管线 |
| VIII 凭证纪律 | 只读 `resolved`，不落日志；工具输出不含端点/密钥/内部路径 |
| IX 不以档位拒绝 | 工具是能力增强，不改变任何档位判定；不可用时如实说明而非拒绝回答 |

无违反项，Complexity Tracking 为空。

## 测试策略

- **单元**：`scene_policy` 三态（rail/indoor/unknown）；`clamp_window` 越界/倒序/超长；
  `pose` 门控；预算第 4 次拒绝；媒体缺失 → `unavailable`；载荷字段齐全。
- **契约**：`REGISTRY` 启动自检（新工具已声明、只读、在 assistant 装配表）；
  `/api/agent/status` 形状不变且含 `eyes` 段。
- **集成**：真实网关 + 真实视频，问必须看画面的问题（SC-001）；文本档案不注册（SC-003）。
- **回归**：`mode=deep` 输出不应因本改动变化（控制器未改）。

## 风险

| 风险 | 缓解 |
|---|---|
| 模型每问都调工具，变慢 | 工具描述写清适用条件；预算 3 次；单次 ≤12 帧 |
| 视觉调用拖死对话 | 单次超时（≤45s）并把超时转成 `unavailable` |
| 模型把单窗口说成全片 | 工具返回 `coverage` 字段 + 提示词硬规则 |
| 场景缓存缺失导致错误收窄 | 未知场景用保守上限，不推断场景类型 |
| 与 deep 控制器行为分叉 | 两者都调 `eyes.run`；本规格不改控制器，记录为后续收敛项 |
