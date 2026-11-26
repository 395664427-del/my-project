# Quickstart: 052 勘查工具链可靠性修复 验证指南

**前置**: 本机 `.venv` 可用；`var/platform.db` 有 051 SC-006 三样片（30 分钟地铁 / 162s 走廊暴力 / 16.6s 交通事故）与模型档案；平台重启后加载新代码（`var/platform-18898.pid` 为准）。

验证分三层：**离线单测（确定性）→ 门禁 → 真实回归（对照基线）**。三层不可互相替代（宪法 V/VI）。

## 1. 离线单测（每批实现后必跑）

```bash
pytest tests/unit -q
```

新增用例（每条对应一个缺陷，全绿才算该批完成）：

| 文件 | 断言要点 |
|---|---|
| `test_artifact_refs_dedupe_052.py` | 96 时间点/24 拼图的 scan 信封：`evidence_refs` 无重复、时间点—工件映射可由 timestamps+layout 重建、jsonschema 校验通过（对照 D1 的 `invalid_trace_event`） |
| ~~`test_coverage_cube_strip_052.py`~~ | **已移交 051/DSH**——052 不实现；验证判据并入 T019（含"80 次调用 finished 载荷恒定 O(1) <32KiB"对照线） |
| `test_judge_alias_tolerance_052.py` | `verified/confirmed/yes/支持 → supported`；`partially supported/部分支持 → undecidable`；未识别词 → 该 aspect `undecidable` 且其余 aspect 判定保留（不再整次 None） |
| `test_planning_gap_merge_052.py` | 已细看 {0–6,4–10,8–14,12–16.6} → 0–16.6 判已覆盖（无 coarse_only 提示）；仅 0–10 → 仍如实提示 10–16.6 |
| ~~`test_same_model_review_052.py`~~ | **已移交 051 豁免法**——052 不实现；验证判据 = T020（SC-003：豁免清单内命题单模型下 body_eligible 可达；negative/mechanism 保守行为保持） |
| `test_reentry_scaling_052.py`（T027，排队批） | wall_s=1800 已耗 544s → 允许重入；显式传 10.0 已耗 15s → 拒绝；handle_turn 零改动 |
| `test_early_exit_guard_052.py`（T028，排队批） | mock "收到，马上放大核实。" + ≥2 有效观察 → 触发收尾综合，不作为最终答案交付 |
| `test_claim_type_wording_052.py` | 表头 `Table 2 \| ... \| Count` 不产生计数命题；`how many people`/`多少人` 仍命中 |
| `test_event_terms_retry_052.py` | 新词逐一中英命中 `mentions_event`/`asks_open_question`；mock 一次 5xx → 重试成功；两次 5xx → 如实失败；写操作不重试 |
| `tests/unit/session/test_stop_policy.py`（追加） | 余额未知 + 存在缺口 → 不判 answered；余额 <3 + 缺口 → partial 且理由含未看声明 |

## 2. 仓库门禁（合并前必跑）

```bash
pytest tests/unit tests/contract -q          # 最低门（.venv 无 ruff）
python scripts/check_session_architecture.py --check --tree WORKTREE   # 预期 fingerprint 变化：runtime/_adjudicate 等需显式评审登记
python scripts/dispatch_fingerprint.py --check    # 033 分发指纹必须不变（dbc4c5f9）
python scripts/check_i18n.py                     # missing=0
```

**架构 baseline 评审要点**（D5 触发）：`_adjudicate_evidence_graph` / `_live_completion_evaluator` / `_session_contract` 的指纹变化逐条登记理由；`handle_turn` if 分支数不得增加。

## 3. 真实网关回归（SC-001/002/005/007）

复用 051 SC-006 脚本与同批样片/提示词/effort（`scripts/sc006_regression_051.py` 同核心路径），**重启平台加载新代码后**跑：

```bash
# 平台重启（以实际启动命令为准，带 PANOPTES_MODEL_URL_ALLOWED_HOSTS）
# 跑三样片：30min 地铁（客流）/ 162s 走廊（暴力）/ 16.6s（交通事故），effort=max
```

**通过判据（对照 2026-11-20 基线，逐条记录进 validation.md）**：

1. 地铁：`invalid_trace_event` = 0；`unsafe_trace_payload: canonical_bytes` = 0（基线 76）；分段 450s contact_sheet 全部成功；未细看占比 ≤ 23%（051 基线）且残余未看可归因为模型/预算而非工具被拒。
2. 交通事故（16.6s）：假缺口提示（coarse_only 误报）= 0；同窗重复细看次数对照基线（4–6s 11 次 / 13–16.6s 7 次）下降（provisional，如实报数）。
3. 暴力/单模型档案：不再出现"三层全 supported 但 body_eligible=False 且原因仅为同模型"的记录；终态与答案标注一致（basis 如实可见）。
4. 全部：答案含未看区间时声明完整（不被截断）；无新增 markdown 残留。

**失败处置**: 任一判据不达 → 定位到缺陷编号（D1–D8）修复或如实记录为已知边界；不得宣称准确率（无 GT，宪法 VI）。

## 4. 交付物清单

- [ ] validation.md：离线测试结果 + 门禁输出 + 真实回归三样片对照表（前后指标）
- [ ] 注册表状态行与变更日志更新（`specs/_registry/README.md`）
- [ ] 按主题分组的提交（禁 `git add -A`；多会话工作区）
