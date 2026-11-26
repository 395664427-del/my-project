# Agentic 视频深度推理：Kimi 会话开发与交接记录

**交接时间**：2026-10-25 10:35（本地会话时间）  
**仓库**：`/Users/jameswang/Desktop/AIVideoPlatform`  
**当前分支**：`kimi/agentic-video-deep-reasoning`  
**当前 HEAD**：`811a82a docs(shots): 控制台页面截图刷新（含检索空间）`  
**主要规格**：`specs/012-video-deep-reasoning/`  
**交接原因**：停止在当前平台继续开发，交给另一平台接续实现与验证。

> **最重要结论**：本轮不是“全部开发和验证完成”，而是“目标设计已扩展、后端若干地基已实现、异步接口已有契约测试、前端工作台正在接入”。当前工作区有 3 个核心定向测试失败，ruff 有 5 个错误，浏览器主旅程和真实模型／真实长视频均未验收。不得把本文件中的“代码已写”理解成“真实效果达标”。

---

## 1. 当前工作区安全说明

### 1.1 分支有名字，但本轮没有提交

`kimi/agentic-video-deep-reasoning` 已存在，当前已切到该分支；但它与 `main` 仍指向同一个 HEAD，本轮没有 commit，也没有 push。

**后果**：如果换到另一台机器，仅拉取这个远程分支拿不到本轮代码；如果在当前仓库执行 `git reset --hard`、清理未跟踪文件或覆盖工作区，会丢失本轮及此前大量工作。

### 1.2 工作区原本就很脏，不能按“全部改动都属于 012”处理

本轮开始前，仓库已经存在 001–014 多 feature 的大量未提交修改和未跟踪文件，包括 `prototypes/duty/`、`src/panoptes/perception/`、检索、统计、铁路区域入侵等工作。本轮一直采用增量修改，没有 reset、clean、提交或覆盖其他 feature。

交接后必须：

1. 先备份整个工作区，或按主题生成补丁并同时保存未跟踪文件。
2. 不要直接 `git add -A`；不要混入凭证、模型权重、演示媒体或其他 feature 改动。
3. 不要把 `src/panoptes/agent/zone_adjudication.py`、`src/panoptes/pipeline/zone_pipeline.py` 等 014 文件默认当作 012 产物。
4. 迁移平台时以文件内容和测试结果为准，不要以分支名推断代码已保存到 Git。

### 1.3 凭证与媒体纪律

继续遵守 `AGENTS.md` 和 `.specify/memory/constitution.md`：

- 不读取、打印、提交 `.env`、`var/secret.key`、`var/jwt.key`、`var/media.key`、`credentials/`、`oauth/` 或真实 API Key。
- 模型 Key 只能经运行时内存／加密库使用，日志、事件、审计、trace、测试快照不得出现明文。
- 内容查询必须带 `tenant_id + user_id`，配置查询至少带 `tenant_id`；跨用户／跨租户与不存在保持同形 404。
- 新用户可见字符串必须同批提供 zh/en。
- 交通、铁路等领域词、阈值和提示词放场景包，不写进通用 P0–P6 或平台控制器。
- trace/event 只展示可审计动作与证据，不包含原始 CoT、完整 prompt、本地路径或永久签名地址。

---

## 2. 前因后果：为什么做这一轮

### 2.1 用户最初的问题

用户要求系统分析当前视频深度推理方案，关心的问题不是“能否生成一段回答”，而是：

- 实际中是否真的有效；
- Agent 如何结合视频与开放问题做深度推理；
- 准确率和时效如何保证；
- 小模型、大模型、确定性工具如何配合；
- 前端为什么看不出系统如何分析；
- 用户提问很灵活，不能限制为固定交通事故模板；
- 视频中不存在或无法核实的内容，系统必须诚实回答；
- 交通可出专业报告，其他场景也要能出像样的调查报告；
- 用户可以看到过程、提出纠正，系统能重查并保留版本；
- 反馈应进入受控改进，而不是直接在线改模型。

原始需求文本在工作区根目录保存为 `video-deep-analysis-request.txt`。

