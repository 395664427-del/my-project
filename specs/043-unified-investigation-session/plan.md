# Implementation Plan: 统一调查会话（可信单循环视频深度推理）

**Branch**: `043-unified-investigation-session` | **Date**: 2026-11-16 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/043-unified-investigation-session/spec.md`；技术决策见 [research.md](./research.md)；代码差距依据 [2026-11-16 系统审计](../../docs/upgrade-v2/VIDEO-DEEP-REASONING-SYSTEM-AUDIT-2026-11-16.md)。

> **状态**：本计划是设计与任务分解，不代表任何实现或真实验收已完成。实施时不得用本文件的目标态措辞更新 AGENTS.md 的“当前真实状态”，直到对应 Gate 有证据。

## Summary

把当前“确定性 Turn 路由器 + 多执行器 + 多状态/账本”收敛为一个可恢复的 **InvestigationSession**：

- **决策唯一**：现有 openjiuwen ReAct 是唯一生产模型执行核，模型根据 QuestionGraph、HypothesisSet、证据缺口和统一工具目录决定下一步。
- **状态唯一**：WorkingSet 统一 TaskContract、QuestionGraph、EntityGraph、HypothesisSet、EvidenceGraph 引用、CoverageCube、BudgetLedger 和 DeliveryState；旧 InvestigationState 仅作迁移投影。
- **事实唯一**：041 TraceEvent 是追加式执行事实源，WorkingSet 是可恢复快照；planned/rejected/executed/revised/finished 全程分离。
- **能力复用**：现有媒体、检测、跟踪、测量、OCR、检索、P0–P6、统计、监测、superpod、电影和报告能力以工具/复合技能收编，不另建行业 Agent。
- **正确性优先**：先修 B0 评测器、停止、覆盖、对象级工具、证据复用和记忆审批，再扩长视频、多来源、音频和领域生态。
- **时间语义可信**：以真实源帧 PTS/解码映射建立时间证据，按前态—过程—后态精修候选边界；动作生命周期、结果观察和结果达成分别判定，不以工具窗口或静态后态代替过程。
- **简单方法可获胜**：新增完整范围固定密帧一次性/固定分批基线；统一 Agent 只有在独立质量、边界、校准或成本上真正获益时才使用多轮调查。

## Technical Context

**Language/Version**: Python 3.11+；前端维持零构建 HTML/JavaScript。

**Primary Dependencies**: 现有 openjiuwen ReActAgent、FastAPI、Pydantic v2、JSON Schema、ffmpeg/ffprobe、OpenCV、SQLite/PostgreSQL、对象存储、现有检测/跟踪/几何/检索/报告组件。faster-whisper、开放词汇检测/分割、姿态、ReID、说话人分离均为可选 Capability Provider，未真实配置时不得声明可用。不新增核心 Web 框架或第二 Agent 框架。

**Storage**: 复用现有迁移、investigations/entities/findings/evidence_units、media catalog、memory 与对象存储。V30 只增加 043 的 session/state revision、证据关系、覆盖事实和交付状态等必要增量，具体表与字段见 [data-model.md](./data-model.md)。041 Trace 独立归口，042 不建产品表。所有内容查询带 `tenant_id + user_id`，配置带 `tenant_id`。

**Testing**: pytest unit / contract / integration / property / falsification / regression；B0 mutation tests；独立人工 GT 与七类简单/消融基线；真实源帧 PTS/VFR/seek、动作/结果、分段边界与置信度契约测试；真实网关、长视频、多机位、音频和浏览器验收为显式手动 Gate，不进默认离线 CI。

**Target Platform**: 现有 Linux/macOS 开发与 Linux 服务器部署；可选 Provider 以签名 sidecar 或沙箱子进程运行；云/本地复用同一 ABI。在线边缘 SLA 属 017，不在本特性。

**Project Type**: 单仓 Python 库 + FastAPI 服务 + CLI + 零构建 Web；离线评测装置与产品运行时分离。

**Performance Goals**:
- 完全匹配的证据复用不触发媒体重算或模型重判；复用读取 p95 <2s（不含排队，provisional）。
- 30 分钟 BUILD 墙钟先以 ≤15 分钟为 provisional 工程预算，必须同时报告 CPU、解码、模型和存储，未实测不得宣称。
- 60 秒单视频统一会话控制开销相对冻结基线增幅 ≤30%（provisional），不得以降低证据质量换取通过。
- 独立 GT 的质量、稳定性和成本目标以 spec SC-008–SC-016 为准，不用单项速度掩盖正确性。

**Constraints**: 宪法 I–XII；六分区不新增；七项指纹使用真实索引代际；负记忆人审后生效；直接工具内 VLM 也入账；独立 gold 不得来自被测输出；所有已启动评测案例保留分母；新增能力不得改循环/计划生成；真实源帧 PTS 与模型实际输入清单可审计；动作过程、完成状态和结果不可互相补写；标准调用 ≤45 帧、叙事 ≤90 帧，完整范围密帧基线超限只能固定分批；用户可见字符串同批双语；写操作按工具确认；无真实 Provider 不得伪装开放词汇、姿态、ReID、ASR 或 diarization。

**Scale/Scope**: 首版 1–8 个视频来源、单源最长 2 小时；80 个独立单视频任务、10 个长视频任务、10 个多机位任务、至少 5 个音频验收素材；4–6 人核心团队分阶段交付。跨行业 300–500 任务与医疗/在线不在首版。

## Constitution Check

*GATE: 按 v1.4.0 原则 I–XII，在 Phase 0 research 与 Phase 1 design 后各复核一次。*

| 原则 | 判定 | 本计划如何满足 / 验证 |
|---|---|---|
| **I 证据链优先** | ✅ PASS（实现门） | typed Observation/Measurement/Relation/Claim/Citation；Claim 类型证据政策；正文硬门；机制边必须绑定实体对和机制证据；缺证据不得完整结案。 |
| **II 免费信号先行** | ✅ PASS（实现门） | MediaCatalog/BUILD、motion/index 先于付费细看；模型可选择工具但不能跳过任务所需的 L0 覆盖；免费信号只产候选，不作语义定性。 |
| **III 测量 vs 语义** | ✅ PASS（实现门） | Provider/工具卡声明层、输入输出、单位和有效性；检测/轨迹/几何只出测量，VLM 只出语义；计数由实例台账与判据支撑；冲突并列。 |
| **IV 双语完备** | ✅ PASS（实现门） | 新状态、错误、理由、Provider 健康和交付状态同批 zh/en；`check_i18n.py` 与契约测试纳入 Gate。 |
| **V 诚实降级** | ✅ PASS（实现门） | 失败回滚覆盖；缺目录排队/阻塞而非 direct；partial/unknown/blocked 与完整回答分离；失败、拒答、超时保留分母。 |
| **VI 对照组与回归** | ⚠️ 条件通过 | **实现前约束**：B0 mutation tests 先通过；80 个独立任务与七类基线冻结；多段/动作结果配额和完整范围密帧基线纳入同一认证；旧专用能力 parity 硬门；提示词/模型/参数变化跑同素材对照。未跑真实 GT 前只称机制验证。**2026-11-17 复核新增阻断**：`src/panoptes/eval/` 与 `scripts/` 下四个旧评测器仍允许失败不入分母、不拒答无条件满分、同源 witness 回路与异常折空预测，且 `deep_reasoning.py` 在 `model_calls == 0` 时仍写 `status="measured"` → 由 **T173** 退役后方可称评测可信。 |
| **VII 场景包边界** | ✅ PASS | P0–P6 与阶段门面作为复合技能；领域词/阈值/判据只在 Knowledge Pack；stage 工具声明覆盖、失败与成本，整段产物保持回归。 |
| **VIII 凭证纪律** | ✅ PASS | 不读取/打印敏感配置；Provider 子进程最小环境、签名与资源限制；日志/快照不含密钥；外部内容只作不可信数据。 |
| **IX 不以阶段/档位拒绝任务** | ✅ PASS | NLU 只提约束，用户显式产物进入 TaskContract；缺能力给具体 gap 和替代；只读低成本确认不打扰，写/高成本按工具确认。 |
| **X 决策权归属** | ⚠️ 执行面已达成；门禁未闭合 | **2026-11-17 复核**：`loop/dispatch.py` 已降为纯预算投影（`OPS=()`、`SPEND_OPS=()`），`core.handle_turn` 已无 `run_plan.shape`（`del requested_ladder`），旧 InvestigationLoop 与 012 控制器已 fail-closed 为离线回放 → **执行面满足"唯一执行循环"**。剩余三项未闭合：① `agent/composer.py`（按 `level` 塑形回答）、`agent/routing.py`、前端 `reasoning-workbench.js`/`evidence.js` 仍显示 A0/A2/A4 文案；② FR-014 未定义"执行器映射"是否覆盖展示层标签，致 SC-004 不可判定；③ legacy shadow 路径（`agent_api.py` 的 `_investigation_reply` → `loop/service.py::run_once`）因未传 `offline_replay`/`session_delegate` 必抛 `LegacyLoopCapabilityGap`，**影子对照当前无法执行** → T064/T162 缺证据来源。由 **T170/T175** 与 FR-014 范围澄清收口。 |
| **XI 记忆与时间线** | 🔴 当前未满足 → GATE | **2026-11-17 复核**：负记忆审批门禁、七项真实指纹、撤回全读路径、零相关过滤已落地；但 `loop/inherit.py` 仍把 `entities` 列入 `NOT_INHERITED`（`meta.dropped` 明写），`EntityRegistry` 在生产路径无实例化 → **实体时间线与实例台账未跨轮继承**，宪法 XI 的验收门（"任一跨时问题必须能由时间线与台账回答"）不可判定。由 **T171** 收口。 |
| **XII 单一事实轨迹** | 🔴 当前未满足 → GATE | **2026-11-17 复核**：041 Trace writer/reader 与 planned/executed 分离已落地；但默认聊天一次 turn 内存在三套运行身份——`core.py` 的 `gen_id("run_")`、`agent_runtime.py` 的 `uuid.uuid4().hex[:10]`、`run_record.py` 自算的 `trc_runrecord_…` → **041 尚未成为默认回答全过程的唯一事实源**。由 **T170**（单一组合根与统一 run_id）+ **T176**（指纹对提交树生效）收口。 |

**门禁结论**：设计无不可接受的宪法冲突。VI/XI/XII 的条件已转换为 Phase 1–2 的阻塞任务；未完成前不得进入真实质量发布或生产 cutover。

## Target Architecture

```text
Web / CLI / API / background job
              │  protocol + auth only
              ▼
      InvestigationSession facade
      TaskContract + WorkingSet + revision
              │
              ▼
   openjiuwen ReAct（唯一生产执行核）
   assess → propose tool → act → observe → revise → propose stop
              │
      deterministic policy gates
      auth / budget / coverage / evidence / stop / delivery
              │
   ┌──────────┼───────────┬────────────┬─────────────┐
   ▼          ▼           ▼            ▼             ▼
 Media     Perception  Retrieval    Compound       Artifact
 tools     Providers   / Catalog    Skills         tools
   └──────────┴───────────┴────────────┴─────────────┘
              │ typed results + actual cost
              ▼
 EvidenceGraph + EntityGraph + HypothesisSet + CoverageCube
              │                              │
              ▼                              ▼
     WorkingSet revision              041 append-only Trace
