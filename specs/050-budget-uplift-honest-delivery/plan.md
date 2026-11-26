# Implementation Plan: 勘查预算翻倍与诚实交付（050）

**Branch**: `050-budget-uplift-honest-delivery` | **Date**: 2026-11-20 | **Spec**: [spec.md](./spec.md)

**Status**: 补录（实现已完成，本文档记录既成设计决策与宪法对账）

## Summary

把 049 的 `(effort, duration_bucket)` 预算投影表整体翻倍（调用/迭代/墙钟），同步翻倍平台默认地板与 cap、会话重入墙钟、HarnessBudget 默认；修复 043 唯一执行器对 SDK 迭代触顶错误串的子串失配（错误串不再流入 claim/复核）；把 049 超时收尾保底升级为"结论先行 + 可重试 + 可观测 + 句边界摘录 + markdown 净化"；前端回答卡/报告/证据展示清除落单 `**` 并折叠跨行粗体对。

## Constitution Check（v1.6.0）

| 原则 | 对账 |
|---|---|
| I 证据链优先 | 不变：收尾只能基于已采集观察；未看区间不得写成"没有"。 |
| II 免费信号先行 | 不变：motion_map/检测零 token 路径不受影响。 |
| III 测量 vs 语义 | 不变：本轮不改测量/语义分层。 |
| IV 双语完备 | 收尾提示词 zh/en 对等重写；兜底头部双语；前端无新增用户可见字符串（仅渲染净化）。 |
| V 诚实降级 | **强化**：触顶错误串不再冒充答案；汇总失败留痕 + 重试；摘录截断显式省略号 + 有界声明。 |
| VI 对照组与回归 | 离线回归 unit+contract；SC-006 真实网关复测显式 pending，不得以投影断言宣称质量。 |
| VII 场景包边界 | 不变：预算是平台投影，不进场景包。 |
| VIII 凭证纪律 | 不变：无新增凭证路径。 |
| IX 不以档位拒绝 | 不变：effort 仍是投影而非闸门；medium 同步翻倍但绝对值仍最低。 |
| X 决策权归属 | 不变：预算上限由确定性投影产生，模型不自行扩权。 |
| XI 记忆与时间线 | 不变：观察全文仍在证据记录，摘录只是展示层。 |
| XII 轨迹单一事实源 | 不变：041 trace 契约未改；错误串不再污染答案/claim。 |

**结论**: 无违反；无新原则需求，宪法不修订。

## 修订映射（既成实现）

| 修订点 | 文件 | 归属 |
|---|---|---|
| 预算表翻倍（9 格） | `src/panoptes/agent/effort.py` `_BUDGET_TABLE` | 修订 049 FR-001–004 数值 |
| 平台默认翻倍 + cap 3600 | `src/panoptes/platform/config.py`（iterations 20 / timeout 80 / turn cap 3600 / tool calls 24 / evidence 48 / per-minute 32 / floor 16 / cap 48） | 修订 049 投影外围 |
| 重入墙钟 185→370s | `src/panoptes/agent/session/service.py` | 修订 043 重入门 |
| HarnessBudget 默认翻倍 | `src/panoptes/agent/harness/budget.py`（12/24/80s） | 043 执行期止损 |
| 迭代触顶识别修复 | `src/panoptes/agent/harness/runtime.py` `HarnessRuntime.run` | 修复 043 执行器（baseline 已评审更新） |
| 收尾汇总健壮化 | `src/panoptes/agent/session/runtime.py` `_synthesize_partial_wrapup` + `_normalize_obs_markdown`/`_clip_obs_excerpt` | 修订 049 超时收尾保底 |
| 前端 markdown 净化 | `web/app/cards.js`、`web/app/ui.js`、`web/app/evidence.js` + 10 处 import 缓存版本 → `?v=20261120a` | 交付质量 |
| 架构 baseline 评审 | `specs/043-*/contracts/architecture-baseline.json`（`HarnessRuntime.run` b7347186→5f877418，含评审条目） | 043 门禁流程 |

## 关键设计决策

1. **cap 必须 ≥ effort 表最大墙钟**：`run_timeout = max(base, min(max(cap, max_wall_s), target_wall))`；旧 cap 600 会把 max/long 3000s 与 30min 时长伸缩目标 2340s 腰斩，故 cap 600→3600。
2. **错误串双措辞 + result_type 双保险**：SDK 措辞 "Max iterations reached" 与旧判断 "maximum iterations" 失配是本轮真实事故根因；同时判 `result_type=="error"` 防未来措辞变化。优先抢救 last_content（保留既有善意），无抢救才抛 BudgetExceeded 走收尾。
3. **摘录先净化后截断**：先折叠跨行粗体对、清除落单 `**`，再按句/行边界截断——保证截断本身不再制造新的 markdown 残留。
4. **配额 60k/3000**：12 条观察每条 ≤3000 字符（观察上游上限 3750），绝大多数全文保留；总量 ≈15k token 在合成调用上下文内。
5. **并行不在本轮**：同步工具 + SQLite 线程亲和使 `asyncio.gather` 实际串行；异步化需独立评审（见 tasks 后续项）。

## 项目结构

无新增目录/迁移/第二执行器。改动均为既有文件修订 + 本 SDD 目录。

## Complexity Tracking

无宪法违反需要豁免。