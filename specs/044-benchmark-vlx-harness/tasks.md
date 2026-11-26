---

description: "Tasks for 044 backend VLX benchmark and Harness maturity evaluation"
---

# Tasks: 后台竞争结果对比与 Harness 成熟度评估

**Input**: Design documents from `specs/044-benchmark-vlx-harness/`

**Prerequisites**: [spec.md](./spec.md)、[plan.md](./plan.md)、[research.md](./research.md)、[data-model.md](./data-model.md)、[contracts/](./contracts/)、[quickstart.md](./quickstart.md)

**Status**: 共 **45** 项任务；T044 真实外部回归在新凭证、endpoint、预算和素材批准前保持 BLOCKED。其余任务均可在无网络、无真实凭证条件下完成。

**Tests**: 规格明确要求契约、反例、故障注入、安全和离线端到端测试。每个实现任务先附能失败的测试；真实外部服务不得进入默认测试。

## Format

- `[P]`：不同文件、无未完成依赖，可并行。
- `[US#]`：对应 spec.md 的 User Story；Setup、Foundational、Polish 不带故事标签。
- 所有任务只写目标文件，不授权 `git add -A`，不授权读取、打印或持久化任何凭证。

---

## Phase 1: Setup（范围、隔离与契约基线）

**Purpose**: 冻结后台外挂边界、目录和契约，先让违规接入能够被门禁识别。

- [X] T001 创建 `src/panoptes/eval/benchmark/`、`scripts/eval_benchmark.py`、`tests/{unit,contract,integration,security}/benchmark/` 与 `tests/fixtures/benchmark/` 的最小包结构，不修改 `agent/`、`platform/`、`web/` 或数据库迁移（FR-001–FR-003，SC-002）
- [X] T002 [P] 建立生产隔离基线与扫描器 `scripts/check_benchmark_isolation.py`，检查前端/导航/模型档案/聊天工具/第二执行器零增长、`agent` 与生产 Provider 引用为零，并附一个会失败的基线用例（FR-001、FR-002，SC-002）
- [X] T003 [P] 为六份 JSON Schema 和现有 fixture 建立 meta-validation 与实例测试 `tests/contract/benchmark/test_contract_schemas.py`，覆盖九维审计各出现一次、不同评者 ID、completed 必须 DONE+答案+有效清理、unknown 分数必须为 null、用户可见原因/局限双语，并校验 fixture 中无凭证、签名 URL 或原始思维链（FR-004、FR-007、FR-009、FR-025、FR-028、FR-030、FR-032，SC-003、SC-006–SC-008）

**Checkpoint**: 后台隔离门可以判红，契约与合成 fixture 可独立验证。

---

## Phase 2: Foundational（共享模型、账本与安全地基）

**Purpose**: 所有故事共享的 typed 数据、不可变产物、成本、配置和双语输出；本阶段不得产生真实网络调用。

- [X] T004 实现 BenchmarkRun、PairedAttempt、AnswerArtifact、SimilarityResult、QualityOutcome、HarnessAudit、ReportReview、ComparisonCost、ExternalCall、MediaEgressGrant typed models 于 `src/panoptes/eval/benchmark/contracts.py`，复用六份 schema 的枚举和跨字段不变量，并实现统一 `{reason_code,detail_zh,detail_en}` LocalizedReason（FR-004–FR-016、FR-025、FR-028、FR-030–FR-036）
- [X] T005 [P] 实现不可变 artifact/hash/revision/append-only JSONL 与回放存储于 `src/panoptes/eval/benchmark/store.py`，复用 043 canonical JSON 和 attempt 防重语义，禁止覆盖历史（FR-003、FR-006、FR-007，SC-003）
- [X] T006 [P] 实现凭证、Authorization、签名 URL、外部错误文本与原始思维链净化于 `src/panoptes/eval/benchmark/redaction.py`，配 `tests/security/benchmark/test_redaction.py` 和递归秘密扫描（FR-008、FR-030、FR-032，SC-008）
- [X] T007 [P] 实现双方成本与分母适配于 `src/panoptes/eval/benchmark/costs.py`，复用 043 `honest_cost`、`reconcile_attempts` 与未知/null 语义，覆盖供应商内部成本不可比（FR-006、FR-014，SC-003、SC-010）
- [X] T008 实现运行时 OM 配置、endpoint SSRF 校验、参数指纹与真实预检于 `src/panoptes/eval/benchmark/external_config.py`，只读 `OM_API_KEY`/`OM_API_ENDPOINT` 进程环境，首版固定 `temperature=0`、`thinking=true`、`reasoning_effort=medium`，禁止 CLI token、`.env` 和生产模型档案（FR-030、FR-034，SC-012）
- [X] T009 [P] 实现双语 JSON/Markdown 报告基础层于 `src/panoptes/eval/benchmark/report.py`，统一 `pass/fail/not_run`、未知和 BLOCKED 投影，禁止把未执行写成通过（FR-025–FR-029，SC-006–SC-008）

