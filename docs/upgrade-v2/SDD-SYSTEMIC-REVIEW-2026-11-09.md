# 视频深度推理平台 · 系统性 SDD 诊断报告

> **日期**：2026-11-09 · **基线**：当前工作树（宪法 v1.2.0 / specs 001–033 / `docs/upgrade-v2/` recon 01–04）
> **口径**：按 GitHub Spec Kit 的 `constitution → specify → clarify → plan → tasks → analyze → implement → converge` 门禁评估；
> 事实以 `文件:行号` 为准，单样本数字一律标注，未跑真实网关的结论一律写「未验证」。
> **本报告只做诊断与补充建议，不改代码、不改现有 spec。**

---

## 0. 结论先行

**一句话判断**：这个项目的**规格与工程骨架是同类项目里少见的扎实**，但当前问题不在「功能没写完」，而在 **架构范式已经从「确定性流水线」转向「模型自主勘查」，而宪法、编号体系、验收门禁、事实源治理仍停留在流水线时代**。结果是：33 个 spec 各自正确，合起来不是一个系统；文档里写的能力与运行时能做的事之间，有多处是**结构性**而非进度性的差距。

| # | 结论 | 严重度 | 性质 |
|:--|:--|:--|:--|
| 1 | **宪法没跟随范式变更修订**。用户愿景是「视频版 Claude Code」（模型自主规划/回看/记忆），但宪法 9 条原则里**没有一条**规定决策权归属、记忆作为一等能力、轨迹单一事实源；Principle VII 反而把 P0–P6 固化成「永不重写的骨架」。`recon/04` §7.7 自己承认「把骨架拆成工具需要宪法级决策」，但**该修订至今未做**。 | **CRITICAL** | 本次新发现（治理层） |
| 2 | **编号与术语已失守**。蓝图、运行时模型、实际 spec 目录对同一组 `032–037` 给出**三套互相冲突的含义**；`034` 一处是「报告版式」、一处是「勘查循环」。`specs/README.md` 规格清单止于 030，031/032/033 未登记。 | **CRITICAL** | 本次新发现 |
| 3 | **SDD 门禁是「文档自评」，不是机器可判定**。012 两份 checklist 全勾选、tasks 189/206，但 validation 里 30/50 条 SC「未验证」、8 条「未通过」；Constitution Check 只在 plan 做设计期自评，Complexity Tracking 为空；宪法 VI 的回归门禁因 006 未实现而**事实上是死条款**。 | **CRITICAL** | 本次新发现 |
| 4 | **真实有效性从未被测量**。唯一一次端到端事件级实测是 **0/5**（`specs/002-agent-runtime/validation-2026-10-20.md:25-33`）；012 `dr_v1` 60 题中 **56 题期望「无法确定」**，`eval deep --allow-cost` 从未跑；`gt_v2` 真实回归从未跑。此后的「100%」都是窗口级 GT，且 gold 来自平台自己的报告。 | **CRITICAL** | 仓库已记录，本报告归入验收门 |
| 5 | **决策权分裂 + 三道静默硬墙**。「下一步看哪」由四拨主体决定；单轮最多 3 次取证 × 12 帧 × 6–12s 窗口 ≈ **36 秒画面**，`scan(0,180)` 被静默钳成 `scan(0,6)`，`mode=deep` 永远不进 ReAct。 | **HIGH** | recon 01 / 蓝图已详述 |
| 6 | **记忆不是记忆**：一次运行写一条整片 `0–duration` 字符串、词重叠召回、无 events/entities 表、无压缩、无跨视频；「多目标/跨片段推理」在数据模型层不可表达。 | **HIGH** | recon 03 / 033 已详述 |
| 7 | **Agent 操作记录显性化失真**（原始需求明确问过）：4 套运行记录并存，且 `run_record.steps` 来自 Recipe **声明**而非执行；A3 确认后跑的是整条 CLI，`plan.steps` 不产生执行。前端部分路径展示的是「计划」而非「做过什么」。 | **HIGH** | 本次新发现（recon 零散提及，未串起来） |

> **最需要立刻处理的一件事**：不是加功能，是**先修订宪法并冻结编号/术语注册表**，否则 034 之后每新增一个 spec 都会继续放大不一致。

---

## 1. 核查口径

| 层 | 已核查资产 |
|:--|:--|
| 规范 | `.specify/memory/constitution.md`（v1.2.0，9 原则）、`.specify/workflows/speckit/workflow.yml`、`spec-template.md`、`plan-template.md`、`tasks-template.md`、`specs/README.md` |
| 原始需求 | `video-deep-analysis-request.txt`（VLX-VR 借鉴 + 四问）、`docs/upgrade-v2/CLAUDE-CODE-FOR-VIDEO.md`、`AGENT-V2-BLUEPRINT.md`、`RUNTIME-MODEL.md` |
| 规格 | `specs/001–033`（33 个目录；018/019/020、034–039 无目录），重点 012/016/017/021–033 |
| 代码 | `src/panoptes/agent/reasoning/`（28 文件 6114 行）、`routing.py`、`planning.py`、`eyes.py`、`eyes_tools.py`、`agent_runtime.py`、`evidence/memory.py`、`platform/agent_api.py`、`web/app/*` |
| 自评 | `recon/01-agent-loop.md`、`03-memory-eval.md`、`04-pipeline-coupling.md`、`specs/012/validation.md`、`specs/*/validation.md` |

**Spec Kit 判定依据**（`workflow.yml:39-74`）：specify 后有 `review-spec` gate、plan 后有 `review-plan` gate；`plan-template.md:41` 要求 Constitution Check **在 Phase 0 前通过、Phase 1 设计后复查**；`:108` 要求 Complexity Tracking 只在有违反项时填；`spec-template.md:106-118` 要求 SC 必须 technology-agnostic 且 measurable。宪法 §Development Workflow 追加了 clarify / analyze / converge。

---

## 2. 愿景 vs 现状：能力矩阵

