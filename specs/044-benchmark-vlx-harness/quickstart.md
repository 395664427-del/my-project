# Quickstart: 后台竞争结果对比与 Harness 成熟度评估

本指南验证 044 的离线端到端能力，以及如何安全地解锁可选真实回归。**当前真实 VLX-VR 调用保持 BLOCKED**；不得使用聊天中已经暴露的访问令牌。

## 1. 前置条件

- Python 3.11+，仓库依赖已安装；
- 不需要前端、数据库迁移、真实模型凭证或网络；
- 运行产物写入被忽略的 `var/eval/benchmark-vlx-harness/`；
- 不读取或写入 `.env`、既有模型档案或任何凭证文件。

## 2. Schema 与隔离验证

```bash
pytest tests/contract/benchmark -q
python3 scripts/check_benchmark_isolation.py
```

预期：

- 所有契约实例通过；
- `web/`、生产模型档案、Agent 工具和生产执行循环没有新增项；
- 秘密、完整签名 URL 和原始思维链扫描无命中；
- 发现计划冒充执行、`not_run` 折算通过或未知用量填零时测试失败。

## 3. 离线单元与集成验证

```bash
pytest tests/unit/benchmark tests/integration/benchmark tests/security/benchmark -q
```

应覆盖：

- 双方共同正确、共同错误、单方获胜、未知时间和缺失证据；
- 规划、计划/执行、工具、覆盖、测量、取消、恢复、停止和交付反例；
- SSE 正常流、空 choices、`[DONE]`、空答案、坏帧、断流、超时、停止失败和迟到帧；
- 临时外发副本创建、到期、删除与删除失败；
- 默认测试没有真实网络调用。

## 4. 运行四个离线入口

```bash
python3 scripts/eval_benchmark.py similarity \
  --input specs/044-benchmark-vlx-harness/eval/paired-fixture.json \
  --out var/eval/benchmark-vlx-harness/similarity-demo

python3 scripts/eval_benchmark.py quality \
  --input specs/044-benchmark-vlx-harness/eval/paired-fixture.json \
  --out var/eval/benchmark-vlx-harness/quality-demo

python3 scripts/eval_benchmark.py harness-audit \
  --input specs/044-benchmark-vlx-harness/eval/harness-trace-fixture.json \
  --out var/eval/benchmark-vlx-harness/harness-demo

python3 scripts/eval_benchmark.py report-review \
  --input specs/044-benchmark-vlx-harness/eval/report-review-fixture.json \
  --out var/eval/benchmark-vlx-harness/review-demo
```

预期：

- `similarity.jsonl` 含固定免责声明，不能推出准确率；
- `quality.jsonl` 分别呈现双方语义、时间、测量、证据与逐案胜负；回归数据没有独立质量声明；
- `harness-audit.json` 每项均有 `pass/fail/not_run` 和证据，必需项失败时不显示整体成熟；
- `report-review.json` 保留两位复核员原评分及追加裁决；
- `report.zh.md` 与 `report.en.md` 同时生成。

## 5. 模拟外部流式链

```bash
python3 scripts/eval_benchmark.py vlx-run \
  --input tests/fixtures/benchmark/vlx_sse_streams.json \
  --out var/eval/benchmark-vlx-harness/vlx-fake
```

预期：

- 仅答案增量进入 AnswerArtifact；
- 推理文本只形成 `reasoning_chars_discarded` 计数；
- 空 choices 后仍需 `[DONE]` 才算正常完成；
- 取消后尝试远程 stop，迟到内容不能覆盖新状态；
- 停止或清理失败返回非零并保留风险，不写成成功。

## 6. 验证真实运行预检会阻塞

在没有有效配置的环境中执行真实模式，预期在发送任何媒体或付费请求前返回退出码 2 和 `BLOCKED`：

```bash
python3 scripts/eval_benchmark.py vlx-run --real \
  --input specs/044-benchmark-vlx-harness/eval/paired-fixture.json \
  --cost-approval specs/044-benchmark-vlx-harness/eval/missing-cost-approval.json \
  --out var/eval/benchmark-vlx-harness/vlx-blocked
```

这里使用不存在的批准文件来验证 fail-closed；不得为了通过预检而创建全零或假批准。

## 7. 可选真实回归

真实运行必须先由操作者完成：

1. 撤销已暴露令牌并创建新令牌，在当前进程安全注入 `OM_API_KEY`；
2. 从开发者平台取得实际 `OM_API_ENDPOINT`；
3. 冻结案例、双方配置、调用次数与额度批准；
4. 为每个案例提供 tenant/user/attempt 绑定的媒体外发批准；
5. 准备可用的公网 HTTPS S3 兼容存储及临时副本清理权限；
6. 提供有效 L0 全时覆盖 attestation，且确认其内容不会传给竞品。

命令格式见 [contracts/cli.md](./contracts/cli.md)。真实输出只能标为已批准样本上的回归观察；独立质量声明仍需独立 GT/人工裁决、逐例结果和统计区间。

### 7.1 真实输入格式

真实输入 JSON 使用 `cases` 数组，最多 20 项。每项必须包含：

```json
{
  "external_attempt_id": "vlx_case_001",
  "case_id": "case_001",
  "tenant_id": "tenant_scope",
  "user_id": "user_scope",
  "task_id": "task_scope",
  "question": "要比较的问题",
  "source_path": "/approved/media-root/case_001.mp4",
  "source_content_sha256": "<媒体实际 SHA-256>",
  "duration_s": 12.0,
  "media_approval_ref": "<逐案外发批准引用>",
  "l0_attestation": "<符合 L0 契约的完整对象>"
}
```

`source_path` 必须位于 `PANOPTES_BENCHMARK_MEDIA_ROOT` 内，仅用于创建临时 S3 副本，绝不作为供应商 URL 发送。实际外发地址由临时副本生成，调用结束后删除。

`--cost-approval` 文件必须同时含 `cost_estimate` 与 `cost_approval`，并满足 043 的配置 hash、estimate hash、金额、余额、币种和批准引用校验。首版调用参数固定为 `temperature=0`、`thinking=true`、`reasoning_effort=medium`；参数变化需要新的配置代际。

所需 S3 环境为 `PANOPTES_S3_ENDPOINT/BUCKET/ACCESS_KEY/SECRET_KEY`，另可配置 `PANOPTES_S3_REGION/SECURE`。这些值只由操作者在当前进程安全注入，不写入输入文件、命令参数、文档或报告。

## 8. 验收边界

- **可以宣称**：后台外挂的离线机制、模拟流式链、相似度、配对评分、Harness 审计和报告评审已通过指定测试。
- **不能宣称**：真实 VLX-VR 已跑通、我方准确率更高、Harness 已成熟或报告在所有领域都专业。
- 若竞品在真实回归中更好，必须原样保留；不得删除负结果或只展示我方获胜案例。
