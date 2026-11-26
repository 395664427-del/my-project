# Validation: 032 勘查循环

**Branch**: `032-analyst-agent-core` · **Last updated**: 2026-11-09（Phase A + B）

本文件按阶段记录**真实跑过什么、没跑什么、结论有多强**。纪律沿用 012/031：
单样本不说成召回率，fixture 不说成真实结论，未验证的写"未验证"。

---

## Phase A · 拆墙（T001–T017）

**结论**：已实现并通过现有回归；**尚未做质量对比**（没有 GT，也没有跑 Kill 抽样）。
可以单独发布，但对外只能说"上限变得可见可配"，不能说"看懂了更多"。

### 已跑通的验证

| 项 | 命令 / 方式 | 结果 |
|---|---|---|
| 单元测试全量 | `.venv/bin/python -m pytest tests/unit -q` | 全绿 |
| 契约测试全量 | `.venv/bin/python -m pytest tests/contract -q` | 全绿（含新增 16 条勘查契约用例） |
| 取证预算集成测试 | `.venv/bin/python -m pytest tests/integration/test_evidence_budget.py -q` | 1 passed（显式设上限 3，验证机制而非数字） |
| Lint | `ruff check src tests` | All checks passed |
| CLI 就绪语义 | `panoptes investigate --video v1 --question "…"` | 退出码 3 + 明确说"缺 `loop/cli_bridge.py`"，不假装可跑 |
| 夹具生成 | `scripts/make_long_video_fixture.sh --duration 8` | 生成成功；当前 ffmpeg 无 `drawtext`，脚本降级并**明确告知** |

### 逐项落地情况

| 任务 | 落到 | 可观察结果 |
|---|---|---|
| T001 配置项 | `platform/config.py` | 新增 12 个勘查配置 + 补上 `agent_reasoning_frames_per_window`（T017 的死旋钮） |
| T002 事件类型 | `agent/run_events.py` | 新增 10 个 `investigation_*` 类型与 22 个载荷键（不登记会被 `_safe_payload` 静默丢弃） |
| T003 包骨架 | `agent/{loop,roles,tools,jobs}`、`memory/` | 导入可用；`loop.PHASE = "032-b"` |
| T004 契约加载 | `agent/loop/schema.py` | `jsonschema` 校验 + 缓存 + `ContractError(path)`（**偏离原任务**：未手抄 pydantic，避免第二套真相，理由见模块 docstring） |
| T005 契约测试 | `tests/contract/test_investigation_schemas.py` | 16 条：副本哈希一致、metaschema、行为门禁（空证据/缺双语/缺观测标识/unknown op） |
| T006 CLI | `cli.py` | `investigate` 子命令 + `EXIT_NOT_READY=3` |
| T007 能力目录 | `capabilities/registry.py` | `agent.investigation.loop`，health 随开关与视觉档案变化；kind 新增 `agent`（**跨规格**：同步 011/029 的 catalog schema，纯加法） |
| T008 夹具 | `scripts/make_long_video_fixture.sh` | 带 drawtext 探测与降级提示；自带"非证据素材"警告 |
| T009 迁移占位 | `platform/migrations.py` | `V22_TABLES` 等空常量，**故意不接迁移器**（先记版本会导致后续补表永不执行） |
| T010 Governor | `agent/loop/governor.py` | 五轴（tokens/wall/cpu/frames/calls），`total=0` 表示不跟踪；`extend()` 留痕 |
| T011 拆 3 次墙 | `agent_runtime.py` | 上限来自 `PANOPTES_AGENT_MAX_EVIDENCE_CALLS`（默认 12）；拒绝时返回 `limit`/`tightest`/`budget` |
| T012 scan 豁免 | `eyes_tools.clamp_window(..., tool=)` | `scan(0,180)` 现在覆盖 180s；`focus(0,180)` 仍按场景上限截断（实测 8s） |
| T013 帧数参数化 | `eyes.py` + `eyes_tools` + 工具 | `max_frames`/`fps` 透传；`fps` 优先；工具签名不匹配时自动过滤 kwargs |
| T014 传历史 | `platform/agent_api.py` | `history=None` → `compact_history(conversation_history(...before_id=当前消息))`；读取失败不阻塞取证 |
| T015 boundary 上线 | `agent_runtime._wire_description` | 线上工具描述 = `description + "\nLimits: " + boundary` |
| T016 清理死代码 | `reasoning/` | 删 `hypotheses.py`/`reliability.py`；**保留 `review.py`**（先前 grep 漏了 `from ..agent.reasoning import execution, review`） |
| T017 死配置 | `platform/config.py` | `agent_reasoning_frames_per_window` 生效（实测 10 → 可覆盖为 24） |

