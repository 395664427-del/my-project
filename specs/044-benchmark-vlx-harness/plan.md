# Implementation Plan: 后台竞争结果对比与 Harness 成熟度评估

**Branch**: `044-benchmark-vlx-harness` | **Date**: 2026-11-17 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/044-benchmark-vlx-harness/spec.md`；技术决策见 [research.md](./research.md)。

> **状态**：本文是设计与任务分解，不代表真实 VLX-VR 已调用、双方质量已比较或 Harness 已成熟。真实运行在新凭证、endpoint、预算和媒体批准前保持 `BLOCKED`。

## Summary

在现有评测层新增独立后台包与 CLI，完成四类互补评估：

1. **相似度**：双方结论、对象、数量、状态、时间和证据描述是否接近，明确“相似不代表正确”；
2. **真实质量**：在独立 GT 或人工裁决下比较语义、时间、测量、证据、成本与逐案胜负；
3. **Harness 审计**：用真实轨迹检查我方规划、工具、执行、证据、覆盖、测量、恢复、停止与交付；
4. **报告盲评**：用统一标尺评估完整性、证据性、清晰度、局限、双语和遵从性。

外部 VLX-VR 仅由显式 benchmark runner 调用。生产 Agent、工具目录、模型档案、数据库和前端均不修改。默认使用录制答案与模拟 SSE，真实网络是独立批准门。

## Technical Context

**Language/Version**: Python 3.11+。

**Primary Dependencies**: 现有 Pydantic v2、requests、jsonschema、PyYAML、043 `eval/investigation` 的评分/分母/统计/成本组件、平台 `validate_endpoint`/`redact` 与 S3Storage；不新增第三方包、Web 框架或 Agent 框架。

**Storage**: 版本化 JSON/JSONL + 双语 Markdown；运行产物写入被忽略的 `var/eval/benchmark-vlx-harness/`，schema 与冻结 fixture 在 `specs/044-benchmark-vlx-harness/`。**无数据库迁移、无新 Trace/Run Store**。

**Testing**: pytest unit / contract / integration / security / regression；模拟外部 transport 与 SSE fixture；真实网络和付费模型不进入默认测试。

**Target Platform**: Linux/macOS 后台 CLI 与离线评测库；真实外发仅支持经批准的公网 HTTPS S3 兼容存储，LocalStorage/私网地址阻塞。

**Project Type**: 单仓 Python 库 + 后台 CLI；无前端、无生产 API、无生产 Provider。

**Performance Goals**:
- 100 个配对案例的确定性相似度与审计投影在普通开发机 ≤5 秒（provisional，不含媒体处理与模型调用）。
- 外部调用默认并发 1、可配置上限 4；连接、读取、空闲、总时延、累计响应字节、累计丢弃推理字节、SSE 事件数、行宽和答案大小均有硬上限。
- 默认不自动重试；每个真实 attempt 必须有独立成本批准与幂等身份。

**Constraints**: 宪法 I–XII；无前端改动；相似度不作准确率；竞品不作 gold；原始思维链不进入产物；系统生成的原因/局限统一 `reason_code + detail_zh + detail_en`；未知用量为 null；失败保留分母；真实视觉调用前 L0 全时覆盖且不得泄露给竞品；私有媒体仅用临时副本和限时地址；真实运行缺任一批准即阻塞。首版外部参数固定 `temperature=0`、`thinking=true`、`reasoning_effort=medium`。

**Scale/Scope**: 离线支持至少 100 案例 × 双方 × 5 次尝试的追加分录；首批真实回归最多 20 个已批准案例、每方 1 次，实际数量由成本批准决定。首版仅 VLX-VR，不接 Flow/Seek、不做实时在线、不评竞品内部 Harness。

## Constitution Check

*GATE: 按 v1.4.0 原则 I–XII，在 Phase 0 research 与 Phase 1 design 后各复核一次。*

| 原则 | 判定 | 本计划如何满足 / 验证 |
|---|---|---|
| **I 证据链优先** | ✅ PASS（实现门） | 语义正确性与证据路径分开评分；高风险事件仍需帧区间+测量+原话；竞品答案和推理增量都不是证据。 |
| **II 免费信号先行** | ✅ PASS（实现门） | 真实外部视觉调用前必须有 L0 全时覆盖与对照成本；L0 不传给竞品、不影响选案；缺失即阻断。 |
| **III 测量 vs 语义** | ✅ PASS（实现门） | VLX 只作外部语义答案臂；我方检测/轨迹/几何保持测量裁决，不能用竞品文本替代测量或定量结论。 |
| **IV 双语完备** | ✅ PASS（实现门） | CLI 错误、审计状态说明和双语对比报告同批 zh/en；无前端不等于豁免。 |
| **V 诚实降级** | ✅ PASS（实现门） | 断流、空答案、超时、取消、停止失败、未执行和用量未知均显式保留，不写成未检出、成功或零成本。 |
| **VI 对照组与回归** | ✅ PASS（实现门） | 自产结果只作回归；独立 GT/双评裁决才支持质量声明；真实 Provider 单独成组，不进入同模型简单基线 max。 |
| **VII 场景包边界** | ✅ PASS | 不修改 P0–P6、场景词、阈值或提示词；评分 rubric 与适配器是通用评测资产。 |
| **VIII 凭证纪律** | ✅ PASS（实现门） | 凭证仅运行时环境注入；SSRF/HTTPS/无重定向/脱敏；签名 URL 与原始推理文本不落盘；秘密扫描为硬门。 |
| **IX 不以阶段/档位拒绝任务** | ✅ PASS | 本特性不是用户生产入口，不新增意图/档位/执行路径；现有用户请求不被拦截或改写。 |
| **X 决策权归属** | ✅ PASS（结构门） | 不注册 Agent 工具或第二执行器；生产循环/计划生成零改动，以结构指纹和目录扫描证明。 |
| **XI 记忆与时间线** | ✅ PASS（实现门） | 原始回答与评分修订不可变、带出处；竞品历史不进入 fresh；摘要不替代证据或时间线。 |
| **XII 单一事实轨迹** | ✅ PASS（实现门） | 复用 043 append-only attempt/evaluation 账本；planned/executed 不混；不保存或展示原始思维链。 |

**门禁结论**：设计无不可接受的宪法冲突。所有“实现门”必须由后续契约、反例和真实证据关闭，不能由本文直接宣称通过。

## Project Structure

### Documentation (this feature)

```text
specs/044-benchmark-vlx-harness/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── checklists/requirements.md
├── contracts/
│   ├── benchmark-run.schema.json
│   ├── similarity-result.schema.json
│   ├── quality-outcome.schema.json
│   ├── harness-audit.schema.json
│   ├── report-review.schema.json
│   ├── external-call-manifest.schema.json
│   └── cli.md
├── eval/
│   ├── README.md
│   ├── paired-fixture.json
│   ├── harness-trace-fixture.json
│   └── report-review-fixture.json
└── tasks.md                 # 由 /speckit-tasks 生成
```

### Source Code (repository root)

```text
src/panoptes/eval/benchmark/
├── __init__.py              # 版本与公开只读投影，不注册生产 Provider
├── contracts.py             # BenchmarkRun/PairedAttempt/AnswerArtifact 等 typed contracts
├── similarity.py            # 结构化字段、三类计数、词元和半开区间时间相似/冲突/未知
├── quality.py               # 043 ScoreInput/score_outcome 配对适配与胜负原因
├── harness_audit.py         # 规划→执行→证据→覆盖→停止/交付硬门
├── report_review.py         # 来源隐藏包、双人 rubric 与追加裁决
├── costs.py                 # 双方 honest_cost 配对与不可比较维度
├── external_config.py       # 运行时 OM 配置、endpoint 校验、冻结指纹
├── vlx_vr.py                # 有界 SSE 客户端、答案累积、公开请求 ID 与远程 stop
├── sse.py                   # 增量 data 帧解析、行宽/事件/答案上限与状态机
├── media_egress.py          # MediaEgressPort、临时 S3 副本、限时 URL、结束删除
├── l0_guard.py              # 真实调用前 L0 attestation 硬门，不向外部泄露内容
├── runner.py                # 双方配对、分母守恒、幂等、取消/恢复与 fake executor
├── redaction.py             # 凭证/签名 URL/请求头/原始思维链净化
└── report.py                # JSON/JSONL + zh/en Markdown 对比和成熟度报告

