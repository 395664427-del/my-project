# 视频分析平台系统性诊断报告（2026-11-20）

**范围**：用户三问——① 提升循环轮次/超时后输出仍降级（地铁人流大量不确定、车祸/暴力事件时好时坏）；② console 自动翻译功能审查；③ 长视频后半部分未被观看的根因。
**方法**：只读取证 `var/platform.db` 041 trace + 工作集 + 证据图落库 + 进程日志，离线确定性复现，修复后真实网关重跑对照。
**纪律**：无独立 GT，本报告只宣称**机制级、可测量的改善**，不宣称准确率/召回提升（宪法 V/VI）。

---

## 0. 结论速览

| 问题 | 根因 | 状态 |
|---|---|---|
| ① 输出降级/不稳定 | 不是预算不够，是**多个实现 bug 把坏事实喂给诚实门** + 结构性义务不可履行 + 单模型独立性层物理不可满足 | A–E 已由 051 修复并真实验证；**F/G 本轮新发现并修复**；H 已由并行会话 L4 A1 落地。**暴力真实重跑：降级码 6→1（仅剩单模型独立性事实），命题 6/6 进入正文** |
| ② 自动翻译 | 架构正确（产物原生双语 + 纯文本兜底，不重跑分析）；但 **P0：整篇翻译首点零请求且原文标"机器翻译"**；P1：截断/空译文永久缓存 | **已修**，56 测试绿（含 14 条新 gateway 真实路径契约测试 + 变异验证），中毒缓存经 RECIPE v2 失效 |
| ③ 长视频后半未看 | **根因 F：每个工具结果内嵌的累积 coverage_cube 快照撞 1MiB trace 上限**——第 38 条覆盖记录起所有 finished 写入被拒，成功的视觉调用被当失败，模型重试耗尽预算 | **已修**（trace 边界派生状态指针化，2.6MB→13KB）。**地铁真实重跑：未看区间 23%（含全尾段）→0.6%，观察帧 478→1648，canonical_bytes 拒绝 64+→0** |

**一句话**：方案方向（诚实降级/独立复核/单一事实源/预算投影）是对的，"基本都降级"是系统性实现缺陷而非偶发，也不是"门太严"。本轮把最后两个事实层 bug（F/G）修掉后，"answered/partial_verified"才第一次在长视频上变得可达。

---

## 1. 问题①：为什么提升轮次/超时后输出仍降级

### 1.1 预算不是原因（证据）

050 审计（`specs/050-budget-uplift-honest-delivery/validation.md §5`）逐条取证 2026-11-20 上午 9 条 run：

| run | 视频 | 预算(调用/墙钟) | 实际耗时 | 终态 |
|---|---|---|---|---|
| 暴力 | 162s 走廊 | max 112/1800s | **331s** | 模型主动停止，6 个降级码 |
| 地铁 | 1800s 客流 | max/long 176/3000s | **1248s** | 未触顶，4 个降级码 |
| 交通 | 16.6s 事故 | max | **278s** | 主动停止，4 个降级码 |

三条都远未触顶——**降级全部来自停止门（StopPolicy）对"坏事实"的诚实拒绝**，加大预算不解决。

### 1.2 根因链（A–E 已修，F–I 本轮补全）

