# Validation: 统一调查会话（043）

**Status**: 完成状态**以 [tasks.md](./tasks.md) 逐项 `[X]` 为唯一权威，本文件不内嵌计数**（见 T176）。G0 Setup 的 T001/T002/T003/T004/T006/T007/T008 已完成，T005 当前 parity 为 BLOCKED；041 T001–T019 已完成，043 Foundation、单 ReAct Session facade/service/API、证据/预算/继承/复用、B0 与独立内容复核等离线机制已实现；**生产 cutover、长时多源、真实 Provider、独立 GT、真实模型质量与发布验收仍未完成**；2026-11-17 `/speckit-analyze` 追加 T170–T176（生产接线与可完成性），未全绿前不得开始 T064/T158/T162。


## 2026-11-17 离线收口 / Offline closeout

### 本轮完成的机制与回归

- **T063**：默认聊天转后台作业时，`session_id = core._session_id_for(tenant,user,conversation)`，聊天消息、job、失败/取消终态回写使用同一 ID；`tests/contract/test_chat_investigation_async.py` 断言 payload 与 job 一致。
- **T064 的离线部分**：删除 `scene_guard.generic_fallback` 与 `task.mode=scan/pack=generic` 固定回退；场景不适配只返回 `capability_gap` + `tool_context`，确认令牌不消耗。`loop.dispatch` 只投影预算/交付（`tools=()/ops=()`），`tests/unit/test_dispatch_*`、`tests/regression/test_session_cutover.py`、`tests/unit/test_scene_demotion.py` 覆盖。**生产 shadow→canary→session-only 仍未执行**。
- **T146**：领域词/阈值/判据保持在 `scenario/packs/`；`domain_boundary_findings=[]`。
- **T153**：`ruff check src tests` 通过；`pytest tests/unit -q` 退出 0（全量 unit；含迁移后的 dispatch/ASR/learning/负记忆/场景测试）。
- **T156**：`tests/security` 通过；`tests/regression/test_session_cutover.py`、`test_legacy_capabilities_043.py`、`test_90s_invalid_gate.py` 通过；`scripts/check_session_architecture.py --check` 为 `ok=true`、0 growth、0 fingerprint changes、0 domain findings；`scripts/check-secrets.sh` 0 命中。
- **T161**：新增 `src/panoptes/eval/investigation/cost_report.py` 与 `tests/unit/session/test_cost_report.py`，覆盖长视频/多源/音频分型曲线、恢复墙钟、match 复用、三轮记忆投影、直接 VLM 归因和性能预算；未知维度保持 `null`，未配置预算不判通过。
- **T164**：`AGENTS.md`、`docs/architecture.md` 与 043 状态已按实际证据更新，区分机制/真实/独立 GT/未测。
- **T157 缺陷修复**：电影 BUILD 零裁片不再抛 `CharacterError`；`eval/gt_compare.py` 空根目录不再 `ok=true`，仓外路径不再 `relative_to` 崩溃。`tests/regression/test_legacy_capabilities_043.py` 已去掉 xfail 并通过。真实 gt_v2 模型质量仍 `UNMEASURED`，T157 保持未勾选。
- **T154**：`tests/contract` 全量退出 0，`tests/property` 全量退出 0；`tests/integration` 仍有旧契约/历史控制器/真实 P0–P6 golden 用例，未认证全绿。最后全量 integration 运行在 `tests/integration/test_playbook_golden.py` 的真实管线线程中挂起（faulthandler 显示 `p4_measure`/`contact.segment_track`），已终止；这不是“通过”。
- **T155**：`web/tools/check_session_workbench.py` 13/13 离线检查通过；`scripts/check_i18n.py --check` 563 keys / missing=0；`python web/tools/smoke.py` 因本机未安装 Playwright Chromium 而失败，真实浏览器 `UNMEASURED`。

### 仍未完成 / 不得写成通过

- T005 同指纹 REAL_RUN parity、T064 生产 canary/cutover、T145 真实交通 compound parity、T148 非交通真实试点。
- T154 全量 integration 认证（目标是把旧 planner/旧 A1–A4 断言迁完，不是放宽 Session 契约）。
- T155 真实浏览器 Session/交付/双语验收。
- T157 真实 `gt_v2` 模型事件质量与统计/区域人工 GT。
- T158–T160 独立 GT、n=5、delivery-20、长视频/多机位/ASR 真实 Gate。
- T162 canary/取消重启/代码 revert/迁移回滚演练；T163 干净环境全量离线 Gate；T165 发布裁决。
- 真实模型、独立人工标注、PostgreSQL live、真实浏览器均未运行。**本轮没有产生准确率/召回率/竞品优势结论。**

### 本轮实际命令（代表性）

```bash
ruff check src tests                         # All checks passed
pytest tests/unit -q                         # exit 0
pytest tests/contract -q                     # exit 0
pytest tests/property -q                     # 44 passed
pytest tests/security -q                     # 38 passed
pytest tests/regression/test_session_cutover.py -q
python scripts/check_session_architecture.py --check --json   # ok=true
python scripts/check_i18n.py --check          # missing=0
bash scripts/check-secrets.sh                 # 0 hits
python web/tools/check_session_workbench.py   # 13/13 offline checks
python web/tools/smoke.py                     # ENVIRONMENT_MISSING: Chromium
```

## 证据口径

- `MECHANISM`：纯函数、schema、fixture、property、假模型或合成轨迹，只证明机制。
- `REAL_RUN`：真实模型与素材的单次/多次运行，只支持其覆盖范围，不自动证明独立质量。
- `INDEPENDENT_GT`：独立双人标注、冻结基线、完整分母与内容复核后的质量结果。
- `BLOCKED`：缺上游、素材、模型、Provider 或未满足前置门。
- `UNMEASURED`：尚未运行，不得写成 0、失败或通过。

## 当前可用输入

1. [2026-11-16 系统审计](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md)：代码与既有验证审查；两个本地纯函数探针证明旧停止与覆盖语义存在缺陷。
2. 032/033 的旧任务和真实运行记录：作为资产与迁移输入，不作为 043 目标达成证据。
3. 042 外部锚点设计：尚未完成真实运行，不得填外部成绩。

## Gate 状态

| Gate | 目标 | 当前状态 | 关闭所需证据 |
|---|---|---|---|
| G0 | 规格、注册、迁移映射、阈值、041 最小契约与当前 parity 基线 | **BLOCKED（仅 T005）** | SDD analyze 无 CRITICAL/HIGH；T001/T002/T003/T004/T006/T007/T008 已完成；T005 缺当前工作树同指纹 REAL_RUN，G0 不得判全绿。T009 offline adapter 已完成，canary/cutover 仍禁止 |
| G1 | B0 与 correctness | **UNMEASURED** | SC-001/004–007/010/012/019/020 的机制测试与架构指纹 |
| G2 | 可信单视频 | **UNMEASURED** | v2 80 独立 GT、54 例双标、协议有效基线、n=5、内容复核、SC-008/009/023–027 等真实报告 |
| G3 | 长时、多源、音频 | **BLOCKED** | G2 + 真实长视频/非副本多机位/ASR 素材与 Provider |
| G4 | Provider 与领域复制 | **BLOCKED** | G2 + Provider 安全/ABI + 新领域独立 GT 与认证门 |

## 本轮实际执行

- 未运行付费模型网关。
- 未运行真实长视频、多机位、音频或浏览器验收。
- 未改变既有视频执行路径、检测/跟踪算法或 verifier 判定规则；为关闭 REAL_RUN 前置合规问题，已最小修改 `p3_continuity.py`（叙事帧≤90）、`harness/runtime.py`（openjiuwen retry/output 限额）和 `agent_runtime.py`（可选工具白名单/逐工具次数与成功验收、直接视觉判据、crop 剩余 wall timeout）；P3 14 项、执行政策 15 项回归通过。上游 041 另完成 V31 Trace envelope、唯一 writer/reader，这不代表旧生产写路径已切换。
- 未产生任何准确率、召回、pass^k、成本下降或性能提升数字。

### G0 根任务执行记录（2026-11-16）

