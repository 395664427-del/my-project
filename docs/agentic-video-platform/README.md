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

## 维护规则

1. 架构决策变更时，同时更新 `architecture.md`、`architecture.html` 对应页签与 `structure.md`。
2. 新增目录/迁移边界时，先改 `structure.md` 的依赖规则，再动代码。
3. 目标能力落地后，把 `architecture.md` §13「当前实现 vs 目标」从“目标”改为“已实现”，
   并在验证记录中附证据；不要把 fixture/synthetic 测试写成真实召回结论。