### 期间发现、但不属于本阶段修的问题

1. **`specs/029-extension-contract/contracts/capability-catalog.schema.json` 本身不合法**：
   `$defs.entry.allOf[0].if.properties.required` 被写在 `properties` 里，draft 2020-12
   metaschema 校验会报 `['quality'] is not of type 'object', 'boolean'`。运行时加载器
   不做 metaschema 检查，所以一直没暴露。**本次只做了最小加法（kind 加 `agent`），
  没有顺手改结构**——那是 029 的回归范围。
2. **`review.py` 的误判**：说明"零引用"这类结论必须以**导入语句**为准，
   不能用模块名做词匹配（`review.reason_*` 是 i18n key）。
3. 现有 `tests/unit/test_eyes_tools.py` 与 `test_react_plan.py` 断言的是"3 次"这个
   **数字**；已改为断言**机制**（配置可覆盖、提示词带当前上限）。

### 集成套件的两个失败（**不是本次改动引入**）

| 测试 | 现象 | 判定 |
|---|---|---|
| `test_visual_retrieval_real::test_visual_search_end_to_end` | `merged_count` / `merged_windows` 不在 004 检索契约里 | **既有漂移**：`retrieval/search.py:547` 会产出这两个字段，而 `specs/004-retrieval/` 的 contract 没加；`git status specs/004-retrieval/` 为空，本次未改 |
| `test_reasoning_workbench::test_reasoning_workbench_browser_e2e` | playwright 能导入但浏览器内核缺失（`launch` 失败） | **环境问题**：系统 python3.14 装了 playwright 但没跑 `playwright install` |

两条都记在这里而不是悄悄放过：**"绿灯"必须是全部绿灯，或者每条红灯都有归属**。
004 那一条建议单独补一个 004 的契约修订；本次不动它，避免把 032 的验证面搅浑。

### 明确未验证

- 单轮取证从"36 秒"提升到"可配置"之后的**实际覆盖质量**：未跑任何真实视频对比。
- `scan` 覆盖全片时的帧密度是否足够（12 帧 / 20 分钟 ≈ 0.01 fps，只够建目录，不够判断）。
- 历史注入对多轮追问的实际收益：未做 A/B。
- 2 小时视频下的预算与投影行为：**Phase 2B 才涉及**。

---

## Phase B · 内核（T018–T032）

**结论**：五转移在**全 Null 端口**上跑通，六条不变量每步成立，状态与答案都能过契约。
**但仍不是分析能力**：`--ports null` 下所有取证都失败，输出是"取证不可用"而不是
"看到了什么"。这是有意的——先用空端口证明机器不自欺，再接真端口。

### 已跑通的验证

| 项 | 命令 / 方式 | 结果 |
|---|---|---|
| 不变量性质测试 | `pytest tests/unit/test_loop_invariants.py` | 9 passed，含 **20 组随机序列 × 6 步**，每步六条恒成立 |
| 五转移分支测试 | `pytest tests/unit/test_loop_transitions.py` | 20 passed（五道闸门 + 四态 + 证据闸门逐条） |
| 状态机契约测试 | `pytest tests/contract/test_loop_state_machine.py` | 15 passed（生命周期每步过 schema、非法迁移被拒） |
| V22 迁移 | 空库 `migrations.apply` | `to=22`，7 张 `investigation_*` 表 + `observations.thought/action/superseded_by` |
| 状态仓储 | `store.save/load` | 往返一致；**跨用户读取返回 None**（与不存在同形） |
| 端到端（null 端口） | `panoptes investigate … --print-state --ports null` | `created → running → answered`，退出码 0，每步打印状态投影 |
| Lint | `ruff check src tests` | All checks passed |

### 逐项落地情况