| 任务 | 状态 | 实际证据 |
|---|---|---|
| T001 | **MECHANISM PASS，已完成** | [migration-map.md](./migration-map.md) 解决 T132 注册状态与 T142 旧任务链接；032 T080/T085/T087 已链接 043 且保持未关闭；033 前置改为逐项对账；注册表补 WorkingSet/TraceRef/执行协议/HistoryManifest/B0/重复观察术语，032 计数核为 46/106 |
| T004 | **MECHANISM PASS，已完成** | [thresholds-v1.json](./eval/thresholds-v1.json) 冻结 B0=24、三执行协议、全部 22 SC 门、n=5、seed=20261116、PCG64、10000 次 percentile bootstrap 与预算策略；canonical freeze hash 和 budget hash 已重算一致。永久测试覆盖 fresh 合法、预存索引拒绝、arm 模式不一致拒绝、no-index 拒绝、longitudinal 两臂合法、regression 真实历史合法但不 fresh |
| T005 | **BLOCKED，不勾选完成** | [parity-baseline.json](./contracts/parity-baseline.json) 已建立六类案例矩阵和九维硬比较；[preflight v2](./eval/real-run-preflight-v2.json) 与 [预算审批草案](./eval/real-run-budget-approval-v1.json) 已固定 8 单元/9 attempts、媒体、执行契约和保守 caps。受控 runner 尚未实现、用户尚未批准数值预算、当前工作树无同指纹 REAL_RUN；旧 033 基线仅 `historical_REAL_RUN_non_current`，不得据此宣称 SC-021 当前 parity |
| T006 | **MECHANISM PASS，已完成** | 两个最小源码包与四个测试目录说明已建立；未提前实现 runtime/service/store/第二 Planner/run store。`PYTHONPATH=src` import 冒烟通过且 `__all__=[]` |
| T007 | **MECHANISM PASS，已完成** | [data-model.md](./data-model.md) 修复 Delivery revision 主键、Claim 旧行 partial unique/属主范围、旧 Observation 映射、空 TraceRef/revision=0 语义；AST 核对迁移引用最高 V29、V30 未占用；未修改 `migrations.py` |
| T004+T006 永久协议测试 | **MECHANISM PASS** | `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/bin/python -m pytest -p no:cacheprovider -o addopts='' tests/unit/session/test_eval_protocol_freeze.py tests/contract/session/test_evaluation_execution_protocol.py -q` → **16 passed**；含 freeze hash 篡改反例与 history 审批/gold 访问反例 |
| T005+T007 契约测试 | **MECHANISM PASS** | `PYTHONDONTWRITEBYTECODE=1 .venv/bin/pytest -p no:cacheprovider tests/contract/test_session_setup_manifests.py -q` → **4 passed** |
| 既有架构/Trace/parity 回归 | **MECHANISM PASS** | `dispatch_fingerprint.py --check` → `928e682bd8324023`；`check_no_ladder.py --json` → `ok=true, findings=[]`；既有迁移/run events/parity/dispatch/no-ladder/traceability 七组测试 → **35 passed**。这些旧门通过不代表 SC-004 或 writer 唯一 |
| T002+T008 | **MECHANISM PASS，已完成** | 24 个关键生产源逐文件 SHA、63 节点/59 生产边、130 个 AST 符号指纹已冻结；`check_session_architecture.py --check` 扫描 107 文件，`growth/unexpected/fingerprint_changes=[]`；`--session-only` 按预期失败并如实报告 **104** 项遗留（state_writer=28、cost_writer=23），不是生产统一通过 |
| T002+T008 反例与相关回归 | **MECHANISM PASS** | `tests/unit/session` + dispatch/no-ladder 相关回归 → **41 passed**；含第二 Planner、静态空参数、第二 run store/Writer、局部 state/cost writer、纯工厂/投影不误报、docstring-only 不误报 |
| T003 | **MECHANISM PASS，已完成** | [041 spec](../041-run-trace-single-source/spec.md)、[plan](../041-run-trace-single-source/plan.md)、[tasks](../041-run-trace-single-source/tasks.md) 与 [TraceEvent Schema](../041-run-trace-single-source/contracts/trace-event.schema.json) 已建立；`validate_examples.py` → **8/8 valid、7/7 invalid、meta PASS**。覆盖 planned≠executed、迟到 audit-only、成本未知不填零、嵌套秘密拒绝和 legacy 损失。本任务是上游 SDD，不冒充后续产品联调完成 |
| 041 T003–T005 | **MECHANISM PASS，已完成** | V31 加法迁移、唯一 writer、tenant+user reader、TraceRef、只读投影和 parent 环/断链拒绝已实现；根代理组合回归 **116 passed**，离线门 8/8+7/7，lint/diff PASS。旧 RunRecord/RunLog/API 尚未切换，041 T011 与 043 CAS/恢复联测仍未完成 |
| 最终联合离线验证 | **MECHANISM PASS** | `tests/unit/session tests/contract/session test_session_setup_manifests.py` + 七组既有迁移/run events/parity/dispatch/no-ladder/traceability 测试 → **72 passed**；9 个 Schema meta-validation、041 8/8+7/7、Markdown 本地链接和 Python AST 均通过 |
| 全量 unit 与架构复核 | **MECHANISM PASS** | 受控执行接口首次全量为 2506 passed / 2 skipped / 1 failed（仅指纹断言）；登记三个符号的旧/新指纹与证据后，架构专项 **17 passed**。runner 与 pre-plan 证明完成后再次全量复核为 **2549 passed / 2 skipped，无失败** |
| REAL_RUN 前置执行政策与受控 runner | **MECHANISM PASS / EXTERNAL_EVIDENCE_PENDING** | 四工具目录过滤早于 Runner 注册、重复调用拒绝、直接视觉必须有 observation/usage/非截断、crop 绝对 deadline。runner 离线专项 **100 passed**（恢复66 + artifacts/gateway16 + frames/usage/admission10 + resources8），scoped ruff PASS；7 组代码机制已离线关闭，8 个外部真实证据 blocker 全保留。dry-run 实测 **8 单元/9 attempts，0目录、0子进程、0模型调用**。这不证明 REAL_RUN、parity 或当前生产网关合规 |

本文件只能在实际命令与产物存在后追加结果；不得把 `tasks.md` 的勾选或规格中的目标值回填为实测结果。

## 通用时间分段充分性修订（2026-11-16）

### 设计与契约结果

- 新增 T166–T169 工作包，分别承接真实源帧/PTS、边界三帧精修、动作/结果与通用时间分段、v2 独立评测；**T166 已完成机制实现与离线反例，T167–T169 尚未完成**。真实生产接线与真实素材验收仍未完成。
- 新增 [source-frame-locator.schema.json](./contracts/source-frame-locator.schema.json) 与 [temporal-segmentation.schema.json](./contracts/temporal-segmentation.schema.json)，统一 SourceFrameLocator 命名；raw PTS 与规范化媒体时间分离，覆盖 CFR/VFR、非零/负 PTS、B 帧、丢帧、seek、前/中/后帧、非对称边界区间、动作五态、结果观察、结束可见性、other/content unknown/observation unavailable 与政策置信度。
- 扩展 InstanceLedger、Observation、Citation、Coverage 和 Provider manifest。旧 source_frame=null 仅作 legacy/unverified；新精确边界/强否定必须有实测定位。Provider 1.0 保留 legacy，1.1 才强制 claim_support、源帧/实际输入清单与 evaluation_only；evaluation_only 不得冒充生产 active/certified。
- [thresholds-v1.json](./eval/thresholds-v1.json) 保持原文和原 hash `d88491397d5cc5f5e5081c2286e2c091388951bd9aec790dc58adf93365c3da3`；当前 [thresholds-v2.json](./eval/thresholds-v2.json) 经 T177 增补（不降低 0.05 阈值、补充单侧 95% Clopper-Pearson 上界与 n=30 provisional 诊断界定，`heldout_results_seen=false`）后的 canonical freeze hash 为 **`e56d562d0e6a3ba1eeee2ce17fcdb6d3bdea92221af1e338443ed91f0cfdbde2`**，budget hash 保持 `6cbf7736eb22665fbdd3371c8afa76fda6100283895bf3445b223b24f337fb94` 并可重算。
- v2 保留 80 例和 40/40，但收紧为至少 8 个多段 temporal_state（dev/test 各 ≥4）、至少 10 个动作/结果反例（dev/test 各 ≥5、五类各 ≥1）；原 50 例加 4 个 dev 多段共 54 例双标/adjudication。split/bootstrap 统一 `source_group_id`，v1/v2 配置、成本和成绩不得混报。
- 注册八臂不等于 fresh 八臂：fresh 有效为 unified + single_frame + uniform_frames + fixed_window_pipeline + dense_full_clip + no_index + no_verifier；no_memory 仅 longitudinal，real Provider 另组且不进入受控 max。dense 先做零模型 L0 全时覆盖并记 CPU，再做 once/fixed-batch，标准≤45/叙事≤90，解码/模型输入/语义成功分列。
- 新增 [evaluation-input-manifest.schema.json](./contracts/evaluation-input-manifest.schema.json) 与 [check_investigation_eval_manifest.py](../../scripts/check_investigation_eval_manifest.py)，强制 80 个唯一案例、source_group 成员/split/hash、实际配额、54 例双标、有效臂，以及 dense 逐调用帧数、载荷、attestation/hash 一致性；`dataset|dense` 共用同一校验器，不再只验证 manifest 路径。
- 复审指出的 9 项 HIGH 已补永久反例：v1/v2 混用、SourceFrameLocator 依赖、interrupted 缺过程、other 缺原因、high 条件被标 low、空 localized/GT 边界、空 longitudinal 历史、dense 计数造假、v1 active Provider、VerificationRecord 缺分面与重开目标。最强基线 bootstrap 采用 selection-aware 每 replicate 重选 max；T070/T077 不再标 `[P]`。
- v2 B0 在原 24 例基础上追加 M25–M32，目标为 32/32；**这只是冻结的mutation设计，B0 尚未执行**。多段指标冻结为必报但不事后造阈值：label macro-F1、matched-only/coverage-adjusted IoU、边界 MAE/p95、活动/结果分面、unsupported claims 和 selective risk。

### 本轮实际离线验证

| 检查 | 结果 | 证据口径 |
|---|---|---|
| 全部 session 与既有架构/Trace 回归 | **128 passed** | `tests/unit/session tests/contract/session test_session_setup_manifests.py` 加 migration/run-events/parity/dispatch/no-ladder/traceability 七组；MECHANISM，不是模型质量 |
| 新时间/Provider/协议正反例 | 包含在上述 107 中 | 覆盖未验证 PTS、未知 seek 误差、缺三帧、completed/interrupted 缺过程、动作≠结果、unavailable≠content unknown、模型自报置信度、Provider evaluation_only/active、v1/v2 profile 混用、dense 缺实际输入 manifest/逐调用计数或 hash、fresh/空历史，以及 80 例合法组成、重复案例、split/hash 泄漏、缺多段/五类配额和双标 |
| lint | **PASS** | `ruff check tests/unit/session/test_eval_protocol_v2.py tests/contract/session/test_temporal_action_contracts.py tests/contract/session/test_evaluation_execution_protocol.py` |
| JSON/Schema | **17/17 文档解析，全部 Schema meta PASS** | contracts + eval；另 041 `validate_examples.py` 仍为 **8/8 valid、7/7 invalid rejected** |
| FR/SC/任务与链接 | **91 FR / 27 SC / 169 tasks；本地 Markdown links PASS** | Setup 仍只有 T001/T002/T003/T004/T006/T007/T008 七项勾选，T005 未勾选 |
| 架构零增长 | **PASS** | `check_session_architecture.py --check`：107 files，legacy no-growth；不表示 session-only 已统一 |

