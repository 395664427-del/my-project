# 043 领域技能认证清单 / Domain-skill certification checklist

**版本 / Version**: `043-domain-certification@1`  
**实现 / Implementation**: `src/panoptes/capabilities/certification.py`  
**适用 / Applies to**: T145 交通报告候选、T148 非交通时序关系 draft 及后续领域技能。  
**当前结论 / Current decision**: `candidate / BLOCKED`；没有任何技能由本文件或机制测试授予 `certified`。

## 1. 不可绕过的认证原则 / Non-negotiable rule

1. `certified` 只能由 `evaluate_certification()` 根据 **真实 T147/T159 执行证据**派生；调用者不能传入目标状态，也没有单独写入 certified 的 helper。
2. `certified` may only be derived by `evaluate_certification()` from **real T147/T159 execution evidence**. Callers cannot supply a desired state and no helper directly writes certified.
3. `mechanism_test`、fixture、synthetic、demo、单次演示、文档、manifest、任务勾选、测试数量、模型自报置信度和平台自产报告均不是独立质量证据；即使七项字段齐全也保持 `candidate / BLOCKED`。
4. Mechanism tests, fixtures, synthetic data, demos, single demonstrations, documents, manifests, task checkmarks, test counts, model-reported confidence and platform-generated reports are not independent quality evidence. Even a complete seven-item shape remains `candidate / BLOCKED`.
5. 本文件定义验收要求，不证明要求已经满足。T148 在真实 G2 前只能保留声明式 Pack、draft Provider manifest 和独立评测配置，不能形成新行业能力承诺。
6. This document defines acceptance requirements and does not satisfy them. Before real G2, T148 remains a declarative Pack, draft Provider manifest and independent evaluation configuration, with no new-domain capability claim.

## 2. 七项硬门 / Seven hard requirements

| 要求 / Requirement | 必须真实核验的内容 / Required real evidence | 当前真实 Gate / Current real gate |
|---|---|---|
| `independent_gt` | 原始媒体独立人工标注；`origin=human_raw_media`、`system_output_seen=false`、冻结数据集、至少两名标注者与 adjudication；按 `source_group_id` 整簇切分，源/近重复泄漏为 0；保存正负与 unknown 对照、实际源帧和边界不确定性。 / Independent raw-media human annotation, frozen data, ≥2 annotators and adjudication, system-output blind, whole-source-group splits, zero source/near-duplicate leakage, positive/negative/unknown controls, actual source frames and boundary uncertainty. | **MISSING / NOT_RUN** |
| `simple_baselines` | 七类基线全部保留：`single_frame`、`uniform_frames`、`fixed_window_pipeline`、`dense_full_clip`、`no_memory`、`no_index`、`no_verifier`；同模型快照、同题面、同预算策略，fresh 不用 `no_memory`，真实 Provider 另组；保存最强 fresh 基线、逐例配对结果和 source-group 聚类 CI，以及 SC-003/008/009/020 等价通过报告。简单基线获胜不得删除。 / All seven baselines, same model/question/budget, no fresh `no_memory`, separate real Provider, strongest fresh baseline, paired raw results, clustered CI and equivalent SC-003/008/009/020 passes. Preserve simple-baseline wins. | **MISSING / NOT_RUN** |
| `bilingual` | 中文与英文产物同源、字段/状态/理由/错误/限制完整；双语审查覆盖率为 1.0 且通过。机器翻译文本存在不等于人审通过。 / Same-source Chinese and English artifacts covering every field/status/reason/error/limitation, with a passed 100% bilingual review. Mere translated text is not a passed review. | **MISSING / NOT_RUN** |
| `human_review` | 独立复核者实际读取相关像素/片段及原始轨迹、测量、OCR/ASR/模型原话；保存 reviewer id、实际 content reads、逐层裁决和 review record。文本复核、同模型同上下文二次回答不算独立人审。 / Independent reviewer actually reads pixels/clips and raw tracks/measurements/OCR/ASR/model quotes, with reviewer id, content reads, facet verdicts and review record. Text-only or same-model/context review is not independent human review. | **MISSING / NOT_RUN** |
| `canary` | 限定真实 cohort 的灰度记录、同素材用户结果/工具事件/证据/覆盖/交付/成本 parity、失败与降级、灰度批准和可回滚状态；不得把机制测试当灰度。 / Real restricted-cohort canary, same-media user/tool/evidence/coverage/delivery/cost parity, failures/degradations, approval and rollback readiness. Mechanism tests are not canary evidence. | **NOT_RUN；本轮不执行 cutover** |
| `rollback` | 版本化回滚方案与真实演练记录；代码 revert + 可逆加法迁移，保留既有证据和修订链，恢复唯一执行器，不靠长期双引擎开关；记录恢复后 parity。 / Versioned rollback plan and real drill, code revert plus reversible additive migration, preserved evidence/revisions, restored single executor, no permanent dual-engine switch, and post-rollback parity. | **NOT_RUN** |
| `evidence_inventory` | 清单逐项覆盖全部被接受证据的 `evidence_id/artifact_ref/sha256`，无缺项/重复/摘要不一致；另含冻结数据/协议/阈值/模型/提示词/工具/代码配置 hash、原始逐例 predictions、失败、成本、人审、灰度、回滚和统计区间。未知写 null，不写 0。 / Exact inventory of every accepted evidence id/reference/digest with no omission, duplicate or mismatch, plus data/protocol/threshold/model/prompt/tool/code hashes, raw predictions, failures, costs, reviews, canary, rollback and intervals. Unknown is null, never zero. | **MISSING** |

