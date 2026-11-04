# Agentic Video Platform 设计包

这是 011「统一入口与 Agent 编排」的设计资料，回答“平台级架构长什么样、为什么这样分层、
代码怎么演进”。

## 先看哪个

| 文件 | 用途 | 适合谁 |
|---|---|---|
| [architecture.html](./architecture.html) | **可交互架构图**：整体架构、用户旅程、交互模型、Spec 地图、代码结构、证据与部署 | 想快速看懂全局的人；评审/汇报 |
| [architecture.md](./architecture.md) | 详细设计：原则、请求生命周期、能力路由、Pack/Recipe、证据链、部署、接口、安全、现状差距 | 要落地/评审细节的人 |
| [structure.md](./structure.md) | 代码结构评估：现状、目标树、依赖规则、迁移顺序、已完成调整 | 要改代码的人 |
| [deployment.md](./deployment.md) | 五种部署形态、边缘同步冲突、离线包与升级/回滚 | 运维/部署 |
| [packs.md](./packs.md) | 领域包/Recipe 作者指南、成熟度、dry-run、扩展注册 | 领域开发者 |
| [deep-reasoning-review.md](./deep-reasoning-review.md) | 深推理设计稿 v0 的逐条代码核对、优先级修正与路线图建议 | 要判断“先做什么”的人 |
| [skill-pack-studio.md](./skill-pack-studio.md) | 技能包 Studio：可编辑流程图 + 文本双视图、PackFlow IR、运行时、治理 | 要做技能包作者化/流程图的人 |
| [video-agent-superpod.md](./video-agent-superpod.md) | Video Agent Superpod：片段/tile 级并行的文献核对、粒度算术、三平面架构、卫星流程与路线图 | 要做视频/大图并行加速的人 |
| [video-agent-superpod-design.md](./video-agent-superpod-design.md) | Superpod 端到端设计：受理→规划→任务图→调度→粗扫→细看→验证→合并→报告→记忆；数据契约、状态机、失败/降级、部署与评测 | 要落地实现的人 |
| [video-agent-superpod-architecture.html](./video-agent-superpod-architecture.html) | 可交互架构图：端到端流水线 / 控制循环 / 三平面 / 任务图 / 卫星 / 部署 / 关键决策 | 评审、汇报、对齐 |
| [release.md](./release.md) | 发布检查单、回滚预案、未验证项 | 发布负责人 |

`architecture.html` 是自包含文件，直接用浏览器打开即可，不需要构建或启动服务：

```bash
open docs/agentic-video-platform/architecture.html
```

## 与规格的关系

- 需求基线：[`specs/011-agentic-video-platform/spec.md`](../../specs/011-agentic-video-platform/spec.md)。
- 实现方案：[`plan.md`](../../specs/011-agentic-video-platform/plan.md)、[`research.md`](../../specs/011-agentic-video-platform/research.md)、[`data-model.md`](../../specs/011-agentic-video-platform/data-model.md)、[`contracts/`](../../specs/011-agentic-video-platform/contracts/)、[`quickstart.md`](../../specs/011-agentic-video-platform/quickstart.md)。
- 任务拆分：[`tasks.md`](../../specs/011-agentic-video-platform/tasks.md)（137 项，按 Phase 0–5 与 US1–US8 分组）。
- 实现验证：[`validation.md`](../../specs/011-agentic-video-platform/validation.md)（已实现/部分实现/未验证分开记录）。
- 本文是设计响应；跨产物一致性检查用 `$speckit-analyze`。
- 当前已实现形态见 [`docs/architecture.md`](../architecture.md)；目标架构不把未实现能力写成现状。

## 一页结论

- **一个 Agent Core**：Web / CLI / API / MCP / A2A 只是壳；内部角色不是多个聊天入口。
- **Answer Ladder**：A0 直接回答 → A1 检索 → A2 轻量观察 → A3 Recipe 深析 → A4 多视频调查。
- **领域在 pack，方法在 recipe，能力在 tool，事实在 Observation**；新增领域不改核心。
- **证据先于结论**：Observation → Claim → Answer/Report；没有证据就 abstain。
- **诚实降级**：不可用 ≠ 未检出；无结果 ≠ 否定；回退带 `engine` 与原因。
- **结构已走第一步**：`agent/` 从 `platform/` 提取；`capabilities/`、`evidence/`、`interfaces/`
  按 011 增量落地，不搞一次性大搬迁。