| # | 根因 | 机制 | 修复 | 验证 |
|---|---|---|---|---|
| A | 并行工具成本串账 | 共享 `scope.cost_entries` 被先提交者清空 → unknown 回退条 → `balance_state=unknown` → StopPolicy fail-closed 且 `can_continue=False` → **已建好的定向补证重入被锁死** | 051 L0.1 contextvar 逐调用隔离 | 真实重跑三条 `budget_balance_unknown` 全消失 |
| B | trace 安全限值杀证据 | 拥挤窗 detections 304/614 > 数组上限 256 → `unsafe_trace_payload` → 视觉工具中途失效 | 051 L1.1 类型化数组 4096 + T022 摘要化（counts+样本+全量 ref，宪法 I 先持久化全量） | 地铁 70+ 密集窗全量持久化+摘要写入 |
| C | 不可履行的义务 | 提示词含 "table" → 通用 required "List" 占位，管线从不履行 → 100% `required_delivery_incomplete`；单一 q_turn_1 全有或全无 | 051 L2.1 具名表解析+真实文件校验履行；L2.2 合法终态枚举暴露 | 暴力重跑该码消失（答案含良构表→delivered） |
| D | 综合与已采证据矛盾 | 上下文折叠后模型用指针写最终答案（暴力 148k→10k tokens 后 20s 出答案）→ 复核拒得对 | L4 证据驱动综合（并行会话实施中）；049 密度裁决阶梯已降低粗扫误拒 | 折叠→矛盾因果**未消融**，不得宣称定论 |
| E | 证据图不落库 | claim/复核进程后不可审计（edges/findings 0 行） | 051 L5.1 save_graph 接线 | 暴力重跑 12 findings/227 edges 落库 |
| **F** | **coverage_cube 撞 1MiB**（本轮新发现） | 见 §3——长视频后半未看的直接原因，也消耗预算造成 `budget_limit_reached` | `measurement_summary._project_coverage_cube` trace 边界指针化 | 9/9 新测试 + 真实 2.6MB 载荷 3,323,328B→13,193B 双门禁过 + 重跑拒绝 0 |
| **G** | **复核证据读取 frames:int 崩溃**（本轮新发现） | 工具结果 `frames` 是解码帧数(int)，`read_evidence` 迭代它抛 TypeError → 被 `build_content_review_input` 静默吞成 `evidence_not_found` → `input_complete=False` → **judge 永不调用 → 全命题 unreviewed → body_claim_missing** | 仅 list/tuple 视为帧载荷；三处 codes-only 审计日志补盲 | 4/4 新测试；复核链路回归全绿。**诚实口径**：生产视觉路径 curated payload 通常带帧列表，本轮重跑未触发读失败（审计日志 0 条 read failed）——G 是复现证实的崩溃路径防御修复；T022 轮 unreviewed 的主导触发是 H+D，已由 L4 解决 |
| H | 单模型独立性层 | 本机 fast==strong==deepseek-v4.1-flash → reviewer 与 producer 同模型 → 独立性层物理不可满足 → 命题永远进不了正文 | 并行会话 T019/L4 A1：描述类命题 formal/content/reasoning 通过后豁免独立性、诚实记 `independent_review_unavailable`；高风险命题仍要求独立 | **已落地并真实验证**：暴力修复轮 6/6 头部命题 body_eligible=1，答案自动附「已复核、非独立验证」声明 |
| I | claim 类型偏置（记录，未修） | 答案按段落机械抽取命题，全部继承 `question.required_evidence.claim_types[0]`——暴力提示词下 12 条命题全是 `unique_entity_count`（连"物理袭击确认 4 段"也是），英文字段是中文副本 | 属 L2.2 完整子问题分解 / L4 语义化命题抽取范畴 | 证据：`investigation_findings` clm_…_p0–p5 |

### 1.3 为什么"有时好有时不好"

- **阈值效应**（F）：cube 每条记录 ~27–90KB。短视频（交通 16.6s/暴力 162s）观察少、cube 小 → 多数调用成功；一旦观察数跨过 ~37 条阈值，**之后每次调用必失败**——同一视频不同轮次观察数不同，结果就时好时坏。
- **运行变异**：模型每轮窗口选择不同 → 观察数/折叠时机/复核输入不同 → 降级码集合不同（交通 T022 轮耗时翻倍触时间限即一例）。
- **门是对的**：复核拒绝过真实错误（晨跑暴力答案称"无身体接触"但观察记录 40s 后有接触；地铁答案称"无人跨门"但观察记录门开涌动）。这些拒绝是价值，不是噪声——修复目标是让门消费**正确的事实**，不是放宽门。

### 1.4 修复后真实验证（暴力 162s，effort=max，同晨跑提示词）

