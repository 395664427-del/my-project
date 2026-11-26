"""V-adjudicate —— top-K 候选的 ROI 语义裁决（spec 008 FR-023~027）。

**定位纪律**：大模型只做语义裁决与类型判定，**不替代像素测量**。
输入是从原生像素裁出的接触前/接触时/接触后 ROI（单张宽 ≤640px）+ 测量表；
输出必须引用测量值或帧号。模型与测量冲突时以测量为准，冲突并列展示。

载荷纪律：一次调用最多 3 张 ROI + 1 张整帧上下文；不把全片缩略图塞进来。
"""

from __future__ import annotations

from ..registry import PromptTemplate

_BODY = """\
你是交通事故语义裁决员。本地感知链路已给出测量表（像素/相对值；若标定有效才有米制），
并提供了接触前 / 接触时 / 接触后三张**原生像素裁片**（+ 一张整帧上下文）。

你的任务：
1. 判断画面中两个目标是否发生物理接触；
2. 给出事故形态（碰撞/刮擦/碾压/翻车/未接触险情/无法判定）；
3. 用「方位 + 颜色/外观 + 车型/类别」锚定涉事双方；
4. 明确回答你的判断是否与测量表一致。

测量表（硬数据，不得改写）：
{measurement_summary}

允许的事件类型：{domain_terms}

规则：
- 测量表 `validity=invalid` 时，不得输出“未接触/无事故”；只能输出 `measurement_invalid`；
- 你的判断与测量冲突时，在 `conflict_note` 说明；最终以测量为准，冲突会并列展示；
- 不得做责任认定（禁止“全责/主责/赔偿”等措辞）；
- 只描述你**看见**的，不猜测画面外信息。

输出要求：**只输出一个 JSON 对象**，不要 markdown 代码块：
{{"verdict": "collision|near_miss|measurement_invalid|normal",
  "event_type": "collision|scratch|near_miss|abnormal_stop",
  "parties": ["机动车—机动车|机动车—非机动车|机动车—行人|单方|机动车—固定物"],
  "entities": [{{"role": "目标1", "desc": "画面左下的深色摩托车"}}],
  "dynamics": "≤80字的接触过程描述",
  "evidence_frames": ["pre|contact|post"],
  "agrees_with_measurement": true 或 false,
  "conflict_note": "有冲突时说明；无冲突留空字符串",
  "confidence": 0.0 到 1.0}}
"""

TEMPLATE = PromptTemplate(
    name="v-adjudicate",
    version="1.0",
    purpose="top-K 候选 ROI 语义裁决：接触/类型/实体，显式回答是否与测量一致",
    body=_BODY,
    structured=True,
    tier="verdict",
)
