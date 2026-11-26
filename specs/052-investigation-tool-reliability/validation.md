# Validation: 052 勘查工具链可靠性修复

**Date**: 2026-11-20 | **Status**: 安全批+排队批离线验证完成；SC-006 三样片真实网关回归第一次完成（地铁收尾崩溃→D9 已修待重跑）；英文矩阵/地铁重跑进行中
**纪律**: 区分「离线单测」「仓库门禁」「真实网关回归」三层；离线结果不构成真实网关质量结论（宪法 V/VI）。

## 1. 安全批（T001–T012）离线验证

### 1.1 基线（T001，改动前）

`pytest tests/unit -q` 全量：**2 个失败，均为预先存在的 051/DSH 在途红**——
`test_repository_baseline_is_real_and_default_gate_passes` 与 `test_t175_*`（043 架构门禁：
`handle_turn 0fa1946e → b9031dc5`，属 051 cube 修复 + 豁免法的 baseline 评审中，见
`var/regression_cube_fix.log`）。**非本 spec 变更所致，不修复不归因**（任务纪律：安全批不依赖该门禁）。

### 1.2 并发协作检查（T002）

安全批启动前 `find <5 目标文件> -mmin -5` 为空——DSH 无并发编辑。目标文件
（invocation / roles/verifier / planning_rail / question_facts / scene_guard）与 DSH 活跃集
（runtime / verify / core / graph_builder / measurement_summary / main_loop_accounting / stop / review / translate 全链）零交集。

### 1.3 逐缺陷测试（先红后绿，T003–T012）

| 缺陷 | 测试文件 | 红→绿 |
|---|---|---|
| D1 contact_sheet 引用去重 | `tests/unit/test_artifact_refs_dedupe_052.py` | ✅ 红（jsonschema `non-unique elements`，与生产 ≥90s scan 被拒同款校验）→ 绿：refs 96→24 去重保序、timestamps 96 完整、冻结 schema EvidenceRefs 校验通过、上游无重复时不吞引用 |
| D3a 复核归一扩词 | `tests/unit/test_judge_alias_052.py` | ✅ 红（verified/confirmed/yes/支持/部分支持/无法判定/不支持 全 None）→ 绿：34 例映射正确；partially→undecidable（宁不确定）；未识别词仍 None |
| D4 覆盖缺口差集 | `tests/unit/test_planning_gap_merge_052.py` | ✅ 红（拼接覆盖 0–16.6 判永真缺口）→ 绿：合并后无缺口；残余 10–16.6 精准上报；0.9s 残余不报；跨段残余 [0,2]/[8,20]/[28,30] 三段正确 |
| D8a 事件词表 | `tests/unit/test_event_terms_052.py`（词表部分） | ✅ 红（车祸/暴力/持刀/伤人/群殴/袭击/抢劫/坠落/人流/客流 + 英文全不命中）→ 绿；既有词零回归；双命中语义不变 |
| D8b probe 重试 | 同上（probe 部分） | ✅ 红（RunConfig max_retries=0）→ 绿（=1）；"判定失败放行"语义不变 |

新增测试 **66 例**，全绿。

### 1.4 全量对照（T005/T018 部分前置）

- 改后 `pytest tests/unit -q` 共跑 3 次，结果为 **2 个稳定失败 + 1 个负载敏感抖动**：
  1. `test_repository_baseline_is_real_and_default_gate_passes` 与 `test_t175_*`——051/DSH 在途架构红（见 1.1），三次均现、非本批所致；
  2. `test_full_duration_gate_and_tier.py::test_bounded_parallel_readonly_tools_run_concurrently_and_commit_serially`——**wall-clock 抖动**：断言 `elapsed<0.65s`（4×0.22s sleep 的并行加速测试），在本机同时跑两轮全量套件 + DSH 回归的负载下实测 0.707s；**空载单跑 3/3 绿**，与本批改动无关（去重是 O(24) 集合操作，失败为计时断言非语义断言；050 §2.4 有同类环境性失败先例）。
  - **勘误**：早前"FAILED 行与基线完全一致"的结论基于被截断的管道输出，不成立；完整复核以本节为准。
