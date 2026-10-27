# Specification Quality Checklist: 视频深度推理（Video Deep Reasoning）

**Purpose**: Validate specification completeness and quality before implementation
**Created**: 2026-10-23
**Updated**: 2026-10-24
**Feature**: [spec.md](../spec.md)

## Content Quality

- [x] No implementation frameworks, libraries or endpoint details are imposed in the specification
- [x] Focused on user value, evidence trust and measurable outcomes
- [x] User stories and acceptance scenarios are readable by non-technical stakeholders
- [x] All mandatory sections are completed

## Requirement Completeness

- [x] No `[NEEDS CLARIFICATION]` markers remain
- [x] Requirements are testable and unambiguous
- [x] Success criteria are measurable and do not prescribe a framework
- [x] US1–US10 each have an independent test and acceptance scenarios
- [x] Edge cases include insufficient coverage, stale index, decode/model failure, cancellation, similar entities, untrusted video content, custom thresholds, occlusion/track breaks, missing ROI/calibration and artifact versioning
- [x] Scope and explicit non-goals are bounded; architecture is extensible while release claims remain limited to validated domains
- [x] Dependencies and assumptions are identified

## Feature Readiness

- [x] FR-001–FR-098 have observable acceptance behavior and task mappings through T206
- [x] SC-001–SC-050 distinguish deterministic contract gates from real effectiveness targets
- [x] US7 covers immediate acceptance, real progress, confirmation, cancellation, recovery, four linked views, answer versions and user correction
- [x] US8 covers cross-video alignment and spatial reachability without identity conclusions
- [x] US9 covers open goals, versioned AnalysisRule, deterministic count/dwell/ROI measurement, any-horizon execution, typed TaskGraph, capability routing, cause/behavior hypotheses and concrete capability gaps
- [x] US10 covers original-frame-linked EvidenceArtifact, same-source traffic/general reports, reliability warnings, feedback review, controlled release/rollback and target-user journeys
- [x] Road and railway examples reuse US9/US10 rather than adding fixed question intents or a scenario-specific core controller
- [x] Execution, evidence and premise states are independent; `completed + insufficient` is legal
- [x] Candidate anchors, observation provenance, time binding, real sampling and cost reconciliation are explicit
- [x] Strict `gt / 3` boundary semantics, counting scope, measurement uncertainty, observed/inferred/unknown overlays and artifact source authorization are testable
- [x] T3=计数、T4=状态变化、T7=跨视频 remain the authoritative evaluation-tag semantics; untyped/multi-label requests and legacy read mapping are explicit
- [x] Model confidence is not presented as probability without frozen-holdout calibration; retrieval/fusion, step, timing and Pareto evaluations are required
- [x] The degradation chain follows Constitution V: reduce sampling density → merge/expand windows to reduce calls → skip optional continuous validation/review

## Reality Boundary

- [x] The status says design complete with remediation pending, not implemented or production ready
- [x] Fixture and deterministic-stub results are not presented as real model accuracy
- [x] The current `dr_v1` draft is not treated as a frozen real evaluation set
- [x] Real gateway, real 30–60 minute video, fast/strong and same-budget baselines, ablations, calibration, step metrics, staged latency, Pareto and cost evidence remain explicit release gates
- [x] Road and railway real-media sets (at least 10 videos each), artifact provenance, cause/behavior evidence rubrics, traffic and non-traffic report quality, release/rollback drills and at least 8 target users remain unverified release evidence, not documentation completions
- [x] Existing v1 contracts and historical RunRecords must remain readable and must not be rewritten for convenience

## Notes

- `Observation/Claim/Citation`、`RunRecord`、`gt_v2`、状态枚举和契约版本是既有领域/审计术语；规格未指定新的语言、框架、存储产品或传输协议。
- FR 与 SC 的完成不由文档勾选证明。`tasks.md` 只追踪交付，`validation.md` 必须记录每项真实结果或“未验证”。
- 三组 P1 重点已同时覆盖：证据/时间有效性（US1/US2）、开放推理与大小模型协同（US9）、真实可用且可干预的旅程（US7）。故事编号不代表优先级。
- 2026-10-24 复查未发现 `[NEEDS CLARIFICATION]`；待标定参数已列入 research 的实测项，不构成需求歧义。
