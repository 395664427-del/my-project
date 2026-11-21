# Validation: 勘查交付可靠性（051）

**Date**: 2026-11-20 | **Status**: 第一波 L0.1/L1.1/L5.1 离线实现与验证完成；第二波 L3.1（partial_verified）/L2.1（交付履行）离线实现与验证完成；L0.2 spike 完成、实现延期；L2.2 待实现；真实网关回归 pending

## 1. 范围

第一波修事实层：L0.1 逐调用成本隔离、L1.1 测量数组传输、L5.1 证据图落库。
设计：[`050/design-degradation-resolution.md`](../050-budget-uplift-honest-delivery/design-degradation-resolution.md)；
审计：[`050/validation.md §5`](../050-budget-uplift-honest-delivery/validation.md)。
**不放宽任何诚实门**（FR-009）；零新迁移槽（复用 V30/V31）；无第二执行器。

## 2. 离线验证（已跑）

### 2.1 L0.1 成本隔离（SC-001/002）
- `tests/unit/session/test_cost_isolation_051.py` **4/4 通过**：无收集器回退 scope；收集器隔离不泄漏；
  8 并发×4 条目各自归属正确、0 unknown 回退条、shared scope 空；隔离成本入 ledger 后 `balance_state∈{within_limit,near_limit}`、model_calls.used=18。
- `test_stop_policy.py` 新增 **2/2 通过**（T004）：余额已知+reopen+可执行动作 → `continue_investigation=True`；余额 unknown → False。
- 既有 `test_cost_integration/test_budget_ledger/test_cost_report/test_budget_review` **44/44 无回归**。
- **机制**：`descriptor.handler` 内 append（`_record_*`）与 drain（`_session_outcome`）同线程，handler 入口 set 全新 contextvar 收集器即隔离；
  `asyncio.to_thread` 复制 context，兄弟 Phase A 线程互不可见；plain ReAct 无收集器走 scope 回退。

### 2.2 L1.1 测量传输（SC-004）
- `tests/unit/test_trace_measurement_limit_051.py` **6/6 通过**：614/4096 detections 通过；通用 items 257 仍拒；
  4097 超上限仍拒；secrets 仍 fail-closed（不 echo 值）；4096×300B>1MiB canonical 仍拒；拒绝落 `_LOG.warning`（code+details）。
- 既有 `test_trace_event_security.py` + `test_trace_event_writer.py` **50/50 无回归**（安全边界未放宽）。

### 2.3 L5.1 证据图落库（SC-005）
- `tests/unit/session/test_graph_persistence_051.py` **2/2 通过**：会话产图（build_turn_evidence_graph）→save_graph→load_graph
  查回观察/claim/复核；DB `investigation_findings` ≥1 行、`investigation_evidence_edges` 含 verification+observation 节点。
- 契约 `test_chat_api/test_trace_event_security/test_chat_investigation_async/test_chat_live_progress_and_a2ui/test_evidence_contract/contract/session` **160/160 通过**（core.py 接线无回归）。

### 2.4 L0.2 spike 结论（T005，实现延期 T006/T007→T021）
- 主循环 usage **已被捕获**：`HarnessRuntime._attach_usage_callback`（harness/runtime.py:309）经 SDK `AFTER_MODEL_CALL`
  读 `response.usage_metadata`（`usage_numbers` 提取 input/output）累计到 sink；取不到保持 available=False，不伪造 0。
- **缺口**：043 `BudgetLedger` 是"仅由 041 invocation 成本派生"的 append-only 账本（budget.py docstring）；
  主循环 ReAct 调用非 invocation 级，无对应 finished 事件成本。注入需：turn 级 finished 事件 `actual_cost` 承载主循环
  direct_model 条目 + `budget._cost_from_event` 扩展 scope=turn 摄入 + 在停止判定前消费（当前 turn finished 在 ledger.close 之后发射）。
  这是对 043 账本摄入契约的实质改动，不宜 inline 硬改 → 延期专项（T021）。
- **关键判断**：L0.1 消除虚假 unknown 回退条后，工具视觉/解码成本已使全部 7 维度 used 非 None → `balance_state` 已知 →
  `continue_investigation` 可为 True → 重入解锁（§2.1 测试证实）。**故 L0.2 是墙钟/token 记账精度精修（ledger wall 199s vs 实际 331s 的低报），
  非降级锁的功能阻塞。** 真实墙钟执行约束另由 HarnessBudget.timeout_s 独立强制（昨晚 480s 触顶即此）。

### 2.5 L3.1 部分可信认知态（第二波，SC 粒度）
- `tests/unit/session/test_stop_policy.py` **35/35 通过**（既有 30 + 新增 5）：
  多命题混合（clm_1 验证 + clm_2 内容复核拒绝）→ `partial_verified` 且 `verified_claim_ids==("clm_1",)`；
  全命题验证 → `answered`（verified_claim_ids 空）；全命题被拒 → 非 partial_verified（无已验证剩余）；
  仅交付缺口（命题全验证）→ `partial`（required_delivery_incomplete，非 partial_verified）；
  单命题被拒无剩余 → `partial`。
- **机制**：`stop.py` 以 `_FAILURE_CLAIM_CODES`（body_claim_policy_failed/verification_rejected/not_performed/undecidable/content_read_required/negative_coverage_*）标记失败命题；
  body-eligible 且未被任何失败码引用的命题为已验证子集。`partial_verified` 要求**已验证子集非空 AND 失败命题非空**（镜像答案 verified/[Unverified·Reopened] 混合态）。
  仅交付/开放问题/假设/撤回 findings（无命题复核失败）保持 partial；资源触顶/unknown/blocked 优先级不变。
- **不放宽诚实门（宪法 V）**：`answered` 仍要求零 findings；`partial_verified` 经 `service.py` 映射仍归 session/trace `partial`（降级），
  `core.py` `stop_status=="answered"` 才 completed，故 partial_verified 自动归 degraded，**绝不显示为成功**。
