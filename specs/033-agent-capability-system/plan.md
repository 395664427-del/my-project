# Implementation Plan: 通用勘查体（八域贯通 · 跨时推理 · 调度器冻结）

**Branch**: `033-agent-capability-system` | **Date**: 2026-11-15（v3 收口） | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/033-agent-capability-system/spec.md`；执行计划见 `docs/upgrade-v2/NEXT-PLAN-2026-11-10.md`；进度见 `docs/upgrade-v2/PROGRESS-2026-11-10.md`。

## Summary

把 032 的「一个有身份的勘查员」推进成「**同一双手、同一本账、加能力不改分发**」的通用勘查体：

- **一个内核**：`agent/loop` 的单一状态 + 五转移继续作为唯一 Investigation Kernel；本规格只增加工具、策略参数、知识，不增加 `core.handle_turn` 或 planner 的问题类型分支（原则 X）。
- **六个分区**：覆盖从四分扩到六分（`inspected/measured/sampled/indexed/failed/unknown`），`no_anomaly` 与"sufficient"改用 `is_negative_ready`（已落地，见 032 修订 2026-11-10）。
- **五个对象**：TargetTemplate、EntityTimeline、Holding/Handover、InstanceLedger、Claim 版本；跨时问题从时间线与台账回答，而不是重新看片。
- **唯一口径**：测量四套实现收敛为一个主子，其余标 `cross_check`；OCR/ASR 以可插拔端口接入，缺失即声明。
- **唯一真值**：能力目录是能力事实的唯一来源；轨迹、覆盖、成本只在一本账上。
- **一个循环（v3，2026-11-11 用户决定）**：没有 A0–A4；计划 = **工具计划**（`tools[]` + 预算 + 确认 + 理由），执行器按工具调度；分 L1–L4 迁移（先等价、再删除），结构指纹进回归门禁。

**不新建系统**：复用平台上传/存储/鉴权/任务、`perception/` 检测跟踪几何、`retrieval/` 索引、`film/` 镜头场景角色、`evidence/` 记忆与报告、`agent/loop` 状态/契约/快照。外部包仍只提供声明，不提供 Python 实现。

## Technical Context

**Language/Version**: Python >= 3.11（本机 3.13 / 3.14）

**Primary Dependencies**: 不新增核心依赖。复用 `pydantic>=2.6`、`jsonschema`、`opencv-python`、`faster-whisper`（可选，ASR 端口）、`onnxruntime`（可选，检测/姿态）。时间/空间使用本仓 `panoptes.units` / `timebase` / `intervals` / `geo`，不引入 pint/geopandas 作为运行时硬依赖。

**Storage**: SQLite + 迁移体系。已用 V22（investigations/findings/entities 等）、V24（film 六表）、**V25（timebases / spatial_assertions）**、**V26（investigation_jobs 作业化列）**、**V27（investigations.conversation_id + 会话接续索引）**、**V28（memory_withdrawals，T105）**；v3 新增 **V29（evidence_units）**，可逆（只增表，不破坏既有查询）。本规格新增：目标模板/时间线/持有/交接/实例台账（优先落 JSON 状态 + 必要索引列；需要跨 run 查询时再升表）；`memory_summaries`/`negative_findings` 沿用。

**Testing**: pytest（unit / contract / integration / property）。新增：①六分区平账属性测试（已落地）；②时基/区间属性测试（已落地）；③证伪集（假观察/假记忆/无效测量/错误窗口/迟到响应）；④GT 回归（交接/重复计数/时长/电影/音频）；⑤分发指纹零增长测试。

**Target Platform**: Linux 服务器 + 边缘盒子（离线可运行；无模型时降级为目录/检索/测量）。

**Project Type**: 单仓库 Python 库 + CLI + Web 服务（零构建前端）。

**Performance Goals**: 30 分钟视频 BUILD ≤15 分钟（2fps 全画幅，切片只用于候选窗）；目录查询 "X 在哪" <10s（零 VLM）；单次勘查墙钟相对改造前增幅 ≤30%（SC-016 provisional）；查询/复核不引入 O(时长) 重看。

**Constraints**: 分发模块零改动（SC-001）；否定性结论必须有 `is_negative_ready`；测量只有一个口径所有者；能力缺失必须给结构化缺口与替代路径；成本按调用逐笔入账（run.used = Σ CostEntry）；同素材追问必须继承账本并按指纹失效。

**Scale/Scope**: 单人单会话 1–4 路视频；单视频 ≤2 小时；电影 BUILD 可离线跑；多视频父子 Run 为 P5；在线 RTSP 属 017，不在本规格。

## Constitution Check

*GATE: 按 **v1.4.0**（I–XII）逐条核对；P1 开工前复核一次。*

| 原则 | 判定 | 依据 |
|---|---|---|
| **I 证据链优先** | ✅ PASS | `answer` 闸门要求每条 claim 有证据指针；报告层 validity 门禁（P0-4）已拒绝"测量无效写成未接触"；claim 版本化 |
| **II 免费信号先行** | ✅ PASS | `catalog`/`skim`/`motion_map` 为零 token；BUILD 的 L0 覆盖 100% 时长；首轮 `free_signal_passed` 仍是运行前提 |
| **III 分层模型** | ✅ PASS | `measure` 只返回数值+方法+有效性；OCR/ASR 是独立端口；语义只在 VLM/角色层；四套几何收敛为一个主子 |
| **IV 双语完备** | ✅ PASS | 新增状态/缺口/能力原因全部走 i18n 双语键；契约枚举中英同批 |
| **V 诚实降级** | ✅ PASS | 六分区 + `sampled` 密度 + `failed_history`；失败写 failed 不写"未发现"；缺能力返回结构化缺口 |
| **VI 对照组与回归** | ⚠️ 条件通过 | 本规格不承诺准确率；**落地约束**：GT 最小集（交接 4 / 重复 4 / 时长 4 / 电影 2 / 音频 2）与证伪集先行；改动附三次方差；无 GT 只写"机制验证" |
| **VII 场景包边界** | ✅ PASS | v1.4.0（沿用 v1.3.0 的 VII）允许阶段门面；包只降级为知识；`run_pipeline`/`run_stage` 作为工具而非路径 |
| **VIII 凭证纪律** | ✅ PASS | 状态/轨迹不落提示词原文与密钥；ASR 权重与媒体不入库 |
| **IX 不以档位拒绝** | ✅ PASS | 档位只投影预算/工具子集/严格度；缺能力返回 `capability_gap` 与替代路径 |
| **X 决策权归属** | ✅ PASS（v1.4.0） | 唯一执行循环、计划 = 工具计划；`loop.dispatch` 已纳入指纹；L1–L4 只减不增；新增能力必须"循环与计划生成零改动" |
| **XI 记忆与时间线** | ⚠️ 条件通过 | 五对象尚未落地。**落地约束**：P2 先落时间线/台账再谈追问；摘要只进提示词，不作证据 |
| **XII 轨迹单一事实源** | ⚠️ 条件通过 | 成本账本 P0-6 未完成；**落地约束**：统一 invocation wrapper 先于任何多角色调用上线；planned/executed 可区分 |

**门禁结论**：无阻塞项。四个条件项（VI/X/XI/XII）都有可执行落点与顺序约束，不依赖提示词自觉。

## Post-Design Constitution Re-check

P1 产出（能力目录 + 分发基线 + 六分区契约 + 时基/空间）后复核：

| 原则 | 复核结论 |
|---|---|
| VI | 证伪集与 GT 清单进 `validation.md`；未跑项写"未测" |
| X | `dispatch-baseline.json` 登记符号指纹；CI 零增长测试 |
| XI | 时间线/台账 schema 进契约；摘要字段加 `not_evidence` 标记 |
| XII | `CostEntry` 覆盖 make_plan/next_action/revise/vision/verifier/synthesis/merge/tool |

## Increment 2026-11-10 · T-20261110-03（A4 真实子执行器）

**为什么现在做**：T-20261110-02 已让单视频默认进入同一条 Video Agent Loop；033 的 T073/T085
仍把 A4 标为 `for_each_skeleton`——外层 for-each/三态合并已接线，但默认 child 执行器只读既有
产物。FR-076a 补口要求多视频自然语言入口默认对每个视频跑同一循环，否则 T-multi 只能得到
“A4 计划待确认”，不是联合勘查。

**实现边界**：

- `investigation.investigate` 增加 `executor_name` 与真实 `run_child` 注入；生产路径传
  `executor_name=video_agent_loop`，每个 child 调用与单视频相同的 `observe_agent`/ReAct 运行时，
  返回独立覆盖图、工具轨迹、未看区间、成本与未知态 claim（不确认身份）。
- `core.handle_turn` 的多视频默认分支改为 A4 for-each 直接执行（不再只生成待确认计划）；
  显式报告/A3 与 `agent_loop_enabled=false` 的部署保持原路径。
- `investigation` 仍负责 `multisource.merge_sources`、统一时间线与 dossier；A4 不新增第二套引擎。
- 媒体内容哈希相同（同一素材多份副本）时，候选关联 MUST 标注“非独立佐证”，不得把相似度
  当成跨机位一致性。

**Constitution Check（本增量）**：

| 原则 | 判定 | 依据 |
|---|---|---|
| I 证据链 | ✅ | child claim 只给“未知/未确认”，候选关联带视频+时间点；不把检索相似写成身份 |
| II 免费信号 | ✅ | child 仍先 motion_map/scan；检索失败如实降级，不声称“没有关联” |
| III 分层 | ✅ | A4 只编排观察与合并，不给测量值；身份/责任不在本增量 |
| IV 双语 | ✅ | 新增理由码、迁移标注、失败原因、候选标签均中英同批 |
| V 诚实降级 | ✅ | 失败 child 点名；真实执行器未接时保留 `bypass_pending_migration`；重复媒体单独声明 |
| VI 回归 | ✅ | T-road/T-rail/T-film 真实轨迹回归；不宣称准确率 |
| VII 场景包 | ✅ | 不新增管线/场景包；多视频只是循环外层 |
| VIII 凭证 | ✅ | 轨迹脚本只读验收密钥副本，不打印密钥 |
| IX 不以档位拒绝 | ✅ | 自然语言多视频默认执行，不停在计划；显式 A3 报告仍按确认执行 |
| X 决策权 | ⚠️ 条件通过 | 本增量新增的是**循环外层组合**，不按题型新增引擎分支；分发指纹需保持零增长 |
| XI 记忆/时间线 | ✅ | 每个 child 独立覆盖图；统一时间线来自实际观察窗口；未看按视频列出 |
| XII 轨迹单一事实源 | ✅ | child 工具轨迹、合并三态、成本进 answer/dossier；planned 与 executed 分开 |

**验收落点**：T114（代码/单测/契约）、T115（真实网关 T-multi + 三回归 + 完整 pytest 日志）。
未跑完 T115 前不得把 tasks.md 勾选当作 A4 已验收。

## Increment 2026-11-11 · v3（一个循环，无档位）

**为什么现在做**：用户 2026-11-11 明确目标——「视频领域的 Claude Code，足够通用；未来没有 A0–A4，
整体都是一个 agent loop；任务、工具、抽帧、快进、回看、放大、抠图、AR HUD、是否调小模型都由 agent
自行判断、动态调整」。规格 v2 仍冻结"唯一分发入口"，与目标冲突；`dispatch()` 仍是意图→档位表，
执行仍按 `level` 分支。

**实现边界**（详见 `revisions/2026-11-11-v3-one-loop.md` 与 `design.md §24`）：

- `RunPlan` → `ToolPlan`：tools / budget / confirmation / reasons；dispatch 只做投影，不读意图与关键词。
- 确认按工具调用的成本与风险判定；`requires_confirmation` 不得由 level 推导。
- 场景包降级为知识：不适配不拒绝，只声明"本次没有该领域判据"，走通用观察/测量。
- 新增问题级证据单元 `EvidenceUnit`（问题/窗口/父段/方法/有效性/状态/幂等）与计数工具
  `count_instances`（逐实例时间戳 + 证据帧；无判据只给候选）。
- 生产类工具化：`run_pipeline` / `run_stage` / `build_index` / `render_hud` / `crop` / `skim_fast`。

**Constitution Check（本增量）**：

| 原则 | 判定 | 依据 |
|---|---|---|
| I 证据链 | ✅ | 计数必须落到实例清单与测量判据；无判据只给候选 |
| II 免费信号 | ✅ | 工具卡声明零 token 与本地计算量；快放/索引先于模型 |
| III 分层 | ✅ | 计数走测量层（球检测+几何）；语义层只解释 |
| IV 双语 | ✅ | 工具卡四要素、确认文案、缺口原因同批双语 |
| V 诚实降级 | ✅ | 包缺席只声明判据缺失；工具失败落 failed；不写"未发现" |
| VI 回归 | ⚠️ 条件通过 | 无 GT 前只做机制验证；网球例只作形态对照，不作准确率 |
| VII 场景包 | ✅ | 包降级为知识；阶段门面（宪法 VII）成为生产类工具的依据 |
| VIII 凭证 | ✅ | 工具卡与轨迹不落密钥/提示词原文 |
| IX 不以档位拒绝 | ✅ | 没有档位；缺能力/缺判据给具体缺口，不拒绝 |
| X 决策权归属 | ✅（v3） | 循环决定工具；计划生成不读意图→路径表；档位不再是流程开关 |
| XI 记忆/时间线 | ✅ | `EvidenceUnit` 进账本，可失效、可复用；摘要不作证据 |
| XII 轨迹单一事实源 | ✅ | 计划（tools）与执行（tool calls）分离落账；`executed` 按真实引擎 |

**验收落点**：L1–L4（T143–T146）、证据单元与计数（T151/T152）、通用场景验收（T154）、
parity 新口径（T147）。未跑完前不得宣称"已无档位"。

## Project Structure

### Documentation (this feature)

```text
specs/033-agent-capability-system/
├── spec.md                 # 已存在
├── design.md               # 已存在（四层/九步/协议/能力矩阵/交付顺序）
├── plan.md                 # 本文件
├── tasks.md                # 由本计划生成
├── contracts/
│   ├── dispatch-baseline.json      # P1 登记（v3 起含 loop.dispatch）
│   ├── capability-catalog.json     # 能力目录投影（op/层/成本/覆盖/失效/状态）
│   ├── knowledge-unit.json         # 知识单元（T101）
│   ├── tool-card.json              # v3 工具卡（T149）
│   ├── evidence-unit.json          # v3 问题级证据单元（T151）
│   └── timeline-ledger.json        # 五对象契约（P2）
├── checklists/
└── validation.md           # 每阶段追加实测与未测项
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/loop/
│   ├── coverage.py         # 已完成：六分区 + 否定闸门
│   ├── normalize.py        # 已完成：schema→端口形态
│   ├── timeline.py         # P2：实体时间线六态状态机
│   ├── ledger.py           # P2：持有/交接/实例台账
│   ├── catalogue.py        # P1：能力目录投影（单一真相）
│   ├── deliverables.py     # v3：交付物计划与门禁（截图/报告/标注/HUD/片段）
│   ├── counting.py         # v3：计数实例清单（T152）
│   ├── evidence_units.py   # v3：问题级证据单元（T151，V29）
│   ├── question_facts.py   # v3：NLU 问题事实（词表唯一位置）
│   ├── legacy_compare.py   # v3：旧记录对比（offline only）
│   └── cost.py             # P0-6：CostEntry + invocation wrapper
├── agent/tools/
│   ├── measure.py track.py read_text.py speech.py   # P1 接线
│   └── trace.py            # P2 复合原语
├── catalog/                # P1 BUILD（复用 film/perception/retrieval）
│   ├── stages.py store.py query.py quality.py
├── memory/                 # P3：events/entities/compress/promote/recall
├── geo/video.py            # P4：相机位姿/单应/遥测摄取（G0–G3）
├── units.py timebase.py intervals.py   # 已完成：F0
├── agent/skills.py         # v3：场景 skill 加载/校验/按需注入（T157）
└── ../skills/              # 仓库根：skills/<name>/{manifest,SKILL.md,report_template}
└── platform/
    ├── migrations.py       # V25–V28 已用；V29 evidence_units（T151）
    └── investigations_api.py  # P0-7 作业化