| 轮次 | 降级码 | stop_status | 覆盖 | 命题 |
|---|---|---|---|---|
| 晨跑（旧代码） | 6 个（含 budget_balance_unknown/verification_rejected/body_claim_missing…） | unknown | 12 观察 | 被拒/未复核 |
| T022 轮（051 一二波） | 2 个（body_claim_missing/required_questions_open） | unknown | 486 帧/20 窗 | unreviewed |
| **本轮（cube+frames+L4+审计）** | **1 个（independent_review_unavailable，部署事实非 bug）** | **partial** | **698 帧/41 窗全片** | **6/6 头部命题 body_eligible=1，内容复核真实执行（judge=True 审计留痕）** |

答案首段自动附诚实口径声明：「已通过形式、内容与推理复核，但本部署中复核模型与作答模型为同一模型，未获得独立模型背书……结论按'已复核、非独立验证'呈现」。**剩余唯一降级码的消除方式是配置第二复核模型档案（不同模型），不是改代码。**

交通事故（16.6s，同提示词）同样验证：降级码晨 4→T022 轮 5→**现 1**（仅 independent_review_unavailable），39 窗/328 帧全片覆盖，答案给出首撞 4.75–5.08s、行人卷入、二次碰撞/侧翻/轮胎脱落的逐时刻取证结论 + 同款诚实声明。**两个短视频场景的"时好时坏"在修复后变为稳定的"已复核、非独立验证"输出。**

### 1.5 地铁"大量不确定"的构成

1. 覆盖塌陷（B+F）→ 近半时长未细看 → 只能如实写"未看/不能排除"；
2. 命题 unreviewed（G+H）→ 已观察内容也无法成为"已验证结论"；
3. 诚实口径本身（占用数是估计值、无音频不判言语冲突、门态证据不足一律 unsure）——这部分**应该保留**，是平台可信度的来源。
修复后 1/2 消除，3 保留。

---

## 2. 问题②：console 自动翻译审查结论

### 2.1 架构事实（做对了的）

- **主路径是产物层原生双语**：orchestrator 一次渲染 `report.md` + `report.zh.md`/`report.en.md`，按界面语言选版并如实返回 `report.lang/langs`——**不是翻译，不重跑分析**。
- **兜底通道 `POST /api/translate`**：纯文本进/译文出，不接受 task/video id，无 IDOR 面；gateway 走用户默认档案 fast_model 独立请求（不进主对话上下文）；bing/google 走 SSRF 闸。
- 缓存 V34 `translation_cache`：键=sha256(原文+源+目标+提供方+配方)，**只存哈希+译文不存原文**，tenant+user 双收窄，upsert 幂等。
- 鉴权+会话限流+CSRF、密钥只经 SecretBox 进内存、审计不记内容、9 个错误码 zh/en 成对、失败保留原文+重试按钮。

### 2.2 发现并已修复的高危缺陷

| 级别 | 缺陷 | 修复 |
|---|---|---|
| **P0** | 整篇翻译按钮**第一次点击零请求**（`initial:"translated"` 只切视图不启动翻译），却把原文标成"机器翻译/Machine translation"——功能+诚实双违规；zh 界面+zh 产物时按钮消失无反应 | translate.js：`auto || initial==="translated"` 真启动；report.js：`reportLang!==LANG` 条件 + 挂载成功才移除按钮 + 双语 translateSkip 提示 |
| **P1** | 截断译文（`LLMResult.truncated`）当完整译文**永久缓存**，重复点击永远命中半截 | `translation_invalid_response` 拒绝，零缓存 |
| **P1** | 空译文/仅思考占位可被持久缓存 → 该片段永久失败 | 同上 + `_cache_put` 前 strip 校验 |
| 顺手 | 空原文真发模型请求；`translation_timeout` 死文案 | 空原文 422（translation_empty_text）；超时映射 504 首次接线 |
| 决策 | 修复前已落库的中毒缓存仍会命中 | **RECIPE_VERSION translate.v1→v2**，旧缓存整体失效、按需重翻 |

**测试**：新增 `tests/contract/test_translate_gateway_paths.py` 14 条（mock 打在 API 真实路径——既有 29 条单测全测 `Translator.translate` 而 API 走自写 dispatch，恰好绕开全部高危路径）；含**变异验证**（临时禁用 truncated 守卫→对应用例 FAILED）。翻译全套 **56 passed**；check_i18n missing=0；node --check 5/5。