- **宪法 X**：`core.py` 暴露 answer.stop_status/verified_claim_ids 抽到模块级 `_annotate_answer_stop_status`（条件在辅助函数内），
  handle_turn if 分支数保持 20 → 033 分发指纹完全未变（dbc4c5f9/e13d3e1，--check OK）。
- **前端**：`cards.js` 双语徽章 `card.partialVerified`="部分验证（其余未通过复核）/Partially verified (rest unverified)"，
  partial_verified 时替代泛化"有降级"，明确非 answered；降级码/limits 仍照常披露。保守非成功口径，产品最终文案确认开放（设计 §7.4）。
- **架构门禁**：handle_turn b3a69778→0fa1946e 显式评审入 043 baseline（reviewed_fingerprint_changes[17]，combined fa8afc94）；
  WORKTREE `ok=True`，count_growth=[]/unexpected=[]/domain_boundary=[]。
- **诚实边界**：L3.1 是**判定粒度细化**（把"验证了 2/3 并隔离第 3 个"呈现为 partial_verified 而非全盘 partial/unknown），
  **本身不降低降级计数**；降级率下降来自 L0.1 通电重入自愈 + L2 义务可履行。无 GT 不宣称准确率。

### 2.6 L2.1 交付解析+履行校验（第二波，消除结构性必降级）
- `tests/unit/session/test_delivery_fulfillment_051.py` **30/30 通过**：良构/malformed/代码围栏解析、具名表匹配（不拿别的表冒充）、
  delivered 全 validation+真实文件 sha/size、**StopPolicy 对照（pending 报 required_delivery_incomplete / fulfilled 不报）**、
  空 refs 置 delivered 被冻结契约拒绝、缺表/缺报告/无接线/物化失败/元数据撒谎→双语 missing/failed、篡改文件拒绝、跨用户 404、
  平台 materializer+resolver 真实 SQLite+LocalStorage 跨"进程"re-resolve、runtime 钩子（delivered/None 兼容/异常安全/missing 诚实）。
- session 全目录 **1140 passed + 2 failed**（repository_baseline HEAD vs 工作树提交后自愈、provider_security memory_limit 沙箱 timeout，均预先存在/环境性，非本变更）；
  定向契约 chat_api+evidence_contract+chat_investigation_async 18/18、tests/contract/session 106/106、delivery/builder/stop_policy/working_set 91/91；check_i18n missing=0。
- **机制**：`session/fulfillment.py` 唯一 delivered 决策点是 `DeliveryValidator.validate_item`（真实文件+属主+完整性），空 artifact_refs 永不到 delivered（冻结契约 state.py:464-475 不绕过）；
  `platform/session_delivery.py` 持久注册（artifact_id=storage_objects 行 id）使下载授权跨进程可重校验；runtime 钩子条件全在方法内、run() 无条件调用（宪法 X），写既有 `_runtime_updates["delivery_state"]`→service CAS 重跑 StopPolicy（宪法 XII 无第二账本），049 既有逻辑零改动。
- **门禁**：dispatch --check OK dbc4c5f9（完全未变）；architecture --check WORKTREE ok=True、count_growth=[]、unexpected=[]、boundary=[]、**fingerprint_changes=[]**（handle_turn 及全部受指纹符号零变化，core 仅改非指纹 `_delivery_requirements`，无需 baseline 评审条目）。
- **诚实边界**：离线机制验证非真实网关结论；S3/缺 root→诚实 missing（仅 local 存储全链路接通）；下载端点离线覆盖 validator+resolver+storage 层、未跑真实 HTTP 服务器；
  EvidenceUnit 复用回合（core._capture_runner reuse 分支）不经 adapter.run，该边缘路径表交付不履行（已知边界）；具名表按标题/表头保守匹配、报告门 ATX≥2 段≥120 字符，模型以其他形态渲染则诚实 missing 不冒充；
  弱匹配解析是有意行为变化（仅含裸"列表/逐条"的提示词不再产生 required 清单义务）。**结构性 required_delivery_incomplete 降级在 local 存储+良构答案下被消除**；无 GT 不宣称准确率/降级率实测下降（SC-006 pending）。

### 2.7 L2.2 终态枚举/双语 reason 暴露（第二波，模型-facing）
- `tests/unit/session/test_stop_reason_enum_051.py` **3/3 通过**：stop 工具 schema 的 stop_reason `enum`==合法集 {goal_closed_low_gain,user_requested_stop,capability_blocked} 且排除 answered/partial；
  `_STOP_TOOL_SPEC.description` 双语（"stop_reason 只能是"/"stop_reason MUST be one of"）并明确 "'answered' 是 StopPolicy 裁决结果非 stop_reason"；StopPolicy 对 stop_reason="answered" 仍报 illegal_stop_reason 且非 answered。
- stop_policy 35/35 + capability_registry 零增长无回归；runtime.py 无受指纹符号 → 架构 fp_changes=[]、count_growth=[]；dispatch 未变 dbc4c5f9。
- **机制**：上午模型非法 "answered" 停止×2/缺中文 reason×1 的根因是 propose_stop 的 stop_reason 为自由 string 无 enum；现暴露合法枚举+双语引导。StopPolicy 诚实门不放宽（宪法 V）。
- **诚实边界**：离线机制测试钉住枚举/文案，**不宣称真实模型必然合规**（需 SC-006 真实网关回归）。完整子问题分解未做（可选精修，L0.1 重入+L3.1 粒度已缓解单一 q_turn_1 全有全无）。

### 2.8 L0.2 主循环模型入活账本（第二波，记账精度精修）
- `tests/unit/session/test_main_loop_accounting_051.py` **27/27 通过**：N 次主循环入账后 ledger model_calls.used 增 N、wall/tokens 累计、**balance_state 仍已知**；
  tokens 不可得**不毒化**（不发射、余额已知、不伪造 0）；重入累计；幂等不重计；041 synthetic 链合法且不锁重入；诚实暴露 exhausted；runtime 钩子；StopPolicy 重入解锁+unknown 仍 fail-closed。