### 2.2 典型验收场景

用户进一步明确了两类不能被硬编码成单一模板的例子：

1. **道路开放组合问题**：统计车辆数量；用户定义“停留超过 3 秒就是临时停车”；截图标识；给出观察与推断；分析故障、上下客、如厕等可能原因。
2. **铁路开放组合问题**：按授权边界做入侵分析；核查是否有小朋友在铁路上玩；区分玩耍、经过、停留和未知，不能凭一帧外观确认行为或年龄组。

这些需求推出几个硬约束：

- 3 秒必须是严格 `gt / 3`，2.9 和 3.0 不满足，3.1 才满足；不能静默改成 `>=`。
- 计数要说明去重、轨迹、遮挡与时间范围，不能把 VLM 一句话当精确台账。
- 停留与区域入侵优先使用真实轨迹、帧时间和几何测量。
- 原因与行为只能形成多假设；证据不足必须显示未知。
- 没有真实几何来源时，不得生成看似专业的标注框。

### 2.3 对旧实现的诊断

已有 012 初版是“可寻址、可审计、有界”的代码与 fixture 骨架，但设计和复核发现：

- 候选窗口可能漂移，无法保证包含命中锚点；
- 多轮可能无新增证据地重复观察；
- 一次整体模型响应可能被复制成多条“独立逐帧证据”；
- 时间可能由解释模型自报，而不是绑定真实帧；
- 覆盖曾按固定 1 fps 描述，不能由真实帧重算；
- 解释、正文、Claim、负记忆和充分性可能互相矛盾；
- 实际视觉和解释调用没有完整入账；
- 运行进度在请求结束后才可见，缺少持久事件补发与恢复；
- 前端没有计划、视频、证据、回答的同源联动；
- 固定题型和固定循环不能代表开放系统推理。

### 2.4 设计阶段做了什么

在用户要求按 GitHub Speckit SDD 规范完成后，012 规格被扩展为 US1–US10、FR-001–FR-098、SC-001–SC-050，并补齐／修订：

- `spec.md`：目标、用户故事、边界和验收标准；
- `plan.md`：实现架构与阶段；
- `research.md`：方案依据与取舍；
- `data-model.md`：TaskContract、TaskGraph、Coverage、AnswerSnapshot、EvidenceArtifact、Report、Feedback 等模型；
- `contracts/`：v2 运行、计划、事件、报告、产物等 JSON Schema 与 API 文档；
- `tasks.md`：T001–T206；
- `quickstart.md`：预期端到端旅程；
- `validation.md`：既有验证与未验证项。

核心设计立场是：

> 不训练新的视频模型；用 Agent 组织检索、小模型／快 VLM、确定性测量、强模型复核、证据记忆和 Answer Gate。界面显示计划、动作、证据、假设、覆盖、成本和版本，不展示或伪造隐藏思维链。

**设计完成不等于实现完成。** `tasks.md` 中许多新任务仍未勾选，且这些勾选状态尚未根据本轮新增代码系统更新。

---

## 3. 本轮实际完成的后端工作

以下是“代码已落地并有不同程度自动化覆盖”，不是生产效果承诺。

### 3.1 证据与推理地基

主要位于 `src/panoptes/agent/reasoning/`：

- 候选定位保留 anchor、来源和窗口信息，并处理候选扩窗与去重；
- 观察记录增加真实帧、模型调用、corroboration group 等来源信息；
- 整体响应与真正逐帧结构化观察区分，避免把一次口供伪装成多帧独立证据；
- TimeAssertion 对点值／区间和时间来源做约束；
- Coverage v2 记录细看／仅索引／未看区间及真实帧统计；
- Answer Gate 统一证据充分性、前提状态、否定资格和发布边界；
- Citation locator 限制为可授权的 video/time/相对地址，避免直接暴露本地路径；
- ModelCallRecord 与 CostLedger 表达逐调用 token、金额及 `exact/estimated/unavailable`；未知费用不能写成免费；
- TaskContract、TaskGraph、开放测量等基础模块已创建；
- `trace_v2.py` 形成 `reasoning.trace@2`，保留轮次、覆盖、成本、降级与版本信息。

