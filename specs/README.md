# specs/ —— 规格总览与路线图

本目录是 **Spec-Driven Development** 的规格库：每个能力的「需求 → 实现方案 → 任务」三件套按 spec-kit 约定存放。

- 项目宪法（不可协商条款）：[`.specify/memory/constitution.md`](../.specify/memory/constitution.md)
- 上层方法论文档：[`docs/视频异常事件分析Agent平台方案.md`](../docs/视频异常事件分析Agent平台方案.md)（v1.2）
- 规格与设计文档 §9 里程碑一一对应：**00N = MN**。

## 规格清单

| # | 规格 | 里程碑 | 一句话 | 状态 |
|---|------|--------|--------|------|
| 001 | [pipeline-engine](001-pipeline-engine/spec.md) | **M1** 引擎 PoC | 深度分析引擎（Opsis P0-P6 管线 + T1-T8 工具 + 预算断路器），输入视频 → 事件 JSON + AR 标注视频 + 证据链报告（CLI 形态） | spec ✅ / plan ✅ / tasks ✅ · **开发中**；2026-10-21 新增公路风险快速链路（`road_debris`/`wrong_way`，小模型 → VLM 复核），见 [hazard-fast-path.md](001-pipeline-engine/hazard-fast-path.md) |
| 002 | [agent-runtime](002-agent-runtime/spec.md) | M2 | 把引擎挂到 openjiuwen agent 运行时：Opsis/Skopos 注册为 agent，衔接 Verifier 第二意见，诚实契约与确定性兜底路径；含 2026-10-20 补充的 **Harness 层**（ReActAgent 做循环、平台 harness 做角色/工具/策略/session/runlog/预算） | spec ✅ / plan ✅ / tasks ✅ · **部分实现**（harness 全层 + 对话 ReAct + Opsis P2 裁决 + 运行记录 + 通用只读工具：时间/计算/搜索/受控抓取/能力自描述；P0/P1/P3-P6 阶段决策仍确定性，Skopos 数据面待 004） |
| 003 | [platform-backend](003-platform-backend/spec.md) | M3 | BS 平台骨架：FastAPI 网关（JWT 多用户 + API Key 配额审计 + OpenAPI 语言协商）+ 任务队列 + 对象存储 + docker compose | spec ✅ / plan ✅ / tasks ✅ · **已实现（M3 收口，2026-10-20）**；云部署安全门（登录限流、Cookie Secure、SSRF、子进程隔离、Compose 收口、CI agent 测试）已补 |
| 004 | [retrieval](004-retrieval/spec.md) | M4 | 跨模态检索：以文/以图/以视频搜视频 + 分析任务内检索 + 误报记忆降权 + 候选语义去重 | spec ✅ / design ✅（plan/research/data-model/contracts/corpus）· **P0/P1 文本 + P2/P3 视觉已实现**（EmbeddingGemma 2 为默认，SigLIP 2 legacy）；音频、原生视频层、误报记忆、语义去重未实现，见 [EG2 验证](004-retrieval/validation-2026-10-23-eg2.md) |
| 005 | [command-center](005-command-center/spec.md) | M5 | 视觉分析指挥中心前台：检索首屏 / 任务时间线 / 场景包工作台 / 地图-时间轴双视图 + 双语无缺翻 + 零构建 | spec ✅ / **plan、tasks ⬜（流程欠债：实现先于计划）** · **已实现全部 22 个页面**（2026-11-01 全站 v2 视觉体系：[体系与逐页状态](../docs/frontend-visual-system.md)）；设计原型留痕见 [design/design.md](005-command-center/design/design.md) |
| 006 | [eval-and-scenario-packs](006-eval-and-scenario-packs/spec.md) | M6 | 评测回归体系（gt_v2 + 六项指标 + 一键对比表）与场景包机制（扶梯/政务两个新包试点，半天接入） | spec ✅ / plan ✅（2026-10-20）/ tasks 待生成 · **未实现** |
| 007 | [accounts-and-model-profiles](007-accounts-and-model-profiles/spec.md) | M3 增量 | 账号与游客令牌、多模型档案、多模态门禁、用户级隔离、逐笔 token 台账 | spec ✅ / plan ✅ / tasks ✅ · **已实现** |
| 008 | [traffic-accident-quality](008-traffic-accident-quality/spec.md) | M1 质量 | 交通事故端到端识别质量：场景路由、路用户感知、几何/掩码接触、确定性决策、ROI 裁决、分层评测 | spec ✅ / plan ✅ / tasks ✅ · **骨架已实现，真实语料回归待跑** |
| 009 | [recall-analysis](009-recall-analysis/spec.md) | M4/M5 增量 | 召回式识别与自主检索分析：物品/片段召回比对、agent 自主召回与决策痕迹、召回分析工作台、gallery 反馈闭环、召回质量分析 | spec ✅ / **未实现** |
| 010 | [retrieval-space-view](010-retrieval-space-view/spec.md) | M4 增量 | 检索空间视图：768 维向量空间的离线二维投影、模态同图、查询点亮、缺口可见 | spec ✅ / plan ✅ / tasks ✅ · **已实现**，见 [验证记录](010-retrieval-space-view/validation-2026-10-23-space.md) |
| 011 | [agentic-video-platform](011-agentic-video-platform/spec.md) | M7 / 平台总纲 | Agentic Video Platform：统一入口、意图/计划/恢复、检索/分析/预警建议、中心/边缘部署、Web/CLI/API/MCP/A2A、领域包与算法扩展 | spec ✅ / 架构设计 ✅（[图](../docs/agentic-video-platform/architecture.html) / [文](../docs/agentic-video-platform/architecture.md) / [结构](../docs/agentic-video-platform/structure.md)） / plan ✅（[plan](011-agentic-video-platform/plan.md)、[research](011-agentic-video-platform/research.md)、[data-model](011-agentic-video-platform/data-model.md)、[contracts](011-agentic-video-platform/contracts/)、[quickstart](011-agentic-video-platform/quickstart.md)） / tasks ✅（[137 项](011-agentic-video-platform/tasks.md)，137 项已勾选） · **任务完成；真实质量/网关未验证**，见 [验证记录](011-agentic-video-platform/validation.md) |
| 012 | [video-deep-reasoning](012-video-deep-reasoning/spec.md) | M7 增量 | 视频深度推理：不自研长视频模型，用分层时间索引 + 证据记忆 + 有界取证循环 + 确定性测量，实现时序定位、因果链、状态变化、计数、假前提纠错与长视频定向取证 | spec ✅ / plan ✅ / tasks ✅ · **已实现，fixture 级验证；真实评测未跑**（见 [验证记录](012-video-deep-reasoning/validation.md)）· **2026-10-28 修订**：缺陷优先（SC-021–027 关闭前不得作为发布基线）+ 覆盖代数/记忆版本/M1 rollup/感知分档/停止条件/成本台账（FR-099–107、SC-051–059） |
| 013 | [vehicle-stop-statistics](013-vehicle-stop-statistics/spec.md) | M7 增量 | 交通流统计（flow_stats）：2fps 采样 + 切片检测 + 双跟踪 + 停车段状态机 → 确定性台账 + 双语报告 + HUD 标注视频；聊天 Recipe 路由 | spec ✅ / plan ✅ / tasks ✅ · **产品链路已落地；GT v1 人工标注与 eval 基线待补** |
| 014 | [zone-intrusion](014-zone-intrusion/spec.md) | M7 增量 | 区域闯入监测（zone_intrusion）：区域多边形 + 人员检测跟踪 + 滞留事件 + 逐事件截图 + 列车在场三态裁决 + HUD 巡检视频；聊天 Recipe 路由 | spec ✅ / plan ✅ / tasks ✅ · **产品链路已落地；GT 事件级 P/R 与 ≥3 分钟实测待补** |
| 015 | [skill-pack-studio](015-skill-pack-studio/spec.md) | M7 增量 | 技能包 Studio：自然语言描述 → 可编辑流程图；文本/流程图单一语义源；类型化节点、证据/覆盖契约、测试/影子/发布/回滚与租户治理 | spec ✅ / plan 待生成 · **未实现**（设计见 [skill-pack-studio.md](../docs/agentic-video-platform/skill-pack-studio.md)） |
| 016 | [video-agent-superpod](016-video-agent-superpod/spec.md) | M7 增量 | 视频/大图并行分析（Video Agent Superpod）：片段/tile 级任务图 + 专用 worker + 协调器 + 证据合并；长视频粗扫、高价值窗口细看、卫星大图并行搜索 | spec ✅（含 2026-10-29 修订：FR-061–067 / SC-016–021） / plan ✅（[plan](016-video-agent-superpod/plan.md) · [research](016-video-agent-superpod/research.md) · [data-model](016-video-agent-superpod/data-model.md) · [contracts](016-video-agent-superpod/contracts/) · [quickstart](016-video-agent-superpod/quickstart.md)） / tasks ✅（[114 项 + T115–T125 修复](016-video-agent-superpod/tasks.md)） · **代码、fixture 与平台图像入口验证完成（147 passed）；真实卫星影像吞吐/延迟已实测（两幅 Maxar，无目标 GT）；真实长视频/卫星召回未验证**（见 [validation](016-video-agent-superpod/validation.md) · [端到端设计](../docs/agentic-video-platform/video-agent-superpod-design.md) · [架构图](../docs/agentic-video-platform/video-agent-superpod-architecture.html)） |
| 017 | [live-video-runtime](017-live-video-runtime/spec.md) | M7 增量 | 在线视频运行时（O0 在线底座）：RTSP/HLS 接入、包级环形缓冲与前因回捞、1 Hz 观测与 tracklet、首批 6 个原语、事件 v5 骨架与生命周期、相机/站点实体与标定版本、最小值班台、断网自治与幂等补传、降级与成本台账、edge/central 双 profile | spec ✅（**70 FR / 28 SC**） / plan ✅（[plan](017-live-video-runtime/plan.md) · [research](017-live-video-runtime/research.md) · [data-model](017-live-video-runtime/data-model.md) · [contracts](017-live-video-runtime/contracts/) · [quickstart](017-live-video-runtime/quickstart.md) · [前端设计](017-live-video-runtime/design/frontend.md) · [执行模型补充](017-live-video-runtime/revisions/2026-11-09-online-execution-and-vss-three-stage.md)） / tasks ✅（[**145 项**](017-live-video-runtime/tasks.md)：2026-11-01 补口 87→116，2026-11-09 `/speckit-tasks` 补口 116→145，新增 Phase 2B 执行模型 10 条 + 复核队列/背压 9 条 + 运行指标 3 条 + 文档门禁 7 条）· **后端代码未动**；已落地值班台页面 `web/duty.html`（视图 `web/app/views/duty.js`，无后端时用演示数据并标注「示例数据 · 未接实时接口」）。**2026-11-09 新增 FR-059～070 / SC-023～028 / V23 四表**（三段职责、SLO-1 只覆盖段①②、背压降级链、冷却不吞升级、回捞不晚于 −10 s） |

