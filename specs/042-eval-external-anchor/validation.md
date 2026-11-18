# 042 External Anchor Validation / MINERVA 外部锚点验证记录

> **真实状态：`MECHANISM_PASS`（离线四臂调度 + 041 Trace + L1–L5 隔离门）；`REAL_GATEWAY: pending_real_gateway`（本机 `var/panoptes.db` `model_profiles=0`，无可用模型配置）**。

## 1. 范围与诚实边界

- 本文件记录 `046 T032/T033` 落地的 [`scripts/eval_anchor.py`](../../scripts/eval_anchor.py) 四臂（`agent` / `single_frame` / `uniform` / `dense`）MINERVA 评测运行器验证状态。
- 本机环境已核实 [`var/anchors/minerva/selection.json`](../../var/anchors/minerva/selection.json) 与 [`var/anchors/minerva/videos/`](../../var/anchors/minerva/videos/) 中 37 段本地 `.mp4` 片段存在，但 [`var/panoptes.db`](../../var/panoptes.db) 查询 `SELECT COUNT(*) FROM model_profiles` 为 `0`（无真实模型档案/网关配置）。
- 按宪法 V/VI 与 `042` 边界，**零伪造、零直接外部 LLM 旁路、零推算准确率**；实时 12 题四臂真实大模型对比保持 **`pending_real_gateway` (`BLOCKED(no_model)`)**。

## 2. 已验证离线机制（Offline & Contract Checks）

| 验证项 | 命令 / 用例 | 实测结论 | 口径边界 |
|---|---|---|---|
| 四臂统一入口与禁旁路 | `tests/integration/test_eval_anchor_runner.py`（`test_eval_anchor_four_arms_route_via_core_handle_turn_and_never_run_once`、`test_eval_anchor_cli_help`） | **PASS** | 离线 stub runner；证明 4 臂均通过 `core.handle_turn` → `InvestigationSession` 调度、落盘独立 `predictions.<arm>.jsonl` 与 041 `trace.<arm>.jsonl`，不调用已退役 `agent/loop/service.py::run_once`，未知 token 记 `None` 而非 `0` |
| 无模型档案诚实阻断 | `tests/integration/test_eval_anchor_runner.py::test_eval_anchor_without_model_profile_reports_blocked_honestly` | **PASS** | 无模型档案时 CLI/函数诚实输出 `status=BLOCKED(no_model)` 与 `reason=no_model_profile`，无静默回退或虚构准确率 |
| 042 L1–L5 依赖边界 | `tests/unit/test_anchor_boundary.py` | **PASS** | 验证产品代码不反向依赖 `panoptes.eval.anchor*`，评测侧与 `panoptes.llm` 保持边界隔离 |

## 3. 待真实环境解锁项（Pending Real Gateway）

- **`pending_real_gateway`（046 T033）**：需在配置好有效 `model_profiles` 的环境下执行 `scripts/eval_anchor.py --dataset minerva --limit 12`（`agent` / `single_frame` / `uniform` / `dense` 全四臂），并在拿到真实运行结果后把原始逐题 `predictions.<arm>.jsonl`、041 `trace.<arm>.jsonl`、真实 token/wall 成本与失败清单追加至本文件。