- `scripts/dispatch_fingerprint.py --check`：**OK dbc4c5f9（不变）**——本批未触碰分发路径（宪法 X）。
- `scripts/check_i18n.py`：**missing=0**（624 keys / 1398 pairs）——本批无新增用户可见字符串。
- 架构门禁：**不跑/不计**——当前红属 051 baseline 评审（DSH），排队批 T018 时统一处理。

## 2. 排队批（T014–T018、T027、T028）离线验证完成

前置条件核对（2026-11-20 晚）：051 **22/22 全部完成**（DSH，含 L4/T019 证据综合、翻译 P0/P1）；架构门禁经 051 评审转绿（combined dc17eff4）；mtime 扫描无并发编辑。050/051 波次**尚未提交**——按"写码不等提交、提交按主题排队"执行（baseline 已含 051+052 工作树状态）。

### 2.1 逐缺陷（先红后绿）

| 缺陷 | 实现 | 测试（新增 16 例） |
|---|---|---|
| D3b 整次复核作废 | `session/verify.py` `_parse_judge_response` 逐 aspect 容错（单项乱措辞/异常类型 → 该项 undecidable；整体结构非法仍 None） | `test_judge_tolerance_052.py` 4 例：混合 aspects 2 保留 1 容错、非字符串值容错、结构垃圾仍 None、list 形式+扩词协同 |
| D6 表头 Count 误判 | `core.py` `_infer_session_claim_types` 计数判定改在**指令区**上做（剥离 `Output:` 段与含 `|` 的表格行）；其余 claim type 行不动 | `test_claim_type_wording_052.py` 4 例：表头不再误判、how many/多少人/counting/count the number 均命中 |
| D7 完成门 fail-open | `session/runtime.py` `_live_completion_evaluator`：`known_rems` 为空或 <3 **同样评估缺口**，存在缺口绝不 `answered`；预算不足分支双语文案改为"若无法补看请如实声明未看区间（未看不能当没有）" | `test_completion_gate_failclosed_052.py` 3 例：余额未知+缺口→partial、<3+缺口→partial（code 不变）、无缺口→answered |
| D8b 观察重试 | `agent_runtime.py` 两处只读视觉调用 `max_retries 0→1`（inspect_video_window 55s + read_frame_text 25s OCR，均只读幂等）；重试语义由 `test_llm_client.py` 既有 4xx 不重试/5xx 重试/0=单次测试背书 | 参数级修改（validation 记录，不重复 mock 深层闭包） |
| T027 重入锁死 | `session/service.py`：`reentry_wall_budget_s: float|None = None` + 模块级 `_effective_reentry_wall_s`（显式严格优先；否则 `max(370, wall_s×0.85)`） | `test_reentry_and_earlyexit_052.py` 3 例：1800s→1530、300s→地板 370、显式 10.0 优先 |
| T028 过渡短句交付 | **已由 051 L4/T019 覆盖**（`_synthesis_trigger_reason` 无时间锚触发 + completion_rail 既有 steering）——本批只补防回归钉子 | 同文件 2 例：`"收到，补做关键区域的原生像素放大核实。"` → 必触发重综合；带时间锚答案不触发 |

### 2.2 门禁（T018）

- 架构门禁：`check_session_architecture.py --check --tree WORKTREE` **OK**（160 files，wiring 8/8，no unreviewed growth）。`_make_tools` 指纹 d9a41790→b48540ee **显式评审登记**（baseline `reviewed_fingerprint_changes` 第 21 条 + 指纹本体更新；理由=两处只读 RunConfig 重试）。`t175` 绿；`test_repository_baseline_*` 剩余红为 **HEAD-vs-工作树已知模式**（baseline 反映未提交工作树，提交后自愈——050 §2.4/051 同款，非本批回归）。
- `dispatch_fingerprint --check`：**OK dbc4c5f9 不变**。
- 全量 `tests/unit + tests/contract`：3 失败均已归因——2×架构（上述 HEAD 模式，其一是后台任务在 baseline 修复前启动的旧状态）+ 1×`test_snapshot_report_artifact_feedback_and_release`（**预先存在**，050 §2.4 已归因为他会话给 report payload 新增 `evidence_frames/hud_tracks` 未更新契约 schema；本批未触碰该路径）。**相对基线零新增失败**。

