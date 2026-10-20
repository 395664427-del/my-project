# Implementation Plan: openjiuwen Agent 运行时（Opsis · Skopos · 诚实契约）

**Feature Branch**: `002-agent-runtime`

**Spec**: [spec.md](./spec.md)

**Status**: Implementation plan（2026-10-20）。H.1 对话助手 ReAct 已存在；本计划把
`platform/harness/` 落为统一装配层，并把 Opsis 的 P2 阶段内决策接到该层。

## Summary

把"调用一次模型"升级为**可审计的 agent 运行时**：

- `openjiuwen.ReActAgent` 只负责 Reason → Act → Observe 循环；
- Panoptes harness 负责角色注册、工具白名单、策略、预算、会话隔离、运行记录与回退；
- 对话助手（assistant）与 Opsis 共用同一套 harness，不再各写一个 runtime；
- Opsis 的 P0–P6 骨架仍由确定性编排固定；阶段内分支（首期 P2 三选一裁决）经
  harness 的 ReAct 循环完成，工具返回证据，规则兜底保证不因模型失败而阻断交付；
- 每次运行写 `agent_runs / agent_steps / agent_decisions`，与任务产物同源。

不采用 `openjiuwen.harness.DeepAgent` 及 `bash/filesystem/code/web/workspace` 工具
（spec H.2）：多租户平台不接受任意文件/命令执行面。

## Technical Context

- **语言/运行时**：Python 3.11+，openjiuwen 0.1.11（`[agent]` extra）
- **循环**：`ReActAgent` + `AgentCard` + `ReActAgentConfig` + `Runner` + `tool()`
- **平台**：FastAPI（003），SQLite/PG 双后端，进程内事件循环线程（同步调用方）
- **引擎**：P0–P6 在独立子进程中运行；子进程无 DB 访问，运行记录写
  `runs/<task>/agent_run.jsonl`，主进程在任务结束时导入 DB
- **模型**：OpenAI 兼容 `/chat/completions`；凭证只经 `modelconfig.resolve` /
  `llm.credentials.get_gateway` 进入内存
- **测试**：本地 mock `/chat/completions`，不联网、零 token；断言真实两轮
  模型→工具→模型，而不是"一次 completion 冒充 agent"

## Constitution Check

| 原则 | 本计划如何满足 | 结论 |
|---|---|---|
| I 证据链优先 | 决策记录携带证据引用；P2 裁决只允许基于工具返回的候选证据；缺失证据的裁决被拒绝并回退规则 | PASS |
| II 免费信号先行 | L0/L4 在 `TOOL_SPECS` 标 `zero_token`，工具描述写明"只产候选、不做定性"；P2 只在 P1/L0 之后调用 | PASS |
| III 通用模型优先 | 阶段内升档仍由 `evaluate_triggers` 的封闭触发器集合决定；agent 只能裁决三选一，不能新增档位或跳档 | PASS |
| IV 双语完备 | 新增用户可见字符串同批补 zh/en；运行记录存结构化字段，不存某一语言的文案 | PASS |
| V 诚实降级 | SDK/模型/解析失败 → 确定性裁决，`engine_path=deterministic_fallback` + 原因落库；预算超限终止，不静默超支 | PASS |
| VI 回归纪律 | 阶段决策不替换提示词版本；mock 回环测试 + 既有 P2 单测保持；真实种子集回归需凭证，未跑不宣称 | PASS |
| VII 场景包边界 | harness 不写领域词汇；P2 证据与规则均来自 `ScenarioPack`/pipeline | PASS |
| VIII 凭证纪律 | 工具不接收 user/tenant id；运行记录不含 prompt、工具载荷、密钥；SDK 日志压到 ERROR | PASS |

**Complexity Tracking**：无新增专有模型或第二套管线；Opsi 阶段决策只增加一次
受预算记账的模型调用（P2 每任务一次，候选批量裁决），失败即回退规则。

## Architecture

```
API/CLI
  ├─ 对话：PanoptesAgentRuntime ─┐
  └─ 引擎子进程：agent_stage     ├─→ platform/harness/
                                 │     ├─ specs.py      ToolSpec + TOOL_SPECS + ROLE_TOOLS
                                 │     ├─ registry.py   RoleRegistry（可枚举、可审计）
                                 │     ├─ policy.py     角色×工具×租户/用户校验
                                 │     ├─ budget.py     iteration/tool/token/timeout
                                 │     ├─ context.py    SessionKey + 历史窗口/截断
                                 │     ├─ runlog.py     DB / JSONL 两种落点
                                 │     └─ runtime.py    通用 ReAct 循环 + 回退
                                 └─→ openjiuwen.ReActAgent
```

### 模块边界

- `platform/harness/specs.py`、`registry.py`、`budget.py`、`policy.py`、`context.py`
  **不导入 DB / FastAPI**，引擎子进程可安全使用；