```

### 关键所有权

| 关注点 | 唯一所有者 | 不再是所有者 |
|---|---|---|
| 下一工具、窗口、ROI、重复调查、停止建议 | openjiuwen ReAct | 静态 intent/shape dispatch、第二 Planner |
| 目标、状态、子目标、假设、交付物 | InvestigationSession / WorkingSet | 会话文本、多个子 run 的私有状态 |
| 执行事实 | 041 TraceEvent | UI steps、另一份 agent_runs 副本 |
| 证据与覆盖 | EvidenceGraph / CoverageCube | 纯文本 tool_trace、窗口秒数 |
| 预算与实际成本 | BudgetLedger | 只统计显式 planner 的局部账本 |
| 新算法 | Capability Provider | 声明式 Pack、核心题型分支 |
| 质量判定 | 独立 GT + B0 + 简单基线 | 自产报告、单例演示、测试数量 |

## Project Structure

### Documentation (this feature)

```text
specs/043-unified-investigation-session/
├── spec.md
├── plan.md
├── research.md
├── migration-map.md          # 032/033 资产与旧任务的吸收/重验/退役矩阵
├── data-model.md
├── quickstart.md
├── tasks.md
├── checklists/requirements.md
├── contracts/
│   ├── investigation-session.schema.json
│   ├── evidence-graph.schema.json
│   ├── coverage-observation.schema.json
│   ├── tool-invocation.schema.json
│   ├── evaluation-case.schema.json
│   ├── evaluation-outcome.schema.json
│   ├── evaluation-input-manifest.schema.json
│   ├── evaluation-history-manifest.schema.json
│   ├── provider-manifest.schema.json
│   ├── source-frame-locator.schema.json
│   ├── temporal-segmentation.schema.json
│   └── investigation-api.md
├── eval/
│   ├── README.md
│   ├── annotation-protocol.md
│   ├── manifest.schema.json
│   ├── thresholds-v1.json        # 历史冻结协议；保留不修改
│   └── thresholds-v2.json        # 当前协议：多段/动作结果配额 + 七基线，未运行
└── validation.md                 # 实施时按 Gate 追加，不预写成绩
```

**上游独立产物（T003 的 SDD 已完成；041 T003–T005 基础 writer/reader 已实现，T011 及后续联测未完成）**：[041 spec/plan/tasks](../041-run-trace-single-source/spec.md) 与 [TraceEvent Schema](../041-run-trace-single-source/contracts/trace-event.schema.json)。它是 043 T009/T020 的前置，不属于 043 自建 Trace。

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── session/                  # 新：会话领域与唯一生产门面，不是第二执行器
│   │   ├── contracts.py          # TaskContract/QuestionGraph/WorkingSet
│   │   ├── service.py            # create/turn/cancel/resume/rebuild projection
│   │   ├── runtime.py            # openjiuwen lifecycle/hooks adapter
│   │   ├── invocation.py         # 逐工具 args/why/gain/成本/覆盖与执行 wrapper
│   │   ├── budget.py             # 直接/间接模型、工具、CPU、解码与存储账本
│   │   ├── stop.py               # deterministic StopPolicy
│   │   ├── progress.py           # 证据增益与无进展恢复
│   │   ├── question_tools.py     # update_question_graph typed tool
│   │   ├── hypothesis_tools.py   # update_hypotheses typed tool
│   │   ├── entities.py           # 匿名实体与跨窗 tracklet 关联
│   │   ├── actions.py            # 动作实例、生命周期、结果与行为者归因
│   │   ├── boundaries.py         # 候选转换点的前/中/后相邻源帧精修
│   │   ├── segmentation.py       # 通用时间分段、unknown 与政策置信度
│   │   ├── build.py              # 自动异步 BUILD 与增量补算
│   │   ├── compound.py           # 复合技能嵌套步骤/证据/成本
│   │   ├── delivery.py           # DeliveryState 与真实产物校验
│   │   ├── joint.py              # 全局假设驱动的多来源父会话
│   │   └── migrate.py            # 旧 InvestigationState 单向迁移/投影
│   ├── agent_runtime.py          # 收编为 ReAct + tool adapter；不再决定题型路径
│   ├── core.py                   # 收敛为协议/兼容 adapter，无执行器选择
│   ├── loop/
│   │   ├── dispatch.py           # 删除固定 ops；迁移期仅预算投影，最终移除
│   │   ├── service.py            # legacy shadow adapter，cutover 后退出生产
│   │   ├── coverage.py           # 被 CoverageCube adapter 复用，不再单独判否定
│   │   ├── evidence_units.py     # 完整指纹 lookup + match 真短路
│   │   ├── learning.py           # 所有负记忆入口统一 pending_review
│   │   └── platform_tools.py     # BUILD/ASR/复合技能注册与嵌套 trace
│   ├── reasoning/                # 旧控制器仅离线回归，cutover 后无生产入口
│   ├── roles/verifier.py         # 四层复核策略；内容复核调用像素/原始产物工具
│   ├── multi_video.py            # investigate_source 复合工具，不再静态 for-each 终点
│   └── harness/                  # 唯一工具规格/权限/预算/ReAct 基础设施
├── evidence/
│   ├── graph.py                  # Observation/Measurement/Relation/Claim/Citation
│   ├── adapters.py               # 各工具结果到 typed Observation
│   ├── policies.py               # 按 Claim 类型的证据政策
│   ├── conflicts.py              # 测量/模型冲突并列与处理
│   ├── citations.py              # 源帧/轨迹/测量/OCR/ASR 引用解析
│   ├── independence.py           # 副本、同模型与独立证据判定
│   ├── av_alignment.py           # 音视时间对齐与匿名说话人候选
│   ├── coverage.py               # CoverageObservation/CoverageCube/negative readiness
│   ├── store.py                  # V30 仓储、revision/as_of/撤回过滤
│   └── memory.py                 # 所有读路径统一撤回与零相关过滤
├── catalog/                      # 可恢复 BUILD、跨块 stitching、增量补算、真实 ASR stage
│   ├── stitch_stage.py           # 跨块 tracklet/entity 拼接与断裂
│   ├── incremental.py            # 窗口/ROI/实体/模态局部补算
│   └── artifact_cache.py         # 检测/跟踪/OCR/ASR/向量/语义产物缓存
├── media/
│   ├── source_frames.py          # 解码序号/真实 PTS/源偏移/seek 与 CFR 锚点校验
│   └── frames.py                 # 现有抽帧适配；未验证估计不得作为精确边界
├── capabilities/
│   ├── registry.py               # capability id → provider/schema/tool card 唯一投影
│   └── providers/                # manifest/sandbox/runtime/diarization/examples，签名 sidecar ABI
├── eval/
│   └── investigation/            # schema/score/outcomes/B0/七基线/分段指标/pass^k/聚类 CI/成本报告
├── platform/
│   ├── migrations.py             # V30 加法迁移；041 Trace 不在此重复
│   ├── agent_api.py              # 所有聊天/后台调用 InvestigationSession facade
│   ├── investigations_api.py     # Session/证据/覆盖/交付/确认/预算 API
│   ├── evaluation_api.py         # Case validate、评测 run/outcome 与执行协议 API
│   └── capabilities_api.py       # 同一 capability id 的 Provider manifest 只读投影
└── interfaces/                   # CLI/API 只复用 session facade，不建新执行语义

scripts/
├── eval_investigation.py         # B0/baseline/GT/replay/pass^k，不进入产品路径
├── check_investigation_eval_manifest.py # v2 跨文件配额/隔离/双标与 dense 逐调用事实校验
├── check_session_architecture.py # 唯一循环、注册表、路由/账本零增长指纹（指纹对提交树计算）
├── check_session_status.py       # tasks.md 状态行生成与漂移检查（完成状态的唯一权威，T176）
└── check_claims.py               # 质量/记忆收益声明必须有真实证据

tests/
├── unit/session/                 # state/stop/coverage/tools/reuse/provider 纯函数
├── contract/                     # JSON Schema/API/租户/双语/兼容
├── integration/                  # ReAct 假模型、作业恢复、BUILD、复核、多来源
├── property/                     # coverage、revision、fingerprint、pass^k
├── falsification/                # B0 与错误观察/记忆/测量/witness 变异
└── regression/                   # 交通、现有专用能力、parity 与旧产物
```

