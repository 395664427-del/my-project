# Validation: 勘查预算翻倍与诚实交付（050）

**Date**: 2026-11-20
**Status**: 离线验证完成；真实网关复测 `pending_real_gateway`（T013）
**纪律**: 本文件区分「问题取证（真实运行）」「离线验证（投影/函数/门禁/回归）」与「未验证」。投影断言与离线回归**不构成**真实网关质量结论（宪法 V/VI）。

---

## 1. 问题取证（2026-11-19 真实运行，var/platform.db 041 trace + messages）

同一提示词（Video violence incident analyst）、同为 161.92s / 960×540 走廊视频，两次运行两种坏输出：

### 1.1 输出 1「Partial Investigation Findings (stopped early: timeout, 12 real observations collected)」

- 会话 `c_877c461fa70ea237` / run `run_9beb3d772aeaf974` / trace `run_2c8e3bbb68d65973f573a25e` / `inv_c3652e36ee6e2aecb20918b0`。
- effort=high，budget_limits：model_calls 32 / wall_s 480（049 旧表 medium 桶）。
- trace 时间线：turn 15:10:37.93Z 开始；13 次 inspect_video_window（12 成功 + 1 失败）+ probe_scene；**seq102 rail 事件 15:18:37.72Z = 开局恰好 +480s** → `HarnessBudget.timeout_s` 经 `loop.submit(timeout=remaining_s)` 抛 TimeoutError，reason="timeout"、正文空。
- 成本条目：视觉调用 wall 10.0–35.5s / 本地 cpu 0.22–0.56s；media_decode 20–34 帧仅 0.25–0.63s；单调用输入 4896–10984 token、输出 328–728 token。ledger wall_s used=250.04s（只记工具墙钟）vs 实际 turn 638s（含收尾+复核 157s）。
- 收尾：`_synthesize_partial_wrapup` 的 45s/4096token 合成调用失败/空（异常被 `except: pass` 吞，无日志）→ 确定性清单；**库中消息 12 条摘录全部恰好 900 字符**（`per_item_cap=max(240,min(900,20000//12))`），断在词中间（"resembl"/"Timest"…）。
- 终态：`body_claim_missing`，status=partial。

### 1.2 输出 2「No proposition passed independent verification … - Max iterations reached without completion」

- 会话 `c_df33cc5463a56f3e` / run `run_537338a5f09cfc65` / trace `run_31ec789aee98b1b7e2a36721` / `inv_31e35e0e27ac4e2ccdf55f9a`。
- effort=max，budget_limits：model_calls 56 / wall_s 900；**BEFORE_MODEL_CALL 恰好 36 次 = max_iterations 上限**。
- 前 ~219s 采完 12 条观察（视觉 wall 合计 204.2s），随后 ~24 轮无新证据空转（planning rail 每 ~5s 注入快照；completion rail 两次 `ambiguity_needs_zoom` 拦截收尾）。
- SDK `react_agent.py:1332` 返回 `{"output":"Max iterations reached without completion","result_type":"error"}`；harness 旧判断 `"maximum iterations" in answer.lower()` **子串失配** → 错误串被当正常答案（ok=True）→ 跳过收尾 → 流入 claim/独立复核 → 被否决 → `core.reconcile_verified_answer_body` 排版为"未通过复核命题"。
- 复核退回想重入：drive 436s > `reentry_wall_budget_s=185s` → `time_limit_reached`，partial。

### 1.3 并行与 VPN 带宽假设核查（回答用户疑问）

- **并行未真正生效**：SDK `ability_manager.execute` 用 `asyncio.gather` 并行执行同轮多工具调用，但本仓工具为同步函数，`LocalFunction.invoke`（function.py:82–85）直接在事件循环调用同步体 → 并行调用实际串行；且两次运行 trace 均为每轮 1 个窗口调用（模型行为亦串行）。
- **VPN 带宽无日志证据**：本地解码 20–34 帧 0.25–0.63s（非瓶颈）；视觉调用 wall 10–35.5s vs cpu 0.2–0.6s（99% 远端）；帧 JPEG 中位 37.9KB（var/library 实测 9 帧样本），20–34 帧载荷 ≈0.7–1.3MB / base64 ≈1.0–1.7MB；`LLMClient` 只记总 latency，无 TTFB 拆分；平台日志无连接错误/重试。结论：主要耗时 = 远端推理 + 主循环迭代（上下文随观察增长，每轮 10–45s），不能归因 VPN 上传。