```

## Phases

| 阶段 | 周 | 目标 | 出口 |
|---|---|---|---|
| **Phase 0**（已完成） | W1–W3 | 基线冻结、宪法 **v1.4.0**（v1.3.0 已由 2026-11-11 修订升级）、P0-1/2/3/4/8、F0 时基/区间/V25 | G1（除 P0-6/P0-7 外） |
| **P1 看齐与接线** | W4–W7 | 目录 BUILD v1（分镜/2fps 检测跟踪/外观向量/嵌入/OCR/ASR/质量报告）；`measure/track/read_text` 接线；能力目录 + 分发基线；否定闸门进 CI | G2 |
| **P2 追** | W8–W11 | TargetTemplate/EntityTimeline/Holding/Handover/InstanceLedger；`trace` 复合原语；计数与时长从台账查询 | G3 |
| **P3 记** | W12 | L2 接续 + 七项指纹失效；时间线/台账继承 | 追问重复取证 ≤20% |
| **P4 想** | W13 | Verifier 接线（隔离上下文、≤2 轮）、改判版本、错误定位恢复 | G4 |
| **P5 并行** | W14–W15 | 多视频 parent/children + 三态 merge + 跨源时钟偏移/拓扑 | G5 |
| **P6 参照** | W16 | 参照基线口径 + 差异提示（不写"异常"） | 基线不足时明确不可比 |
| **P7 学** | W17 | 三队列（负记忆/冲突样本/判据建议）+ 人审 + 停用回滚 | 未审批不生效 |
| **P8 去档位（v3）** | W17 | **L1–L4**：工具计划等价 → A0/A1/A2 变工具 → 删 level/意图表/词表 → routing@2；产物零差异（FR-109 v3 口径） | 循环与计划生成只减不增；前端不再显示档位 |
| **P9 消融** | 持续 | 开/关对照曲线；知识回流 | 无曲线不宣称收益 |
| **Phase 10–12（v3 补口）** | 2026-11-11 | 证据/复核/撤回补口（T116–T127）、`/speckit-analyze` 对账（T128–T148）、通用能力（T149–T157） | 见 `tasks.md` Phase 10–12 |

## Complexity Tracking

| 决策 | 为什么需要 | 更简方案被否决的理由 |
|---|---|---|
| 六分区而非四分区 | "抽样/已测量"必须与"已细看"分开，否则否定结论不可信 | 四分区无法区分 indexed-only 与 sampled；已导致 90 秒事故 |
| 时间线/台账而非摘要 | "第几次/多久/谁先谁后"无法从摘要回答 | 摘要是有损压缩，且无法核对；命中即幻觉 |
| Verifier 独立上下文 | 同上下文重问只是自我确认 | 同一模型同一提示再问一遍不构成复核（033 §9 反模式） |
| 分发冻结基线 | "不要写死"是口号，拦不住人 | 只靠评审无法在半年后保持零增长 |
| 阶段门面 | 固定管线仍有价值，但不能决定何时运行 | 直接删除 P0–P6 会丢失已验证的测量/报告资产 |

## Risks

| 风险 | 缓解 |
|---|---|
| BUILD 把机器压满（2fps + 切片） | 全帧 2fps，切片只用于候选窗；stage 幂等可断点；质量门失败即停 |
| 四套测量收敛引发回归 | 主子 `gap_scan` + 其余 `cross_check`；同一素材对比表；不删除旧实现 |
| 时间线/台账膨胀 | 按实体/实例索引；状态投影只带摘要；压缩必须声明 |
| 追问继承串味 | 七项指纹逐项校验；失效追加记录，不静默删 |
| 多视频冲突被投票消解 | 三态 merge，冲突并列；父取消传播；子失败进父覆盖 |
| 无 GT 时夸大 | 发布文案禁用"更快/更准"；无 GT 只写"机制验证" |

## Dependencies

- **前置（逐项对账，不整体继承完成）**：032 内核与契约按 [043 迁移矩阵](../043-unified-investigation-session/migration-map.md) 分为 reuse/migrate-revalidate/retire；V25 时基/空间表；宪法 **v1.4.0**；六分区覆盖与否定闸门；90 秒证据回归。032 T080/T085/T087 已由 043 显式承接且尚未关闭，不得再写“032 前置已全部完成”。
- **并行**：040 film BUILD 收编为 CAT stages；017 在线在 G5 之后。
- **阻塞 P1**：ASR 范围拍板（D2）与 `faster-whisper` 可选依赖；能力目录单一真相源。
- **阻塞 P2**：`measure` 口径所有者收敛完成；OCR/ASR 端口至少一个可用（否则如实 unavailable）。

## Validation Gates

| Gate | 检查 |
|---|---|
| **G1** | `tests/regression/test_90s_invalid_gate.py` 绿；契约矩阵全绿；六分区属性测试；CostEntry 对账；作业可取消恢复 |
| **G2** | 30 分钟视频"X 在哪"<10s 零 VLM；任意 1 秒有覆盖等级；BUILD ≤15 分钟；质量门生效 |
| **G3** | 包场景端到端（候选+交接+≥2 因果+截图+未看声明）；计数清单；时长上下界 |
| **G4** | 注入假 claim 100% 打回；20 例错误定位 ≥18 恢复；无支撑否定=0 |
| **G5** | 三态合并正确；一路失败不被别的成功抵消；电影问答带场景/对白/画面证据 |