**Structure Decision**: 新增 `agent/session` 作为唯一门面和状态域，新增 `evidence` 的图/覆盖实现，复用现有 runtime 与工具；不新增第二 Agent 框架、不新增平行 pipeline、Planner 或 run store。`eval/investigation` 与 042 外部锚点并列但复用其指纹/报告纪律，互不替代。

## Legacy Migration and Cutover

| 当前组件 | 迁移方式 | 退出门 |
|---|---|---|
| `core.handle_turn` + `run_plan.shape/ops` | 先由 session facade 包围并记录 parity，再删除执行分支，只保留输入/输出兼容；ReAct 接受/降级路径不得清空正式 observations/evidence IDs | 生产调用不再读取 shape/ops/intent 选择执行器；结构扫描为 0；成功/降级 writer 均保留 typed evidence |
| `scene_guard.generic_fallback` | 场景检查只提供知识、适配声明与 capability gap，退役返回 `task.mode=scan/pack=generic` 的固定执行回退 | 场景到执行器/固定工具序列映射为 0；后续工具由同一 ReAct 决定 |
| `loop/dispatch.py` | 固定工具计划立即停产；只保留预算/严格度纯投影供迁移参考 | 无 intent→ops、无 `args={}` 生产计划；最终删除或变成无路由工具函数 |
| `loop/service.py` InvestigationLoop | 状态/覆盖/预算/验证组件提取复用；旧服务转 shadow adapter | 所有生产会话由 ReAct 执行，旧服务仅离线回归 |
| `reasoning/controller.py` + `link.py` | 旧 012 仅作历史样本回放；机制补边逻辑不得进入新图 | 无生产调用；新机制边绑定测试全绿 |
| `agent_runtime.py` | 保留 ReAct 与工具，移除 `_evidence_plan_hint/_plan_block/plan_tools.heuristic_plan` 第二前置 Planner、固定提示工具序列、局部覆盖/成本和局部记忆所有权；`core.py` 的接受/降级清证据由同表首行单列 | ReAct 前无额外规划模型调用；所有结果回写 WorkingSet/Trace/BudgetLedger；下一工具只由当前 ReAct 在观察后决定 |
| `multi_video.py` | 改为 `investigate_source` 复合工具；父级全局假设选择后续动作 | 不再固定 child unknown；非副本多机位证明动态选择 |
| `roles/verifier.py` | 保留三态与映射，增加像素/原始产物读取和分层记录 | 内容反例不进正文；拒绝触发 reopen |
| `run_record` / UI steps | 转 041 writer/reader adapter | 同一事实只有一个 writer；planned 不再当 executed |

