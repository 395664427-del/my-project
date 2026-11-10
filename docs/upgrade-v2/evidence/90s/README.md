# 90 秒真实失败样本（P0-4 回归证据）

> 来源：`runs/film_xcw_90s/`（`runs/` 被 .gitignore 忽略，此处为脱敏副本）
> 运行时间：2026-11-09 23:06–23:11（UTC+8）
> 素材：`xichengzhihun_90s`（《小城之春》90 秒切片，`mode=analyze` 固定 P0–P6 管线）
> 用途：`tests/regression/test_90s_invalid_gate.py` 的只读夹具；**不得**用它当准确率结论。

## 文件与哈希

| 文件 | 说明 | sha256 |
|---|---|---|
| `report.md` / `report.en.md` | 当时实际产出的报告（zh 与 en 内容一致） | `8c8ed280…` / `dbf93fa6…` |
| `run_log.json` | 管线运行摘要（预算、窗口、质量门） | `6f45c699…` |
| `events.json` | 5 起事件的结构化记录（报告回归的输入） | `df755a19…` |
| `calls.jsonl` | 逐次模型调用记录 | `97f7921c…` |
| `progress.jsonl` | 阶段进度事件 | `cb810180…` |

## 这个样本证明了什么（P0-4 的红灯依据）

1. **结论语义自相矛盾**
   - 摘要写「未接触（5 起）」（`report.md` 第 30、34 行）；
   - 时间线写「测量无效（跟踪覆盖不足）」（约第 64 行）；
   - 单事件明确写「测量无效，无法判定是否接触……这不是「未接触/无事故」」（约第 105 行，共 5 处）；
   - 又写「本事件不进入报告正文」，但它已经在正文（约第 155、240、324、409、494 行）。
2. **质量门是空门**
   - `run_log.json` 的 `quality_gates.confirmed_with_invalid_measurement = 0`：该门只检查 `confirmed`，
     而本次 5 起全部是「疑似」，所以门通过、退出码为 0。
   - 结论：只修「invalid → 非零退出」不够，必须覆盖**疑似 claim** 与报告摘要。
3. **成本账本漏账**
   - 运行预算记 60 次调用 / 140,498 输入 token；
   - `calls.jsonl` 实为 **57 条 / 133,777 输入 token**（差 3 次、6,721 token）。
   - 这正是 P0-6 的现场证据：对账测试应以 `calls.jsonl` 为准，差额必须可见，未知不得写 0。

## 使用方式

```bash
# 只看证据
bash scripts/check_90s_evidence.sh

# 回归测试（P0-4a 之后）
.venv/bin/python -m pytest tests/regression/test_90s_invalid_gate.py -q
```

## 不变量（测试应断言）

- 五个 `measurement_invalid` 必须全部保留在结构化 verdict 与时间线中；
- 报告摘要不得出现「未接触（5 起）」；
- 「不进入正文」的事件不得出现在正文；
- 必需（影响结论的）invalid 未解决时，CLI/管线退出码必须非 0；
- `run.used` 与 `calls.jsonl` 逐笔对账（允许 0 差额；未知记 `unknown`，不得记 0）。
