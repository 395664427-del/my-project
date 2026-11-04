"""V-hazard —— 小模型候选的大模型复核（抛洒物/逆行等 hazard 场景）。

与小模型的分工写死在提示词里：小模型给的是**候选与框**，不是结论；复核模型
必须自己看连续帧，允许否定候选（误报是预期内的）。输出强制双语 JSON，因为
同一份事件要同时进入中文和英文报告。
"""

from __future__ import annotations

from ..registry import PromptTemplate

_BODY = """\
你是道路安全视频复核员。一个小模型（CV/YOLO）在下面的时间段标记了一个候选，
但小模型可能误报（车灯、反光、路面标线、镜头污点都会被它框出来）。你的任务是
**独立复核**，不是替小模型背书。

候选摘要：
{candidate_summary}

场景包关注对象：{domain_terms}
允许的事件类型：{allowed_types}
本次特别关注：{concern}

附图为该候选时段的连续抽帧（左上角 t= 为片段内秒数；红框是小模型框）。
请逐帧看清楚：
1. 画面里到底发生了什么？目标是什么颜色、什么类别、在画面什么方位？
2. 它是路面上的抛洒物/障碍物，还是一辆逆着车流/迎面逼近的车？
3. 事件从第几秒到第几秒？对后方交通有什么可观察的影响？
4. 证据是否足够？如果只是车灯、反光、阴影、路面标线或小模型的误框，必须判
   is_hazard=false，并在 reason 里说明你排除了什么。

只输出一个 JSON 对象，不要 markdown 代码块，不要额外解释：
{{
  "is_hazard": true 或 false,
  "type_id": "必须是 {allowed_types} 之一",
  "t_start": 数字,
  "t_end": 数字,
  "confidence": 0.0 到 1.0,
  "severity": "high" | "medium" | "low",
  "description_zh": "中文：时间、画面方位、目标颜色与类别、发生了什么、对交通的影响",
  "description_en": "English: time, screen position, colour and class, what happened, traffic impact",
  "surroundings_zh": "中文：周边车辆/车道/环境；看不到就写未知，不要编造地点或天气",
  "surroundings_en": "English: nearby vehicles/lanes/environment; write unknown rather than inventing",
  "source_zh": "中文：可能的来源（如货车遗撒）；不确定就写不确定",
  "source_en": "English: possible source (e.g. spilled from a truck); write uncertain if unsure",
  "reason_zh": "中文：你采信或排除该候选的依据",
  "reason_en": "English: why you accepted or rejected the candidate"
}}

硬性要求：
- 这两个语言字段都必须填，不得只填一种语言。
- 不要做责任认定，不要写“某车全责/应赔偿”；只描述可观察事实。
- 地点、拍摄时间、天气没有证据就写“未知/unknown”，不要猜。
- 如果 is_hazard=false，type_id 仍需从允许类型中选一个最接近的，便于统计误报。
"""

TEMPLATE = PromptTemplate(
    name="v-hazard",
    version="1.0",
    purpose="hazard 场景：小模型候选的大模型复核与双语描述",
    body=_BODY,
    structured=True,
    tier="verdict",
)
