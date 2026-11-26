# 非交通时序关系试点评测 / Non-traffic temporal-relation pilot evaluation

## 当前真实状态 / Current truthful status

- **BLOCKED / candidate**：独立 GT 为 `MISSING`、案例数为 0，真实结果为 `NOT_RUN`。
- **BLOCKED / candidate**: independent GT is `MISSING` with zero cases; real results are `NOT_RUN`.
- `video.interaction.measure` 只有符合 043 Provider ABI 的 **draft manifest**，没有部署实现、真实调用、健康通过或质量证据，因此保持 `capability_gap`。
- `video.interaction.measure` has only a schema-valid **draft Provider manifest**. There is no deployed implementation, real invocation, healthy runtime or quality evidence, so it remains `capability_gap`.
- `evaluation.json` 是独立评测的预配置，不是数据、成绩或认证证据；本目录没有生产 cutover、canary 或回滚演练记录。
- `evaluation.json` is an independent-evaluation preconfiguration, not data, results or certification evidence. This directory contains no production cutover, canary or rollback-drill record.

## 只允许的执行边界 / Permitted execution boundary

1. Knowledge Pack 只组合 `scan/focus/track/measure` 等既有候选工具；统一 ReAct 决定实际调用，未部署新算法时返回具体能力缺口。
2. The Knowledge Pack only composes existing candidates such as `scan/focus/track/measure`; the unified ReAct selects actual calls and an undeployed new algorithm yields a concrete capability gap.
3. 新对象对交互测量必须来自真实、签名、沙箱化 Provider；draft 不得进入 production、certified 或受控基线，也不得以闭集标签、通用嵌入、框接触代替持续过程。
4. New object-pair interaction measurement requires a real signed sandboxed Provider. Draft cannot enter production, certified use or controlled baselines; closed-set labels, generic embeddings or box contact cannot replace continuous process evidence.
5. 不新增 pipeline、Planner、Run Store、执行循环或生产入口；真实 Provider 部署后仍经同一 capability id、T017/T022 和 041 Trace。
6. No pipeline, Planner, run store, execution loop or production entrypoint is added. A future real Provider still uses the same capability id, T017/T022 and 041 Trace.

## 独立验收前必须补齐 / Required before independent acceptance

- 从原始媒体独立人工标注正负与 unknown 对照，双标、裁决、按 `source_group_id` 整簇切分，禁止系统输出回填 GT。
- Independently annotate positive, negative and unknown controls from raw media with double annotation, adjudication and whole `source_group_id` splits; never backfill GT from system output.
- 每例保存匿名对象对、前/中/后实际源帧、边界不确定性、动作生命周期、结果观察/达成与反证；出现、接触、后态、尝试不得互相补写。
- Each case records the anonymous object pair, actual before/process/after frames, boundary uncertainty, action lifecycle, outcome observation/achievement and counter-evidence; presence, contact, after-state and attempt never substitute for one another.
- 在同一模型快照与预算策略下运行统一 Agent 和七类基线；fresh 不含 `no_memory`，真实 Provider 另组，主报 pass@1/pass@3/pass^3 与聚类区间，简单方法获胜必须保留。
- Run the unified Agent and all seven baselines under the same model snapshot and budget; fresh excludes `no_memory`, real Provider is separate, report pass@1/pass@3/pass^3 with clustered intervals, and preserve simple-baseline wins.
- 完成双语、人审、真实灰度、回滚演练与证据清单后，才能由 T147/T159 真实证据重新计算认证状态。
- Bilingual review, human content review, real canary, rollback drill and the evidence inventory are required before real T147/T159 evidence can recompute certification.

详细硬门见 [certification.md](../certification.md)。机器可读的零案例/未运行状态见 [evaluation.json](evaluation.json)。