愿景拆自 `video-deep-analysis-request.txt` 与 `CLAUDE-CODE-FOR-VIDEO.md` 的八能力域。✅=可用且有代码 ⚠️=有但被削弱/不闭环 ❌=缺失或不可表达。

| 愿景能力 | 现状 | 判定 | 关键证据 |
|:--|:--|:--|:--|
| **通用性**（不写死、加能力不改调度器） | A0–A4 仍靠 `planning.select_ladder` + intent 词表分流；宪法 IX 只禁「拒绝」，未禁「按意图分流」 | ❌ | `agent/planning.py:77-182`；`core.py:695-713`；`CLAUDE-CODE-FOR-VIDEO.md:9-30` |
| **复杂视频分析** | 有界控制器完整实现，但 3 轮 / 12 次视觉 / 120 帧；ReAct 6 迭代 / 3 次取证 | ⚠️ | `reasoning/controller.py:177`；`reasoning/budget.py:22-28`；`agent_runtime.py:277` |
| **记忆（跨轮/跨片段/跨会话）** | 同视频跨会话有 `memory_summaries`；**整片一条字符串 + 词重叠召回**；跨视频不存在 | ❌ | `controller.py:1076-1107`；`evidence/memory.py:83-84,349` |
| **多个目标 / 实体推理** | `investigation_entities` 表已建但**零写入**；`same_entity` 链边从不产出；`identity_ambiguous=False` 硬编码 | ❌ | `migrations.py:1643-1654`；`link.py:42`；`controller.py:375`；`loop/adapters.py:72-100` |
| **粗看（全片）** | `scan(0,180)` 被 `clamp_window` 钳成 `scan(0,6)`，钳制只在 payload 里留一句字符串 | ❌ | `eyes_tools.py:160-197`；`032/spec.md:18` |
| **细看 / 逐帧** | `zoom`/`dense_frames` 真实存在，但 12 帧封顶 → 12s 窗口只有 1fps（低于自家 `assess.py` 秒级结论门槛） | ⚠️ | `eyes.py:84,119,143`；`assess.py:73-81` |
| **回放 / 快进快退 / 任意秒跳转** | 前端播放器**完整**（`seek`/`stepFrames`/`playbackRate`/键盘逐帧/受权帧 API）；**但不是 agent 工具** | ⚠️ | `web/app/player.js:246,255,806,824`；`platform/app.py:866-904`；`src/` 中 `seek/step_frame/rewind/playhead` 作 agent 工具 **不存在** |
| **自主决定「回看哪里、看几遍、何时收工」** | ReAct 路径模型可给窗口但 3 次封顶且**无窗口记忆**；deep 路径由 `locate.py` 固定权重决定；**无 `ascend`（细→粗）**，早期定位错不可恢复 | ⚠️ | `locate.py:19-24,193`；`controller.py:744-760`；`agent_runtime.py:273` |
| **代替人推理** | 唯一真实事件级测量 0/5；真实网关深推理评测未跑；fixture/窗口级 GT 不能替代 | ❌ | `specs/002.../validation-2026-10-20.md:25-33`；`specs/012/validation.md:246` |
| **Agent 操作记录显性化 / 用户旅程** | 前端推理工作台 + SSE + 四视图 + citation 回原帧**已实现**；但事实源分裂、部分 steps 是计划不是执行 | ⚠️ | `web/app/reasoning-workbench.js`；`recon/04` §7.3；`030/tasks.md:34` |
| **证据链 / 覆盖 / 诚实降级 / 双语 / 成本** | 全项目最强项，宪法 I–VI 在 deep 路径基本落地 | ✅ | `reasoning/answer_gate.py`、`coverage_v2.py`、`compose.py` |

**覆盖率**：11 项里 ✅1、⚠️5、❌5。愿景中「最像 Claude Code」的三项（通用性、记忆、多目标）恰好都是 ❌。

> **一处正面规格冲突（本次新发现）**：用户要「想看几遍看几遍」，但 `012/spec.md:356` **FR-064** 明写「没有新增证据时 MUST NOT 反复观察同一窗口」；而 `032/spec.md` **FR-013** 允许「除非 `purpose=复核`」。**两个 spec 对同一行为给出相反规则**，且 012 的 SC-022 把「无新增证据的重复窗口观察」定为 **0 次**。这不是实现问题，是规格冲突，必须先在宪法/术语层裁定「复核目的例外」。

---

## 3. SDD 规范性缺陷（按门禁分层）

### 3.1 宪法层 · Constitution

| ID | 缺陷 | 证据 | 后果 |
|:--|:--|:--|:--|
| C-01 | **范式变更未触发宪法修订**。宪法治理条款要求「上位方法论变化时须评估是否触发宪法修订」；`CLAUDE-CODE-FOR-VIDEO.md`/蓝图/RUNTIME-MODEL 已把目标改为「模型自主勘查」，但宪法仍是流水线范式（P0–P6、L0–L4、场景包边界），无「决策权归属」「记忆/时间线是一等产物」「轨迹单一事实源」「能力目录单一真相」任何一条原则。 | `constitution.md:178`、`:85-93`；`recon/04:549-552` | 新架构在宪法上无合法位置；每个新 spec 只能靠「规范性引用 012」打补丁（如 `016/spec.md:377-378`「措辞不一致时以 012 为准」） |
| C-02 | **Principle VII 与目标架构直接冲突**。VII 规定 P0–P6 骨架永不重写；而 `AGENT-V2-BLUEPRINT.md:241` 决定「P0–P6 从主线降级为一个 Recipe/工具」，`recon/04` TOP-1 要求拆 `pipeline/stages.py` 门面。 | `constitution.md:85-95`；`recon/04:549-556,647` | 做任何工具化改造都要么违规、要么绕开宪法；`recon/04` 给的两条合规路径**没有一条被采纳为宪法修订** |
| C-03 | **Principle VI 回归门禁不可执行**。宪法规定「提示词/模型/参数变更 MUST 附 `gt_v2` 对比表，无表不予合并」；但 006「评测与场景包」状态是「未实现 / tasks 待生成」，`eval/report.py` 只出单次指标、**一键 baseline vs candidate 对比表不存在**，012/016 的 validation 都承认 `gt_v2` 真实回归未跑。 | `constitution.md:74-83`；`specs/README.md:18`；`recon/03:322-336`；`specs/012/regression-gt_v2.md:3` | 021–028 期间大量提示词/参数变更**没有可出具的对比表**；门禁是死条款，诚实性依赖人自觉 |
| C-04 | **README 与宪法漂移**。`specs/README.md:125` 仍要求 plan 逐条声明「Principle I-VIII」，宪法已到 IX（1.1.0 增补）。 | `specs/README.md:125`；`constitution.md:105-115,187` | IX 在部分 plan 的 Constitution Check 里可能漏检 |
| C-05 | **无技术债登记处**。宪法 Governance 说「与代码现状冲突时以宪法为准并登记技术债」，但仓库没有统一 debt register；`recon/01:23` 发现 `AGENTS.md:270` 声称「A2 已换成调用工具」而内联 `eyes.run` 仍在，此类漂移散落各文档。 | `constitution.md:3,176`；`recon/01:23`；`recon/04:366` | 漂移无法被 `/speckit-analyze` 系统发现 |

