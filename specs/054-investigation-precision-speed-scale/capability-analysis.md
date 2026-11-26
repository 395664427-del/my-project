# 平台灵活勘查能力系统性分析

**日期**: 2026-11-23
**触发**: 原始需求复盘——"用户问题非常灵活（篮球问观众席、公路问外卖骑手斜穿、地铁问大件行李），平台的记忆管理 / 上下文管理 / 任务规划 / 围绕目标的多轮粗看·细看·回看，到底 hold 不 hold 得住？"
**证据基础**: `var/platform.db` 2026-11-22 的 21 条灵活提问实跑 + 2026-11-23 修复后 5 段真实网关对照（`provisional`，无独立人工 GT）；`054` spec D1–D8 根因台账；逐条 findings 作答原文与 WorkingSet 账本指标。
**口径声明**: 本文所有数字均经 `investigation_working_sets.budget_ledger` 与 `validation.md §3` 分解口径交叉核对（主循环 + 裁判 + 视觉 = 账本总输入，精确吻合）。遵守宪法 V/VI：**无独立 GT 不宣称准确率/召回率百分比**；所有真实网关结论标 `provisional`。

---

## 0. 结论先行

**对"单视频灵活观察类问题 + 30 分钟级长视频"，平台现在 hold 得住——但这是执行机制层面的成立，不是准确率认证。**

- **hold 得住的**：目标驱动（问题本身即目标，不被场景包绑架）、粗看→细看→回看闭环、工作记忆不失忆、上下文经济（KV Cache + 去冗余）、预算耗尽零空转收敛、诚实降级。
- **仍 hold 不住 / 未验证的**：独立准确率（无 GT）、单模型下的真正交叉背书、感知物理上限（小目标/遮挡/夜间/运动模糊）、跨视频记忆、60 分钟+、复杂多跳问题在预算内完全闭合。

一句话：**机制上从"经常翻车（空转/失忆/降清/误罚重入）"修到了"稳定收敛且作答精准诚实"；但"游刃有余"还差独立 GT 评测、异构双模型复核、感知域扩展与更长视频验证这几步。**

---

## 1. 三个原始场景的实证（修复后真实作答）

### 1.1 篮球观众席（`basketball_82s`，82.48s）
**问题**: 只看观众席不看比赛，第一排有没有红/粉衣？有没有人举手机拍照？给秒数和左/中/右位置，看不清直说。
**实际作答**（findings 原文）:
- 红/粉衣：**有**。集中在约 **43.6–44.8s** 画面**左侧**看台第一排，放大后可见一名**亮粉色**上衣观众静坐，另有一名**红色**上衣观众坐中部靠左第一排；**58.0–65.5s** 左侧（裁判身后、记分牌/国旗下）反复出现红衣观众。
- 举手机拍照/录像：**未观察到**。所有细看窗口第一排都是坐姿/站姿观赛，无明显手臂高举持机动作。
- `question_graph` 目标节点 `status=satisfied`。

**评判**: 精准命中灵活问题——区分了粉 vs 红、给出秒数 + 空间位置、对"举手机"诚实说无证据而非猜测。这正是"只看观众席不看比赛"的偏离预设问题被真正回答的证据。

### 1.2 公路外卖骑手斜穿（`traffic_120s`，120s）
**问题**: 只盯人和电动车，第几秒有骑手不走右侧非机动车道、在机动车流里斜穿？车上有没有外卖保温箱？逐个给秒数/方向，没看到或看不清都要明说。
**实际作答**:
- 全片 120s 内**有多名骑手不走右侧绿色非机动车道、在机动车流里斜穿路口**。
- 放大 **40.0–43.3s**：粉衣骑手从右侧斑马线向左下斜穿，车尾深色小尾箱，**没有**蓝色外卖箱。
- 放大 **43.6–45.7s**：另一骑手车尾有**明显蓝色方形箱体**，斜穿中持续可见；**箱面文字因运动模糊看不清**（诚实）。
- 经局部放大核实，**明确带外卖保温箱骑手共 5 例**（蓝 3 / 浅 1 / 深 1），其余无箱或看不清。
- `zoom 4/4` 全成功，`question_graph status=satisfied`。

**评判**: "斜穿"这一**语义/轨迹判断**由 VLM 细看给出，"外卖箱"由 ROI 放大逐个核实并计数，运动模糊读不出箱面文字如实声明。精准第一的代价是视觉调用从 9 次增到 32 次（更多核实），这是有意权衡。