任一要求缺失、 rejected 或未通过，`missing_requirements` 保留该项，最终为 `candidate / BLOCKED`。只有七项均为 `passed` 且证据清单闭合时才可能派生 `certified`；本模块不执行灰度或 cutover。

If any requirement is missing, rejected or unpassed, it remains in `missing_requirements` and the decision is `candidate / BLOCKED`. `certified` is possible only when all seven pass and the inventory closes. This module performs no canary or cutover.

## 3. 真实证据记录最小形状 / Minimum real-evidence record

每条证据至少提供 / Every evidence record supplies:

```json
{
  "evidence_id": "ev_unique",
  "requirement": "independent_gt",
  "task_id": "T159",
  "source": "real_execution",
  "run_ref": "var/eval/<domain>/<real-run>/run.json",
  "artifact_ref": "var/eval/<domain>/<real-run>/artifact.json",
  "sha256": "<64-hex-digest>",
  "status": "passed",
  "details": {"...": "requirement-specific real acceptance facts"}
}
```

- `task_id` 只允许 `T147` 或 `T159`；`source=real_t147` 必须配 T147，`source=real_t159` 必须配 T159。
- `task_id` must be T147 or T159; `real_t147` requires T147 and `real_t159` requires T159.
- T147 证据用于证明本清单所要求的真实验收资产已存在；T159 证据用于冻结独立内容复核、逐例分类、pass@1/pass@3/pass^3、label macro-F1、matched/coverage-adjusted IoU、边界 MAE/p95、活动/结果分面、unsupported claims、risk–coverage、source-group CI 与 go/no-go。v1/v2 不混报。
- T147 evidence proves the required real acceptance assets exist. T159 evidence supplies frozen independent content review, per-case classes, pass@1/pass@3/pass^3, label macro-F1, matched/coverage-adjusted IoU, boundary MAE/p95, activity/outcome facets, unsupported claims, risk–coverage, source-group CI and go/no-go. v1/v2 are never mixed.
- `evidence_inventory` 的 `entries[]` 必须与所有已被接受的其他证据逐项一致，包括 artifact ref 与摘要；不能用自写“完整”声明替代闭合校验。
- `evidence_inventory.entries[]` must exactly match every other accepted evidence item, including artifact reference and digest; a self-declared “complete” label cannot replace closure validation.

## 4. 交通报告候选（T145） / Traffic report candidate

- `skills/traffic_report/` 只是候选包装，复用 `compound.pipeline.p0_p6`，不新增第六族 descriptor。P0–P6 的实际内部步骤必须经 `CompoundSkillExecutor` 进入同一 041 Trace，子证据/覆盖/成本只回写一次。
- `skills/traffic_report/` is only a candidate wrapper around `compound.pipeline.p0_p6`, not a sixth family. Actual P0–P6 children must use `CompoundSkillExecutor` and the same 041 Trace, with child evidence/coverage/cost written once.
- 本轮机制测试只证明候选复用与 Trace 嵌套。既有事件、测量、报告、工具事件、覆盖、交付物和成本 parity **未运行**，不得写“零差异”。
- This round's mechanism tests only prove candidate reuse and Trace nesting. Existing event, measurement, report, tool-event, coverage, delivery and cost parity is **NOT_RUN**; zero difference is not claimed.
- 认证状态由独立证据决定，而不是由 `manifest.json`、候选描述符或测试通过决定。
- Certification is determined by independent evidence, never by `manifest.json`, a candidate descriptor or passing tests.

