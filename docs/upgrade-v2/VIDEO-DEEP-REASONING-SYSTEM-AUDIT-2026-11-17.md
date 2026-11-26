# 视频深度推理系统审计 · 第二版（2026-11-17）

> 日期：2026-11-17（接续 `VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md`）
> 范围：当前工作树（HEAD `bf3a179` + **319 个未提交改动**）、specs/、docs/upgrade-v2/、本地纯函数探针。
> 方法：5 路并行只读审计 + 主控直接取证；探针脚本只写 `/tmp`，仓库零修改。
> 口径：**不重跑真实付费网关**，不把 fixture / 单次演示 / 自比对 parity 当作准确率证据。
> **本文最重要的一句话**：昨天说"会调工具但不会结案"；今天要说清楚的是——**结案所需的机制几乎全部写好了，但没有接到线上，而且没有任何一把独立的尺子证明它结对了。**

---

## 0. 执行摘要

### 0.1 一句话结论

> **架构债在 11-15→11-17 两天内被大幅偿还：统一会话、类型化证据、四层复核、真实指纹、可复用证据、记忆红线全部成库；**
> **但"接线"与"测量"两件事一天内零进展，因此"视频深度推理"这个产品口径今天仍然不成立。**

昨天（11-16）的判定是"跨过了会调工具看视频的门槛，没跨过能围绕目标持续证明/否证假设并正确结案的门槛"。
今天要把这句话改写成更准确的两段式：

| 维度 | 11-16 判定 | 11-17 判定 | 依据 |
|---|---|---|---|
| **机制层**（能不能正确地跑一次调查） | M1.5（有零件、无统一核） | **M2（机制基本齐备）** | dispatch 已纯预算化；core 无 shape 分支；旧 InvestigationLoop 与 012 控制器已 fail-closed 为离线回放；043 新增 38 文件的 Session + 9 文件的 EvidenceGraph + 四层复核库 + StopPolicy |
| **接线层**（机制有没有接到用户入口） | 不存在此层 | **M1（大量"未接线"）** | 逐个核查：新能力库的生产调用者 ≈ 0（见 §2.2 接线清单 18 行） |
| **质量层**（跑出来的东西对不对，有没有人证） | M0（无独立 GT） | **M0（无独立 GT，且旧评测器已失效）** | 独立 GT = 0 条；基线 0/6；`deep_reasoning.py` 现在调已退休控制器，空转仍报 `status="measured"` |
| **可复现层**（别人 clone 下来是不是同一个系统） | 未评估 | **M0.5（最危险的一层）** | 23,069 行改动一行未提交；`specs/043`/`041` 整目录 untracked；架构指纹门因并发写入变红 |

**一句话给老板**：*我们不是"做得不够多"，我们是"做得太多但没接上，也没测过"。*

### 0.2 距离的量化（三个数字必须分开说）

昨天给了"平台与零件完成度约 55–65%，核心目标能力约 20–30%"。今天必须修正为三个互不相同的数：

| 口径 | 11-16 | 11-17 | 说明 |
|---|---:|---:|---|
| **平台/零件完成度** | 55–65% | **78–84%** | 机制债基本还清；新增 4 个包（session/evidence/providers/knowledge）+ 27k 行 session 代码 |
| **核心目标能力完成度**（通用视频深度推理真能跑对） | 20–30% | **32–38%** | 提升来自"控制面统一 + 停止契约 + 真实指纹 + 复用短路"；被"未接线 + 无 GT"严重压制 |
| **证据可信度**（能被外部检验的部分） | ~5% | **~5%（未变）** | 独立 GT 仍是 0 条；B0 评测器补上了"尺子本身有牙齿"，但尺子还没量过东西 |

**不得把 78–84% 当成"离 Claude Code 还有 16%"。** 平台完成度和目标能力完成度之间隔着的不是代码量，是**接线量与测量量**——这两项恰好是当前完全没动的两项。

### 0.3 与昨天的差异，一句话一条

- 昨天说"多个执行器并存" → **今天执行面已统一**（dispatch 纯预算投影、core 无分支、旧控制器离线化）。这是今天最大的**正面进展**。
- 昨天说"没有统一的证据充分性停止契约" → **今天有了**（`session/stop.py` StopPolicy，探针证明它在 required 问题未闭合时拒绝 `answered`）。但**默认聊天路径不会把问题标成已闭合，所以永远拿不到 `answered`**。
- 昨天说"证据命中仍重新取证" → **今天真短路了**（命中即零媒体零模型）。
- 昨天说"索引版本只是 ready/missing" → **今天是真代际哈希**。
- 昨天说"评测器会放水" → **新评测器（B0 v1 24 例 + v2 32 例）补上了，实跑 152 passed**；但**旧的四个评测器一条没改，其中一个已经空转却仍报"已测量"**。
- 昨天没说的、今天必须说的：**这 27k 行、23k 改动的架构，一个字节都没进版本库**。

---

## 1. 昨日结论逐条复核（今天的"失效清单"）

> 本节的价值在于**纠正昨天的说法**，避免两份文档互相打架。

### 1.1 昨日已失效，不要再引用（11 条）

| 昨日说法 | 今日事实 | 证据 |
|---|---|---|
| §3.1 `dispatch()` 仍先算 intent 再映射固定 ops | dispatch 已重写为**纯预算投影**，不再分类 intent、不产 ops/shape/recipe | `agent/loop/dispatch.py:1-12, 24-26, 195-216` |
| §3.1 `_tool()` 产出 `args={}`、共用 `reasons[0]` | `_tool()` 与 `reasons[0]` 已不存在 | `dispatch.py` 全文 |
| §3.1 `shape` 是 core 的执行分支依据 | core 已无 `run_plan.shape`；`del requested_ladder # compatibility input, never an execution selector` | `agent/core.py:1994`；`grep run_plan.shape` 仅命中 numpy 的 `probe.shape` |
| §3.1 ReAct 前计划器（`agent_runtime.py:1913-1955`） | 已删；`harness/runtime.py` 全文无 plan/planner/LEVEL/intent | `agent_runtime.py:3044` |
| §3.1 `loop/runtime.py` 消费 A0–A4 做循环准入 | `should_use_agent_loop` 及其 A0–A4 表**无任何生产调用者**（只剩单测） | `loop/runtime.py:171-203` + `grep` 仅命中 `tests/unit/test_agent_loop_runtime.py` |
| §3.2 没有统一的证据充分性停止契约 | 已有确定性契约 `StopPolicy`，探针证明它在 required 问题未闭合时**拒绝** `answered` | `agent/session/stop.py:30, 96-130, 453-540` |
| §3.3 `link.py` 全局有测量就补 `triggers` | link.py 已重写，**永不产 triggers**，`mechanism=False` 常量 | `agent/reasoning/link.py:1-15, 130-140` |
| §3.5 `measure_gap_window` 取窗口内所有检测对最小间隙 | 必须显式给 track_pair / entity_pair，否则返回 `target_pair_required` | `agent_runtime.py:1639-1654`；`tools/track.py:426-456` |
| §3.5 `inspect_video_window` 没有 ROI 参数 | 已有 `roi` + `coordinate_space`；`zoom` 无框直接 `roi_required`，**旧的中央 50% 裁切已删除** | `agent_runtime.py:1088-1091, 1115-1124`；`eyes.py:125-149` |
| §3.9 `search_speech` 仍标 missing | 已改为 `degraded`，接生产只读目录检索 | `tools/registry.py:42, 70-76` |
| §3.9 ASR stage 不在生产 `run_stage.STAGES` | `asr` 已进阶段表并接 `catalog/asr_stage.run_asr` | `loop/platform_tools.py:38-48, 699-740` |

### 1.2 昨日仍成立（15 条，**这是今天的债务清单**）