**Checkpoint**: 共享契约、账本、成本、安全和报告语义就绪；所有用户故事可独立实现。

---

## Phase 3: User Story 1 - 双方结果的相似度与差异清单 (Priority: P1) 🎯 离线 MVP

**Goal**: 用录制答案生成“像不像”的逐案报告，不混入正确性结论。

**Independent Test**: 双方共同错误、时间缺失、自由文本和结构化答案均能确定计算，且不需要网络。

- [X] T010 [P] [US1] 先写共同正确/共同错误、三类计数口径冲突、半开区间/点事件/未知时间、空文本、自由文本、缺双语原因和分母反例于 `tests/unit/benchmark/test_similarity.py`、`tests/integration/benchmark/test_similarity_cli.py`（FR-009–FR-011，SC-003、SC-004）
- [X] T011 [P] [US1] 实现结构化结论、实体、检测次数/唯一轨迹/候选实体、状态、动作/结果相似与差异于 `src/panoptes/eval/benchmark/similarity.py`，记录去重/断裂/未知口径，只使用显式 facets，不从文本强行猜测（FR-009，SC-004）
- [X] T012 [P] [US1] 实现 SourceFrameLocator/规范化媒体时间对齐、半开 `[start_s,end_s)` 一对一窗口 IoU、中心与边界误差及独立点事件于 `src/panoptes/eval/benchmark/similarity.py`，单侧缺失或不可信时返回 null（FR-010，SC-004）
- [X] T013 [US1] 实现标注为 `lexical_similarity_not_semantic` 的确定性词元 Jaccard（NFKC、casefold、ASCII 字母数字词元、Han 重叠 bigram、标点分隔、空文本 unknown）及 `{reason_code,detail_zh,detail_en}` 差异原因和固定免责声明于 `src/panoptes/eval/benchmark/similarity.py`（FR-009、FR-011、FR-015）
- [X] T014 [US1] 接通 `scripts/eval_benchmark.py similarity`，生成 `similarity.jsonl` 与双语报告于 `src/panoptes/eval/benchmark/runner.py`、`src/panoptes/eval/benchmark/report.py`，保证回归数据无准确率声明（FR-003–FR-011、FR-016，SC-001、SC-004）

**Checkpoint**: 可以独立回答“双方像不像”，共同错误不会被高相似掩盖。

---

## Phase 4: User Story 2 - Harness 成熟度硬门审计 (Priority: P1)

**Goal**: 从真实或录制轨迹证明我方规划、工具、执行、证据、覆盖、测量、恢复和交付是否可信。

**Independent Test**: 合法与作弊轨迹均可被逐项审计，无需竞品或真实模型。

- [X] T015 [P] [US2] 先写空规划、重复子目标、计划未执行、错误参数、无效证据、稀疏否定、取消迟到和缺交付反例于 `tests/unit/benchmark/test_harness_audit.py`、`tests/integration/benchmark/test_harness_audit_cli.py`（FR-017–FR-025，SC-006）
- [X] T016 [P] [US2] 实现 TaskContract/QuestionGraph 完整性、planned vs executed 和逐工具 args/why/gain/cost/coverage/result 审计于 `src/panoptes/eval/benchmark/harness_audit.py`（FR-017–FR-019）
- [X] T017 [P] [US2] 实现证据三元组、引用内容支持、覆盖密度、对照有效性、实体对测量和冲突并列审计于 `src/panoptes/eval/benchmark/harness_audit.py`（FR-020–FR-022，SC-006）
- [X] T018 [US2] 实现取消/恢复/幂等/迟到/撤回/重开、停止与真实交付审计于 `src/panoptes/eval/benchmark/harness_audit.py`（FR-023、FR-024，SC-006）
- [X] T019 [US2] 实现 `pass/fail/not_run`、MaturityDecision 与 `scripts/eval_benchmark.py harness-audit` 于 `src/panoptes/eval/benchmark/harness_audit.py`、`src/panoptes/eval/benchmark/report.py`，禁止必需项失败后整体成熟（FR-025，SC-001、SC-006）

**Checkpoint**: 成熟度结论只能由证据硬门形成，不由工具数量、页面或测试数量推断。

---

## Phase 5: User Story 3 - 基于独立答案的真实质量比较 (Priority: P1)

