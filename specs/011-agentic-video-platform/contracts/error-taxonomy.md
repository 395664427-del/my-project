# 错误分类与诚实降级契约

> 目标：让“不可用 / 无结果 / 未检出 / 低置信 / 被跳过”在 API、UI、运行记录中使用同一套稳定分类。
> 禁止把失败写成成功，禁止把“没查”写成“没有”。

## 1. 错误对象

沿用 003 的错误形状：

```json
{
  "error": {
    "code": "capability_unavailable",
    "message": "视觉能力当前不可用；已保留检索结果。",
    "message_en": "Vision capability is unavailable; retrieval results are preserved.",
    "request_id": "req_...",
    "lang": "zh",
    "retryable": false,
    "details": {"capability_id": "llm.vision.default", "attempted": ["central", "edge"]}
  }
}
```

- `code` 稳定、机器可读；`message/message_en` 必须成对。
- `request_id` 用于审计；`details` 只放非敏感信息。
- 错误不得包含密钥、base_url 凭证、完整 prompt 或原始视频路径（按需受权除外）。

## 2. 错误码

| code | HTTP | 含义 | 可重试 | UI/Agent 行为 |
|---|---|---|---|---|
| `unsupported` | 200/422 | 超出平台能力 | 否 | 说明边界，给替代路径；不硬猜 |
| `clarification_required` | 200 | 缺槽位/多意图/约束冲突 | 否 | 追问；不启动高成本动作 |
| `invalid_input` | 422 | 参数/格式/范围非法 | 否 | 指出字段与修正方式 |
| `not_found` | 404 | 不存在或无权（同形） | 否 | 不泄漏存在性 |
| `permission_denied` | 403 | 角色/租户/确认不足 | 否 | 说明所需权限/确认 |
| `confirmation_required` | 409 | 写操作/高成本动作待确认 | 否 | 返回计划/确认令牌 |
| `confirmation_expired` | 409 | 确认令牌过期/计划变更 | 是（重新确认） | 重新展示计划 |
| `capability_unavailable` | 503 | 能力未配置/未部署/不健康 | 是（按降级链） | 明确“不可用”，给替代路径 |
| `model_not_configured` | 422 | 无可用模型档案/未通过多模态测试 | 否 | 引导配置/测试模型 |
| `vision_unavailable` | 503 | 视觉能力缺失 | 是 | 不猜画面；建议文本/检索路径 |
| `index_unavailable` | 503 | 检索/索引/向量服务不可用 | 是 | 明确“服务不可用”，不是“无结果” |
| `timeout` | 504 | 超时 | 是（有限） | 记录已尝试路径；可恢复则继续 |
| `budget_exceeded` | 429/402 | 调用/token/成本/并发超限 | 否 | 停止或降级；展示已完成部分 |
| `rate_limited` | 429 | 租户/用户/端点限流 | 是（退避） | 展示重试时间 |
| `degraded` | 200 | 已降级完成 | — | 结果可用但标注影响/原因 |
| `model_error` | 502 | 模型网关错误/无效响应 | 是（有限） | 不伪造结果；回退并记录 `engine` |
| `parse_error` | 502 | 结构化输出解析失败 | 是（一次重试） | 重试/降级；不得当“无事件” |
| `evidence_insufficient` | 200 | 证据不足 | — | 标 `suspected/unverified`，列缺口 |
| `citation_unresolved` | 422 | 引用断链/越权 | 否 | 阻止发布；修复证据 |
| `action_failed` | 502 | 外部动作失败 | 视情况 | 记录副作用状态；不重复执行 |
| `internal` | 500 | 未分类内部错误 | 是 | 脱敏；带 request_id |

## 3. 诚实降级判定

| 情况 | 必须写 | 禁止写 |
|---|---|---|
| 能力未配置/未部署 | `capability_unavailable` + 替代路径 | “未检出”“无异常” |
| 检索服务不可用 | “检索不可用，不是无结果” | “没有找到” |
| 证据不足 | `suspected/unverified` + 缺口 | `confirmed` |
| 模型超时/失败 | `timeout/model_error` + 已尝试路径 | 成功/正常 |
| 预算不足 | `budget_exceeded` + 已完成部分 | 完整报告 |
| 降级 | `degraded` + 原因 + 影响 | 静默替换 |
| 跳过阶段 | `skipped` + 原因 | 当成已执行 |
| 解析失败 | `parse_error` + 重试/降级记录 | “无事件” |

## 4. 运行记录字段

每个错误/降级写入 `AgentRun.degradations[]` 或 `StepRun.error_code`：

```json
{
  "code": "capability_unavailable",
  "reason": "vision model not configured",
  "step": "vlm_review",
  "capability": "llm.vision.default",
  "impact": "contact decision without VLM second opinion",
  "attempted": ["central", "edge"],
  "retryable": true
}
```

## 5. UI 呈现

- 错误卡必须给“发生了什么 / 为什么 / 下一步”；不能只有一句“失败”。
- 降级卡必须显示受影响结论与证据覆盖范围。
- A0/A1/A2 的“未看视频/检索范围/观察帧”属于证据覆盖声明，不是错误；但不得省略。
- 高风险动作未确认时，UI 必须显示确认卡与计划，不得自动执行。