**边界**：这些模块的存在不等于 T168–T182 的开放动态 Planner、完整 typed Policy、节点级路由收益和真实轨迹／ROI 生产闭环已全部完成。

### 3.2 异步运行与持久事件

主要文件：

- `src/panoptes/agent/reasoning/execution.py`
- `src/panoptes/agent/run_events.py`
- `src/panoptes/platform/agent_api.py`
- `src/panoptes/platform/app.py`
- `src/panoptes/platform/migrations.py`

已实现：

- 深度推理异步 accept／execute／cancel；
- `queued/running/cancelling` 与终态视图；
- run、plan、trace、answer snapshots、artifacts 等读取模型；
- 数据库追加式运行事件，`(run_id, seq)` 序号与 tenant/user 过滤；
- SSE 使用注释行心跳，不占用事件序号；终态关闭；
- JSON 事件补发支持 `after_seq`，SSE 支持 `Last-Event-ID`；
- `Prefer: respond-async` + `Idempotency-Key` 的 202 受理、重放和冲突处理；
- 同步旧客户端路径保留；
- 应用启动时查找 queued/running/cancelling 运行并恢复，关闭时取消恢复任务；
- V14 迁移增加回答快照、报告、产物、反馈等版本化记录。

**生产边界**：当前恢复是单 API 进程实现。多 worker／多副本同时启动可能重复恢复同一运行；生产部署前需要原子 lease／claim 与“步骤不重复、调用不漏账”的重启演练。

### 3.3 运行事件与可解释性

`controller.py` 已写入实际动作事件，例如：

- `round_started`
- `locate_completed`
- `observation_recorded`
- `model_call_completed`
- `link_completed`
- `assess_completed`
- `cost_updated`

这些事件表示发生的动作，不是百分比进度，也不应包含原始 CoT 或完整 prompt。

**当前已知回归**：`controller.py` 的 `model_call_completed` 事件读取了不存在的 `call.call_id`，实际数据类字段是 `call.model_call_id`。这是当前 3 个核心测试失败的直接原因。

### 3.4 回答快照、纠错、报告、产物与反馈

主要文件：`src/panoptes/agent/reasoning/review.py`、`execution.py`。

已实现：

- AnswerSnapshot 固定回答与 trace 版本；
- 同源报告从固定快照中的 Claim/Citation 生成；
- 通用调查和交通专业模板标识；
- 证据不足时报告保留 unknown／局限，而不是补写确定结论；
- `data_table` 派生产物与受权内容读取；
- 反馈记录审核状态，反馈正文不进入运行事件；
- 改进发布创建门：关键回归存在时拒绝发布；
- 用户纠错创建关联重查，旧回答不被覆盖。

**明确缺口**：

1. 当前产物只有诚实的 `data_table`，没有带来源几何的 `annotated_frame`。
2. 标注图必须来自 Observation／Track／Measurement 的真实 bbox／ROI；否则只能引用原帧，不能画无依据框。
3. 活跃 run 的纠错当前也采用“请求取消旧 run + 创建关联新 run”的保守不可变实现；规格 T185 期望活跃 run 做有计划重查、终态才创建新 run，二者存在偏差。
4. 改进发布只有创建门，没有完整灰度、审批、回滚 API 和演练；不能宣称持续改进闭环完成。
5. 报告和反馈 UI 尚未走完浏览器主旅程。

### 3.5 主要 API

已在 `agent_api.py` 中看到以下深推理相关路由：

- `POST /api/agent/chat`：deep + `Prefer: respond-async` 时 202；
- `GET /api/agent/runs/{run_id}`；
- `GET /api/agent/runs/{run_id}/plan`；
- `GET /api/agent/runs/{run_id}/trace?include_rounds=true`；
- `GET /api/agent/runs/{run_id}/events`：SSE 或 JSON；
- `GET /api/agent/runs/{run_id}/snapshots`；
- `GET /api/agent/runs/{run_id}/answers/{version}`；
- `POST /api/agent/runs/{run_id}/cancel`；
- `POST /api/agent/runs/{run_id}/corrections`；
- `GET /api/agent/runs/{run_id}/artifacts`；
- `POST /api/agent/runs/{run_id}/reports`；
- `POST /api/agent/runs/{run_id}/feedback`；
- 报告和产物内容读取，以及 improvement releases 创建门。

