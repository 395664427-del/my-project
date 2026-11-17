# InvestigationSession 包边界 / Package boundary

**状态 / Status：043 G0/T006 最小骨架，未实现运行时。**

本包预留给统一调查会话的门面、TaskContract 与 WorkingSet。它必须复用现有唯一模型主导执行循环，并只引用 041 的追加式 Trace；**不是第二执行器、第二 Planner、run store 或第二事实账本**。

This package is reserved for the unified investigation facade, task contract, and working state. It must reuse the single model-led execution loop and refer to the 041 append-only Trace. It is **not** a second executor, planner, run store, or trace of record.

本阶段只有包说明，没有 `runtime.py`、`service.py`、`store.py`，也没有导入副作用或模型调用。后续实现必须遵守 043 spec/plan 的任务顺序。

This G0 change intentionally contains no runtime, service, or store implementation, no import side effects, and no model calls.
