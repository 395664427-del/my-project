"""扶梯大件携带判据（第二个消费方，用于验证 031 SC-003：只加判据、不改管线）。

这是一个**纯判据资产**：没有配套管线、没有专属模型，接入方式是
`build_criteria_prompt(...)` + `parse_verdict(...)`。它存在的意义是证明
"新增一种事件类型"的边际成本是一份判据，而不是一次平台改造。
"""

from __future__ import annotations

from ...prompts.criteria import Criterion, VerdictCriteria, build_criteria_prompt

ESCALATOR_CRITERIA = VerdictCriteria(
    criteria_id="indoor.escalator_bulky_item",
    version="1.0",
    subject_zh="大件物品",
    subject_en="bulky item",
    field="bulky_on_escalator",
    tier="verdict",
    intro="这是自动扶梯的监控画面。判断是否有乘客携带大件物品乘梯。",
    positive=(
        Criterion(
            "P1",
            "乘客脚边或手上有箱包/推车，其高度超过乘客膝盖",
            "a case or trolley beside or held by the passenger is taller than their knees",
        ),
        Criterion(
            "P2",
            "该物品与乘客同时位于梯级上，且随梯级移动",
            "the item and the passenger are both on a step and move together",
        ),
        Criterion(
            "P3",
            "物品宽度 ≥ 单人站立宽度的 1.5 倍",
            "the item is at least 1.5 times a standing person's width",
        ),
    ),
    negative=(
        Criterion(
            "N1",
            "物品在扶梯外侧的平地上，未进入梯级",
            "the item stays on the landing outside the escalator, not on a step",
        ),
        Criterion(
            "N2",
            "是背包/手提袋等可随身携带的小件",
            "it is a backpack or handbag small enough to carry",
        ),
        Criterion(
            "N3",
            "画面中只有乘客、没有可见物品，或被立柱遮挡",
            "only passengers are visible, no item, or pillars occlude the view",
        ),
    ),
    counterfactual="如果把这名乘客遮住，画面里还剩得下那件物品吗？",
    counterfactual_en="If the passenger were hidden, would that item still be visible?",
    counterfactual_no="看不到（物品跟着乘客消失）→ 物品在乘客身上，按 P1–P3 正常判。",
    counterfactual_no_en=(
        "Not visible (the item disappears with the passenger) → it is carried by them; "
        "judge normally by P1–P3."
    ),
    counterfactual_yes=(
        "仍看得到 → 物品独立于乘客，多半在地面或扶梯外侧，按 N1 处理。"
    ),
    counterfactual_yes_en=(
        "Still visible → the item is independent of the passenger, likely on the floor or "
        "outside the escalator; treat as N1."
    ),
    quote_hint="你据以判断的一处可见特征（≤30 字）",
    quote_hint_en="one visible feature supporting your verdict (≤30 chars)",
)


def build_prompt() -> str:
    return build_criteria_prompt(ESCALATOR_CRITERIA).text
