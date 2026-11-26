# 012 视频深度推理：受控发布门与灰度回滚演练记录（release-drill）

**日期**：2026-10-25
**关联任务**：T200、T205
**实现位置**：`src/panoptes/agent/reasoning/review.py`、`src/panoptes/platform/agent_api.py`
**自动化契约测试**：`tests/contract/test_reasoning_async_api.py`

## 1. 受控发布门规则（FR-091 / SC-045）

`POST /api/agent/improvements/releases` 对提示词（`prompt`）、模型档案（`model`）、策略（`policy`）、场景包（`pack`）、校准（`calibration`）与报告模板（`template`）统一执行硬门禁：

1. 必须提供 `evaluation.frozen_baseline`、`evaluation.candidate_metrics`、`evaluation.critical_slices`、`evaluation.approved_by`、`evaluation.rollback_version`；
2. `evaluation.critical_regression` 必须显式为 `false`；
3. `rollout_percent` 仅允许分阶段灰度档位 `{0, 1, 5, 10, 25, 50, 100}`；
4. 用户反馈（`FeedbackRecord`）仅登记为 `review_status="pending"`，不得直接写入或修改生产配置。

## 2. 演练 1：关键分层回归拒绝上线（Gate Rejection）

- **请求**：`POST /api/agent/improvements/releases`，携带 `{"kind": "prompt", "version": "v2", "rollout_percent": 5, "evaluation": {"critical_regression": true}}`
- **预期与实测结果**：返回 `HTTP 409 Conflict`，错误码 `improvement_release_gate_failed`，数据库不产生上线记录。
- **对应测试**：`tests/contract/test_reasoning_async_api.py::test_snapshot_report_artifact_feedback_and_release`

## 3. 演练 2：5% 灰度上线与异常自动/手动回滚（Canary Rollout & Rollback）

1. **5% 灰度发布**：
   - 请求 `POST /api/agent/improvements/releases`，携带完整 `frozen_baseline`、`candidate_metrics`、`critical_slices`、`approved_by="qa-lead"`、`rollback_version="reasoning.observe@1"`、`critical_regression=false`、`rollout_percent=5`。
   - 结果：`HTTP 201 Created`，`status="canary"`，`active_version="reasoning.observe@2"`，`rollback_version="reasoning.observe@1"`。
2. **灰度异常自动回滚**：
   - 请求 `POST /api/agent/improvements/releases/{release_id}/rollout`，携带 `{"rollout_percent": 25, "canary_metrics": {"anomaly_detected": true}}`（或调用 `POST /api/agent/improvements/releases/{release_id}/rollback`）。
   - 结果：`HTTP 200 OK`，`status="rolled_back"`，`rollout_percent=0`，`active_version` 立即切回 `"reasoning.observe@1"`，并记录 `rollback_reason` 与操作人审计日志。
- **对应测试**：`tests/contract/test_reasoning_async_api.py::test_annotated_frame_artifact_and_observation_frame_endpoint_and_release_drill`

## 4. 真实环境与人工可用性边界声明

- 上述发布门拒绝与灰度回滚演练已通过自动化契约与集成测试验证；
- **未验证**：基于冻结真实长视频评测集（`dr_v1` 完整真实语料）的真实网关候选指标对比，以及 ≥8 名目标用户的可用性盲测（SC-045/SC-046 的真人部分仍标为“未验证”）。