- t175_live_repo_wiring 经 baseline 评审转绿；budget_ledger/cost_integration/stop_policy/delivery_fulfillment 无回归；session 全目录仅 repository_baseline（预先存在）+memory_limit（环境性）失败。
- **机制**：synthetic invocation-finished 链（call_mainloop_<turn>_<reentry>，kind=direct_model，capability=session.main_loop_model）经专用 ToolInvocationWrapper 复用全部 041 校验，走既有 `budget._cost_from_event` scope=invocation 摄入——**budget.py 零改动、不新建第二账本**（宪法 XII）。
  仅 usage_available=True 发射全 7 维已知 entry（tokens 实测/wall=latency_ms/model_calls=AFTER_MODEL_CALL 计数/cpu_s/decoded_frames/storage_bytes=已知 0）；tokens 不可得**不发射**+日志留痕、余额保持已知（**绝不 unknown 毒化/伪造 0**，宪法 V）。
  排序：session/runtime.py run() 末尾经 `_runtime_updates["budget_ledger"]`→service CAS runtime_update→_stop 前消费（L2.1 同机制，R+1 避 replay 冲突）。
  **不选 scope=turn 扩展**：041 转移校验器 turn finished 每 turn 一条+其后禁工具事件（会锁重入），且在 ledger.close 后排序无解。
- **门禁**：dispatch --check OK dbc4c5f9（handle_turn 未动 if 数 20，宪法 X）；architecture --check WORKTREE ok=True、count_growth=[]、unexpected=[]、boundary=[]；
  HarnessRuntime.run 5f877418→c3357627 显式评审入 043 baseline（reviewed_fingerprint_changes[18]，combined a07eee81）；_build_agent/handle_turn/agent_runtime 受指纹符号未动。
- **诚实边界**：L0.2 是**墙钟/token 记账精度精修，非降级锁功能阻塞**（L0.1 已使余额已知/重入解锁）；真实墙钟执行约束另由 HarnessBudget.timeout_s 独立强制。
  tokens 不可得时主循环 wall/model_calls 诚实低报（不毒化余额）；离线机制验证，真实网关 ledger wall≈实际墙钟待 SC-006 确认。

### 2.9 T022 测量载荷摘要化+全量 ref（第二波，SC-006 地铁证实必修）
- `tests/unit/session/test_measurement_summary_051.py` **23/23 通过**：614/1500/4096 检测信封经**完整 writer**（runtime guard+冻结 schema maxItems=256 双过）写入成功且每事件<1MiB；
  counts/track_ids 保留；全量 ref 回读哈希一致；跨进程回读+跨租户/跨用户同形 None+篡改哈希拒绝；摘要信封图重建产出合法 claim/citation；L5.1 save_graph/load_graph round-trip；
  reducer 样本口径诚实边界；late 审计路径；secrets/items257/canonical 封顶 fail-closed；小载荷逐字节不动；store 缺失/持久化失败 fail-closed；幂等确定性；双信封 byte-fit；嵌套 boxes 有界；接线 local/S3/缺 root 分支。
- session 全目录+trace 回归 **1242 passed / 2 failed**（repository_baseline HEAD vs 工作树、memory_limit 沙箱，均预先存在/环境性）；契约 chat_api+evidence_contract+contract/session 122/122；trace writer+run_events+agent 68/68；ruff 全过。
- **根因之二（SC-006 真实发现）**：冻结 041 JSON Schema SafeValue 数组 maxItems=256 仍在，L1.1 只放宽运行时 guard（4096），>256 数组走完整 writer 仍撞 invalid_trace_event；
  且最拥挤窗载荷超 canonical_bytes 1MiB（地铁一轮 75+ 次拒绝→密集窗观察整条丢失）。摘要样本≤256（取 detections32/tracks16/boxes64）是唯一同时过两关的修法。实测 1500 检测+40×500 boxes 信封 1.51MB→~50KB。
- **机制**：`session/measurement_summary.py` 信封→trace 边界保守投影（任一测量数组>256 或 payload>960KiB 才摘要，保 counts/count_semantics/types/track_ids/window/timestamps/roi/method+样本+全量 ref，小载荷逐字节不动）；
  `platform/measurement_payloads.py` 内容寻址全量库（storage.put+upsert_storage_object，sha256 回读三重收窄）；invocation 三 append 边界先持久化全量再摘要（宪法 I），存储不可用→不摘要 fail-closed 不丢全量。
- **门禁**：dispatch OK dbc4c5f9；architecture ok=True、count_growth=[]、unexpected=[]、boundary=[]、**fingerprint_changes=[]**（invocation/graph_builder/session.runtime 不受指纹，run_events 受指纹 legacy 4 符号未碰，core 未动，无需 baseline 评审）。
- **诚实边界**：reducer 从样本建 tracklet，entity_graph.count_semantics.detection_count 样本口径（全量计数在信封 counts/count_semantics 聚合字段+全量库；**模型看到的工具结果仍是全量**，摘要只在 trace 边界，答案计数不受影响）；
  全量回读经 MeasurementPayloadStore.read（artifact_id+tenant+user 三重收窄→storage→sha256 双校验），跨进程可用，**尚未接只读 HTTP 下载端点**（留后续）；仅 local 后端+objects_dir 接线（S3/缺 root 不摘要维持拒绝）；
  真实地铁 1800s 重跑验证 canonical_bytes 拒绝消失+覆盖恢复（SC-006 进行中）。