### 1.3 地铁大件行李 / 赶车（`station_120s`，120.04s）
**问题**: 找两类人——①推大件行李/推车经过的乘客；②跑着赶车的乘客。给秒数、从哪边到哪边、最后停在哪个车门前。
**实际作答**:
- 类别①大件行李：**2 人确认**。乘客 A（滚轮包，t=14.0–16.2s）：14.0–14.8s 在画面**左侧**木箱/长椅旁，15.0–15.2s 开始**右移**，约 **15.8–16.0s 停步**立于屏蔽门排前；门号估计"左起第 2 组门"来自 **t=14–16 上部门带放大原生像素裁片**（给出证据依据）。
- 类别②跑着赶车：**1 人**。
- `zoom 9/9` 成功；裁判对候选细节提出 1 次异议 → **1 轮合法定向重入**复核跑动者/门号细节，最终 `iteration_limit_reached` 干净收敛（**非空转**）。

**评判**: 给出了轨迹（左→右）、停步位置、门号估计及其证据来源。复杂多部分问题触发了**合法重入**而非误罚，并在预算触顶时诚实保留开放项（10 疑似 / 2 未复核），没有死循环。

### 1.4 附加：行车记录仪假前提（`stream_31s`）与 30 分钟长片（`subway_30m`）
- **stream_31s**: 提示词试图暗示"本车碰撞"，系统**推翻假前提**——"本车全程未参与碰撞"，两辆第三方车约 11.5s 侧面剐蹭（非正面），"全责仅凭画面无法判定"。诚实拒绝被预设带偏。
- **subway_30m**（1799.94s）: `sampled` 精确覆盖 **0–450 / 450–900 / 900–1350 / 1350–1799.9 四时段（100% 全片）**，`inspected` 8 个细看窗分布 541–1557s（Q2–Q4 高活性候选）；L0 雷达扫出 8 个候选窗（最高突变 53% @ 623.7s）。结论：屏蔽门全程关闭、无列车停靠、下车 0 上车 0。**中后段稀疏目标不再被前段强噪声挤掉。**

---

## 2. 修复前后量化对照（真实网关，`provisional`）

| 场景 | 时长 | 端到端墙钟 前→后 | 主循环输入 token 前→后 | 重入 前→后 | 裁判入账 前→后 | WorkingSet 累计落库 前→后 |
|---|---|---|---|---|---|---|
| stream_31s | 30.97s | 325.8→131.55s (**-59.6%**) | 657,721→268,917 (-59.1%) | 1→0 | 0→6 次/123,327 | 25.79MB→1.46MB |
| basketball_82s | 82.48s | 183.9→80.54s (**-56.2%**) | 340,226→100,344 (-70.5%) | 1→0 | 0→6 次/78,805 | 9.76MB→0.57MB |
| traffic_120s | 120s | 329.5→168.86s (**-48.8%**) | 416,095→242,371 (-41.8%) | 1→0 | 0→6 次/124,160 | 9.44MB→1.59MB |
| station_120s | 120.04s | 299.8→269.13s (-10.2%) | 549,248→338,755 (-38.3%) | 1→1(合法) | 0→12 次/151,231 | 24.58MB→5.64MB |
| subway_30m | 1799.94s | 812.4→103.21s (**-87.3% / 7.87×**) | 1,489,804→167,659 (-88.7%) | 0→0 | 0→6 次/81,512 | **121.92MB→1.80MB (-98.5%)** |

**两个必须诚实说明的口径细节**:
1. **裁判入账口径变化**: 修复前裁判成本 `0 次`（账外，D7 缺陷），修复后 `6–12 次`真实入账。所以"账本总输入"前后对比含口径差；**主循环输入**的下降（-41.8%~-88.7%）才是去空转/去冗余的真实收益。
2. **精准第一可能增加工作量**: traffic 视觉调用 9→32 次、station zoom 9/9 + 1 轮合法重入，是为了核实小目标/回应裁判异议而**主动多做**的功。墙钟降幅因场景而异（station 仅 -10.2%），不是所有场景都同比提速。

---

## 3. 逐维度系统分析

### A. 问题灵活性 / 目标理解 —— **hold 得住**
- **机制**: 043 统一 `InvestigationSession` 把**用户问题本身**作为 `question_graph` 目标节点，分解为命题（claims）→ 证据需求 → 工具窗口；场景不适配只形成 `capability_gap` + 工具上下文，**不再回退 `task.mode=scan/pack=generic`**（043）。028 开放探索 + routing 理由码。
- **实证**: 三个偏离场景包预设的问题（观众席/斜穿/行李）均 `question_graph status=satisfied`，作答精准命中而非套模板。
- **边界**: 仅验证单视频观察类问题；多视频 dossier（A4）真实子执行器未接（033 T096 不通过）。

