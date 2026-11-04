# Specification Quality Checklist: 在线视频运行时（Live Video Runtime）

**Purpose**: Validate specification completeness and quality before proceeding to planning
**Created**: 2026-10-31
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation details (languages, frameworks, APIs)
      —— 例外：§术语与口径 里的 L0–L4 是既有平台概念（宪法已定义），不是新实现约束
- [x] Focused on user value and business needs
- [x] Written for non-technical stakeholders（用户故事面向值班员/运维/管理者）
- [x] All mandatory sections completed（User Scenarios / Requirements / Success Criteria）

## Requirement Completeness

- [x] No `[NEEDS CLARIFICATION]` markers remain **in requirements**
      —— 但见 §Clarifications：4 个口径仍待用户拍板，已显式登记，未写成假设
- [x] Requirements are testable and unambiguous
- [ ] Success criteria are measurable **and calibrated**
      —— 部分阈值仍是建议值（SC-002 首警 p95、SC-004 带宽、SC-010 路数/资源），
      需 `E1`（4 路 RTSP 压测）与 `E2`（自拍 30 段测 FA/24h）回填后才能作为发布门禁
- [x] Success criteria are technology-agnostic（只写可观测结果，不写框架）
- [x] All acceptance scenarios are defined（US1–US6 各有 Given/When/Then）
- [x] Edge cases are identified（9 类：鉴权失效/重复登记/时钟回拨/磁盘满/分辨率突变/大目标量/并发确认/中心不可达/VLM 空回答）
- [x] Scope is clearly bounded（In/Out 两节 + Out of Scope 末尾复述）
- [x] Dependencies and assumptions identified（含"宪法 Principle III 修订"这一硬前置）

## Requirement Consistency

- [x] 事件必须有证据三元组或 `verification-failed`（FR-016）与 SC-006 一致
- [x] 覆盖声明（FR-019）与 SC-007 一致
- [x] 降级（FR-035/036/037）与 SC-008 一致
- [x] 去重（FR-017）与 SC-009 一致
- [x] 双语（FR-054/055）与 SC-017 一致
- [x] 许可（FR-057）与 SC-018 一致
- [x] 多租户（FR-030）与 SC-015 一致
- [ ] **编号唯一性**：L0–L4 与 `02`（R1–R3）、第三方报告（S0–S3）已在本规格 §术语 统一；但
      `00`/`07` 尚未全文替换别名 —— 属文档同步项，不阻塞 plan

## Feature Readiness

- [x] All functional requirements have clear acceptance criteria（FR ↔ SC 有映射，见 §宪法对照与 SC 列表）
- [x] User scenarios cover primary flows（接入/告警/断网/相机失效/成本/双 profile）
- [x] Feature meets measurable outcomes defined in Success Criteria
- [x] No implementation details leak into specification（技术选型留给 plan.md）

## 尚未验证的部分（明确列出，避免"看起来完备"）

- [ ] **性能阈值**：SC-002/004/010 未实测，属"建议值"（依据 `06` 工程调研的测算，不是我们的实测）
- [ ] **效果阈值**：SC-021 只要求"可测"，不要求达标；达标线需 `020` 与真实数据
- [ ] **跨机位**：本规格不涉及（`019`），但 SC-005 的补传会影响跨镜时序，需在 `019` 复测
- [ ] **夜间/雨雾**：本规格未设 SC；建议在 `020` 单列"不覆盖/降级"策略
- [ ] **数据**：验收依赖自有/客户数据；当前只有公开 dev 集（UCF-Crime/VIRAT），不能用于验收

## Notes

- 本清单是**评审者**的规格质量评审产物：`[x]` 表示"该质量项已评审通过"，不等于实现完成。
- 任何未勾选项必须在 `plan.md` 的 Technical Context / Unknowns 中显式承接，不得静默忽略。
- 建议在 `$speckit-clarify` 回答 §Clarifications 的 4 个问题后再生成 `plan.md`。
