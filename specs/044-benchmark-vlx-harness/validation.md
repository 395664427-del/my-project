# Validation: 后台竞争结果对比与 Harness 成熟度评估

**Status**: SDD、契约与离线实现验证已完成；T044 真实 VLX-VR 回归保持 **BLOCKED**。本文件只记录已执行证据，不预写真实质量、相似优势或 Harness 成熟度结论。

## 1. SDD 与契约证据

- 5 个用户故事、36 个功能需求、12 个成功标准均已建立；任务分解为 45 项。
- 第一轮 `/speckit-analyze` 发现 1 个 CRITICAL、4 个 HIGH、3 个 MEDIUM、1 个 LOW，已全部修订。
- 修订覆盖：双语 LocalizedReason、VLX 参数冻结、三类计数、半开时间区间、持久 quarantine、盲评去标识、跨字段不变量、累计推理/响应字节上限、词元规范化。
- 第二轮 `/speckit-analyze`：无遗留问题，48 个 FR/SC 名义任务覆盖率 100%。
- 6 份 JSON Schema meta-validation 通过；`paired-fixture.json` 与 `report-review-fixture.json` 实例校验通过。
- `python3 scripts/check_benchmark_traceability.py --write --check`：`ok=true, requirement_count=48`。

## 2. 已完成的离线实现与测试

### Setup + Foundation + US1（相似度）

- 后台隔离扫描器可检测生产 Agent/Provider 引用、生产入口和秘密模式，并有真实失败基线。
- 共享 typed contracts、不可变 artifact store、递归净化、双方成本、运行时 OM 配置和双语报告基础已实现。
- 相似度实现包括结构化结论/实体/状态、检测次数/唯一轨迹/候选实体、半开区间一对一 IoU、中心与边界误差、独立点事件、NFKC/casefold + Han bigram 词元相似。
- `scripts/eval_benchmark.py similarity` 已生成 `run.json`、`similarity.jsonl`、`report.zh.md`、`report.en.md`。

实际执行：

```text
python3 -m pytest tests/contract/benchmark tests/security/benchmark/test_redaction.py tests/unit/benchmark -q
14 passed

python3 -m pytest tests/unit/benchmark/test_similarity.py tests/integration/benchmark/test_similarity_cli.py -q
10 passed
```

测试过程中实际修复：JSON Schema 数组 contains 位置、签名 URL 净化、endpoint 白名单测试配置、时间 alignment 继承、IoU 实际重叠时长、中心误差测试预期。以上均为机制证据，不是竞品质量结果。

## 3. 已完成的离线实现与测试（续）

### US2 Harness 审计

- `audit_trace()` 覆盖规划、执行、工具、证据、覆盖、测量、生命周期、停止/交付和报告遵从九维。
- 区分 planned/executed；计划冒充执行会失败，`not_run` 不折算通过，必需失败阻断整体成熟。
- 合法 fixture 为 `mechanism_pass`，但没有被写成真实运行或独立质量通过。

### US3 真实质量比较

- 复用 043 `ScoreInput`/`score_outcome` 与证据矩阵，不另造严格成功公式。
- 支持双方语义、时间、测量、证据、墙钟与不可比较维度，逐案胜负、共同错误和差异原因。
- 回归协议强制 `independent_quality_claim=false`；fresh 需要独立裁决与双方独立执行证明。
- 支持按 `source_group_id` 整簇的配对 bootstrap；区间、源组或独立输入不足时保持 provisional。

### US4 报告盲评

- 独立去标识视图保留原 artifact/view 双哈希，正文来源标识扫描不修改原报告。
- 两名不同复核员、七维 rubric、追加裁决、密封映射延迟揭示与客观遵从硬门均已实现。
- 单评者或同一评者重复 ID 不能形成正式结论；旧 `formal_conclusion_allowed` 会重新计算而非被信任。

### US5 外部模拟链与真实预检

- 有界 SSE：累计响应/推理字节、事件数、行宽、答案大小、空闲/总时延；只有 `delta.content` 进入答案，空 choices 后仍需 `[DONE]`。
- VLX 客户端固定模型、`temperature=0`、`thinking=true`、`reasoning_effort=medium`；每次运行最多一次付费流请求，不自动重试。
- 支持公开请求 ID、远程 stop、取消/重启/修订迟到隔离；停止失败单独保留，不写成成功停止。
- 临时 S3 外发副本只在内存持有签名 URL，持久化为 URL hash；finally 删除并验证，支持孤儿 janitor 与跨进程持久 quarantine。
- L0 校验媒体绑定、100% 区间覆盖、零模型调用、有效控制与实际帧/CPU/墙钟成本；L0 内容不进入外部 payload。
- `vlx-run` 默认走 fake 全链路并产出净化 ExternalCallManifest、答案、成本和中英双语报告；`--real` 在外部副作用前校验配置、成本、素材、L0、存储和 quarantine。

### 最终联合验证（2026-11-17）

```text
python3 -m pytest tests/unit/benchmark tests/contract/benchmark tests/integration/benchmark tests/security/benchmark -q
152 passed

ruff check src/panoptes/eval/benchmark scripts/eval_benchmark.py \
  scripts/check_benchmark_isolation.py scripts/check_benchmark_traceability.py \
  tests/unit/benchmark tests/contract/benchmark tests/integration/benchmark tests/security/benchmark
All checks passed!

python3 scripts/check_benchmark_isolation.py
ok=true; forbidden_imports=[]; forbidden_production_entry_text=[]; secret_findings=[]
```

Quickstart 五条离线命令均实际执行成功：similarity、quality、harness-audit、report-review、vlx-run（fake）。产物位于被忽略的 `var/eval/benchmark-vlx-harness/`。真实模式缺 endpoint 时返回退出码 2；缺成本批准、媒体根目录、S3 凭证、L0 或未解决 quarantine 也均有独立 fail-closed 反例，且没有真实网络调用。

## 4. 真实运行边界

真实 VLX-VR 回归仍未执行，原因如下：

1. 聊天中曾出现访问令牌，已要求撤销并轮换；本项目未保存或使用该令牌。
2. 实际 `OM_API_ENDPOINT` 尚未由操作者安全配置。
3. hash 绑定预算、逐案媒体外发批准和可用的公网临时存储尚未冻结。
4. 真实调用所需 L0 全时覆盖 attestation 尚未提供。

在这些条件满足前，T044 只能保持 BLOCKED。当前所有通过项都是**离线机制/契约证据**，不得据此宣称真实 VLX 已接入、我方优于竞品、Harness 已成熟或报告在所有领域都专业。