| 昨日说法 | 今日复核 | 关键证据 |
|---|---|---|
| §3.2 `_should_stop()` 不检查 open goals 就返回 True | **探针复现**：2 个 open 子目标 + 1 次判读 → 仍返回 True | `loop/service.py:822-839` |
| §3.2 空计划一轮结束 | **探针复现**：planner 返回空 → 只执行 1 个动作就 break；`planned=True` 在 `if subs:` 之外无条件置位，**代码注释与行为相反** | `loop/service.py:667-681, 741-744` |
| §3.2 复核不支持不打回调查 | 旧路径不打回（`apply_reviews` 只降级）；**新 Session 路径已实现 reopen+reentry** | `roles/verifier.py:642-659` vs `session/service.py:1299-1332` |
| §3.3 track/measure 无 `interpreted=True` | 仍成立；track 被提升为结构化证据但摘要为空，**measure 连计数都进不了 digest** | `loop/adapters.py:227-242, 289-295`；`service.py:783-796, 842-852` |
| §3.3 子目标修订只读 `summary_zh` | 仍成立；track/measure 的 `revise_observation` 恒为 `""` | `service.py:717-722` |
| §3.4 覆盖账本只记"碰到了多少秒" | 仍成立：`inspected` 只有 t_start/t_end/precision/fps；`validity="valid"` 是硬编码 | `loop/runtime.py:246-275` |
| §3.4 否定门只看窗口秒数 | 仍成立：`is_negative_ready` 未改；**探针复现 12 帧 zoom 骗过 101s** | `loop/coverage.py:313-325` |
| §3.4 `motion_map` 24 点、1 小时 150s 间隔 | 仍成立；`scan` 仍先按 fps 解码整段再减帧 | `eyes.py:201`；`media/frames.py:123-152` |
| §3.5 检测器 COCO-80 与工具说明"6 类"漂移 | 仍成立；网球真实验收实测检出 `sports ball` | `smallmodel/detector.py:21-41` vs `harness/specs.py:333-338` |
| §3.5 `track(entity_id=…)` 因无实体登记表拒绝 | 仍成立 | `loop/adapters.py:196-204` |
| §3.5 目标模板模块未注册成原语 | 仍成立；`PRIMITIVES` 无 `target`，生产零引用 | `tools/__init__.py:17-20`；`tools/target.py:23-25` |
| §3.5 真正姿态关键点为空 | 仍成立；`posture` 仍是框高宽比启发式 | `perception/pose.py:47-52`；`eyes.py:256-335` |
| §3.5 实例↔行为者无法关联 | 仍成立，且被 skill 明文固化 | `loop/counting.py:341`；`skills/sports_count/SKILL.md` |
| §3.8 多视频仍是 for-each + 三态合并 | 仍成立（生产）；043 的父级驱动协调器**零调用者** | `agent/investigation.py:379-395`；`agent/multi_video.py:63-67` |
| §3.9 音频未进生产闭环 | **骨架齐、证据零**：本机无 faster-whisper、无权重、`var/catalog` 不存在、0 份转写产物、检索层音频仍 400 | `retrieval/search.py:130-134` |

### 1.3 昨日没有、今天必须新增的 9 条

1. **§3.4 新的 typed 否定门在活路径恒不通过**：`CoverageCube.assess_negative` 实现了七项（含 `max_gap_s ≤ 2.0`），但 live session 的 cube 是**普通 dict 投影**，`CoverageCube.from_snapshot()` 还原后 `records=0` → `allowed=False` 恒成立。结果：**要么走旧秒数门（可被骗过），要么走新门（永不通过）**。（`session/runtime.py:394-435` vs `evidence/coverage.py:828-970`）
2. **§3.6 帧缓存键已改内容寻址，但生产仍只缓存 JPEG**：`media/frame_cache.py:74-105` 已做流式 SHA-256 + 七项指纹，但 `catalog/artifact_cache.py`（检测/跟踪/OCR/ASR/向量派生产物缓存）**零生产调用者**。
3. **§3.6 `catalog/stitch_stage.py`（跨块实体缝合）不在生产阶段表**：`loop/platform_tools.py:38-48` 的 STAGES 是 timebase/shots/detect/ocr/asr/embed，**没有 stitch**。
4. **§3.7 四层复核库写好了，但没有一条生产链调用它**：`session/review_adjudication.py::adjudicate_candidate`（要求四层全 performed 才放行）**零调用者**；`platform/investigations_api.py:1587-1610` 写 verification 记录时四层一律 `execution_status="not_performed"`。
5. **§3.8 `session/entity_tools.py` / `hypothesis_tools.py` / `question_tools.py` 全部零调用者** —— 模型**无法登记一个实体、无法声明一个假设、无法闭合一个子问题**。这是"追"这一层最大的缺口。
6. **§3.4 生产聊天路径仍不用 `gap_scan.v1` 唯一口径**：`tools/measure.py` 的唯一口径只被 `loop/adapters.py:264` 调用，而 `RealPorts` 只在已下线的 `service.py:569 _replay_once` 实例化；生产 `measure_gap_window` 仍用 `bbox_gap_pixel_heuristic`，superpod 另用 `bbox_edge_gap_v1` —— **三套间隙口径并存**。
7. **旧评测器 `deep_reasoning.py` 现在调的是已退休控制器**：`controller.py:221-227` 无委托时返回 `capability_gap`，`deep_reasoning.py:267-272` 两样都没传 → 每题 `calls=0`，**但仍写 `status="measured"`**。实测聚合：`acceptable_rate=0, refusal_rate=0.067`。
8. **`scripts/run_ablation.py:242-250` 的"无记忆"臂是硬编码 0 分**（`ordinal_correct:0, current_state_correct:0`），把"没跑"写成"跑了得 0 分"。
9. **`benchmarks/2026-11.json` 是 `model=off / max_steps=0` 的 12.8ms 延迟观测**，却放在 `benchmarks/` 目录名下，极易被当成准确率基准。

---

## 2. 今天最重要的五个发现

### 2.1 【正面】统一执行核基本建成了 —— 这是本轮唯一的大规模真实进步

昨天 §3.1 的判断是"当前是确定性 Turn 路由器 + 多个可替换执行器"。今天这条**不成立了**：

```
/api/agent/chat
   └─ core.handle_turn                         agent/core.py:1984
        ├─ 无视频 → _ordinary_turn             agent/core.py:2033
        └─ 有视频 → InvestigationSession       agent/core.py:2042, 2132-2136
                     └─ _capture_runner → _default_runner
                          └─ observe_agent → openjiuwen ReAct（唯一执行面）
```

- `dispatch` 不再是分发器，只是预算投影（`dispatch.py:195-216` 只产 `RunPlan(tools=(), outputs=..., cost_hint=budget_projection(...))`）。
- `core.py` 里 `run_plan.shape` 已彻底消失，`requested_ladder` 被显式 `del`（`:1994`）。
- 旧 `InvestigationLoop`（`loop/service.py:38-40, 403-404`）与旧 012 控制器（`reasoning/controller.py:1-9`）**已 fail-closed 为离线回放**，生产构造直接抛 `capability_gap`。
- 宪法 v1.4.0 Principle X「唯一执行循环」**在执行面上已经落地**。

**残留**：A 标签仍大面积存在于**展示层**（`agent/composer.py` 17 处按 level 塑形回答、`agent/routing.py:125, 207-230`、前端 `reasoning-workbench.js:18,69` / `evidence.js:14,25`）；`/api/agent/plans/{id}/confirm` 里的 A3/A4 确认分支是**死路径**（`planning.persist_plan` 无生产调用者）。这违反宪法 X「A0–A4 不再作为运行时概念」的**展示侧**条款，但不违反执行条款。

### 2.2 【致命】新能力大面积"未接线" —— 库建好了，模型够不着

这是今天最重要的单一发现。逐个核查"新写了的能力"有没有生产调用者：

| 新能力 | 库位置 | 生产调用者 | 状态 |
|---|---|---|---|
| 类型化 Observation | `evidence/coverage.py:63-203`、`loop/runtime.py:360-540` | **1 个**：`agent_runtime.py:705`（旧 ReAct 路径）；live session 不产 typed Observation | 🟡 半接线 |
| typed 否定门 | `evidence/coverage.py:828-970` | `session/stop.py:388` 调了，但 live cube 是 dict 投影 → `records=0` → **恒 deny** | 🔴 空转 |
| StopPolicy 停止契约 | `session/stop.py`（完整） | `session/service.py:1374` 调；但 `core.py:1600` 明确"不闭合 open question" → **永不 `answered`** | 🔴 空转 |
| 四层复核（formal/content/reasoning/independent） | `session/verify.py`（1956 行） | `session/review_adjudication.py::adjudicate_candidate` **零调用者** | 🔴 未接线 |
| **实体登记表** | `session/entity_tools.py::EntityRegistry` | 只在 `catalog/stitch_stage.py:908` 实例化 | 🔴 未接线 |
| **假设工具** | `session/hypothesis_tools.py` | **0** | 🔴 未接线 |
| **问题图工具** | `session/question_tools.py` | **0** | 🔴 未接线 |
| 异步自动 BUILD | `session/catalog.py` + `session/build.py:385-393` | `SessionCatalog` 只被**已下线**的 `loop/service.py` 使用 | 🔴 未接线 |
| 跨块实体缝合 | `catalog/stitch_stage.py` | 不在 `platform_tools.STAGES` | 🔴 未接线 |
| 派生产物缓存 | `catalog/artifact_cache.py` | **0** | 🔴 未接线 |
| 父级驱动多源协调 | `session/multisource.py`（1195 行） | `service.multisource()` 只被 `tests/integration/test_session_multisource.py` 调 | 🔴 未接线 |
| Claim 版本链 | `evidence/store.py:1108+` | 只有 `platform/investigations_api.py:1627` 与离线回放；**默认聊天不落库** | 🔴 未接线 |
| 事件/时间线台账 | `session/actions.py` | 无生产生产者 | 🔴 未接线 |
| 唯一测量口径 `gap_scan.v1` | `tools/measure.py:40-42` | 只被已下线的 `RealPorts` 调 | 🔴 未接线 |
| 跨时钟/ReID/拓扑 | `loop/camera_topology.py`（完整） | 唯一调用者是 session 层且 `topology=None` | 🔴 未接线 |
| 音频目录检索 | `loop/speech.py` | 需 ready 的 ASR artifact；`var/catalog` **不存在** | 🔴 无输入 |