### 2.3 遗留（P2，建议下一轮）

markdown 围栏/表格分片保护（帧号/秒数/claim id 无占位保护）、前端 skipped 标识、429 无界递归重试、capabilities 接线（maxChars 硬编码 4000）、覆盖面（analysis/evidence/workbench/task 等视图无翻译兜底）、chat 译文走纯文本渲染露出 markdown 源码、max_tokens=len×1.6+256 触顶时重试仍失败（现在诚实 502 不缓存）、缓存无 TTL/清理、翻译模型调用不计 call_quota。

---

## 3. 问题③：长视频后半部分未被观看——根因与修复

### 3.1 根因 F 完整证据链

T022 轮地铁重跑（`inv_58b97c282be7b5642500c95d` / `trc_e7b131b146644d32f5e33639`，16:08–16:55，wall 2826s）：

1. trace 实测 **130 executed / 48 finished**——82 次调用的 finished 事件缺失；进程日志 **64+ 条 `unsafe_trace_payload: canonical_bytes`**。
2. 拒绝源不是测量数组（T022 已摘要化，observed 88 条正常写入、全量库 74 对象），而是每个工具结果内嵌的**累积 `working_set.coverage_cube`**（含 records/derivation/嵌套 boxes，每条 ~27–90KB，随观察单调增长）。
3. **阈值实证**：seq189 finished canonical **1,041,370B（37 条记录）刚好低于 1MiB 上限**；第 38 条起全部被拒。
4. **离线复现**：真实 2.6MB 载荷经 T022 `project_finished_payload` 后仍 **3,323,328B**（cube 无类型化测量数组，投影逐字保留）→ writer 拒绝。
5. 后果链：finished 抛 TraceEventError → 工具回 `trace_rejected` → **成功的视觉调用被当失败** → 证据不合并、模型重试 → 预算耗尽（`budget_limit_reached`）→ 覆盖声明如实写"1390–1799.9s 未看"。
6. 模型侧无此问题（049 FR-010 已 pop cube）；权威全量 cube 一直在 `investigation_working_sets.state_json`（revision 51 = 1.5MB）——**trace 里那份是冗余派生状态，不是证据**。

### 3.2 修复（宪法 I/XII：不丢证据、不放宽安全门）

`session/measurement_summary.py`：仅在载荷本就会被拒时，把 `coverage_cube` 投影为**有界指针**（coverage_cube_id/revision/as_of/record_count/observation_id_count/negative_assessment_count/failed_history_count + 最近 16 条记录头标量字段 + `full_state_ref=working_set_store`）；全量工具结果仍**先持久化**到 MeasurementPayloadStore（full_payload ref 哈希可回读）。投影后仍超预算 → warning 留痕，writer 保持 fail-closed。工具 payload/模型侧/`_session_outcome` 零改动。

**实测**：真实 2.6MB 载荷 3,323,328B → **13,193B（252×）**，runtime guard + frozen schema 双过。

### 3.3 修复后真实重跑（SC-006 第三轮）

- 地铁（`inv_b14f33ea030b12ec45abba46`，wall 2574.7s）终态：**覆盖决定性恢复——watched_frames 478→1648、窗口 30→84、未看区间 23%（含 1390–1800s 全尾段）→仅 1790.0–1799.9s（0.6%）**；**canonical_bytes 拒绝 64+→0**；cube 记录累积 88 条（远超旧 37 条阈值）。内容层仍降级——该进程 17:09 启动，**早于 L4 综合/独立性豁免落地（17:24）**，答案仍是工具前导语（L4 重综合正是治这个）；全栈确认重跑进行中（pid 18129）。
- 暴力（`inv_f626ecaedb89f708c1c69db9`，wall 904s）：**降级码 6→2→1**，仅剩 independent_review_unavailable；698 帧/41 窗全片覆盖；6/6 头部命题进入正文（已复核、非独立验证）。详见 §1.4。
- 交通（wall 912.4s）终态：**降级码晨 4→T022 轮 5→现 1**（仅 independent_review_unavailable）；39 窗/328 帧全片覆盖；judge=True 审计留痕；答案为结论先行取证报告（首撞 4.75–5.08s、行人卷入、二次碰撞/侧翻/轮胎脱落逐时刻）+ 自动「已复核、非独立验证」声明。
- **F2 追加**：cube 修复轮地铁日志出现 1 次 `array_items:$.payload.result.fragments`——count_instances 的合并前检测碎片超通用 256 数组上限。已把 `fragments` 加入类型化测量键 + 摘要采样表（32），新增全 writer 测试（600 fragments→摘要+counts+全量 ref），trace 安全 44/44 无回归。