### 3.2 规格层 · Specify

| ID | 缺陷 | 证据 | 后果 |
|:--|:--|:--|:--|
| S-01 | **编号语义三重冲突（本次新发现，最硬的一条）**。同一组编号在三处含义不同：<br>· `AGENT-V2-BLUEPRINT.md:540-543`：032 离线基座 / 033 身份层 / 034 勘查循环 / 035 原语 / 036 记忆 / 037 评测<br>· `RUNTIME-MODEL.md:328-330`：032 索引 / 033 身份 / 034 循环 / 035 工具 / 036 记忆<br>· 实际目录：032 = `analyst-agent-core`（勘查员内核）、033 = `agent-capability-system`（能力系统）；`032/spec.md:56` 与 `033/spec.md:66` 又把 **034 定义为「报告版式」** | 见左列路径 | 任何人按蓝图去 `specs/032` 找「离线基座」会拿到完全不同的东西；**这些文档都在 `docs/`，不在 SDD 治理范围内**，所以冲突不会被任何门禁拦下 |
| S-02 | **悬空依赖 / 空号**。017 把 018/019/020 列为「前置」（事件 v5 全量字段、评测口径），三目录不存在；032 `quickstart.md:184,234,600` 引用范围外 039（离线目录/分镜/实体）与 037（评测集），034–039 全无目录；016/030 依赖 015 的 PackFlow IR，而 015 **只有 spec、无 plan/tasks、未实现**。 | `017/spec.md:432,57-59`；`specs/README.md:58,27`；`030/spec.md:19,249`；`016/spec.md:412` | 违反 Spec Kit「user story 可独立实现/独立测试」；下游 spec 的前置条件永远不满足 |
| S-03 | **`specs/README.md` 已落后 3 个 spec**。规格清单止于 030（021–030 还被插在「设计积压」表之后），031/032/033 未登记；`README.md:50` 标 023「plan ✅」但目录无 `plan.md`。 | `specs/README.md:11-57`；实测 `023/` 仅 spec/tasks/validation | 路线图不可作为依赖判据 |
| S-04 | **两套 SDD 标准并存且未声明**。012/016/017/030/032 是重型（spec/plan/tasks/research/data-model/contracts/checklists/quickstart/validation）；021–028 只有 spec/plan/tasks/validation，多数缺 research/data-model/contracts/checklists；033 只有 spec + design.md + checklist，**无 plan/tasks/validation**。宪法与 README 没有「轻量 spec」的合法形态定义。 | 目录实测；`specs/README.md:108-120` | 同等编号、不同严格度，验收结果不可比；`030` 55/97、`032` 45/106、`033` 无 tasks 三种进度口径混用 |
| S-05 | **愿景能力在规格层没有 FR/SC**（本次核实）。012 `spec.md` 全文「快进/快退/逐帧查看/回看/看几遍/多目标/跨片段/自主决定」零出现；「回放」只指运行记录回放；「粗看/细看」只在 US 叙述里；tasks 无对应任务、validation 无对应评测。 | `specs/012/spec.md` 全文检索；`contracts/reasoning-api.md:421` 仅有 seek 契约 | 用户最核心的产品诉求**从未进入规格**，因此永远不会被验收 |
| S-06 | **SC 不可判定**。012 有 59 条 SC，其中大量依赖「冻结集 ≥60 题 / ≥10 段 5–15 分钟 / ≥2 段 30–60 分钟」「人工 rubric 双标注」「≥8 名目标用户」「LLM judge 校准留出集」，而这些资产从未建立（`dr_v1` 是 5 段 30–48 秒短片、56 题期望拒答、计数题 4 条、无 T7）；SC-029/041/057 是纯流程门，无数值。 | `specs/012/spec.md:431-523`；`eval/dr_v1.yaml:1-8`；`tasks.md:255,448` | 违反 `spec-template.md:106-118`「SC 必须 measurable」；59 条 SC 无法被机器判定通过与否 |
| S-07 | **spec 承诺在 tasks 无对应任务**：FR-045「超阈值付费调用前 MUST 用户确认」、FR-046「固定降级链」在 validation §3.7/§3.8 明确「没有前置门」「未实现」；FR-102/103/107（秒级 rollup、入库三档、受限 DSL 记忆查询）在 tasks 中零对应任务。 | `spec.md:328-329,502-511`；`validation.md:111-112`；`tasks.md:481-537` | spec 与实现长期并存，违反宪法「规格先于代码；不符时二者必改其一」 |

### 3.3 计划与任务层 · Plan / Tasks