## 3. 验证批（T019–T021）· SC-006 真实网关回归（2026-11-20 晚，第一次）

三样片 effort=max、晨跑同款提示词，脚本 `scripts/sc006_regression_051.py`（直连 DB 走 GUI
同核心路径，进程带 `PANOPTES_MODEL_URL_ALLOWED_HOSTS`）。结果落 `var/sc006_regression_052.log/.json`。

### 3.1 走廊暴力 162s（c_0f9e7f6186151cc4）

- 降级码 **6→2**：消失 `alternative_hypotheses_unresolved/body_claim_missing/
  budget_balance_unknown 之外的三项/required_delivery_incomplete/required_questions_open/
  verification_rejected`；余留 `budget_balance_unknown` + `independent_review_unavailable`
  （单模型部署事实，答案顶部有豁免披露）。
- 内容层：4 段肢体冲突全带时间锚（39s 首爆→50–64s→99–120s）+ 1 段对峙 + 4 段骚动；
  未看区间仅 157.5–161.9s（片尾 Logo，0.4%）；542 帧/25 窗。**假缺口归零 ✅**。
- wall 331→665.8s（预算翻倍后充分探索，符合预期）。

### 3.2 地铁客流 1800s（c_e7285f805e15af6d）——收尾崩溃，但轨迹层四条判据已确证三条

run `run_0347328784e25f40340de99d` 跑 ~40 分钟后在 `turn_completed` 服务命令写入时崩溃：
`TraceEventError: unsafe_trace_payload:array_items:$.payload.changes.session_service.budget_ledger.entries`
（**新缺陷 D9**，见 3.4）。崩溃前的落库轨迹判读：

| 判据 | 晨跑基线 | 本次（从 041 轨迹直接取证） |
|---|---|---|
| canonical_bytes 拒绝 | 76 | **0**（整场日志 grep=0；rejected 事件=0）✅ |
| executed→finished | 130/48（37+ 被拒） | **165/165 全部落库**，observed=159 ✅ |
| 未看区间 | 23%（含 1390–1800s 全尾段） | **coverage_delta 159 窗合并 0–1799.9s = 100.0%，缺口≥1s 共 0 个** ✅ |
| 终态/降级归因 | 4 码 | 未取得（收尾崩溃）→ D9 修复后重跑（3.5） |

### 3.3 交通 16.6s（c_1724b74b5afa3658）

- 消失 `body_claim_missing/budget_balance_unknown/required_delivery_incomplete`；全片覆盖
  （24 窗/280 帧）✅；内容为多车碰撞链时间线（Table 1）。
- 新增 `budget_limit_reached + verification_rejected + required_questions_open +
  alternative_hypotheses_unresolved`：复核阶段烧满预算、问题图有开放项的**诚实降级**
  （stop=partial、reopened q_turn_1）。方向正确（不再假完成），粒度问题归 053。
- wall 278→795s。

### 3.4 新缺陷 D9（本批已修）：budget_ledger.entries 撞 256 数组上限

- **根因**：`session/service.py` turn_completed/cancel 服务命令把完整 `ledger.snapshot()`
  （含全量 entries）嵌进 041 trace 载荷；~40min max 档会话 entries>256 → fail-closed 拒绝 →
  整轮在收尾丢失。与 T022 coverage_cube 同类（派生状态全量内嵌），数组不同。