## 016 并行分析：实现状态（2026-10-30）

- 规格/计划/任务：[`specs/016-video-agent-superpod/`](../../specs/016-video-agent-superpod/spec.md)
  （114 项主任务，另有 2026-10-30 实测修复 T115–T120；FR-001–067 / SC-001–021）。
- 代码：`src/panoptes/agent/superpod/`（计划/图/调度/池/协调/合并/覆盖/成本/缓存/产物/卫星/编排）、
  `src/panoptes/geo/`（栅格/切片/坐标/合并）、`platform/superpod.py`、V16 迁移、
  `/api/superpod/*`、`web/superpod.html` + `web/app/views/superpod.js`、CLI `superpod run|trace|baseline|eval|cancel`。
- **已验证（fixture/契约/平台链路）**：L0 全片覆盖且预算=1 不跳过、覆盖代数、图校验、
  准入降档、deadline/取消、hedge 条件、冲突保留、`confirmed` 门槛、卫星切片/父图坐标/去重、
  无 CRS 只出像素、跨租户同形 404、对话入口写 RunRecord + 运行索引。
- **真实卫星影像实测（2026-10-30，Maxar 两幅）**：`RasterReader` 修复后 320 tiles 读取 267s→0.1s；
  113MP 城区扫描 1/2/4/8 并发 15.8/14.7/12.9/11.6s；Lahaina 港口 16-tile 纯视觉找船
  39.0/17.3/8.6/5.2s，首次命中 5.6/3.6/2.2/2.2s。YOLOX 是 COCO 街景模型，俯视图误报/漏检严重，
  已用 `detector_unverified` 降级把这类配置标 `partial`，0 命中不得当无目标。
- **平台图像入口（2026-10-30）**：V17 `videos.media_kind/media_meta_json`；
  `POST /api/superpod/images` 上传栅格并读取尺寸/仿射/CRS；`POST /api/superpod/runs`
  接受 `media_kind=image`，`detector`/`vision` 由任务子进程转成 `--image --detector ... --no-vision`；
  `web/superpod.html` 提供“新建并行分析”表单（视频选择/影像上传），聊天页新增 `superpod` 模式。
  无检测器但开启视觉时按 tile 顺序抽样（受预算限制），不再零候选直接结束。
  E2E 见 `tests/integration/test_superpod_image_platform.py`（上传→受理→真子进程→详情）。
- **未验证**：真实 1 小时视频、真实卫星目标级 GT/召回、DOTA 类卫星检测器、8K/多波段真实影像、
  `gt_v2` 回归、真实模型消融、视频窗口/帧级真实网关、平台图像入口的真实浏览器/S3 后端；
  SC-001/005/013/014 仍是 provisional。
- **4A 现状图**：已刷新到 2026-10-30（`architecture-4a.html` + zh/en PPTX + `shots-4a/`）：
  增加 Parallel/Superpod 能力、`superpod.scan.v1`、V16 数据节点、IA 并行分析接口与 015/016 Spec 行。
  `architecture.html` 仍是旧目标蓝图（未标现状），不作为当前状态依据。
- **结论**：`PANOPTES_SUPERPOD=1` 下可作为内部能力试用；**不得**宣称“已实现 agentic 视频分析”
  或给出准确率/加速比。详见
  [`validation.md`](../../specs/016-video-agent-superpod/validation.md) §2.1。

## 维护规则

1. 架构决策变更时，同时更新 `architecture.md`、`architecture.html` 对应页签与 `structure.md`。
2. 新增目录/迁移边界时，先改 `structure.md` 的依赖规则，再动代码。
3. 目标能力落地后，把 `architecture.md` §13「当前实现 vs 目标」从“目标”改为“已实现”，
   并在验证记录中附证据；不要把 fixture/synthetic 测试写成真实召回结论。
