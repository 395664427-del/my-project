# Implementation Plan: 052 勘查工具链可靠性修复

**Branch**: `052-investigation-tool-reliability` | **Date**: 2026-11-20 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/052-investigation-tool-reliability/spec.md`

## Summary

修复统一勘查会话链路中 8 项已实证生效的缺陷（D1–D8，见 spec 背景表），恢复三件事：长视频分段粗扫与持续取证能落账（D1 引用去重、D2 全量快照剥离——违宪 XI 的落实）；复核判定不被措辞漂移与同模型标注误杀（D3 归一扩词+逐 aspect 容错、D5 basis 三值+独立性光谱、D6 词边界）；完成门与事件词/重试的诚实收口（D4 区间合并、D7 fail-closed、D8 词表+单次重试）。技术方案见 [research.md](research.md) R1–R8（每条含决策、证据、被否决备选）；数据面只有持久化枚举只增不删（[data-model.md](data-model.md)）。零迁移槽、041 schema 冻结、无第二账本、无第二执行器。

> **范围修订（2026-11-20 17:30/17:35，务必先读 spec.md 同名节）**：D2（R2）与 D5（R5）**已移交 051/DSH 承接，本 spec 不再实现，仅保留验证判据（T019/T020）**——research.md 中 R2/R5 保留为决策记录，不作为实现指令。17:35 增补采纳外部 handoff：FR-012 重入墙钟缩放（T027）、FR-013 纯文本早退兜底（T028）、T009 差集法、T003 全链路验收、T015 模板区剥离。W1-A3（VWM 重写）/W1-B2 剩余项/W1-B3/Track C/Wave 2-3 归后续 spec，不在本 plan。

## Technical Context

**Language/Version**: Python 3.11+（后端）；前端零构建（本 spec 无前端改动预期）

**Primary Dependencies**: 既有栈不动——FastAPI、openjiuwen ReAct SDK、jsonschema（041 TraceEvent 校验）、pytest

**Storage**: 既有 SQLite/对象存储；**零新增迁移槽**（复用 V30/V31；`investigation_evidence_edges`/`investigation_findings` 结构不变，仅持久化枚举追加）

**Testing**: `pytest tests/unit tests/contract -q`；`ruff check src tests`（本机 .venv 无 ruff，以 pytest 为最低门）；i18n `check_i18n.py` missing=0；架构门禁 `scripts/check_session_architecture.py --check --tree WORKTREE`；033 分发指纹 `scripts/dispatch_fingerprint.py --check`（必须不变）；真实回归复用 051 SC-006 脚本（3 样片前后对照）

**Target Platform**: macOS 本机开发 + docker compose 部署（不变）

**Project Type**: web-service（平台后端 + agent 引擎子进程）

**Performance Goals**: SC-001/002——30 分钟地铁重跑 `invalid_trace_event`=0、`canonical_bytes` 拒绝 0（对照基线 76 次）；无新增运行时开销（去重与剥离均为 O(n) 一次遍历）

**Constraints**: 041 TraceEvent schema 冻结；`loop/dispatch.py` 分发指纹不变；`handle_turn` if 分支数不增（宪法 X 评审先例）；单次网关载荷 ≤7MB 红线不触碰（本 spec 不改帧数/拼版）

**Scale/Scope**: 改动 11 个源文件 + 新增约 6 个测试文件；全部为局部修复，无新模块（唯一新语义：`same_model_isolated_context` / `isolated_review` 两个枚举值）

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 结论 | 说明 |
|---|---|---|
| I 证据链优先 | ✅ 强化 | D1/D2 使证据能真正落账（当前被轨迹层拒绝=证据丢失）；三元组语义零改动 |
| II 免费信号先行 | ✅ 不涉及 | 无 L0/管线改动 |
| III 分层模型 | ✅ 不涉及 | 不引入新模型；复核仍是语义层调用；测量/语义边界不动 |
| IV 双语完备 | ✅ | 预计无新增用户可见字符串（内部枚举/词表/重试）；FR-010 保留门禁（i18n missing=0 必跑） |
| V 诚实降级 | ✅ 核心受益方 | D3 未识别词仍 unreviewed（不猜测）、partially→undecidable；D5 不伪造独立性（新 basis 如实标注 weaker 并在产物可见）；D7 完成门不再假 answered；D8 重试失败仍如实 vision_failed。**无任何诚实门放宽** |
| VI 对照组与回归 | ✅ | FR-011：词表/判定口径变更附 051 SC-006 三样片前后对照；提示词本体不改（窗口自适应属 053） |
| VII 场景包边界 | ⚠️ 登记 | EVENT_TERMS 在平台层既有位置补词（question_facts.py），未新增管线领域逻辑；"事件词外置进包"属后续范式 spec（spec Assumptions 已声明）。Complexity Tracking 登记 |
| VIII 凭证纪律 | ✅ 不涉及 | 无密钥/凭证改动 |
| IX 不以内部阶段拒绝 | ✅ | 无档位闸门新增；D5 使 effort 严格度投影（049 四维之一）真正接线 |
| X 决策权归属 | ✅ | 不改执行循环/分发/计划生成；`_session_contract` 读 effort 投影属"投影而非选择"的落实；dispatch 指纹必须不变（门禁任务单列） |
| XI 记忆与时间线 | ✅ 核心受益方 | D2 正是 XI「禁止全量快照内嵌」的落实；增量 delta 通道语义不变 |
| XII 轨迹单一事实源 | ✅ | 净化在写入侧、schema 冻结、无第二账本；覆盖重建仅凭轨迹事件（R2 校验点进 tasks） |

**Post-Phase-1 复核**: 设计产物（research R1–R8 / data-model）未引入上述表格之外的宪法接触面；D5 的语义修订按 spec Assumptions 走架构 baseline 显式评审，否决则独立降级。

## Project Structure

### Documentation (this feature)

```text
specs/052-investigation-tool-reliability/
├── spec.md              # 规格（8 故事 / FR-001..011 / SC-001..007）
├── plan.md              # 本文件
├── research.md          # Phase 0：R1–R8 决策与证据
├── data-model.md        # Phase 1：持久化枚举扩充（basis/status）与不变式
├── quickstart.md        # Phase 1：验证指南
├── checklists/          # 规格质量自检
└── tasks.md             # $speckit-tasks 产出（本命令不创建）
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── agent_runtime.py          # R2: _session_outcome 剥离 coverage_cube
│   │                              # R8: 观察调用 retries 0→1
│   ├── core.py                    # R5: _session_contract 读 effort 投影
│   │                              # R6: _infer_session_claim_types 词形收敛
│   ├── roles/verifier.py          # R3: _JUDGE_ALIASES 扩词
│   ├── loop/question_facts.py     # R8: EVENT_TERMS 补词（zh/en 同批）
│   ├── scene_guard.py             # R8: probe retries 0→1
│   ├── harness/rails/planning_rail.py  # R4: inspected_ranges 合并后判定
│   └── session/
│       ├── invocation.py          # R1: 信封工件引用去重
│       ├── verify.py              # R3: 逐 aspect 容错；basis 枚举同步
│       ├── independence.py        # R5: isolated_review 光谱 + basis 枚举
│       └── runtime.py             # R5: basis/context_hash 如实标注
│                                  # R7: 完成门 fail-closed
└── eval/investigation/review.py   # R5: independent_ok 光谱判定

