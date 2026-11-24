# Implementation Plan: 区域多路视频联合勘查与异常融合（`055-region-multisource-investigation`）

**Branch**: `055-region-multisource-investigation`（规格分支名；当前 git 工作分支 `kimi/agentic-video-deep-reasoning` @ `e0333a6`，沿仓库单工作树惯例未另建分支，实现提交遵循宪法分支约定） | **Date**: 2026-11-23 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/055-region-multisource-investigation/spec.md`

## Summary

把"同一区域 N 路（≤8）短/长视频（单段可达 30min）一次性提交 → 区域级联合异常结论"做成统一调查会话的真实能力，修复规格 §0 锁定的六组断层。技术路线（全部复用既有机制，零第二执行循环）：

1. **入口统一**（US1）：`/api/agent/chat` **已接受 `video_ids[]`**（`agent_api.py:1121-1124`，无需新 schema 字段）；补三处缺口——跨轮继承集合化（`_last_conversation_video_id` 今天只返回单值，加法 `context_video_ids`）、statistics/monitoring/superpod 三分支逐源分发（今天硬取 `video_ids[0]` 静默忽略，改 fan-out 或 `capability_gap`）、前端多附件（`chat.js` fileInput 无 multiple）；N 路进入同一 InvestigationSession 范围，缩窄/换片沿用 046 FR-006 语义。
2. **真实跨源子勘查**（US2）：`investigate_source` 去桩——子执行器**走 InvestigationSession 子会话**（`service.create(parent_investigation_id=…)` + 同一 `build_session_turn_runner` 工厂，**禁复用 A4 plain ReAct runner** 绕过内核）；扁平工具 args 入口适配为 `NextSourceRequest` 驱动 `MultiSourceCoordinator`（轮 setup 时实例化使 handler 替换生效）；SubagentRail 租约（预算 ≤ 父剩余×0.5，token 按比缩放）+ 041 父子链接；`parent_graph` 传父图使 `merge_source_graph` 真实执行；子结论 `suspected/body_eligible=False` 经四层复核晋升；`multi_reply` 补生产生产者 + `SessionRuntimeResult` 加法字段 + `_coerce_turn_result` 透传。
3. **有界并行 + 基线**（US3）：子勘查并发上限由**新增 effort 投影维度 `max_parallel_children`**（medium=1/high=2/max=4，非 `max_parallel_windows` 窗口上限）；A4 串行 for-each 替换为信号量下有界 gather；窗口级并行复用会话两阶段 dispatch（`_dispatch_parallel` + Semaphore，已启用）；逐调用成本 contextvar 隔离（051）+ 子会话独立账本；平台任务 fan-out 排队（worker=1/租户=2）计入墙钟投影；建立 4×30min 真实网关基线（provisional）与串行对照。
4. **区域元数据与时钟**（US4）：V35 新增区域/相机组、拓扑通行边、时钟标定表；相机/时钟元数据复用 V8 列并打通 ingest 写入；墙钟时间线按各源唯一 TimeBase 投影，对齐三态 `shared/measured/unknown`，未知≠0（±60s 扩窗）；reachability 门控复用 033 `camera_topology`；修正触发 stale 撤回传播、零重解码。
5. **确定性区域融合**（US5）：新增平台归约器 `region_fusion`（零模型调用，与 WorkingSetReducer 同范式），消费两轨输入（子勘查语义结论 + 逐源测量事件），按去重键 `(camera_id, subject_key, event_type)` + 墙钟重叠 + 拓扑可达判定合并/独立，按 content_hash/independence_group 计独立佐证；Event v4 加法扩展 camera_id/zone/region；产出双语区域案卷（墙钟时间线/融合事件/跨源候选/逐源六分区覆盖/区域缺口/局限/成本双账）。
6. **候选与检索/记忆**（US6）：`reid_compare` 会话工具（恒候选非身份）、检索 camera/site 过滤 + ingest 元数据写入、`memory_recall` 注册为会话工具（撤回过滤 + 索引代际门）。
7. **GT 与评测**（US7）：多机位独立双标 GT 协议 + 登记表（blocked 诚实）、T096 混合源重跑、融合 vs 逐源 vs 无融合对照评测；GT 前质量指标一律 provisional。

详细技术决策见 [research.md](research.md)；实体与迁移见 [data-model.md](data-model.md)；接口契约见 [contracts/](contracts/)；验证指引见 [quickstart.md](quickstart.md)。

## Technical Context

**Language/Version**: Python 3.11+（引擎与后端）；前端零构建原生 JS（`web/app/views/*.js`，宪法技术栈约束）

**Primary Dependencies**: FastAPI；openjiuwen ReActAgent SDK（唯一执行循环，不新增执行器）；ffmpeg/ffprobe + 统一 TimeBase（三源交叉校准）；既有测量层 YOLOX/ByteTrack 类跟踪与 zone/station 状态机；既有 SigLIP2/embeddinggemma 向量（**不新增权重、不做标定**）

**Storage**: 关系库（`platform/repo.py` 迁移框架，**V35** 槽：区域相机组/拓扑边/时钟标定/融合事件/来源佐证）；对象存储（帧/案卷 artifact）；`index_vectors` 向量索引；041 append-only Trace 为唯一轨迹事实源；相机/时钟元数据复用 V8 `videos.camera_id/site_id/capture_time/timezone`，不重复建列

**Testing**: pytest（`tests/unit` + `tests/contract` + `tests/integration` + `tests/regression`）；门禁：`scripts/dispatch_fingerprint.py --check`（分发指纹不变）、架构门禁 `count_growth=0`、`scripts/check_i18n.py`（missing=0）、密钥扫描（0 命中）、`python web/tools/smoke.py`

**Target Platform**: Linux/macOS 服务器（docker compose 全栈）；本机开发 macOS；离线录像批处理（**不含 017 在线 RTSP 链路**）

**Project Type**: web-service（FastAPI 后端 + 零构建多页前端）+ CLI（`panoptes`）

**Performance Goals**: N×30min（≥4 路、≥1 路 ≥1800s）真实网关基线建立（墙钟/调用/token/CPU 秒/覆盖分项，`provisional`）；有界并行对串行提速 ≥1.5×（SC-003 `provisional`）；整轮墙钟 ≤ effort 投影预算；父上下文常驻载荷固定上限内、不随源数×时长线性膨胀（SC-007）

**Constraints**: 单次网关载荷 ≤7MB（既有工具约束沿用）；父上下文禁入原始帧与全量 WorkingSet/CoverageCube 快照（宪法 XI，FR-026）；子预算 ≤ 父剩余×租约比 0.5（FR-007）；N≤8（MAX_CHILDREN 语义），>8 显式声明；子勘查并发由 effort 投影（默认 2–4，长视频桶上限 6），非硬编码意图分支；平台任务并发默认 1 须显式投影提升；所有多源查询 `tenant_id+user_id` 双收窄、同形 404；新增用户可见字符串同批 zh/en；跨源关联恒 `candidate_only=True/identity_claim=False`；融合归约器零模型调用

**Scale/Scope**: 单区域 ≤8 路、单段 ≤30min+（平台 cap 3600s）；V35 新增 5–6 表；7 US / 32 FR / 9 SC；预计新增/修改 ~12 个后端模块 + 2 前端视图 + 4 组测试 + 2 脚本

**Unknowns**: 无 NEEDS CLARIFICATION——规格 Assumptions 已定默认（N≤8、并发 2–4、离线批处理、047 软依赖、SigLIP2 候选、人工/锚点时钟、V35）；接线点事实由 Phase 0 三路只读研究核实（[research.md](research.md) R1–R12，含 5 处对初版假设的关键修正）。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

依据 [Constitution v1.6.0](../../.specify/memory/constitution.md) 逐条评估：

| 原则 | 门禁要求 | 055 满足方式（FR/SC 证据） | 判定 |
|------|----------|---------------------------|------|
| I 证据链优先 | 结论必附三元组；缺任一项不进正文 | 融合事件 `confirmed` 需（测量或 ≥2 独立证据）+ 模型原话 + 三元组（FR-023）；缺三元组只进"已知局限"（FR-024/US5-AS4）；案卷可追溯率 100%（SC-006）；测量与口供冲突以测量为准并并列 | PASS |
| II 免费信号先行 | L0 全覆盖先于模型；免费信号只产候选 | 半小时级长时状态异常以测量轨（zone/station 状态机，零 token 全程覆盖）为主判据，VLM 抽样只作候选定位（spec 红线/Edge Cases）；融合归约器零模型调用（FR-020）；子勘查沿用内核 L0 先行 | PASS |
| III 测量/语义分层 + 匿名红线 | 判别式测量、通用模型语义；禁生物特征身份 | 测量轨事件只产数值/状态，语义轨产结论（FR-020 两轨）；跨源关联恒候选非身份（FR-025）；不引入新 ReID 权重/标定（spec 红线，SigLIP2 `calibrated=False` 如实声明）；禁人脸建库/跨会话身份绑定 | PASS |
| IV 双语完备 | 所有可见字符串 zh/en 同批 | FR-032；区域案卷双语（FR-024）；新增 API 错误/局限/覆盖声明双语；`check_i18n` missing=0（SC-009） | PASS |
| V 诚实降级 | 失败/跳过/未知留痕，不伪造确信 | N>8 显式声明未提交（FR-003）；子失败进区域覆盖缺口（FR-009）；未知偏移≠0、显式 unknown（FR-016）；全子失败父 degraded + "时间线为空不代表没有异常"（Edge Cases）；单模型档案诚实 partial | PASS |
| VI 对照组与回归纪律 | 独立 GT 前不宣称准确率；gold 独立 | FR-029 独立双标 GT 协议 + 登记表（blocked 诚实）；FR-030 T096 重跑；质量 SC 全 `provisional`（SC-003/005/008）；自产只作回归 | PASS |
| VII 场景包边界 | 领域差异只在包参数；平台不写领域词汇 | 融合归约器是领域中立平台组件（去重键/独立性/三态为注册表术语，非领域词汇）；zone/阈值/提示词留在 014/station 包；子工具集按源 scene_policy 收窄（FR-010）；不适配源返回 capability_gap 不拖垮其它源 | PASS |
| VIII 凭证纪律 | 密钥仅运行时内存；扫描 0 命中 | 不新增密钥路径；模型网关沿用既有运行时注入；密钥扫描门禁（SC-009）；日志/案卷/测试快照脱敏 | PASS |
| IX 不以阶段拒绝任务 | 统一 Agent Harness；effort 只投影 | 聊天统一入口 N 路（FR-001），无模式割裂；effort 仅投影预算/密度/并发/严格度（FR-011/012）；缺能力返回具体 capability_gap（FR-004），不以默认事件检测顶替 | PASS |
| X 唯一执行循环 + 投影而非选择 | 新能力以工具/策略/知识进入；循环与计划生成零改动；分发指纹为证 | 子勘查复用同一 ReAct 内核（FR-006）；新能力=工具（investigate_source 真实接线/reid_compare/memory_recall）+策略（effort 并发投影）+知识（区域元数据）；融合归约器是确定性平台组件（WorkingSetReducer 同范式），非执行循环、非静态区域调度器；无 `if domain==` 分支；分发指纹不变（FR-031/SC-009） | PASS（实现后以指纹证据复核） |
| XI 记忆与时间线一等产物 | L1 定量权威；L4 逐出；ToolMessage 禁全量快照；墙钟时间线 | 父只消费有界子案卷视图、固定 token 上限（FR-026/SC-007）；测量轨台账为定量权威，融合不重算底层数值；原始帧/全量快照禁入父上下文；墙钟时间线为案卷一等产物（FR-017/024）；元数据修正→stale 撤回传播、零重解码（FR-019）；跨源时间换算经各源唯一 TimeBase | PASS |
| XII 轨迹单一事实源 | append-only；planned≠executed；取消失败留账 | 041 父子轨迹链接（FR-006）；租约 fencing、迟到写回 late_rejected（Edge Cases）；已完成部分观测/覆盖/成本不丢；成本双账逐调用隔离（FR-014）；案卷是轨迹只读投影 | PASS |
| 附加·技术栈 | 不擅自替换栈；TimeBase 三源校准 | Python/FastAPI/零构建前端/对象存储+关系库不变；每源唯一 TimeBase（FR-017），禁跨源混用彼此时基 | PASS |
| 附加·性能成本 | 载荷 ≤7MB；成本双记；提示词版本落盘 | 沿用既有工具载荷约束；父+每子模型调用与本地计算双记、未知维度 null（FR-014）；子勘查提示词版本沿用内核落盘 | PASS |
| 附加·评测契约 | 事件型/统计型分口径；指标不硬编码 | 事件级 P/R、每分钟误报、时间对齐误差（<0.1s 墙钟口径 SC-004）、去重正确率分项（FR-029）；长时状态事件按测量轨全程覆盖口径；指标来自真实解析比对 | PASS |
| Governance·注册表 | 编号/术语/迁移槽先登记 | 055 已登记（§1）、V35 已分配（§4.1，下一可用 V36）、三术语已登记（§3：区域事件去重键/时钟对齐三态/区域案卷） | PASS |

**Gate 结论**: 全部 PASS，无违反项 → Complexity Tracking 为空。两处设计边界需在实现中守住（非违反，属 X/VII 的落地纪律）：
- **监测/统计逐源分发**是入口级扇出（复用既有任务管线，每源独立任务），不是新建"区域调度器"；模型驱动的联合勘查仍由 `investigate_source` 工具在唯一循环内签发。
- **有界并行**发生在会话运行时层的子任务执行（信号量），并发上限是 effort 投影维度；模型仍决定"查哪路/哪个窗口"，平台只限边界。

### Post-Design Constitution Re-check（Phase 1 设计完成后复评）

设计产物（[research.md](research.md) R1–R12 / [data-model.md](data-model.md) / [contracts/](contracts/) / [quickstart.md](quickstart.md)）落定后逐条复评，**16 项仍全 PASS**，无新增违反项：

- **X 唯一执行循环**：子勘查走 InvestigationSession 子会话（复用既有 `store`/`build_session_turn_runner`，非第二 RunStore）；融合归约器是纯函数（`region_fusion.py`，`model_calls=0`），经既有 repo 模式写 V35，**不声明新权威 Writer/Planner**（架构门禁 `check_session_architecture.py:66-80` 可判定）；新能力以工具（investigate_source 真实接线/reid_compare/memory_recall）+策略（`max_parallel_children` 投影）+知识（区域元数据）进入；避开 `core.handle_turn`/`loop.dispatch` 冻结符号 → 分发指纹不变（`dispatch_fingerprint.py --check`）。
- **XI 上下文有界**：子独立 VWM processor + 缩小 token target；父只消费 `build_dossier_view`（条目上限 6/6/8/12/6/12/8）；原始帧/全量快照禁入父上下文（contracts/region-dossier + region-source-set 强制）；墙钟时间线一等产物；修正→stale 零重解码。
- **I/III 证据与身份**：融合事件 confirmed 门（测量 OR ≥2 独立佐证 + 原话 + 三元组）写进 schema `allOf` 约束；缺三元组 `body_eligible=false` 只进局限；跨源候选恒 `candidate_only/identity_claim=False/calibrated=False`；未知对齐禁 confirmed。
- **V 诚实降级**：unknown 偏移 offset_s=null（schema 422 校验）；N>8 `unsubmitted_sources` 显式声明；子失败 `failed_ranges` 进区域缺口；全子失败 degraded。
- **VI 评测**：质量 SC 全 provisional；T096 重跑 + 独立双标 GT 登记表（blocked 诚实）；gold 独立。
- **IV/VIII 双语与密钥**：新增字符串 STRINGS/registerDict 成对；`check_i18n.py --check` missing=0；`check-secrets.sh` 0 命中。
- **注册表**：V35 六表（region_groups/region_group_cameras/region_topology_edges/camera_clock_calibrations/region_fused_events/region_event_corroborations）+ 三术语已登记；不占 V33（047）/V32（045）。

**新增设计约束（非违反，落地纪律）**：① 扁平工具 schema 与 `NextSourceRequest` 参数形须在入口适配（R2 最高风险），模型面 schema 不变以保指纹；② 两套三态合并语义须定次序「子复核晋升→三态合并」（R5/session 风险 #10）；③ 测量轨跨机位 occupancy 不求和、level 不跨机位比较（R5）；④ 检索写侧元数据须修 + 历史回填，否则区域过滤系统性漏召回（R10）。

## Project Structure

### Documentation (this feature)

```text
specs/055-region-multisource-investigation/
├── spec.md              # 规格（7 US / 32 FR / 9 SC，已完成）
├── plan.md              # 本文件
├── research.md          # Phase 0：R1–R10 技术决策（接线点核实）
├── data-model.md        # Phase 1：V35 实体/字段/状态机/迁移
├── quickstart.md        # Phase 1：端到端验证指引
├── contracts/           # Phase 1：API/工具/融合/案卷契约
└── tasks.md             # Phase 2（$speckit-tasks 生成，本命令不创建）
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── agent_runtime.py            # 修改：investigate_source 真实子执行器接线（去 4 帧空图桩）
│   ├── core.py                     # 修改：multi_reply 生产赋值；会话范围多源继承/缩窄/换片
│   ├── effort.py                   # 修改：子勘查并发投影维度（只加投影，不改循环）
│   ├── investigation.py            # 修改：A4 for-each 接有界并行（保留 dossier 兼容路径）
│   ├── session/
│   │   ├── multisource.py          # 修改：MultiSourceCoordinator 接真实 child_runner
│   │   ├── service.py / runtime.py # 修改：子会话工厂复用；有界并发执行；成本隔离沿用 051
│   │   ├── region_fusion.py        # 新增：确定性区域融合归约器（零模型调用）
│   │   └── region_timeline.py      # 新增：墙钟时间线投影（逐源 TimeBase + 对齐三态）
│   └── loop/camera_topology.py     # 复用：ClockOffset/reachability/reid_candidates（语义不改）
├── platform/
│   ├── agent_api.py                # 修改：chat video_ids[] 多源入口；监测/统计/superpod 逐源分发
│   ├── regions_api.py              # 新增：区域/相机组/拓扑/时钟标定 CRUD + 墙钟时间线 + 案卷读取
│   ├── repo.py / 迁移模块          # 修改：V35 迁移（区域组/拓扑边/时钟标定/融合事件/佐证）
│   └── config.py                   # 修改：并发投影消费（默认语义不变）
├── models/event_v4.py              # 修改：加法扩展 camera_id/zone/region_group（旧消费者降级）
├── retrieval/
│   ├── indexer.py                  # 修改：ingest/memory 路径写入相机元数据（不再写空）
│   └── models.py                   # 修改：camera_id/site_id 过滤 + 区域分组
└── eval/region/                    # 新增：多机位 GT 协议 + 融合对照评测跑者

web/app/views/chat.js               # 修改：多视频附件（≤8）+ 逐源覆盖渲染
web/app/views/dossier.js            # 修改：区域案卷视图（墙钟时间线/融合事件/覆盖/成本双账）
web/region.html + views/region.js   # 新增：区域/相机组/拓扑/时钟登记页（零构建）

tests/unit/test_region_fusion.py        # 新增：融合确定性单测（同事件/独立/副本/缺三元组/未知时钟）
tests/unit/test_region_clock.py         # 新增：对齐三态/未知≠0/拓扑门控/stale 传播
tests/contract/test_chat_multisource.py # 新增：入口/继承/缩窄/换片/N>8/同形 404
tests/contract/test_regions_api.py      # 新增：区域元数据 CRUD/时间线/案卷/双收窄
tests/integration/test_cross_source_child.py  # 新增：真实子勘查（mock 模型，租约/隔离/合并）
scripts/eval_region_baseline.py         # 新增：N×30min 真实基线 + T096 重跑 + 融合对照
```

**Structure Decision**: 沿仓库既有单项目布局（`src/panoptes` 后端 + `web/` 零构建前端 + `tests/` 分层 + `scripts/` 门禁/评测）。融合归约器放 `agent/session/region_fusion.py`（与 WorkingSetReducer `session/reducer.py` 同层同范式，纯函数零模型）；区域元数据 API 独立 `platform/regions_api.py`（与 investigations_api 同级）；墙钟时间线投影 `agent/session/region_timeline.py`；子勘查走 InvestigationSession 子会话（复用既有 store/runner，非第二 RunStore）；不新增执行器/RunStore/调度器目录。具体接线以 Phase 0 研究核实为准（research.md R1–R12）。

## Complexity Tracking

> 无宪法违反项，本表为空。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| （无） | — | — |