- `runlog.py` 的 DB 实现只在 API 进程使用；JSONL 实现给引擎；
- `agent_runtime.py` 保留平台工具实现（它们依赖 `repo`/`conversations`），只把
  "构造 agent、注册、执行、记录、回退"交给 harness；
- `pipeline/agent_stage.py` 只做 Opsis P2 的**证据打包 + 结果校验**；不复制
  `evaluate_triggers` 判据。

## Data Model

### agent_runs

| 列 | 说明 |
|---|---|
| id | run id |
| tenant_id / user_id | 归属（必填；空值拒绝） |
| task_id / conversation_id | 关联对象（可为空） |
| role | assistant / opsis / skopos / aletheia / noesis |
| engine_path | openjiuwen.ReActAgent / deterministic_fallback |
| sdk_version / model / model_tier | 实际身份 |
| status | running / succeeded / failed / degraded |
| failure_reason | 如实记录 |
| prompt_version / pack | 与报告同源 |
| usage_json | `{input_tokens, output_tokens, tool_calls, usage_available}` |
| started_at / ended_at | ISO 时间 |

### agent_steps

`run_id, seq, kind(model|tool|stage|decision), name, stage, status(ok|error|denied|timeout),
latency_ms, cost_tokens, cost_kind(zero_token|model), summary, error, payload_json, created_at`

### agent_decisions

`run_id, seq, stage, subject, decision, reason, triggers_json, from_tier, to_tier,
evidence_json, created_at`

> `payload_json` 只存**摘要**（工具名、计数、状态），不存完整 prompt 或工具原文（FR-029）。

## Contracts

### P2 阶段决策（引擎 → harness）

输入（工具 `get_p2_evidence` 返回）：

```json
{
  "stage": "P2",
  "pack": "traffic",
  "strictness": "normal",
  "candidates": [{
    "candidate_id": "c1",
    "window": [12.0, 16.0],
    "verdict": "suspected",
    "confidence": 0.41,
    "dynamics": "...",
    "entities": ["画面左上的白色轿车"],
    "triggers": ["low_confidence", "overlap_ambiguity"],
    "target_level": "L3c",
    "allowed_decisions": ["escalate"],
    "default_decision": "escalate"
  }]
}
```

模型最终回答必须是：

```json
{"decisions": [{"candidate_id": "c1", "decision": "escalate",
  "reason": "...", "evidence": ["window=12.0-16.0s", "confidence=0.41"]}]}
```

校验规则：

1. `candidate_id` 必须存在；重复/缺失 → 该候选回退默认裁决；
2. `decision` 必须在 `allowed_decisions` 内；不在 → 回退并记 `decision_rejected`；
3. `reason`、`evidence` 非空；否则回退；
4. 解析失败/超时/SDK 缺失 → 全部回退 `default_decision`，`engine_path=deterministic_fallback`；
5. 合并后的候选不得降低确定性规则要求（例如 `parse_failed`/`contact`/`suspected`
   必须 `escalate`）。

### 运行记录导入

引擎写 `agent_run.jsonl`（`run_start` / `step` / `decision` / `run_end`）。
主进程 `TaskRunner._ingest_agent_run` 在成功、失败、取消路径都读取并写入 DB；
无文件时不编造记录。

## Phases

1. **Harness 基础**：specs/registry/policy/budget/context + 单测；
2. **运行记录**：DB v3 迁移、repo 查询、JSONL 导入；
3. **对话迁移**：`PanoptesAgentRuntime` 使用 harness；状态接口返回角色工具表与 DB 计数；
4. **Opsis 阶段决策**：`pipeline/agent_stage.py` + P2 hook + CLI/任务参数 + 导入；
5. **Skopos/Aletheia/Noesis 装配**：只注册只读工具；索引不可用返回
   `service_unavailable`，不伪造命中；
6. **验证**：mock 回环、越权、预算、隔离、回退、P2 裁决测试；ruff + 全量 pytest。

## Testing Strategy

- **零 token 回环**：本地 HTTP mock 模型，断言至少两轮、工具声明可见、工具观测回传；
- **越权**：表外工具、写工具、缺 tenant/user 均被拒绝并留痕；
- **预算**：工具调用上限、墙钟超时、token 不可得时 `usage_available=false`；
- **隔离**：两个 SessionKey 并发写入，历史不串话；截断按 max_chars；
- **回退**：SDK 缺失/空回答/超时 → `engine_path=deterministic_fallback` + 原因；
- **P2**：合法裁决生效；越界裁决回退；解析失败回退；决策记录含触发器/证据；
- **回归**：既有 308 项测试保持通过。

## Risks

- **openjiuwen API 漂移**：所有 SDK 导入集中在 `harness/runtime.py` 与
  `agent_runtime._ensure_sdk`，失败走回退；
- **P2 增加一次模型调用**：计入 `BudgetLedger`；预算不足时不发起，直接规则裁决；
- **JSONL 导入时任务已删除**：导入按 task_id 幂等覆盖，删除任务保留墓碑；
- **真实种子集验收**：需要可用网关与 5 段视频；本机无凭证时不宣称 SC-001 通过。
