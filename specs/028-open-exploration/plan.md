# Implementation Plan: 开放问题自主探索（028）

**Branch**: `028-open-exploration` | **Date**: 2026-11-02 | **Spec**: [spec.md](./spec.md)

**Input**: 「用户直接问『到底有没有交通事故』，不给秒数、不要求放大；agent 自己粗看全片 → 疑点 → 精看 → 结论/不确定性」

## Summary

开放问题（事件词 + 开放问法 / `intent=analyze`）在**单视频、非报告**时，把 A3/A4 降为 A2，
并交给同一个 ReAct 取证环（`reason_code=agent_explore`）：agent 自主 `scan` 粗看 → 对可疑段
`dense_frames`/`zoom` 精看（≤3 次/轮），回答只做观察并给「有/没有/疑似 + 时间 + 看到什么 + 还看不清什么」。

技术形态是**一处判定 + 一处降档 + 一条系统提示词规则**：不新增数据表、不新增端点、不新增模型、
不改 P0–P6 骨架；复用 025 的 `payload.chat` 工具轨迹、026 的 scene policy、027 的只读工具。

## Technical Context

**Language/Version**: Python 3.11+（本机 `.venv` 实测 3.13.9）

**Primary Dependencies**: FastAPI（平台）、openjiuwen `ReActAgent`（既有封装）、既有视觉档案/网关客户端、
YOLOX 只读工具（`detect_window`/`measure_gap_window`/`read_frame_text`）、`composer` + `routing`