| ID | 缺陷 | 证据 | 后果 |
|:--|:--|:--|:--|
| T-01 | **2026-10-28 的规格修订没有走 `/speckit-analyze`**（本次 grep 确认）。`FR-099–FR-107` / `SC-051–SC-059` **只在 `spec.md` 出现**（全目录 5 处命中全在 spec.md）；`plan.md:5` Input 仍写 FR-001–098 / SC-001–050；`tasks.md` 覆盖表止于 098/050 且无 T207+；`validation.md` 判定表止于 SC-050；两份 checklist 全按旧编号勾选。 | `spec.md:13,501-523`；`plan.md:5,371,378`；`tasks.md:481-537,623,628`；`validation.md:48-101` | 修订的 9 FR+9 SC **完全脱离任务与验收链**；spec 自己规定「先关 SC-021–027 → 冻结 R0 集 → 再改造」，但 tasks 的 T190–T206 仍按旧顺序，validation 里 SC-021–025 仍「未通过」 |
| T-02 | **Constitution Check 缺实现期复核**。`plan-template.md:41` 明确要求 Phase 1 后复查；012 `plan.md:416-425` 的 Post-Design Check 只按 **I–V / VI–VIII / IX 三组**（非 9 条）复查，`:412-414` Complexity Tracking 表为空（`—`），结论 PASS；但 `validation.md:112` 记录宪法 V 的固定降级链未实现、`recon/01` 记录宪法 I 的对话路径无证据闸门。 | `plan.md:62-80,408-425`；`plan-template.md:41,106-113` | PASS 是设计期自评，不覆盖实现；宪法合规没有运行期门禁 |
| T-03 | **tasks 勾选语义被稀释**。012 tasks 189/206 `[X]`、两份 checklist 30+50 条全 `[x]`；但 validation 里 30/50 条 SC「未验证」、5 条「未通过（缺陷已复现）」、4 条「需重验」。文档靠正文一句「`[X]` 只表示交付物已有记录，不代表验收」兜底。 | `tasks.md:15`；`validation.md:48-101`；`checklists/*.md` | Spec Kit 的 `review-plan` / `review-spec` gate 无法从 tasks 状态判断是否放行 |
| T-04 | **validation.md 内部状态未同步**。§2 判定表（初版）与 §6（2026-10-25 修复后）矛盾：SC-018 仍「不可点击 seek」但 §6.2.7 E2E `citation_seek` 通过；SC-026 仍「未实现」但 §6 记 202/SSE 通过；SC-045 仍「未验证」但 `release-drill.md:17-31` 记录两次演练已跑；`validation.md:112` 说降级链未实现、`:177` 说三级降级链已实现。 | `validation.md:69,77,96,112,177,225,240` | validation 作为唯一事实源失真，无法支撑发布判断 |
| T-05 | **任务状态三处口径不一致**：022 `T007 deep 控制器接入` 在 `tasks.md:8` 是 `[x]`，`validation.md:37` 说「未接入，留到下一轮」，`specs/README.md:49` 说「T007 未做」；`T102` 被三处声明「已撤回为未完成」但 `tasks.md:260` 仍是 `[X]`。 | 见左列 | 同类问题在 029/030/032 也存在（README 与 tasks 计数不符） |

### 3.4 一致性检查层 · Analyze（跨 spec）

| ID | 缺陷 | 证据 |
|:--|:--|:--|
| A-01 | **同一概念多套词表**：裁决三态 031 `confirmed/rejected/unreviewed`、017 `suspected/confirmed/refuted/verification-failed`、032「已确认/疑似/未复核」、033 又给一套映射；覆盖分区 032 **四分区** vs 033 **六分区**；原语 032 **12** vs 033 **13**；指纹 spec 6 项 / design 7 项；node 状态 `ok`/`succeeded`/`completed`；`canceled`/`cancelled`；同一「看」能力在 022/024/025/032/033 有 5 套命名。 | `031/spec.md:21,129`；`017/spec.md:83`；`032/data-model.md:258-266`；`033/revisions/2026-11-09-review-fixes.md:21-27`；`030/data-model.md:1711-1717` |
| A-02 | **spec A 把 spec B 的未来状态当现状**：030 FR-043/044 要求把 `playbook_ref`/`agent_policy_ref` 加进 029 的 `PackManifestV2`，而 `029/revisions/2026-11-04-identity-faces.md:13,97,155` 明写「无此字段」「只是占位」「当前不要按上表改代码/契约」；030 的前台 trace overlay（T073）与 runs/trace/SSE（T101）未实现，但 033 FR-098 「可回放轨迹」已当作既有能力引用。 | `030/spec.md:45,258-259`；`029/revisions/...:13,97,155`；`030/tasks.md:34-35` |
| A-03 | **033 要求先修订 032，032 无修订记录**：`033/spec.md:65` FR-111 明写「未修订前 MUST NOT 实现」，但 `032/` 无 `revisions/`，`032/spec.md:217` FR-016 仍是封闭 12 原语。 | `033/spec.md:65,503,525`；`032/spec.md:217` |
| A-04 | **能力目录对外宣称与可执行不符**：`capabilities/nodes.py` 声明 **16** 个描述符，只有 **11** 个 handler；`l0.motion`/`detect.objects`/`measure.gap`/`agent.inspect_window`/`human.confirm` 执行即 `handler_unavailable`；`AGENTS.md` 写「22 节点」在代码中无对应物。Recipe 的 `signal.free.l0` 等 4 个 `use` **无 handler**，A3 确认后实际执行的是 `mode=analyze` 整条 CLI。 | `recon/04:353-371,150-152,331`；`AGENTS.md` |
| A-05 | **两套测量实现会给出互相矛盾的数**：agent 侧 `detect_window`/`measure_gap_window` 用 6–8 帧 + `bbox_gap_pixel_heuristic`；P4 用 `perception/engine.analyze_candidates`。宪法 III 要求「测量优先、冲突并列」，但两个「测量」本身口径不同。 | `agent_runtime.py:455-493`；`perception/engine.py:72`；`AGENT-V2-BLUEPRINT.md:392` |

