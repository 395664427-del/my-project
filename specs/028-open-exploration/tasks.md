# Tasks: 开放问题自主探索（028）

- [x] T001 `_open_exploration` 判定（事件词 + 开放问法/analyze）
- [x] T002 A3/A4 → A2 降档（单视频、非报告）
- [x] T003 A2 内强制 agent_explore，不走 deep 控制器
- [x] T004 提示词规则 13（scan→dense/zoom，≤3 次，结论分级）
- [x] T005 `routing.reason_code=agent_explore`
- [x] T006 单测：开放/非开放/元数据边界 + 提示词
- [x] T007 真实三问：路口/站厅/铁路
- [x] T008 validation + README/AGENTS/Runbook

## 补口（2026-11-02 analyze：G6 + 升档提议 + 取证计划）

- [x] T009 降档判定抽成纯函数 `_should_downgrade_open_exploration`（G6）
- [x] T010 显式更深优先：`requested_ladder=A3/A4` 与「深度分析/全流程/完整报告」不降档（FR-008 / SC-005）
- [x] T011 A2 升档提议：`answer.suggested_next` + `routing.escalation`（FR-009 / SC-006）
- [x] T012 accepted 记录：读上一轮助手消息 payload，`accepted=true` 仅在真走到 A3 时
- [x] T013 ReAct 首轮取证计划 `{complexity, steps}` + 启发式回退 + `chat.plan`（FR-010 / SC-007）
- [x] T014 提示词版本 `assistant@1.1` 进 `run.replay.requires_versions`（011 schema 不动，FR-011）
- [x] T015 单测 8 条 + 集成 3 条；ruff / unit / contract 全绿（见 validation §5）
- [ ] T016 G1 测量-观察冲突口径写进 FR（未做，下一轮）
- [ ] T017 G2 A2 取证环的 L0 口径声明（未做）
- [ ] T018 G3 回答正文双语（存量 025 路径，另开修复）
- [ ] T019 G5 对话路由词表与场景包边界声明（未做）
- [ ] T020 三问 answer/trace 落盘成可重放夹具（G4 剩余）
