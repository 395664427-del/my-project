# gt_v2 回归对比（012）

**状态：未运行真实回归。**

原因：`gt_v2` 回归需要模型网关凭证并会产生计费调用；本轮实现验证只使用
fixture/桩端口。按宪法 VI，**没有对比表就不能宣称“不劣化”**。

## 应当如何跑（有凭证时）

```bash
# 1. 基线（仓库已有）
python scripts/freeze_agent_baseline.py --out eval/agent_baseline.json

# 2. 真实分析（逐段，产生费用）
PYTHONPATH=src .venv/bin/python -m panoptes.cli eval bench \
  --gt eval/seed/gt_v2.yaml --allow-cost

# 3. 深推理回归（同一 tarball 上对比）
PYTHONPATH=src .venv/bin/python -m panoptes.cli eval deep --allow-cost
```

## 本轮的防回归措施（非真实样本）

| 风险 | 措施 | 测试 |
|------|------|------|
| A2 时间戳恒 0.0 | 从帧文件名解析真实时刻 | `test_agent_a2_timestamps.py` |
| 时间过滤静默失效 | 键名归一 + 缺键报 `invalid_input` | `test_time_range_contract.py` |
| 事件 Claim 不落库 | 任务完成后幂等绑定 | `test_task_claim.py` |
| 工具调用超预算 | 执行前强制扣减 | `test_harness_budget_enforced.py` |
| 覆盖不足仍否定 | 覆盖门禁 + 负记忆校验 | `test_deep_reasoning_premise.py` |
| 摘要当证据 | `can_cite=false` + 只允许 obs_ | `test_memory_record.py` |
| 索引换代用旧负记忆 | `stale` 标记 + index_version 校验 | `test_memory_record.py` |

## 结论

- `gt_v2` 事件召回/误报/时延：**未验证**。
- 在拿到真实对比表之前，`AGENTS.md` 与 README 不得写“回归通过”或“不劣化”。