## 2. 离线验证（2026-11-20，本轮变更后）

### 2.1 预算投影（SC-001/SC-002，纯函数实跑）

| 视频 | 档位 | calls | iters | wall | run_timeout（cap=3600, base=80） |
|---|---|---|---|---|---|
| 161.92s | medium | 32 | 28 | 480s | — |
| 161.92s | high | **64** | **48** | **960s** | **960s**（旧 480 的 2 倍） |
| 161.92s | max | 112 | 72 | 1800s | — |
| 1800s | high | 96 | 64 | 1440s | **2340s**（时长伸缩 180+1.2×1800，未被 cap 腰斩） |
| 1800s | max | 176 | 96 | **3000s** | **3000s** |

平台默认同步翻倍：iterations 20 / timeout 80 / turn cap 3600 / tool calls 24 / evidence 48 / per-minute 32 / floor 16 / cap 48；重入墙钟 370s；HarnessBudget 默认 12/24/80s。

### 2.2 收尾助手（SC-004，函数级实跑）

- `_normalize_obs_markdown`：跨行粗体 `**t=0.0s\nto t=2.0s\n**` → `**t=0.0s to t=2.0s**`（成对保留）；落单标记剥离（`truncated **bold sta` → `truncated bold sta`）；三标记输入前两个配对、第三个剥离。
- `_clip_obs_excerpt`：4000+ 字符文本按句边界截断至 ≤3000 + 显式省略号；不在词中间硬切。
- 兜底配额 60k/3000（12 条 → 每条 3000，观察上游上限 3750，绝大多数全文保留）。
- 合成调用：90s / 8192 token / 重试一次 / 失败写 warning 日志（不再静默）。

### 2.3 架构门禁（FR-009）

- `scripts/check_session_architecture.py --check --tree WORKTREE`：**OK**（157 files，wiring 8/8，count_growth=[]，domain_boundary_findings=[]）。
- baseline 显式评审：`HarnessRuntime.run` b7347186→5f877418，`reviewed_fingerprint_changes` 追加 2026-11-20 条目（理由/before/after），沿用 049 会话 2026-11-19 先例格式。
- HEAD 对比测试仍红：baseline 现反映未提交工作树（本轮 + 049 会话变更），**提交后自愈**；与 049 会话遗留状态一致，非本轮新增回归。

### 2.4 回归（SC-005，tests/unit + tests/contract 全量）

**5 项失败，全部预先存在/环境性，零归因本轮变更**：

| 失败 | 归因 |
|---|---|
| unit `test_repository_baseline_is_real_and_default_gate_passes` | HEAD vs 未提交工作树（本轮+049），提交后自愈 |
| unit+contract `test_memory_limit_reports_honest_failure`（2 处） | DSH 沙箱禁 `/bin/ps`（`Operation not permitted`），macOS RSS 守卫失效→wall_timeout 抢先；正常终端应通过 |
| contract `test_snapshot_report_artifact_feedback_and_release` | 他会话给 report payload 新增 `evidence_frames`/`hud_tracks` 未更新契约 schema |
| contract `test_v31_declares_both_dialects_and_registry_allocation` | registry 已声明下一个可用号 V34（047/049），测试仍断言旧字符串 V32 |

定向通过：`tests/unit/session`（除上述 2 项）、`test_effort_profile.py`、`test_harness_budget_enforced.py`、`test_full_duration_gate_and_tier.py` 全绿。t175 WORKTREE 门禁测试本轮转绿。

### 2.5 前端（SC-004 渲染侧，函数级）

