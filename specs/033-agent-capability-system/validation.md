# Validation · 033（Phase 0 / G1）

日期：2026-11-10
范围：Phase 0（真实性 + 地基）与 G1 出口。**不含 P1 及之后的目录/追/复核效果验证。**

## G1 逐项证据

| 目标 | 证据 | 结论 |
|---|---|---|
| 冻结基线并分组提交 | 8 个基线提交（`6865f24`…`2d46944`）；工作树 0 项；外部会话的 2 个文件保留未提交 | ✅ |
| 90 秒证据入库 | `docs/upgrade-v2/evidence/90s/`（report zh/en、run_log、calls 57 条、progress、events、README）；`scripts/check_90s_evidence.sh` 可跑 | ✅ |
| 批准宪法 v1.3.0 | `.specify/memory/constitution.md` Version 1.3.0（I–XII）；042/AGENTS 引用同步 | ✅ |
| 90 秒红灯回归转绿 | `tests/regression/test_90s_invalid_gate.py` 6 条：摘要/标题/时间线不再出现"未接触"；质量门 `invalid_measurement_no_contact_claims=5`、`body_ready=false` 可复现；旧报告重渲染为"接触状态待判定" | ✅ |
| measurement_invalid 非零退出 | `orchestrator.EXIT_INVALID_EVIDENCE=8`：`body_ready=false` 时退出码 8 并写 warning | ✅ |
| 12 个 action op 契约矩阵 | `tests/unit/test_action_matrix.py` 24 条：12 op schema-valid → normalize → 记录型端口；focus roi dict / question str、read_text frames 数组、ascend from/parent span 均正确 | ✅ |
| SegmentIndexAdapter 注入 | `service._index_port` + `tests/unit/test_loop_index_wiring.py` 4 条；`plan.index_port=ready|missing` | ✅ |
| 覆盖六分区平账 | `agent/loop/coverage.py` 重写；`tests/property/test_coverage_partition.py` 300 组随机序列 + 6 条定向；scan=sampled(density)、indexed-only 不可否定、失败历史不朽 | ✅ |
| 禁止静默回退并留痕 | planner 无动作写 `phase=check, op=planner, decision=fallback` 步骤；收尾局限披露；`plan.planner=model|heuristic` | ✅ |
| CostEntry 全调用入账 | `agent/loop/cost.py`；planner 三角色 + synthesis + observation 全入账；I3 改为账本对账；`tests/unit/test_cost_ledger.py` 与 `test_planner_cost.py`；与 90 秒 `calls.jsonl` 对账 57 条 / 133,777 输入 token | ✅ |
| revise 绑定本次 observation | `_revise(observation=...)`；`tests/unit/test_loop_provenance.py` 2 条（不得借用旧观察） | ✅ |
| /api/investigations 作业化 | V26 六列；`agent/jobs/runner.py`；`async=true` 202 + 轮询；cancel 202 + 一致状态停止；`/{id}/resume` 从快照续跑；`tests/unit/test_job_runner.py` 5 条 + async 集成 1 条 | ✅ |
| units/timebase/intervals + V25 | 三模块；V25 `timebases`/`spatial_assertions`；`tests/property/test_timebase_intervals.py` 500 组区间定律 + 6 帧率/VFR；`tests/unit/test_migration_v25_timebase.py` 约束 5 条 | ✅ |
| 033 plan/tasks | `check-prerequisites.sh` 通过；FR 112/112、SC 27/27 在 plan/tasks 中逐个对照 | ✅ |

## 测试汇总（本机）

- `tests/unit`：全量通过
- `tests/contract`：全量通过
- `tests/property`：全量通过
- `tests/regression`：6 条通过
- `tests/integration/test_investigations_api.py`：全量通过（含 async 轮询）

## 明确未验证 / 未做

1. **ruff 未安装**：`uv pip install -e '.[dev]'` 长时间无输出已终止；pytest 可用，静态检查待补。
2. **真实模型网关回归未跑**：本轮全部为离线/fixture；90 秒样本是历史运行的重渲染，不是新生成。
3. **P0-6 对账口径**：`calls.jsonl` 57 条与运行预算 60 条之间的 3 条差额仍存在（历史运行漏账），本轮只是让新运行可对账，未回填旧样本。
4. **作业恢复**：进程内线程 + lease，未接平台 worker；服务重启后的自动重放未做（resume 端点手动触发）。
5. **GT 与消融**：P1 起才建；本阶段不宣称任何准确率/召回率。
6. **ASR**：未接入；`search_speech` 仍为 missing，按 FR-022 明确"不可用"。


---

## P1 第一批增量验证（2026-11-10）

| 项 | 证据 | 结论 |
|---|---|---|
| T013 能力目录 | `tests/unit/test_capability_catalogue.py` 7 条；`assert_consistency()` 12/12 | ✅ |
| T014 分发基线 | `scripts/dispatch_fingerprint.py --check`；`combined=de533fc3fd4b0a40`；4 条测试 | ✅ |
| P1-A 帧缓存 | `tests/unit/test_frame_cache.py` 7 条；二次抽帧不再解码；文件替换失效 | ✅ |
| P1-B citation | `tests/unit/test_citation_accessibility.py` 5 条；`frame_accessible` 以文件存在为准 | ✅ |
| T095 doctor | `tests/unit/test_doctor_agent.py` 6 条；本机实跑 `doctor agent --json`：8 ok / 1 degraded / 0 blocked（degraded=ReAct 检索桩） | ✅ |
| T096 四条 T-* | **未跑**（需真实对话与模型；不写成绩） | ⏳ |

**未验证**：doctor 的 `blocked` 分支只在单测注入过，未在真实 SSRF 拦截环境复跑；四条 T-* 尚无轨迹。