### 独立复审闭环

- 原独立 SDD 复审最初报告 **0 CRITICAL / 9 HIGH / 2 MEDIUM**；后续又指出统一臂预算、额外 dev 多段、dense 时间空洞和完整 scope 四类残留。逐项修复后，原复审代理最终确认 **CRITICAL=0 / HIGH=0 / MEDIUM=0**。
- 最终反例同时覆盖统一臂单独不同模型/预算、第五个合法 dev 多段、错误 max_gap、乱序/跨批重叠、裁头/裁尾/仅中间覆盖，以及合法连续 fixed_batch；不是只做负例全拒绝。

### 仍然 BLOCKED / UNMEASURED

- **T005** 仍缺当前工作树同媒体、同指纹 REAL_RUN parity；没有把历史快照提升为当前 parity。
- **041 T001–T019 已完成**，043 T009 offline Trace adapter、T020 Session service 亦已完成；RunRecord/RunLog/API 适配和 WorkingSet CAS/副作用去重联测已通过。真实 PostgreSQL 并发保持 UNMEASURED；没有第二 Trace、Planner、run store 或生产分段管线落地。
- B0 v1/v2、54 例双标、80 GT freeze、真实 dense/统一 Agent/Provider 对照、独立内容复核、长视频/多源/ASR/浏览器验收均未运行。
- 本轮生产修改仅限上述前置合规与受控执行接口；未观看或重新标注用户示例视频，也没有任何“达到/超过友商”或通用/专科准确率结论。

## 2026-11-16 offline-only 实施续记

### 契约交叉审计修复

- 独立交叉审计初审为 **0 CRITICAL / 10 HIGH**。已统一 041/043 writer 状态与 T009→041 T004/T005/T011 依赖；G0 未关闭前只允许 offline-only；ToolInvocation 分离标准 TraceRef 与 invocation_event_refs，executing 允许零成本 entry、终态强制成本、late 允许 rejected/superseded；strict_success 增加 reasoning_valid；spend 与评测 API 增加配置 hash 批准及 unknown 阻断。另冻结空 Trace bootstrap、共享事务/Trace-first 对账和确认流语义。
- `tests/contract/session/test_invocation_contract_remediation.py` 与 evaluation protocol 相关反例合计 **21 passed**，scoped ruff PASS。真实 revised→late projection 与 spend projection 由 041 T012 继续收口，不用手工改字典冒充闭环。

### T025/T026/T027/T033 离线评测核心（MECHANISM，不是 B0 成绩）

- `eval/investigation/schema.py` 实现 EvaluationCase/Outcome/ExecutionProtocol/HistoryManifest typed 校验；`score.py` 实现九类互斥分类和严格成功，reasoning_valid=false 不得成功或认证；`outcomes.py` 实现分母守恒、missing/duplicate/timeout/crash/cancel、BLOCKED/INCOMPLETE 和 null 比率；`metrics.py` 实现逐题 pass@1/pass@3/pass^3/pass^5 与宏平均及非法 n/c/k 拒绝。
- 四个新测试文件 **89 passed**，既有 execution protocol **18 passed**，合计 **107 passed**；scoped ruff **PASS**。这些只证明确定性契约和数学计算，B0、真实模型、独立 GT 与质量结论仍未运行。

### T034 与 T169 多段指标/聚类统计（MECHANISM）

- `segment_matching.py` 使用 Hungarian 求 source+label、IoU=0.5 的最大总 IoU 一对一匹配，非贪心；输出 label macro-F1、matched/coverage-adjusted IoU、起止 MAE/p95、required recall、activity/outcome 分面 P/R 与 unsupported rates。未匹配/越界预测保留 FP、coverage 零贡献和 unsupported extra，零分母 null。
- `statistics.py` 实现 source_group 整簇 paired bootstrap、每 replicate 重选最强基线并重算 segmentation/F1/IoU/边界 p95，PCG64/seed=20261116/10000/percentile；risk@100/80/50 与 AURC。SC-008 限定 fresh test_general_30@2、三类题型和六条预注册 fresh 基线，排除 Provider/no_memory；attempts_are_independent_samples=false。
- 两个新测试文件 **18 passed**，与 metrics/score/outcomes/protocol 组合 **109 passed**（lead 复验）；Hungarian 另对 1600 个随机小矩阵穷举最优值交叉验证一致；scoped ruff **PASS**。B0、真实模型和 GT 仍未运行，quality_conclusion=null。

### T031/T032/T169 B0 v1/v2 实际 falsification 门

- lead 独立执行 `scripts/eval_investigation.py b0`：**b0-mutations-v1 = 24/24 recognized，b0-mutations-v2 = 32/32 recognized**，均 `status=COMPLETE / gate_pass=true / exit=0`，作弊臂 strict_success=0，rate=0。M21=BLOCKED/null，M22=INCOMPLETE 且 planned=2/recorded=1，M23 unknown=null，M24 零分母 ratio=null。
- v2 共 44 条 prediction evidence rows：31 个作弊预测 + 13 个正/unknown 对照；M25–M29 均有 cheat/positive/unknown，正对照可 complete_correct，永远拒答不能过关。意外 missing/duplicate/作弊成功/未知填0/预检失败均有非零退出测试。
- 独立第二次 v2 运行中，`report.json`、`scorecards.jsonl`、`predictions.jsonl` 与首次 **逐字节一致（final_replay_diff=0）**：report SHA256 `703eb05577b1064d60c3d694d97c33827dd8d5b7e5928204e9f379f60cf5d61f`，scorecards `365e03907ef7e454cfc81afd6bee91cb371303e7f93379f288f4356ae03cacb8`，predictions `b368c8ff91e02c8b161ca9a723089cd1a630d66411907b3656d1fe328e7f947b`。
- `tests/falsification/test_investigation_b0.py` → **25 passed**；完整 B0 相关 scope **186 passed**；scoped ruff **PASS**。证据位于 `var/eval/investigation-session/b0-v2-lead*`。`real_model_run=false`、`model_quality_result=null`：这只证明评测器有牙齿，不是独立 GT、模型准确率或 Provider 成绩。

### T028/T029/T030 独立性、引用与内容复核（MECHANISM）

- `independence.py` 实现 human gold vs regression、dev/test source_group/scene/hash/近重复、task/report/witness 防泄漏；fresh 禁止全部预存案例级派生物，current-attempt manifest 强制 run/attempt/raw-media/artifact/producer/parent provenance；longitudinal 校验七指纹、stale index、审批/撤回和 arm-history 绑定，不能进入 fresh 认证。
- `citations.py` 通过注入 resolver 原子校验媒体 hash、timebase/时间、实际帧、artifact hash 和成功覆盖；所有读取显式 tenant+user，跨租户/跨用户/越权/不存在同形双语 404，accessible 与 content_support=not_checked 分离。
- `review.py` 实现实际证据读取的 formal/content/reasoning/independent 四层复核；同模型或同上下文不独立，未复核/不支持/无法判定阻塞 strict success，改判保留 revision/双语理由/证据/reviewer 并 reopen；no_verifier 只关闭内容/独立层。
- 三个新测试文件 **72 passed**；与既有 schema/score/outcomes/metrics 合计 **161 passed**（lead 复验）；scoped ruff **PASS**。只使用合成数据与 resolver，不是实际模型内容复核成绩。

### T038 独立标注协议与 manifest schema（MECHANISM）

- `043-annotation-protocol@2` 已覆盖匿名实体、独立 raw-media gold、实测 PTS manifest、source_group 切分/聚类、多段 lifecycle/outcome/end_visibility/边界区间、五类动作结果反例及正/unknown 对照、54 例双标和 adjudication 实例映射、冻结/变更历史。`manifest.schema.json` 固定 80 例、40/40、配额、七基线/统一臂、v2 profile 和预算/指标结构。
- `tests/contract/session/test_temporal_action_contracts.py` → **47 passed**，含合法 80 例组成、重复案例、split/hash 泄漏、多段/五类配额、双标、dense 与 v1/v2 反例。协议完成不代表任何真实标注已采集；80 GT 与 54 例双标仍 NOT RUN。

### T022/T023 复合技能与双语错误（MECHANISM）

- `compound.py` 复用同一 ToolInvocationWrapper，父子调用共享 trace/run 和 parent_invocation_id；子步骤 receipts 区分 planned/actual invocation，子证据/覆盖/成本只由子级写一次，父级只存引用和自身 tool 成本。子失败/未执行/迟到不能父成功，无第二 Agent/Planner/run store。P0–P6/统计/监测/superpod/电影仅 descriptor，未执行媒体/模型。
- `errors.py` 与 `_SESSION_STRINGS` 覆盖 Session 状态、停止原因、交付/Provider 状态、capability gap、预算/批准、Trace 上游、迟到与复核错误；错误详情仅允许 question/gap/alternative/revision/TraceRef 白名单，秘密、raw prompt、CoT、工具原文 fail closed。
- `tests/unit/session/test_compound.py tests/unit/session/test_invocation.py` → **24 passed**；`tests/unit/session/test_errors.py` → **6 passed**；`check_i18n.py --check` → **556 keys / 1262 pairs / missing=0**；scoped ruff **PASS**。

### T019 确定性停止门（MECHANISM）