契约测试覆盖了其中的主要形状、权限和幂等行为，但不代表浏览器已全部接通。

---

## 4. 本轮前端做到哪里：当前是半接入状态

### 4.1 已创建推理工作台组件

新文件：

- `web/app/reasoning-workbench.js`
- `web/app/reasoning-workbench.css`

设计目标是以同一运行事实源显示：

- 真实状态，不显示假百分比；
- TaskGraph／分析计划；
- 视频与引用时间标记；
- 证据矩阵；
- 实际覆盖与否定资格；
- 执行事件；
- 当前或历史 AnswerSnapshot；
- 调用成本，费用未知不等于免费；
- 取消、纠错、反馈和同源报告。

本轮还修正了：

- 计划节点点击处理器中未定义的 `video` 变量；
- 历史回答优先使用历史快照中的 trace；
- SSE 事件到达后触发防抖刷新，避免只收到事件却不更新证据和回答；
- 组件销毁时关闭 EventSource 并清理刷新定时器。

`web/app/api.js` 已增加／修改：

- `req` 支持额外 headers；
- `agentChat(payload, { asyncDeep: true })` 可发送 `Prefer: respond-async` 和 UUID 幂等键；
- run、plan、trace、events、answer、artifacts、cancel、correction、report、feedback API。

### 4.2 聊天页已做的接入准备

`web/app/views/chat.js` 当前已经：

- import `createReasoningWorkbench`；
- 增加隐藏的 `aside#reasoningWorkbench`；
- 增加 `openReasoning`／`closeReasoning` 和工作台状态变量；
- 保留原有聊天、统计和同步分析逻辑。

### 4.3 尚未完成的关键接线

截至交接时，以下工作**还没有做**：

1. `web/chat.html` 尚未引入 `reasoning-workbench.css`，cache version 也未更新。
2. `doSend()` 仍直接调用 `agentChat(payload)`，尚未传 `{ asyncDeep: reasoningMode === "deep" }`。
3. 尚未在 202 响应后用 `res.run.run_id` 调用 `openReasoning()`。
4. 助手消息尚未增加 `data-open-run`／“打开推理工作台”入口。
5. 顶部任务条尚未识别 reasoning run，仍主要识别旧 task 卡。
6. 页面刷新后尚未从最近消息的 `payload.run_id` 恢复工作台。
7. `onOpenRun` 切换到纠错新 run、`onUpdate` 重新加载会话的回调虽已准备，但完整旅程未走通。
8. 工作台已读取 artifacts，但还没有完整的产物展示与下载交互。
9. 没有执行浏览器中的引用 seek、SSE 重连、刷新恢复、取消、纠错、历史快照、报告和反馈测试。
10. 没有做 zh/en、1366 宽度、窄屏、键盘和可用性验收。

因此，**当前不能把界面称为完成，也不能把工作台组件存在称为用户已经可用。**

### 4.4 Logo 与原型

- 用户之前反馈“九问百目 logo 没有了”。当前 `web/assets/logo.png` 和 `logo-dark.png` 均存在，`web/app/shell.js` 使用 `./assets/logo.png`，不需要重新生成 logo 素材。
- `prototypes/duty/` 是用户给出的新原型参考，本轮只做过设计讨论，没有把该原型整体替换进生产控制台。
- 当前前端仍沿用现有零构建、原生 ES modules、tokens 和组件体系。

---

## 5. 当前验证证据：以 2026-10-25 本次复核为准

### 5.1 JavaScript 语法：通过

实际执行：

```bash
node --check web/app/reasoning-workbench.js
node --check web/app/api.js
node --check web/app/views/chat.js
```

结果：三个命令均通过，无语法错误。

**不代表浏览器交互通过。**