- cards.js：`_renderInlineMd` 落单 `**` 清除；`_collapseMultilineBold` 接入 answerCard/formatAnswerMarkdown。
- ui.js：mdToHtml 入口折叠跨行粗体 + inline 单星号斜体配对 + 落单 `**` 清除。
- evidence.js：纯文本展示位剥离 `**`/`==`/反引号。
- 10 处 import 缓存版本 → `?v=20261120a`（drawer/a2ui/reasoning-workbench/events/analysis/report/chat）。
- **未开浏览器验证**（T016）；静态 ES module，刷新页面即生效，无需构建。

## 3. 未验证 / 不得宣称

- **T013 真实网关复测未跑**：变更后 162s 走廊视频（high/max）与 ≥30min 视频的全片覆盖、结论先行回答、观察数 ≥12 均未实测。**不得把预算翻倍说成准确率/召回提升**。
- **T014 并行取证**（2026-11-20 审计修正，见 §5.2）：会话路径 049 两阶段并行已启用且实测并发；plain ReAct 路径仍串行。新发现的并行成本竞态见 T018。
- **T015 ledger 墙钟记账缺口未修**：`budget_balance_unknown` 仍会出现（ledger 只记工具墙钟）。
- **T016 前端浏览器回归未跑**。
- 空转迭代（输出 2 的 ~24 轮无进展）本轮只放宽上限 + 触顶诚实收尾，**未根治**；上下文压缩/折叠与完成门策略属 049/047 后续。
- 单轮成本随预算翻倍上升；medium 档绝对值仍最低，effort 仍是投影而非闸门（宪法 IX/X）。

## 4. 证据索引

- trace：`var/platform.db` `agent_run_events`（run_2c8e3bbb68d65973f573a25e / run_31ec789aee98b1b7e2a36721）。
- 消息：`messages`（c_877c461fa70ea237 / c_df33cc5463a56f3e）。
- 运行记录：`var/agent_runs/run_9beb3d772aeaf974.json` / `run_537338a5f09cfc65.json`。
- 帧载荷样本：`var/library/t_4595b265729b0b22/u_aea06b77ab58b4e2/v_2259341aec61c1b0/frames/`。
- 门禁评审：`specs/043-unified-investigation-session/contracts/architecture-baseline.json` `reviewed_fingerprint_changes[-1]`。
## 5. 补录审计：2026-11-20 上午"基本都降级"根因定位（只读审计，未改代码）

用户报告今早任务基本都显示 "Completed with degradation"（`reasoning-workbench.js` `rw.status.degraded` ←
run `execution_status=degraded` ← 043 StopPolicy 非 answered）。本节是对 2026-11-20 00:07–10:24 全部
9 条 run 的逐条取证结论。**服务已于今早 ~09:49 重启**（`var/platform-18898.pid` mtime 09:49；最后一次
uvicorn 启动紧邻 c_afd823701a979dd5 创建），上午 run 已加载翻倍后预算；凌晨 run 仍是旧预算。

### 5.1 逐 run 事实

| run | 视频/任务 | 时段 | 预算(调用/墙钟) | 实际耗时 | 终态原因码 |
|---|---|---|---|---|---|
| run_4b0f80d1f31ee2f0 / trc_3b54f913… | v_ad513849a90068e0 162s 走廊暴力 | 09:51:41–09:57:12 | max/medium 112/1800s（新） | 331s，**模型主动停止**（stop_allowed, budget_ok） | alternative_hypotheses_unresolved, body_claim_missing, budget_balance_unknown, required_delivery_incomplete, required_questions_open, verification_rejected |
| run_9a40dab7b3d6a2b0 / trc_0dbba224… | v_8a924bede42bf058 **1800s 地铁客流** | 09:57:55–10:18:43 | max/long 176/3000s（新） | 1248s，90 次工具/32 次视觉，**未触顶** | body_claim_missing, budget_balance_unknown, required_delivery_incomplete, verification_rejected |
| run_8610ee161221e173 / trc_0e42f073… | v_549b24fbd55c722a 交通事故 | 10:20:02–10:24:40 | 新 | 278s，主动停止 | body_claim_missing, budget_balance_unknown, required_delivery_incomplete, required_questions_open |
| run_1aa4ad8130abc8ea | v_cf1de0730f0e51a9 地铁 | 00:07–00:19 | 旧 | ReAct loop timed out | time_limit_reached + 同上组合 |
| run_cec4e1a89b394b93 / run_4303c1e4505abca0 / run_df6974cb7f394903 | 篮球 v_e47685061341e5fb / v_340ad7d7f3b8bf98 | 00:19–00:24 | 旧 16/240s | 触顶 | budget_limit_reached, body_claim_missing, required_delivery_incomplete, required_questions_open |
| run_0a0ee0779f7ca938 / run_1d177ac7b24db0e2 | 篮球 v_1ea0e09c54ee92e4 | 00:25–00:35 | 旧 32/480s | 触顶 | time_limit_reached（+verification_rejected） |