### 2.10 T019/L4 证据驱动综合 — 根因诊断与诚实策略决策（实现中）
**SC-006 暴露 body_claim_missing 普遍仍存（结构修复后剩余降级根因）。子代理 l4-synthesis 用真实落库证据+全链路精读确诊：**
- **根因 A（主导，结构性，非模型质量）**：`core.py:1710-1717` 会话 EvidencePolicy 对**所有** claim_type 硬编码 `independent_verification_required=True`；同模型部署（fast==strong==producer）→`is_independent=False`（graph_builder:1045）→`_independent_required_for` True（:960，ClaimPolicy 无 independent 字段无法 claim 级豁免）→`adjudicate_content_support`（eval/investigation/review.py:451-460）`independent_ok = independent or not require_independent`=False→**body_eligible=False、status=unreviewed**→`_claim_is_verified` 要求 body_eligible→verified_claims=[]→body_claim_missing→必降级。**即使综合完美，同模型部署任何命题都不可能 body_eligible**。DB 实证：暴力 inv_8bbfefaca4a22c458bd6c937 / 地铁 inv_58b97c282be7b5642500c95d 命题 formal/content/reasoning 全 supported、independent 全 unsupported(same_model_same_context)、全 body_eligible=0；交通 inv_3aec07de4d675c22a562b484 p4 content+reasoning unsupported 是**真实拒绝须保留**。
- **根因 B（次要，综合层缺口）**：`_synthesize_partial_wrapup` 仅 text 为空触发（runtime.py:2939）；触顶时最后助手文本是工具前导语（"我先用全片动线雷达…"非空）→wrap-up 不触发→前导语成整轮"答案"被 `_decompose_propositions` 当唯一命题。wrap-up 综合调用目前完全不入账。

**诚实策略决策（lead 拍板，宪法 V 不放宽独立层事实）：**
- **A1 批准·诚实分层**：同模型部署（fast==strong 且无第二复核档案）对描述类 claim_type 设 `independent_verification_required=False`（会话契约可审计）；三层 supported 命题可 body_eligible（status=suspected 非 confirmed）。**硬边界**：① independent 层 verdict 保持 unsupported、not_independent 事实原样，绝不宣称独立背书；② **强制双语显眼披露**"结论已通过内容复核，但复核与作答为同一模型，不构成独立背书"（zh/en 对等）；③ stop 加诚实 finding `independent_review_unavailable`，**状态保持 partial/partial_verified，绝不允许 answered**（answered 仍须独立 supported）；④ content/reasoning unsupported 照旧拒绝，eval gate_strict_success 不动；⑤ 异模型部署行为完全不变。**降级计数不降但答案正文不再空转——诚实改善，符合 V（不写失败为成功）+L3.1 粒度哲学**。
- **B 保守触发**：text 空 OR 资源截断（即使非空也重综合，杜绝前导语成答案）OR 正常结束但无观察引用→综合；正常完成且有引用不强制重综合；全量"每轮必综合"留消融开关。综合输入=观察全文 bounded digest+prior graph 已验证 claim，输出逐命题引用 t=X.Xs。**综合成本经 L0.2 同款 041 synthetic invocation 入账**（capability 区分 synthesis，tokens 不可得诚实留痕）。
- **C 消融**：离线 fixture 先行（综合看全文 vs 折叠指针命题绑定/拒绝数）；真实网关标 pending_real_gateway。**因果未消融证实不宣称折叠致矛盾**。
- **诚实边界**：A1 是策略门适应部署能力（非放宽诚实）——独立层事实保留+强制披露+partial 状态；同模型部署"已复核但非独立"命题进正文带披露，异模型部署仍要求独立。不得宣称同模型结论有独立背书。

### 2.11 T019/L4 实现结果（离线验证完成）
- `tests/unit/session/test_evidence_synthesis_051.py` **34/34 绿**：A1 策略矩阵（描述类 7 型豁免/negative·mechanism·high_risk 保持/异模型不变）、同模型三层 supported→body_eligible+status=suspected 绝不 confirmed+独立层事实保留、policy=True 门照旧、content unsupported 照拒、no-verifier 不造 body、披露显眼双语+early-return 路径、stop partial/partial_verified/answered 边界、触发矩阵 6 态、综合读 digest+成本入账（ledger model_calls+1/capability 区分/041 三事件链）、tokens 不可得零发射不伪造、失败兜底、重入命题入输入、英文提示词对等、消融 fixture、mainloop 默认字节不变。
- scoped 回归（junit 权威）**1364 tests / 1361 passed / 3 failed / 0 errors**：3 失败均非代码缺陷——repository_baseline（HEAD vs 工作树预先存在）、t175 wiring（指纹漂移待评审，**lead 评审后自愈已验证**）、memory_limit（沙箱环境性）。
- **额外修复 050 潜 bug**：wrap-up `RunConfig(timeout=…)`→`timeout_s`（原 TypeError 被重试循环吞掉，**综合模型调用在生产中从未成功过**，永远走确定性兜底）——L4 综合得以真正运行。
- **门禁**：dispatch OK dbc4c5f9（handle_turn if 数=20 AST 验证，宪法 X）；架构 ok=True、count_growth=[]、unexpected=[]、boundary=[]；handle_turn 0fa1946e→b9031dc5（契约 kwarg 表达式）+ 并发 052 scene_guard.probe f6485245→a25032d6（max_retries 0→1 瞬时重试，语义不变）显式评审入 baseline（reviewed_fingerprint_changes[19]，combined dc17eff4）；check_i18n missing=0；ruff 改动文件全净。
- **诚实边界（宪法 V）**：independent 层 unsupported/basis=same_model_same_context 原样保留；未独立复核绝不宣称独立背书（披露显眼双语、stop 永不 answered、status 不自动 confirmed、成功/问题满足 reason 按事实措辞）；content/reasoning unsupported 照拒（交通 p4）；eval gate_strict_success 不动；异模型部署完全不变。**降级计数不降（partial 保留）但答案正文不再空转——诚实改善，不宣称准确率/降级率下降（无 GT）**。综合成本真实入账（tokens 不可得诚实留痕）；每轮至多一次有界综合（保守触发）。
- **消融**：离线 fixture 已落地（全文引用→命题绑定匹配观察子集 vs 折叠泛述→绑定全部观察歧义对照）；**真实网关折叠→矛盾率消融 pending_real_gateway**（开关 PANOPTES_051_L4_FULL_SYNTHESIS=1，lead 协调）；因果未消融证实不宣称"折叠导致矛盾"为定论。
- **L4 后 SC-006 复跑**（scripts/sc006_violence_l4.py，平台 pid 22573 加载 L4）：验证 body_claim_missing 改善+披露出现，结果补录于 §5。