### 3.5 验证与发布层 · Implement gate

| ID | 缺陷 | 证据 |
|:--|:--|:--|
| V-01 | **评测是「拒答就能过」**：`dr_v1` 60 题 56 题 `should_refuse=true`；`acceptable()` 是与拒答话术做 0.45 词面重叠；`citation_rate` 统计的 `accessible` 在生产代码里**硬编码 `True`**，真解析器 `store.validate_citations` 只有测试调用。 | `eval/dr_v1.yaml:1-8`；`eval/deep_reasoning.py:43-68,114-118`；`reasoning/citations.py:17`；`recon/03:293` |
| V-02 | **窗口级 GT 的 gold 来自平台自己的报告**：025 `gt.json` / `gt_20.json` note 自述「gold 来自平台已确认报告/事件，不是独立人工标注」；23/23 是「看对时刻」不是「判对事件」。 | `specs/025.../validation.md:88-94`；`gt.json` note |
| V-03 | **成本台账口径不完整**：全仓只有 4 处写 `llm_calls.jsonl`；A2 观察、深推理、ReAct 取证/OCR、ROI 裁决、列车裁决**全部不入账**；官方 9,758/1,246 token 是 `llm_calls.jsonl` + `run_log.adjudication[]` **两张表人工相加**。宪法要求「逐次成本台账、总额=明细求和」。 | `recon/04:520-541`；`012/spec.md:360,506` |
| V-04 | **提示词版本号缺失**：A2 观察、深推理、ReAct 取证三条真实调用路径都不写 `prompt_version`；P2 agent 裁决写死 `v-gap`（沿用视觉提示词编号）。宪法 VI 要求提示词入库带版本、报告记录所用版本。 | `recon/04:525-526`；`constitution.md:79` |
| V-05 | **真实发布门全关**：012 validation 50 条 SC 中 30「未验证」、8「未通过/未实现」、4「需重验」，**无一条完整达标**；016 validation 判「not release-ready」；`gt_v2` 回归从未跑；≥8 名目标用户双盲测试未组织。 | `specs/012/validation.md:48-101,246-250`；`specs/016/validation.md:206-207`；`specs/012/release-drill.md:33-36` |

---

## 4. 设计缺陷（架构/能力层，独立于 SDD 流程）

> 以下 D-01～D-05 仓库的 recon/蓝图已有充分论证，此处只做**收敛归类**，不重复论证；D-06～D-08 是本次串联出的新判断。

| ID | 缺陷 | 一句话 | 主证据 |
|:--|:--|:--|:--|
| D-01 | **决策权分裂** | 「下一步看哪」被 `_a2_frame_plan`、`locate.py` 固定权重、`roi_focus` 关键词表、`plan_tools` 四处分决定，没有一处是「勘查员在决定」；`mode=deep` 是「带模型顾问的调度器」，且永远不进 ReAct。 | `recon/01:93-149`；`core.py:700-701` |
| D-02 | **三道静默硬墙** | 3 次取证 / 12 帧 / 6–12s 窗口全是硬编码且模型不可见；`scan(0,180)→scan(0,6)`；任意长度视频单轮最多看 ≈36 秒。**没有 `ascend`**，早期定位错不可恢复（文献公认的主流缺陷）。 | `agent_runtime.py:277`；`eyes_tools.py:188-190`；`locate.py:193` |
| D-03 | **记忆单位错** | 「一个整片字符串」承载不了「第 3 次」「谁先谁后」「等了多久」；无 events/entities 表、无压缩、无 falsified 假设留存、召回是词重叠而非向量。**跨时推理在数据模型层不可表达**。 | `recon/03:15-26,471-480`；`RUNTIME-MODEL.md:135-145` |
| D-04 | **离线证据基座为空** | 无分镜、ASR、镜头级字幕、实体；`index_records` 帧标题是视频文件名、`text_norm=""`。所以是「每次重新看片」，不是「查一个已经看过一遍的人的记忆」；长视频成本二次爆炸（468s → 137–248 次调用 / 32.8–60.4 万 token）。 | `AGENT-V2-BLUEPRINT.md:144-153,169-175`；`recon/04:415` |
| D-05 | **P0–P6 是传送带不是工具箱** | 唯一驱动者是 `orchestrator.run_analysis` 顺序调用；无 `--stage/--from/--to`，无阶段快照/断点；86% 墙钟在零 token 的 P3∥P4，agent 碰不到真的那个测量实现。 | `recon/04:14-28,143-152,647` |
| D-06 | **轨迹事实源分裂 → 显性化失真**（本次串联） | 同时存在 4 套运行记录：`agent_runs/agent_steps/agent_decisions`（harness）、`agent_run_records`（run_record）、`agent_run_events`、`messages.payload.agent`；`run_record.build_record` 的 `steps[]` **来自 Recipe 声明而非执行**，而 A3 confirm 提交的是整条 CLI（`plan.steps` 不产生执行）。`030` 的三视图要求「共享同一份 trace」，但 T073/T101 未实现。**结论：前端部分路径展示的是「计划」，不是「做过什么」。** | `recon/01:374`；`recon/04:498,173-175`；`030/spec.md:151-157`；`030/tasks.md:34` |
| D-07 | **视频导航与 agent 工具割裂**（本次串联） | 回放/逐帧/快进快退/倍速/键盘控制在前端播放器与受权帧 API 里**完整可用**，但 `src/` 中没有任何名为 seek/rewind/step_frame/playhead 的 agent 工具；agent 侧只有「窗口重观察」，且控制器按 FR-064 **主动去重「不重看」**。用户要的「想看几遍看几遍」在 agent 层恰好被禁止。 | `web/app/player.js`；`platform/app.py:866-904`；`012/spec.md:356` vs `032/spec.md:213` |
| D-08 | **成本治理量纲错**（本次归纳） | 预算按「模型调用次数」计，但真实成本 86% 是 **CPU 分钟**；`budget.py:43` 的 `frames_per_window` 读一个不存在的配置项（死旋钮）；缓存键含 `prompt_version`，改提示词当天线上缓存全失效（同视频 e2e 差 26 倍）。任何「拆墙」若不改量纲，agent 会为省 1 次调用花 7 分钟。 | `recon/04:443-451`；`AGENT-V2-BLUEPRINT.md:373`；`recon/01:401` |

