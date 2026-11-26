# 011 实现验证记录

**日期**: 2026-10-23  
**环境**: macOS / Python 3.13.9（`.venv`）/ SQLite 测试库  
**范围**: 统一入口、意图/档位、证据链、Pack/Recipe、预警、多视频、部署 profile、MCP/A2A、扩展  
**任务**: **137/137 已勾选**；未验证/受限项见 §5，不把“任务完成”写成“真实质量已达标”。

## 1. 代码质量与测试

| 命令 | 结果 |
|---|---|
| `ruff check src tests` | ✅ All checks passed |
| `ruff check src tests scripts eval` | ✅ All checks passed |
| `pytest tests/unit` | ✅ 453 passed, 1 skipped |
| `pytest tests/contract` | ✅ 105 passed |
| `pytest tests/integration` | ✅ 193 passed, 4 skipped |
| `pytest tests/security` | ✅ 5 passed |

**已知测试隔离问题**：同一 pytest 进程串跑 `tests/unit tests/contract tests/integration` 时，
`test_perception_pipeline.py::test_motorcycle_crash_is_confirmed_with_valid_measurement`
偶发从 confirmed 退化为 near_miss；单独跑与 integration-only 跑均通过。该用例不依赖 011
新增代码（排除 011 测试后仍可复现），但会污染“一键全跑”的结果；本记录不把它写成整包通过。
本次整包在后台并发执行时，`test_scan_task_end_to_end` 也曾在 180s 等待上限内未完成；单独重跑
通过，未改扫描管线，按资源竞争记录，不写成产品失败。

## 2. Web 与审计

| 检查 | 结果 |
|---|---|
| `python3 web/tools/smoke.py` | ✅ 17 页渲染、0 控制台报错、双语无缺翻；截图 23 张 |
| `python scripts/i18n_audit.py` | ✅ 后端 720 条 + 平台消息 85 条，missing=0 |
| `python web/tools/a11y_audit.py` | ✅ 21 个 HTML，0 个结构问题 |
| `panoptes agent ask "你好"` | ✅ A0 回答，watched_frames=0；生成 RunRecord |
| `python eval/trajectory.py --runs <var>/agent_runs` | ✅ 1 run：intent/plan/steps/replay 均记录，level=A0 |

新增页面：`dossier.html`（多视频调查：时间线/候选关联/覆盖缺口/未解释时段）。  
报告页与工作台新增 Agent 证据/Claim 抽屉；工作台新增 Agent 计划/进度卡；事件页新增写操作
提案→确认卡（导出证据/登记处置）。

### 2.1 2026-10-23 入口收敛修复（用户报告）

用户从首屏上传视频并问“视频中有多少行人”，得到的却是交通事故报告，且报告页没有 Agent 轨迹。
根因与修复：

- **根因**：首屏 `welcome.js` 与全局指令抽屉仍调用旧 `/api/conversations/{id}/messages`；
  该入口只要带视频就直接提交 P0–P6，`concern` 只作为提示词加权，完全绕过 `/api/agent/chat`
  的意图识别、档位与确认。
- **修复**：首屏、对话页、全局指令统一走 `/api/agent/chat`；UI 只保留 **Agent 一种模式**，
  删除“快速回答/深度分析”切换，改为**模型档案选择**（用户档案 + 系统档案，默认项交给服务端）；
  观察/计数问题优先于泛化的“分析”动词；**显式档位不再被意图类型拒绝**：用户要 A3/A4 就执行，
  缺对应 Recipe 时返回具体 `capability_gap`，并用 A2 抽样帧作为可执行替代，不再拿场景包默认
  事件检测顶替（宪法 1.1.0 Principle IX）。A3 确认后 RunRecord 写入 `task_id`，报告页/工作台
  可按任务反查；报告页新增 Agent 轨迹卡，旧任务如实显示“由直接提交创建，报告是场景包默认事件
  检测，不是对你提问的回答”。
- **仍未支持**：A2 只观察抽样的 ≤4 帧，不是全视频唯一人数/总量统计；A3 仍提交既有 P0–P6，
  Recipe 不驱动引擎内部阶段。旧 `/api/conversations/{id}/messages` 仍保留给显式直接提交的旧客户端，
  新 UI 不再调用。
- **回归**：新增意图优先级、显式档位不被拒绝、缺 Recipe 时返回 gap 并降级到 A2、RunRecord 按 task
  反查测试；`ruff`、unit、integration、contract 与 web smoke 全部通过。

### 2.2 A2/意图模型“零重试”修复

用户看到“视觉模型调用失败 / 资源不存在”，进一步定位到两个独立问题：

- **`max_retries=0` 等于一次都不调用**：`LLMClient._call` 的循环条件是
  `while attempt < max_retries`，因此 A2 视觉观察和 L2/L3 意图模型（都显式配 `max_retries=0`）
  根本没发出 HTTP 请求，却把空错误包装成 `model_error`。已改为 `max(1, max_retries)` 次尝试，
  并补 `test_zero_max_retries_still_makes_one_attempt`。修复后真实网关 A2 调用成功。
- **旧页面 404**：截图中的两条“资源不存在”来自修复过程中浏览器缓存的中间版本；资源版本已 bump 到
  `20261023b`，前端错误现在带上失败路径（`err.path`）。用 Playwright 在真实 18898 上复测：
  首屏选择模型 → 上传 `ai_c02_e1_v2_k1.mp4` → 提问“视频中有多少行人” → A2 回答成功，
  观察到 4 帧、4 条引用，**0 个 4xx、0 条控制台错误**；同一流程问“分析人流”得到 A0 澄清，
  不再创建事故检测任务。
