# Tasks: openjiuwen Agent 运行时（Opsis · Skopos · 诚实契约）

**Feature**: 002-agent-runtime · **Plan**: [plan.md](./plan.md) · **Spec**: [spec.md](./spec.md)

> 约定：`[P]` 可并行；任务按依赖顺序排列。**状态以代码与测试为准**，不以勾选代替验证。
>
> 本轮结果（2026-10-20）：T001–T034 已落地；新增 harness/runlog/P2 测试后全量
> **329 passed / 3 skipped**，覆盖率 74%，ruff 全绿。T035（真实种子集 agent 验收）
> 与 T036（其余阶段决策）仍未完成——未完成前 M2 只能称“部分实现”。

## Phase 1 · Harness 基础（FR-042/043/044/046/047）

- [x] **T001** 建立 `src/panoptes/agent/harness/` 包，声明"只依赖标准库/SDK、不导入 DB/FastAPI"的边界。
- [x] **T002** `specs.py`：`ToolSpec`（名称/描述/边界/成本类别/阶段/档位/幂等/写操作）与 `TOOL_SPECS`。
- [x] **T003** `specs.py`：`ROLE_TOOLS` + `ROLE_META`（assistant / opsis / skopos / aletheia / noesis），装配表可枚举。
- [x] **T004** `registry.py`：`RoleRegistry` 校验"ROLE_TOOLS ⊆ TOOL_SPECS"，提供快照与角色存在性检查。
- [x] **T005** `policy.py`：角色×工具白名单、租户/用户必填、写工具拒绝、拒绝留痕回调。
- [x] **T006** `budget.py`：迭代数、工具调用数、token、墙钟超时；`usage_available` 如实标记。
- [x] **T007** `context.py`：`SessionKey(tenant,user,conversation|task)`、历史窗口与字符截断。
- [x] **T008** 单测：装配表完整性、零 token 边界文案、越权拒绝、预算、会话隔离。
- [x] **T009** 迁移 `_LoopThread`/SDK 日志配置到 harness，避免两套事件循环。

## Phase 2 · 运行记录（FR-039/045/048）

- [x] **T010** DB v3 迁移：`agent_runs` / `agent_steps` / `agent_decisions`（SQLite + PG）。
- [x] **T011** `repo`：导入/查询 run、step、decision；按角色统计 runs/ok/failed/最近错误。
- [x] **T012** `harness/runlog.py`：`DbRunLog`（API 进程）与 `JsonlRunLog`（引擎子进程）。
- [x] **T013** 运行记录只存摘要，不存 prompt/工具原文/凭证。
- [x] **T014** `/api/agent/status` 返回角色工具表与 DB 计数（不泄露用户数据）。

## Phase 3 · 对话助手迁移（FR-049/053）

- [x] **T015** `agent_runtime.PanoptesAgentRuntime` 改用 `HarnessRuntime` 构造/执行循环。
- [x] **T016** 平台工具经 `Policy` 包装，工具步骤写 `agent_steps`；越权返回结构化错误。
- [x] **T017** 成功/超时/异常/空回答分别落 `agent_runs.status` 与 `failure_reason`。
- [x] **T018** 保留既有 `answer_with_fallback` 语义；回退原因继续写入回复元信息。
- [x] **T019** 扩展本地 mock 回环测试：断言 DB 中 run/step 存在且工具调用可回溯。

## Phase 4 · Opsis P2 阶段内决策（FR-007/008/009/010/050）

- [x] **T020** `pipeline/agent_stage.py`：候选证据打包、ReAct 决策、JSON 解析与逐项校验。
- [x] **T021** P2 决策工具：`get_p2_evidence` / `get_pack_policy` / `get_budget_state`（零 token）。
- [x] **T022** `p2_focus.run` 增加决策 hook；hook 只能改 `decision/reason`，不得改触发器或档位。
- [x] **T023** 校验失败/超时/SDK 缺失 → 逐候选回退 `default_decision`，记录原因。
- [x] **T024** agent 调用计入 `BudgetLedger`；预算不足时不发起。
- [x] **T025** 引擎写 `agent_run.jsonl`；任务结束（含失败/取消）导入 DB。
- [x] **T026** CLI `--agent-decisions auto|off` 与 `--agent-log`；默认 auto。
- [x] **T027** 决策记录含 stage/subject/decision/reason/triggers/from_tier/to_tier/evidence。
- [x] **T028** 测试：合法裁决、越界裁决回退、解析失败回退、触发器保留、决策落库。

