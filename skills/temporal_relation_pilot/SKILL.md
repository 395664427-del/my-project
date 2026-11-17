# 非交通时序关系试点（draft） / Non-traffic temporal-relation pilot (draft)

本目录只包含声明式 Knowledge Pack、符合 043 ABI 的 **未部署 draft Provider manifest** 与独立评测配置引用。没有新 pipeline、Planner、Run Store、执行入口或生产 cutover。

This directory contains only a declarative Knowledge Pack, a schema-valid **undeployed draft Provider manifest**, and references to an independent evaluation configuration. It contains no new pipeline, Planner, run store, execution entrypoint or production cutover.

## 证据分面 / Evidence facets

- 对象出现、接触、持续过程、动作结束、结果观察与结果达成分别记录；前态、过程、后态与反证不能互相补写。
- Presence, contact, continuous process, action completion, outcome observation and outcome achievement are recorded separately; before/process/after/counter-evidence never fills in for one another.
- `scan/focus/track/measure` 只是可组合的既有候选工具，由统一 ReAct 决定实际调用；这里没有固定工具序列。
- `scan/focus/track/measure` are existing composable candidates only; the unified ReAct chooses actual calls. No fixed tool sequence is defined here.
- `video.interaction.measure` 需要真实对象对交互测量 Provider。当前 manifest 为 `draft`、健康为 `unavailable`、质量门为 `pending`，使用结果为 `capability_gap`，不是“未发生”。
- `video.interaction.measure` requires a real object-pair interaction-measurement Provider. Its manifest is `draft`, health is `unavailable`, quality is `pending`, and use yields `capability_gap`, never “did not happen”.

## 评测与认证 / Evaluation and certification

独立 GT 当前为 MISSING、案例数为 0、结果为 NOT_RUN。配置文件不是 GT，机制测试不是质量证据，draft Provider 不能进入 production、certified 或受控简单基线。只有真实 T147/T159 证据满足认证清单后才可重新评估状态。

Independent GT is MISSING with zero cases and NOT_RUN results. Configuration is not GT, mechanism tests are not quality evidence, and a draft Provider cannot enter production, certified use or controlled simple baselines. Status can be reassessed only after real T147/T159 evidence satisfies the certification checklist.
