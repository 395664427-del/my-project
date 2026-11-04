# Data Model: 开放问题自主探索（028）

**Date**: 2026-11-02 · **Plan**: [plan.md](./plan.md)

> 028 **不新增持久化表**。这里列出的是"本轮运行期实体 + 复用的既有落盘字段"，
> 目的是给 contracts / 测试一个可断言的结构。字段名以代码为准（`as_dict()` / 返回 dict）。

## 1. `LadderDecision`（复用，`planning.py`）

| 字段 | 类型 | 说明 |
|---|---|---|
| `level` | `A0..A4` | 028 把 `A3/A4` 改写为 `A2` |
| `reason` | `{zh, en}` | 双语理由；降档时固定为「开放问题：agent 自主先粗看再精看…」 |
| `estimated_calls` / `estimated_cost_usd` / `estimated_duration_s` / `watched_frames` | int / float | A2 降档估值 `4 / 0.05 / 60.0 / 24`（[core.py:752](../../src/panoptes/agent/core.py#L752)） |

**不变量**
- `level == "A2"` 时 `executed` 必须是 `observe`（除非真走 deep 控制器）。
- 估值只是展示量，**不得**当作成本承诺；实际成本记在 `run.cost`。

## 2. `RoutingRecord`（复用，`routing.record`）

| 字段 | 取值（028 相关） |
|---|---|
| `schema_version` | `routing@1` |
| `requested` | `auto` / `deep` / `analysis`（来自 `context.reasoning`） |
| `policy` | `auto` / `forced_deep` / `forced_fast` |
| `level` | `A2`（降档后） |
| `executed` | `observe` |
| `reason_code` | **`agent_explore`**（028 的唯一新增取值） |
| `reason` | `{zh, en}`：来自 `routing.explain(reason_code, lang)` |
| `signals` | `intent` / `question_type` / `video_count` / `has_index` / `prompt_requests_depth` / `vision_available`；**没查的留 `null`** |
| `escalation`（可选，028 补口） | `{proposed_level: "A3", reason_code: "observation_only"\|"escalation_accepted", accepted: null\|true, reason{zh,en}}`；只在 A2 提议升档或 A3 承接上一轮提议时出现 |

**不变量**
- `reason_code=agent_explore` ⇒ `level=A2` ∧ `signals.video_count=1`。
- `signals` 不得把"没查"写成 `false`（宪法 V）。
- `prompt_requests_depth=true` 且 `policy=forced_deep` 时，`reason_code` **不得**为 `agent_explore`
  （显式更深请求被降档 = G6 阻断项，关闭后由测试固定）。

## 3. `AgentChatAnswer`（复用，`composer.compose_answer`）

| 字段 | 028 相关约束 |
|---|---|
| `level` | `A2` |
| `text.zh` / `text.en` | 当前两字段同文（G3 技术债）；关闭后必须各自成文 |
| `evidence_coverage` | `{level, scope, watched_frames, observed_windows[]}`，**只含工具真实返回的窗口** |
| `limitations[]` | 必须含「只观察了工具返回的窗口，窗口外未看」；失败/降级原因逐条登记；G3 关闭前追加单语来源标记 |
| `tool_trace[]` | 见 §4；供前端「取证轨迹」折叠块 |
| `suggested_next[]`（028 补口） | A2 事件级问题且无成功任务时，首项为 A3 提议：`{level, reason_code, action:"submit_full_analysis", estimated_calls, estimated_duration_s, zh, en}`；**只是提议**，不触发执行 |
| `engine` / `model` | `openjiuwen.ReActAgent` / 实际档案模型名 |
| `claims` / `citations` | 028 不产出事件 Claim（空数组） |

**State transitions（一轮对话）**

```text
intent 判定 → select_ladder(A3/A4)
  ├─ 显式更深（ladder=A3/A4 或「深度分析/全流程/完整报告」）→ 不降档，走 A3/A4 计划+确认
  ├─ 命中开放问题 & 单视频 & 非显式报告 → level=A2, reason=agent_explore
  │      └─ 有 observe_agent → ReAct（plan → scan → dense/zoom，≤3 次）
  │             ├─ 成功 → _a2_answer_from_react（coverage=trace 窗口）
  │             └─ 异常 → agent_observe_failed → 确定性 A2（视觉观察）→ 再失败则"没有观察画面"
  │      └─ 事件级问题且无可引用任务 → suggested_next=[A3 提议] + routing.escalation(accepted=null)
  └─ 不命中 → 原 A3/A4
        └─ 若上一轮提议过 A3 → routing.escalation(accepted=true, escalation_accepted)
```

## 4. `ToolTraceItem`（运行期，`agent_runtime._record`）

| 字段 | 说明 |
|---|---|
| `tool` | `inspect_video_window` / `detect_window` / `measure_gap_window` / `read_frame_text` / `probe_scene` / `get_task_*` |
| `latency_ms` | 该次调用墙钟 |
| `ok` | 失败即 `false`（含 `budget_exceeded`） |
| `summary` | ≤200 字符；取证类必须含「起–止秒 + 帧数」，`core._TRACE_WINDOW_RE` 依赖该格式解析窗口 |

**不变量**
- 解析不出窗口的 trace 条目不进 `observed_windows`、不计 `watched_frames`（[core.py:653-667](../../src/panoptes/agent/core.py#L653-L667)）。
- `ok=false` 的条目必须同时出现在 `answer.limitations` 或 `degradations`。

## 5. `ScenarioProbe`（复用缓存，`videos.media_meta_json.scene_probe`）

| 字段 | 说明 |
|---|---|
| `domain` | `road_traffic` / `rail_transit` / `indoor_public` / `other`（`scene_guard.DOMAINS`） |
| `label` / `confidence` / `evidence` | 闭集判定结果与依据（2–3 帧视觉调用） |
| `sampled_at` | UTC ISO 时间戳 |

**规则**：同一条视频只探一次；未命中缓存时 `eyes_tools.scene_policy` 走**保守档**，
回答不得推断未探测的场景；判定失败放行（"判不出来" ≠ "不适用"）。

## 6. `EvidenceBudget`（运行期，`agent_runtime`）

| 字段 | 规则 |
|---|---|
| `eyes_calls.n` | 每轮 ≤3；第 4 次返回 `budget_exceeded`（附 `calls`） |
| 单窗口帧数 | `eyes_tools` 钳制（`scan` ≤12 帧；`dense_frames` 按 4–12 fps 且 ≤12 帧） |
| `HarnessBudget` | 总工具调用次数上限（`PANOPTES_AGENT_MAX_TOOL_CALLS`，默认 12） |

**不变量**：预算耗尽不是错误结论，回答必须保留已看窗口并说明"预算用尽、未继续看"。

## 7. `EvidencePlan`（运行期，028 补口）

| 字段 | 说明 |
|---|---|
| `complexity` | `simple` / `medium` / `deep`（模型判定；回退时固定 `medium`） |
| `steps[]` | `{tool, t0, t1, why}`，≤3 步；`tool ∈ {motion_map, zoom, scan, dense_frames}`，时间被钳到 `[0, duration]` |
| `source` | `model`（模型产出） / `heuristic`（回退） |
| `duration_s` / `scene` | 规划时读到的视频时长与缓存场景（`unknown` 表示没探过） |

**不变量**
- 计划只进系统提示做"建议"，模型可偏离；**不占**取证次数预算（`eyes_calls`）。
- 规划调用失败/超时/无模型 → 必须回退 `heuristic`，本轮取证照常进行（不得因规划失败中断）。
- 计划写进 `payload.chat.plan`，与 `chat.engine` 同级，供审计与前端展示。