**Goal**: 用 043 评分语义分别判断双方谁更可靠，并保留共同错误与差异原因。

**Independent Test**: 小型独立案例可产生双方 Scorecard、胜负和统计限制，回归输入无法形成独立声明。

- [X] T020 [P] [US3] 先写双方 ScoreInput/Scorecard、共同正确/错误、语义正确证据无效、合理/错误拒答和回归协议反例于 `tests/unit/benchmark/test_quality.py`、`tests/contract/benchmark/test_quality_outcome.py`（FR-005、FR-012–FR-016，SC-005）
- [X] T021 [P] [US3] 实现双方输入到 043 `ScoreInput`/`score_outcome` 的适配于 `src/panoptes/eval/benchmark/quality.py`，不得复制一套宽松严格成功逻辑（FR-012、FR-013）
- [X] T022 [P] [US3] 实现逐案胜负、共同错误、语义/证据/测量/覆盖/遵从差异与不可裁决于 `src/panoptes/eval/benchmark/quality.py`，所有系统生成的 limitations 使用 `{reason_code,detail_zh,detail_en}`（FR-012、FR-015，SC-005）
- [X] T023 [US3] 实现 fresh/regression 输入隔离、独立裁决引用、source_group 聚类统计与 provisional 结论于 `src/panoptes/eval/benchmark/quality.py`、`src/panoptes/eval/benchmark/report.py`（FR-005、FR-016，SC-004、SC-005）
- [X] T024 [US3] 接通 `scripts/eval_benchmark.py quality`，输出 `quality.jsonl`、双方成本和双语报告，所有供应商未知成本保持 null（FR-014、FR-016，SC-001、SC-005、SC-010）

**Checkpoint**: 可以回答“谁更可靠”，但回归数据只能形成观察，不能形成独立优势声明。

---

## Phase 6: User Story 4 - 报告专业性与遵从性盲评 (Priority: P2)

**Goal**: 用统一 rubric 评价双方报告，而不是凭文风、长度或品牌判断专业。

**Independent Test**: 来源隐藏的双方报告由两名复核员独立评分，分歧追加裁决，原始评分不可覆盖。

- [X] T025 [P] [US4] 先写漏交付、范围越界、缺双语、正文模型/品牌/工具来源标识泄漏、单评者、同一评者重复 ID、评分分歧和历史覆盖反例于 `tests/unit/benchmark/test_report_review.py`、`tests/contract/benchmark/test_report_review.py`（FR-026–FR-029，SC-007）
- [X] T026 [P] [US4] 实现独立去标识视图、原 artifact/新视图哈希、模型/品牌/工具来源标识扫描、密封映射与裁决后揭示于 `src/panoptes/eval/benchmark/report_review.py`，原报告不得改写（FR-028，SC-007）
- [X] T027 [P] [US4] 实现两名不同复核员 ID 校验、七维 rubric、双语理由和追加 adjudication 于 `src/panoptes/eval/benchmark/report_review.py`，保留原评分并阻断同一评者重复评分（FR-026–FR-029，SC-007）
- [X] T028 [US4] 实现完整性、证据、清晰度、局限、交付、双语和遵从性硬门于 `src/panoptes/eval/benchmark/report_review.py`，漏交付或强否定越界不得因文风通过（FR-026、FR-027、FR-029）
- [X] T029 [US4] 接通 `scripts/eval_benchmark.py report-review` 与双语报告，单评者只能观察且 `formal_conclusion_allowed=false`（FR-028，SC-001、SC-007）

**Checkpoint**: 报告专业性和遵从性可复核，未满足双评条件时不形成正式结论。

---

## Phase 7: User Story 5 - 安全的 VLX-VR 外部流式对照 (Priority: P2)

**Goal**: 先以模拟服务关闭 SSE、停止、外发、成本和迟到风险，再可选运行真实回归。

**Independent Test**: 全部外部生命周期均可离线故障注入；真实模式缺任一批准时在外部副作用前阻塞。