### 5.2 异步接口契约：5 项通过

实际执行：

```bash
.venv/bin/python -m pytest tests/contract/test_reasoning_async_api.py -q
```

结果：`5 passed`。

覆盖：

- 202 受理；
- 幂等重放与冲突；
- run／plan／event／report／artifact schema；
- `after_seq` 事件补发；
- 取消；
- 纠错关联新 run；
- 跨用户 404；
- 同源报告与证据表；
- 反馈正文不进入事件；
- 改进发布拒绝门；
- 一次真实异步执行路径。

无模型配置的执行允许诚实失败；没有 trace 时不能伪造 v2 轨迹或快照。

### 5.3 核心定向测试：25 项通过、3 项失败

实际执行：

```bash
.venv/bin/python -m pytest \
  tests/unit/test_candidate_window.py \
  tests/unit/test_observation_provenance.py \
  tests/unit/test_time_assertions.py \
  tests/unit/test_coverage_v2.py \
  tests/unit/test_answer_gate.py \
  tests/unit/test_reasoning_costs.py \
  tests/unit/test_question_contract_compat.py \
  tests/unit/test_citation_locator.py \
  tests/unit/test_open_task_measurements.py \
  tests/unit/test_task_graph.py \
  tests/unit/test_run_events.py \
  tests/unit/test_migration_v14.py \
  tests/integration/test_deep_reasoning_chain.py \
  tests/integration/test_deep_reasoning_long_video.py -q
```

结果：`25 passed, 3 failed`。

失败用例：

1. `test_three_node_chain_is_answered_with_evidence`
2. `test_partial_view_does_not_invent_the_cause`
3. `test_long_video_is_targeted_not_fully_watched`

共同异常：

```text
AttributeError: 'ModelCallRecord' object has no attribute 'call_id'
```

位置：

```text
src/panoptes/agent/reasoning/controller.py:204
```

当前错误代码：

```python
"model_call_id": call.call_id, "status": call.status,
```

`ModelCallRecord` 的真实字段定义在 `src/panoptes/agent/reasoning/costs.py`，名称是 `model_call_id`。下一平台首先应修正该字段并重新跑上述 28 项测试，再检查是否还有同类引用。

**此前会话中曾记录这组测试 28 项全过，但当前复核已经出现回归；交接以当前失败结果为准。**

### 5.4 ruff：5 个错误

实际执行：

```bash
ruff check src tests
```

结果：5 个错误。

1. `src/panoptes/agent/zone_adjudication.py:15`：未使用 `pathlib.Path`。
2. `src/panoptes/pipeline/render_zone_video.py:21`：未使用 `point_in_zone`。
3. `src/panoptes/pipeline/zone_pipeline.py:355`：`zip()` 缺 `strict=`。
4. `src/panoptes/pipeline/zone_pipeline.py:361`：`zip()` 缺 `strict=`。
5. `tests/unit/agent/test_zone_adjudication.py:31`：循环变量 `i` 未使用。

这些主要属于共享工作区里的 014 区域入侵工作，不应在不理解其逻辑时批量自动修复；但它们确实使当前全仓 ruff 不是绿色。

### 5.5 没有完成或没有本轮证据的验证

以下不得写成已通过：

- `pytest tests/unit -q` 全量；
- `pytest tests/integration tests/contract -q` 全量；
- `pytest tests/security -q`；
- `python web/tools/smoke.py`；
- `scripts/i18n_audit.py` 对最新界面的复验；
- 浏览器端真实主旅程；
- SSE 断线重连与刷新恢复的人工／浏览器验证；
- 真实模型网关回归；
- 45–60 分钟真实长视频；
- 道路与铁路各至少 10 段冻结真实视频；
- ≥8 名目标用户测试；
- 真实准确率、召回率、时序误差、p50/p95 时延和成本；
- 同预算始终快／始终强、单次抽帧、loop/memory/L0 消融与 Pareto；
- `gt_v2` 真实回归；
- 灰度异常回滚演练。

