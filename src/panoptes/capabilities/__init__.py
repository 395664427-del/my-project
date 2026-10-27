"""能力层：把大模型、VLM、embedding、检测、跟踪、CV、检索、OCR/ASR、传感器与动作
统一描述成可查询、可路由、可审计的 `CapabilityDescriptor`（011 FR-017–024）。

**质量声明纪律**（FR-082）：没有可复现评测的能力一律 `quality.status=unknown`。
本包不写“准确率”“领先”，只声明版本、成本、延迟区间与实测/未评测状态。
"""

from .registry import CapabilityDescriptor, CapabilityRegistry, build_registry  # noqa: F401