**结论**：043 用 27k 行代码把"正确做法"写成了库，但**没有一条把库接到 `/api/agent/chat`**。
这解释了为什么 043 的 tasks 勾选率能到 133/169，而用户实际用起来还是"看几段、给个说法"。

**一个可判定的门禁建议**（宪法 Governance 要求"门禁可判定"）：
> 凡是 `agent/session/`、`agent/evidence/` 下的公开能力，若在 `platform/agent_api.py` 或 `agent/core.py` 的生产路径中**没有调用者**，CI 必须判红。
> 这条门禁比任何文档声明都有用。

### 2.3 【致命】独立 GT = 0，基线 0/6，旧评测器已经失效

昨天的结论"最缺的不是新功能，而是能够否定自己的独立评测"今天不但没解决，还多了一个新伤口。

**独立 GT 现状**：

| 资产 | 条数 | 来源 | 独立? |
|---|---:|---|---|
| `specs/043/eval/annotations/state-change.jsonl` | **文件不存在** | T039 未勾 | ❌ |
| `specs/043/eval/manifest.yaml` | **文件不存在** | T044 未勾 | ❌ |
| `specs/043/eval/domain-pilot/evaluation.json` | `independent_gt.case_count=0, status=MISSING` | — | ❌ |
| `specs/033/gt/manifest.json` | 16（12 条 unannotated + 2 条电影系统计数 + 2 条无音轨） | 草稿 | ❌ |
| `specs/025/gt_20.json` | 23 | **平台自己的 confirmed 报告** | ❌ |
| `eval/dr_v1.yaml` | 60（**56 条应拒答**，仅 4 条不拒答） | 未标注 | ❌ |
| `eval/investigation/questions.jsonl` | 21 | 只有 `expect`（作者对素材的假设），**无 gold 字段** | ❌ |
| `eval/seed/gt_v2.yaml` / `gt_v3.yaml` | 5 视频 / 5 事件 | 单人手写，**含 1 处未裁决冲突** | ⚠️ 仅回归 |

043 自己的协议 `eval/annotation-protocol.md:1.3` 已经把上面所有东西划为 `non_independent_regression`，并自标"**状态：待执行**"。

**基线对照 0/6**：单帧 VLM 执行器不存在（`loop/service.py` 无 `single_frame_t`；042 外部锚点 **0/41 勾选**）；`ablation-2026-11.real.json` 是 `status="blocked"`；"无记忆"臂硬编码 0 分。

**旧四评测器一条未改**（全部是 10 月版）：
- `deep_reasoning.py:358-360` 失败不进分母；`:65-68` 不拒答题无条件满分；`:107/111` 覆盖把 fine 与 index_only 混算；`:268/271` 记忆两臂都空。
- `eval_evidence_loop.py:63-67` 仍自动绑定同视频已完成任务 → **witness 回路**：平台报告 → gold → 系统读报告 → 判分。
- `eval_investigation_qa.py:246/271/292` `NOT_FOUND` 不计 failed。
- `bench.py:152-154` 捕获异常返回空预测 → 系统崩溃被折成"无事件"。

**今天唯一真正修好的东西**：B0 mutation tests。`specs/043/eval/mutations/` v1 24 例 + `mutations-v2/` 32 例，实跑 `tests/falsification` **152 passed**，报告 `registered=32, recognized=32, recognition_rate=1.0, cheat_strict_success_count=0`，replay 逐字节一致。**但它证明的是"新评测器有牙齿"，不是"视频 Agent 答得对"**（`real_model_run=false, model_quality_result=null`）。

> **如果今天必须给出"通用视频深度推理准确率"，这个仓库能给出的最诚实答案是：UNMEASURED（未测量）。**
> 可用于通用深度推理的独立 GT = **0 条**。任何以 dr_v1 60 题 / 025 27 例 / questions.jsonl 21 例 / gt_v2 5 段为分母的准确率，按 043 协议本身就只能标 `non_independent_regression`。

### 2.4 【致命】23k 行架构改动一行未提交，且并发写入把架构门打成红

```
git status --short   →  319 项（175 modified + 144 untracked）
git diff --stat      →  175 files changed, 23069 insertions(+), 4260 deletions(-)  （净增 5.4×）
```

**未跟踪（untracked）里包含**：
- `specs/043-unified-investigation-session/` 与 `specs/041-run-trace-single-source/` **整目录**
- `src/panoptes/agent/session/`（38 文件，27k 行）
- `src/panoptes/evidence/`（9 文件）
- `src/panoptes/eval/investigation/`、`src/panoptes/providers/`、`src/panoptes/knowledge/`、`src/panoptes/capabilities/providers/`

**这意味着**：AGENTS.md 里"旧 InvestigationLoop/ReasoningController 默认 fail-closed""`core.handle_turn` 对视频统一进入同一个 InvestigationSession"这两句，**描述的是工作树，不是仓库**。HEAD 上：

```
$ git show HEAD:src/panoptes/agent/core.py | grep -n 'run_plan\.shape\|legacy_deep'
1361:  and run_plan.shape not in ("observe","observe_deep","loop","multi_loop")
1403:  if run_plan.shape in ("pipeline","multi"):
1492:  elif run_plan.shape in ("observe","observe_deep","loop","multi_loop"):
1593:  legacy_codes, legacy_trace, legacy_memory) = _deep_reasoning(
$ git show HEAD:src/panoptes/agent/loop/service.py | grep OFFLINE_REPLAY_ONLY   → 空
$ git show HEAD:src/panoptes/agent/reasoning/controller.py | grep offline_replay → 空
```

**HEAD 上旧控制器仍在生产路径上跑完整四步循环，shape 分支仍在，fail-closed 不存在。**
任何人 clone 这个仓库，拿到的都是一个**行为完全不同**的系统。

**并发写入把门禁打成红**（主控实跑）：
```
tests/unit/session/test_check_session_architecture.py::test_repository_baseline_is_real_and_default_gate_passes
  assert architecture["combined_fingerprint"] == gate.combined_fingerprint(...)
  AssertionError: assert '5ad4b75f...' == '4af0e7f1...'
```
043 的架构门是**对工作树的指纹**，别的会话一改代码它就红。审计期间（09:02–09:09）还有另一个会话正在写 `investigations_api.py` 和 6 个新集成测试文件。**当前状态不可回滚、不可复现、不可审计。**

单元测试实跑：`tests/unit` 有 **2 个失败**——上条指纹门（并发写导致）、`test_memory_limit_reports_honest_failure`（沙箱内存限制未触发、超时先到，属慢机器假失败）。

### 2.5 【治理】勾选率不能当进度：全库 34 个 spec 的真实盘点

主控 + 审计用脚本统计的真实数字：

| 口径 | 数字 |
|---|---:|
| spec 目录 | 34（018–020 未立项，034–039 作废） |
| 任务总数（`- [x]`/`- [ ]`） | 2047（另有 040 的 12 项 `[~]` 部分完成） |
| 已勾 / 未勾 | **1502 / 545** |
| FR / SC 总数 | 1382 / 468 |
| **有 validation.md 的 spec** | **18 / 34** |
| 100% 勾选的 spec | **12**（其中 ≥5 个 validation 明写"未验证"） |

**同一个 spec 的三个官方数字可以互不相同**：
- 033：tasks.md 实测 **152/157**；validation.md 写 **151/157**；AGENTS.md 写 **139/157**。
- 043：tasks.md 实测 **133/169**；validation.md 头部写 **100/169**（且自称"以 tasks.md 为准"）；`specs/_registry/README.md:58` 仍写 043「**规格/计划/任务已编制，未实现**」——而 `agent/session/` 已有 38 个已实现文件。
- `agent/session/README.md` 仍写「**状态：043 G0/T006 最小骨架，未实现运行时**……没有 `runtime.py`、`service.py`、`store.py`」——而这三个文件都在。

**最有欺骗性的 5 个 spec**：