tests/unit/                        # 新增：test_artifact_refs_dedupe_052.py
                                   #       test_coverage_cube_strip_052.py
                                   #       test_judge_alias_tolerance_052.py
                                   #       test_planning_gap_merge_052.py（或并入 test_harness_rails.py）
                                   #       test_same_model_review_052.py
                                   #       test_claim_type_wording_052.py
                                   #       test_event_terms_retry_052.py
tests/unit/session/test_stop_policy.py   # 既有：R7 场景追加
```

**Structure Decision**: 单项目结构（仓库既有布局），无新顶层目录、无新包；改动全部落在既有模块的既有函数内。**不设 contracts/ 目录**：本 spec 无外部接口变更（041 schema 冻结、无新端点、无 CLI 变更），持久化枚举扩充已在 data-model.md §1–2 登记。

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| D5 语义修订：`isolated_review` 计入独立性下限（V 的保守口径 2026-11-17 曾判 same_model 不可独立） | 单模型档案下 answered 数学不可达，且现标注与事实不符（隔离复核被标 same_context）；"隔离上下文+独立提示词+真实重看像素"是真实发生的复核，抹掉它不是诚实而是信息丢弃 | 方案 B（只修标注、不解锁）不解除死锁，用户可见现象不变；方案 A（等同 independent）抹平光谱不诚实。选定光谱方案 C，产物继续暴露 basis 供人工判断；**架构 baseline 显式评审否决则本项独立降级出 spec** |
| EVENT_TERMS 在平台层扩词（VII 红线"领域词汇进 packs"的张力） | 词表已在平台层既有位置（question_facts.py），本轮只补公共安全通用同义词，不新增管线/提示词领域逻辑；重构外置属范式级改造 | 为 11 个通用词新建场景包机制：收益不成比例，且"开放探索判定"是平台行为不是领域包行为（已登记为 053 候选重构项） |