- [X] T030 [P] [US5] 建立正常流、空 choices、DONE、空答案、坏 JSON、异请求 ID、断流、重复 DONE、超时、累计推理/响应超限和迟到帧 fixture 与测试于 `tests/fixtures/benchmark/vlx_sse_streams.json`、`tests/unit/benchmark/test_sse.py`（FR-032，SC-001、SC-009）
- [X] T031 [P] [US5] 实现增量 SSE 解析与有界状态机于 `src/panoptes/eval/benchmark/sse.py`，限制累计响应/推理字节、事件数、行宽、答案大小、空闲与总时延；空 choices 后仍须 DONE，超限判 invalid_output（FR-032，SC-009）
- [X] T032 [P] [US5] 实现 VLX-VR 请求与净化答案客户端于 `src/panoptes/eval/benchmark/vlx_vr.py`，固定模型、文档路径及 `temperature=0`/`thinking=true`/`reasoning_effort=medium`，HTTPS/无重定向，reasoning 只计数丢弃，usage 未知为 null（FR-030、FR-032，SC-008、SC-010）
- [X] T033 [US5] 实现公开请求 ID 关联、远程 `/stop`、取消/重启/新修订迟到隔离和新 attempt 成本批准于 `src/panoptes/eval/benchmark/vlx_vr.py`、`src/panoptes/eval/benchmark/runner.py`；默认发送后不自动重试（FR-033、FR-034，SC-009、SC-012）
- [X] T034 [P] [US5] 实现 MediaEgressPort 与 S3 临时副本生命周期于 `src/panoptes/eval/benchmark/media_egress.py`，限时 URL 只存 hash、结束 finally 删除、LocalStorage/私网阻塞；增加启动/外发前孤儿扫描、跨进程持久 quarantine 与崩溃重试清理，未确认删除前禁止所有新外发（FR-031，SC-008）
- [X] T035 [P] [US5] 实现真实调用前 L0 attestation 门于 `src/panoptes/eval/benchmark/l0_guard.py`，校验全时覆盖与对照成本，L0 内容不得进入外部请求（FR-035，SC-011）
- [X] T036 [US5] 实现 fake/real 两种执行器、hash 绑定成本/素材预检与分母守恒于 `src/panoptes/eval/benchmark/runner.py`，预检同时扫描未解决 quarantine 和孤儿副本；缺配置、预算、批准或清理未闭环时在任何媒体和付费副作用前 BLOCKED（FR-006、FR-031、FR-034，SC-003、SC-012）
- [X] T037 [US5] 接通 `scripts/eval_benchmark.py vlx-run` 默认离线与显式 `--real`，输出净化 ExternalCallManifest、答案 artifact 和退出码 0/1/2/3/4 于 `scripts/eval_benchmark.py`、`src/panoptes/eval/benchmark/report.py`（FR-032–FR-036，SC-001、SC-012）
- [X] T038 [P] [US5] 增加 SSRF、重定向、跨租户、签名 URL、凭证、原始思维链、过期副本与清理失败安全测试于 `tests/security/benchmark/test_external_security.py`（FR-008、FR-030–FR-033，SC-008）
- [X] T039 [US5] 完成 fake SSE→答案→配对→取消/停止→删除副本→双语报告的端到端测试于 `tests/integration/benchmark/test_external_end_to_end.py`，补进程崩溃后的孤儿副本重试、quarantine 跨进程阻塞与解除，断言真实网络调用为 0（FR-031–FR-036，SC-001、SC-008–SC-012）

**Checkpoint**: 不接触真实服务即可证明外部链路的协议、降级、安全和成本语义；真实运行仍未验证。

---

## Phase 8: Polish & Cross-Cutting Concerns

**Purpose**: 全量追溯、离线 Gate、文档与真实运行边界收口。

