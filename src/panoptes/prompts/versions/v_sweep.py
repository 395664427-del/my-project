"""V-sweep —— 广域初筛紧凑版（P1 滑窗）。

设计文档 §5：两行输出、25 字限制、max_tokens=100。特点是快；已知局限是**低速接触漏检**
（这是基线，靠 V-gap 与 L4 兜底，不靠提高抽帧率——教训 2：「瓶颈不是抽帧率，是提示词的任务定义」）。
"""

from __future__ import annotations

from ..registry import PromptTemplate
from .shared import ARTIFACT_CLAUSE

_BODY = """\
你是视频异常快速审核员。这是约 {duration} 秒视频片段按时间顺序的连续抽帧（左上角黄字为该帧在片段内的秒数）。
本次关注对象类别：{domain_terms}
本次特别关注：{concern}

请先对比首帧与末帧、再浏览中间帧的**变化过程**，然后只输出两行：

第1行：一句话关键动态（不超过 25 个字）。需特别留意：画面是否突然被遮挡/覆盖/花屏、
        目标之间是否接触、姿态是否急变、是否有部件飞脱、轨迹是否异常、是否出现异常静止。
第2行：判定：有异常    或    判定：无异常

提醒：行驶中画面突然被覆盖或视野剧变应判有异常；静止停放、正常通行、变道、会车不算异常。

""" + ARTIFACT_CLAUSE

TEMPLATE = PromptTemplate(
    name="v-sweep",
    version="1.0",
    purpose="P1 广域初筛：滑窗逐窗判定，召回优先、控成本",
    body=_BODY,
    structured=False,  # 两行文本格式（快、省 token），解析走宽词表否定优先
    tier="gate",
)