### 3.4 次要因素（如实，未宣称已解决）

- 模型窗口选择策略：max/long 档 176 调用对 1800s 视频（~40 个 45s 窗 + 密集复核）够用，但模型可能在前半反复精看而延迟后半——cube 修复消除了"被迫重试"，选择策略本身的优化属 047/049 后续。
- 上下文折叠：长视频观察多 → 折叠频繁 → 综合质量风险（根因 D，L4 范畴）。
- 30min 以上真实长视频仍未实测（047 分层上下文规格已立、代码部分落地）。

---

## 4. 泛化能力评估：够不够通用、够不够聪明

### 4.1 架构判断

平台已经具备"视频版 Claude Code"的正确骨架：**统一调查会话**（模型自主 ReAct + 类型化工具目录 + 041 单一事实源 + 证据图/命题/四层复核 + 诚实停止门 + 预算投影）。业务人员给提示词+视频，模型自己规划 scan→dense/zoom→detect/measure→综合——这正是用户要的"自任务规划"。**本轮之前它不聪明不是因为骨架错，而是因为事实层 bug 让它的每次成功都被记成失败、长视频后半物理上看不完。**

### 4.2 新垂直场景（医疗/体育/广场/公共安全）接入的三条路径

| 路径 | 适用 | 现状 | 边界 |
|---|---|---|---|
| 纯提示词 + 通用工具 | 观察/描述/定性分析（"有没有人倒地""比赛里发生了什么"） | **已可用**（scan/dense/zoom/detect/track/measure/OCR/posture + 开放问题自主探索 028） | 检测器 COCO 6 类，医疗器械/动作细分类不可判别；计数是轨迹数不是精确数 |
| skills（提示词资产） | 领域判据/口径注入（体育计数规则、医疗行为清单） | 机制已落地，`skills/` 已有 sports_count/temporal_relation_pilot/traffic_report | 只注入提示不改循环；无真实效果评测 |
| 场景包（确定性管线） | 需要可复现测量/台账（车流、人流、闯入、拥挤） | 7 个内置包（traffic/road_debris/wrong_way/flow_stats/zone_intrusion/rail_intrusion/station_congestion）+ 029 统一契约 | **外部包是声明式的，`pack_no_implementation` 是真边界**——新行业要写 Python 管线，不是"装个包就能跑" |

### 4.3 要"足够聪明"还差什么（优先级建议）

1. **L4 证据驱动综合**（进行中）：最终答案从证据图+观察全文综合，不从折叠指针综合；配套 claim 语义化类型抽取（根因 I）与子问题分解（L2.2 完整版）。这是"内容质量"的根治项。
2. **GT 评测体系**（006/042/043 缺口）：没有独立人工标注，一切"更准"都不可宣称。建议先标 3 条主场景视频的事件级 GT（暴力/事故/地铁客流），把 SC-006 从"机制对比"升级为"质量对比"；MINERVA/TempCompass 外部锚点判分落地。
3. **长视频上下文**（047）：分层上下文/时基/纠错规格已立，45–60min 真实视频未实测；cube 修复后应重测 30min 素材。
4. **复核独立性**：单模型部署豁免（L4 A1）是诚实的权宜；生产应配第二复核档案（不同模型），高风险命题保持独立复核硬门。
5. **检测器领域适配**：COCO 6 类 → D-FINE 11 类/领域权重（008 未验证项）；切片 vs 整帧按机位选择（station_congestion 已证明 SD 站台切片虚增人数）。
6. **翻译 P2 清单**（§2.3）与前端浏览器回归。
7. **审计补盲后续**：L5.1 的 verification 边 payload 为空 {}（r2 复核层结果落库丢失）——本轮已加进程内日志，落库修复留后续。

