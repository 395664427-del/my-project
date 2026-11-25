# 060 · 模型参数兼容与诚实收尾（model-compat-honest-wrapup）

**状态**：离线实现完成；真实网关复测待服务重启（pending_service_restart）
**日期**：2026-11-25
**触发**：用户实测报告三个 bug（Kimi K3.1 pro 调度秒失败 / 多轮不回答问题 / 兜底回答上一轮内容），
随后补充 MiniMax M3.1 Flash 同样不产出可用回答。定位证据见 §5。

## 1. 问题陈述（定位结论）

三个 bug 是一条故障链，不是三个独立故障：

1. **B1 调度秒失败**：`agent/harness/runtime.py::_build_agent` 无条件给 openjiuwen SDK
   模型配置设 `temperature=0.2`；kimi-k3 系网关拒绝该参数（400 `invalid_parameter_error`）。
   SDK 路径的兼容重试（`run()` except 分支）只识别 thinking 类错误，温度 400 直接
   `FrameworkError [181001]`，整轮 ~3s 失败。`llm/client.py` 的 058 温度兼容重试只覆盖
   同步 LLMClient 路径，且事发时运行进程未加载该未提交修改。
2. **B2 不回答问题**：
   - kimi 轮：主循环秒失败 → 本轮零新证据 → 兜底拿上一轮观察顶替（即 B3）。
   - minimax 轮：MiniMax-M3.1-Flash 强制 adaptive thinking（网关 400 2013：
     `thinking.type="disabled" … is not allowed`）。平台丢字段重试后模型恒推理，
     视觉 `max_tokens=1850` / 综合 `8192` 被推理吃光，`content` 为空；
     `llm/client.py::_parse_response` 把推理尾部 200 字符包装成
     `"[仅思考无正文] …"` 且 `ok=True`（`truncated=True` 无调用方检查）→
     残尾被收为合法观察（`semantic_status=succeeded`）与综合终答。违反宪法 V/XII。
3. **B3 兜底答上一轮**：失败轮触发收尾综合 → 综合同样吃温度 400（B1 同源）→
   确定性兜底 `_collect_observations_for_wrapup` 读的是**会话级** C0/WorkingSet/041
   projection（043 同 conversation 共享 Session，跨轮持久）→ 本轮零新观察时清单里
   只有上一轮观察；兜底文案不回答当前问题、不声明证据来自先前轮次，再被
   `_ensure_lead_conclusion` 抬进「核心结论」。

## 2. 用户故事

- **US1（模型调度可用）**：作为用户，我选择 kimi-k3.1-pro 对话时，平台应自动兼容该模型
  的参数约束并完成取证，而不是整轮秒失败。
- **US2（回答诚实可用）**：作为用户，模型只返回推理无正文时，平台必须如实报告该次调用
  失败，不得把推理残尾当作观察证据或最终答案；对强制思考的模型应给足输出预算。
- **US3（失败轮诚实收尾）**：作为用户，本轮取证失败时，回答必须明确「本轮未完成 +
  原因 + 未回答当前问题」；引用历史观察必须标注来自先前轮次，不得冒充本轮答案。

## 3. 功能需求

- **FR-001**：SDK 主循环首次调用因温度参数被 400 拒绝（尚未发生任何成功模型调用）时，
  去掉 temperature 重发一次并记住该模型；后续同模型调用不再发送 temperature。
  与既有 thinking 兼容重试同口径（不消耗失败重试次数、不改执行架构）。
- **FR-002**：`_should_disable_main_loop_thinking` 对 MiniMax 系模型返回 False
  （网关 2013 实证：强制 adaptive thinking，禁止 disabled）。
- **FR-003**：`LLMClient._parse_response` 对「只有 reasoning_content、无 content」的
  响应返回 `ok=False`（error 含 `thinking_only_no_content`），诊断文本保留
  `[仅思考无正文]` 前缀（translate_api 既有拒绝逻辑兼容）。
- **FR-004**：对已学会「拒绝关思考」的模型（`_thinking_unsupported`），LLMClient
  后续调用输出预算地板 4096 token（`max_tokens = max(原值, 4096)`），探测重试当次即生效；
  非思考型模型预算不变。
