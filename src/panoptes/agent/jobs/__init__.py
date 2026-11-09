"""可恢复作业（032）· 勘查不是一次 HTTP 请求。

一次勘查 3–10 分钟，远超单请求可靠边界。作业化带来三件事：
断连不终止、重启从最后一致快照续跑、重复提交不产生两份结论。

进度事件与既有 `agent_run_events` 共用一套模型（`run_id=job_id`），
避免再造一套时间线。
"""

from __future__ import annotations

__all__ = ["JOB_SCHEMA"]

JOB_SCHEMA = "investigation.job@1"