---

## 5. 对原始需求四问的直接回答

`video-deep-analysis-request.txt` 第 1 行提出的四个问题，逐条给现状结论：

| 原问 | 回答 |
|:--|:--|
| **① 方案的可行性与有效性**（此前跑的效果很差） | **可行性**：证据链/覆盖/诚实降级这套骨架可行且是全项目最强资产；但「让 AI 看完 1h 视频」的目标在**当前架构下不可行**——单轮 36 秒画面、无离线目录、无跨轮记忆、长视频成本二次爆炸。**有效性**：**未被测量**。唯一真实事件级结果是 0/5，此后所有数字都是窗口级/自产 GT/fixture；`eval deep --allow-cost` 从未跑。效果差的根因不是模型智力（同一件事 P4 测量测到了，`mode=deep` 旗舰模型看不出），是**证据通道与决策权**。 |
| **② 借鉴 VLX-VR 的 thinking–memory–observation** | 借鉴**只落在概念层**：012 有「定位→观察→链接→评估」四步与四类记忆的 FR，但运行时是固定 3 轮有序循环、`locate.py` 固定权重、记忆是整片字符串、无「自己决定翻到哪一页/看几遍/何时收工」的可执行机制。**RL 训练进模型的能力无法靠外壳复刻**，但可以靠「离线目录 + skim 候选窗口 + ascend + 跨轮账本」在工程上逼近；这四项当前恰好全缺。 |
| **③ 推理逻辑与用户旅程（前端→后端→界面）的交互轨迹** | **部分有，但不闭环**：前端推理工作台（SSE / 四视图 / 覆盖条 / citation 回原帧 / 版本切换 / 纠错）已实现并有 16/16 E2E；后端 `agent_run_events` 追加式事件、trace v2、cost 台账齐全。但**事实源分裂（D-06）**、`run_record.steps` 来自 Recipe 声明、030 的 trace overlay 未实现、`history=None` 使 chat ReAct 每轮失忆、`ReAct` 不记录 thought。→ **用户看到的是「一条被整理过的过程」，不保证等于执行事实**。 |
| **④ agent 操作记录如何显性化** | 需先做**一个**事实源，而不是再加一套 UI。建议（见 §6.2 新增 `S-2`）：定义 `TraceEvent` 单一追加式账本，由**执行层**（而非计划层）产生；`plan.steps` 必须标注 `planned` 且与 `executed` 分栏；每次工具返回 `budget_left / coverage_delta / why`；前端四视图只是这份账本的**只读投影**，禁止前端自行拼装状态词（017 FR-029 已有这条纪律，应上升为平台原则）。 |

---

## 6. 需要补充什么（按 Spec Kit 产物形态）

### 6.1 第一步：修订宪法（**先于任何新 spec**）

按 `constitution.md:176-178` 的 Governance 走：写明动机与影响面、更新 Version/Last Amended、附迁移计划。

| 动作 | 建议条款 | 动机 |
|:--|:--|:--|
| **新增 X · 决策权归属** | 「下一步观察哪个时间窗/用哪个工具/是否回看/是否收工」由模型在白名单内决定；调度器不得含「某类问题走某条路」的分支（把 `CLAUDE-CODE-FOR-VIDEO.md:9-30` 的判据升格为宪法）；档位只影响预算与工具子集 | 给 v2 架构合法地位，根治 D-01 |
| **新增 XI · 记忆与证据不朽** | 记忆单位 = 时间线/事件/实体/实例台账，不得是整片摘要；证据只增、结论可弃；跨轮状态必须接续；压缩必须留声明 | 根治 D-03，统一 012/032/033 冲突 |
| **新增 XII · 轨迹单一事实源** | 运行轨迹只有一个追加式事实源，由执行层产生；UI 是只读投影；planned 与 executed 必须可分；不得暴露原始 CoT | 回答原始需求 ③④，根治 D-06 |
| **新增 XIII · 契约与术语单一注册表** | 所有状态枚举/原语名/覆盖分区/指纹项/能力描述符在一个版本化注册表定义，spec 只引用不允许重定义 | 根治 A-01 / S-01 |
| **修订 VII** | P0–P6 降级为「平台提供的可执行能力」；允许 `stage_runner` 门面（不改 `run()` 签名）作为合规路径；领域差异仍只进 pack | `recon/04:549-556` 的合规路径 2 |
| **修订 VI** | 把「回归对比表」从文档要求改为 CI 可判定门禁：指定唯一脚本、产物路径、失败即拒合并；明确「无凭证时的合法降级写法」 | 让死条款可执行 |
| **补 Governance** | 建立 `specs/_registry/`（编号登记表 + 术语表 + 技术债登记处）；规定 `docs/` 下的架构蓝图若含 `NNN` 编号引用，必须同步登记，否则视为无效引用 | 根治 S-01/S-03/C-05 |

### 6.2 第二步：新增平台级 spec（建议编号 040 起，**避开已被三重占用的 034–039**）