- **FR-005**：收尾综合兜底区分本轮失败：`turn_failed=True` 且本轮 harness 结果无新观察
  信封时，兜底文本以「核心结论：本轮取证未完成（原因 + 网关原话摘录 + 当前问题）」开头，
  历史观察清单显式标注「本会话先前轮次采集，非本轮证据，不构成本轮问题的答案」。
- **FR-006**：失败轮且会话无任何观察（综合不触发）时，答案不得只剩覆盖声明；
  以诚实失败通知替代空正文（双语，含原因码与网关原话摘录）。
- **FR-007**：所有新增用户可见字符串同批双语（宪法 IV）；不新增 i18n key 之外的单语文案。
- **FR-008**：不改变 `core.handle_turn` 与 `loop/dispatch.py`（宪法 X，分发指纹不变）；
  `HarnessRuntime.run/_build_agent` 的受指纹变化走显式评审登记。

## 4. 成功判据

- **SC-001**：单测模拟 kimi 温度 400 → SDK 路径第二次请求不带 temperature 且成功；
   learned 模型后续 `_build_agent` 不再设 temperature。
- **SC-002**：单测 thinking-only 响应 → `ok=False`；视觉工具路径据此报 `vision_failed`
  （既有 ok 检查，无需改工具）；综合路径据此走兜底而非采纳残尾。
- **SC-003**：单测 thinking-400 学习后，重试与后续调用 `max_tokens ≥ 4096`；
  普通模型不受影响。
- **SC-004**：单测失败轮 + 仅历史观察 → 兜底含失败 lead、当前问题、历史标注；
  成功轮兜底行为与 051 既有测试零差异。
- **SC-005**：`ruff check src tests`、`pytest tests/unit`、scoped contract/integration、
  `check_session_architecture`（评审后）、`dispatch_fingerprint --check`、`check_i18n` 全绿。
- **SC-006（pending_service_restart）**：重启服务加载本批修改后，真实网关复跑
  kimi-k3.1-pro 与 MiniMax-M3.1-Flash 各一轮对话：kimi 不再秒失败；minimax 观察为
  真实正文或如实失败；失败轮不再出现上一轮内容冒充答案。**未跑前不得宣称已修复线上行为。**

## 5. 定位证据（2026-11-25 实测）

- 运行记录：`run_2745ab514fd54960`（10:47）/ `run_1517a54c1a810d9f`（11:00）/
  `run_a9fb95e7c3791342`（11:14）—— `dashscope/kimi-k3.1-pro`，degradation 均为
  `FrameworkError [181001] … Parameter 'temperature'=0.2 is not supported for kimi-k3 model`。
- `run_b5252c26e94c0870`（11:15–11:22，`MiniMax-M3.1-Flash`）：15 次 inspect 全
  「succeeded」但观察均为 `[仅思考无正文]` 残尾；综合 invocation
  `call_synthesis_turn_d8dcf61e5978a0d3cd806dd3_0` usage `output_tokens=8192`（恰撞上限）；
  2 次 `propose_claim` 因 `invalid_claim_type`（模型用了非法类型 `finding`）失败。
- 日志：`var/log/server-058-p0c.log` 10:46:59 SDK 温度 400；10:47:01 综合两连败
  （`evidence synthesis failed … HTTP 400 temperature`）；`server-058-p0d.log`
  11:00:12/39 同样两连败、11:15:23 MiniMax 2013 thinking 400。
- 对话 `c_9dda20ac5a83e61f`：第 1 轮（deepseek-v4.1-flash）成功采 5 条观察
  （含 `obs_c3b8b36b438c4986b142` scan「固定机位广角…HH:MM:SS 时钟」）；
  第 2/3 轮 kimi 失败后兜底清单即该 5 条旧观察。
- `llm/client.py` 温度兼容重试为未提交工作区修改（`git diff` 可证），运行进程未加载。

## 6. 边界（不做）

- 不改预算投影表/effort 档位（049/050 口径不动）；4096 地板只影响已学会恒思考的模型。
- 不做厂商专有 thinking 预算协议（如 reasoning.effort 分级）——证据不足，留待真实网关系列实测。
- 不修 `propose_claim` 的模型侧误用（工具已正确拒绝）；可选改进错误提示附合法类型清单，另立任务。
- 不重启用户运行中的服务（AGENTS.md：任务运行时重启会如实标失败）；重启与真实复测由用户执行。