| 任务 | 落到 | 关键点 |
|---|---|---|
| T018 状态 | `loop/state.py` | **不可变包装**：每次变更返回新实例，所以"快照"只是保存引用，回滚零成本 |
| T019 端口 | `loop/ports.py` | `PortResult.unavailable()` 带双语原因；`NullPorts` 全部如实返回不可用 |
| T020 不变量 | `loop/invariants.py` | 六条各带 `code`，一次返回全部违反项 |
| T021 投影 | `loop/render.py` | 按配额分四段（结论/近因观测/覆盖/足迹），超限**标注 `is_projection` 并列出被压缩段**，不静默截断 |
| T022 五转移 | `loop/transitions.py` | `decide/check/answer` 纯函数；`execute` 在 `execute.py` |
| T023 执行器 | `loop/execute.py` | 唯一 I/O 点；失败自动落 `coverage.failed`；`budget_left` 随载荷带出 |
| T024 免费信号 | `transitions.decide` + `state.start` | running 前只能调 `catalog/skim/measure/track`；`coverage_ratio=0` 时**拒绝**进入 running |
| T025 四态判定 | `transitions.check` | 充分/不充分/冲突/前提不成立；不看轮次与帧数 |
| T026 快照回滚 | `loop/snapshot.py` | 校验通过才推进快照；失败回滚一次，再失败终止 |
| T027 迁移 | `platform/migrations.py` V22 | 纯加法；**先定义后接线**，避免"记了版本却没建表" |
| T028 仓储 | `loop/store.py` | 只存最新状态 + 步骤投影；步骤表**禁止回读进转移**（否则两份真相） |
| T029 契约测试 | `tests/contract/test_loop_state_machine.py` | 见上表 |
| T030 性质测试 | `tests/unit/test_loop_invariants.py` | 随机序列 + 六类定向违约（确认断言不是空的） |
| T031 分支测试 | `tests/unit/test_loop_transitions.py` | 五道闸门各自被拦 + 重复动作 + `purpose=verify` 放行 |
| T032 CLI | `loop/cli_bridge.py` | **脚本化策略**（写死两个零 token 动作），输出显式标 `policy=scripted` |

### 期间的设计修正（写进代码注释）

1. **`free_signal_passed` 必须是 `true` 才能 running**：契约里它是 const true。
   于是 `start(coverage_ratio=0)` 改为**抛错**——"没扫到任何时长"不能留一条假记录。
2. **`claims` 默认 `status=unreviewed`**：契约要求 confirmed 必须带
   `review.verdict=supported`，所以"没复核就说已确认"在 schema 层就过不去。
3. **预算不跟踪的轴用 `-1`**（不是 None、不是 0）：None 过不了契约，0 会被读成"用完"。
4. **覆盖分区必须先合并再求和**：同一段被两个原语覆盖时，原始求和会把 30s 视频算成
   60s——这正是 I1 想抓的那类"看起来很专业但自相矛盾"的错误。

### 集成套件的两个失败（**不是本次改动引入**）

| 测试 | 现象 | 判定 |
|---|---|---|
| `test_visual_retrieval_real::test_visual_search_end_to_end` | `merged_count` / `merged_windows` 不在 004 检索契约里 | **既有漂移**：`retrieval/search.py:547` 会产出这两个字段，而 `specs/004-retrieval/` 的 contract 没加；`git status specs/004-retrieval/` 为空，本次未改 |
| `test_reasoning_workbench::test_reasoning_workbench_browser_e2e` | playwright 能导入但浏览器内核缺失（`launch` 失败） | **环境问题**：系统 python3.14 装了 playwright 但没跑 `playwright install` |

两条都记在这里而不是悄悄放过：**"绿灯"必须是全部绿灯，或者每条红灯都有归属**。
004 那一条建议单独补一个 004 的契约修订；本次不动它，避免把 032 的验证面搅浑。

### 明确未验证

- **真实视觉/测量端口**（Phase C）：`focus/measure/track` 目前全部走 Null，未接
  `eyes`/`perception`。
- **模型驱动的 `decide`**（Phase D）：现在是脚本策略，模型还不参与。
- **2 小时视频**：投影逻辑有测试，但没有真实长视频压测。
- **并发与作业恢复**（US6）：`investigation_jobs` 表已建，续跑逻辑未实现。

