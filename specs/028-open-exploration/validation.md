# Validation: 开放问题自主探索（028）

**Date**: 2026-11-02 · **Env**: 本机平台 + 真实模型网关

## 1. 已落地

| 任务 | 状态 | 说明 |
|---|---|---|
| T001 开放问题判定 | ✅ | 事件词 + 开放问法/analyze；元数据/普通观察不命中 |
| T002 A3/A4→A2 | ✅ | 单视频、非报告；不再先弹计划确认 |
| T003 强制 agent_explore | ✅ | A2 内不走 deep 控制器，走同一个 ReAct 循环 |
| T004 提示词规则 13 | ✅ | scan→dense/zoom，≤3 次，不许向用户要秒数，结论分级 |
| T005 路由理由码 | ✅ | `routing.reason_code=agent_explore` |
| T006 单测 | ✅ | 开放/非开放/元数据/单视频/auto/提示词 |
| T007 真实三问 | ✅ | 见 §2 |
| T008 文档 | ✅ | 本文件、README、AGENTS、Runbook §15 |

## 2. 真实对话（没有"放大/第几秒"提示词）

### 2.1 路口 42.58s：「这段视频里到底有没有发生交通事故？」

- **51.2s**，`level=A2`，`routing=agent_explore`，`engine=openjiuwen.ReActAgent`；
- trace：`get_task_events`、`get_task_status`、`dense_frames 2–6s / 15–19s / 4–8s`；
- 回答：先列平台测量 evt_001（碰撞，4.33s，confirmed）、evt_002（17.5s，confirmed）、
  evt_003（险情，suspected，测量无效）；再说自己看的窗口"看不到接触"，
  **结论：疑似碰撞，现有证据不支持"已确认"**；建议人工复核 4.33/17.5，
  正式定性走全流程。没有向用户要秒数。

### 2.2 站厅 180s：「这个视频里有没有发生交通事故？」

- **48.7s**，A2/agent_explore；
- trace：`probe_scene → 6 packs`、`scan 0–12s`、`scan 84–96s`、第三段 168–180s 视觉失败；
- 回答：场景=室内公共场所（地铁站厅），适配 flow_stats/zone_intrusion，不适配 traffic；
  **"已看窗口内看不到交通事故"**，并列出未看时段 12–84s、96–168s；
  168–180s 视觉失败如实说"什么都没看到，不做判断"。
- **没有编造车辆碰撞**，没有把"没看到"说成"全片无事故"。

### 2.3 铁路 19.29s：「这个视频里有没有人进入轨道？」

- **46.7s**，A2/agent_explore；
- trace：`get_task_events`、`get_task_status`、`get_task_report`、`scan 0–8s`、
  `dense_frames 12–16s`、`dense_frames 0–6s`；
- 回答：管线 15 起轨道带侵入（默认轨道带、未绘制真实股道），画面看到轨旁 3 人，
  **"有：有人出现在轨道带/轨旁；未确认：没看到踩上钢轨或横穿"**，
  并列出未看 6–12s、16–19.3s；建议人工确认轨道带边界后走全流程。
- 区分了"轨道带/轨旁"与"踩钢轨"，没有把默认带当真实股道。

## 3. 质量门

```
ruff check src tests scripts/eval_evidence_loop.py   # All checks passed
pytest tests/unit tests/contract -q                  # 全绿（028 新增 3 条）
NO_PROXY=127.0.0.1,localhost \
  pytest tests/integration/test_evidence_budget.py \
         tests/integration/test_platform_api.py \
         tests/integration/test_answer_ladder.py -q  # 82 passed
```

## 4. 边界

1. **开放问题仍是观察**：回答只能说"疑似/未确认"，不能替代 A3 事件定性；
   这是宪法 I/IX 的边界，不是偷懒。
2. **不保证扫全片**：模型自己选 2–3 个窗口；未看时段必须列出。站厅 180s 只看了
   0–12/84–96，第三段视觉失败——这已经如实说。
3. **一次视觉失败会降低覆盖**：站厅 168–180s 网关失败；回答如实降级，没有补画面。
4. **A3 降 A2 是产品选择**：单视频、非报告、开放问法才降；显式"全流程/报告/多视频"
   仍走 A3/A4。若用户要"正式定性"，agent 会建议提交全流程。
5. **延迟**：开放问题 46–52s；演示可接受，但不要连续问三个。

## 5. 补口验证（2026-11-02 analyze 后：G6 + 升档提议 + 取证计划）

### 5.1 G6（显式更深不再被降档）