### Cutover 顺序

1. **Shadow**：新 Session 记录与旧结果并行比较，但只有旧结果对用户生效；不得双写权威记忆/证据。
2. **Canary**：B0、正确性测试和专用 parity 全绿后，按测试租户启用 Session；旧路径只读保留用于 revert。
3. **Session-only**：独立 GT 与真实单视频 Gate 通过后，移除旧生产入口；运行时不再提供引擎选择开关。
4. **Cleanup**：删除死分支、旧 UI 文案与重复状态 writer；保留旧记录只读迁移与 `legacy_label` 审计。

回滚使用代码 revert + 加法数据迁移，不回滚/删除已产生证据；不得通过长期双引擎开关“回滚”。

## Delivery Phases and Gates

| 阶段 | 参考周期（4–6 人） | 主要交付 | 强制退出条件 |
|---|---:|---|---|
| **P0 规格与基线冻结** | W0–W1 | 注册、现状 parity、B0 设计、标注协议、阈值预注册、041 最小契约 | 无未登记编号/术语；基线可重放；阈值在成绩前冻结 |
| **P0.5 生产接线与可完成性**（2026-11-17 analyze 追加） | W1–W2（**不依赖真实素材，可立即开始**） | T170–T176：唯一生产组合根、生产综合链与子问题闭合、四层复核与 typed 否定门接线、旧评测器退役、复用按证据等级过滤、接线门禁、状态单一来源与指纹对提交树生效 | **G0.5**：T170–T176 全绿，且 T171 反例证明默认路径可合法 `answered`。**未过此门不得开始 T064 cutover / T158–T159 质量评分 / T162 canary 演练** |
| **P1 评测可信 + correctness** | W1–W4 | B0 通过、80 GT 首轮标注、统一 Session、停止/覆盖/工具/复用/记忆修复 | **G1**：SC-001/004–007/010/012/019/020 机制门全绿；旧专用回归无退化 |
| **P2 可信单视频** | M2–M3 | 三类题型、EvidenceGraph、真实 PTS/边界精修、动作/结果分段、内容复核、增量 BUILD、真实交付 | **G2**：SC-002/003/005–012/014/017/021/023–027；SC-008/009 有冻结真实报告，未达则 assisted/provisional |
| **P3 长时、多源、音频** | M3–M6 | 30–60 分钟 QUERY、跨块实体、联合多源、真实 ASR/音视关联 | **G3**：SC-013/015/016；真实素材，无副本冒充；成本曲线与恢复证据齐全 |
| **P4 扩展与领域复制** | M6–M12 | Provider ABI、知识包、认证流程、一个非交通领域复制 | **G4**：SC-018/022；内核零改动、独立领域 GT、灰度/回滚/人审 |
| **持续生态** | M12–M24 | 更多领域、300–500 任务、在线复用评估 | 每领域独立认证；医疗和在线单独 SDD，不继承未验证承诺 |

