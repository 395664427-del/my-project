# 060 · 实施计划

## 1. 变更面（3 个生产文件 + 测试 + 门禁基线）

| 文件 | 变更 | 指纹影响 |
|---|---|---|
| `src/panoptes/llm/client.py` | ① 保留 058 温度兼容重试（未提交→本批提交）；② `_parse_response` thinking-only → `ok=False` + `thinking_only_no_content`；③ `_call` 对 `_thinking_unsupported` 模型施加 `max_tokens` 地板 4096 | 无受指纹符号 |
| `src/panoptes/agent/harness/runtime.py` | ① `_temperature_unsupported` 学习集 + `_mentions_temperature_error`；② `_build_agent` 对 learned 模型不设 temperature；③ `run()` except 兼容重试扩至温度错误；④ `_should_disable_main_loop_thinking` 增 MiniMax 先验 | `HarnessRuntime.run` / `_build_agent` 受指纹 → 显式评审 |
| `src/panoptes/agent/session/runtime.py` | ① `_synthesize_partial_wrapup` 增 `turn_failed/error_detail` 入参，失败轮兜底改诚实 lead + 历史观察标注；② 调用点透传；③ 失败轮无观察时模块级 `_failed_turn_answer_text` 通知替代空正文 | 无受指纹符号（`core.handle_turn` 零改动） |
| `tests/unit/test_model_compat_060.py` | 新增：温度重试/学习、MiniMax 先验、thinking-only 判失败、4096 地板、失败轮兜底双语与历史标注、失败轮空会话通知 | — |
| `specs/043-*/contracts/architecture-baseline.json` | `reviewed_fingerprint_changes` 追加 060 评审记录（run/_build_agent 新指纹） | 门禁转绿 |

## 2. 设计要点

- **温度兼容与 thinking 同口径**：仅在 `attempt==1 且 model_calls==0`（首次调用即被参数拒绝）
  时学习并重试，绝不在已有真实取证后静默改参数重跑（宪法 V/XII）。
- **thinking-only 判失败而非清洗文本**：保留 `[仅思考无正文]` 诊断前缀（translate_api 已按前缀拒绝），
  但 `error` 非空使 `ok=False`；视觉工具既有 `result.ok` 检查（agent_runtime.py:2930）
  自动走 `vision_failed` 诚实路径，综合路径走兜底——零工具层改动。
- **4096 地板**：只对已学会拒绝关思考的模型生效（glm/minimax 类），探测重试当次即 bump；
  普通模型（deepseek 等）预算不变，成本口径不受影响。
- **失败轮收尾**：以本轮 harness 结果观察信封（055 item 1b 同源）判定「本轮有无新证据」；
  失败且无新证据 → 失败 lead 先行（含当前问题、原因码、脱敏网关原话 ≤200 字符），
  历史清单显式标注先前轮次。失败 lead ≥10 字符使 `_ensure_lead_conclusion_text` 不再
  用旧命题填充核心结论（既有函数零改动）。
- **双语**：全部新增文案沿用 runtime.py 既有 `is_en` 内联双语模式。

## 3. Constitution Check

| 原则 | 结论 | 说明 |
|---|---|---|
| I 证据链 | PASS | 不新增结论路径；thinking-only 残尾不再进入证据图 |
| II 免费信号 | PASS | 零改动 |
| III 分层 | PASS | 参数兼容属平台接入层，不涉测量/语义分工 |
| IV 双语 | PASS | 新增文案同批 zh/en（FR-007） |
| V 诚实降级 | PASS | 本批核心：失败不再洗成成功；失败轮明示原因与未回答 |
| VI 回归纪律 | PASS | 既有 051/058 测试保持绿；新增单测钉死行为 |
| VII 场景包边界 | PASS | 无领域词汇入平台 |
| VIII 凭证 | PASS | 网关原话摘录经既有 redact 链路，≤200 字符 |
| IX 不拒绝任务 | PASS | 兼容性重试让模型可用，而非拒绝 |
| X 决策权 | PASS | `core.handle_turn`/`loop/dispatch` 零改动；无新分发分支 |
| XI 记忆 | PASS | 历史观察保留可追溯，只加来源标注，不删不改记忆 |
| XII 轨迹 | PASS | 不暴露原始思维链（thinking-only 判失败）；不新建账本 |

## 4. 验证顺序

1. `ruff check src tests`
2. `pytest tests/unit/test_model_compat_060.py tests/unit/test_llm_client.py tests/unit/session/test_evidence_synthesis_051.py -q`
3. `pytest tests/unit -q`（全量）
4. scoped `tests/contract/test_chat_api.py tests/contract/test_model_access.py tests/contract/test_translate_gateway_paths.py` + session 集成
5. `python scripts/dispatch_fingerprint.py --check`
6. `python scripts/check_session_architecture.py --check`（评审基线更新后）
7. `python scripts/check_i18n.py`
8. 真实网关复测：待用户重启服务（SC-006）。