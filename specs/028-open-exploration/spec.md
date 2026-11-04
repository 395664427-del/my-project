# Feature Specification: 开放问题自主探索（Open-ended Exploration）

**Feature Branch**: `028-open-exploration`

**Created**: 2026-11-02

**Status**: Implemented（主链路 2026-11-02 验证；G6/升档提议/取证计划为同日补口）

**Input**: 「用户的需求是直接查看视频有没有问题，不会写让你放大缩小、抠图或者细看，
都是基于 agent 自行判断的，比如交通事故可能会这样问：到底有没有交通事故
（提示词里没有‘事故出现在第几秒、截图放大给我看’）。」

## 背景

025/026 把「用户点名秒数/放大」的 A2 接到了 ReAct，但**开放问题**（"到底有没有交通事故"）
仍会走 A3 计划或单轮观察：用户被迫先确认计划，或者 agent 不会自己粗看→精看。
本规格让 agent 对开放问题自主执行「粗看全片 → 疑点 → 精看 → 结论/不确定性」，
不需要用户教它用工具。

## 功能需求

- **FR-001 开放问题识别**：单视频 + 事件词（事故/碰撞/闯入/异常/倒地…）+ 开放问法
  （有没有/是否/到底/检查/发生了什么），或意图为 analyze，即判定为 open exploration。
- **FR-002 不先逼确认**：open exploration 不生成 A3 计划；直接进入 A2/ReAct 观察路径
  （显式报告/全流程/多视频除外）。
- **FR-003 自主粗看→精看**：系统提示词要求 agent 先 `scan`（全片或大窗口），
  再对可疑段 `dense_frames`/`zoom`；不得向用户索要秒数或截图；总取证 ≤3 次。
- **FR-004 结论分级**：回答必须给「有 / 没有 / 疑似 + 时间 + 看到什么 + 还看不清什么」；
  不得把观察说成已确认事故；需要定性时建议提交全流程分析。
- **FR-005 场景自适应**：开放问题同样先探场景；室内视频不能说成道路事故，
  铁路场景用铁路口径。
- **FR-006 证据边界**：只声明看过的窗口；未看时段必须列出；视觉失败如实说没看到。
- **FR-007 路由可审计**：`routing.reason_code=agent_explore`，level=A2，engine=ReAct。

## 补口需求（2026-11-02 analyze 后新增）

- **FR-008 显式更深优先（G6）**：`requested_ladder=A3/A4`（UI 档位或 API `ladder`）或措辞含
  「深度分析 / deep analysis / deep-dive / 全流程 / 完整报告」时，开放问题**不得**降档；
  自动降档只对没有任何显式更深信号的请求生效。降档判定必须是可单测的纯函数。
- **FR-009 升档只提议、不执行**：A2 观察档在「事件级问题 + 单视频 + 没有可引用的成功任务」时，
  必须在 `answer.suggested_next` 给出 A3 提议（`level/reason_code/action/estimated_calls/
  estimated_duration_s` + 双语说明），并在 `routing.escalation` 记录
  `{proposed_level, reason_code, accepted: null, reason{zh,en}}`；
  下一轮真的走到 A3 时记 `accepted: true, reason_code=escalation_accepted`。
  已有成功任务（可与平台测量对照）时**不提议**。A3 的执行仍须走既有计划确认，不得静默升级。
- **FR-010 首轮取证计划**：有视觉档案的视频轮次，ReAct 取证前须产出一份
  `{complexity: simple|medium|deep, steps[{tool,t0,t1,why}], source}` 计划（模型优先，
  超时/无模型/解析失败回退零 token 启发式），以"建议"形式注入系统提示（模型可偏离但要说明
  跳过了哪步），并写进 `payload.chat.plan`；计划本身不占取证次数预算。
- **FR-011 提示词版本**：助手系统提示词带版本号（`assistant@x.y`），进入
  `run.replay.requires_versions.assistant_prompt`（宪法 VI）。`run.versions` 的键集受
  011 run-record schema 约束（`additionalProperties: false`），不在这里扩展。

## 验收标准

- **SC-001**：路口 42.58s 问「到底有没有发生交通事故？」→ A2/agent_explore/ReAct，
  输出时间（4.33s / 17.5s 等）且明确"疑似/不确认"，不得直接定性。
- **SC-002**：站厅 180s 问「有没有发生交通事故？」→ 先探场景=室内，扫多个窗口，
  回答"看不到交通事故"并列出未看时段；不得编造车辆碰撞。
- **SC-003**：铁路 19.29s 问「有没有人进入轨道？」→ 粗扫+逐帧，回答区分
  "轨道带/轨旁"与"踩钢轨"，并给未确认与未看时段。
- **SC-004**：普通观察/计数/元数据不被误路由；unit/contract/integration/ruff 全绿。
- **SC-005（G6）**：`handle_turn` 上「到底有没有事故？深度分析」或 `requested_ladder=A3`
  → `ladder=A3` + `requires_confirmation=true` + `reason_code != agent_explore`；
  同一句话去掉显式信号 → 仍降为 A2/agent_explore。
- **SC-006**：开放问题（无成功任务）的 A2 回答带 `suggested_next[0].level=A3`，且
  `routing.escalation.accepted is null`；已有成功任务时不带提议；上一轮提议过、下一轮走到 A3 时
  `routing.escalation.accepted is true`。
- **SC-007**：视觉可用轮次出现 `chat.plan.steps`（含工具名与时间窗）；模型规划失败时
  `plan.source=heuristic` 且本轮仍能完成取证（不因规划失败中断）。

## 非目标

- 不在对话里直接做事件定性（仍要 A3 全流程 + 人工确认）。
- 不做跨摄像头、长时间在线巡检。
- **升档提议不等于自动升档**：A3 的确认、令牌、队列与子进程语义不变。

## 已知未关闭（2026-11-02 analyze 记录，本轮未做）

- **G1** 平台测量 confirmed 与 agent 观察不符时的口径未写进 FR（当前靠并列展示 + 报告冲突说明）。
- **G2** A2 取证环的 L0 免费信号先行口径未声明（规则 13 仍以视觉 `scan` 起步）。
- **G3** A2 回答 `zh/en` 同文（存量 025 路径）——本轮新增字段已双语，但答案正文仍是单语，
  需另开修复或登记技术债。
- **G5** 对话路由事件词表仍在 `agent/core.py`，未声明与场景包领域词表的边界。
