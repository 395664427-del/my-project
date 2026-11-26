"""勘查循环内核（032）· AnalystLoop。

与既有 `agent_runtime.py`（ReAct）和 `reasoning/controller.py`（代码驱动打分器）
的区别只有一条：**谁决定下一步看哪里**。这里由模型决定，代码只负责执行、
记账、判定和收尾。

设计约束（见 `docs/upgrade-v2/RUNTIME-MODEL.md` 与 `specs/032/spec.md`）：

- 只有一个可变对象 `InvestigationState`；
- 每次循环只发生五个转移：决定 / 执行 / 并入 / 判定 / 作答；
- 执行是唯一外部 I/O，其余四步是纯函数；
- 六条不变量在每次并入后校验，违反即回滚重试一次，再失败则终止。

本包不直接依赖平台 DB 或 HTTP：持久化由 `store.py` 注入，接入在
`platform/investigations_api.py`。
"""

from __future__ import annotations

__all__ = ["STATE_SCHEMA", "PHASE"]

#: 第一版内核的阶段标记；影子模式与灰度据此判断能力是否就绪。
PHASE = "032-b"
STATE_SCHEMA = "investigation.state@1"
