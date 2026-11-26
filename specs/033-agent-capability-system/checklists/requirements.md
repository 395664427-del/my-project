# Specification Quality Checklist: 通用勘查体（八域贯通 · 跨时推理 · 调度器冻结）

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-11-09
**Revised**: 2026-11-09 晚（v2：对抗评审后重构，见 `revisions/2026-11-09-review-fixes.md`）
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
  - 备注：`背景与定位`、`分发模块定义`、`关键决定` 引用了代码事实（`core.py` 19 处 `decision.level`、
    `_pixels.py:97-101` 的整段 `inspected`、`migrations.py:688-704` 的 `memory_summaries`、
    `agent_api.py:877-912` 的 A4 执行体），用途是**定位问题**，不是规定实现；
    FR / SC / 实体均为行为与产物层面。
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders
  - 备注：术语内嵌于 Key Entities；判据 DI 用"要不要改分发"一句可对外解释的话表述。
- [x] All mandatory sections completed

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain
  - 备注：不确定项已按合理默认落定，并登记在 `Assumptions` 与 `design.md §22`（7 条待拍板）。
- [x] Requirements are testable and unambiguous
  - 备注：112 条 FR 均可映射到至少一条 SC 或 `design.md §18` 的实验/反例。
- [x] Success criteria are measurable
- [x] Success criteria are technology-agnostic (no implementation details)
  - 备注：SC-001/013 以"分发模块改动行数 / 用户可见产物零差异"为度量，属过程可验证指标，
    并已指定基线文件，避免"无对象比较"。
- [x] All acceptance scenarios are defined
  - 备注：9 个用户故事共 35 条 Given/When/Then。
- [x] Edge cases are identified
  - 备注：22 条，覆盖抽样被当成已看、跨时（单帧可见 / 外观变化 / 同名目标 / 跨镜头计数）、
    记忆（替换 / 换代 / 并发）、合规（个人信息只原样呈现）、降级（预算 / 能力半接线）。
- [x] Scope is clearly bounded
  - 备注：`范围与边界` 显式列出 7 项"不做"（人脸识别、个人信关联、报告版式、ASR、微调、实时流、跨库）。
- [x] Dependencies and assumptions identified

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria
- [x] User scenarios cover primary flows
  - 备注：追溯（US2）、计量（US3）、多轮复用（US4）、复核（US5）、多视频（US6）、参照（US7）、
    学习（US8）、报告工具（US9）、架构守护（US1）。
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification

## 对抗评审后的复检（v2，逐条关闭）

| 评审项 | 处置 | 状态 |
|---|---|---|
| P0-1 `scan` 整段记"已看"，否定闸门失效 | 六分区 + 三档证据等级 + 措辞与等级一一对应（FR-011/023/102–107、SC-025/026/027、I9） | 关闭 |
| P0-2 计数量由语义层承担（违反 III） | 计数必须绑定测量判据，无判据只给"候选实例（不计数）"（FR-043/044、I10、SC-020） | 关闭 |
| P0-3 参照由统计量输出"异常" | 测量层只给"测量偏离"，"异常"由语义层带原话给出（FR-085/086、SC-007） | 关闭 |
| P0-4 三条现状事实不成立 | 背景与八域表按代码事实重写；P5/P7 阶段说明与工期调整 | 关闭 |
| P0-5 分发模块未定义、FR-004 与 FR-108 互斥 | 新增"分发模块表" + 登记基线 + 待消除清单；FR-004 限"新增规则"；FR-108 限"用户可见产物" | 关闭 |
| P1-1 复核三套词 | 唯一映射表（FR-063、设计 §9.1） | 关闭 |
| P1-2 指纹项数不一致 | 统一七项；分级失效规则（FR-054–056、设计 §8.2/8.3） | 关闭 |
| P1-3 序号锚定缺 id 与映射 | `instance_id` + `ordinal_map`（FR-046/050、设计 §7.1） | 关闭 |
| P1-4 13 原语与 032 冲突 | 先提交 032 修订（FR-111） | 关闭 |
| P1-5 复核上限 vs 100% 复核 | 超出部分不进正文（FR-064、SC-004） | 关闭 |
| P1-6 新结论无三元组落点 | FR-095 要求进正文结论填三元组；032 claim 结构登记为修订项 | 关闭 |
| P1-7 `denied` 词不属 claim 状态 | 合并三态改 `agree/conflict/insufficient_evidence` | 关闭 |
| P1-8 计数去重/拆分会系统性多计 | 规则重写 + 口径必须声明 + 变更走回归（设计 §7.2） | 关闭 |
| P2-1~5 | SC-016 基线、SC-019 否定断言、SC-017 改发布门禁、FR-038 引用 id、FR-058 待回看标记 | 关闭 |

## 跨时推理专项（本规格的特色约束）

- [x] 记忆对象从"摘要"改为"时间线 + 持有关系 + 台账"（D9 / FR-032 / FR-037 / FR-044 / FR-058）
- [x] 目标模板有来源、外观、置信；未命中必须说"未找到"并给检索范围与密度（FR-029/031）
- [x] 交接事件必须引用 id 或说"看不清持有者"，不得编造身份（FR-037/038/042）
- [x] 因果链至少两条解释，禁止单因果硬断（FR-040 / SC-018）
- [x] 肯定性断言必须可点开证据截图；否定性断言必须给检索范围（FR-041 / SC-019）
- [x] 计数必须绑定测量判据 + 实例清单 + 口径 + 漏检条件（FR-043–045 / SC-020/021）
- [x] 时长必须给"至少/最多"与边界不确定性（FR-047 / SC-022）
- [x] 合规：不做人脸识别与身份认定，只做"同一实体 + 外观"（FR-042 / SC-024）
- [x] 抽样覆盖不得支撑否定结论（FR-102–107 / SC-025/026）

## Notes

- Q6（否定门槛）/ Q7（A4 旁路）已于 2026-11-09 拍板 A，见 revisions §八；其余 5 条待拍板项（负记忆默认开关、多视频上限、基线门槛、画面点选、**否定结论密度阈值**、A4 旁路处置）
  不阻塞 `/speckit-plan`；默认值已写进 Assumptions。
- 需先完成两件"前置修订"才能实现：① 032 原语清单 12→13（FR-111）；② 032 claim 结构扩三元组（FR-095）。
- 首值为 provisional 的 SC：SC-003 / SC-005 / SC-016 / SC-018 / SC-023。
  真实素材未跑前不得表述为已达成；跨时场景的素材缺口见 `design.md §18.1`。
- 本轮**未跑任何代码**（仅文档）：`ruff` / `pytest` 无需执行；改动集中在 `specs/033-*` 与
  `docs/upgrade-v2/CLAUDE-CODE-FOR-VIDEO.md`，以及 032 澄清里的一行编号更正。