## 3. 架构门禁（T013）

WORKTREE 模式 `ok=True`：`handle_turn` 指纹 b497601c→b3a69778（L5.1 落库辅助函数调用）显式评审入
`043/contracts/architecture-baseline.json` `reviewed_fingerprint_changes`，combined 重算 3eded35c；
`count_growth=[]`、`domain_boundary_findings=[]`、`unexpected_findings=[]`、`fingerprint_changes=[]`。
**宪法 X**：落库逻辑抽到模块级 `_persist_reviewed_evidence_graph`（条件+try/except 在辅助函数内），handle_turn 仅无条件调用，
if 分支数保持 20 不增 → **033 分发指纹完全未变**（dbc4c5f9/e13d3e1，`dispatch_fingerprint.py --check OK`，change_log 记 non_dispatch）。
L0.1（agent_runtime）/L1.1（run_events）未改受指纹符号。`test_t175_live_repo_wiring_only` 与 dispatch 15 项经评审/重构转绿。

## 4. 回归对账（T014，完整 tests/unit tests/contract 已跑）

首轮全量 11 失败 → 处置后剩 4 失败，**零归因本变更**：
| 测试 | 归因与处置 |
|---|---|
| dispatch 7 项（baseline/branch_growth/zero_growth） | 本变更 L5.1 内联 `if` 使 handle_turn if 分支 20→21（违反宪法 X）→ **重构抽到模块级辅助函数 `_persist_reviewed_evidence_graph`，handle_turn 仅无条件调用，if 数恢复 20、033 分发指纹完全未变（dbc4c5f9/e13d3e1）→ 7 项全绿**。043 架构指纹同步评审 b497601c→b3a69778。 |
| `test_t175_live_repo_wiring_only` | 本变更指纹漂移 → baseline 评审后**已修复** |
| `test_repository_baseline_is_real_and_default_gate_passes` | HEAD 提交树（2adf62e0）vs 未提交工作树（含他会话改动），**预先存在**，提交后自愈 |
| `test_provider_security::test_memory_limit_reports_honest_failure`（unit+contract 2 处） | DSH 沙箱禁 `/bin/ps`，macOS RSS 守卫失效→timeout 抢先，**环境性**，正常终端应通过 |
| `test_reasoning_async_api::test_snapshot_report_artifact_feedback_and_release` | 他会话给 report payload 新增 `evidence_frames`/`hud_tracks` 未更新契约 schema（jsonschema ValidationError），**预先存在**，非本变更 |

定向通过：session 目录（除 repository_baseline/memory_limit 2 项预先存在/环境性）、cost_isolation_051 4/4、
graph_persistence_051 2/2、trace_measurement_limit_051 6/6、stop_policy T004 2/2、dispatch 15/15、
cost/budget 44、trace 安全+writer 50、chat/investigation/evidence 契约 160。
架构门禁 WORKTREE `ok=True`（count_growth=0/boundary=0/unexpected=0/fp_changes=0）；033 分发 `--check OK`。

## 5. 真实网关回归（SC-006，首轮 interim，平台已重启 pid 75303 加载新代码）

同样 3 条上午视频（v_ad513849a90068e0 暴力 / v_8a924bede42bf058 地铁 / v_549b24fbd55c722a 交通）+ 同样提示词（effort=max/mode=auto）重跑。
脚本 `scripts/sc006_regression_051.py` 走与 GUI 相同核心路径（try_build_session_turn_runner→core.handle_turn→InvestigationSession→StopPolicy），
并像 GUI 一样落用户/助手消息（界面可见）。结果落 `var/sc006_regression_051.json`。

### 5.1 首轮（L0.1/L1.1放宽/L5.1/L3.1/L2.1/L2.2/L0.2，T022 摘要化前）
- **暴力 v_ad513849a90068e0**（run_f4c6db533f4f43600a674bb2，wall 403.6s vs 晨跑 331s）：
  **watched_frames 373 / 15 窗口全片覆盖**；降级码晨跑 6 个→现 3 个（body_claim_missing/required_delivery_incomplete/required_questions_open）；
  **`budget_balance_unknown` 消失（L0.1 成本隔离真实生效）**、verification_rejected/alternative_hypotheses_unresolved 消失。
  但 stop_status 仍 unknown（body_claim_missing：本轮模型未形成已验证正文命题，答案降级态——内容质量层，L4 范畴，晨跑同样有 body_claim_missing）。
- **地铁 v_8a924bede42bf058**：反复触发 `unsafe_trace_payload: canonical_bytes`（一轮 75+ 次）——**第一波放宽数组上限 256→4096 不足**：
  最拥挤窗载荷（数百~上千 detections×~300B）仍超 **canonical_bytes 1MiB 封顶**（run_events.py:321-322），trace 拒绝→finished 未写→密集窗观察整条丢失→覆盖塌陷+重试延长。
  **证实 T022 摘要化为必修**（非可选）：须把超 1MiB 测量载荷投影为有界摘要（counts+样本+全量 ref，全量留证据存储，宪法 I）。已启动 T022 实现，完成后重跑地铁验证覆盖。
- **交通 v_549b24fbd55c722a**：首轮因地铁受阻未跑完，T022 后一并重跑。

### 5.2 T022 轮重跑（平台 pid 91186 加载 T022；scripts/sc006_regression_051.py + sc006_subway_rerun.py）
- **暴力 v_ad513849a90068e0**（run_6751de34623a79729285220f，wall 421.7s）：watched_frames 486 / 20 窗口（未看尾段 158–161.9s）；
  **降级码晨跑 6→现 2**（body_claim_missing/required_questions_open）；**消失 4 个：budget_balance_unknown（L0.1）/required_delivery_incomplete（L2.1 本轮答案含良构表→delivered）/verification_rejected/alternative_hypotheses_unresolved**；无新增。
