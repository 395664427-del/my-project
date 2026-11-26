# Tasks: 场景贯通与可执行计划（026）

- [x] T001 `core`：deep/ReAct 前 `scene_guard.cached/probe`，domain 传入 `_deep_reasoning`
- [x] T002 `controller`：`scene` 参数；`plan_tools(scene=…)`；plan_recorded 事件
- [x] T003 `adapters.tool_evidence`：scene policy 过滤 + clamp + honor t0/t1
- [x] T004 `controller`：3 次工具轮 + 每轮后按证据重算（可回退）
- [x] T005 plan vs actual：`plan_recorded/plan_revised` 事件与 tool_notes 记录
- [x] T006 记忆读取：recall + negative_findings；按索引版本丢弃负记忆窗口
- [x] T007 `memory_reuse` 事件 + 计划提示词注入 memory_note（不可当证据）
- [x] T008 `probe_scene` 工具：ToolSpec/ROLE_TOOLS/运行时实现/状态
- [x] T009 单测 `tests/unit/test_scene_plan.py`（fake ports）
- [x] T010 真实 deep 42.58s 验证 scene/plan/window
- [x] T011 `validation.md` + README/AGENTS/Runbook