- 旧行为（已修复）：`requested_ladder="A3"` 或文本含「深度分析」时，`select_ladder` 返回 A3，
  随后被 028 降档分支静默改成 A2/`agent_explore`（违反宪法 IX）。
- 新行为：降档谓词 `_should_downgrade_open_exploration` 先看 `requested_ladder`，
  再判是否显式报告；显式更深一律不降。**未改 A3 的计划/确认/队列语义**。
- 断言：
  - `tests/unit/test_open_exploration_gate.py::test_g6_explicit_deeper_request_is_never_downgraded`
  - `tests/integration/test_open_exploration_route.py::test_explicit_ladder_survives_open_exploration`
    （`ladder=A3`、`requires_confirmation=true`、`reason_code != agent_explore`）

### 5.2 升档只提议（不执行）

- A2 事件级问题、无成功任务：`answer.suggested_next[0].level=A3`、
  `routing.escalation.accepted is null`、提议带双语说明与估值（40 次 / 600s）。
- 已有成功任务：不提议（可对照平台测量，建议人工复核）。
- 上一轮提议、下一轮真走 A3：`routing.escalation.accepted is true`，
  `reason_code=escalation_accepted`（读上一轮助手消息 payload，不新增状态表）。
- 断言：`test_open_exploration_downgrades_and_proposes_a3` /
  `test_accepted_escalation_is_recorded_when_a3_follows`。

### 5.3 取证计划（复杂度 + 工具顺序）

- 视觉可用轮次在 ReAct 前出 `{complexity, steps, source, duration_s, scene}`：
  模型优先；无模型/超时/解析失败回退 `source=heuristic`（`motion_map → scan/zoom → dense_frames`）。
- 计划以"建议"注入系统提示，模型可偏离；写入 `payload.chat.plan`；**不占取证次数**，
  仍是 ≤3 次取证 / ≤12 次工具调用。
- 开关 `PANOPTES_AGENT_REACT_PLAN`（默认 true）；关掉后行为回到 028 主链路。
- 点名了秒数的轮次**不规划**（窗口已知，省一次模型调用）；共用 `query_time.explicit_seconds`。
- 断言：`tests/unit/test_react_plan.py`（6 条，含 `Reply.meta()` 带 `plan`）。

### 5.4 质量门（补口后重跑）

```
ruff check src tests                                  # All checks passed
pytest tests/unit                                     # 888 passed, 1 skipped（含新增 10 条）
NO_PROXY=127.0.0.1,localhost \
  pytest tests/contract                               # 166 passed
NO_PROXY=127.0.0.1,localhost \
  pytest tests/integration/test_evidence_budget.py \
         tests/integration/test_platform_api.py \
         tests/integration/test_answer_ladder.py \
         tests/integration/test_open_exploration_route.py   # 85 passed（含新增 3 条）
NO_PROXY=127.0.0.1,localhost \
  pytest tests/integration/test_agent_runlog.py tests/integration/test_agent_search.py \
         tests/integration/test_agent_stage_decision.py \
         tests/integration/test_agent_tenant_isolation.py \
         tests/integration/test_budget_gate.py \
         tests/integration/test_deep_reasoning_chain.py \
         tests/integration/test_deep_reasoning_followup.py \
         tests/integration/test_recipe_run.py          # 24 passed
```

**未完成/未归因（如实记录）**

- 全量 `pytest tests/integration` 单次跑超过 25 分钟无输出，已中止；改为按上面两组子集跑。
- `tests/integration/test_reasoning_workbench.py::test_reasoning_workbench_browser_e2e` 在本机
  失败两次且**失败点不同**：一次是 E2E 服务器 8s 内没起来（`Failed: E2E server did not start in time`），
  一次是浏览器 helper 断言（line 509）。该用例起真实 uvicorn + playwright，与本轮改动路径
  （`handle_turn` 档位/升档、ReAct 计划、run record replay）无直接交集，但**未做归因验证**，
  不能算已通过。

- 提示词版本：`assistant@1.1`，进 `run.replay.requires_versions.assistant_prompt`
  （`run.versions` 的键集由 011 run-record schema 固定，不扩展）。
- **仍未验证（诚实边界）**：升档提议/取证计划没有跑真实网关回归（只有 mock/单测）；
  `suggested_next` 的 UI 呈现（"一键提交"）**未做**，当前是接口字段，用户需自己再问一次
  "全流程"；G1/G2/G3/G5 四个口径缺口仍未关闭（见 spec「已知未关闭」）。
