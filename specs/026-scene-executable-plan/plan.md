# Implementation Plan: 场景贯通与可执行计划（026）

## 模块

| 模块 | 职责 |
|---|---|
| `agent/core.py` | 进入 deep/ReAct 前探测场景；把 domain 传入 deep；`observed_windows` 不变 |
| `agent/reasoning/controller.py` | 接收 scene；计划带场景；3 次工具轮；执行 t0/t1；plan vs actual 事件；读记忆 |
| `agent/reasoning/adapters.py` | `tool_evidence(scene, honor_window, t0,t1)`；场景策略过滤/钳窗；计划重算带证据 |
| `agent/plan_tools.py` | `build_prompt` 接收 scene/evidence/memory_note；计划窗口校验 |
| `agent/eyes_tools.py` | 已有 scene_policy/clamp_window；补充 `probe_scene_payload` 数据 |
| `agent/agent_runtime.py` | 注册 `probe_scene` 只读工具 |
| `tests/unit/test_scene_plan.py` | 场景过滤、计划窗口执行、记忆丢弃（fake ports） |

## 关键决定

- **D1 场景探测只在需要时**：deep 或命中「看画面」的 A2 才探；普通 A2 不额外花视觉调用。
- **D2 计划窗口优先，峰值兜底**：计划显式给 t0/t1 且窗口小于全片 90% 时执行计划；
  否则沿用运动峰值定位（并记录 actual）。
- **D3 记忆只做"别重复看"**：负记忆丢弃窗口；摘要只进提示词，不得当证据。
- **D4 选包是工具，不是自动执行**：`probe_scene` 只读；A3 仍要确认。

## 测试

- 单测：scene 过滤、clamp、t0/t1 执行、负记忆丢弃/过期不丢、plan vs actual。
- 真实：deep 42.58s 一次，检查 plan_recorded 的 scene 与窗口。
- 回归：unit/contract + 相关 integration + ruff。