- **交通 v_549b24fbd55c722a**（wall 544.1s vs 晨跑 278s）：watched_frames 298 / 29 窗口全片覆盖；stop_status partial；
  降级码晨跑 4→现 5：**消失 budget_balance_unknown/required_delivery_incomplete**；**新增 time_limit_reached（耗时翻倍触时间限）/verification_rejected（命题被拒）/alternative_hypotheses_unresolved**；reopened q_turn_1。
  诚实：交通本轮内容质量/运行变异（耗时翻倍+命题被拒），结构修复（余额已知/交付履行）生效但时间预算与命题验证仍降级。
- **地铁 v_8a924bede42bf058**：T022 轮首跑采集 295+ 事件/4 密集窗全量摘要后 **ImportError 崩溃**（`session/runtime.py:3105 from ...config import Gateway` 错误——Gateway 在 llm.credentials 不在 config，050 wrap-up 综合并发 bug，晨跑旧代码无此路径）→**已修复**（改 `from ...llm.client import Gateway, LLMClient, RunConfig`，film_api 同模式，门禁仍绿）。
  修复后单独重跑（sc006_subway_rerun.py，wall 2826.4s 触墙钟预算）：**T022 大规模生效——measurement_payload 全量库 86 个密集窗（~1.2MB/个）全量持久化+摘要写入，ImportError 0，不再中途集体失效**；
  **覆盖改善：未看区间 23%（225–231/670–715/760–805/1300–1345/1390–1799.9s）vs 晨跑 47%（945–1800s）**，478 帧/30 窗口；降级码晨 4→现 4：**消失 budget_balance_unknown（L0.1）/verification_rejected**，新增 budget_limit_reached（T022 使更多窗可观察→耗时触 3000s 墙钟预算）/required_questions_open；
  body_claim_missing/required_delivery_incomplete 仍存（答案降级态未产出良构表/已验证命题）。诚实：覆盖显著提升+结构降级消除，但长视频触墙钟预算未全覆盖、内容质量仍降级。
- **Gateway 导入 bug 修复**：`session/runtime.py` wrap-up 综合 `from ...config import Gateway, RunConfig`→`from ...llm.client import Gateway, LLMClient, RunConfig`（RunConfig 本在 config，Gateway 不在；llm.client 重导出二者）。非指纹符号，dispatch dbc4c5f9/架构 fp_changes=0 不变。

### 5.3 诚实结论
**结构修复真实网关确证生效**：budget_balance_unknown 三条全消失（L0.1 成本隔离）；暴力 required_delivery_incomplete 消失（L2.1）；T022 地铁 70 密集窗全量持久化+摘要（不再中途失效，宪法 I 全量保留）。
**仍降级（诚实，不宣称根治）**：① body_claim_missing 普遍——模型观察到帧但未形成已验证正文命题（内容质量/综合层，L4 范畴，原建议延期）；② 交通本轮耗时翻倍触时间限+命题被拒（运行变异）；③ 暴力/交通 stop_status 仍 unknown/partial。
**机制级改善可宣称（有测量）**：余额已知、结构性交付降级消除、密集证据可入 trace+全量可审计、wrap-up 崩溃修复。**不得宣称**：准确率/召回提升（无 GT）、降级率全面下降（内容质量仍降级）、折叠→矛盾因果（L4 未消融）。

### 5.4 L4 后 SC-006 复跑（暴力，平台 pid 22573 加载 L4，scripts/sc006_violence_l4.py）— 内容质量根因修复确证
- **暴力 v_ad513849a90068e0**（wall 344.4s vs 晨跑 331s）：**watched_frames 579，全片 161.9s 均已细看无未看区间**；stop_status **partial**（原 unknown）。
- **降级码晨跑 6→现 1**：`alternative_hypotheses_unresolved / body_claim_missing / budget_balance_unknown / required_delivery_incomplete / required_questions_open / verification_rejected` **全消失**；仅剩 **`independent_review_unavailable`**（A1 诚实 finding：同模型部署独立复核不可用→保持 partial/partial_verified，**绝不 answered**）。
- **答案正文不再空转**：顶部**【复核口径声明】显眼双语披露**（"结论已通过形式/内容/推理复核，但复核与作答同模型，未获独立模型背书…按已复核非独立验证呈现，请按需人工复核"）+ **核心结论**（真实发现：62.0–66.5s/90.9–92.4s 面对面激烈手势对峙→Verbal Conflict 低中置信；131.6–135.8s 近距离拉扯→肢体冲突；136.5–142.5s 主动蹲下非跌倒澄清；维持未确认手部接触不升级肢体冲突）+ **Table 1 良构事件时间线**（L2.1 履行 delivered）。
- **定向补证重入真跑**："已针对上一轮独立复核中未通过的结论做了定向补证（复核指出面对面站立对峙/抬臂指认不应归为未发现言语冲突）"——L0.1 通电重入 + L4 综合真实生效。
- **诚实结论**：A1 使三层 supported 命题 body_eligible（body_claim_missing 消除），答案产出真实结论+良构表+显眼非独立披露；降级码 6→1（剩余 independent_review_unavailable 是同模型部署的诚实固有限制，非缺陷）。**status=partial 非 answered（独立复核不可用）符合宪法 V**。**不宣称准确率提升（无 GT）**；这是机制级+内容呈现的真实改善（正文有用、降级收窄、覆盖完整、重入通电、诚实披露）。地铁/交通 L4 复跑与折叠→矛盾消融仍 pending_real_gateway。

## 6. 未验证 / 不得宣称

