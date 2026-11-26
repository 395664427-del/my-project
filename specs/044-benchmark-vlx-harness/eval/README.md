# 044 评测输入与证据边界

本目录只保存**合成、可公开、无凭证**的设计/演示 fixture，用于验证配对、相似度、质量、Harness 审计和报告盲评契约。

- `paired-fixture.json`：同一媒体哈希与题面下我方和 VLX-VR 的录制答案，以及双方独立成本。
- `harness-trace-fixture.json`：任务约定、子问题、计划/执行、证据、覆盖、测量、生命周期、停止与报告事实。
- `report-review-fixture.json`：来源隐藏报告包、两名独立复核员与追加裁决。

这些 fixture 不是实际 VLX-VR 调用结果，不是独立 GT，不得用于准确率、优势或成熟度声明。真实结果应写入被忽略的 `var/eval/benchmark-vlx-harness/`，并保留实际协议、来源和批准信息。