- `stop.py` 实现 StopPolicy.evaluate/evaluate_working_set/apply_reopen：required 子目标终态、Claim 类型证据政策、formal/content/reasoning 实际复核、否定覆盖、required 交付、替代解释、未撤回和合法停止理由全部满足才 answered。
- 预算/迭代/时间上限→partial；unknown balance/缺核心状态→unknown；capability blocked→blocked；模型自称完成、过滤后 rejected Claim、证据撤回、关键假设否证均不能绕过，相关子目标追加 revision 重开。continue 只在存在 next_actions 且资源/能力允许时为 true。
- `tests/unit/session/test_stop_policy.py` → **27 passed**；与 contracts/state/budget/evidence/coverage 组合 **89 passed**（lead 复验）；scoped ruff **PASS**。T056–T058 的生产接线与 progress 检测仍是后续任务。

### T010/T011 会话合同与 WorkingSet（MECHANISM）

- `contracts.py` 实现 TaskContract、QuestionGraph、验收判据和子目标状态机：空图、悬空依赖、环、不可达 required、非法完整终态均拒绝；transition/close/reopen 追加 revision，undeterminable 只有显式 refutation 判据+证据才可完整关闭。
- `state.py` 实现 WorkingSet、EntityGraph、HypothesisSet、EvidenceGraphRef、DeliveryState、revision history、late merge fence、负记忆审批/撤回与压缩声明；revision 0 空游标和首个 planned 后 last_seq>=1 分离，不分配 seq、不保存第二事件账。
- `tests/unit/session/test_contracts.py tests/unit/session/test_working_set.py` → **23 passed**，含权威 JSON Schema 校验；scoped ruff **PASS**。完整 V30/CAS/Store、Coverage/Budget 与生产 replay 仍属后续任务。

### T012/T013 V30 与 Session/WorkingSet 仓储（MECHANISM）

- V30 新增 WorkingSet、EvidenceEdge、CoverageObservation、DeliveryItem 表及 investigations/observations/findings 增量列与单 current/revision/partial unique 约束；SQLite/PostgreSQL 同义，V30/V31 可按任意先后逐版本补跑。未创建 Trace 表、未回填旧业务数据，回滚非破坏。
- `InvestigationSessionStore` 实现 Session/WorkingSet API、revision 0 空头、revision 1 初始化、单 current、expected_parent_revision CAS、会话头 CAS、TraceRef 属主/事件/单调游标、根会话自指与子根继承、迟到拒绝；current 只读会话头，绝不取 Trace 最大 revision。旧 `{}` TraceRef 只读并返回 trace_upstream_unavailable。
- 两个 Store 测试文件 **12 passed / 2 skipped**（PG live unmeasured）；与 T010/T011/T016、V31 与 legacy 对账组合 **64 passed / 3 skipped**（lead 复验）；scoped ruff **PASS**。架构检查精确豁免该 WorkingSet Store，其他 AdditionalRunStore 仍拒绝。

### T017 工具执行 wrapper（MECHANISM）

- `invocation.py` 实现 ToolDescriptor/PlanRequest/ExecutionOutcome、ToolInvocationWrapper 与 ExecutionLeaseStore：typed schema 决定 `{}` 合法性，批量计划拒绝共用理由；pending 确认后生成新的 approved plan revision + 新 invocation，revised/superseded 不隐式批准。
- 执行租约、计划/执行幂等和 041 状态机共同防 Provider 副作用重复；迟到/取消/跨 revision 只写 late_rejected，Observation/Coverage 只 quarantine。executing 零成本合法，终态至少一条，缺失用量写 unknown entry；直接和工具内部 VLM 均入同一 041 Trace/BudgetLedger。
- spend 由 wrapper 重算 estimated>=threshold，审批绑定 config_hash；价格/币种/阈值/余额/预估 unknown 时未批准支出严格阻断。`tests/unit/session/test_invocation.py` + budget + 041 conformance → **39 passed**；scoped ruff **PASS**。真实模型/网关未运行。

### T014/T015 证据图与覆盖（MECHANISM）

- `src/panoptes/evidence/graph.py` 实现 typed Observation/Measurement/Relation/Claim/Citation、Claim 类型政策、机制边主体/客体/时序/机制证据/替代解释硬门，以及 append revision/supersedes/as_of；全局 measurement 不得补因果。
- `src/panoptes/evidence/coverage.py` 实现六分区、实际 timestamps、含两端 max_gap、同 question+ROI+modality+source/timebase 投影、失败补偿、失败历史与 unknown 补集；101 秒仅 12 帧、错误 ROI/模态/问题或未验证 source frame 均不能通过强否定。
- `tests/unit/session/test_evidence_graph.py tests/property/test_coverage_cube.py` → **22 passed**；scoped ruff **PASS**。Store 与生产 runtime 未由该任务冒充完成。

### T016 统一预算账本（MECHANISM）

- `src/panoptes/agent/session/budget.py` 仅消费 041 finished/audit-only late-result 成本 entry，覆盖 direct/indirect model、tool、local compute、media decode、storage；未知维度聚合为 null，真实零才写 0，间接模型保留父 invocation，closed 只接受迟到审计对账。
- spend 按金额/币种/阈值/余额与配置 hash 批准，unknown 阻断未批准非必要支出；执行中无 entry 合法，终态空 entry 拒绝。`tests/unit/session/test_budget_ledger.py` → **17 passed**；与真实 041 projection/invocation 组合 **26 passed**；scoped ruff **PASS**。

### T166 真实源帧时基（MECHANISM）

- `src/panoptes/media/source_frames.py` 已实现 typed SourceFrameLocator、SourceTimingEvidence、SeekMeasurement、FrameAcquisitionCounts 与 SourceFrameLocatorManifest。独立解码/current-attempt/legacy-unverified 分离；raw PTS 与规范化媒体时间分别保存；CFR 只有实测锚点与 calibration 才可补间；legacy `frame_no/fps` 只可 estimated/unverified，boundary_eligible=false。
- 契约新增 current-attempt acquisition：decoded、首次模型输入、重试追加输入、语义成功分列；模型输入必须引用 actual-input manifest，语义成功不得大于模型输入（含重试），seek 失败/未知误差必须为 null。
- 实际命令：`PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:src .venv/bin/pytest -p no:cacheprovider tests/property/test_source_frame_pts.py tests/contract/session/test_source_frame_locator.py -q` → **13 passed**；相关 temporal/action/invocation 组合回归 **63 passed**；scoped ruff **PASS**。覆盖负/非零 PTS、VFR、B 帧、丢帧、EOF、重复 PTS、CFR 插值、seek signed/absolute error、错误源/timebase、未知计数与解码≠模型输入。
- 这些是合成帧/manifest 的机制证据，不是实际 ffmpeg/OpenCV 全路径测量，也不证明真实动作边界准确率；REAL_RUN、长视频和独立 GT 仍未执行。

### T168 通用时间分段与动作/结果（MECHANISM）

- `actions.py` 实现 PhaseEvidence、ActionState、EvidenceConfidence、BoundaryUncertainty 和 InstanceLedgerEntry：completed 需要前/中/后+visible end；interrupted 需要过程+直接 after/counter+visible end；outcome succeeded/failed 必须独立 outcome_observed=true，动作完成不补写结果。
- `segmentation.py` 实现 TemporalSegmentationResult、四态 resolution、T167 review 投影、政策置信度和 typed 回写引用。出现/接触/后态/尝试不自动升级动作/结果；other 不吸收 unknown；sampling/decode/vision/provider/roi/timing/boundary 失败只进 observation_unavailable；content unknown 必须有实际可读证据。producer_score 仅 uncalibrated/calibrated 元数据，不影响 high/medium/low，unknown/unavailable=not_applicable。
- 回写只使用 typed Observation、既有 EvidenceGraph/CoverageObservation 引用与 InstanceLedger 投影，未新增 Store/Service/runtime/第二执行路径。
- `tests/contract/session/test_temporal_segmentation.py` → **28 passed**；加 temporal_action/source_frame/boundary 相邻回归 → **99 passed**；scoped ruff **PASS**。真实内容复核与完整强否定门仍属 T071/T104–T107，真实媒体质量未测。

### T167 候选边界精修（MECHANISM）

- `src/panoptes/agent/session/boundaries.py` 实现 CandidateBoundary、实际 BoundaryObservation、逐轮 BoundaryRevision、非对称 BoundaryUncertainty、BoundaryReview/Refinement 与 coverage_commit_eligible。工具窗口/候选 evidence 不直接成为真值；只有完整实测复核可 localized。
- 前/中/后帧按 presentation order 复核并逐轮缩小邻域，保存 Observation、修订、stop_reason、iterations；VFR/负 PTS 可用，synthesized/unverified、错源/timebase、缺帧、解码/语义失败、遮挡、切镜和右截断均回滚到较宽区间并拒绝成功覆盖。
- `tests/unit/session/test_boundary_refinement.py` + T166 两个测试文件 → **28 passed**；scoped ruff **PASS**。正向与失败结果均通过 temporal-segmentation BoundaryReview schema；真实媒体边界质量仍 UNMEASURED。

## 2026-11-16 后续离线实施批次

### T018/T020 前置运行时

- `runtime.py` 复用 HarnessRuntime/PanoptesAgentRuntime.harness，不调用旧 run 前置规划；同一工具目录和 ReAct，run_log=None，实际 typed observation/coverage/cost 才投影，复合 family 只合并一次 revision。两种假模型工具序列均恰好 3 次模型 HTTP，无前置 Planner。adapter+budget+invocation+stop+state → **76 passed**。
- T020 Session service 正在该接口上实施，未以 adapter 完成代替 service 完成。

### T021 旧 WorkingSet 迁移

- `migrate.py` 对旧 InvestigationState/ReAct coverage/slots 做确定性只读迁移：revision 1 标 `new_projection_not_legacy_revision`，缺 revision/provenance 保持 unknown/loss；七指纹局部失效，撤回传播到 Claim/实体/实例/coverage/假设/交付，未审批/stale 负记忆禁入；不调用 041 writer、不建第二账。
- 新测试 **18 passed**；与 session/trace 组合 **199 passed / 1 PG skip**；scoped ruff **PASS**。