> 「plan 待生成」不是遗漏，而是 spec-kit 的**纪律**：`plan.md` 必须在动手前基于当时的代码现状生成（`$speckit-plan`），过早写会因为代码演进失真。只有即将开发的规格才需要 plan/tasks。
>
> **例外与欠债（如实记录）**：005 的前台在 2026-10-31～11-01 被直接实现（值班台 + 全站 v2 视觉体系），
> 但 plan/tasks 从未生成。这不符合上述纪律，属于**已知流程欠债**；补救方式是补一份"实现记录"而不是
> 伪造一份事前的 plan。006 的 tasks 同样待生成（该项尚未开发，不影响）。

## 设计积压（未立项）

以下能力已在 2026-10-28 深推理复核与 Studio 设计中被识别，但暂不建 spec 目录：它们需要真实多路数据、
路口标注或技能匹配标注集，过早写规格会变成空承诺。

| 候选 | 内容 | 立项门禁 | 来源 |
|---|---|---|---|
| 待定 | 多摄像头场地模型 T0–T2（相机注册、拓扑、时间校准、地面标定） | 真实多路视频 + 点位/时间偏移数据 | [deep-reasoning-review.md](../docs/agentic-video-platform/deep-reasoning-review.md) §4.8 |
| 待定 | 交通工程决策包（T3 路口语义 + TMC/排队/信号 + Webster/HCM 计算器） | 路口标注 + 交通工程师评审 | [deep-reasoning-review.md](../docs/agentic-video-platform/deep-reasoning-review.md) §4.9 |
| 011 增量 | 技能匹配校准与 shadow（意图 × 场景指纹 × 可用性） | 技能匹配标注集 | [deep-reasoning-review.md](../docs/agentic-video-platform/deep-reasoning-review.md) §4.7 |