scripts/
├── eval_benchmark.py        # similarity/quality/harness-audit/report-review/vlx-run
└── check_benchmark_isolation.py # 前端/生产目录零增长、无新执行器、无秘密扫描

tests/
├── unit/benchmark/
├── contract/benchmark/
├── integration/benchmark/
├── security/benchmark/
└── fixtures/benchmark/
    ├── paired_answers.json
    ├── harness_traces.json
    ├── report_reviews.json
    └── vlx_sse_streams.json
```

**Structure Decision**: 044 只新增评测包、后台脚本和测试。`platform/`、`agent/`、`web/`、数据库迁移均不在本特性写入范围；043 提供评分与账本库，双方通过明确数据契约组合。

## Data and Execution Flow

```text
冻结案例 + 我方结果 + 外部答案（录制或真实）
                    │
                    ▼
        PairedAttempt / provenance / 分母守恒
                    │
        ┌───────────┼─────────────┬──────────────┐
        ▼           ▼             ▼              ▼
   Similarity   043 Quality   HarnessAudit   ReportReview
   （像不像）   （谁更可靠）   （我方是否成熟） （是否专业/遵从）
        └───────────┴─────────────┴──────────────┘
                    │
                    ▼
       JSONL + 双语报告（只读评测产物，不进前台）