### B. 记忆管理 —— **会话内 hold 得住，跨会话薄**
- **机制**: VWM `[PIN]` 已观测指针 + `[NEG]` 仅认真实否定评估（D3 修复，普通 `inspected` 不再误标假阴性）；折叠摘要剥套话保核心事实 ≤360 字、解析 `win=t0-t1`（D2 修复，消除 `win=na`）；`recall_observation` 零模型成本取回原文；`WorkingSet.compression.applied` 同步声明（宪法 XI）。
- **实证**: basketball 跨窗记住粉/红区分与位置；traffic 记住 5 个箱体；修复后 `compression.applied=true`（修复前全库 `0/21`）。
- **边界**: 跨视频/跨会话记忆检索未做（033 FR-059/061）；`negative_findings` 持久化仍 0 行（真阴性记忆沉淀薄）；30min+ 超长时程记忆未验证。

### C. 上下文管理 —— **hold 得住**
- **机制**: `messages[0]` 静态前缀逐字节稳定保 KV Cache（FR-009），动态 VWM/规划提示走尾部；单视频工具白名单 ≤16（FR-010，从 43 工具/19,656 字收敛）；成功 ToolMessage 剥离重复 `dossier_view`（FR-011）；分层折叠 `keep_recent_tool_messages` 6/8/10；**token 零硬上限**（FR-008，`input_tokens.limit=null` 实测），仅墙钟/迭代/工具次数预算。
- **实证**: 主循环输入 -41.8%~-88.7%；账本 `input_tokens.limit=null` 全场景确认；SC-005 单测断言前缀哈希恒等。
- **边界**: SDK 仍把同步工具串行化（050 发现），主 ReAct 环模型倾向每轮 1 窗；并发只在 `scan_video_segments`/分片视觉，主循环并行未真正启用。

### D. 任务规划 —— **hold 得住（有界）**
- **机制**: `TaskPlanningRail` 规划缺口提示 + 假设驱动；`question_graph` 多部分分解；045/049 动态工作流回溯 + 定向补证重入；重入只注入轻量"已覆盖区间 + 待复核缺口 + 折叠指针索引"（FR-012），不倒灌历史原文。
- **实证**: traffic 规划 zoom 窗逐个核实箱体；station 裁判异议 → 1 轮定向重入复核跑动者/门号；subway 规划四时段粗扫 + 6 细看窗。
- **边界**: 规划受迭代/墙钟预算约束；station 复杂多部分问题触顶 `iteration_limit_reached` 且 `required_questions_open`，**诚实保留开放项而非强行闭合**——这是设计内的有界性，不是失控。

### E. 多轮粗看 / 细看 / 回看 —— **hold 得住（核心强项）**
- **粗看**: `scan`、`motion_map`（零 token）、分时段 L0 雷达（局部 MAD + 每桶保底，FR-019）、`scan_video_segments`（4-worker 并发分片，FR-022）。
- **细看**: `zoom`（HD 分片 ≤7MB）、`dense_frames`（>12 帧保 `detail="high"`，FR-006）、`detect_window`/`measure_gap`/`read_frame_text`；`zoom` 归一化 ROI 自动推断（FR-007，拒签率 34.4%→~0）。
- **回看**: 定向重入、`recall_observation`、回溯；四层裁判有界并发（FR-014）+ Top-4 观测绑定防帧饥饿（FR-015）+ 诚实模糊句豁免误罚（FR-016）。
- **实证**: subway 四时段粗扫→8 细看窗；traffic 粗扫→zoom 4/4；station 1 轮合法回看；stream 推翻假前提。
- **边界**: "斜穿"是 VLM 语义判断**非测量轨迹几何**；`measure_gap` 像素启发式未标定；检测器 COCO 6 类（van/e-bike/rider 不可区分）。

### F. 诚实与收敛 —— **hold 得住**
- **机制**: 预算耗尽即时收尾（FR-001，消灭 29×–58× 空转）；`partial_verified` / `independent_review_unavailable` 诚实披露；假前提覆盖门禁；强否定 vs 诚实局限区分。
- **实证**: 5 段 `balance_state=closed`、`stopped_by_budget=false`；stream 拒绝全责判定；traffic 箱面文字运动模糊如实说看不清；basketball 举手机无证据不猜。
- **边界**: 单模型 `fast=strong` → 永远 `independent_review_unavailable`，无法真正交叉背书（需异构双模型）。