| 021 | [observe-roi-focus](021-observe-roi-focus/spec.md) | M7 增量 | 观察层「凑近看」：全片扫视后按帧差找运动峰值区域，裁切+放大+12 帧二次视觉调用，回答追加精看小节；有界（≤2 次调用/轮 1 轮）、失败如实降级 | spec ✅（7 FR / 4 SC） / plan ✅ / tasks ✅（13 项） / [validation](021-observe-roi-focus/validation.md) ✅（铁路 19.29s：+1.0s，窗口 10.0–11.9s） |
| 022 | [eyes-tools](022-eyes-tools/spec.md) | M7 增量 | 取证工具环：把「看」拆成 agent 可反复调用的确定性工具（zoom / dense_frames / motion_map / pose），疑点驱动、一轮一工具、不可用如实降级 | spec ✅（6 FR / 3 SC） / plan ✅ / tasks ✅（11 项，T007 deep 接入未做） / [validation](022-eyes-tools/validation.md) ✅（A2 已接入：zoom 10.0–11.9s） |
| 023 | [flow-canvas](023-flow-canvas/spec.md) | M7 增量 | 技能包流程画布：Recipe DAG 可视化成流程图，节点属性可编辑，自然语言 → 结构化补丁（预览 diff → 应用），保存为**租户级覆盖**不改内置包 | spec ✅（6 FR / 4 SC） / plan ✅ / tasks ✅（9 项） / [validation](023-flow-canvas/validation.md) ✅ （6 个 recipe 可渲染；NL 改流程实测通过） |
| 024 | [unified-react-loop](024-unified-react-loop/spec.md) | M7 增量 | 统一 ReAct 取证环：把 eyes（zoom/dense_frames/motion_map）注册成 openjiuwen ReActAgent 的运行时工具，按场景裁剪工具集与窗口，多轮取证由 ReAct 循环自然产生但有界（≤3 次） | spec ✅（12 FR / 6 SC） / plan ✅ / tasks ✅（19 项） / [validation](024-unified-react-loop/validation.md) ✅（真实网关：路口 22.3s/3 次取证、铁路 19.1s/2 次；修复 `model_url_blocked` 后 ReAct 首次真正运行） |
| 025 | [unified-entry-eval](025-unified-entry-eval/spec.md) | M7 增量 | 统一入口与取证评测：A2 的「看画面」问题从 /api/agent/chat 进入同一个 ReAct 取证环；新增 scan 粗看工具与 posture 框几何；建立窗口级 GT 与真实循环第 4 次拒绝测试 | spec ✅（10 FR / 6 SC） / plan ✅ / tasks ✅（19 项） / [validation](025-unified-entry-eval/validation.md) ✅（Web E2E 32.3s/2 次取证；GT 4 案例窗口命中 100%；第 4 次调用真实拒绝） |
| 026 | [scene-executable-plan](026-scene-executable-plan/spec.md) | M7 增量 | 场景贯通与可执行计划：deep/ReAct 前探测场景并传入 plan_tools；计划 t0/t1 真正执行、场景窗口钳制、plan vs actual 事件；记忆读取与负记忆过滤；新增只读 probe_scene（场景 + 包适配建议） | spec ✅（9 FR / 5 SC） / plan ✅ / tasks ✅（11 项） / [validation](026-scene-executable-plan/validation.md) ✅（deep 50.4s：scene=road_traffic、planned 7.8–20.0 实际 7.8–15.55；probe_scene 28.0s；记忆消融仅单测级） |
| 027 | [p2-readonly-tools](027-p2-readonly-tools/spec.md) | M7 增量 | P2 只读取证工具：detect_window（YOLOX 窗口检测）、measure_gap_window（像素框间隙）、read_frame_text（单帧 OCR）；23 例窗口 GT 主场景评测 | spec ✅（6 FR / 5 SC） / plan ✅ / tasks ✅（8 项） / [validation](027-p2-readonly-tools/validation.md) ✅（23 例：首轮 22/23，网络失败重跑后 23/23；检测/测量/OCR 真实对话通过） |
| 028 | [open-exploration](028-open-exploration/spec.md) | M7 增量 | 开放问题自主探索：用户只说“到底有没有事故”，agent 自己 scan 粗看→dense/zoom 精看，不索要秒数/截图；A3 开放问法降为 A2 观察，结论分级（有/没有/疑似+时间+未看时段） | spec ✅（7 FR / 4 SC） / plan ✅ / tasks ✅（8 项） / [validation](028-open-exploration/validation.md) ✅（路口 51.2s 疑似碰撞、站厅 48.7s 无事故、铁路 46.7s 轨道带有人但未确认踩钢轨） |
| 029 | [extension-contract](029-extension-contract/spec.md) | M7 增量 | 统一扩展契约与能力目录：`PackManifestV2` + V20 `pack_installations` + 6 个内置包声明映射 + 能力目录/边界说明书 | spec v2 / plan v3 / tasks v4 · **核心链路已落地**（contract/loader/hash/compat/manifests/catalog/gen_boundary_doc；`test_pack_contract` + `test_pack_convergence` 12 项通过）；HTTP 端点、旧入口真正委托、E2E 未完成；**不得说成“三套机制已收敛”** |
| 030 | [scenario-playbook](030-scenario-playbook/spec.md) | M7 增量 | 场景 Playbook 与动态工作流（SOP 执行层）：一份 IR、三种物化（pipeline/workflow/agent）、Claim 上限、SOP 五问 lint、agent 绑定、文本/文档/示例视频→草稿 IR | spec ✅（45 FR / 12 SC，4 条 clarify）/ plan ✅（[plan](030-scenario-playbook/plan.md)、[research](030-scenario-playbook/research.md)、[data-model](030-scenario-playbook/data-model.md)、[contracts](030-scenario-playbook/contracts/)、[quickstart](030-scenario-playbook/quickstart.md)、[前端规格](030-scenario-playbook/design/frontend-spec.md)、[13 张流程图](030-scenario-playbook/design/flows.html)）/ tasks ✅（97 项，[tasks](030-scenario-playbook/tasks.md)；**55/97 已实现**：V21/029 `playbook_ref`/store/API 读接口+validate+dry-run/agent-policy/run_events/US1 handler+执行器/US2 validate+text/US3 编译+Claim+缓存；未实现：harness 幂等/高风险硬门、runs-trace、评测、前端 trace overlay、CLI、合成、版本发布） |
| 031 | [adjudication-contract](031-adjudication-contract/spec.md) | M7 增量 | 裁决契约：三态 verdict + 7 类失败原因 + 判据必填 + 判据冲突落 `unreviewed` + 档位化提示词 + 包 manifest `verdict` 块 | spec ✅ / plan ✅ / tasks ✅ / [validation](031-adjudication-contract/validation.md) ✅ · **契约层落地，准确率未验证**（SC-005 真实网关 0.026 字符比 ≤0.333） |
| 032 | [analyst-agent-core](032-analyst-agent-core/spec.md) | M7 增量 | 勘查员内核：单一不可变 `InvestigationState` + 五转移（decide/execute/merge/check/answer）+ 六不变量 + 覆盖分区 + 软四轴预算，按需调工具而不是固定阶段 | spec ✅ / plan ✅ / tasks（**45/106**）/ [revisions](032-analyst-agent-core/revisions/) ✅ · **部分落地**；本轮补充第 13 原语 `trace` 与 claim 三元组（解 033 FR-111/095） |
| 033 | [agent-capability-system](033-agent-capability-system/spec.md) | M7 增量 | 能力系统：DI 判据（新增能力不得改分发）+ 跨时五对象 + 六覆盖分区 + 三级证据措辞 + 7 项指纹 + 采样门 | spec ✅（**v3：112 FR / 27 SC**）/ [design](033-agent-capability-system/design.md) ✅（10 决策 / 9 阶段）/ plan 与 tasks 待生成 · **规格完成，未实现** |
| **040** | [film-narrative-index](040-film-narrative-index/spec.md) | 未映射（新批） | 电影叙事索引：镜头→场景→幕三级树 + 角色簇 + 关系图（只三类边）+ build-once/query-many；**无对白、无人脸识别、不做身份认定** | **实现中：7 完成 / 9 部分 / 48 未动**（2026-11-10）。**已有真实产物**：小城之春 1948（92min）与青春之歌 1959（2:36:58）全链路跑通——V24 六表、`film/` 子包（probe/shots/scenes/frames/characters/cards/acts/store/render/build）、场景表 csv/md/html、角色簇、9 幕与幕标题；真实网关成本：卡片 429,387 in + 40,952 out（483 场景），幕标题 2,198+112；**2 小时片单例实测 ≈26.5 分钟模型侧，远低于 FR-042 的 90 分钟上限（单例，非分布）**。**未做**：API（T026）、CLI（T027）、BUILD 队列接入（T014 剩余）、跨片角色合并（T030/T033）、GT 标注（T060）、原型六图层联动（只做到「可打开真实产物页」）。**无 GT，不得宣称任何准确率**；小城之春最长镜头 280s 为已知欠切缺陷。见 [validation.md](040-film-narrative-index/validation.md) |
| 041 | （待建）`run-trace-single-source` | 未映射（新批） | 单一追加式 TraceEvent 账本（对应宪法 v1.3.0 草案 XII） | **预留，未启动**（登记在 [registry](_registry/README.md)） |
| **042** | [eval-external-anchor](042-eval-external-anchor/spec.md) | 未映射（新批） | 外部锚点评测：TempCompass 冲突视频（同静态内容、不同时序）+ 单帧基线 + 洗牌，回答"我们是不是真在看时间" | spec ✅（21 FR / 9 SC）/ [design](042-eval-external-anchor/design.md) ✅ / [plan](042-eval-external-anchor/plan.md) ✅ / [tasks](042-eval-external-anchor/tasks.md) ✅（**41 项**）· **未实现**；数据集与权重不入库（CC BY-NC 仅内部评测） |
> 编号说明：**017–020 已分配给在线运行时系列**（017 在线底座 / 018 原语与事件模型 / 019 身份与跨机位 / 020 评测与运营）。
> 上表两个候选在正式立项时再分配编号，不再预占。