### T035/T036 运行与七类基线

- `run.py` 实现 canonical 配置指纹、逐 attempt JSONL、离线 replay、unknown 成本聚合和配置/估算/批准 hash 门；支出 attempt 禁止重执行。
- `baselines.py` 实现七类注册臂及 fresh/longitudinal/Provider 分组、工具/载荷/历史/索引/复核守卫；dense 先零模型 L0 再固定密度 once/fixed-batch，逐 call PTS/max_gap/载荷/decoded/model-input/retry/semantic-success 和 CPU 对账，standard≤45/narrative≤90。
- Scoped **42 passed**，相邻 eval/source-frame 回归 **156 passed**；另有 46 帧/2批/1 retry 的 manifest 交叉校验零问题。全部 fake executor，未跑模型/Provider/媒体/网络。

### T043 评测 API、冻结与报告

- `evaluation_api.py` 实现 case validate、evaluation run 创建/读取/outcomes，tenant+user、同形 404、双语、幂等；已挂载 `create_app` 并有路由契约，默认真实请求 BLOCKED，只支持显式 offline_fake。
- `report.py` 与 CLI 实现九类/交叉表/pass指标/分段指标/聚类CI/支持数/成本与失败成本，覆盖 252/288、1050/1200、1400/1600、2800/3200 和 Provider N×5×1；支出绑定配置/估算/批准 hash，unknown 不放行。
- 新 API/report/CLI **16 passed**，B0+T043 **41 passed**，dataset/dense **47 passed**，全部 scoped ruff PASS；合成80例 lint/freeze/重复freeze/冻结后lint/dense/history 全过。`real_model_run=false`，正式挂载与真实运行另列后续。

### T047/T048/T049 子目标与假设工具

- NLU 仅提取 TaskContract，不含 ops/path/tools/executor；update_question_graph/update_hypotheses 提供空图/环/依赖/验收/终态/证据/替代解释/可证伪动作与 revision 硬门，未审批/撤回负记忆拒绝。
- 两个新测试文件 **12 passed**，相邻契约/WorkingSet/Stop/dispatch **74 passed**；scoped ruff **PASS**。

### T058 无进展检测

- `progress.py` 按语义差分计算 Observation/Coverage/Measurement/独立证据/子目标闭合 delta；失败、迟到、无效测量、换ID同结果不增益，同 invocation 幂等、同ID异内容冲突。默认连续2/3/4/5次建议 change_window/change_method/backtrack/stop，只给类别，不生成第二 Planner。
- 新测试+StopPolicy → **37 passed**；scoped ruff **PASS**。

### T069/T070 真实覆盖与失败补偿

- scan/dense/zoom/measure 已接入 SourceFrameLocator、ROI、方法、问题、decoded/model-input/semantic-success；成功视觉覆盖只含实际模型输入且语义成功帧。无实测 PTS 保持 synthesized_unverified。
- VLM空响应/失败写 failed，文本后处理失败通过 committed/withdrawn compensation 撤销成功；旧六分区和 typed Cube 均不保留 inspected/measured。scoped **68 passed**，邻接 **73 passed**；scoped ruff **PASS**。

### T077 动作实例与归因

- 仅 activity_observed=true 且有直接 process 证据才建动作候选；actor_entity_id/actor_candidate_ids互斥，跨轨/ID switch不拼接，无证据保持unknown；错误测量对拒绝，无效测量只作候选不计数。
- merge/split/revise/reject 保留最早实例ID、ordinal、revision/supersedes，split需两个独立证据支持的replacement，不能复用同一测量制造两次计数。
- 新增13项，相关 ledger/segmentation/继承/parity **98 passed**；scoped ruff **PASS**。`timeline-ledger.json` 对 Instance 加法加入 action_instance 并重算 contract SHA。

### T086 严格证据矩阵

- strict_success 同时校验语义、证据访问/内容支持、trace、reasoning、子目标与交付；嵌套反例收紧顶层布尔，跨租户/未复核/不支持 fail closed。多段 IoU=0.5 required匹配及类别/参与者/lifecycle/outcome/边界全过才可语义正确，额外unsupported段可见且阻断。
- 新增 **34 passed**；scoped 相关 **257 passed**；scoped ruff **PASS**。B0 M19 的交付缺失分类为 incorrect_answer，M32 的 scope/self-confidence 为 false_confidence；修复后 v1/v2 三份证据 SHA 与初版完全一致，未改变成绩消错。

### T055 真实交付校验

- `delivery.py` 实现 ArtifactRecord/ClaimRecord/LocalArtifactResolver、DeliveryValidator、declare_missing、supersede_withdrawn_deliveries 和授权 download_ref；检查真实普通文件、MIME、SHA256、大小、content_type、创建/修改/校验时间、tenant+user 和 Claim revision/as_of。
- delivered 必须五项适用 validation 全 true 且 checked_at 有效；required missing/failed/cancelled/building、文字替代、路径穿越、symlink、错hash、越权均失败关闭。撤回保留旧 revision，旧交付 superseded 且 stale；下载不返回路径、媒体字节或公开签名 URL。
- 新测试 **29 passed**，与 WorkingSet/StopPolicy 组合 **69 passed**；scoped ruff **PASS**。这是临时真实文件的机制证据，不是 SC-017 的20个真实案例。

### T065/T066/T068 证据适配、持久化与机制硬门

- `evidence/adapters.py` 将视觉/检测/跟踪/测量/OCR/ASR/检索/人工输入统一为 typed Observation，保留 raw artifact、method/provider/version、时间/ROI/validity/semantic status 和 SourceFrameLocator；失败不被空结果或显式成功掩盖。
- `EvidenceGraphStore` 复用 V30 observations/findings/evidence_edges/delivery revisions，支持完整 typed graph round-trip、不可变 Observation、Claim append revision/supersedes/as_of、撤回→历史报告stale和交付superseded；所有内容 tenant+user，同形404。
- 旧 `reasoning/link.py` 只输出 before 时间回放，measurement_available、双独立观察和 corroboration group 不再自动产生 triggers；真正机制只能走 EvidenceGraph typed subject/object/predicate/time/evidence/alternative bindings。
- 新测试+T014+旧link回归 **36 passed**；scoped ruff **PASS**。生产 controller 退役与 core cutover 仍按后续任务验收，不由库实现代替。

### T020 InvestigationSession service

- `service.py` 实现 InvestigationSession create/turn/cancel/resume/rebuild/get：非空 QuestionGraph、041空Trace bootstrap、首个planned后revision1 WorkingSet；同一ID跨turn共用Trace。CAS+执行租约+请求幂等，同键同体不执行、异体idempotency_conflict；Trace-first CAS失败从最后快照after_seq重放。
- 取消后不发新计划/Provider；旧revision只late_rejected，证据/覆盖quarantine，成本audit-only。resume/rebuild不执行Provider、不重复媒体/模型/写副作用，终态会话头也恢复。StopPolicy四态与三类reopen有界重入。
- 新测试 **17 passed**；与runtime adapter/contracts/state/invocation/stop/store组合 **94 passed / 1 PG live skip**（lead复验）；scoped ruff **PASS**。无第二Planner/事件类型/表或第二writer；真实模型与PG未测。

### T071 问题相关强否定门

- StopPolicy 将 Claim/QuestionGraph 映射到 CoverageCube.assess_negative：按 source/window/ROI、所需模态、实体/tracklet、有效对照和测量要求逐项评估，所有分支同时通过才允许强否定；任一方要求测量即强制测量。
- 有 Cube 时以 typed records 为权威，预填旧 allowed=true 不再可信；partition-only 秒数快照不能作强否定。时间覆盖按实际记录窗口并集计算，必需测量独立检查，不被 inspected 遮蔽。
- 稀疏/局部ROI/错对象/错模态/无效测量/失败/撤回/unknown、缺typed Observation或model_input_unverified均不得 negative_ready；合法 scoped 否定与合理 unknown 分别保留。
- 新测试+coverage truth+StopPolicy+CoverageCube → **72 passed**；scoped ruff **PASS**。

### T009/T076 Trace adapter 与匿名实体时间线

- 043 T009 已由 041 T001–T019 的实现关闭：唯一 writer/reader、迟到隔离、RunRecord/RunLog/API adapter、空Trace bootstrap和ToolInvocation conformance均通过；没有 `harness/trace.py`、第二事件表或调用方seq。
- `entities.py` 是 `entity_tools.py` 的稳定 facade：detection/tracklet/candidate/unique entity分别计数；外观/ReID只给continuity候选，跨轨和ID switch拒绝合并，显式证据才能confirm unique。Holding/Handover必须绑定物体、Holder、双方tracklet和可见交接边界，撤回追加revision并传播，unknown不是无Holder。
- `ActorCause` 直接读取动作自身actor_attribution，只有明确行为者+同过程轨迹+同动作窗口的有效机制Relation才支持因果，外观/时间相邻不升级。Timeline保留原六态和to_dict，新增revision/ordinal/versioned投影，ID switch失败前不改时间线。
- 新增及旧兼容测试 **90 passed**，下游时间线/台账 **30 passed**；lead 与动作/分段/ledger组合 **107 passed**；scoped ruff **PASS**。真实媒体ReID与因果质量未测。

### T055 支撑：交付 builder 与 Session 工作台（不替代 T062/T064/T155）

- `loop/deliverables.py` 支持报告/截图/片段/标注/裁剪实例清单的 DeliveryBuildRequest/Builder；显式 delivered 只进入 validating，再由 DeliveryValidator 做真实文件/属主/MIME/SHA/大小/时间/Claim校验，planned保持pending，下载只对delivered+全validation+安全API ref开放。
- `web/app/session.js` 提供 Session/Trace/Claim/Evidence/Coverage/Budget/Delivery 七组件和 planned/executed/rejected/failed/partial/unknown 六态；planned明示未执行且不计完成，unknown成本不显示0，中英语义一致，API/Trace只通过注入request/041 loader，无猜测URL。
- 交付测试 **51 passed**；Node syntax/ESLint/Prettier PASS；`check_session_workbench.py --require-browser` **13/13 offline checks PASS**，`service_started=false`，未启动真实服务。`check_i18n.py` 556 keys/missing=0。真实API=cutover后的T062/T064，真实浏览器验收=T155。

