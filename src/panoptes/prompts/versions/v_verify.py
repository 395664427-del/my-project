"""V-verify —— 定量引导复核版（P4 后复核）。

设计文档 §5：输入测量曲线摘要，要求模型对"冲击 vs 平滑"做最终定性。

**定位纪律（宪法 Principle I）**：本版本不产生新的判定权——测量结论优先。
它的职责是让模型对硬数据做一次独立定性，并**显式回答是否与测量一致**；
不一致时该分歧会写进事件的"矛盾"字段供人工判断，而不是让模型覆盖测量。
"""

from __future__ import annotations

from ..registry import PromptTemplate

_BODY = """\
你是定量复核员。本地已对相关片段完成零模型参与的**定量测量**，下面给出测量摘要。
你的任务只有一件：依据固定判据对「冲击 vs 平滑」做最终定性，并说明你的判断
与测量结论是否一致。

测量摘要：
{measurement_summary}

此前模型判读结论：{prior_verdict}

固定判据（不要自行改动）：
- 位移曲线存在**冲击型转折** **且** 间距**归零** → "contact"
- 间距**未归零**但急剧缩小 → "near_miss"
- 平滑无突变 → "normal"
- 测量数据不足以支撑判断 → "suspected"

注意：测量结论是硬数据，**不因为你的读数而改变**。若你认为测量与画面不符，
请在 `disagreement_note` 中说明理由，供人工复核；不要为了与测量一致而改口径。

输出要求：**只输出一个 JSON 对象**，不要输出解释性文字，不要用 markdown 代码块包裹：
{{"verdict": "contact|near_miss|normal|suspected",
  "agrees_with_measurement": true 或 false,
  "reason": "≤60字的判断理由",
  "disagreement_note": "若有分歧，说明理由；无分歧留空字符串",
  "confidence": 0.0 到 1.0}}
"""

TEMPLATE = PromptTemplate(
    name="v-verify",
    version="1.0",
    purpose="P4 后复核：对测量曲线做独立性定性，显式回答是否与测量一致",
    body=_BODY,
    structured=True,
    tier="verdict",
)