**结论：上午三条 run 都不是预算杀掉的**（331s/1248s/278s « 1800s/3000s），降级全部来自交付门禁；
凌晨 run 的触顶是旧预算所致。预算翻倍已生效，但"降级"与预算无直接因果。

### 5.2 根因 A：并行取证的成本记账竞态（实现 bug，新发现）

049 FR-016 两阶段并行**已在会话路径启用**（`session/runtime.py:2213-2289`：`_PARALLEL_READ_TOOLS` +
`asyncio.to_thread(descriptor.handler)` + Semaphore(max_parallel_windows)）——修正 §3/T014 旧表述
"并行未启用"（该结论仅适用于 plain ReAct 路径）。今早模型单轮发多个窗口调用（暴力 run 一轮 5 个 scan），
Phase A 真正并发执行。但工具闭包共享同一个 `scope.cost_entries`：

- Phase B `_session_outcome` → `_take_cost_entries(scope)` **清空整个共享列表**（`agent_runtime.py:353-356`），
  先提交的调用拿走别人的条目，后提交的拿到空 → 回退合成 `kind="tool"` 且
  `model_calls/input_tokens/output_tokens=None`（`agent_runtime.py:460-469`）。
- 实证：trc_3b54 seq14（scan 80–120s）挂 6 条成本（4 decode+2 vision，含邻窗条目）；seq18（scan 0–40s）
  与 seq134（dense 15–24s）只有 unknown 回退条；seq130（zoom 43–51s）挂 2 条 direct_model。
- `_sum_dimension` 任一条目 None → 整个维度 None（`session/budget.py:166-170`）→
  `balance_state="unknown"`（budget.py:286-288）→ StopPolicy `budget_balance_unknown` fail-closed，
  且 `can_continue` 要求 `not unknown_balance`（stop.py:862-869）→
  **`continue_investigation=False` → service.py:1533 补证重入永不执行**。
  复核拒绝后生成的 `hyp_reopen_q_turn_1`（带 next_actions 与拒绝理由）只被记录， never 执行。
- 附带：invocation `started_at/ended_at` 只覆盖 Phase B 提交段（seq14 跨度 109ms，内部视觉 wall 7.0s），
  逐调用墙钟失真；ledger 总 wall 199s vs 实际 331s（主循环模型时间未入账，T015 缺口仍在）。

### 5.3 根因 B：trace 安全限值杀死高密度检测证据（实现 bug，新发现）

`run_events.py:287` 数组上限 256（timestamps 除外 10000）。地铁拥挤窗口（1034–1322s）检测数
304/614/291（count_instances 结果实测），安静窗口 213（seq77，勉强通过）。detect_window/refer_window
的完整 detections 数组超限 → `unsafe_trace_payload`（array_items）→ trace 写入失败 → 工具向模型回错。
模型自述（seq373/378 reason）："Vision tools … began returning unsafe_trace_payload errors"，
被迫用轨迹数据关闭最后 4 个候选窗；**945–1800s（47% 时长）未细看**，答案如实声明。
失败不落在 trace（写入本身失败），日志亦无 details —— 审计盲区。视觉成功记录在 10:11:57 后中断至
10:16:37，与模型叙述吻合。

### 5.4 根因 C：交付契约与问题图是通用占位（设计缺口，结构性必降级）

