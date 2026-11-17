# InvestigationSession 包边界 / Package boundary

**状态 / Status（2026-11-17 实装对齐）**：`InvestigationSession` 门面、`SessionRuntimeAdapter` 单一模型主导 ReAct 执行核、`WorkingSet` / `CoverageCube` / `EvidenceGraph` / `StopPolicy`、四层内容复核裁决（`review_adjudication` / `verify`）、增量编目与多源/音频工具带已落地并接入默认会话主路径；Trace 唯一事实源仍写入 `041` (`agent/run_events.py`)。其余未勾项（如 `EntityRegistry` 接进 `WorkingSet`、旧评测退役、真实网关与独立 GT 验收）仍按 `specs/043-unified-investigation-session/tasks.md` 状态推进。

本包承担统一调查会话的对外门面、任务契约、`WorkingSet` 状态机与证据/停止/复核执行核。它严格复用唯一执行循环并引用 `041` 追加式 Trace；**不是第二套并行执行器、第二 Planner、独立 run store 或独立事件账本**。

This package implements the unified investigation facade, task contracts, `WorkingSet` state transitions, and the single model-led execution runtime (`SessionRuntimeAdapter`), writing all execution events strictly to the `041` append-only trace (`panoptes.agent.run_events`). It is **not** a second executor, planner, run store, or parallel event ledger.

## 模块职责 / Module Inventory

- `service.py`、`store.py`、`state.py`、`contracts.py`、`errors.py`：会话生命周期、`WorkingSet` CAS 与 SQLite/PostgreSQL 状态持久化（V30）
- `runtime.py`、`invocation.py`、`progress.py`、`stop.py`：唯一 ReAct 适配器、`ToolDescriptor` / `PlanRequest` 封装、动作证据增益与强制 `StopPolicy`
- `graph_builder.py`、`review_adjudication.py`、`verify.py`、`independence.py`：每轮 `Observation → Citation → Claim → Verification` 组装与四层独立内容复核
- `budget.py`、`budget_review.py`、`reuse.py`、`incremental.py`、`build.py`：会话预算、按 `EvidencePolicy` 过滤的增量复用（Visual `indexed` 不得抵消语义缺口）与长视频分段构建
- `question_tools.py`、`hypothesis_tools.py`、`entity_tools.py`、`object_tools.py`、`audio_tools.py`、`actions.py`、`boundaries.py`、`segmentation.py`、`multisource.py`、`compound.py`、`delivery.py`、`migrate.py`：子目标/假设/实体工具、`SourceFrameLocator` 动作与边界、多源协同与交付投影