| spec | 勾选率 | 存疑原因 |
|---|---:|---|
| `016-video-agent-superpod` | 125/125 = 100% | validation.md:5 抬头就写「**未验证（not release-ready）**」 |
| `011-agentic-video-platform` | 137/137 = 100% | validation §5 列 10 条未验证；SC-005/015/016 的核心指标**没有任何评测数据** |
| `021-observe-roi-focus` | 13/13 = 100% | validation.md:47「`reasoning/observe.py`，**尚未接入**」；核心场景未接线 |
| `024-unified-react-loop` | 19/19 = 100% | validation.md:113「完整 `tests/integration` **超过 10 分钟未跑完**」 |
| `003-platform-backend` | 95/95 = 100% | **既无 validation.md，也无任何验证产物** —— 95/95 完全不可证伪 |

另外 4 个 spec（005/006/009/015）**根本没有 tasks.md**，勾选率恒 0，与工作量无关。

> **结论**：在这个仓库里，勾选率衡量的是"任务是否被打了勾"，不是"能力是否存在"。
> 可用的替代指标只有三个：**validation.md 里"已验证"节的条目数**、**SC 的 provisional 计数**、**未勾任务中"真测量 vs 文档"的比例**（033 是 2:3，043 是 21:12，032 是 60 项真代码，017 是 144 项真后端）。

---

## 3. 回答用户的原始问题：我们到底离"视频深度推理"有多远

### 3.1 用用户自己举的例子走一遍："谁偷了这个包"

用户原始诉求：**"原始的视频只能进行特征匹配，找到这个包的关键帧，但是无法进行推理，而我们的 agent 视频，可以进行场景、语义、案件等等推理，在找到关键帧之后，回看然后抽丝剥茧，一点点找到用户丢失包的关键时刻，然后寻找到小偷偷包的关键时刻。"**

把它拆成工程环节，逐环节核对今天的真实能力：

| # | 环节 | 今日状态 | 证据 |
|---|---|---|---|
| 1 | **用图片/文字找到"包"**（开放词汇指称） | 🔴 **不存在** | `tools/detect.py:60-73` 对非闭集类别名返回 `referring_expression_unavailable`；`tools/target.py` 目标模板**未注册成原语**、生产零引用 |
| 2 | **跨帧跟踪这个包**（同一性） | 🟡 有 tracklet，无跨块 | MOT tracklet 已接（`tools/track.py`）；跨块缝合 `stitch_stage.py` **不在生产阶段表**；`track(entity_id=…)` 仍因无实体登记表拒绝 |
| 3 | **建立实体时间线与状态迁移**（静止→被接触→被持有→移动→离开） | 🔴 **未接线** | `session/entity_tools.py::EntityRegistry` 只在 `catalog/stitch_stage.py:908` 实例化；`loop/inherit.py:78-80` 明确把 `entities` 列入 `NOT_INHERITED` |
| 4 | **识别交接事件**（从谁→到谁） | 🔴 **无生产者** | `session/actions.py:283` 有 `actor_entity_id` 字段，但**没有任何真实检测→actor 的生产者**；网球真实验收自认「**我没有做人体—球关联**」 |
| 5 | **因果链**（≥2 个解释 + 各自证据） | 🔴 未实现 | 旧 `link.py` 已重写永不产机制边；新的实体级因果在 live 路径不存在 |
| 6 | **每个断言一张截图** | 🟢 **有** | `crop_window` / `screenshot_bundle` / `bbox_overlay` 均 ready |
| 7 | **回看、抽丝剥茧**（多轮追查） | 🟢 **有** | ReAct 自主选窗；`dense_frames`/`zoom`/`scan`/`motion_map` 都在 |
| 8 | **复核**（另一个人真的再看一遍像素） | 🔴 **未接线** | 四层库写好（`session/verify.py` 1956 行）但 `adjudicate_candidate` **零调用者**；`investigations_api.py:1587-1610` 四层一律 `not_performed` |
| 9 | **结案**（覆盖够、替代假设处理、交付物齐） | 🔴 **拿不到 answered** | `core.py:1600` 明确"不闭合 open question" → StopPolicy 永远 `required_questions_open` |
| 10 | **说清"没看到什么"** | 🟢 **有，且做得好** | 真实演示原文：「未看：0.0–8.0s、12.0–14.0s（这部分不能当作"没有"）」 |
| 11 | **追问接续**（"那第 3 次呢？"） | 🔴 时间线被丢弃 | `loop/inherit.py:78-80` 丢 entities；ReAct 接续仍按"同视频+时长±0.5s"（`agent_runtime.py:2967-2981`），未走七项指纹 |

**结论：这条链今天是"能看 → 能测 → 不能追 → 不能归因 → 不能复核 → 不能结案"。**

用户想要的"抽丝剥茧"（环节 3–5、8–9）**恰恰是今天没做的部分**，而且做的部分（1–2、6–7、10）恰恰是传统视频分析已经在做的事。
这就是"离视频深度推理还有多远"的答案：**不是差一个功能，是差一整层对象级推理。**

### 3.2 八个能力域对位（对照 `docs/upgrade-v2/CLAUDE-CODE-FOR-VIDEO.md`）

| 域 | Claude Code 对应物 | 11-16 现状 | **11-17 现状** | 剩余缺口 |
|---|---|---|---|---|
| 1 **看** | Read / Glob | 工具齐、OCR/ASR/track 未接 | 工具更齐（ROI、measure、count、probe_scene、asr stage 都在） | 开放词汇指称；真实 ASR 无权重 |
| 2 **追** | 无（视频独有） | **无对象模型** | **库有了（EntityRegistry / InstanceLedger / ActionState / EntityTimeline），零生产接线** | ⬅ **这是最大的洞** |
| 3 **记** | CLAUDE.md / 上下文 | 只有 run 内账本 | 七项真指纹 + 复用真短路 + 负记忆人审门 + 撤回全覆盖 + 零相关过滤 | 实体时间线跨轮继承；Claim 版本链进聊天 |
| 4 **找** | Grep | 检索有、循环没接 | `skim`/`catalog` 仍 degraded；ReAct 检索工具**仍是桩**（doctor: `service_unavailable`） | 检索桩未换 |
| 5 **想** | Plan mode / todo | 半成品 | **StopPolicy 确定性契约 + reopen/reentry 已实现**（但不生效于聊天）；ReAct 前计划器已删 | 让 StopPolicy 真正能 `answered` |
| 6 **学** | 无（我们的机会） | 雏形 | 负记忆门禁化 + 冲突队列 + 撤回传播 | 真实消融曲线（硬编码 0 分要改） |
| 7 **并行** | 子代理 | for-each 旁路 | 父级驱动 `MultiSourceCoordinator` 已写好，零调用者 | 接线 + 真实多机位素材（从未有过） |
| 8 **管** | 权限与确认 | 最强项 | **仍是最强项**：证据三元组、四分区覆盖、软预算、逐步轨迹、fingerprint 门 | 唯一缺口：指纹门因并发写变红 |

**7 个域里，2/3/4/5/6/7 六个域的"库"都已就位，"接线"是共同瓶颈。**
第 2 域（追）是唯一连库都不完整的（指称 + 实体连续性 + 行为者归因三处缺失）。

### 3.3 成熟度阶梯重判

| 阶段 | 定义 | 11-16 | **11-17** | 说明 |
|---|---|---|---|---|
| M0 固定检测与报告管线 | 场景明确候选/测量/报告 | 部分成立（交通最强） | 不变 | 独立 GT 仍不足 |
| M1 工具增强的视频观察 | 模型自主抽帧/回看/放大/检测/读字 | 基本成立 | 不变，**且工具更齐** | ROI 修复、asr stage 接入 |
| M2 持续调查闭环 | 子目标、动态选工具、改判、停止、记忆、恢复 | 部分成立 | **机制成立 / 接线未成立** | 停止契约有了但拿不到 answered；实体/假设工具没接线 |
| M3 可靠的单视频深度推理 | 对象关系、状态变化、事件链、计数、反证、校准 | 未成立 | **仍接近未成立**（只多了基础设施） | 计数有口径无行为者归因；因果未实现；复核未接线 |
| M4 长时、多源、跨域联合推理 | 长视频增量、多摄像头联合、音频、跨域复用 | 孤立骨架 | 骨架更完整（catalog BUILD / stitch / multisource / asr）**但全部未接线** | 真实 30–60 分钟调查 = 0；真实多机位 = 0；真实 ASR = 0 |
| M5 Claude Code 级通用产品生态 | 任务可解、技能可扩展、质量可证、成本可控、工作可恢复 | 距离最远 | 距离仍最远 | 质量可证 = 独立 GT 0 条；技能 3 个（其中 1 个是 draft、unavailable） |

**今天最诚实的定位**：
> **一个机制齐备、纪律良好、但尚未接线且尚未被任何独立尺子量过的视频调查内核。**
> 它已经不是"一堆零件"，但也还不是"视频分析领域的 Claude Code"。

---

## 4. 还差什么：按"能不能变成用户可见能力"排序的未开发清单

