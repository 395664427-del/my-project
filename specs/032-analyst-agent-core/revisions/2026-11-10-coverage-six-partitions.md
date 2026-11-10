# 修订：覆盖四分区 → 六分区（2026-11-10）

> 依据：`specs/033-agent-capability-system/spec.md` FR-023 / FR-102–107（抽样与否定闸门）、
> 外部诊断 P0-3、本仓 `NEXT-PLAN-2026-11-10.md` Phase 0。
> 变更类型：**契约扩展 + 语义修正**，不新增原语。

## 1. 为什么改

旧的四分区（`inspected / indexed / unknown / failed`）把四件不同的事压成一类：

- `scan` 抽 12 帧看 2400 秒，却把整段写成 `inspected`；
- `catalog` 只读目录，也能让 `is_full()` 返回 True；
- `ascend` 不产生任何新证据，却把父窗口记成 `indexed`；
- 没有"已测量"这一档，导致"测了但无效"与"没测"混在一起。

后果是系统可以从"有目录/有抽样"跳成"全片无异常"，而这正是宪法 I/V 禁止的。

## 2. 新口径

五个可写分区 + 一个导出分区：

| 区 | 含义 | 否定性结论资格 |
|---|---|---|
| `inspected` | 逐帧看过（precision=coarse/fine/frame） | ✅ |
| `measured` | 有有效测量值（metric/method/validity） | ✅ |
| `sampled` | 稀疏抽样，必须带 `density{count,fps}` | ❌（只能说"抽样未发现"） |
| `indexed` | 只读目录/字幕/检索 | ❌（只能说"索引未见"） |
| `failed` | 试过但失败 | ❌（不能当"没有"） |
| `unknown` | 其余五区的补集 | ❌ |

优先级：`inspected > measured > sampled > indexed > failed`；同一段被多次覆盖时
只保留最高档，避免重复计数。

**失败不朽**：成功重试会把该段从 `failed` 投影掉，但 `failed_history` 只增不减；
审计仍能看到"这段曾经失败过"。

**否定闸门**：`is_negative_ready(cov)` = 分区平账且 `sampled/indexed` 为空。
`no_anomaly` claim 与"sufficient"判定都改用它；`is_full()` 仅表示账平，不再等于可否定。

## 3. 契约变更（三份 schema）

- `investigation-state.schema.json`：`$defs.coverage_delta` 与 `$defs.coverage`
  增加 `measured`、`sampled`（可选，兼容旧状态）；`coverage` 增加 `failed_history`（可选）。
- `observation.schema.json`：`coverage_delta` 同步增加 `measured`/`sampled`。
- `answer.schema.json`：`$defs.coverage` 同步增加 `measured`/`sampled`/`failed_history`。

`required` 列表保持不变，保证旧快照仍可加载；新状态由 `state.add_observation`
统一补齐五键。运行时副本 `src/panoptes/agent/loop/schemas/` 已同步（哈希门禁）。

## 4. 代码变更

- `agent/loop/coverage.py`：重写为六分区 + `partition()` / `is_negative_ready()` /
  `evidence_ratio()`；`merge` 按优先级切分并保留分区字段；`failed_history` 追加式。
- `agent/tools/_pixels.py`：`scan` → `sampled(density)`；`focus` → `inspected(fine)`。
- `agent/loop/adapters.py`：`ascend` 不再写任何覆盖（`coverage_delta={}`）。
- `agent/loop/execute.py`：观察的 `coverage_delta` 保留五键（此前只保留三键）。
- `agent/loop/state.py`：delta 归一化补齐五键。
- `agent/loop/transitions.py`：`no_anomaly` / `sufficient` 改用 `is_negative_ready`。
- `agent/loop/service.py`：`_should_stop` 不再以 `is_full` 为停止条件。
- `agent/loop/invariants.py`：新增 I1 六分区平账断言。

## 5. 验证

- `tests/property/test_coverage_partition.py`：300 组固定 seed 随机序列，断言
  平账 / 互斥 / 补集 / 失败历史；另含 scan 不升档、indexed-only 不可否定、
  inspected 升级、measured 升级、失败重试留痕 6 条定向用例。
- `tests/unit/test_loop_adapters.py`：scan 用例改为断言 `sampled` 且 `inspected` 为空。
- `tests/contract/*`：三份 schema 元校验、运行时副本哈希一致、状态机全周期校验通过。
- `tests/integration/test_investigations_api.py`：覆盖平账与 gaps 对账通过。

## 6. 对 032 的影响

- 032 FR-038/039 的"四分区"表述由本修订扩展为六分区；
- 032 T041 视为完成（实现见上）；
- 未改变 `answer.gaps = unknown ∪ failed` 的口径。