```

真实外部路径单独执行：

```text
成本/素材/L0/endpoint 预检
   → 临时外发副本 + 限时 URL
   → VLX-VR SSE（只保留答案增量）
   → 正常 DONE / 失败 / 取消 + stop
   → 删除外发副本 + 净化 manifest + 配对评分
```

## Delivery Phases and Gates

| 阶段 | 主要交付 | 强制退出条件 |
|---|---|---|
| **P0 契约与隔离** | 注册、schema、fixture、目录边界、无数据库/前端 | 36 FR/12 SC 有任务映射；秘密扫描与生产零增长门可判红 |
| **P1 离线结果评估** | 相似度、043 质量适配、分母、成本、逐案胜负 | 共同错误不被相似度掩盖；未知不填零；回放零差异 |
| **P2 Harness 与报告** | 规划/执行/证据/覆盖审计、盲评与裁决 | 计划冒充执行、not_run 折算通过、漏交付/越界均被反例拦截 |
| **P3 外部模拟链** | SSE、stop、取消、迟到、外发副本生命周期、成本门 | 全部 fake SSE 与安全反例通过，默认测试零网络 |
| **P4 可选真实回归** | 小批量已批准 VLX-VR 对照与双语报告 | 新凭证+endpoint+预算+素材批准齐全；缺一项 BLOCKED；单例不得宣称优势 |

## Testing Strategy

1. **纯函数/属性**：字段与时间相似度、IoU/MAE、未知成本、分母、指纹、状态机和盲评裁决。
2. **契约**：全部 JSON Schema、双语输出、追加修订、无效来源/权限、无生产目录增长。
3. **轨迹反例**：空规划、重复子目标、计划未执行、错误参数、无效测量、稀疏否定、取消迟到和缺交付。
4. **SSE 故障注入**：正常、空 choices、DONE、空答案、坏 JSON、不同请求 ID、断流、重复 DONE、超时、stop 失败、迟到帧。
5. **安全**：token/Authorization/签名 URL/原始思维链扫描，SSRF、重定向、跨租户、过期与清理失败。
6. **真实 Gate**：仅显式 `--real` 且批准齐全；真实结果只写验证记录，不进入默认测试或独立质量认证分母。

## Risks and Mitigations

| 风险 | 早期信号 | 缓解 / 停止规则 |
|---|---|---|
| 相似度被误读为准确率 | 报告出现“更像所以更好” | 强制口径字段；无 GT 时质量结论为 null |
| 评测器成为第二生产入口 | 新增工具注册、模型档案、Agent import | 结构隔离脚本与依赖白名单；发现即阻断 |
| 原始思维链或凭证泄漏 | manifest 出现 reasoning 文本、Authorization、token | 只计数推理字符；字段白名单与秘密扫描；命中即失败 |
| 重复计费 | 网络失败后自动重发、重复 attempt key | 默认不重试；新 attempt 新批准；追加式幂等门 |
| 媒体链接长期有效 | 使用原片永久 URL、结束未清理、进程崩溃留下副本 | 临时副本、限时 URL、finally 删除 + 启动/外发前孤儿扫描；共享目录持久 quarantine；未确认删除前禁止所有新外发 |
| 双方输出都漂亮但都错误 | 高相似、高文风分、低 GT 分 | 语义/证据/质量分表，禁止单一总分 |
| 竞品内部成本不可得 | usage 缺失、无工具轨迹 | 标 `not_comparable/null`，只比较可得的墙钟和公开请求数 |

## Complexity Tracking

| 决策 | 为什么需要 | 更简方案被否决的理由 |
|---|---|---|
| 临时外发副本 + 限时 presigned URL | VLX-VR 不接受本地路径或平台文件 ID，必须提供供应商可读 URL | 永久公开原片或长期使用原始 token 风险更高；临时副本结束后删除可提前失效 |
| 新评测包而非复用生产 Provider | 目标是外部基准而非产品能力 | Provider 注册会进入工具/能力投影，容易形成第二执行入口 |
| JSON/JSONL 产物而非新表 | 044 是独立离线外挂，043 已支持不可变评测 artifact | 新表会增加迁移与第二权威，且无生产查询需求 |
| 默认不自动重试 | 外部接口无幂等键，重发可能重复计费 | 新 attempt + 新成本批准才能证明操作者接受额外费用 |

## Post-Design Constitution Re-check

| 原则组 | 设计后结论 | 必须保留到 tasks/validation 的证据 |
|---|---|---|
| I / III / V / VI | PASS（实现门） | 语义与证据分表、共同错误反例、失败分母、独立 GT/回归隔离、未知成本 |
| II / VII / IX / X | PASS（结构门） | L0 attestation、场景包零改动、生产循环与计划生成零改动、无新执行入口 |
| IV / VIII / XI / XII | PASS（实现门） | 双语报告、秘密/URL/思维链扫描、不可变出处、追加账本与取消迟到反例 |

**结论**：可以进入 `/speckit-tasks`。真实外部调用仍不是默认交付已完成项；离线机制全部通过后，只能在批准配置下运行真实回归并如实记录结果。
