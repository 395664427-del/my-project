# Implementation Plan: 统一入口与取证评测（025）

## 技术路线

```
/api/agent/chat (A2, 单视频, auto, 命中"看画面"词)
  → core.handle_turn(observe_agent=闭包)
  → ReAct：scan 粗看 → 疑点 → dense_frames/zoom 精看（≤3 次）
  → Reply(text, tool_trace, engine, usage)
  → compose A2 answer（observed_windows / watched_frames / limitations）
  → 消息 payload.chat = reply.meta()   ← Web 复用既有 agent-trace 渲染
  → 失败：确定性 A2 回退 + agent_observe_failed
```

## 模块

| 模块 | 职责 |
|---|---|
| `agent/core.py` | `observe_agent` 参数、`_should_react_observe`、A2 回答桥、回退 |
| `platform/agent_api.py` | 构造回调；`payload.chat` 透传 |
| `agent/eyes.py` | `scan` 工具；`posture` 工具（YOLOX 框几何） |
| `agent/eyes_tools.py` | scan 别名/载荷；posture 可选与场景策略 |
| `agent/plan_tools.py` | scan 进白名单与提示词；pose 移出可选 |
| `agent/composer.py` | `observed_windows` 覆盖声明 |
| `scripts/eval_evidence_loop.py` | GT 评测（窗口命中/回答命中） |
| `tests/integration/test_evidence_budget.py` | 真实 HTTP+ReAct 的 4 次调用拒绝 |

## 关键决定

- **D1 只合并"需要看画面"的 A2**：普通观察/计数不动，避免拖慢演示主路径。
- **D2 桥在 core，不在 API**：run 记录、coverage、routing、降级仍由 core 统一产出；
  API 只提供闭包与透传 trace。
- **D3 工具轨迹复用现有 UI**：`payload.chat` 已有渲染逻辑，不新增前端协议。
- **D4 scan 是零判断工具**：只取帧，不给结论；结论仍由视觉观察给出。
- **D5 GT 用已知碰撞时刻**：42.58s 的后台报告已确认 4.33s / 17.5s 两次接触；
  gold 来源写进 `gt.json`，评测脚本不读报告、只比对工具窗口与回答文本。
- **D6 posture 不冒充 pose**：输出 `method` 字段；无检测器即 unavailable。

## 测试策略

- 单元：`_should_react_observe` 命中/不命中；A2 桥用 fake Reply 生成 coverage；
  `scan` 时间戳均匀；`posture` 解析纯函数；composer 新字段。
- 集成：真实 HTTP + mock 模型 → 4 次调用拒绝；真实网关 → 入口合并 + GT 评测。
- 回归：`tests/unit`、`tests/contract`、`ruff`。

## 风险

| 风险 | 缓解 |
|---|---|
| ReAct 慢（20s+）拖慢普通 A2 | 只在"看画面"词命中时进入；其余保持确定性 |
| ReAct 失败给出更差答案 | 失败回退确定性 A2 并标注 |
| scan 12 帧仍漏碰撞 | GT 如实记录未命中；不因此把 scan 说成"看得全" |
| posture 被误读为关键点姿态 | 返回 `method`，文案明确"框几何启发式"；pose 仍 unavailable |