- **修复**（`session/budget.py`）：快照边界**求和不变滚动聚合**——最旧明细按 kind 折叠为
  聚合条目（逐维度求和、任一 unknown 毒化该维度、确定性 entry_id、`rolled_up_count`），
  仅保留最近 200 条明细；内存 `_entries` 不动（活去重/复核归因不受影响）；全量逐调用
  明细的事实源仍是 041 invocation-finished 事件。恢复（`_restore_ledger`/replay）经求和
  不变性得到相同余额与 `can_afford_model_call` 结论。
- **测试**：`tests/unit/test_budget_snapshot_rollup_052.py` 6 例（≤200 原样、>256 trace
  安全〔地铁崩溃同款载荷形态〕、恢复求和不变、unknown 毒化传递、确定性 id+活去重、
  双 kind 分组折叠）全绿；`test_budget_ledger/test_budget_review/test_cost_ledger/
  test_trace_measurement_limit_051` 无回归；session 全量仅剩已知 HEAD-vs-工作树红
  （`test_repository_baseline_*`，提交后自愈）；架构门禁 OK（budget.py 非指纹符号）；
  dispatch dbc4c5f9 不变。
- **次要观测**（记录不修）：openjiuwen SDK 4×「arguments Field required」（模型偶发空参
  调用，SDK 拒绝、循环容忍继续）；网关 2× SSL EOF（综合调用重试后走确定性回退）。

### 3.5 地铁重跑（D9 修复后）

已挂链：英文矩阵退出后自动跑 `scripts/sc006_metro_rerun_052.py`（同提示词，目标=完整终态
stop_status/balance/降级码/答案）。结果落 `var/sc006_metro_rerun_052.json`，完成后补录本节。

## 3A. 英文提示词多品种矩阵（T023 增补，2026-11-20 深夜）

`scripts/sc006_en_multidomain_052.py`：6 域样片 × lang=en × effort=max（等价英文界面下发英文
提示词；用户验收口径：英文进→纯英文出，CJK=0）。短→长排序：交通 16.6s / 铁路 19.3s /
篮球 82.5s / 走廊暴力 161.9s / 道路 455.6s / 站厅客流 612s。确定性验收指标：`text.en` 与
展示文本 CJK 字符数=0。结果落 `var/sc006_en_multidomain_052.json`，完成后补录。

## 4. 提交策略（T026 修订）

安全批**暂不提交**：`src/panoptes/agent/session/invocation.py` 含 051/T022 的未提交改动
（git status 早于本批即为 M），现在提交会把 DSH 的在途工作卷进本批。**按排队批前置条件执行：
等 050/051 波次提交后，052 安全批再按主题单独提交**（文件清单已锁定：本批 5 个源文件 + 4 个测试文件 + specs/052/*）。

## 5. 诚实边界

- D1 修复以信封层去重为准；全片分段粗扫的真实恢复需 T019 地铁重跑确认（≥90s scan 全过 + canonical_bytes=0），离线单测不构成该结论。——**2026-11-20 晚已从崩溃 run 落库轨迹确证**（§3.2：canonical_bytes=0、165/165、覆盖 100%）；完整终态待 D9 修复后重跑。
- D3a 扩词消除"措辞漂移→整次作废"的一半（词面）；逐 aspect 容错（D3b）在排队批，未落地前单 aspect 解析失败仍会作废整次复核。
- D4 差集消除假缺口循环的判定源；VWM 6000/110 截断（053 范围）仍可能造成重复观看的另一半——SC-005 判据保持 provisional。
- 词表扩充基于公共安全常用词人工枚举，无标注集验证触发准确率，不得宣称路由准确率提升。
- SC-006 是机制级前后对比，无独立 GT，不宣称准确率；暴力/交通的"内容变好"是人工抽读印象。
- D9 滚动聚合后，恢复账本的逐条目归因（budget_review per-entry linkage）只对最近 200 条明细+聚合条目可见；活会话内存全量不受影响。跨 turn 的旧条目归因复核是残余风险（如实声明）。
- 暴力/交通终态 payload 的 `balance_state/model_calls_used/wall_s_used` 仍为 null 且 stop_reason 含 `budget_balance_unknown`——账本读数未进终态投影（053 候选 G4），本批不修。
