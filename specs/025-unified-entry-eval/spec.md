# Feature Specification: 统一入口与取证评测（Unified Entry & Evidence Eval）

**Feature Branch**: `025-unified-entry-eval`

**Created**: 2026-11-01

**Status**: Draft

**Input**: 「主聊天入口还不是 ReAct；pose 仍是空壳；没有 GT；第 4 次调用拒绝只有单测。
这几个问题必须解决。」

## 背景

024 把 `eyes` 注册进了 openjiuwen ReAct，但只在旧会话路径可用；Web 对话页
`/api/agent/chat` 仍走 `core.handle_turn` 的 A0/A2/A3。结果是"能力已接通、入口未合并"：
台上演示看不到模型自己选工具，评测也只能证明"工具被调用"，不能证明"找对了时刻"。

本规格做四件事：

1. **入口合并**：A2 观察类问题（明确要求看某秒/放大/逐帧/倒回）在 Web 对话入口
   直接走同一个 ReAct 取证环；失败时回退既有 A2 确定性观察，不静默降级。
2. **粗看也是工具**：新增 `scan`（全片均匀取样，≤12 帧，零裁切），让模型先"扫一遍"
   再决定放大/逐帧——这才有"粗看 → 疑点 → 精看"的顺序。
3. **有 GT 的评测**：对已知碰撞时刻的视频，问"碰撞发生在第几秒"，用工具轨迹窗口
   与人工/报告确认的时刻比对，产出命中/未命中；不是只看"调用了几次"。
4. **真实循环的预算验证**：集成测试里用确定性 mock 模型在真实 HTTP+ReAct 循环中
   连续请求 4 次，第 4 次必须 `budget_exceeded`；不再只测闭包。
5. **pose 不再空转**：不伪造关键点。新增 `posture`（YOLOX 检测框 + 几何启发式，
   显式 `method=bbox_geometry_heuristic`）提供"疑似倒地/非站立"的有限信号；
   关键点模型不可用时 `pose` 继续如实不可用，且**不出现在可选工具里**。

## 功能需求

- **FR-001 入口合并**：`/api/agent/chat` 在 A2 且问题命中"看画面"词表
  （第 N 秒/放大/逐帧/倒回/看清/接触等）、单视频、视觉可用、`reasoning=auto` 时，
  通过 `observe_agent` 回调执行 ReAct 取证环，而不是直接 `_vision_observations`。
- **FR-002 可回退**：ReAct 失败/超时/无工具时回退确定性 A2；回答里如实标注
  `agent_observe_failed` 与原因，不得把回退说成 agent 成功。
- **FR-003 轨迹可见**：走 ReAct 的 A2 回答必须在聊天消息 payload 里带 `chat`
  （engine/model/latency/tool_trace），Web 对话页复用既有 `<details class="agent-trace">`
  渲染；不新增前端协议。
- **FR-004 覆盖声明**：ReAct A2 的 `evidence_coverage` 必须声明
  `observed_windows`（起止秒）与 `watched_frames`，statement 明确"只观察了这些窗口，
  未看完整视频"。
- **FR-005 scan 工具**：`scan(t0,t1)` 在区间内均匀取 ≤12 帧（默认全片），
  返回帧、时间戳、窗口；不做结论。进入 `eyes.TOOLS`、`plan_tools` 白名单与场景策略。
- **FR-006 GT 评测**：新增 `specs/025-unified-entry-eval/gt.json`（视频 id、问题、
  gold 时刻/窗口、来源）与 `scripts/eval_evidence_loop.py`；指标为
  `window_hit@±2s`（任一工具窗口覆盖 gold）与 `answer_hit`（回答文本提到 gold 秒数±2s）；
  评测必须如实输出未命中，不得用"调用次数"替代。
- **FR-007 预算集成测试**：`tests/integration/test_evidence_budget.py` 用 mock
  OpenAI 服务在真实 `/api/conversations/{id}/messages` + ReAct 循环里连续请求
  `inspect_video_window` 4 次，断言第 4 次返回 `budget_exceeded`，且只发生 3 次工具执行。
- **FR-008 posture**：`posture(t0,t1)` 用 YOLOX person 框的"高宽比塌缩 + 框底位置稳定"
  给出 `possible_lying|standing|unknown`，返回 `method=bbox_geometry_heuristic` 与
  证据帧；检测器不可用时如实 `unavailable`。**不得**输出关键点，也不称"姿态识别"。
- **FR-009 诚实边界**：`pose`（关键点）仍 unavailable；工具清单与 `/api/agent/status`
  明确区分 `posture`（启发式）与 `pose`（未接入）。
- **FR-010 双语**：新增用户可见字符串同批补 zh/en。

## 验收标准

- **SC-001**：真实网关，Web `/api/agent/chat` 问「第 21 秒发生了什么？放大看看」，
  响应消息含 `payload.chat.engine=openjiuwen.ReActAgent` 且 `tool_trace` 非空，≤60s。
- **SC-002**：同上路径对 42.58s 碰撞视频问「碰撞发生在第几秒？倒回去放大确认」，
  工具窗口命中 gold `4.33s` 或 `17.5s`（±2s），回答写出命中秒数。
- **SC-003**：评测脚本对两条视频输出命中/未命中与证据窗口；未命中必须显示"未命中"。
- **SC-004**：预算集成测试第 4 次被拒，且 `agent_steps` 里只有 3 次 `inspect_video_window`。
- **SC-005**：`posture` 在无人/检测器不可用时返回 `unavailable` 或 `unknown`，不编造；
  在线路/路口视频上给出明确 `method` 与 `unknown/standing`。
- **SC-006**：`pytest tests/unit tests/contract` + 相关 integration 全绿，`ruff` 通过。

## 非目标

- 不接入关键点模型（无权重、无许可确认），`pose` 保持不可用。
- 不改变 A3 计划/确认与 P0–P6 管线。
- 不做在线学习；GT 只用于离线评测。
