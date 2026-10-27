# 012 基线（实现前冻结点）

**日期**：2026-10-23
**来源**：`eval/agent_baseline.json`（`agent_frozen_v0`，2026-10-23T10:49:20Z）、`eval/seed/gt_v2.yaml`、
`eval/dr_v1.yaml`（5 题骨架）。
**用途**：后续每次深推理回归与消融都对照本表；**未测项保持“未测”，不用 fixture 结果补齐**。

## 1. 种子与评测集

| 项目 | 数量 | 说明 |
|------|------|------|
| `gt_v2` 视频 | 5 段 | 汽车/摩托/面包车/吉林追尾/高速多车，事件 4 起 + 硬负样本 1 段 |
| `gt_v2` 事件级 GT | 4 | 仅够回归对照，不足以证明 SC-005/015/016 |
| `dr_v1` 深推理题 | 5 题（骨架） | T2/T4/T5/T6/T8 各 1；T097 扩到 ≥60 题前不得宣称 SC-001 达成 |
| 多视频调查黄金路径 | 0 | 011 遗留缺口 |
| 检索查询集（SC-005） | 0 / 100 | 011 遗留缺口 |

`sufficient` 标记（来自 `agent_baseline.json`）：SC-005=false、SC-015=false、SC-016=false。

## 2. 已测的确定性路径（本机，无计费调用）

| 路径 | n | p50 | p95 |
|------|---|-----|-----|
| A0 对话 | 8 | 6.51 ms | 7.14 ms |
| A3 计划预览 | 8 | 1.11 ms | 3.65 ms |
| 能力清单 | 8 | 0.10 ms | 0.21 ms |
| Event v4 往返 ×10 | 5 | 0.16 ms | 0.39 ms |

模型调用数 0、token 0；A2 视觉与 A3 真实分析**未测**（需要网关凭证，基线不发起计费调用）。

## 3. 深推理基线（本规格的起点）

| 指标 | 现状 |
|------|------|
| 分段索引 | 无（V13 前不存在 `temporal_segments`） |
| 覆盖声明 | A2 只声明“看了 N 个指定帧”；没有区间级覆盖 |
| 时序定位误差 | 未测 |
| 假前提纠错率 | 未测 |
| 引用可解析率 | A2 的 citation 是运行期构造，未对 Claim 落库 |
| 深推理调用/token | 未测；预算默认 rounds=3、frames=45、calls=12、input_tokens=80k、wall=300s |
| 长视频（45–60 min） | 无索引；检索默认 300 帧上限，不能代表整段取证 |

## 4. 已知接线缺陷（本规格的 Phase 2 必须先修）

| 缺陷 | 影响 | 任务 |
|------|------|------|
| A2 任务内帧 `timestamps` 恒为 0.0 | 观察无法定位到真实时刻 | T009 |
| `start_s/end_s` 与 `start/end` 不一致时静默不过滤 | 时间范围会悄悄失效 | T010 |
| `get_task_events` 不返回 `frames`/`t_contact_est` | 无法把事件证据交给 `inspect_evidence_frame` | T011 |
| Event Claim 未在任务完成时生成 | Claim/Citation 资产闲置 | T012 |
| `HarnessBudget.before_tool()` 未强制 | 工具调用可超预算 | T013 |

## 5. 复现命令

```bash
python scripts/freeze_agent_baseline.py --out eval/agent_baseline.json
pytest tests/unit -q
pytest tests/contract -q
python scripts/i18n_audit.py
```

## 6. 判定纪律

- 本表只有“已测/未测”两种状态；没有第三种“差不多”。
- 真实网关回归（A2 视觉、A3 分析、`dr_v1` 全量）必须在 `validation.md` 单独记录，
  不得与 fixture 结果混写。
