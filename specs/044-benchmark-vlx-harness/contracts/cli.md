# 后台 CLI 契约：044 竞争结果对比与 Harness 成熟度评估

## 1. 边界

- 仅后台命令和评测产物；无 FastAPI 路由、前端页面、导航、生产模型档案或 Agent 工具注册。
- 默认命令全部离线。只有 `vlx-run --real` 可以访问外部网络，且必须独立通过配置、成本、媒体和 L0 预检。
- 访问令牌只允许从进程环境 `OM_API_KEY` 读取，不得作为 CLI 参数、输入 JSON 字段或输出内容。endpoint 从 `OM_API_ENDPOINT` 读取。
- 真实运行不读取 `.env`、既有模型档案或前端配置，避免把外部对照凭证误接入生产。

## 2. 命令

### 2.1 相似度

```bash
python3 scripts/eval_benchmark.py similarity \
  --input specs/044-benchmark-vlx-harness/eval/paired-fixture.json \
  --out var/eval/benchmark-vlx-harness/similarity-demo
```

读取双方录制答案，输出逐案相似、冲突、未知和时间比较。退出码 0 只表示计算完成，不表示任何一方正确。

### 2.2 真实质量

```bash
python3 scripts/eval_benchmark.py quality \
  --input specs/044-benchmark-vlx-harness/eval/paired-fixture.json \
  --out var/eval/benchmark-vlx-harness/quality-demo
```

复用 043 Scorecard。`protocol_mode=non_independent_regression` 时独立质量声明必须为 false；fresh 必须提供独立裁决引用。

### 2.3 Harness 审计

```bash
python3 scripts/eval_benchmark.py harness-audit \
  --input specs/044-benchmark-vlx-harness/eval/harness-trace-fixture.json \
  --out var/eval/benchmark-vlx-harness/harness-demo
```

输出逐项 `pass/fail/not_run` 与证据。`not_run` 不等于通过；任一必需项未通过时不能输出整体成熟。

### 2.4 报告盲评

```bash
python3 scripts/eval_benchmark.py report-review \
  --input specs/044-benchmark-vlx-harness/eval/report-review-fixture.json \
  --out var/eval/benchmark-vlx-harness/review-demo
```

验证来源隐藏、两名独立复核员、分维度评分和追加裁决。缺少第二评者时只能输出观察，`formal_conclusion_allowed=false`。

### 2.5 外部流式调用

离线重放（默认）：

```bash
python3 scripts/eval_benchmark.py vlx-run \
  --input tests/fixtures/benchmark/vlx_sse_streams.json \
  --out var/eval/benchmark-vlx-harness/vlx-fake
```

真实调用（显式批准）：

```bash
OM_API_KEY=<由操作者在当前进程中安全注入> \
OM_API_ENDPOINT=<开发者平台实际 endpoint> \
python3 scripts/eval_benchmark.py vlx-run --real \
  --input <冻结的真实对照输入.json> \
  --cost-approval <hash 绑定的成本批准.json> \
  --out var/eval/benchmark-vlx-harness/vlx-real
```

真实模式额外要求：

1. 输入逐案包含 tenant/user/case/attempt、媒体与题面指纹、L0 attestation、外发批准；
2. 当前存储可创建临时 S3 外发副本，公网 HTTPS 地址可被供应商读取；
3. 成本批准的配置 hash、案例数、调用上限与本次运行完全一致；
4. 默认不自动重试；新增 attempt 必须重新批准；
5. 结束或取消后删除临时副本，清理失败返回非零并禁止继续新的外发。

真实输入 JSON 的 `cases` 每项必须含 `external_attempt_id/case_id/tenant_id/user_id/task_id/question/source_path/source_content_sha256/duration_s/media_approval_ref/l0_attestation`；`source_path` 只能位于 `PANOPTES_BENCHMARK_MEDIA_ROOT` 内，用于创建临时副本，不直接发送给供应商。`task_id` 为可选的外发键作用域，缺省时使用 attempt id。

成本批准文件必须同时包含 `cost_estimate` 与 `cost_approval`，并通过 043 的配置 hash、estimate hash、金额、余额、币种和批准引用校验。真实模式使用 `PANOPTES_S3_ENDPOINT/BUCKET/ACCESS_KEY/SECRET_KEY` 创建临时副本；可另配 `PANOPTES_S3_REGION/SECURE`。任何凭证或存储秘密都只经当前进程环境注入。

## 3. 输出

每个输出目录可以包含：

```text
run.json                 # BenchmarkRun 与双方 PairedAttempt
similarity.jsonl         # 逐案 SimilarityResult
quality.jsonl            # 逐案 QualityOutcome
harness-audit.json       # 我方逐项审计
report-review.json       # 盲评与追加裁决
external-call.json       # 净化 SSE/stop/外发生命周期
report.zh.md             # 中文对比与局限
report.en.md             # English comparison and limitations
```

输出中不得出现：

- API key、Authorization、完整签名 URL 或任何等价秘密；
- 原始推理增量或思维链；
- 供应商未公开用量的数值 0；
- 只有计划没有执行的“已调用工具”；
- 回归数据上的独立准确率、成熟或优势声明。

## 4. 退出码

| 码 | 含义 |
|---|---|
| 0 | 请求的离线计算或真实运行完成；不代表质量优势 |
| 1 | 输入、schema、评分或必需审计门失败 |
| 2 | 配置、凭证、成本、媒体、L0 或存储预检阻塞，未产生外部副作用 |
| 3 | 外部调用、取消/停止或媒体清理失败；保留已完成部分与风险 |
| 4 | 未预期的内部错误；不得写成正常空结果 |

## 5. 真实运行状态

当前真实运行保持 `BLOCKED`，直到操作者提供轮换后的凭证、实际 endpoint、hash 绑定预算和逐案媒体外发批准。不得使用聊天中已经暴露的访问令牌。