## Phase C · 端口与端点（US1）· **完成**（T033–T047，除 T044 聊天路由）

**结论**：勘查循环**第一次真的解出了像素**。但输出仍然只是"采了 N 帧、未做语义解读"——
因为模型还没接进来。这是有意的分界：**先证明取样与记账是真的，再谈看懂。**

### 已跑通

| 项 | 命令 / 方式 | 结果 |
|---|---|---|
| 适配层测试 | `pytest tests/unit/test_loop_adapters.py` | **12 passed**（真实解码 + 缺能力如实降级 + 看过优先） |
| 真实取样端到端 | `panoptes investigate … --ports auto` | 0–5s 取样 8 帧，答案写"已看像素、未判读内容"，缺口 25s |
| 全量门 | `pytest tests/unit tests/contract` | **1570 passed, 2 skipped** |
| Lint | `ruff check src tests` | All checks passed |

### 端口现状

| 端口 | 状态 | 实现 |
|---|---|---|
| catalog | ⚠️ 降级版 | `retrieval/segment_repo` 分段索引（`free_segment_v1`），**无语义标签**，summary 明确写"这是索引不是看过画面" |
| skim | ⚠️ 有依赖 | `reasoning/locate` 打分器，返回候选窗口；无索引时透传 `index_missing` 降级 |
| scan / focus | ✅ 真实 | `agent/eyes` 取样；无模型时 `fields.interpreted=false` 且 summary 直说"未做语义解读" |
| measure | ❌ 故意留空 | 仓库现有两套测量实现（`agent_runtime` 的 bbox_gap 与 `perception.engine`），**先收敛再接线**，不写第三套 |
| track / read_text / search_speech / review | ❌ 未接 | 各自返回带具体原因的 `unavailable` |

### 本轮修掉的一个真实 bug（写进代码注释）

**看过必须优先于失败**：同一段先 `catalog` 失败、后 `focus` 真的看过时，
如果失败记录整条留着，答案会把已看过的区间又报成缺口——**账本自相矛盾**，
而且比漏报更难解释。`coverage.merge` 现在做区间切分（`subtract`），并对切分后的
区间重建条目（保留 `reason_code`/`source`），否则被整体丢弃的条目会让中间一段
既不进 failed 也不进 unknown。这条有回归测试。

### 端点已上线（T042/T043）

| 端点 | 作用 |
|---|---|
| `POST /api/investigations/estimate` | 预估帧/token/耗时 + 预算维度（"不限"前的知情确认） |
| `POST /api/investigations` | 受理并执行一次勘查，返回 `answer` + `coverage` + `budget` + **能力清单** |
| `GET /api/investigations` | 当前用户的勘查列表 |
| `GET /api/investigations/{id}` | 状态 + 覆盖 + 预算 + **逐步轨迹** |
| `GET /api/investigations/{id}/answer` | 由当前状态重新生成答案（同一闸门，无第二出口） |
| `POST /api/investigations/{id}/cancel` | 取消；**终态返回 409 且带 current_status** |

集成测试 9 条（`tests/integration/test_investigations_api.py`）覆盖：端到端答案、
覆盖平账、缺口与覆盖一致、能力清单如实、`unlimited` 需 ack、跨用户同形 404、
终态不可取消、开关关闭时 503 `capability_gap`。

### 未做（如实登记）

- **T044 聊天路由**：把开放问题在 `core.handle_turn` 里改走 loop。会触碰 A0–A4 现有
  分支，风险大于本轮收益；当前产品入口是 `/api/investigations`，前端可直接调用。
- 作业化（US6）：`POST` 是**同步执行**，响应里 `job.status=synchronous` 明示，
  不假装可续跑。

---

## 复现命令

```bash
cd <repo>
.venv/bin/python -m pytest tests/unit tests/contract -q
.venv/bin/python -m pytest tests/integration/test_evidence_budget.py -q
ruff check src tests
.venv/bin/python -m panoptes.cli investigate --video v1 --question "有没有值得看的事"
# 期望：退出码 3，并在 stderr 说明缺 agent/loop/cli_bridge.py
```