> 排序原则：**能被用户看见的能力 > 能被门禁判定的不变式 > 文档与包装**。
> 这与昨天的排序不同——昨天优先"停止正确性"，今天我认为**"接线"比"再写一个库"更值钱**。

### P0：不做就不能叫"视频深度推理"（建议 2–3 周）

| # | 任务 | 现状缺口 | 验收判据（可门禁化） |
|---|---|---|---|
| P0-1 | **把 Session 的对象工具接进模型工具带** | `entity_tools` / `hypothesis_tools` / `question_tools` 零调用者 | ReAct 可见工具新增 `register_entity` / `declare_hypothesis` / `close_question` 三项，且 `ROLE_TOOLS["assistant"]` 与 `harness/specs.py` 同步 |
| P0-2 | **让 StopPolicy 能给 `answered`** | `core.py:1600` 不闭合 open question | 一次"未见异常"回答在覆盖率足够时 `status=answered`；覆盖率不足时 `status=partial/unknown` 且理由码可读 |
| P0-3 | **接线 typed 否定门** | live cube 是 dict 投影 → `records=0` 恒 deny | 用 `observation_from_frames` 产 typed Observation 进 live cube；探针：12 帧/101s 必须 `allowed=False`，202 帧@0.5fps 必须 `allowed=True` |
| P0-4 | **接线四层复核** | `adjudicate_candidate` 零调用者 | 至少 formal + content 两层在聊天路径真实执行，verification 记录 `execution_status` 不再是全 `not_performed` |
| P0-5 | **Claim 版本链进聊天** | 只有 `/api/investigations` 落 `investigation_findings` | 聊天回答的每个 Claim 可按 revision/as_of 回放；撤回能传播到后续回答 |
| P0-6 | **旧评测器停用或修复** | `deep_reasoning.py` 空转仍报 `measured` | 旧评测器全部改为 `status="retired"` 或接入新链；**任何评测器在 0 次模型调用时不得写 `measured`**；`run_ablation.py` 的无记忆臂硬编码 0 分必须改成 `blocked(not_run)` |
| P0-7 | **提交 + 分支隔离** | 23k 行未提交；指纹门变红 | 043/041 与 4 个新包分批提交；`scripts/check_session_architecture.py` 指纹门在 CI 对**提交树**而非工作树生效 |
| P0-8 | **"可完成性"三阻断**（见 §9.2） | ①首轮重复两个 required 开放问题；②没有问题关闭路径；③默认路径不产 EvidenceGraph → `answered` 不可达 | 一个简单视觉问题能 `answered`；一个假前提能合理拒答；一个无解问题必须 `partial` 而非永远 `investigating`；首轮不得出现两个 required 节点 |
| **P0-8b** | **第四道门（2026-11-17 实现中实测确认）** | `EvidenceGraph.add_claim` 要求 `citation.content_support=="supported"` 才允许正文 Claim，且复核层须 `execution_status=="performed"` 且内容层真读过像素 → **"默认路径能合法 `answered`"是 T171+T172 的联合出口，单做 T171 达不到** | T172 完成后正文 Claim 才可进正文 → 必需子问题才可闭合 → 停止门才可能返回 `answered`。T171 单独完成时的诚实终态是 `unknown`/`partial` 且原因码精确（`body_claim_missing`），**不是**虚假的完整回答 |
| P0-9 | **复用必须按证据等级过滤** | `indexed` 被算作可复用成功分区，`indexed-only` 覆盖可能被当成语义问题已解决 | 复用扣减必须要求 `inspected` + `semantic_status=succeeded` + 与当前 Claim 类型/evidence policy 相容；`catalog/incremental.py` 增加分区白名单参数并补反例测试 |

### P1：不做就还不能跨域（建议 1–3 个月）

| # | 任务 | 现状缺口 | 验收判据 |
|---|---|---|---|
| P1-1 | **开放词汇指称**（"左边那个包"） | `referring_expression_unavailable` | `tools/detect.py` 支持文本/图片指称，或接 `providers/` 里声明的 `REFERRING_OPEN_VOCABULARY` provider |
| P1-2 | **实体跨块连续性接生产** | `stitch_stage` 不在 STAGES | STAGES 增 `stitch`；跨 120s 块的目标可被连续引用；断链有反例测试 |
| P1-3 | **实例↔行为者归因** | `direction_only_no_actor` | `count_instances` 能输出 `actor_candidate_ids`；网球案例能给"谁打了几下"或明确 `capability_gap` |
| P1-4 | **唯一测量口径收口** | 三套 gap 口径并存 | 生产路径全部走 `gap_scan.v1`；`scripts/` 扫描禁止 `bbox_gap_pixel_heuristic`/`bbox_edge_gap_v1` 出现在生产链 |
| P1-5 | **多源联合接线** | `MultiSourceCoordinator` 零调用者 | A4 生产入口走父级协调器；父级能根据 A 路证据决定 B 路下一看哪里 |
| P1-6 | **真实多机位素材** | 从未有过（现有的是同一素材两个副本，SHA-256 相同） | ≥10 个非副本多机位任务；跨源时钟偏移与 ReID 候选有标注 |
| P1-7 | **长视频 30–60 分钟真实调查** | 0 | ≥10 个真实任务；BUILD 与 QUERY 成本分报；取消/恢复可用 |
| P1-8 | **独立 GT 首批** | 0 条 | T039 20 例状态变化/关系/重复动作 + T044 54 例双标 adjudicate，冻结 v2 40dev/40test |
| P1-9 | **真实 ASR** | 无 faster-whisper、无权重、0 产物 | ≥5 段真实有音轨素材；词级时间戳；音视关联 |
| P1-10 | **cutover** | T063/T064 未做 | 聊天与后台作业共享 Session ID；shadow→canary→session-only；旧 `/api/agent/...` 计划/快照/取消路由下线 |

### P2：做完 P0/P1 才有意义（3–6 个月）

- 实体时间线跨轮继承（`inherit.py` 不再丢 `entities`）。
- 参照式异常检测（拿别的视频找这个视频的 bug）——三个已有工具的组合，只差 L3 素材库与 `measure` 接线。
- 领域复制：交通报告收编为 certified compound skill（043 T145）；一个非交通时序关系领域试点（T148，**不得新建 pipeline/Planner**）。
- `017` 在线值守（144 项真后端）——**在离线调查稳定前不要开**。
- 医疗/公共治安——**最后做**，且需要专用数据、风险边界、人审 SOP 与合规评估。

### 明确不该做的（继续执行昨天的"停止清单"）

1. 暂停新增场景包、专用 `*_pipeline.py`、新 Planner、新 run store、同主题 spec。
2. 暂停用勾选率、FR 数量、测试数量衡量"像不像 Claude Code"（本报告 §2.5 已给出反例）。
3. 暂停把 parity 当准确率：`parity-2026-11-15-v3.json` 的九个硬比较维度里**没有一条是"答案是否正确"**，它是"改造前 vs 改造后同路径自比对"。
4. 暂停把声明式 Pack 安装成功说成新行业可运行。
5. 暂停用同一模型的第二次口头回答充当独立视觉验证。
6. **暂停把"库写好了"说成"能力有了"**——今天新增的一条红线，18 行接线清单就是它的度量。
7. 暂停医疗、跨机位身份确认、实时告警等高风险能力承诺。

---

## 5. 评测体系：先能证明自己错（今天的状态与最小动作）

### 5.1 已经做对的（B0 mutation tests）

- 资产：`specs/043/eval/mutations/`（v1 24 例）+ `mutations-v2/`（v2 32 例）；`src/panoptes/eval/investigation/mutations.py`；`tests/falsification/test_investigation_b0.py`。
- 实跑：`pytest tests/falsification/ -q` → **152 passed**；报告 `registered=32, recognized=32, cheat_strict_success_count=0`；replay 逐字节一致。
- 覆盖了昨天点名的 9 个作弊臂：always_abstain / wrong_time / correct_text_empty_evidence / cross_tenant_citation / local_zoom_global_negative / vlm_failure_after_decode / single_case_timeout / wrong_unapproved_memory / index_generation_change，另加 self_witness_leak（整次运行 fail_closed）、missing_prediction（分母保留）、zero_denominator（null）。

**这是本轮唯一"质量基础设施"的真实增量。** 它把"评测器放水"这条昨日最严重的指控变成了可执行的回归。

### 5.2 还必须做的（最小可行基准）

昨天 §7.1 的方案仍然成立，且**必须先于任何新功能**：