**周期是工程估计，不是交付承诺。** 若 SC-008/009 未达，必须停在单视频质量修复，不能通过开始更多领域来绕过。

## Evaluation Architecture

### B0（先于模型成绩）

1. 永远拒答与永远确认；
2. 错时刻/错实体/错测量；
3. 空证据/无权引用/自产 witness；
4. 稀疏 zoom 后强否定；
5. 视觉失败、超时、崩溃、非法 JSON；
6. 错误记忆、未审批负记忆、撤回后召回；
7. 索引换代但 ready 状态不变；
8. 重复实体/跨轨反转/任意检测对；
9. 答案正确但证据无效；
10. 可解任务拒答与假前提合理拒答。

每个 mutation 必须有预期低分/失败原因，B0 报告本身也保留分母和失败。`b0-mutations-v1` 的历史退出集合固定为 **24/24**；`b0-mutations-v2` 保留这 24 个并新增外观≠过程、残留≠结果、出现/接触≠动作、后态≠正在动作、尝试≠成功、unknown≠other、unavailable≠content unknown、模型自报置信度八类，当前退出为 **32/32**。后续注册项只增不减。

### Fresh 独立与 longitudinal 记忆分离

- `fresh_independent` 是 SC-008/009 的唯一认证执行协议：禁止所有预存案例级派生产物，只允许原始媒体、显式非答案输入、冻结审查的通用资产和当前 attempt 可溯源派生产物。任何答案型/gold 同源历史或未声明访问使整次运行 fail closed。
- `longitudinal_memory` 只用于真实历史复用与 SC-010/011：history manifest 逐项记录 origin、artifact、七项指纹、answer_like、gold/witness 隔离、审批和撤回；记忆臂与无记忆臂做真实开关对照。结果不得进入 fresh 认证。
- `non_independent_regression` 显式保留平台历史用于回归，不参与独立质量声明。三种协议和实际访问类别进入 EvaluationOutcome；CLI/API 共用同一校验器。