| 建议编号 | 名称 | 目标（一句话） | 关键 FR 要点 | 可判定 SC 要点 | 依赖 |
|:--|:--|:--|:--|:--|:--|
| **S-1 / 040** | `platform-glossary-contract` | 一份版本化注册表收敛所有枚举、原语、覆盖分区、指纹、能力描述符 | 唯一定义处；spec 引用不得重定义；变更需迁移表与兼容期 | 全仓 grep 无第二套词表；CI 冲突检测 0 命中 | 无（应最先做） |
| **S-2 / 041** | `run-trace-single-source` | 单一追加式 `TraceEvent` 账本 + 用户旅程四视图 | 执行层产事件；planned/executed 分栏；每次工具带 `why/budget_left/coverage_delta`；断线补发；取消不失账 | 100% 回答可由 trace 复现；planned≠executed 案例可检出；`SC-012/026/034` 转为可判定 | S-1 |
| **S-3 / 042** | `eval-baseline-gate` | 把宪法 VI 变成可执行 CI 门；冻结 `gt_v4` | 一键 baseline vs candidate 对比表；重跑 2026-10-20 五段；`citation_rate` 改真解析；五指标（帧效率/工具步数/证据正确率/抗干扰/自纠正）；成本口径统一（含 agent 侧调用） | 对比表必定产出；0/5 与改后同表；`dr_v1` 去 draft；CI 无表即拒合并 | S-2 |
| **S-4 / 043** | `stage-toolface` | `pipeline/stages.py` 门面 + 时间范围 + 阶段快照 | `run_stage(name, scope, params)` 不改 `run()` 签名；`scope_s` 透传；每阶段落 `stage/<name>.json`；`detect/measure` 接真引擎 | 「只跑 P3 看 12–18s」CLI/API/工具三通道可用；agent 测量与 P4 数值差为 0 | 宪法 VII 修订 |
| **S-5 / 044** | `offline-evidence-catalog` | 分镜 / ASR / 镜头字幕 / OCR / 实体 → 可查询 `catalog` | 入库幂等队列、三档 scan、断点续建、`parent_id` 分层；失败如实降级 | 1h 建库 ≤15min；目录接口 ≤300ms；字幕人工可读率 ≥90%；同车跨镜头 `entity_id` 关联抽检 | S-4、S-1 |
| **S-6 / 045** | `navigation-primitives` | 把「粗看/细看/逐帧/回放/快进快退/回看几遍」变成 agent 一等原语 | `scan` 豁免窗口钳；`focus` 按 fps×时长而非固定帧数；`seek/step/rewind/rate` 工具化并计入覆盖；`ascend` 细→粗；`purpose=verify` 的重复观察例外（**裁定 012 FR-064 vs 032 FR-013**） | 20 分钟视频单轮覆盖 ≥80% 时长；`scan(0,duration)` 真覆盖；重复观察合法/非法可判定 | S-1、S-4 |
| **S-7 / 046** | `capability-registry-truth` | 能力目录 = 可执行集合 | 补齐或删除 5 个无 handler 节点；Recipe `use` 与 handler 一一对应；`list_my_capabilities` 只报可执行能力 | 声明数 == handler 数；`handler_unavailable` 生产命中数为 0 | S-1、S-4 |

> **关于 032/033 的处理**：不要推倒。建议把 `032` 明确定义为「勘查员内核（InvestigationState + 五转移）」、`033` 为「能力系统（DI + 跨时五对象）」，**先补 032 的修订记录**（原语 12→13、claim 三元组落点）再解冻 033；`033` 补齐 `plan.md/tasks.md/validation.md`；把蓝图里的「离线基座/身份层/原语矩阵/记忆引擎/评测 v4」重新映射到上表 S-3/S-4/S-5/S-6/S-7，**并作废 `docs/` 里的旧编号引用**。

### 6.3 第三步：修订现有 spec（清单）

| spec | 必须动作 |
|:--|:--|
| **012** | ① FR-099–107 / SC-051–059 同步进 `plan.md`/`tasks.md`（补 T207+）/`validation.md`/两份 checklist；② 按 spec §修订优先级重排 T190–T206 顺序（先关 SC-021–027 → 冻结 R0 → 再改造）；③ 修 `T102` 状态、`validation.md` §2 vs §6 状态表；④ **补「视频导航/多目标记忆/自主重看」的 FR 与 SC**（或与 S-6 明确划界并 normative 引用）；⑤ 裁定 FR-064 与 032 FR-013 的冲突 |
| **015** | 补 `plan.md`/`tasks.md`（016 与 030 都把它当前置），否则标记「未立项」并解除两个依赖 |
| **017** | 018/019/020 立项或把「前置」改写为「本 spec 自带最小口径，不依赖外部编号」 |
| **018/019/020、034–039** | 在 `specs/_registry/` 登记为「预留/撤销」；清理 `032/quickstart.md` 与 `033/spec.md` 对空号的引用 |
| **023** | 补 `plan.md` 或修正 `specs/README.md:50` |
| **029/030** | 明确 `playbook_ref`/`agent_policy_ref` 的归属与先后：要么 029 v3 先落字段，要么 030 改为自带 store，不许两边都写「对方会做」 |
| **031/032/033** | 三态词表、四/六分区、12/13 原语、指纹项数统一到 S-1 注册表；033 补 plan/tasks/validation |
| **021–028** | 统一补齐 `checklists/` 或由 `specs/README.md` 正式声明「轻量 spec 模板」（列出必备/可选产物），使验收口径可比 |
| **specs/README.md** | 补登 031–033；`:125` 的 I-VIII 改 I-IX；修正 023 plan 状态；把 021–030 从「设计积压」表后移回规格清单 |

### 6.4 第四步：立即可执行（**不改架构、不依赖新 spec**，1–2 周内可全部完成）