- **20 个时间定位/状态变化任务**、**20 个对象关系/持有交接任务**、**20 个重复动作与行为者归因任务**、**20 个假前提/硬负/遮挡/镜头运动/多实例任务**、**10 个 30–60 分钟长视频任务**、**10 个真正多机位任务**。
- 每项含：源视频与内容 hash、独立匿名实体 ID、关键区间、状态迁移、可接受答案、不可接受答案、必须引用的证据、常见替代解释、**标注者与复核者**。关键样本双人标注并 adjudicate；按源视频/场景切分 dev/test。
- 六个简单基线必须真跑：**单帧 VLM / 均匀抽帧+同 VLM / 固定窗口 / 无记忆 / 无索引 / 无复核**。统一 Agent 若不能在同模型同预算下稳定超过它们，就不能证明复杂控制面有价值。
- **结果必须分七类**：完整正确 / 部分正确 / 合理拒答 / 错误拒答 / 错误答案 / 错误确认 / 证据对但推理错。**合理拒答不能等同推理成功**；网球案例应记为"运动类型正确、部分窗口有效、球员级计数未解决且诚实暴露"，而不是用"诚实"掩盖未完成。
- 一切失败、超时、路由错误**必须留在分母**；报告 `correct+valid / correct+invalid / incorrect+valid / failed` 四类。

### 5.3 一条必须先修的评测器缺陷

`deep_reasoning.py` 调已退休控制器 → 空转 → 仍写 `status="measured"`。
**门禁**：任何评测器在 `model_calls == 0` 时**不得**输出 `measured`/`passed`；必须输出 `blocked(no_model_call)`。
这条不修，后面所有评测数字都不可信。

---

## 6. 工程治理与可复现性（今天最紧急的工程债）

### 6.1 立即动作（本周内）

| # | 动作 | 理由 |
|---|---|---|
| G-1 | **把 043/041 + 4 个新包分 6–8 个主题提交**（按 agent/session、evidence、eval/investigation、providers、capabilities、specs 分开） | 23k 行单点不可回滚；AGENTS.md 已明写"不要 `git add -A`" |
| G-2 | **指纹门改为对提交树生效**（`git stash` 或 `git archive` 副本），并在 CI 跑 | 当前门禁被并发写打成红，且无法区分"真回归"与"别人在改" |
| G-3 | **建立并发写入隔离**：每个开发会话用独立 worktree/分支 | 今天 09:02–09:09 有另一个会话在写 `investigations_api.py` 与 6 个集成测试文件，审计结论随时会过期 |
| G-4 | **三处文档漂移立即对齐**：033（152/151/139 → 唯一数）、043（133 vs 100 vs "未实现"）、`agent/session/README.md`（"未实现运行时"） | 这类漂移已经让"已实现/未实现"无法判定 |
| G-5 | **修 `scripts/run_ablation.py` 的硬编码 0 分** | 把"没跑"写成"跑了得 0 分"是评测纪律事故 |
| G-6 | **把 `benchmarks/2026-11.json` 改名**（如 `latency-only-model-off-2026-11.json`） | 放在 `benchmarks/` 下极易被当成准确率基准 |
| G-7 | **清理 A 标签展示残留**（`composer.py` 17 处、`routing.py`、前端 4 处文案） | 宪法 X「A0–A4 不再作为运行时概念」的展示侧条款；用户看到"A2 单轮回答"会以为系统内部还在分档 |

### 6.2 一条新增的门禁（宪法 Governance「门禁可判定」要求）

> **接线门禁**：凡 `agent/session/`、`agent/evidence/`、`agent/eval/investigation/` 的公开能力，
> 若无 `platform/agent_api.py` / `agent/core.py` 生产路径调用者，CI 判红并列出缺口清单。
>
> 配套：**能力声明数 == 生产调用者数**（复用 029 的"声明数 == handler 数"思路，但这次查的是生产接线而不是 registry）。

今天这条门禁会直接报出 18 项未接线能力——**这是当前最有用的一条自动化**。

---

## 7. 时间与资源估计（工程判断，非承诺）

假设 4–6 人核心团队（Agent 后端、CV、数据评测、前端/产品），且**冻结新功能、先接线后测量**：

| 目标 | 11-16 估计 | **11-17 估计** | 退出条件 |
|---|---:|---:|---|
| **接线 + 可复现**（P0-1..P0-7 + G-1..G-7） | 4–8 周 | **2–3 周**（机制已在，难的是接与提交，不是写） | 18 项接线归零；StopPolicy 能 answered；typed 否定门生效；指纹门绿；提交树可 clone 即跑 |
| **首批独立尺子** | 并行 4–8 周 | **3–5 周**（B0 已就位，缺的是标注人力） | 20+54 例 GT 冻结；六个基线真跑；旧评测器退役 |
| **可信单视频调查**（三类题型真达标） | 3–6 个月 | **2–4 个月**（比昨天乐观，因为机制债已还） | 状态变化/对象关系/重复动作三题型真实超基线；成本可复现 |
| **长视频 + 多源 + 音频** | 6–12 个月 | **4–9 个月** | 真实 30–60 分钟；非副本多机位；ASR 真产物；恢复与增量复用 |
| **跨行业技能生态** | 12–24 个月 | 10–18 个月 | 每领域独立 GT、Provider/Skill 可复制、灰度/回滚/人审成熟 |

**若只有 1–2 人**：把 P0 与 G 做完（约 6–8 周）就停，不要碰 P1/P2。
**一个判断**：今天最大的杠杆不是再写一个包，而是**把 18 项接线做完 + 提交 + 采 20 例 GT**。这三件事加起来大约 4–6 人周，但会让"通用视频深度推理"第一次同时具备**机制、质量与可复现**三样东西。

---

## 8. 最终裁决

### 8.1 当前最准确的对外表述（11-17 版，替换 11-16 版）

> **平台已经具备"模型自主调用视频取证工具 + 统一调查会话 + 类型化证据 + 严格停止/降级/审计纪律"的完整机制底座；
> 机制尚未全部接入线上产品入口，且通用视频深度推理的质量目前没有任何独立标尺可以证明。**
> 定位是"结构已就位、接线未完成、质量未测量"。

### 8.2 不应该使用的表述（11-16 的五条全部继续禁止，另加三条）

- "已经是视频分析领域的 Claude Code"；
- "能围绕任意视频做通用深度推理"；
- "多视频/长视频/电影理解已经验证"；
- "装一个场景包就能进入新行业"；
- "真实网球、多视频副本或 fixture 已证明通用准确率"；
- **（新）"统一会话/四层复核/跨块缝合/多源协调已经实现"** —— 库实现了，**接线没有**；
- **（新）"parity hard_diff=0 证明了改造正确"** —— parity 比的是"改造前 vs 改造后同路径产物"，九维里没有一条是"答案是否正确"；
- **（新）"勾选率 133/169 说明 043 快完成了"** —— 36 项未勾里有 21 项是真实质量/生产工作，而 133 项已勾里大部分是机制。

### 8.3 最重要的一条建议（与昨天不同）

昨天：**"不要先继续加能力，先让系统能够正确停止、正确引用、正确复用、正确承认自己错。"**
今天：**"正确停止、正确引用、正确复用、正确承认自己错"这四件事的机制已经写好了。**
**今天要做的是把它们接上线、提交进版本库、然后用一把自己造的尺子量一遍。**
**不要再开新包。**

如果只能做一个工程动作：**给 `agent/session/` 与 `agent/evidence/` 的每个公开能力补上生产调用者，并在 CI 上把"无调用者"判红。**
如果只能做一个管理动作：**本周把 23k 行改动提交、分支隔离、指纹门修绿——否则连"我们现在是什么样"都无法复现。**
如果只能做一件事来回答用户：**采 20 例带独立人工标注的"谁拿了什么"类任务，并同时跑六个简单基线。**

---

## 9. 交叉复核：与 Kimi K3.1 Pro 独立建议的合并结论（2026-11-17 晚）

> 本节是对另一份独立审计（Kimi K3.1 Pro）的逐条复核。两份报告在**主判断上独立收敛**——
> "机制齐、接线未做、质量未测"——这是收敛证据，不是互相抄。
> 本节记录：**Kimi 补上了我漏掉的两条真发现**、**我补上了 Kimi 漏掉的三条**，以及**一处必须纠正的表述**。

### 9.1 Kimi 补上的两条真发现（我原报告没有，已采纳并升级为 P0）

**(1) "可完成性"三阻断——这是比"接线清单"更锐利的 P0 表述。**

我原报告把"StopPolicy 永远拿不到 `answered`"写成 §2.2 接线清单里的一行；Kimi 把它提炼成**可完成性（completability）**问题，并拆成三个**互相独立**的阻断。逐条复核**全部成立**：