### 独立 GT 与基线

- 60 个三类通用任务 + 20 个对抗任务先行，按源视频/场景切分 40 dev / 40 test；10 长视频 + 10 多机位在 P3 加入。正式质量结论只使用 held-out test，dev 仅用于调参与错误分析。
- 双人标注关键样本，记录可接受答案、不可接受答案、证据、替代解释和困难因素；按 source_group/场景切分。`temporal_state` 至少 8 例包含 ≥2 次转换/≥3 个时间段，dev/test 各 ≥4；额外 4 个 dev 多段纳入双标，总计 54 例。adversarial 至少 10 例覆盖外观≠过程、残留痕迹≠结果、对象出现/接触≠动作、后态≠正在动作、动作尝试≠成功，五类在 dev/test 各 ≥1。
- 七类基线与 Agent 使用同模型、等价预算上限和同一停止/交付口径；固定流程基线可以旧专用能力，但不得读取 gold。`dense_full_clip` 冻结选帧/分批，记录逐调用实际源帧，完整范围不代表全部源帧进入模型，且不得根据中间答案动态精看。
- 指标分定位、对象、实例、关系/状态、答案、证据、覆盖、调查过程、校准、稳定性、成本和人工复核收益；多段任务另报类别宏 F1、segment IoU、边界 MAE/p95、活动/结果分面 P/R、无证据动作/结果断言和选择性风险。
- pass@k 仅衡量至少一次成功，pass^k 衡量 k 次全部成功；冻结验收每题 `n=5`，主报 pass@1/pass@3/pass^3，pass^5 仅诊断；认证以 pass@1 和 pass^k 为主，不以最佳一次为主。
- 配对置信区间按**`source_group_id` 聚类 bootstrap** 计算，80 题 × 5 次不得伪装成 400 个独立样本；预检失败为 BLOCKED，未定义比率为 null。
- SC-008/009 的认证总体仅为 held-out `test_general_30`（三类各 10，n=30 provisional 小样本）；`general_60` 仅作非认证辅助诊断，test adversarial 单列。