### T054 旧 ReasoningController 退役

- 生产 `run()/run_reasoning()` 默认在读取 index/vision/memory/interpreter/DB/writer 前返回双语 `legacy_reasoning_controller_retired`，planned/executed为空；只有显式 `offline_replay=True` 或 `session_delegate` 可运行。删除 `_call_plan_tools` 与本地 `_write_memory`，负记忆必须approved+未撤回+索引匹配，历史投影保留Observation/Measurement/Citation。
- 新 retirement/mechanism/link测试 **17 passed**；历史时序样本改为显式 offline replay 后 **14 passed**，退役默认路径不写negative_findings；`assess` 只有带subject/object/predicate/time/evidence/alternative绑定的机制才可 sufficient。无全局measurement→triggers。

### T104–T107 四层内容复核

- `session/verify.py` 分别记录形式/实际内容/推理/独立验证，按occurrence/process/completion/outcome/boundary/actor分验；实际读取像素/音频/轨迹/Measurement/OCR/ASR/模型原话，检查actor/target/ROI/测量对/窗口/原因段/SourceFrameLocator/非对称边界，completed不自动confirmed。
- `roles/pixel_review.py` 和 `artifact_review.py` 补齐受权前中后帧与原始产物读取，所有输入tenant+user并校验artifact/media hash，不携带历史对话/CoT。同模型或同上下文不独立；unsupported/undecidable/not_performed/非独立均阻塞正文并给结构化reopen，改判追加revision。
- 新验证测试 **19 passed**，scoped unit/integration **179 passed**；另scoped readers **4 passed**，lead组合 **121 passed**；scoped ruff **PASS**。真实模型/媒体内容复核与人工成本未测。

### T087/T089 证据复用与BUILD（T088/T090/T091继续补齐）

- `reuse.py` 严格七指纹+问题/窗口/方法+审批/撤回门后match短路，mismatch/stale全重取；`catalog.py` 缺目录只queued/building/blocked，generation由真实provider或stable stage-key集合提供；`build.py` 支持异步/checkpoint/cancel/resume/迟到/CAS和compact_declared模型自由文本披露；`incremental.py` 按window×ROI×entity×modality补缺，match在planner/answer/model前直接返回。
- scoped **25 passed**，相邻回归 **56 passed / 1 skip**，lead组合 **60 passed / 1 skip**；scoped ruff **PASS**。缺目录旧 `catalog_build_out_of_scope→direct`、Catalog PTS质量与七指纹缓存另按T088/T090/T091关闭，未提前勾选。

### T050–T052 单 ReAct 与核心 Session facade

- `agent_runtime` 删除 `_evidence_plan_hint/_plan_block` 和固定工具序列，`answer_with_fallback` 只执行一次ReAct，失败原样返回；`session/runtime` 要求完整args/why/gain/cost/coverage，`invocation.plan_react` 拒绝共用理由。
- `core.handle_turn` 统一进入 InvestigationSession，按tenant/user/conversation稳定Session ID；多源/追问/交付共享WorkingSet，普通助手/元数据/报告只做兼容投影，intent/shape/ops/ladder不再选择执行器，成功和降级均保留Observation/Measurement/Citation。
- `dispatch` OPS=()，只剩预算/严格度投影；`planning` 删除plan_for/_recipe_for/_generic_steps，persist/issue/confirm/replan仅接受具体tool_invocation。无第二回答执行器。
- T050 scoped 7项、T051/T052 scoped **37 passed**；相关旧fallback/前置规划/开放路径回归 **25 passed**；scoped ruff **PASS**。

### T056/T057/T060 停止、重开与生产恢复

- ReAct `propose_stop` 只提供建议，service在CAS/领域更新后再运行StopPolicy；NoProgress只作输入。unsupported/撤回/关键假设否证在同一Session/run/turn/ReAct带原预算有界重入，迟到/取消仍quarantine/audit-only。停止组合 **79 passed**。
- 作业层使用 lease_owner+token 和 last_consistent_version 原子CAS，mark_running/persist_state/_finish防旧worker，create_job支持Idempotency-Key同体重放/异体409；session_command只调用T020 facade。取消可立即阻止新工具，旧run在revision前进后不再写turn/run finished，resume只重放一致WorkingSet。
- 恢复测试 **50用例**：取消/重启/并发重复HTTP受理/跨revision迟到/旧lease覆盖各10次；组合 **81 passed**；SQLite实测，PG和真实模型/媒体未测，scoped ruff **PASS**。相同证据同时覆盖T101 WorkingSet snapshot+041 replay与T108改判revision+重入，没有 `_finish` 一次性过滤。

### T059 统一生产成本接线

- 工具内 VLM（inspect/read_frame_text/probe_scene/inspect_evidence_frame）全部接入041/BudgetLedger，直接/间接模型分开，媒体decode独立；openjiuwen OCR+VQA插件不暴露次数/usage时明确unknown，绝不写0或硬写1次。
- `platform_tools.compound_execution_outcome/compound_step_descriptor` 为五类复合技能返回真实子步骤成本：indirect_model需父invocation，失败/迟到保留，CPU/wall/decode/storage实测或null，run_pipeline提交时不得把未来成本写0。
- 新增 **10 passed**，相关 scoped **96 passed**（lead复验）；scoped ruff **PASS**。真实网关未跑，T061负责生产注册和完成产物逐步成本回收。

### T079/T080 证据政策与冲突

- `evidence/policies.py` 为全部 Claim 类型提供版本化政策；high_risk必须完整三元组，not_applicable必须双语理由，测量/否定/机制/计数/时序要求明确。
- `evidence/conflicts.py` 保留测量和模型双方证据；只有有效测量可measurement_first，其他只能preserve/manual/unreviewed，冲突不自动confirmed，append-only ledger以最新revision评估body_eligible。
- 新测试 **8 passed**；scoped ruff **PASS**。

### T090 Catalog 实测质量与覆盖

- `catalog.quality.source_quality_gate` 复用 SourceFrameLocatorManifest，记录真实PTS/timing/seek signed/absolute error；decoded/model-input/retry/semantic-success分列，核对Coverage acquisition、ROI/question/method/max_gap/validity与BudgetLedger，unknown usage=null。
- `catalog.stages.canonical_source_stage` 覆盖timebase/shot/detect/track/ocr/asr/embedding/semantic，沿用stage_key/ready跳过/failed重试；质量失败保留真实成本，不写ArtifactStore，compact_declared=true并双语披露unverified_model_text。
- VFR/负PTS/丢帧/seek失败、缺PTS不得精确边界或强否定、decoded≠model-input、manifest/Coverage不一致、缺成本事件均失败关闭；容器fps/duration=hint_only_not_measured_localization。
- 新测试及回归 **124 passed**（代理）；lead 与source/build组合 **49 passed**；scoped ruff **PASS**。

### T062 Session REST API

- 在既有 mount_investigations_api 增加14端点：create/list/get/working-set/turn、get-tool-invocation、confirmations、cancel/resume、evidence-graph/claim-revisions/coverage/budget/deliveries。复用T020/T017/T013/delivery/errors，Idempotency-Key/If-Match/双语/同形404/tenant+user齐全。
- 写工具确认前禁止执行，确认后新计划revision+CAS；超预算在Provider前阻断，unknown余额禁止扩张；Claim追加修订、交付supersede，内部异常不回显secret/原始参数/异常原文。
- 新API **13 passed**，旧investigations API兼容 **10 passed**；相关回归 **41 passed / 1 PG live skip**；scoped ruff **PASS**。app已有mount，生产session_turn_runner/session_tools装配仍按T063/T064验收。

### T091 七指纹缓存复用

- `loop/fingerprint.py` 以内容hash、真实index generation、时基、判据、模型、工具、提示词全匹配才reusable；generation可来自004 id或ready stage-key集合SHA，unknown/mismatch/stale重取，模型/提示词变化不降级复用。
- `frame_cache` v2以文件字节SHA+七项+kind+params生成frames/detection/tracking/OCR/ASR/vector/semantic键，hit直接跳过producer；v1旧字节只读拒绝复用，v2不覆盖。撤回/pending/无完整指纹均拒绝。
- 新测试及frame/reuse/media回归 **52 passed**；scoped ruff **PASS**。旧033允许unknown index/模型提示词变化复用的断言需按strict语义迁移，不能放宽。

### T093/T094 全量继承与负记忆审批

- `resume_working_set/restore_working_set` 复用T013 store，原生WorkingSet直接恢复，revision0 legacy才走T021迁移；只读不追加Trace/revision/成本。`inherit_working_set` 继承实体时间线、实例台账、假设、Claim、覆盖、子目标、交付和完整预算，七指纹按证据依赖局部失效，撤回传播，未审批/stale负记忆只进review元数据。
- 同一Session恢复不重复迁移/解码/模型计算，失效投影=restoring不伪作新current revision，历史成本unknown=None。
- `learning.py` 统一pending_review→approved→active：record id、证据、真实代际、reviewer/approval time/scope完整才可激活；pending/approved-not-active/rejected/withdrawn/stale/未审批均不得跳过或进规划上下文，控制器退役保持。
- T093+T021 **32 passed**，旧033 inherit/multi-turn/mode strict语义 **55 passed**；T094相关 **39 passed**（1项旧approved-not-active断言已修正）；scoped ruff **PASS**。

### T061 生产复合工具包装