## 依赖关系

```
001 引擎 (M1)
 ├── 002 agent 运行时 (M2)  ← 依赖 001 的工具与阶段契约
 ├── 003 平台后端  (M3)     ← 依赖 001 的 CLI 入口（引擎即服务的内核）
 │    ├── 004 检索 (M4)      ← 依赖 003 的存储与任务产物
 │    └── 005 前台 (M5)      ← 依赖 003 的 API 契约 + 004 的检索接口
 └── 006 评测与场景包 (M6)  ← 贯穿依赖 001（管线参数）、002（agent 决策）、003（产物）

011 Agentic Video Platform（统一入口与编排）← 依赖 002 harness、003 平台、004 检索、005 前台、006 packs/eval；消费 001/007/008/009/010

012 视频深度推理（不训练长视频模型）← 依赖 011 证据契约、008 感知测量、004 检索/索引、002 harness；评测由 006 承接

013 交通流统计 / 014 区域监测 ← 依赖 001 管线、008 感知、011 入口；产出确定性台账/事件与 HUD

015 技能包 Studio ← 依赖 011 Recipe/能力/证据、012 覆盖契约、013/014 首批不透明技能节点、006 评测门禁

016 视频/大图并行分析（Superpod）← 依赖 011 任务队列/能力/模型网关、012 证据/覆盖、013/014/008 确定性 worker、003 worker 池；评测由 006 承接

030 场景 Playbook ← 依赖 029 契约/加载、015 PackFlow 设计、023 图编辑、022/024/026/027/028 agent 工具、006/012/013/014/025 评测；先做 6 个内置包的不透明节点与 golden 等价，再做 agent 绑定与合成。
```