## Testing Strategy

1. **纯函数/属性**：真实 PTS/规范化时间、VFR/非零起始/丢帧/seek 误差、边界三帧复核与非对称区间、覆盖时间戳与最大空洞、六分区平账、track 内反转、实体对测量、动作/结果生命周期、停止、revision/as_of、指纹失效、撤回、零相关过滤。
2. **契约**：所有 JSON Schema、TemporalSegmentationResult 的 other/content unknown/unavailable 与政策置信度、旧 API 加法兼容、错误双语、租户/用户同形 404、Provider 权限、未知用量不为 0。
3. **假模型 ReAct 集成**：让模型发出不同工具序列，验证同一 runtime、状态、trace 和停止；工具失败/迟到/取消/重启均注入。
4. **B0 falsification**：所有作弊臂必须低分或失败，判分器本身不可被自产 witness 欺骗。
5. **专用回归**：交通报告、统计、区域、电影 BUILD、现有 unit/contract/integration/property 全跑；质量参数变更附 gt_v2 对比。
6. **真实 Gate**：独立 GT、长视频、非副本多机位、真实 ASR、浏览器交付和模型成本，由 quickstart 手动执行并保存逐例证据。

## Risks and Mitigations

| 风险 | 早期信号 | 缓解 / 停止规则 |
|---|---|---|
| 统一外观下仍有第二执行器 | shape/intent 分支、子任务直接调旧控制器 | 结构指纹和运行时 writer 计数；非零即阻断 cutover |
| 状态统一变成另一个上帝对象 | WorkingSet 同时承担媒体计算与 UI | 领域状态、证据存储、执行 runtime、UI projection 分层；只保存引用与版本 |
| 覆盖记录过细导致存储爆炸 | 每帧多行、重复 ROI/问题 | 帧点压缩为有序 runs/稀疏集合，原始指针不变；六分区为投影；保留最大空洞 |
| ReAct 无法产出稳定子目标 | 空图、重复动作、早停 | 强制 `update_question_graph` typed tool、schema 校验、StopPolicy、无进展恢复策略 |
| 真实质量不优于简单基线 | SC-008 置信区间跨 0；dense_full_clip 在短片以更低成本获胜 | 停止扩展，采用最优简单基线并分析错例；不得用更多工具/模型预算掩盖 |
| 元数据被当作实测时间 | `frame_no/fps` 直接形成边界、VFR/seek 误差为 0 | SourceFrameLocator、独立 PTS manifest、CFR 锚点校验；不可验证时扩大区间或标 unknown |
| 后态或接触被补写为动作/结果 | 静态创面/对象接触产生 ongoing/completed/outcome | 前/中/后帧复核、动作/结果正交状态、内容反例与重开；缺证据只可候选或未知 |
| 内容复核成本过高 | 复核 token/墙钟超过调查本身 | 正文与高风险 Claim 全量，其他按预注册政策抽检；报告成本，不降低正文覆盖率 |
| Provider 供应链/沙箱逃逸 | 非签名包、环境过宽、路径越界 | 默认禁用、许可/签名/资源/最小环境、隔离测试、紧急撤回 |
| 长视频成本失控 | 全量重复解码、每次全量 BUILD | 阶段幂等、增量补算、预算双记、取消恢复；不做无预算全片语义卡 |
| 记忆越用越漏 | 未审批负记忆跳过、撤回后仍召回 | 统一 active/withdrawn 读门；冲突优先本轮证据；一键停用 |
| 多机位变成身份识别 | 外观相似直接同人 | 只输出匿名候选，时钟/拓扑/独立证据约束，人审与隐私门 |
| 文档先于代码宣称完成 | tasks 勾选但无真实验证 | validation 分机制/真实/未测；AGENTS 只在 Gate 有证据后更新 |

