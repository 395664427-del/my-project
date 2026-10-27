"""Agent 层：意图、规划、编排、工具执行与用户可见回答。

本包是 011「统一入口与 Agent 编排」的落点。当前只包含从 `platform` 提取出来的
对话运行时（`agent_runtime`）、单次回答兜底（`assistant`）、通用只读工具
（`general_tools`）与执行 harness（`harness`）；后续的 intent/planner/recipes/
capability router 也放在这里，不再回填 `platform`。

边界：
- 依赖 `platform` 的基础设施（仓储、密钥、模型档案），但 HTTP 层只能通过本包暴露
  对话与编排能力；
- 工具白名单、租户/用户作用域、写操作确认由 `harness.policy` 执行，不依赖提示词；
- 模型不可用或运行失败必须返回可读原因，不把确定性兜底伪装成 agent 成功。
"""
