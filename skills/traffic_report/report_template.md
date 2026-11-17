# 交通事故取证报告（候选） / Traffic forensic report (candidate)

## 范围 / Scope

- 视频与问题 / Video and question: `<source_id, question>`
- 实际覆盖与未看区间 / Actual coverage and unseen ranges: `<coverage>`
- compound capability: `compound.pipeline.p0_p6`

## 初步线索（建议人工复核） / Preliminary leads (human review recommended)

| 匿名实体 / Anonymous entities | 帧区间 / Frame interval | 测量与有效性 / Measurement and validity | 模型原话 / Model quote | 状态 / Status |
|---|---|---|---|---|
| `<entities>` | `<frames>` | `<measurement>` | `<quotes>` | `<confirmed/suspected/unreviewed>` |

## 冲突、失败与局限 / Conflicts, failures and limitations

- 测量—模型冲突 / Measurement–model conflicts: `<conflicts>`
- 未看、失败与能力缺口 / Unseen, failed and capability gaps: `<gaps>`
- 不作责任认定；未检出不等于不存在。 / No liability determination; not detected does not mean absent.

## 参数与成本 / Parameters and actual cost

- P0–P6 实际子调用 / Actual P0–P6 child invocations: `<trace_refs>`
- 模型、CPU、解码、存储与墙钟 / Model, CPU, decode, storage and wall time: `<actual_or_unknown>`

## 认证声明 / Certification declaration

本报告模板不证明独立 GT、简单基线优势、双语质量、人审、灰度、回滚或 parity，也不授予 certified。Only real T147/T159 evidence can change the candidate certification decision.
