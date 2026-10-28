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
| 005 | [command-center](005-command-center/spec.md) | M5 | 视觉分析指挥中心前台：检索首屏 / 任务时间线 / 场景包工作台 / 地图-时间轴双视图 + 双语无缺翻 + 零构建 | spec ✅ / plan 待生成 · 设计原型留痕见 [design/design.md](005-command-center/design/design.md) |
| 006 | [eval-and-scenario-packs](006-eval-and-scenario-packs/spec.md) | M6 | 评测回归体系（gt_v2 + 六项指标 + 一键对比表）与场景包机制（扶梯/政务两个新包试点，半天接入） | spec ✅ / plan ✅（2026-10-20）/ tasks 待生成 · **未实现** |
| 007 | [accounts-and-model-profiles](007-accounts-and-model-profiles/spec.md) | M3 增量 | 账号与游客令牌、多模型档案、多模态门禁、用户级隔离、逐笔 token 台账 | spec ✅ / plan ✅ / tasks ✅ · **已实现** |
| 008 | [traffic-accident-quality](008-traffic-accident-quality/spec.md) | M1 质量 | 交通事故端到端识别质量：场景路由、路用户感知、几何/掩码接触、确定性决策、ROI 裁决、分层评测 | spec ✅ / plan ✅ / tasks ✅ · **骨架已实现，真实语料回归待跑** |
| 009 | [recall-analysis](009-recall-analysis/spec.md) | M4/M5 增量 | 召回式识别与自主检索分析：物品/片段召回比对、agent 自主召回与决策痕迹、召回分析工作台、gallery 反馈闭环、召回质量分析 | spec ✅ / **未实现** |
| 010 | [retrieval-space-view](010-retrieval-space-view/spec.md) | M4 增量 | 检索空间视图：768 维向量空间的离线二维投影、模态同图、查询点亮、缺口可见 | spec ✅ / plan ✅ / tasks ✅ · **已实现**，见 [验证记录](010-retrieval-space-view/validation-2026-10-23-space.md) |
| 011 | [agentic-video-platform](011-agentic-video-platform/spec.md) | M7 / 平台总纲 | Agentic Video Platform：统一入口、意图/计划/恢复、检索/分析/预警建议、中心/边缘部署、Web/CLI/API/MCP/A2A、领域包与算法扩展 | spec ✅ / 架构设计 ✅（[图](../docs/agentic-video-platform/architecture.html) / [文](../docs/agentic-video-platform/architecture.md) / [结构](../docs/agentic-video-platform/structure.md)） / plan ✅（[plan](011-agentic-video-platform/plan.md)、[research](011-agentic-video-platform/research.md)、[data-model](011-agentic-video-platform/data-model.md)、[contracts](011-agentic-video-platform/contracts/)、[quickstart](011-agentic-video-platform/quickstart.md)） / tasks ✅（[137 项](011-agentic-video-platform/tasks.md)，137 项已勾选） · **任务完成；真实质量/网关未验证**，见 [验证记录](011-agentic-video-platform/validation.md) |
| 012 | [video-deep-reasoning](012-video-deep-reasoning/spec.md) | M7 增量 | 视频深度推理：不自研长视频模型，用分层时间索引 + 证据记忆 + 有界取证循环 + 确定性测量，实现时序定位、因果链、状态变化、计数、假前提纠错与长视频定向取证 | spec ✅ / plan ✅ / tasks ✅ · **已实现，fixture 级验证；真实评测未跑**（见 [验证记录](012-video-deep-reasoning/validation.md)） |

> 「plan 待生成」不是遗漏，而是 spec-kit 的**纪律**：`plan.md` 必须在动手前基于当时的代码现状生成（`$speckit-plan`），过早写会因为代码演进失真。只有即将开发的规格才需要 plan/tasks。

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
2. **Constitution Check 是硬门**：每个 plan.md 必须逐条声明如何满足宪法 Principle I-VIII，违反项须进 Complexity Tracking 并说明为何更简方案不可行。
3. **变更必过回归**：提示词版本、模型、管线参数任一变更 → 跑 `eval/seed/gt_v2.yaml` 种子集出对比表（宪法 Principle VI），否则不予合并。
4. **领域差异只能进场景包**：管线骨架 P0-P6 永不随领域重写（宪法 Principle VII）；扩展既有包遵循 `extend, never rename`。
5. **诚实降级不可省**：降级、跳过、解析失败、低置信度一律在产物中可见（宪法 Principle V）。