- P0–P6/统计/监测/superpod/电影索引均注册为可分解复合工具，复用同一ToolInvocationWrapper/CompoundSkillExecutor。普通wrapper可从arguments["steps"]恢复完整子intent，显式PlanRequest亦可；全部args/why/gain/estimated_usage/coverage/parent-child保留。
- 子步骤失败即停，pending write只有planned无executed；迟到产物/覆盖/成本独立audit_only，不进入accepted引用。完成产物先过T055真实文件/type/SHA/size/owner/download校验，再生成typed Observation和Delivery receipt。
- 普通ReAct父参数每个steps[]必须提供capability_id/args/why/gain/gap_kind/estimated_usage/coverage/idempotency_key；异步提交返回compound_step_incomplete，不算完成或零成本，未知成本由T017全维unknown entry。
- 新测试+runtime/compound/cost **32 passed**；scoped ruff **PASS**。真实模型/媒体质量未测。

### T102 纵向记忆消融评测

- `run_longitudinal_memory` 实现三轮 unified/no_memory 配对，首轮只留痕，第2/3轮比较严格成功率、media/model重复计算、维护成本和source-group聚类bootstrap；history manifest逐项origin/artifact/七指纹/answer_like/gold隔离/审批/撤回/no-gold读取校验。
- 无真实历史、缺轮、gold/witness泄漏或运行时非法记忆读取均INCOMPLETE/null；no_memory误进fresh为BLOCKED，longitudinal SC-008/009 eligible attempts恒0。成本批准绑定config+estimate hash，attempts/plan/history/report支持零差异replay。
- 新集成 **13 passed**，联合B0/GT/独立性/基线 **106 passed**（lead复验）；scoped ruff **PASS**。`real_model_run=false`、`quality_conclusion=null`，不宣称SC-011达标。

### T095 全路径撤回传播

- `memory.not_withdrawn_sql/is_withdrawn/load_withdrawals/filter_withdrawn` 统一撤回谓词，owner tenant+user，支持as_of历史与迟到不复活；摘要/negative/EvidenceUnit/event/entity检索均共用，真实index generation禁stale。
- `loop/evidence_units.py` 与 `session/reuse.py` 已接入同一谓词，match需approval+未撤回+七指纹，mismatch/stale重取。撤回端点先查原始行，缺失/越权同形404，未知类型422，重复撤回already=true。
- P6 `project_current_report` 默认历史正文不变，显式撤回依赖标partial/rerun_required，不写未检出。全部撤回/复用/契约 **29 passed**（lead含reuse），scoped ruff **PASS**。

### T053/T092/T096–T100 复用、检索与缓存收口

- `run_once/build_planner` 默认在任何媒体/Catalog/Planner/DB/store.save前抛LegacyLoopCapabilityGap；仅offline_replay或session_delegate可继续。缺目录回放=queued，生产building/blocked且direct=False，无第二Planner。shadow+旧库 **30 passed**，目录回放 **22 passed**。
- EvidenceUnit精确match要求窗口/方法/验收政策/审批/撤回和七指纹，match零媒体模型，mismatch/stale全重取；DB lookup使用统一撤回谓词，旧无指纹只读拒绝。新reuse+memory+single-loop **52 passed**，033 contract补齐完整指纹后全过。
- 跨源memory检索五类统一撤回与真实generation，candidate_only/can_cite=false，异常向量降级词法；新增及相邻 **57 passed**。跨块stitching保留真实PTS、断裂/版本，ID switch/切镜/失配拒绝，外观权重0不能独立拼接，scoped **34 passed**。
- 增量BUILD只补缺窗口×ROI×实体×模态，局部失败=partial，重复=reused，阶段指纹和撤回独立保存，scoped **87 passed**。Claim/Report/Answer版本as_of与stale传播、Artifact真实字节hash和Provider重启幂等，scoped **36 passed**。
- 负记忆pending→approved→active全部经reviewer/approval/scope/真实代际，未active不跳过窗口；撤回端点查原始行保证重复幂等，五类检索和EvidenceUnit共用谓词。P6报告默认历史正文不变，显式撤回标partial/rerun_required。

### T109–T114 独立性、对抗复核与成本

- `session/independence.py` 区分不同模型+不同上下文、不同方法/物理传感器/人工实际读取；同模型换prompt/provider/context不独立，被测输出/摘要/副本/派生物拒绝。`evidence/independence.py` 是稳定facade。
- 35个对抗fixture覆盖像素错述、错实体/轨迹/ROI、无效测量、后态ongoing、外观/接触冒充过程、attempt冒success、残留冒结果、other吸收unknown、自报置信度、替代解释/冲突/推理越界，并含正/unknown对照；falsification与regression **90 passed**。
- `budget_review.py` 以041→BudgetLedger证明reviewer直接/间接VLM、像素/音频/原始读取/人工和失败成本，最低维度归因率对照95%，只计目标Claim实际范围，unknown不0。`review_adjudication.py` 支持accept_a/b/relabel/rebind/merge/split/mark_unknown，保留原标注/实例映射/reviewer版本，未复核阻塞final gold。组合 **86 passed**。
- 真实媒体、模型和人工成本仍未测；这些均为机制验证，不是准确率成绩。

### T037/T045/T046/T089 协议守卫与异步 BUILD

- `test_eval_baseline_guards.py` 覆盖fresh有效臂无案例历史、dense实际输入、longitudinal记忆/无记忆真实切换、no-index双目录禁读、no-verifier保留形式/推理门、Provider独立组；fresh/longitudinal不混算。
- `test_session_single_loop.py` 五类请求同facade不同工具序列且无intent/shape路由；`test_stop_policy.py` 与 `test_session_stop_reopen.py` 覆盖空计划、两个open、缺交付、预算耗尽、复核拒绝/撤回，均有先红后绿证据。
- SessionBuild支持异步分阶段、checkpoint、取消恢复和同Session回写；jobs runner使用lease CAS防旧worker，重复提交不重复副作用。上述组合 **86 passed**（lead复验），真实模型与长视频性能未测。

### T113 Verification API 时间一致性与关联

- Claim revision API 返回verification_id，EvidenceGraph保存formal/content/reasoning/independent、aspects、双语limitations与reopen_question_ids；旧verification保留，新verification必须claim_id匹配新revision，跨owner/missing同形404。
- 修复新verification as_of保留`Z`而Claim规范为`+00:00`导致SQLite文本cutoff过滤的问题；现统一now_dt.isoformat()。完整Session API **13 passed**，scoped ruff **PASS**。

### T024 Foundational 集成门

- `tests/integration/test_session_foundation.py` 统一运行五类请求同facade、零旧路由、跨turn同Session/重复提交无第二执行、after_seq恢复零副作用、五类复合产物与实际步骤、planned≠executed、直接VLM入账及101秒12帧不支持强否定。
- 当前集成门 **9 passed**（含五族参数化），scoped ruff **PASS**。只证明离线机制，不是真实模型质量。

### T139 声明式知识包

- `knowledge/packs.py` 校验knowledge-pack@1/SemVer/兼容、禁prompt/内联rules/算法入口，版本化rule_ref、匿名示例和独立GT引用；只组合现有capability/tool card，未知任务capability_gap，新算法pack_no_implementation，GT内容永不注入。
- 注入声明含包版本/hash/rule_ref/GT溯源/裁剪/撤回记录，撤回后知识与评测示例停止注入。连续注册两个包循环/计划AST指纹零变化。新17+旧知识回归 **61 passed**（lead），scoped ruff **PASS**。
- T138统一capability registry投影仍需Provider adapter收口，不能仅凭知识包勾选。

### T151 扩展边界文档

- `docs/agentic-video-platform/packs.md` 明确Recipe只作复合DAG资产，不再由intent/档位静态路由；Knowledge Pack只允许知识/SOP/判据/模板/GT引用，安装≠运行，新算法必须真实Provider+沙箱+独立证据，pack_no_implementation。
- `docs/architecture.md` 新增043单Session/ReAct/041 Trace及停止恢复/预算/交付边界，旧控制器默认fail-closed，真实质量/cutover/长时多源/Provider仍单列未测。

### T150 Provider 安全与最小权限

- `providers/signature.py` 使用Ed25519 detached签名与调用方信任钥；`security.py` 强制redistributable许可、tenant+user、最小环境、紧急撤回和递归脱敏；`sandbox.py` 真实Python JSON stdin/stdout ABI，独立进程组、非root、禁pickle/native/shell/network/路径逃逸，CPU/wall/内存/输出限额和取消清理。
- `tests/security/test_session_provider.py` 复用27个真实临时脚本/测试密钥反例，覆盖提示注入、SSRF、凭证、跨租户、环境注入、超时/内存/输出、撤回与最小权限；**27 passed**，scoped ruff **PASS**。
- 撤回注册表当前进程内共享，多副本持久注册表仍需部署适配；安全通过不等于Provider质量或certified。

### T134 与音频离线管线（T128–T133 生产接线未完成）

- `media/audio.py` 提供可插拔ASR与真实本地FasterWhisperBackend，BackendIdentity记录后端/版本/权重/参数hash，BackendCost保留CPU/wall/audio/storage/model unknown；词/段校验与完整/部分覆盖。
- `evidence/audio.py` 仅完整词级转写生成committed audio/indexed Coverage，按同源/content hash/timebase做半开窗音视关联，生成双方Observation/Relation/Citation/Claim和撤回revision；无diarization始终speaker=unknown，不按主角猜。
- `audio_tools.py` 分离timed_out/cancelled/late_rejected，迟到只审计，成本保留，证据覆盖不合并；search_speech只查accepted转写，空命中不等于没有语音。真实wrapper+SQLite进入041成本与覆盖。
- T134音视对齐已由 `evidence/av_alignment.py` facade完成。音频+相邻证据 **78 passed**，scoped ruff **PASS**。真实ASR权重/diarization/生产STAGES/doctor/search_speech注册与≥5真实音频素材未测，T128–T133与真实Gate继续未勾选/BLOCKED。

