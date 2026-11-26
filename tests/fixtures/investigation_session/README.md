# Investigation-session synthetic fixtures / 合成夹具

The two `b0-mutations-v*-predictions.json` files contain deterministic `ScoreInput` records and synthetic fault/evidence facts for the registries under `specs/043-unified-investigation-session/eval/mutations*/`.

两个预测文件只含确定性 `ScoreInput` 与合成故障/证据事实。它们不是独立 GT、真实模型预测、真实媒体、平台历史报告或真实 Provider 结果；文件契约强制 `synthetic_only=true`、`real_model_calls=0`、`real_ground_truth=false`。

`build_b0_fixtures.py` is the reproducible source for the checked-in JSON. Regenerate only with:

```bash
.venv/bin/python tests/fixtures/investigation_session/build_b0_fixtures.py
```

The B0 runner validates every prediction against its separately registered expected scorecard. Changing a prediction without changing this source is still detected; changing both input and expectation to let a cheating arm reach strict success is rejected by registry validation.