- [X] T040 [P] 生成并校验 FR/SC→任务→测试→证据追溯矩阵于 `specs/044-benchmark-vlx-harness/traceability.json`、`scripts/check_benchmark_traceability.py`，36 FR/12 SC 不得有无主项
- [X] T041 按 `specs/044-benchmark-vlx-harness/quickstart.md` 运行全部离线入口与回放，保存命令、日志和未执行项于 `specs/044-benchmark-vlx-harness/validation.md`（SC-001–SC-012）
- [X] T042 [P] 运行 `ruff check src/panoptes/eval/benchmark scripts/eval_benchmark.py tests` 与 scoped `pytest tests/unit/benchmark tests/contract/benchmark tests/integration/benchmark tests/security/benchmark -q`，修复本特性导致的失败（SC-001、SC-002）
- [X] T043 验证真实模式缺新凭证、endpoint、预算、素材或 L0 时均在外部副作用前 BLOCKED，并更新 `specs/044-benchmark-vlx-harness/quickstart.md`、`docs/competitive/vlx-vr.md` 与 `docs/architecture.md` 的真实边界（FR-030–FR-036，SC-012）
- [ ] T044 [US5] 在操作者提供轮换后的凭证、实际 endpoint、hash 绑定预算和逐案媒体批准后，运行最多 20 个真实回归案例，保存双方逐例结果、失败、成本与局限于 `var/eval/benchmark-vlx-harness/vlx-real/`、`specs/044-benchmark-vlx-harness/validation.md`；缺任一条件保持 BLOCKED，禁止调用聊天中暴露的令牌（FR-005、FR-012–FR-016、FR-030–FR-036，SC-005、SC-008–SC-012）
- [X] T045 审查最终 diff、并行工作区改动、追溯矩阵与发布清单，确认无无关文件、秘密、前端或生产引擎旁路，并据实更新 `AGENTS.md`、`specs/_registry/README.md`、`specs/044-benchmark-vlx-harness/validation.md`（全部 FR/SC）

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup**: T001–T003；先证明隔离与契约门可以判红。
- **Foundational**: T004–T009 阻塞所有故事；T004→T005/T007/T008/T009，T006 可并行。
- **US1 相似度**: T010 先失败，T011/T012 可并行，T013→T014。
- **US2 Harness**: T015 先失败，T016/T017 可并行，T018→T019；只消费真实/录制事实，不依赖 VLX。
- **US3 真实质量**: T020 先失败，T021/T022 可并行，T023→T024；依赖 T004–T007 与 043 评分库。
- **US4 报告盲评**: T025 先失败，T026/T027 可并行，T028→T029。
- **US5 外部模拟链**: T030→T031→T032/T033；T034/T035 可并行；T036→T037→T039，T038 可并行。
- **Polish**: T040 可提前维护；T041/T042 等离线实现；T044 是独立真实批准门，不阻塞 T001–T043；T045 最后。

### Parallel Workstreams

```text
Stream A（基础）: T001/T002/T003 → T004–T009
Stream B（相似度）: T010 → (T011 ∥ T012) → T013 → T014
Stream C（Harness）: T015 → (T016 ∥ T017) → T018 → T019
Stream D（质量）: T020 → (T021 ∥ T022) → T023 → T024
Stream E（盲评）: T025 → (T026 ∥ T027) → T028 → T029
Stream F（外部链）: T030 → T031 → T032 → T033 → T036 → T037 → T039
                    (T034 ∥ T035 ∥ T038)
```

### Parallel Examples

- US1：T011 与 T012 可并行；T013 等待两者。
- US2：T016 与 T017 可并行；T018 等待实际执行与证据契约。
- US3：T021 与 T022 可并行，但 T022 只能形成差异投影，最终 Scorecard 由 T021 统一产生。
- US4：T026 与 T027 可并行；T028 的遵从硬门不能被盲评分覆盖。
- US5：T034 与 T035 可并行；T038 可与客户端实现并行，T039 必须等全部外部组件。

---

## Implementation Strategy

1. **MVP（US1）**: Setup + Foundation + 相似度，先证明可以稳定比较录制答案且不会误称准确率。
2. **可信度扩展（US2/US3）**: Harness 硬门与 043 真实质量适配，回答“我方是否成熟、双方谁更可靠”。
3. **专业性扩展（US4）**: 双评者报告盲评与遵从性。
4. **外部机制（US5 模拟）**: SSE/stop/媒体外发/成本/迟到全部故障注入，默认零网络。
5. **真实回归（T044）**: 仅在独立批准后执行；失败与竞品优势原样保留，单例和回归均不得外推为独立质量结论。

## FR / SC Coverage Index

| 范围 | 承接任务 |
|---|---|
| FR-001–FR-008 后台边界、配对、协议与出处 | T001–T009、T020–T024、T040 |
| FR-009–FR-016 相似度、真实质量与成本 | T010–T014、T020–T024、T044 |
| FR-017–FR-025 Harness 规划、执行、证据、覆盖、生命周期与交付 | T015–T019、T028–T029 |
| FR-026–FR-029 报告专业性与遵从性 | T009、T025–T029 |
| FR-030–FR-036 外部凭证、媒体、SSE、停止、成本、L0 与模拟链 | T008、T030–T039、T043–T044 |
| SC-001–SC-004 离线、隔离、分母与相似度口径 | T001–T014、T020–T024、T030–T042 |
| SC-005–SC-007 真实质量、Harness 与报告 | T015–T029、T040–T041、T044–T045 |
| SC-008–SC-012 秘密、停止、成本、L0 与真实预检 | T006–T008、T030–T044 |

## Notes

- 每个任务必须附对应测试与证据；fixture 完成不等于真实模型质量通过。
- 真实运行需要用户批准成本与素材；未运行写 BLOCKED/UNMEASURED。
- 同文件任务默认串行，即使标在不同工作流；集成者必须审查最终 diff 并运行相关测试。
- 不提交无关工作区改动，不读取或打印秘密，不用 `git add -A`。
