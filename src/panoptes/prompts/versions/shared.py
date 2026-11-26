"""提示词共享段落（所有版本共用的纪律条款）。

在这里集中三条**跨版本**的硬要求，避免各版本各写一份而漂移：
1. 结构化输出契约（FR-042）；
2. 伪影排歧条款（FR-044，设计文档教训 6：紫色挡风玻璃反光、金色引擎盖反光都诱发过误判）；
3. 实体锚定规范（FR-032，设计文档教训 7：模型把白色面包车说成"白绿出租车"）。
"""

from __future__ import annotations

STRUCTURED_OUTPUT_CLAUSE = """\
输出要求：**只输出一个 JSON 对象**，不要输出任何解释性文字、不要用 markdown 代码块包裹。
JSON 字段：
  "dynamics"    —— 关键动态的一句话描述（字符串）
  "verdict"     —— 只能是 "contact" | "near_miss" | "normal" | "suspected" 之一
  "entities"    —— 数组，每项 {"role": 角色, "desc": "方位+颜色+类别"}
  "confidence"  —— 0.0 到 1.0 的数值
若无法判断，`verdict` 必须用 "suspected"，**不要**猜测为 "normal"。"""

ARTIFACT_CLAUSE = """\
排歧条款（重要）：**静态反光、水印、镜头污渍、玻璃/漆面高光、画面角落的固定图案一律不算事件**。
这类静态伪影在画面中位置固定或随时间不移动，请显式排除，不要把它们当作事件迹象。"""

ENTITY_ANCHOR_CLAUSE = """\
实体锚定规范：描述任何目标必须给出「**方位 + 颜色 + 类别**」三要素，
例如「画面左上的白色 MPV」「画面右中的深灰色轿车」。
**禁止**只说类别名（例如只说「出租车」「面包车」），也禁止裸指代（「它」「那辆车」）。"""

COMMON_TAIL = "\n\n".join(
    [STRUCTURED_OUTPUT_CLAUSE, ENTITY_ANCHOR_CLAUSE, ARTIFACT_CLAUSE]
)