`specs/012-video-deep-reasoning/validation.md` 仍主要记录 2026-10-23／24 状态，尚未完整纳入本轮新增实现及 2026-10-25 的 3 个失败；下一平台必须在修复和复测后更新它。

---

## 6. 关键文件地图

### 6.1 规格与交接

- `specs/012-video-deep-reasoning/spec.md`：目标需求和验收标准。
- `specs/012-video-deep-reasoning/plan.md`：目标技术方案。
- `specs/012-video-deep-reasoning/data-model.md`：目标数据模型。
- `specs/012-video-deep-reasoning/tasks.md`：T001–T206；本轮后尚需重新核对勾选。
- `specs/012-video-deep-reasoning/validation.md`：既有验证与未验证边界。
- `specs/012-video-deep-reasoning/quickstart.md`：预期用户旅程，不代表已走通。
- `specs/012-video-deep-reasoning/contracts/`：运行、计划、trace、事件、报告、产物契约。
- `docs/agentic-video-platform/kimi-session-handoff-2026-10-25.md`：本交接文件。

### 6.2 后端核心

- `src/panoptes/agent/reasoning/controller.py`：有界 locate／observe／link／assess 控制循环和运行事件。
- `src/panoptes/agent/reasoning/execution.py`：异步生命周期、快照、plan/run view、纠错。
- `src/panoptes/agent/reasoning/review.py`：报告、data_table、反馈、发布门。
- `src/panoptes/agent/reasoning/costs.py`：ModelCallRecord 与 CostLedger。
- `src/panoptes/agent/reasoning/coverage_v2.py`：真实覆盖。
- `src/panoptes/agent/reasoning/answer_gate.py`：统一发布门。
- `src/panoptes/agent/reasoning/task_contract.py`、`planner.py`、`measurements.py`：开放任务与测量基础。
- `src/panoptes/agent/run_events.py`：数据库事件。
- `src/panoptes/platform/agent_api.py`：API。
- `src/panoptes/platform/app.py`：启动恢复与关闭。
- `src/panoptes/platform/migrations.py`：V14。

### 6.3 前端

- `web/app/reasoning-workbench.js`：新工作台，组件级代码存在，主旅程未接完。
- `web/app/reasoning-workbench.css`：新样式，尚未在 chat.html 引入。
- `web/app/api.js`：异步与推理 API 已加。
- `web/app/views/chat.js`：半接入；发送与恢复逻辑仍待完成。
- `web/chat.html`：尚未引入新 CSS／更新版本。
- `web/app/reasoning.js`：旧 reasoning 展示，不能替代新工作台。
- `web/app/shell.js`：全局 shell 与 logo。

### 6.4 新测试

- `tests/contract/test_reasoning_async_api.py`
- `tests/unit/test_candidate_window.py`
- `tests/unit/test_observation_provenance.py`
- `tests/unit/test_time_assertions.py`
- `tests/unit/test_coverage_v2.py`
- `tests/unit/test_answer_gate.py`
- `tests/unit/test_reasoning_costs.py`
- `tests/unit/test_question_contract_compat.py`
- `tests/unit/test_citation_locator.py`
- `tests/unit/test_open_task_measurements.py`
- `tests/unit/test_task_graph.py`
- `tests/unit/test_run_events.py`
- `tests/unit/test_migration_v14.py`

---

## 7. 下一平台建议的接续顺序

### 第 0 步：保护工作区

- 确认仍在 `kimi/agentic-video-deep-reasoning`。
- 备份未提交和未跟踪文件。
- 不 reset、不 clean、不覆盖 prototypes 和其他 feature。
- 若换机器，先迁移完整工作区改动，而不是只克隆分支。

### 第 1 步：先修当前红色回归

- 把 `controller.py` 中错误的 `call.call_id` 改为真实字段 `call.model_call_id`。
- 搜索同类错误引用。
- 重跑第 5.3 节的 28 项测试，恢复全绿。
- 重跑 `tests/contract/test_reasoning_async_api.py`。

### 第 2 步：完成聊天页半接入

按本文件第 4.3 节逐项完成：