| 阻断 | 复核结果 | 证据 |
|---|---|---|
| ① **首轮生成两个 required 开放问题** | ✅ 成立 | `core.py:2141-2151` `service.create(..., question_graph=_session_graph(contract))` 先建 `q_turn_1`；`core.py:2153-2157` 又重算 contract；`core.py:2170-2171` `service.turn(..., question_graph=_session_graph(contract, current=current))`，而 `_session_graph`（`core.py:1528-1540`）**保留全部旧节点并追加**一个新 `required + investigating` 节点 → `q_turn_2` |
| ② **没有问题关闭路径** | ✅ 成立 | `core.py:1600` 注释 `# Attach evidence without closing the open question or pre-binding completion.`；`core.py:2072-2075` `_default_runner` 只回 legacy coverage 更新，**不回 Question 状态迁移** |
| ③ **默认路径不产 EvidenceGraph** | ✅ 成立 | `core.py:2072-2075` 返回的 `SessionTurnResult` 只有 `updates`；`stop.py:528-553` 对 `evidence_graph=None` 加 `evidence_graph_empty` + `body_claim_missing` → `status=unknown` |

Kimi 的关键补充是：**即使 `observe_agent` 返回 `ok=True`，默认链路的终态仍是 `degraded` / `stop_status=unknown`**。
这句话比我原来的"StopPolicy 拿不到 answered"强得多——**默认链路是"结构上不可能完成"，不是"证据不足"。**
已升级为本报告 **P0-8**。

**(2) 复用语义风险：`indexed` 被当作可复用成功分区——我原报告完全漏了这条。**

复核**成立，且比 Kimi 说的更严重**（Kimi 说"会产生危险"，实际是**今天就有活端点可达**）：

```python
# src/panoptes/catalog/incremental.py:33
_SUCCESS_PARTITIONS = frozenset({"inspected", "measured", "sampled", "indexed"})
```

复用扣减（`incremental.py:663-680`）只检查三件事：**分区 ∈ 成功集**、**指纹绑定匹配**、**时间窗相交**。
它**不检查**：
- 该分区是不是 `inspected`（**只是"建了索引"，没有任何语义判读**）；
- `semantic_status` 是否 `succeeded`；
- 该分区是否满足当前 **Claim 类型的 evidence policy**。

**可达性已验证**：`POST /api/investigation-sessions/{id}/long-video/query`（`platform/investigations_api.py:1934-1956`，路由注册于 `:1978` 附近）是**活端点**，直接走 `catalog.query()` → `CatalogIncremental` → 上述扣减逻辑。

**这正是用户原始诉求的反面**：用户说"特征匹配不等于理解"，而这里 `indexed`（特征/索引级覆盖）会**被当成语义问题已经解决**，从而扣减掉真正需要做的视觉观察。
已升级为本报告 **P0-9**。

### 9.2 我补上、Kimi 漏掉的三条

**(1) Kimi 的 §1 表格把"工作树状态"当成了"仓库状态"。**
Kimi 写"旧 ReasoningController、InvestigationLoop 默认 fail-closed"——这只在**未提交工作树**成立。HEAD 上：

```
$ git show HEAD:src/panoptes/agent/core.py | grep -n 'run_plan\.shape\|legacy_deep'
1361 / 1403 / 1492: run_plan.shape 分支仍在
1593: legacy_codes, legacy_trace, legacy_memory) = _deep_reasoning(
$ git show HEAD:src/panoptes/agent/loop/service.py | grep OFFLINE_REPLAY_ONLY        → 空
$ git show HEAD:src/panoptes/agent/reasoning/controller.py | grep offline_replay    → 空
```

**HEAD 上旧控制器仍在生产路径跑完整四步循环。** Kimi 在 §9 Phase 0 正确地要求"固化一个可复现检查点"，但**没有意识到它自己 §1 的结论只对工作树成立**——这恰恰是"不可复现"的直接后果。

**(2) Kimi 漏了架构指纹门现在就是红的。**
主控实跑：
```
tests/unit/session/test_check_session_architecture.py::test_repository_baseline_is_real_and_default_gate_passes
  AssertionError: assert '5ad4b75f36cf…' == '4af0e7f1d49d…'
```
043 用来证明"架构没被改坏"的**唯一**门禁，**当前是失败的**——因为别的会话在并发写工作树。
Kimi 说"冻结工作树"，但不知道**冻结之前先要知道它已经漂了**。

**(3) Kimi 的"未开发完"清单只覆盖 043，漏了真正的地基债。**
Kimi 列了 043 的 36 项未勾 + 8 个不存在文件（这部分我复核**全部成立**），但没有覆盖：
- **032 还有 60 项未勾，且全是真代码**（复核闸门 / 记忆 / 预算治理 / 作业恢复四组）——它是整条链的地基；
- **017 有 144 项未勾**（后端一行未写）；
- **042 是 0/41** 的纯规格；
- **12 个 spec 勾选率 100% 但 validation 明写"未验证"**（016 抬头就写 not release-ready）；
- **同一个 spec 的三个官方数字互不相同**（033：152/151/139；043：133/100/"未实现"）；
- **4 个 spec 根本没有 tasks.md**（005/006/009/015），勾选率恒 0。

### 9.3 Kimi 漏掉的两个"评测器在放水"的活实例

Kimi 的 §8 说了"不能说明"清单，但**没有提到两个当前正在发生的放水**：
- `src/panoptes/eval/deep_reasoning.py` 现在调的是**已退休控制器** → 每题 `model_calls=0`、`status=capability_gap`，**但仍写 `status="measured"`**（实跑聚合：`acceptable_rate=0, refusal_rate=0.067`）。这个评测器现在**测不到任何东西却报告"已测量"**。
- `scripts/run_ablation.py:242-250` 的"无记忆"臂是**硬编码 0 分**（`ordinal_correct:0, current_state_correct:0`），把"没跑"写成"跑了得 0 分"。

### 9.4 Kimi 的一个统计论点——我采纳

> 当前 `test_general_30` 只能作为 pilot。若希望证明"错误确认率 ≤5%"，即使 30 个测试里 0 个错误确认，单侧 95% 上界仍约为 **9.5%**。

复核**成立**（n=30、0 错误 → 单侧上界 `1-0.05^(1/30) ≈ 9.5%`），且 `specs/043/checklists/evaluator-trust.md:144` 自己也写着"明确 n=30 小样本"。
**结论：n=30 在统计上不可能支撑"错误确认率 ≤5%"这个声明。** 正式声明至少要扩到 **60 个独立 source groups**，且既看点估计也看 CI 上界。这一条我原报告没有，是 Kimi 的有效增量。

### 9.5 合并后的唯一行动清单（两份报告去重后的差集）

两份报告的 P0 并集（已全部并入本报告 §4 P0 表）：

| 来源 | 条目 |
|---|---|
| Kimi → 本报告 **P0-8** | 可完成性三阻断（重复 required 节点 / 无问题关闭路径 / 无 EvidenceGraph） |
| Kimi → 本报告 **P0-9** | 复用必须按证据等级过滤（`indexed` 不得满足语义缺口） |
| Kimi（并入 P0-6） | REAL_RUN 入口 `scripts/run_parity_real_run.py` / `run_unified_parity_attempt.py` 目前是 `blocked_real_run_result(gate); return 4` 的**门禁骨架，不是执行器** |
| 本报告 **P0-1..P0-5** | 对象/假设/问题工具接线、StopPolicy 可 answered、typed 否定门、四层复核、Claim 版本链 |
| 本报告 **P0-6** | 旧评测器退役 + 硬编码 0 分 + `0 次调用不得写 measured` |
| 本报告 **P0-7** | 提交 + 分支隔离 + 指纹门对提交树生效 |

**两份报告都不主张的（说明这是共识）：不要开新场景包、不要写新 Planner、不要加新 schema。**
Kimi 那句"**你们当前最缺的不是'不能错误回答'的门，而是在这套严格门禁下，仍然能够正确完成一次调查的能力**"——这句话与本报告 §0.1 的结论是同一件事的两种说法，我完全采纳，并把它作为整个 P0 阶段的一句话目标。

---

## 11. 2026-11-17 实施记录：S1 → S2 → S3 已落地

> 本节记录 `/speckit-implement` 在本轮实际完成的三个步骤。**结论先行**：三步都落地、门禁全绿、
> 但**"默认路径能合法 `answered`" 尚未达成**——实现过程中发现这是 **T171 + T172 的联合出口**。