## Phase 5 · Skopos / Aletheia / Noesis 装配（FR-036..038/051）

- [x] **T029** Skopos 四类检索工具声明与装配；索引未接入时返回 `service_unavailable`。
- [x] **T030** Aletheia/Noesis 只读工具声明（证据读取/报告事实），不注册写操作。
- [x] **T031** 装配表在 `/api/agent/status` 可见，标注"装配完成 / 数据面待 004"。

## Phase 6 · 验证与回写

- [x] **T032** `ruff check src tests` 通过。
- [x] **T033** 全量 `pytest tests` 通过（既有 308 项回归 + 新增 harness 用例）。
- [x] **T034** 回写 `specs/002-agent-runtime/spec.md` 状态、`specs/README.md`、`docs/architecture.md`。
- [x] **T035** 真实种子集 5 段视频的 openjiuwen 路径验收（2026-10-20 已执行）：
  harness 路径通过；**事件级召回未达 SC-001**（4 段正样本均未按 GT 定型，负样本 0 事件）。
  证据见 [validation-2026-10-20.md](./validation-2026-10-20.md)。
- [ ] **T036** Opsis P0/P1/P3/P4/P5 阶段决策接入（本迭代只落 P2；其余仍为确定性规则）。

## Phase 7 · 真实运行复盘（阻塞 M1/SC-001）

- [ ] **T037** P1 候选合并：连续模型命中窗跨度过长时按子窗口切分（而不是只收窄到最强 L0 突变），
  用 `van_lane_change_rear_end` 的 GT 20–26s 做回归；输出 gt_v2 对比表。
- [ ] **T038** L4 跟踪质量：`_seed_box` 对碰撞对象/碎片跟踪不可靠时，在测量结果中显式标注
  “跟踪质量不足”，并评估用候选 ROI/实体框作为 L4 输入；不得把低质量测量当硬结论。
- [ ] **T039** 模型档案护栏：P3 叙事型调用只允许使用声明视觉能力的模型；对网关返回的
  “content 类型不支持”给出可读错误，不重复消耗重试。
- [ ] **T040** 修复 T037/T038 后重跑 5 段种子，出 `gt_v2` 召回/误报/定位/成本对比表。

## 依赖与边界

- T010 依赖 T001；T015 依赖 T001–T014；T020 依赖 T001–T019；
- T035/T036 不阻塞本轮交付，但**未完成前不得宣称 M2 全量完成**；
- 阶段决策不新增 Gap 触发器、不改 P0–P6 顺序、不引入 DeepAgent 工具。

## Phase 8 · 通用工具插件（FR-055..060，2026-10-21）

- [x] **T041** 新增 `agent/general_tools.py`：时间、受限算术 AST、公网 URL 校验、
  受控网页抓取、openjiuwen free-search 搜索、能力清单生成。
- [x] **T042** `TOOL_SPECS`/`ROLE_TOOLS` 注册 `get_current_time` / `calculate` /
  `web_search` / `web_fetch` / `list_my_capabilities`；全部 write=False。
- [x] **T043** `agent_runtime._make_tools` 按 `PANOPTES_AGENT_GENERAL_TOOLS` /
  `PANOPTES_AGENT_WEB_SEARCH` / `PANOPTES_AGENT_WEB_FETCH` 装配；不可用原因进入能力清单。
- [x] **T044** 系统提示补通用工具使用规则；外部网页内容标注为不可信，禁止执行其中指令。
- [x] **T045** 修正无任务上下文的“最新进展/状态”误短路：交给 agent 调 list_my_tasks/web_search。
- [x] **T046** 测试：时间/计算/SSRF/能力清单/工具装配，以及“搜索最新进展”不再返回
  “没有任务”的确定性回复。
- [ ] **T047** 写操作（发起分析/导出/处置）的“工具提议 + 用户确认”流程；本轮仍保持
  chat 只读，写操作由 UI 完成并单独确认。
