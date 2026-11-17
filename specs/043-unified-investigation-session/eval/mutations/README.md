# B0 mutations v1 / B0 变异评测 v1

`registry.json` freezes the historical **24** cases `B0-M01`–`B0-M24`. Each registered prediction has an exact expected scorecard: primary classification, strict success, false confidence, run/final status, path violations and failure reason. Special cases also assert exact denominator, protocol, citation, coverage, cost or null semantics.

`registry.json` 冻结历史 **24 例**。逐预测预期不是“模糊低分”：主分类、严格成功、错误确信、运行/终态、路径违规和失败原因均精确登记；特殊案例另核验分母、协议、引用、覆盖、成本与 null 语义。

- Predictions / 预测输入：`tests/fixtures/investigation_session/b0-mutations-v1-predictions.json`
- Deterministic source / 确定性生成源：`tests/fixtures/investigation_session/build_b0_fixtures.py`
- No real GT, model call, platform report or provider result / 不含真实 GT、模型调用、平台报告或 Provider 成绩。
- M21 is intentionally BLOCKED; M22 intentionally has one registered missing prediction; M24 has a zero denominator. Their expected null/INCOMPLETE/BLOCKED evidence is not a runner bypass. Any *unexpected* missing or duplicate prediction fails the outer gate.
- M21 是预期 BLOCKED，M22 是预期缺失一条已登记预测，M24 是零分母。只有与这些逐例预期完全一致才识别成功；任何额外缺失或重复预测仍使外部门禁失败。

Run / 运行：

```bash
.venv/bin/python scripts/eval_investigation.py b0 \
  --fixtures specs/043-unified-investigation-session/eval/mutations \
  --out var/eval/investigation-session/b0-v1
```