- 无独立 GT，不宣称准确率/召回提升；可宣称的是机制级改善（成本归属正确、余额已知、重入解锁、密集证据可入 trace、证据图可审计），均有离线测试；SC-006 首轮真实验证 budget_balance_unknown 消失+暴力全片覆盖。
- L0.2 主循环入账**已实现**（T021，tokens 可得时入账、不可得诚实低报不毒化）；复核/wrap-up 调用成本尚未入账，不得宣称"预算记账已完整"。
- L1.1 第一波放宽有界上限**不足以防 canonical_bytes 拒绝**（SC-006 地铁证实）；**T022 摘要化已实现**（23/23 离线测试+真实地铁 70 密集窗全量持久化+摘要验证），reducer detection_count 样本口径（全量在信封 counts+全量库），全量回读经 store API（HTTP 下载端点留后续）。
- L2.2 完整子问题分解/L4 未实现：内容质量（body_claim_missing/折叠→矛盾）**尚未消除**；不得宣称"基本都降级"已根治。L3.1 仅细化判定粒度；L2.1 已实现（local 存储+良构答案下消除结构性 required_delivery_incomplete）。
- 折叠→矛盾因果未消融（L4），不得宣称定论。
- SC-006 首轮仅暴力完成且内容仍降级；地铁/交通待 T022 后重跑，不得宣称降级率已实测全面下降。

## 7. 证据索引

- 测试：`tests/unit/session/test_cost_isolation_051.py`、`test_graph_persistence_051.py`、`test_stop_policy.py`（T004）、`tests/unit/test_trace_measurement_limit_051.py`。
- 门禁：`specs/043-unified-investigation-session/contracts/architecture-baseline.json` `reviewed_fingerprint_changes[-1]`。
- 代码：`agent_runtime.py`（_COST_COLLECTOR/_cost_target/handler）、`run_events.py`（_MEASUREMENT_ARRAY_KEYS/_LOG）、`core.py`（save_graph 接线）。
---

## 8. 第三轮根因补全（2026-11-20 17:30，lead 会话；与 §5.2 T022 轮互补）

### 8.1 根因 F：coverage_cube 派生状态撞 canonical_bytes 上限（长视频后半未看的直接原因）

**对 §5.2 地铁结论的证据级修正**：T022 轮重跑（inv_58b97c282be7b5642500c95d / trc_e7b131b146644d32f5e33639）
的 measurement 信封摘要确实生效（observed 88 条写入、全量库 74 个对象），但 **finished 事件仍被大规模拒绝**：
trace 实测 **130 executed / 48 finished**（82 条 finished 缺失），进程日志 64+ 条
`unsafe_trace_payload: canonical_bytes`。拒绝源不是测量数组，而是每个工具结果内嵌的
**累积 `working_set.coverage_cube` 快照**（每条 coverage 记录 ~27–90KB，含嵌套 derivation/boxes）：

- 阈值实证：seq189 finished canonical **1,041,370B（37 条记录）刚好低于 1MiB 上限**；第 38 条起全部被拒。
- 离线复现：真实 2.6MB 载荷经 T022 `project_finished_payload` 后仍 **3,323,328B**（cube 无类型化测量数组，
  `_summarize_mapping` 逐字保留）→ writer 拒绝。
- 后果链：finished 写入抛 TraceEventError → `_commit_sync` 回 `trace_rejected` → 成功的视觉调用被当失败
  → 证据不合并/模型重试 → 预算耗尽（budget_limit_reached）→ **1390–1800s 尾段全未看**。
  短笛视频（暴力 162s/交通 16.6s）观察少、cube 小 → 有时成功；长视频后半必然失败——
  **同一 bug 解释"输出时好时坏"与"长视频后半未看"两个用户症状**。
- 模型侧无此问题（049 FR-010 `_tool_response` 已 pop cube）；权威全量 cube 一直在
  `investigation_working_sets.state_json`（实测 revision 51 = 1.5MB）+ `revised` trace 指针。

**修复（trace 边界派生状态投影，宪法 I/XII 不丢证据）**：`session/measurement_summary.py` 新增
`_project_coverage_cube`：仅在载荷本就会被拒时（超限触发摘要），把 `coverage_cube` 投影为
有界指针（coverage_cube_id/revision/as_of/record_count/observation_id_count/… + 最近 16 条记录头
标量字段）；全量工具结果仍先经 MeasurementPayloadStore 持久化（full_payload ref 可回读）。
`_project_result_payload` 投影后仍超预算时落 warning（尺寸 only，宪法 VIII），writer 保持 fail-closed。
**实测真实 2.6MB 载荷：3,323,328B → 13,193B（252×），runtime guard + frozen schema 双过**。
`_session_outcome`/工具 payload/模型侧零改动（消费方全部读 working_set 权威副本，grep 证实）。
测试 `tests/unit/session/test_cube_trace_projection_051.py` **9/9**（110/120 记录全 writer 写入、
指针计数/样本标量、小载荷逐字节不动、late 路径、无 store fail-closed、cube 外 secrets 仍拒、
cube 内 secrets 白名单丢弃不回显）；T022 既有 22/22 无回归；dispatch dbc4c5f9 不变、架构门禁绿（本轮改动时点）。

### 8.2 根因 G：复核证据读取对 `frames:int` 崩溃 → 全命题 unreviewed（防御修复 + 审计补盲）

`graph_builder._TurnScopedEvidenceResolver.read_evidence` 旧代码
`for item in (extra.get("frames") or ())`：工具结果的 `frames` 是**解码帧数（int）**时抛 TypeError，
被 `eval/investigation/review.py build_content_review_input` 的 `except Exception: record=None`
静默吞成 `evidence_not_found` → `input_complete=False` → judge 永不调用 → 全命题 unreviewed →
`body_claim_missing`。生产视觉路径的 curated review_payload 通常带 frames 列表（base64），
但任何携带原始 result 形状的路径（复现/复用/未来工具）都会触发；**已修**：仅 list/tuple 视为帧载荷，
int 计数不是证据；`source_frames` 同型加固。测试 `test_review_evidence_read_051.py` **4/4**。

