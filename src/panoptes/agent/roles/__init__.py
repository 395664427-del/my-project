"""角色层（032）· 角色 = 五元组。

`(身份提示, 可用原语子集, 停止判据, 输出契约, 模型档位)`。

宪法 VII：角色与流程是平台资产，场景包只注入事件类型、判据文本、领域词表与阈值。
宪法 IX：角色不是权限闸门，只是取舍策略——用户显式要求更深时不得以角色为由拒绝。
"""

from __future__ import annotations

__all__ = ["ROLE_SCHEMA"]

ROLE_SCHEMA = "investigation.role@1"
