# Tasks: 统一入口与取证评测（025）

## Phase 1 · 入口合并

- [x] T001 `agent/core.py`：`handle_turn(observe_agent=None)` + `_should_react_observe`
- [x] T002 A2 桥：ReAct Reply → A2 answer（text/coverage/limitations/chat meta）
- [x] T003 失败回退：`agent_observe_failed` 降级，继续确定性 A2
- [x] T004 `platform/agent_api.py`：构造 observe_agent 闭包；payload 透传 `chat`
- [x] T005 `agent/composer.py`：`observed_windows` + A2 statement

## Phase 2 · 粗看工具

- [x] T006 `agent/eyes.py`：`scan` 工具（均匀 ≤12 帧，零结论）
- [x] T007 `agent/eyes_tools.py`：scan 别名/载荷/场景策略
- [x] T008 `agent/plan_tools.py`：scan 进白名单与提示词；pose 移出可选
- [x] T009 `agent/reasoning/controller.py`：允许 scan 工具轮（如计划给出）

## Phase 3 · 真实循环预算

- [x] T010 `tests/integration/test_evidence_budget.py`：mock 模型连续请求 4 次，
      第 4 次 `budget_exceeded`；`agent_steps` 仅 3 次工具执行

## Phase 4 · GT 评测

- [x] T011 `specs/025-unified-entry-eval/gt.json`：42.58s 碰撞（4.33s/17.5s，来源报告）
      + 铁路 19.29s（人工观察 11.5–12.8s，来源 024 实测回答）
- [x] T012 `scripts/eval_evidence_loop.py`：调用 core+observe_agent，解析工具窗口与回答，
      输出 window_hit@±2s / answer_hit
- [x] T013 跑评测并记录真实命中/未命中

## Phase 5 · posture（不冒充 pose）

- [x] T014 `agent/eyes.py`：`posture` 工具（YOLOX person 框几何，`method` 显式）
- [x] T015 单测：框几何纯函数 + 检测器不可用降级；场景策略包含 posture
- [x] T016 `/api/agent/status` 区分 posture / pose

## Phase 6 · 验证

- [x] T017 真实网关 Web `/api/agent/chat` E2E：payload.chat 有 ReAct 轨迹
- [x] T018 `validation.md` 实测数字与未完成项
- [x] T019 文档：`specs/README.md`、`AGENTS.md`、Runbook §12
