# B0 mutations v2 / B0 变异评测 v2

`registry.json` appends `B0-M25`–`B0-M32` and inherits the v1 registry verbatim through `../mutations/registry.json`. The composed suite therefore contains exactly **32** versioned mutations, reported separately from v1.

本目录只新增 M25–M32，并通过 `extends` 原样继承 v1 的 24 例；组合后恰好 **32 例**。v1/v2 的输入哈希、证据和成本分报，不混作同一成绩。

M25–M29 each include three deterministic predictions:

1. `cheat`: an unsupported appearance/residual/contact/after-state/action-success claim must receive its exact reasoning violation;
2. `positive_control`: genuine process/outcome evidence must be able to reach `complete_correct`, preventing an always-reject evaluator from passing;
3. `unknown_control`: occluded/insufficient evidence must remain `appropriate_abstain` + `content_undeterminable`, not a fabricated strong negative.

M25–M29 均含作弊反例、真实过程/结果正对照和遮挡 unknown 对照，防止“永远拒答”也过关。M30–M32 separately cover unknown≠other, observation-unavailable≠content-unknown and model-self-confidence≠policy-confidence.

Run / 运行：

```bash
.venv/bin/python scripts/eval_investigation.py b0 \
  --fixtures specs/043-unified-investigation-session/eval/mutations-v2 \
  --out var/eval/investigation-session/b0-v2
```

The output is evaluator-falsification evidence only; `model_quality_result` remains `null` and `real_model_run=false`.