| # | 动作 | 触达 | 解锁 |
|:--|:--|:--|:--|
| 1 | 重跑 2026-10-20 那 5 段真实网关，出 `metrics.json` 与 0/5 同表对照 | `eval/bench.py`、`specs/002.../validation-2026-10-20.md` | 让所有后续「提升」有唯一锚点 |
| 2 | `citation_rate` 改真解析（`store.validate_citations` + `t ∈ [t0,t1]`） | `eval/deep_reasoning.py:114-118` | 评测从同义反复变真检查 |
| 3 | 成本台账补齐 agent 侧全部模型调用 + 统一 `prompt_version` | `llm_calls.jsonl` 写入点、`adapters.py:117`、`core.py:347,399`、`agent_runtime.py:340,607`、`adjudicate.py:162` | 宪法 VI / 012 FR-068 口径成立 |
| 4 | 拆三道静默墙：`>=3` → Governor、`scan` 豁免 clamp、`max_frames` 参数化、`agent_api.py:610` 传 history、`ToolSpec.boundary` 上线 | `agent_runtime.py:277,43`、`eyes_tools.py:188-190`、`eyes.py:84`、`agent_api.py:610` | 约 300 行，立刻提升对话质量（蓝图 §6.9 已列 6 个 PR） |
| 5 | 写一个 `scripts/check_sdd_consistency.py`：校验 FR/SC 编号在 spec/plan/tasks/validation/checklist 五处一致、tasks 勾选 vs validation SC 状态、目录产物完整性、悬空编号引用、术语注册表冲突 | CI | **把 `/speckit-analyze` 从人工变成机器可判定**（本报告 §3 的 T-01/A-01/S-01 全部可被它拦下） |
| 6 | 冻结 `specs/_registry/`：编号登记表 + 术语表 + 技术债表 | 宪法 Governance | 阻止新的编号三重冲突 |
| 7 | 修 `validation.md` 状态表、`T102`、022 `T007` 三处口径 | 文档 | 恢复 validation 作为事实源的可信度 |

---

## 7. 优先级与验收门

| 优先级 | 内容 | 完成判据 |
|:--|:--|:--|
| **P0（先做，阻塞其它）** | 宪法修订（§6.1）+ 编号/术语注册表（§6.4 #6）+ SDD 一致性脚本（§6.4 #5） | `check_sdd_consistency.py` 在 CI 通过；宪法 Version ≥1.3.0 且附迁移计划 |
| **P1** | 真实评测锚点（#1/#2/#3）+ 拆墙包（#4）+ 012/032/033 修订 | 5 段重跑有对照表；`scan(0,duration)` 真覆盖全片；20 分钟视频单轮覆盖 ≥80% |
| **P2** | S-2 轨迹单一事实源 + S-4 阶段门面 + S-6 导航原语 | 前端四视图 100% 由执行层账本投影；agent 测量与 P4 数值零矛盾 |
| **P3** | S-5 离线基座 + S-7 能力目录 + S-3 `gt_v4`/五指标/消融 | 1h 视频建库 ≤15min；「20 分钟视频」最终验收题通过 |

**最终验收（建议全项目只认这一条，替代 59 条 SC 的口头达标）**：

> 给一段 20 分钟、无人提示过的视频，只问一句「有没有发生什么值得看的事」，系统须在 5 分钟内给出：
> **① ≤3 条带时间戳的证据链；② 一份「我没看的地方」清单；③ 一次可追溯的自我纠正（含回看动作）；④ 一份可由 trace 逐条复现的 agent 操作记录**。
> 且第二次追问同一视频时，**不重新粗看全片**，成本显著下降（有消融对照表）。
>
> 这一条同时覆盖原始需求的四个问题，也是「视频解析的 Claude Code」的最小可证伪定义。

---

## 8. 诚实口径：必须停止宣称的话

| 停止说 | 换成 |
|:--|:--|
| 「已实现统一 ReAct 循环」 | 「A2 场景下有一个有界的 ReAct 取证环；`mode=deep` 走另一条控制器」 |
| 「支持长视频深度推理」 | 「可运行 ≤15min 定向取证；1h 全片精确推理未实现、未验证」 |
| 「有记忆功能 / 能记录多个目标」 | 「有同视频跨会话的摘要与负记忆；无实体/时间线/实例台账，跨视频记忆不存在」 |
| 「回放/快进快退/逐帧查看」 | 「前端播放器支持；尚未成为 agent 可自主调用的原语」 |
| 「agent 操作记录已显性化」 | 「前端工作台已实现；事实源未统一，部分 steps 来自计划声明」 |
| 「SC 达标 / 评测通过」 | 「工程骨架与 fixture 通过；真实有效性与生产发布门均未验证」 |
| 「23/23 命中」「引用可解析率 100%」 | 「23 例窗口级命中（gold 来自平台自身报告）」「引用可访问率（`accessible` 硬编码）」 |

---

## 附录 · 证据索引（一手文件）

| 主题 | 路径 |
|:--|:--|
| 宪法 / Spec Kit 模板 / 工作流 | `.specify/memory/constitution.md`、`.specify/workflows/speckit/workflow.yml`、`.specify/templates/{spec,plan,tasks}-template.md` |
| 规格总览与路线图 | `specs/README.md` |
| 原始需求 | `video-deep-analysis-request.txt` |
| 愿景与蓝图 | `docs/upgrade-v2/CLAUDE-CODE-FOR-VIDEO.md`、`AGENT-V2-BLUEPRINT.md`、`RUNTIME-MODEL.md` |
| 仓库自评（4 份 recon） | `docs/upgrade-v2/recon/01-agent-loop.md`、`03-memory-eval.md`、`04-pipeline-coupling.md`（另有 `02-persona-prompts.md`） |
| 012 全套 | `specs/012-video-deep-reasoning/{spec,plan,tasks,validation,research,data-model,baseline,performance,regression-gt_v2,release-drill,quickstart}.md`、`checklists/`、`contracts/` |
| 评测集 | `eval/dr_v1.yaml`、`eval/seed/{gt_v2,gt_v3}.yaml`、`specs/025-unified-entry-eval/{gt.json,gt_20.json}` |
| 关键代码 | `src/panoptes/agent/{reasoning/,routing.py,planning.py,eyes.py,eyes_tools.py,agent_runtime.py,loop/}`、`src/panoptes/evidence/memory.py`、`src/panoptes/platform/{agent_api.py,app.py,migrations.py}`、`web/app/{player.js,reasoning-workbench.js}` |

---

> **本报告未做的事**：未跑任何测试、未跑真实网关评测、未修改任何代码或现有 spec。
> 报告中「已实现」均指代码存在并可调用，不代表真实准确率；所有单样本数字沿用原文档的 `[D]/[A]` 标注口径。