**Storage**: 复用既有表（`agent_runs` / `agent_steps` / `messages` / `videos.media_meta_json.scene_probe`）。
**无新表、无新迁移**；预算与窗口计数是请求内内存量（[agent_runtime.py:261-298](../../src/panoptes/agent/agent_runtime.py#L261-L298)）

**Testing**: pytest（unit / contract / integration）+ `ruff check src tests`；真实网关三问为手工验收（见 [quickstart.md](./quickstart.md)）

**Target Platform**: 本机 / on_prem 平台（Python 后端 + 零构建前端），云部署形态不变

**Project Type**: web-service（单仓：`src/panoptes/` + `web/`）

**Performance Goals**: 单次开放问题端到端 ≤60 s（实测 46–52 s，见 [validation.md:59-68](./validation.md#L59-L68)）；
取证工具 ≤3 次/轮、单窗口 ≤12 帧

**Constraints**: 只读；`tenant_id + user_id` 收窄；只允许当前会话视频；视觉失败/预算超限必须如实降级；
回答不得冒充事件定性；用户显式要求更深时必须执行（宪法 IX）

**Scale/Scope**: 判定函数 1 个、降档分支 1 处、系统提示词规则 1 条；影响 `POST /api/agent/chat`
响应里的 `ladder` / `routing.reason_code` / `answer.evidence_coverage` / `answer.tool_trace` 四组字段

## Constitution Check

*GATE: 实现前置检查；Phase 1 设计后复检（见 §Post-Design）。*

| 原则 | 本 feature 的落点 | 结论 |
|---|---|---|
| **I 证据链** | 028 不做事件定性：开放探索只产出「看过哪些窗口 + 看到了什么 + 未看时段」，事件定性仍交 A3 三元组（帧区间 + 测量值 + 原话）。平台测量与 agent 观察冲突时并列展示（[validation.md:20-27](./validation.md#L20-L27) 实测行为） | ⚠️ 行为对，口径未写进 spec（**G1**） |
| **II 免费信号先行** | 取证工具集含零 token 的 `motion_map`（`inspect_video_window` 的 mode），但规则 13 以视觉 `scan` 起步，spec/plan 未规定 L0 先行 | ⚠️ 条件通过（**G2**） |
| **III 分层模型** | `scan/dense_frames/zoom` 属语义层观察（产出描述，不产出数值结论）；数值类走 `detect_window`/`measure_gap_window`（判别式，零 token）；本 feature 不引入新的视频专有语义模型 | ✅ 通过（阶梯档位在 §Phase 0 R3 记录） |
| **IV 双语完备** | 规则 13 有 zh/en 两份（[agent_runtime.py:997-1012](../../src/panoptes/agent/agent_runtime.py#L997-L1012)）；但 A2 回答由 `compose_answer(zh=text, en=text)` 写入两字段同文（[core.py:676](../../src/panoptes/agent/core.py#L676)），英文用户实际读到中文（或反之） | ❌ 条件通过（**G3**，存量 025 路径） |
| **V 诚实降级** | 视觉失败 → `agent_observe_failed` 并回退确定性 A2；预算超限 → `budget_exceeded` 如实说明；未看时段必须列出 | ✅ 通过（有自动化缺口，见 tasks 增补） |
| **VI 对照与回归** | 助手系统提示词已版本化 `assistant@1.1` 并进 `run.replay.requires_versions`（`versions` 键集受 011 schema 约束；[agent_runtime.py:45-49](../../src/panoptes/agent/agent_runtime.py#L45-L49)）；gt_v2 不覆盖聊天提示词的替代证据见 [research.md R7](./research.md) | ⚠️ 部分关闭（G4） |
| **VII 场景包边界** | 未改 P0–P6；但事件词表 `_EVENT_TERMS`/`_OPEN_PATTERNS` 位于平台层 `agent/core.py`（[core.py:605-617](../../src/panoptes/agent/core.py#L605-L617)），属领域词汇落在平台层的边界问题 | ⚠️ 需结论（**G5**） |
| **VIII 凭证纪律** | 无新增凭证路径；沿用既有网关密钥与 `PANOPTES_MODEL_URL_ALLOWED_HOSTS` 白名单 | ✅ 通过 |
| **IX 不以档位拒绝** | 降档已抽成纯函数 `_should_downgrade_open_exploration`：`requested_ladder`（API/UI）与「深度分析/全流程/完整报告」措辞**优先于**自动降档；单测 + `handle_turn` 集成测试固定（[core.py:632-657](../../src/panoptes/agent/core.py#L632-L657)） | ✅ 已关闭（G6，2026-11-02 补口） |

### 门禁状态与关闭顺序

**Gate: CONDITIONAL — 1 项阻断（G6），5 项缺口。** G6 未关闭不得宣称 028 完成。

| 缺口 | 内容 | 关闭产物 | 建议命令 |
|---|---|---|---|
| ~~**G6**~~（已关闭） | 显式「深度分析 / API `ladder=A3`」必须不降档 | ✅ 谓词抽取 + 单测（`tests/unit/test_open_exploration_gate.py`）+ `handle_turn` 集成（`tests/integration/test_open_exploration_route.py`）；spec 增 FR-008/SC-005 | 已完成 2026-11-02 |
| **G3** | A2 回答双语单语化 | spec 增「回答双语完整」FR；composer 侧修复或登记技术债 + `limitations` 标记 | 同上 |
| **G4**（部分关闭） | 提示词版本 + 回归证据 | ✅ 版本号进 `run.replay.requires_versions`（不改 011 `versions` 键集）；⚠️ 三问的 answer/trace 仍未落盘成可重放夹具 | 剩余：tasks 增补 |
| **G2** | 免费信号先行口径 | spec/plan 声明 A2 取证环的 L0 口径（`motion_map` 全片帧差 → 再 `scan` 选窗），或写明该验收门不适用于对话观察路径及理由 | spec 补条 |
| **G5** | 领域词表位置 | 二选一：词表移入 `scenario/packs/`（对话路由词表包）或在 spec 声明「对话路由词表 ≠ 场景包领域词表」并给出单一真源 | spec 补条 |
| **G1** | 测量/观察冲突口径 | spec 增 FR「平台测量 confirmed 与观察不符时并列 + 标注来源，不由 agent 单独定性」 | spec 补条 |

## Project Structure

### Documentation (this feature)

```text
specs/028-open-exploration/
├── spec.md              # 需求（已存在）
├── plan.md              # 本文件
├── research.md          # Phase 0：R1–R7 决策
├── data-model.md        # Phase 1：实体与不变量
├── contracts/
│   └── interfaces.md    # Phase 1：/api/agent/chat 增量字段 + 工具契约
├── quickstart.md        # Phase 1：可执行验证清单
├── tasks.md             # Phase 2（$speckit-tasks 产出；本命令不写）
└── validation.md        # 真实网关三问记录
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── core.py            # _open_exploration / 降档分支 / _a2_answer_from_react / routing 组装
│   ├── planning.py        # _is_explicit_report / select_ladder（requested_ladder 已有语义）
│   ├── agent_runtime.py   # 规则 13、工具注册、eyes 预算、scene_policy、HarnessBudget
│   ├── eyes.py            # scan / dense_frames / zoom / motion_map
│   ├── eyes_tools.py      # 场景策略、窗口钳制、证据载荷
│   ├── composer.py        # compose_answer（zh/en、evidence_coverage、limitations）
│   ├── routing.py         # record(requested, level, executed, reason_code, …)
│   └── scene_guard.py     # 场景探测与缓存（videos.media_meta_json.scene_probe）
└── platform/
    ├── agent_api.py       # POST /api/agent/chat（body：text/video_ids/ladder/…）
    └── config.py          # PANOPTES_AGENT_OPEN_EXPLORATION（默认 true）

tests/
├── unit/test_scene_plan.py        # 028 现有 3 条用例（判定 / 单视频+auto / 提示词）
├── contract/test_chat_api.py      # 响应字段契约
└── integration/test_evidence_budget.py  # ≤3 次取证 + budget_exceeded 步骤落库
```

**Structure Decision**: 沿用既有单仓结构，不新增模块目录。028 的改动集中在
`agent/core.py`（判定与降档）、`agent/agent_runtime.py`（提示词与工具面）、
`platform/config.py`（开关），其余为复用。

## Phase 0：Outline & Research

产物：[research.md](./research.md)（R1 判定层归属、R2 降档而非新档、R3 提示词 vs 硬编码工具顺序、
R4 预算口径、R5 场景来源、R6 双语策略、R7 回归门替代）。所有 `NEEDS CLARIFICATION` 已消解。

## Phase 1：Design & Contracts

产物：[data-model.md](./data-model.md)（`LadderDecision` / `RoutingRecord` / `AgentChatAnswer` /
`ToolTraceItem` / `ScenarioProbe` / `EvidenceBudget` + 不变量）、
[contracts/interfaces.md](./contracts/interfaces.md)（chat 响应增量字段、工具契约、开关）、
[quickstart.md](./quickstart.md)（单测 / 契约 / 集成 / 真实网关三问 / 反例）。

## Post-Design Constitution Check

Phase 1 之后复检：I ✅、II ⚠️ G2、III ✅、IV ⚠️ G3（字段双语、回答正文仍单语）、V ✅、
VI ⚠️ G4（版本已落，回归夹具待补）、VII ⚠️ G5、VIII ✅、**IX ✅（G6 已关闭）**。
**结论：PASS-WITH-DEBT — 无阻断项**；G1/G2/G3/G5 按上表顺序继续补口，完成后重跑 `/speckit-analyze` 复核。

## 补口记录（2026-11-02，G6 + 升档提议 + 取证计划）

按 `/speckit-analyze` 的门禁顺序执行 1→2→3，全部带测试；**没有**改动 A3 的确认/队列/子进程语义。

| 项 | 改动 | 位置 |
|---|---|---|
| **1 · G6** | 降档判定抽成纯函数 `_should_downgrade_open_exploration`；`requested_ladder`（A3/A4）与显式更深措辞优先，不再被开放问题吃掉 | [core.py:632](../../src/panoptes/agent/core.py#L632-L657) + [core.py:760](../../src/panoptes/agent/core.py#L760-L769) |
| **2 · 升档提议** | A2 事件级问题且无成功任务时，`answer.suggested_next` 出一条 A3 提议（双语 + 估值 + `action=submit_full_analysis`）；`routing.escalation` 记 `proposed_level/accepted`；下一轮真走 A3 时记 `accepted=true`（读上一轮助手消息 payload，不另存状态） | [core.py:724](../../src/panoptes/agent/core.py#L724-L793)、[repo.py:1303](../../src/panoptes/platform/repo.py#L1303-L1317) |
| **3 · 取证计划** | ReAct 首轮前调用 `plan_tools` 出 `{complexity, steps}`（模型优先，失败/超时回退启发式），以"建议"注入系统提示；计划进 `payload.chat.plan`，不占取证次数；点名秒数的轮次跳过（窗口已知，共用 `query_time.explicit_seconds`） | [agent_runtime.py:969](../../src/panoptes/agent/agent_runtime.py#L969-L1060)、[config.py:204](../../src/panoptes/platform/config.py#L204-L212) |
| **4 · 提示词版本** | `assistant@1.1`，进 `run.replay.requires_versions.assistant_prompt`（`versions` 键集受 011 schema 约束，不扩展） | [agent_runtime.py:45](../../src/panoptes/agent/agent_runtime.py#L45-L49)、[run_record.py:100](../../src/panoptes/agent/run_record.py#L100-L106) |

**测试**：`tests/unit/test_open_exploration_gate.py`（4 条：降档门禁 / G6 / 升档提议 / accepted 解析）、
`tests/unit/test_react_plan.py`（6 条：计划渲染 / 模型失败回退 / 模型计划生效 / 开关 / 点名窗口不规划 / `Reply.meta` 带计划）、
`tests/integration/test_open_exploration_route.py`（3 条：显式 A3 不被降 / 降档并提议 / accepted 记录）。

**新开关**：`PANOPTES_AGENT_REACT_PLAN`（默认 `true`）——关掉后 ReAct 不做规划调用，行为回到 028 主链路。

## Complexity Tracking

| 事项 | 为什么需要 | 更简单方案为何被否 |
|---|---|---|
| 降档（A3/A4→A2）而非新增 A5 档 | 复用既有 A2 契约与前端渲染，零协议变更；档位越少越好审计 | 新增 A5 会同时改 `planning.LEVELS`、路由表、前端映射与契约测试，收益仅是一个名字 |
| 事件词表放 `agent/core.py` 而非场景包 | 这是「对话路由词表」（决定走哪条链），不是「管线领域阈值/提示词」；按会话语言无关匹配 | 放 `scenario/packs/` 会让"没有场景包"的通用对话无法判定开放问题（G5 需在 spec 明确该边界） |
| A2 回答暂为单语（zh=en 同文） | 存量 025 路径；本轮改 composer 会影响所有 A2 回答，超出 028 范围 | 静默不管 = 违反宪法 IV；因此本轮**登记技术债 + 显式标记**（G3），另开修复 |