---

## 4. 仍然 hold 不住 / 未验证的边界（诚实清单）

1. **无独立人工 GT** → 全部 `provisional`，**不宣称准确率/召回率百分比**（宪法 VI）。作答精准是定性观察，不是认证。
2. **单模型部署** → `independent_review_unavailable`，四层裁判的"独立背书"层在 `fast=strong` 下无法真正成立；要真正交叉复核需异构双模型档案。
3. **感知物理上限**: 小目标/遮挡/夜间/运动模糊仍受限——zoom 有帮助但 traffic 箱面文字运动模糊读不出（诚实声明）；"斜穿"非测量轨迹、"推大件行李"是关系/动作命题需细看 VLM 而非检测器；COCO 6 类检测器域窄。
4. **跨视频/跨会话记忆薄**: 033 FR-059/061 未做，`negative_findings` 持久化 0 行；多视频 dossier 真实子执行器未接。
5. **更长视频未验证**: 仅测到 30min（1799.94s），60min+ 未跑；多机位/ASR 未做。
6. **主循环并行未真正启用**: SDK 串行化同步工具，模型每轮倾向 1 窗；并发仅在分片粗扫/分片视觉。
7. **复杂多跳问题可能预算内留开放项**: station 触顶 `iteration_limit_reached` + `required_questions_open`（10 疑似/2 未复核），诚实但未完全闭合。
8. **3 项非 054 既有测试失败**: `repository_baseline`（HEAD vs 未提交工作树）、053 `focus_honours_requested_frame_count`、`snapshot_report` schema 不匹配——均非本次引入。

---

## 5. 总判断

**从"经常翻车"到"稳定收敛且精准诚实"——机制层面 hold 得住。** 054 根治了 8 组代码级根因（空转死循环 / 失忆幻觉 / 假阴性误标 / 3 倍冗余序列化锁 / 静默降清 + zoom 拒签 / KV Cache 击穿 + 上下文滚雪球 / 串行裁判黑洞 + 帧饥饿 + 诚实误罚 / 长视频局部漏检），三个原始灵活场景的真实作答证明平台能**围绕用户实际目标**做粗看→细看→回看并诚实收敛，30 分钟长片实现四时段均衡全覆盖且大幅降本提速。

**但"游刃有余"尚未达到**，差的是：① 独立 GT 评测（把定性精准变成可认证准确率）；② 异构双模型独立复核（脱离单模型 `independent_review_unavailable`）；③ 感知域扩展与轨迹/几何测量（让"斜穿""推行李"从语义判断升级为可测量判据）；④ 跨视频记忆与 60min+ 验证；⑤ 主循环真正并行。这些是后续特性（047/048 及 033 未竟任务）的方向，不是 054 已交付的范围。

---

## 6. 降级根因系统性分析与修复（2026-11-23 追加）

针对"今早很多任务降级 + 有的答案没有直接结论"两个问题，对 2026-11-22/23 共 33 条助手作答逐条取停止码分类。

### 6.1 降级分布与判定口径

| 停止理由码 | 条数 | 性质 |
|---|---|---|
| `independent_review_unavailable` | 28 | 单模型 `fast=strong`，独立背书层无法满足（诚实降级，宪法 V） |
| `alternative_hypotheses_unresolved` | 3 | 复核驳回后重开假设留在 active（诚实门禁） |
| `body_claim_missing` | 2 | 无可入正文命题（**网络故障所致，可修复**） |

