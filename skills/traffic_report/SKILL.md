# 交通报告候选复合技能 / Traffic report candidate compound skill

## 边界 / Boundary

- 本技能只复用 `compound.pipeline.p0_p6` 与既有 P0–P6 实现，不新增第六族 descriptor、pipeline、Planner、Run Store 或生产入口。
- This skill only reuses `compound.pipeline.p0_p6` and the existing P0–P6 implementation. It adds no sixth descriptor family, pipeline, Planner, run store or production entrypoint.
- 每个实际内部阶段必须由 `CompoundSkillExecutor` 形成同一 041 Trace 的子调用；计划不等于执行，证据与成本只由子调用回写一次。
- Every actual internal stage must be a child invocation in the same 041 Trace through `CompoundSkillExecutor`; planned is not executed, and child evidence/cost is written once.

## 证据与措辞 / Evidence and wording

- 事件结论继续遵守帧区间、测量值、模型原话三元组；测量与模型冲突并列保留，疑似/未复核不得写成确认。
- Event conclusions still require frame interval, measurement and model quote. Measurement/model conflicts are retained side by side; suspected/unreviewed is never confirmed.
- 失败、未看、未复核与能力缺口必须明示；报告只提供初步线索并建议人工复核，不做责任认定。
- Failures, unseen ranges, unreviewed items and capability gaps are explicit. Reports provide preliminary leads and recommend human review; they do not assign liability.

## 认证状态 / Certification status

当前仅为 **candidate / 候选**。真实事件、测量、报告 parity 尚未由本任务运行；独立 GT、简单基线、双语、人审、灰度、回滚与证据清单必须由真实 T147/T159 证据满足后，认证函数才可能派生 `certified`。单元测试、fixture、单次演示和本文均不能自动认证。

Current status is **candidate**. This task does not run real event/measurement/report parity. Only real T147/T159 evidence for independent GT, simple baselines, bilingual output, human review, canary, rollback and the evidence inventory can derive `certified`. Unit tests, fixtures, single demos and this document cannot auto-certify.