- `core.py:1500-1525 _delivery_requirements`：关键词 "table" → 一条通用 required "List"
  （del_0d4fc4a78d37 = sha256("table")[:12]）。用户提示词的 Table 1/Table 2 具体结构未被解析；
  会话路径**没有任何代码把答案里的表格交付/校验为该 delivery**（runtime.py 无 delivery 履行逻辑），
  状态永远 pending、validation=`delivery_not_ready` → `required_delivery_incomplete` 对任何含
  "table" 的提示词 100% 触发。
- 问题图只有单个通用 `q_turn_1`（statement=None），无结构化分解；闭合要求**全部**命题通过四层复核
  （runtime.py:3331-3360 `_satisfy_questions_from_review`），一条被拒即永久 open →
  `required_questions_open`。模型不知道合法终态枚举：seq373 用 `status="answered"` 被 pydantic 拒绝
  （seq379 question_update_rejected），seq374 还因缺中文 reason 被拒（missing_bilingual_text）。
- 全有或全无：唯一 head claim 被拒 → body 空（body_claim_missing）+ 问题 open + reopen 假设
  （alternative_hypotheses_unresolved）+ 交付 pending + 余额 unknown，**一条拒绝放大成 5–6 个降级码**。

### 5.5 根因 D：真实的内容质量问题（复核拒得对）

- 暴力 run：答案/claim 称某区间"无奔跑、无身体接触"，但已采观察记录 18.75–20.00s 有人奔跑、40s 后
  有肢体接触 → 四层复核拒绝（拒绝原文存于 hyp_reopen_q_turn_1.expected_evidence_gain）。
- 地铁 run：claim 称 265–305s"无人跨门"，观察却记录 268.1–282.5s 门开 + 上下车涌动 → 拒绝，
  答案尾部 "[Unverified / Reopened Items]" 如实并列。
- 篮球 run（凌晨）：同一投篮在不同视觉轮次被读成"进球"与"投失"，篮板归属亦矛盾 → 拒绝。
- 加剧因素：**上下文折叠**。地铁 run 47 次 fold_observations_preserve_pointers；暴力 run 09:56:31
  一次折叠 148557→10467 tokens（121 条消息/140 条观察 → 21 个指针），20s 后模型即给最终答案——
  综合阶段看到的是指针不是证据全文，与"答案 contradict 已采证据"高度相关（因果未消融证实）。
- 空转消耗：zoom 缺 ROI 被拒 ×2（roi_required）、同窗口反复 track 换 fps（10:12–10:16 约 15 次）、
  非法问题终态尝试 ×3。

### 5.6 根因 E：证据图不落库（宪法 XII 审计缺口，新发现）

三条上午 investigation 的 `investigation_evidence_edges`/`investigation_findings` 均 0 行；
会话路径 graph_loader 只读内存捕获（core.py:3095-3100），`EvidenceGraphStore.save_graph` 仅在
investigations_api 路径接线。claim/四层复核记录在进程结束后不可恢复，降级码背后的复核原文
（除 reopen 假设摘录外）无法事后审计。

### 5.7 答案质量正面事实（不得一并否定）

三条上午答案均为结论先行 + Table 1/2 + 置信度 + 显式未看区间 + 被拒命题附录；无 markdown 残留、
无半句截断（050 T006–T011 生效）。地铁答案诚实写明"22:02–30:00 未细看，不能排除第三次开门"、
"Unseen 945–1800s 不是缺席证据"。**降级标签 ≠ 答案无用**；但"基本都降级"确实是系统性缺陷而非偶发。

### 5.8 方案层评估（回答"是我们的方案有问题么"）

方向（诚实降级/独立复核/单一 trace/预算投影）符合宪法 V/IX/XII，**不是方案错误**；
但当前实现让 `answered` 几乎不可达：A/B 两个 bug + C 两个结构缺口使任何答案都带降级码，
D 是真实模型错误被正确拦截，E 使问题不可事后审计。修复优先级见 tasks T018–T024。
**不得宣称**：本轮审计修复了任何代码（未改）；折叠→矛盾的因果（未消融）；复核准确率（无 GT）。