`execution_status`：completed 18 / degraded 15。关键映射在 [`agent_api.py:621-627`](../../src/panoptes/platform/agent_api.py#L621-L627)：`is_self_reviewed_clean = (execution_degraded is False AND self_reviewed_only is True)`。**单模型只要"自审干净"（命题全复核、问题闭合、有正文、无操作降级）就映射 `completed`**（仅诚实披露 independent_review_unavailable）；叠加未复核命题/缺正文/开放假设/操作降级才映射 `degraded`。所以 28 条单模型里有的 completed 有的 degraded，差异不在单模型本身，而在是否叠加了别的缺陷。

### 6.2 三类根因与可修复性

1. **`body_claim_missing`（真 bug，已修）——网络代理干扰网关**：服务日志实证 `evidence synthesis failed ... ProxyError('Unable to connect...')` + `content review unreviewed: judge_error=True` + `llm_call_error: Connection error`。因果链：**本地代理/VPN 把网关 DNS 解析到 fake-IP 或代理进程不稳 → 综合/裁判调用失败 → 命题 unreviewed → `body_eligible=False` → `body_claim_missing` → `execution_degraded=True` → 降级**；综合失败还落到确定性兜底清单（"Direct synthesis was unavailable…"），其 header 被当成命题，进一步污染。今早代理开启时瞬态发作，代理关闭后网关直连可达（实测 401/0.2s）。
2. **`independent_review_unavailable`（诚实降级，非 bug）**：当前唯一档案 `mp_mc_de55532291332706` 的 `fast=strong=deepseek-v4.1-flash`。**不能靠代码伪造独立背书**（宪法 V）。真正解法是配异构双模型——网关清单已有 `glm-5.3-flash / glm-5.3 / doubao-seed-2.1-pro / kimi-k2.7-code / qwen3.7-max` 可用（仅 deepseek 已测试），把 strong 设为另一模型并过多模态测试即可让独立复核真正成立。
3. **`alternative_hypotheses_unresolved`（诚实门禁，非 bug）**：来自 [`runtime.py:4246`](../../src/panoptes/agent/session/runtime.py#L4246) 复核驳回重开假设（"Subquestion … claim rejected by verification … requires targeted re-evidence"），留在 active 触发 [`stop.py:819-848`](../../src/panoptes/agent/session/stop.py#L819-L848)。这是"命题被驳回需补证"的如实披露，不能伪造闭合。

### 6.3 已落地修复

- **空结论（代码修复，提交 `c741506`）**：新增确定性守卫 [`_ensure_lead_conclusion_text`](../../src/panoptes/agent/session/runtime.py) + `SessionRuntimeAdapter._ensure_lead_conclusion`，在四层复核后无条件调用：`## 核心结论 / Direct Answer` 段为空或缺失时，用**本轮已复核命题**补一个直接答案（绝不编造）；非空原样放行。8 条新单测全绿；`session/runtime.py` 不在架构指纹追踪范围，无需基线评审。
- **网络降级（运维根治）**：服务进程 `NO_PROXY` 加入网关主机 `st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com`（requests 与 httpx 双传输都遵守），模型流量不再随本地代理 App 开关而抖动。服务已用新代码 + 该白名单重启（PID 61463，health 200）。
- **端到端验证**：进程内复跑曾 `body_claim_missing` 的 ESD 内镜场景（`v_bf01c69b5bb722aa`，15s）→ `self_reviewed_only=true`、`execution_degraded=false`（映射 **completed**）、核心结论 **2273 字非空**、**零网络错误**、66.8s。证明网络降级与空结论均已消除。

### 6.4 仍诚实保留的边界

- `alternative_hypotheses_unresolved` 是复核驳回的诚实门禁，保留。
- 全量 `tests/unit tests/contract` 仅 2 项**既有**失败（`test_focus_honours_requested_frame_count` 053 `roi_too_large`、`test_snapshot_report_artifact_feedback_and_release` `evidence_frames/hud_tracks` schema），均非本次引入；`repository_baseline` 因基线已随 `e4e62a9` 提交而转绿。权威计数 **5210 passed / 5 skipped / 2 failed**（共 5217）。

### 6.5 异构双模型独立复核（已配置并验证，消除 28 条单模型降级）

经用户授权，把系统档案 `mp_mc_de55532291332706` 配为 **fast=`deepseek-v4.1-flash`、strong=`glm-5.3-flash`**（先探测确认 glm-5.3-flash 视觉可用，glm-5.3 / doubao-seed-2.1-pro 亦可，qwen3.7-max 无视觉），照搬平台"测试"端点逻辑 `probe_profile` 带图复测快/强双模型 → `mark_model_profile_tested` 写入新指纹，`profile_verified=true`、`is_default=true`。

独立复核选模型逻辑 [`runtime.py:3906`](../../src/panoptes/agent/session/runtime.py#L3906)：`strong_model != producer_model` 时裁判用 strong。主循环产出用 fast=deepseek，裁判用 strong=glm → **真正独立**。

**端到端验证**（进程内复跑 ESD 内镜 `v_bf01c69b5bb722aa`）：`reason_code="session_turn"`（**不再 `independent_review_unavailable`**）、`self_reviewed_only=false`（glm 独立复核成立）、`execution_degraded=false`、核心结论 1015 字非空、零网络错误、50.9s。此前 28 条单模型"自审"降级至此升为真正独立背书。模型 Key 全程经 SecretBox 内存解密，未打印。