**审计补盲（三处，codes-only 不回显内容，宪法 VIII）**：
① `eval/investigation/review.py` 吞异常处落 warning（evidence_id+异常类型）；
② `session/verify.py` unreviewed 分支落 warning（claim_id/input_complete/judge_available/judge_error/read_errors 前 8 条）；
③ `session/runtime.py _adjudicate_evidence_graph` 落 info（claims 数/budget_allows/judge 有无/review_model/producer_model）。
此前"复核为什么没跑/为什么 unreviewed"在进程结束后不可审计（L5.1 的 verification 边 payload 为空 {}，r2 复核层结果丢失——已知落库缺口，留后续）。

### 8.3 单模型部署的独立性层（与并行会话 T019/L4 A1 互补，不重复实现）

本机默认档案 fast==strong==deepseek-v4.1-flash：复核 reviewer 与 producer 同模型 →
`basis=same_model_same_context` → 独立性层物理不可满足。并行会话正在 core.py 实施
T019/L4 A1（描述类命题在 formal/content/reasoning 通过后豁免独立性、诚实记
`independent_review_unavailable`；高风险命题仍要求独立）。本会话不动 core.py，避免写冲突。

### 8.4 第三轮真实重跑（cube 修复 + frames 修复 + 审计日志 + L4 A1 快照）

- 地铁 `scripts/sc006_subway_cubefix.py`（inv_b14f33ea030b12ec45abba46，wall 2574.7s）终态：
  **覆盖决定性恢复——watched_frames 478→1648、窗口 30→84、未看区间 23%（含 1390–1800s 全尾段）→仅 1790.0–1799.9s（0.6%）**；
  **canonical_bytes 拒绝 64+→0**；cube 记录累积 88 条（远超旧 37 条阈值）；balance_state=within_limit。
  内容层仍降级（body_claim_missing/budget_limit_reached/required_delivery_incomplete/required_questions_open）——
  **该进程 17:09 启动，早于并行会话 L4 综合/独立性豁免（17:24）与本会话审计日志，属预期**：
  答案仍是工具前导语（L4 重综合正是治这个）。全栈确认重跑 `scripts/sc006_subway_fullstack.py`（pid 18129，17:55 起）进行中。
- 暴力 `scripts/sc006_violence_reviewfix.py`：首跑 inv_659beada9cb9fb82b1dd990b 撞上并行会话 L4 编辑中间态
  （runtime.py 引用未定义的 `_synthesis_trigger_reason`）AttributeError 崩溃——**工作树并发编辑风险实证**；
  代码自洽后重启（inv_f626ecaedb89f708c1c69db9，wall 904.4s）：**降级码 6（晨）→2（T022 轮）→1**，
  仅剩 `independent_review_unavailable`（单模型部署事实，非 bug）；**body_claim_missing/required_questions_open/
  required_delivery_incomplete/verification_rejected 全部消失**；stop_status partial（非 unknown）；
  watched_frames 698/41 窗口全片覆盖；审计日志证实 `judge=True budget_allows=True`、12 命题内容复核真实执行、
  无 evidence read failed/unreviewed 告警；**6/6 头部命题 body_eligible=1**（L4 A1 豁免：形式/内容/推理通过、
  独立性诚实记缺失），答案首段自动附「已复核、非独立验证」口径声明。
- 交通 `scripts/sc006_traffic_reviewfix.py`（wall 912.4s）终态：**降级码晨 4→T022 轮 5→现 1**，
  仅剩 `independent_review_unavailable`；stop_status partial；39 窗口/328 帧全片覆盖（0–16.6s）；
  审计证实 judge=True、12 命题内容复核真实执行、无读失败告警；答案为结论先行的取证报告
  （首撞 4.75–5.08s、行人卷入、二次碰撞/侧翻/轮胎脱落逐时刻列出）+ 自动「已复核、非独立验证」声明。
  time_limit_reached/verification_rejected/alternative_hypotheses_unresolved/body_claim_missing/required_questions_open 全消失。
- **根因 F2（本轮追加）**：count_instances 的 `fragments`（合并前检测碎片）超通用 256 数组上限
  （cube 修复轮地铁日志 `array_items:$.payload.result.fragments` ×1）→ 已加入 `_MEASUREMENT_ARRAY_KEYS`
  与 `_SAMPLE_LIMITS`（32），新增全 writer 测试 1 条（600 fragments→摘要+counts+全量 ref），
  trace 安全 44/44 无回归、dispatch dbc4c5f9 不变。
- **诚实口径**：机制级前后对比，无独立 GT，不宣称准确率提升；终态降级码集合以 JSON 证据为准。

### 8.5 翻译功能（console 自动翻译）审查与修复（用户问题 2）

审查（translate-reviewer 子代理）+ 修复（translate-fixer 子代理）+ lead 复核：
- **P0 已修**：整篇翻译首点零请求且原文标"机器翻译"（translate.js initial:"translated" 只切视图不启动）
  → `auto || initial==="translated"` 真启动；zh 界面+zh 产物按钮消失无反应 → reportLang!==LANG 条件 +
  挂载成功才移除按钮 + 双语 translateSkip 提示。
- **P1 已修**：截断译文（LLMResult.truncated）/空译文/仅思考占位 → `translation_invalid_response` 拒绝且**零缓存**；
  空原文 422（translation_empty_text）；超时映射 translation_timeout 504 首次接线。
- **中毒缓存清除**：RECIPE_VERSION translate.v1→**v2**（lead 拍板），修复前落库的截断/空缓存整体失效、按需重翻。
- 测试：tests/contract/test_translate_gateway_paths.py 新增 **14 条**（mock 打在 API 真实路径，含变异验证）；
  翻译全套 **56 passed**；check_i18n missing=0；node --check 5/5；ruff（全局）过。
- 架构事实：主路径是产物层原生双语（report.zh.md/en.md 一次渲染），/api/translate 是纯文本兜底通道，
  **不重跑分析**；缓存 V34 translation_cache 只存哈希+译文、tenant+user 双收窄、幂等。
- 遗留（P2，未修）：markdown 围栏/表格分片保护、skipped 前端标识、429 无界递归、capabilities 接线、
  覆盖面（analysis/evidence/workbench 等视图）、max_tokens 公式触顶重试仍失败（现在诚实 502 不缓存）。