---

## 5. 本轮改动清单与证据索引

**代码（本会话，未提交）**：
- `src/panoptes/agent/session/measurement_summary.py`：coverage_cube 派生状态指针投影 + 超预算 warning（根因 F）
- `src/panoptes/agent/session/graph_builder.py`：read_evidence frames/source_frames 类型加固（根因 G）
- `src/panoptes/eval/investigation/review.py`：吞异常处 codes-only warning（审计补盲）
- `src/panoptes/agent/session/verify.py`：unreviewed 触发条件 warning（审计补盲）
- `src/panoptes/agent/session/runtime.py`：judge wiring info 日志（审计补盲）
- 翻译（translate-fixer 子代理，lead 复核）：`web/app/translate.js`、`web/app/views/report.js`、`src/panoptes/platform/translate_api.py`、`src/panoptes/platform/messages.py`、`src/panoptes/i18n/translator.py`（RECIPE v2）、4 处 import 缓存版本
- 测试：`tests/unit/session/test_cube_trace_projection_051.py`（9）、`test_review_evidence_read_051.py`（4）、`tests/contract/test_translate_gateway_paths.py`（14）
- 脚本：`scripts/sc006_subway_cubefix.py`、`sc006_violence_reviewfix.py`、`sc006_traffic_reviewfix.py`、`repro_review_violence*.py`（诊断复现）

**测试/门禁**：cube 9/9 + T022 22/22 + frames 4/4 + 复核链路回归（eval_review/graph_builder/evidence_graph/review_adjudication/independent_review/proposition_verification/verifier_independence/review_falsification/budget_review/graph_persistence）全绿；session 全目录 + trace 安全/writer 回归仅 1 预先存在失败（repository_baseline HEAD vs 未提交工作树，提交后自愈）；翻译 56 passed；dispatch 指纹 dbc4c5f9 不变；架构门禁在本会话改动时点绿（其后 handle_turn 指纹漂移来自**并行会话 core.py L4 改动**，需其作者评审 baseline）。

**真实运行证据**：`var/sc006_subway_rerun.{log,json}`（T022 轮，F 根因取证）、`var/sc006_subway_cubefix.{log,json}`、`var/sc006_violence_reviewfix.{log,json}`、`var/sc006_traffic_reviewfix.json`、`var/repro_review_violence*.log`；DB：`inv_58b97c282be7b5642500c95d`（130/48）、`inv_b14f33ea030b12ec45abba46`（cube 修复轮）、`inv_659beada9cb9fb82b1dd990b`（暴力修复轮）。

**文档**：`specs/051-investigation-delivery-reliability/validation.md §8`（第三轮根因补全）、AGENTS.md 051 第三轮条目。

---

## 6. 未验证 / 不得宣称

- 无独立 GT：**不宣称准确率/召回提升**；可宣称的是机制级改善（拒绝消失、完成率上升、余额已知、交付履行、复核可审计、翻译诚实），均有测量。
- 第三轮重跑终态（地铁/暴力/交通降级码集合与覆盖）以 JSON 证据为准，本报告中期数字不代表终态。
- 折叠→矛盾因果未消融（L4）；单模型豁免（H）由并行会话实施，本会话未验证其终态。
- 30min+ 真实长视频、多机位、ASR、真实浏览器翻译交互未实测。
- **平台服务已于 17:37 重启加载本轮全部修复**（旧 pid 91186 → 新 pid 13286，/api/health 200；重启前确认无运行中平台任务；GUI 刷新页面即生效）。CLI 重跑脚本为独立进程，不受重启影响。
- 崩溃诊断 run（inv_659beada9cb9fb82b1dd990b，并行会话 L4 编辑中间态导致 AttributeError）在库中遗留 running 态调查记录，属诊断残迹，不影响新运行。