## 5. 非交通时序关系试点（T148） / Non-traffic temporal-relation pilot

- `skills/temporal_relation_pilot/pack.json` 仅声明领域知识、SOP、判据、模板和评测引用；可组合既有 `scan/focus/track/measure`，真实关系任务需要 `video.interaction.measure`。
- The pilot Pack contains only declarative knowledge, SOP, criteria, templates and evaluation references. It composes existing `scan/focus/track/measure`; the real relation task requires `video.interaction.measure`.
- `provider.json` 是符合 043 ABI 的真实 manifest 形状，但 `artifact_ref=not-deployed://...`、状态 `draft`、健康 `unavailable`、许可/签名/质量门 pending。它不是部署实现，不得进入 production、certified 或受控简单基线。
- `provider.json` has the real 043 ABI manifest shape but uses `artifact_ref=not-deployed://...`, `draft`, `unavailable` health and pending license/signature/quality. It is not a deployed implementation and cannot enter production, certified use or controlled simple baselines.
- 未部署真实 Provider 时，包组合和目录投影分别返回 `capability_gap` / `provider_not_active`；这不是“未发生”或“未检出”。
- Without a deployed real Provider, pack composition and directory projection return `capability_gap` / `provider_not_active`; this never means absent or not detected.
- `domain-pilot/evaluation.json` 明确独立 GT=MISSING、case_count=0、results=NOT_RUN、certification_eligible=false。没有新 pipeline、Planner、Run Store、执行循环或生产入口。
- `domain-pilot/evaluation.json` explicitly records independent GT=MISSING, case_count=0, results=NOT_RUN and certification_eligible=false. No pipeline, Planner, run store, execution loop or production entrypoint is added.

<a id="rollback"></a>
## 6. 回滚方案模板 / Rollback plan template

真实灰度前，每个候选必须单独填写并演练 / Before any real canary, each candidate must complete and drill:

1. **冻结版本**：候选 manifest、Provider、Pack、模型/提示词/工具/判据、数据/协议/阈值、代码和配置 hash；确定上一个已知良好版本。
2. **Frozen versions**: candidate, Provider, Pack, model/prompt/tool/criteria, data/protocol/thresholds, code/config hashes and the last known-good version.
3. **触发条件**：独立质量门失败、专用 parity 非零差异、安全/隔离问题、成本异常或人审否决；触发后停止新调用并保留迟到隔离。
4. **Triggers**: independent quality failure, nonzero specialized parity difference, security/isolation issue, cost anomaly or human rejection. Stop new calls and retain late-result isolation.
5. **恢复动作**：撤回候选/Provider，代码 revert 到最后良好版本，执行可逆加法迁移回滚，恢复唯一执行器；不得删除历史证据、修订、成本或失败记录。
6. **Recovery**: withdraw candidate/Provider, revert code, apply reversible additive-migration rollback and restore the single executor. Never delete historical evidence, revisions, costs or failures.
7. **恢复后核验**：同素材重跑专用 parity 和安全门，保存 drill ref、操作者、时间、前后版本、差异与未解决项；没有真实 drill ref 时本项永远不是 passed。
8. **Post-recovery verification**: rerun same-media specialized parity and security gates; retain drill ref, actor, time, before/after versions, differences and unresolved items. Without a real drill ref, this requirement is never passed.

## 7. 当前 Gate 记录（非 validation 替代品） / Current gates (not a validation substitute)

| Gate | 本轮实际状态 / Actual status in this scoped offline round |
|---|---|
| T145 候选复用与内部 041 Trace 机制 | 由 `tests/unit/session/test_domain_pilot.py` 离线验证；不是真实交通 parity。 |
| T147 缺证据/机制证据不认证 | 由同一测试文件离线验证；没有真实 T147/T159 证据输入，因此保持 candidate。 |
| T148 Pack 组合、draft Provider、capability_gap、零循环/Planner 指纹变化 | 由同一测试文件离线验证；无真实 Provider 调用、无独立 GT、无质量结果。 |
| T159 独立质量、内容复核与 go/no-go | **NOT_RUN / BLOCKED**，本轮不生成成绩或 certified。 |
| T005 当前同指纹 REAL_RUN / 生产 cutover | **BLOCKED / NOT_RUN**，不在本轮范围。 |

最终命令退出码与测试数量以本轮 shell 记录为准；本文件不预写 pytest/ruff 成绩，也不替代 `validation.md` 的真实 Gate 汇总。