1. chat.html 引入 CSS 和更新 cache version。
2. deep 发送使用异步选项。
3. 202 后打开 run。
4. 消息与任务条增加工作台入口。
5. 从最近 `payload.run_id` 刷新恢复。
6. 纠错切换新 run，终态刷新会话。
7. 保留 analysis／statistics 旧行为。
8. 增加 artifacts 展示与受权内容入口。

完成后先做 `node --check`，再做真实浏览器测试。

### 第 3 步：浏览器验收

至少覆盖：

- zh/en；
- 1366 宽度和窄屏；
- 提交后立即看到受理和真实事件；
- 事件早于最终回答；
- 引用 seek 到正确时间；
- SSE 断线重连无重复事件；
- 刷新恢复同一 run；
- 取消后不再安排新付费调用，在途费用不漏账；
- 纠错保留旧回答并打开关联重查；
- 历史快照不被新回答覆盖；
- 报告固定来源版本；
- 反馈只进入审核，不自动变成真值；
- 页面和事件无 CoT、完整 prompt、本地路径或凭证。

临时服务与浏览器在交付前关闭，不遗留后台进程。

### 第 4 步：补规格偏差与生产风险

优先级建议：

1. 明确或实现活跃 run 的“有计划重查”，解决与 T185 的偏差。
2. 多副本恢复前增加原子 lease／claim。
3. 只有真实 bbox／ROI／轨迹来源时才实现 annotated_frame。
4. 接入轨迹计数、停留和 ROI 几何生产路径，不把适配器单测当生产能力。
5. 补 ImprovementRelease 审批、灰度、回滚和演练。
6. 更新 tasks.md 与 validation.md；只勾选实际实现且测试通过的项目。

### 第 5 步：全量质量门

在当前回归修复后执行：

```bash
ruff check src tests
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python -m pytest tests/integration tests/contract -q
.venv/bin/python -m pytest tests/security -q
.venv/bin/python web/tools/smoke.py
.venv/bin/python scripts/i18n_audit.py
```

014 的 5 个 ruff 问题也要处理或与对应负责人协调，不能简单忽略后宣称全仓通过。

### 第 6 步：真实效果验收

真实网关和媒体具备时再进行，且单独记录成本：

- 冻结真实数据集、模型、prompt、预算和 rubric；
- 道路与铁路开放组合；
- 无关问题、不可核实、覆盖不足与合格否定分别评分；
- 计数误差、时序误差、证据引用正确率；
- 原因／行为是否把假设误写成事实；
- 受理、首证据、部分回答、最终回答的 p50/p95；
- 调用、token、金额和取消行为；
- 至少 2 段 30–60 分钟真实视频；
- 端到端与 oracle-evidence 分列；
- 同预算对照、消融和校准；
- 报告人工评审与目标用户测试。

没有这些数据，就只能写“代码与 fixture 级验证”，不能写“准确率已保证”“失效已可预估”或“生产验收通过”。

---

## 8. 完成定义：下一平台何时才能宣称完成

至少需要同时满足：

1. 当前 3 个核心失败修复，全量自动化门通过。
2. 工作台真正接入聊天页，主旅程在浏览器通过。
3. 活跃纠错、重启恢复、取消入账和版本不可变行为与规格一致。
4. 报告、产物和引用全部回到同源证据，不存在无依据标注。
5. 权限、安全、双语、敏感信息检查通过。
6. 真实模型、真实长视频和冻结场景集形成可复现结果。
7. 指标同时报告样本量、拒答／未知、覆盖、时延和成本，而非只报一个准确率。
8. 用户反馈经审核、对照、审批和可回滚发布，不直接修改生产行为。
9. `tasks.md`、`validation.md` 和实际证据一致。

---

## 9. 一句话交接状态

**当前最准确的描述是：012 已完成目标 SDD 扩展，并实现了部分证据地基、异步运行、持久事件、快照／报告／反馈后端；前端工作台组件已写但聊天页只接了一半。当前核心定向测试为 25 过 3 失败，异步契约为 5 过，JS 语法通过，ruff 有 5 个共享工作区错误；真实界面、真实模型、真实长视频和真实准确率均未验收。**
