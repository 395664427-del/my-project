# 独立调查评测包边界 / Independent evaluation boundary

**状态 / Status：043 G0/T006 最小骨架，未实现评测执行器。**

本包预留给离线、独立的调查评测实现。Gold、expected/acceptable answers、人工评审 witness 与评分结果只供评测器及独立复核使用，**绝不提供给被测 Agent**，也不得进入其提示词、工具结果、记忆、索引或历史上下文。

This package is reserved for offline, independent investigation evaluation. Gold, expected or acceptable answers, human-review witnesses, and scores belong only to the evaluator and independent reviewers. They must **never** be supplied to the evaluated Agent through prompts, tool results, memory, indexes, or history.

`fresh_independent`、`longitudinal_memory` 与 `non_independent_regression` 必须分开；真实历史不能借 longitudinal 或 regression 名义进入 fresh 认证。本阶段没有 runner、scorer、模型调用或存储实现。

Fresh, longitudinal, and regression protocols remain separate. This skeleton contains no runner, scorer, model call, or storage implementation.