## Complexity Tracking

| 决策 | 为什么需要 | 更简方案被否决的理由 |
|---|---|---|
| 新 InvestigationSession/WorkingSet | 现有状态分散，无法统一停止、继承、证据和交付 | 继续往 core/InvestigationState 加字段会保留多个 writer；只用提示词不可恢复/审计 |
| 041 Trace + 快照双形态 | 既要追加事实，又要避免每次全量 replay | 只存最新状态失去历史；只存事件恢复成本高；二者职责不同，不是两套事实 |
| 内容复核读取像素 | text-only 无法发现窗口描述幻觉 | 同模型口头复核更便宜但不构成内容或独立验证 |
| 源帧定位 + 边界精修工具 | 工具窗口和标称 fps 不能证明真实动作边界 | 只做整秒/固定窗分段更简单，但会把采样选择冒充真值；三帧复核作为统一工具而非固定执行路径 |
| 通用 TemporalSegmentationResult | 多段动作需要统一表达类别、过程、结束、结果、未知与证据 | 直接输出自然语言分段更简单，但无法校验动作/结果混淆、置信度和覆盖 |
| 父会话 + 子来源复合工具 | 同时满足全局假设驱动与局部预算/权限隔离 | 纯 for-each 无联合推理；父级无子会话会混淆覆盖和成本 |
| Provider sidecar/沙箱 | 新算法必须真实部署且不能获得平台凭证/崩溃域 | 声明包无实现；直接 import 外部 Python 供应链与隔离风险过高 |
| 分层灰度后删除旧入口 | 一次性删除风险高，永久双轨违反目标 | 影子与 canary 提供可回退证据，最终必须单生产执行器 |

## Post-Design Constitution Re-check

| 原则 | 设计后结论 | 必须保留到 tasks/validation 的证据 |
|---|---|---|
| I / III / V | PASS（III 附 Provider 前置） | Claim 类型政策、typed evidence、覆盖失败回滚、partial/unknown 语义测试；四类 Provider 缺口必须结构化声明而非冒充 |
| II / VII | PASS | BUILD/免费信号顺序、阶段工具产物零差异、领域词不进入内核 |
| IV / VIII / IX | PASS | 双语、隔离/凭证、按工具确认与具体 capability gap 契约 |
| VI | **CONDITION → GATE（新增 T173）** | B0 先过；GT/基线/thresholds 冻结；真实结果未跑前只标机制；**旧四个放水评测器必须退役，且 `model_calls == 0` 不得写 `measured`** |
| X | **执行面 PASS / 门禁未闭合 → GATE（新增 T170/T175）** | 唯一执行循环已达成；剩余为展示层 A 标签、FR-014 范围未定义、legacy shadow 路径永久降级；cutover 前不得标 PASS |
| XI | **当前 FAIL → GATE（新增 T171）** | 实体时间线/实例台账必须跨轮继承；七项真实索引版本；审批与所有读路径撤回 |
| XII | **当前 FAIL → GATE（新增 T170/T176）** | 默认路径必须只有一个 run/trace 身份；041 writer 先就绪；planned/executed/成本可回放；指纹对提交树生效 |

**结论**：可以进入 `/speckit-tasks`。**2026-11-17 `/speckit-analyze` 复核结论**：上表的"条件/FAIL"项已在
`tasks.md` 中落为 **T170–T176（生产接线与可完成性）**，并成为 T064 cutover、T158/T159 质量评分、
T162 canary 演练的直接前置。任何 Gate 的条件项不得在任务中写成"已完成"或以 fixture 代替真实验收。

**结论**：可以进入 `/speckit-tasks`。任何 Gate 的条件项不得在任务中写成“已完成”或以 fixture 代替真实验收。
