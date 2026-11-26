# 五题型同环证据（033 T124 / SC-002）

**运行**：2026-11-11 15:43（本机 `.venv`，`pytest tests/integration/test_five_question_loop.py`）
**产物**：`five-questions.json`（测试自写的逐用例记录）、`pytest.log`
**模型**：**未调用真实模型**。`observe_agent` 用与真实 ReAct 环/勘查内核同形的
确定性回复（`tool_trace` / `coverage` / `unseen`）；入口、路由记录、A2 回答合成、
覆盖图渲染、未看声明、多视频 for-each 合并全部是生产代码。

## 结论

| 题型 | 问题 | 入口 level | 执行标签 | 工具（轨迹里的子工具） | 未看区间 |
|---|---|---|---|---|---|
| 计数 | 第 1 秒画面里有几辆车？ | A2 | `agent_loop` | `detect_window` 0.4–1.2s | 有 |
| 接触 | 这两辆车有没有碰到？请仔细看 | A2 | `agent_loop` | `measure_gap_window` 0.8–1.6s | 有 |
| 读字 | 画面里的文字写的是什么？ | A2 | `agent_loop` | `read_frame_text` 1.6–2.2s | 有 |
| 差异 | 第 1 秒和第 2 秒的画面有什么不同？ | A2 | `agent_loop` | `dense_frames` 0.2–2.4s | 有 |
| 多视频 | 这两段视频里那辆白车是不是同一辆车？ | A4 | `a4_for_each` | 每个 child 同一循环（`dense_frames`） | 有 |

四类单视频问题的 `RunPlan` 只差在工具集（`deep` 这个既有 NLU 事实），
**level / 理由码 / 执行标签完全一致**：`reason_codes[-1] == "video_agent_loop"`，
`routing.executed == "agent_loop"`。多视频的分发层事实是 `A4`（两段视频），
执行层仍是同一循环的 for-each，回答 `execution_consistency=unified_video_loop`。

## 断言（对应 SC-002 的三句话）

1. **同一入口**：每个用例里 `loop.dispatch.dispatch()` 只被调用一次
   （测试临时包了一层计数），`routing.dispatch.version == dispatch.shadow@1`；
   本轮 level 由它给出，core 不再有第二条路由。
2. **同一条循环**：四类单视频 `routing.executed` 都是 `agent_loop`，
   `engine` 只有一种；多视频两个 child 都出现 `child_video_id` 与各自工具轨迹。
3. **轨迹含工具/覆盖/未看**：`answer.tool_trace` 含 `scan` + 该题型的子工具，
   `answer.coverage_map.duration_s` 与视频时长一致，`answer.unseen` 非空且中文正文
   出现「未看」，`evidence_coverage.watched_frames > 0`。

## 这不是什么

- 不是「模型在五类问题上答得对」的证据：没有真实模型、没有 GT；
- 不是「真实网关轨迹」：真实轨迹另见 `docs/upgrade-v2/evidence/parity-check-2026-11-11.json`
  与 `validation.md`；
- 不改变分发基线：本测试只读、不新增分支，`scripts/dispatch_fingerprint.py --check`
  通过（指纹值以 `contracts/dispatch-baseline.json` 的 `combined` 为准；
  T124 提交时未变，随后 T125 因删除旧路由重写，见该文件 change_log）。