- **输出截断与重复**：A2 原先 `max_tokens=420`，回答在第一帧后就被截断；已提高到 1600、超时 60s，
  并在 `finish_reason=length` 时写 `output_truncated` 降级，不把半句话当完整回答。聊天页同时不再
  同时渲染 `message.text` 与 `answer` 卡（此前同一段回答显示两遍）。
- **计数提示**：A2 对计数类问题要求“先给每帧近似数量、说明遮挡、不给全视频唯一总数，也不逐项
  复述招牌/颜色”。真实视频 `ai_c02_e1_v2_k1.mp4` 的最终回答为 4 帧约 35/34/30/28 人，完整未截断；
  覆盖声明只显示帧文件名，不再暴露服务器绝对路径。这仍是抽样观察，不是全视频计数。

## 3. 迁移对比与性能基线

### 3.1 `gt_v2` 迁移对比（T075）

`python eval/gt_compare.py` → `eval/gt_v2_migration.json`：

- 旧 traffic pack 8 个事件类型 vs 新 manifest 8 个：`missing_in_new=[]`、`type_mismatch=[]`；
- 8 个既有 `player_package.json`、7 个事件：Event v3→v4→v3 往返 **7/7 通过**（id/type/时间/状态/
  双语名/证据帧数/测量存在性）；
- 这只证明包覆盖与序列化迁移不破坏既有产物，**不评价模型召回/误报**。

### 3.2 本地确定性性能（T136）

`python eval/agent_benchmark.py --iterations 12` → `eval/agent_benchmark.json`：

| 路径 | p50 | p95 |
|---|---:|---:|
| A0 chat（含 RunRecord 写入） | 6.02 ms | 6.37 ms |
| A3 计划预览（含计划落库） | 0.92 ms | 1.19 ms |
| 能力清单 | 0.10 ms | 0.13 ms |
| Event v4 往返 ×10 | 0.17 ms | 0.36 ms |

A0 目标 ≤10s、A3 计划预览 ≤5s 均通过。**A2/A3 真实模型时延与 token 成本未测**；
`eval/agent_baseline.json` 的 `performance.model_paths.status=not_measured`。

### 3.3 冻结集

`python scripts/freeze_agent_baseline.py`：生成 `eval/agent_baseline.json`；SC-005/015/016 仍为
`false`（`gt_v2` 5 段种子不足）。`python eval/agent_harness.py` 在无回放预测时返回 `not_run`。

## 4. 分用户故事状态

| 故事 | 任务 | 说明 |
|---|---|---|
| US1 统一问答 A0–A3 | ✅ | 意图/槽位、档位、计划确认、A0 证据覆盖、A1 不可用/无结果区分、A2 视觉不可用诚实降级 |
| US2 检索 A1 | ✅ | 文本/图片/视频参数转发、范围过滤、命中落 Observation、相似≠同一目标；真实图像/视频检索质量未测 |
| US3 深度分析/证据报告 | ✅ | 证据/Claim/报告/Event v4/SSE/RunRecord；A3 仍提交既有 P0–P6，Recipe 不驱动引擎内部阶段 |
| US4 预警闭环 | ✅ | 状态机、高风险复核队列、反馈→评测候选、Webhook 脱敏 |
| US5 多视频调查 | ✅ | 时间线、外观相似候选、覆盖缺口、未解释时段、dossier UI；不做身份/责任结论 |
| US6 部署/边缘 | ✅ | 5 个 profile、离线 outbox、恢复同步、冲突保留双方证据、任务删除级联证据/Claim |
| US7 MCP/A2A | ✅ | MCP tools/resources/prompts + hash/allowlist/写确认；A2A card/message/tasks；最小实现 |
| US8 领域包 | ✅ | water_level draft、dry-run、成熟度/benchmark card/回滚、canary 灰度、扩展注册；领域词表移入 pack hooks |

## 5. 未验证 / 不得宣称

- SC-005 检索 Top-5 80%：无 100 条标注查询集；现有测试验证链路与分档，不证明召回率。
- SC-015 黄金路径 85%：无冻结任务集；`frozen_v0` 仅 5 条回归样例。
- SC-016 证据覆盖 100%：契约与 A0/A1/A2 行为测试覆盖，但没有抽样审计集。
- 真实模型网关 A3 端到端：CI 无凭证；能力 `quality` 一律 `unknown`，不得写准确率。
- D-FINE 11 类、30 段 VRU 召回、真实翻车/同车道追尾正样本：保持 008 原有缺口。
- 真实边缘节点 24 小时断网/恢复：只有 outbox/冲突合并集成测试。
- MCP/A2A 官方 SDK 互通、多副本 SSE：未做。
- `gt_v2` 迁移对比只覆盖包/序列化兼容，不是模型指标对比。
- 本地性能基线不包含 A2/A3 真实模型时延与 token 成本。

## 6. 迁移与回滚

- 迁移 v6–v12 全部为加法：计划/证据/Claim/路由/包版本/Recipe/运行记录/预警/反馈/边缘冲突/
  扩展注册/视频点位列/边缘 outbox/包 canary 列。
- 包回滚：`POST /api/agent/packs/{id}/rollback`；灰度：`POST /api/agent/packs/{id}/rollout`。
- 未确认计划无副作用；已执行动作按审计人工处理；任务删除会级联删除派生的 Observation/Claim，
  审计与运行记录保留。
