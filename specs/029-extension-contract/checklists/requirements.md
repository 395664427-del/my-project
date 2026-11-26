# Specification Quality Checklist: 统一扩展契约与能力目录

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-11-04
**Feature**: [spec.md](../spec.md)
**Validation run**: v2（`/speckit-analyze` 首轮修订后复跑）

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
      — *受控说明*：`背景与问题` 表保留了 `src/panoptes/...` 路径作为**问题证据**（三套机制并存的事实来源），
      不属于需求；FR/SC 正文只描述行为与可观测结果。仓库既有 25 个 spec 均采用此写法，属项目约定。
- [x] Focused on user value and business needs（US1 交付门槛 / US3 售前可用 / US4 法务可用）
- [x] Written for non-technical stakeholders
      — *受控说明*：本平台规格面向「产品 + 工程」双读者；术语表已将三个旧叫法收敛为四个固定词。
- [x] All mandatory sections completed（User Scenarios / Requirements / Success Criteria）

## Requirement Completeness

- [x] No [NEEDS CLARIFICATION] markers remain（0 个）
- [x] Requirements are testable and unambiguous
      — 首轮 3 处含糊已修：FR-012（软移除语义）、FR-018（不可用原因与替代候选）、FR-020（结构化输出形态）
- [x] Success criteria are measurable（SC-001…SC-009 均为可断言量）
- [x] Success criteria are technology-agnostic
      — SC-005 已移除 `importlib.import_module` 实现细节，改为「绕过唯一入口直接解析包」的白名单断言
- [x] All acceptance scenarios are defined（5 个故事，共 18 条 AC）
- [x] Edge cases are identified（14 条）
- [x] Scope is clearly bounded（不新增视频理解能力；定价/成本对账/能力回收显式排除）
- [x] Dependencies and assumptions identified（7 条 Assumptions 含「外部包只声明式」）

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria（30 条 FR，每条映射至少 1 条 AC 或 Edge Case）
- [x] User scenarios cover primary flows（US1/US2 为 MVP，US3/US4/US5 可独立交付）
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification（见上方两条受控说明）

## Constitution Alignment（本项目附加项）

- [x] 原则 I 证据链：FR-015 要求 measured 五要素
- [x] 原则 II 免费信号：FR-028（v2 新增，首轮缺口 C1）
- [x] 原则 III 测量/语义：FR-027（v2 新增，首轮缺口 C1）
- [x] 原则 IV 双语：FR-004 / FR-017 / FR-024
- [x] 原则 IX 不以档位拒绝：FR-029（v2 新增，首轮缺口 M5）
- [x] 诚实降级：FR-016 / FR-018

## Notes

- 首轮 2 个 CRITICAL（C1 宪法载体未进 spec、C2 幂等与 schema 必需字段矛盾）已在 v2 关闭。
- 残留（不阻塞 `/speckit-plan`，需在下一轮 spec 处理）：
  1. **③ 扩展注册被 deprecated 后的替代物未定义**：FR-006 要求 `extensions.py` 返回 deprecated，
     但 spec 未说明算法/规则/报告片段/UI 组件这类 `extension` 在收敛后归到 pack 的哪个 `kind`。
     建议下一版在术语表后补一节「extension 的去向」。
  2. SC-002 的等价口径已限定为「可观测数据字段」，但「可观测」的具体字段清单仍以枚举给出（5 项），
     若迁移后新增可观测字段需同步该清单。
- 结论：**可进入 `/speckit-plan`**（plan 已按 v2 同步；tasks 已补 T059–T065）。