| 步 | 任务 | commit | 落地内容 | 状态 |
|---|---|---|---|---|
| **S1** | T176 | `3e82b04` | `scripts/check_session_status.py`（状态行由 checkbox 派生，`--check` 判漂移、`--write` 自愈并保留尾部手写上下文）；架构指纹改对**提交树**计算（并发写不再把门禁打红）；追溯门复用同一正则；plan/registry 同步；认领 T177/T178/T179 | ✅ |
| **S2** | T170 | `3c0e07c` | 唯一生产组合根 `build_session_turn_runner`；模型解析/端点/工具/预算抽成共享 `_prepare`（两条执行面不再各说各话）；`SessionTurnResult.harness` 保住答案投影；`_default_runner` 删除单视频 legacy ReAct → 显式 `capability_gap`；多视频 for-each 保留为显式旁路 | ✅ |
| **S4** | T180（T172 的一半） | `09a0450` | 内容复核裁判真的看像素；有帧走多模态、无内容显式失败、成本记真实帧数 | ✅ |
| **S5** | T181（T172 的另一半） | 本次 | 「工具→会话」类型化覆盖契约：真实工具发出 041 形状的 coverage_delta；覆盖绑定本次调查与子问题；会话还原 typed CoverageObservation 与源观测；会话 schema 增 `records`/`source_observations` | ✅ |
| **S3** | T171 | `458edd1` | `_session_graph` 改为**复用**开放的 required 节点（首轮不再两个 required）；新增 `agent/session/graph_builder.py` 产出**真实** typed EvidenceGraph（Observation→Citation→Claim→四层复核记录）；041 观测信封补 `tool_invocation_id` 使 typed Observation 可还原 | ✅（部分，见下） |

### 11.1 实施中确认的关键依赖（本报告新增结论）

> **`answered` 不是 T171 一项能打开的。**

实现 S3 时实测到 `EvidenceGraph.add_claim` 的契约：**正文 Claim 必须同时满足**
`citation.content_support == "supported"`、复核层 `execution_status == "performed"`、
且内容层**真的读过像素**（`stop.py:603-650` 的 `verification_not_performed` /
`content_read_required` 分支）。因此：

```
T171（证据图 + Claim + 子问题闭合） ──┐
                                     ├──► 默认路径可合法 answered
T172（已执行的内容复核）           ──┘
```

T171 单独完成时，默认路径的**诚实终态**是 `unknown`/`partial` 且原因码精确
（`body_claim_missing` / `verification_not_performed`），**而不是**虚假的完整回答。
这比原来"笼统 unknown + 没有图"前进了一大步（现在能说清缺什么），但**不等于**已能结案。

### 11.3 T172 实施中发现的两条硬事实（2026-11-17 追加）

实施 T172 时拿到运行时证据，补两条此前只有"代码看起来不对"级别的事实：

**① 会话路径的类型化覆盖**根本没有生产者**——不是投影有损**（已由 **T181** 修复）。**
`agent_runtime.py:376` 只 `clean.pop("session_coverage_delta", ())`，全仓**没有任何工具产出它**。
实测一次真实会话轮次后的工作集立方体：

```
cube keys: [as_of, coverage_cube_id, failed_history, investigation_id,
            negative_assessments, observation_ids, partitions, revision]
partitions: {failed:0, indexed:0, inspected:0, measured:0, sampled:2, unknown:0}
records: 0        source_observations: 0
CoverageCube.from_snapshot(cube).records == 0
```

⇒ `StopPolicy` 的**权威立方体**在任何会话轮次后都是空的，
`CoverageCube.assess_negative` 读不到任何 `CoverageObservation`，
**强否定门在活路径上是盲的**（不是"可能被绕过"，是"永远看不到数据"）。
这比昨日审计写的"live cube 是普通 dict 投影导致恒 deny"更严重一档：
**需要先建立"工具 → 会话"���类型化覆盖契约**（帧点/空洞/ROI/模态/方法/问题/有效性 +
调查·调用·轮次身份），才能谈否定门接线。

**② 内容复核的裁判此前是纯文本，却把内容层记成 `performed`。**
`verifier_judge.build_judge` 原来只调 `client.call_text(...)`、成本条目 `image_count=0`，
而 `stop.py` 的内容层只检查"有没有 verification 记录"，不检查"有没有真的读过像素"。
已由 **T180** 修复：裁判从复核上下文的实际读取取帧，有帧走 `call_vision`、
只有文本走 `call_text`、**读不到任何内容则显式失败**（`reviewer_content_not_readable`），
成本条目记录真实帧数。

### 11.3 外部锚点冒烟抓出的三个 P0（2026-11-17 下午）

用 MINERVA 锚点做**第一次真实网关端到端**时暴露的：**真实模型下每一次工具调用都被拒绝**，
Agent 一个画面都看不到，答案只剩"未看/未细看区间"。**fixture 式的假 ReAct 永远测不到这类缺陷**——
假替身总是给出形状完美的参数。

| # | 缺陷 | 暴露方式 | 修法 |
|---|---|---|---|
| 1 | **预算估算形状** | 模型报 `estimated_budget_left: 24`（整数）与 `estimated_usage: {"calls": 1}`（非维度键），schema/账本校验全拒 | 在模型边界**归一**：整数 → `model_calls`、别名 → 规范维度、认不出的键丢弃。估算仍是估算，账本权威不变 |
| 2 | **覆盖意图形状** | 模型发自由文本 `{"scope": "conversation binding"}`，041 的 CoverageIntent 是封闭 schema（要 partition/window/roi/modality）→ 041 事件写不进去 | 覆盖意图**由工具与请求窗口推导**；计划只声明弱分区，真分区与语义状态/测量有效性由执行后的 delta 承担 |
| 3 | **问题身份** | 模型不会把 `question_id` 重复塞进 `coverage_intent`，严格一致性检查 → `coverage_question_mismatch` | 问题身份**归会话所有**；模型编的 id 只有命中活图才被采纳 |

修复前：16 次调用全被拒、零观测、310k token 白烧。
修复后：同一道题上 Agent 分段细看（0–4s / 全片粗扫 24 帧 / 10–45s 加密 / 运动曲线），
给出**带证据窗口与未看声明**的诚实回答，并识别出"这是冰球不是篮球"。

> **方法论结论**：这三类缺陷**只能**由真实模型 + 真实素材暴露。
> 043 的 B0 变异集测的是"评测器会不会放水"，测不到"模型契约会不会被自己的自然语言打穿"。
> 外部锚点补的正是这一层——**第三方题面 + 第三方答案 + 真实模型**。

### 11.4 当前默认路径的真实状态（与实现前对照）

| 维度 | 实现前（2026-11-16 审计） | 现在（2026-11-17） |
|---|---|---|
| 默认聊天的执行器 | legacy `answer_with_fallback` | **SessionRuntimeAdapter**（唯一组合根） |
| 未装配时的行为 | 静默走旧路径 | **显式 `capability_gap`** + 原因码 |
| 必需的开放子问题 | 2 个（create + turn 各建一次） | **1 个**（复用开放节点） |
| 交给停止门的 evidence_graph | `None` | **真实 typed 图**（Observation/Citation/Claim/复核记录） |
| 停止门的失败原因 | 笼统 unknown | **精确**（`body_claim_missing` / `verification_not_performed`） |
| 回答从哪来 | Reply 投影 | `SessionTurnResult.harness` → `core._reply_from_runtime` |
| 状态计数权威 | 三处（139/169、133/36 等） | **一处**（tasks.md 状态行，脚本强制） |
| 架构指纹 | 工作树（并发写就红） | **提交树** |
| 默认路径能否 `answered` | 结构上不可能 | **仍不可能**——但缺口已收敛到"内容复核未执行"一项 |

### 11.5 下一步（顺序不可换）

1. **T172 剩余范围**（`adjudicate_candidate` 进会话轮次 + **工具→会话的类型化覆盖契约**）
   → 这是 `answered` 的最后一个前置；其中"类型化覆盖契约"是新增的、此前未被识别的前置。
2. **T174**（复用按证据等级过滤，`indexed` 不得抵消语义缺口）。
3. **T175**（接线门禁 CI：公开能力无生产调用者即判红）。
4. **T173 / T177 / T178 / T179**（评测器退役、SC-009 阈值、shadow 路径、REAL_RUN 执行器）。
5. **T071–T086 的接线部分**（实体时间线跨轮继承 → 宪法 XI）。

**仍不得开始**：T064 cutover / T158–T159 质量评分 / T162 canary。

---

## 10. 本次审计的边界

- **没有**重新运行真实模型网关、浏览器或长视频；**不提出新的准确率数字**。
- 引用到的既有真实运行结果，均按其原 validation 的时间与素材口径引用；旧的诊断没有原样套用到当前代码。
- 本报告评估的是**通用视频深度推理目标**，不是对平台安全、交通专用管线、电影 BUILD 等单项资产的全盘否定。
- **审计期间工作树存在并发写入**（09:02–09:09 有其他会话在改 `investigations_api.py` 与新增集成测试），本文是对 11-17 09:00–09:15 工作树状态的快照；**§2.4 与 §6 的所有结论都受此限制**。
- 所有探针脚本位于 `/tmp`（`probe_should_stop.py`、`probe_stop_policy.py`、`probe_empty_plan.py`、`probe_structured.py`、`probe_coverage_101s.py`、`probe_cube_101s.py`、`probe_session_cube.py`、`probe_dr.py`、`probe_agg.py`、`spec_inventory.py`、`spec_audit2.py`、`dump_unchecked.py`、`final_table.py`），可直接用 `.venv/bin/python` 重跑；仓库零修改。