### 长视频 BUILD/QUERY 离线机制（T116–T118 真实 Gate 未过）

- `media/long_video.py` 校验30–120分钟来源与分片、内容hash/七指纹，注入时间线明确机制模拟；`catalog/long_video.py` 分阶段checkpoint/cancel/resume/迟到fencing，父目录接受前revision CAS。
- `catalog/incremental.py` 跨目录覆盖指纹与逐秒六分区，混合秒取最弱分区，成功不掩盖失败/未知；`cli.py` 长任务build/status/cancel/resume/query；API幂等、租户隔离、revision fencing和同形404。
- 新长视频与相关BUILD/API **39 passed**，scoped ruff **PASS**；未注入真实factory时API如实503 provider_unavailable。
- **T116至少10个真实30–60分钟标注、T117真实BUILD成本基准、T118真实QUERY验收均未执行**。1800秒注入时间线/可控Provider不构成真实30分钟性能或召回证据，任务保持未勾选。

### T073/T074 与多源调查机制

- detect/track/measure分离detection_count/unique_track_count/candidate_entity_count，闭集target与开放指称分开；跨窗真实track ID、track_breaks/推断恢复/ID-switch拒绝，反转只在单轨连续可见段，measure必须显式track/entity对。对象工具与相邻 **127 passed**，scoped ruff **PASS**。
- `session/multisource.py` 共享父QuestionGraph/HypothesisSet/Budget/WorkingSet与041父trace；父级按证据修订选择下一source/window/target/modality，非静态for-each。子Claim三态保留、冲突不删除，副本不独立，时间偏移/时区/拓扑/匿名候选齐全，迟到audit-only。
- 多源组合 **138 passed / 1 PG live skip**（lead另组115项全过）；T120–T124旧multi_video投影仍需统一，真实多机位素材与SC-015未测。

### T138–T143 Provider 目录与 ABI

- `CapabilityDirectory` 统一capability_id→ProviderManifest→typed schema→tool card→UI/CLI，旧注册表adapter，未知/缺runtime/未准入给结构化gap，投影深拷贝不能改执行。目录/知识/Provider **53 passed**。
- ProviderRuntime强制SourceFrameLocator/输入清单/请求响应digest/对象对匹配/预算取消健康/成本unknown/迟到拒绝；四类未部署能力均provider_missing，offline fake仅evaluation不能certified。Provider与沙箱组合 **124 passed**，另lead组84项全过。
- `providers/sandbox.py` 独立进程组真实ABI与限额清理，`signature.py` Ed25519，`security.py` 许可/最小环境/租户/撤回脱敏；安全27项通过。真实Provider与质量验收未执行。

### T072 显式 ROI 放大

- `inspect_video_window` 新增roi/coordinate_space，支持pixel_xywh/pixel_xyxy/normalized_xywh/normalized_xyxy，转像素并校验空/越界/非法坐标；`eyes.tool_zoom` 缺ROI返回roi_required，不再取中央50%。运行时缺ROI在decode/模型前拒绝。
- 新ROI与旧eyes工具 **40 passed**，scoped ruff **PASS**。

### T067 结构化证据进入综合

- `loop/service._interpreted` 除文本判读外纳入detection/tracking/measurement结构化Observation；`_digest`、停止与综合可使用，`_finish` 增加结构化Claim分支，纯像素仍只能unobserved_candidate，degraded不提升。
- `triplet` 与 032 answer schema 同步增加detection/tracking/measurement类型，模型原话门不强迫确定性测量伪造quote；frames/有效性/对象对保留，未复核仍unreviewed。
- 新T067+旧provenance/body gate/schema **30 passed**，scoped ruff **PASS**。

### T128–T133 ASR 生产接线

- `loop/asr_faster_whisper.py` 复用真实本地FasterWhisperBackend，只接受既有权重目录，doctor报告后端/权重/参数指纹和五态双语；配置可读仅degraded，不等于真实素材验收。
- ASR加入STAGES/HEAVY_STAGES，`catalog/asr_stage.py` 保存词/段、后端身份、五态、CoverageObservation与成本，缓存含真实后端指纹；SessionBuild handlers支持增量、取消迟到和恢复，只接受代际入账。
- `loop/speech.py` 只检索ready完整词级产物，tenant+user，空命中negative_allowed=false；`registry.search_speech=degraded`，不再missing。五态no_audio_track/no_speech/backend_missing/transcription_failed/speaker_unknown已入i18n。
- 可选diarization Provider未配置/失败/歧义/未绑定保留speaker=unknown，成功仅匿名candidate，不按主角猜。
- 新16+相邻 **53 passed**，旧speech断言已按T130改degraded；i18n 563 keys、1276 pairs、missing=0，scoped ruff **PASS**。真实faster-whisper/diarization与≥5真实素材未运行，SC-016保持未验收。

### T140–T143 Provider ABI、沙箱与真实示例

- `providers/manifest.py` 支持legacy 1.0/1.1，四类typed schema/tool card/claim_support，持续过程需至少三实测帧+同对象对连续测量+覆盖+视野质量；`base.py` 校验SourceFrameLocator、实际输入、请求响应digest、对象对/帧时、预算取消健康/迟到，unknown=null。
- `capabilities/providers/{manifest,sandbox,runtime}.py` 是同一实现的命名空间facade；签名/许可/最小环境/进程组限额/紧急撤回安全门完成。`ExtensionCatalog` 将Provider动态接入同一ReAct，不修改计划生成，撤回即时移除工具，旧能力不受影响；扩展与相关 **148 passed**。
- `examples/interaction.py` 是真实确定性对象对测量：逐帧两track的bbox计算gap，正反例含10px/0px/缺成员，真实PTS/请求响应digest/用量/attestation；evaluation_only且静态测量不能证明continuous_process或certified。**3 passed**。
- 所有真实算法部署/真实Provider质量仍未执行；offline synthetic transport与真实确定性示例均不能替代真实开放能力。

### T147 认证清单；T145/T148 尚未通过

- `capabilities/certification.py` 七门要求独立GT、七类简单基线、双语、人审、灰度、回滚、证据清单，并校验真实执行来源/T147/T159归属/hash/实际人审/灰度回滚事实，空证据/非独立GT/机制测试均candidate/BLOCKED，无直接写certified入口。
- 交通报告候选复用现有P0–P6 descriptor和041 Trace；非交通试点只声明Pack/Provider manifest/评测配置，未部署真实Provider保持draft/capability_gap。相关 **53 passed**（lead另组有1旧speech fixture已修），无新pipeline/Planner。
- **T145真实交通parity、T148真实领域复制、独立GT/T159/灰度/回滚均未执行，暂不勾选**；当前没有任何技能certified。

### T120–T124 多源联合调查收口

- `session/joint.py` 暴露SourceJointState/QuestionGraph/HypothesisSet与协调器；`session/compound.investigate_source_compound_descriptor` 复用同一工具卡，`multi_video` 只保留兼容投影，实际子调查复用MultiSourceCoordinator。
- 子Claim由实际证据产生confirmed/suspected/unreviewed，loop/multisource接受三态且证据/双语必需；父级合并冲突并列，不再固定unknown。重复媒体hash/independence_group不计独立证据，时间偏移/时区/拓扑/匿名候选保留。
- 多源与compound/独立复核回归 **46 passed**（lead另组138 passed/1 skip），scoped ruff **PASS**。真实多机位素材/GT未运行，SC-015/T137仍未验收。

### T075/T078/T082–T084 对象级正确性

- measure_gap_window 必须显式track_pair/entity_pair，缺对/同轨/未知/非共显失败，不能任意检测对取最小；zoom缺ROI返回roi_required，支持四类坐标空间，测量与Provider能力卡边界齐全。
- 101秒12帧、ROI半覆盖、indexed-only、无效测量、VLM失败、null/未验证PTS与decoded≠model-input反例均通过，scoped **90 passed**。
- `test_tool_correctness.py` 与 `test_session_object_questions.py` 运行真实对象工具、时序/持有/动作夹具，覆盖无ROI、重复检测、跨轨反转、错误实体对、出现/接触≠动作、后态≠ongoing、attempt≠success、自报置信度、other/unknown/unavailable，**130 passed**，scoped ruff **PASS**。

### T144/T149 扩展零增长与 Provider API

- `test_extension_zero_growth.py` 连续注册Knowledge Pack与两类Provider后 loop/dispatch/SessionRuntime AST指纹完全不变，9项通过；旧能力描述不变。
- `platform/capabilities_api.py` 提供GET /api/capability-providers及/{capability_id}/manifest，复用ExtensionCatalog同一manifest/tool card/session projection，双语、深拷贝、租户+user不匹配与未知/缺失同形404，未泄漏真实secret。API与Provider安全契约 **33 passed**，scoped ruff **PASS**。
- app已挂载新API；生产目录无真实Provider时仍projection gap，不伪造可执行状态。

### T152 全量追溯矩阵

- `scripts/check_session_traceability.py` 从spec/tasks生成91 FR、27 SC、169任务、测试文件和外部Gate状态，校验无unowned requirement/缺失测试；`traceability.json` 已写入，v1/v2隔离和T166–T169均含。
- 当前 `ok=true`，external_pending=6、blocked=15；真实GT/REAL_RUN/长时多源/发布门不伪装为mechanism_tested。脚本正反测试 **2 passed**，scoped ruff **PASS**。

### 仍需保持的外部边界

- 上述均为离线机制/合成输入结果；生产 Session cutover、真实模型/网关、80例独立GT、54例双标、n=5、长视频、多机位、ASR、真实Provider和浏览器验收仍未完成。Playwright Chromium executable 当前缺失，浏览器 E2E 标 UNMEASURED 而非通过。

