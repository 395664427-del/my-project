# 043 首批 20 例独立双标试点登记 / Pilot-20 Dual-Annotation Registry

> **当前真实状态：`status=blocked`（`awaiting_licensed_media_and_human_dual_annotation`）**。
> **Truthful current status: `status=blocked` (`awaiting_licensed_media_and_human_dual_annotation`).**

## 1. 范围与诚实边界 / Scope & Honesty Boundary

- 本目录登记的是 [annotation-protocol.md](../annotation-protocol.md)（`043-annotation-protocol@2`）首批 20 例独立双标试点的预注册配额与切分槽位（`dev=10`, `test=10`，四类各 `5` 例，`source_group_id` 在 dev/test 间严格不相交）。
- This directory registers the pre-registered slots and split assignments for the first 20-case independent dual-annotation pilot (`dev=10`, `test=10`, 5 cases per task type, strictly disjoint `source_group_id`s across dev/test).
- **尚未采集外部授权原始媒体，也尚未开展人工双标/adjudication**；因此全部 20 条记录均显式保持 `status="blocked"`、`gold_origin="human_raw_media"`、`system_output_seen=false`、`annotator_a=null`、`annotator_b=null`、`adjudicator=null`。
- **No licensed external raw media has been acquired and no human dual annotation has run yet.** Every record remains explicitly `status="blocked"`, `gold_origin="human_raw_media"`, `system_output_seen=false`, with null annotator/adjudicator references.
- **绝对禁止**：不得用合成视频、平台报告、历史 `task_id` 或模型输出回填本表（见宪法 V / 043 FR-001–FR-004）。
- **Strictly prohibited**: Never backfill these slots with synthetic footage, platform reports, historical `task_id`s, or model predictions.

## 2. 配额结构 / Quota Composition (`pilot-20-intake.jsonl`)

| 任务类型 / Task Type | dev | test | 合计 | 多段 / 反例要求 / Special Quota |
|---|---:|---:|---:|---|
| `temporal_state` | 3 | 2 | 5 | dev ≥2、test ≥2 例需 ≥2 状态转换 / ≥3 时间段 (`multi_segment_required=true`) |
| `object_relation` | 2 | 3 | 5 | 全量独立双标，记录匿名实体与交接/持有前后状态窗 |
| `repeat_attribution` | 2 | 3 | 5 | 全量独立双标，分离 activity/outcome 与行为者 |
| `adversarial` | 3 | 2 | 5 | 覆盖五类动作/结果混淆标签，禁止 appearance/contact/afterstate 越界 |
| **合计 / Total** | **10** | **10** | **20** | **100% 强制双标 + 独立 adjudicator (`double_annotation_required=true`)** |