004/005 可并行推进，两者共用 003 的契约。006 是回归闸门，任一 spec 变更后都要过它的对比表。011 是产品级总纲，优先冻结契约与领域包边界，再进入实现。

## 开发一个规格的标准流程

```bash
# 1) 需求（已完成的规格跳过）
#    在 ZCode 中输入： $speckit-specify  <用中文描述要做什么>
# 2) 消歧（可选，建议在 plan 之前）
#    $speckit-clarify
# 3) 实现方案（务必在动手前跑）
#    $speckit-plan
# 4) 任务拆分
#    $speckit-tasks
# 5) 交叉一致性检查（可选，建议在 implement 之前）
#    $speckit-analyze
# 6) 执行实现
#    $speckit-implement
# 7) 收尾巡检（找未做完的活）
#    $speckit-converge
```

- 质量清单：`$speckit-checklist`
- 把任务同步为 GitHub issue：`$speckit-taskstoissues`

### 每个规格的产物布局

```
specs/NNN-<slug>/
├── spec.md              # 需求：用户故事（按优先级、可独立测试）+ FR + SC
├── plan.md              # 实现方案：技术上下文 + Constitution Check + 项目结构
├── research.md          # plan 阶段的技术调研（含决策与被否决方案）
├── data-model.md        # 数据模型（如涉及）
├── contracts/           # 对外契约（API / JSON schema / CLI）
├── design/              # SDD 设计留痕：design.md（设计决策 + token 映射 + US/FR 映射）+ 原型副本 + 设计图截图
├── quickstart.md        # 怎么跑起来、怎么验收
└── tasks.md             # 按用户故事分组的可执行任务
```

## 规格纪律（摘自宪法）

1. **规格先于代码**：新能力先写 spec 再动手；代码与 spec 不符时二者必改其一，不允许长期并存。
2. **Constitution Check 是硬门**：每个 plan.md 必须逐条声明如何满足宪法 Principle I–IX（现行 v1.2.0），违反项须进 Complexity Tracking 并说明为何更简方案不可行。
3. **变更必过回归**：提示词版本、模型、管线参数任一变更 → 跑 `eval/seed/gt_v2.yaml` 种子集出对比表（宪法 Principle VI），否则不予合并。
4. **领域差异只能进场景包**：管线骨架 P0-P6 永不随领域重写（宪法 Principle VII）；扩展既有包遵循 `extend, never rename`。
5. **诚实降级不可省**：降级、跳过、解析失败、低置信度一律在产物中可见（宪法 Principle V）。
