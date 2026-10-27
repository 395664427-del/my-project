"""证据层：Observation 先落库，Claim 经状态机与证据门槛后才可发布。

边界（011 FR-025/026/079/080/086）：

- **Observation 是原始事实**：模型口供、测量值、检索命中、工具输出、人工标注都先
  变成 Observation；任何一层都不得把模型文本直接当结论。
- **Claim 是判定**：必须引用 Observation，经过 `evidence.binder` 的融合与门槛检查；
  `confirmed` 默认至少两个独立证据，高风险进入人工复核。
- **Citation 必须可解析**：发布前逐条解析到当前租户/用户可访问的 Observation；
  断链或越权直接阻止发布，不得“先发再补”。

本包不依赖 HTTP 层；`platform` 只通过 `store` 读写证据。
"""
