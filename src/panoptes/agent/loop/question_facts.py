"""问题事实（NLU 层）：把"用户这句话在问什么"从分发/执行里拆出来。

T145：`loop.dispatch` 不再持有任何意图词表。词表属于 **NLU**（`agent.intent` 的规则
层与这里），分发只消费事实：

| 事实 | 用途 |
|---|---|
| `requests_pipeline` | 显式要"全流程/深度分析/完整报告"：计划里加入管线工具 |
| `asks_metadata` | 只问时长/分辨率/地点：只需要元数据工具，不需要看画面 |
| `requests_report` | 明确要产物（报告/导出/提交分析），不是回答问题 |
| `asks_open_question` | 开放问法 + 事件词：先粗看再精看，回答只作观察 |

**为什么放在这里**：分发层出现词表，就等于把"问题类型 → 路径"的分支藏进了路由；
放到 NLU 层后，分发只读布尔事实，新增词不会改变执行结构（宪法 X）。
"""

from __future__ import annotations

from typing import Sequence

#: 显式深析措辞。
DEEP_KEYWORDS = (
    "深度分析", "全流程", "完整报告",
    "deep analysis", "full analysis", "deep-dive",
)

#: 只问视频元数据（不需要看画面）的措辞。
METADATA_TERMS = (
    "时长", "多长", "分辨率", "摄像头", "地点", "帧率", "什么时候拍",
    "duration", "resolution", "camera", "location", "when was",
)

#: 明确要"产物/任务"而不是"回答问题"的措辞。
REPORT_TERMS = (
    "报告", "简报", "全流程", "完整报告", "提交分析", "发起分析", "导出",
    "report", "dossier", "export", "full analysis",
)

#: 开放问题里"事件词"的那一半。
EVENT_TERMS = (
    "事故", "碰撞", "追尾", "撞车", "撞人", "相撞", "刮蹭", "剐蹭", "翻车", "侧翻",
    "摔倒", "倒地", "跌倒", "闯入", "侵入", "横穿", "进入轨道", "上轨道",
    "打架", "斗殴", "火灾", "冒烟", "起火", "异常", "危险", "违规", "逆行",
    "抛洒", "遗撒", "遗留物", "拥堵", "滞留", "积水", "塌方",
    "accident", "collision", "crash", "intrusion", "trespass", "fall", "fight", "fire",
)

#: 开放问题里"开放问法"的那一半。
OPEN_PATTERNS = (
    "有没有", "是否有", "是否发生", "有没有发生", "是否出现", "到底", "检查", "排查",
    "发生了什么", "什么问题", "什么异常", "有没有人", "有没有车", "有无",
    "is there", "did anything", "any accident", "check for", "any anomaly",
)


def requests_pipeline(question: str) -> bool:
    """是否在措辞里明确要"全流程/深度分析/完整报告"。"""
    low = str(question or "").lower()
    return any(keyword in low for keyword in DEEP_KEYWORDS)


def asks_metadata(question: str, targets: Sequence[str] | None = None) -> bool:
    """问题是否只涉及视频元数据（不需要看画面）。"""
    text = (" ".join(str(item) for item in (targets or ())) + " " + str(question or "")).lower()
    return any(term in text for term in METADATA_TERMS)


def requests_report(question: str) -> bool:
    """是否明确要"报告/全流程/导出"这类产物，而不是回答问题。"""
    return any(term in str(question or "").lower() for term in REPORT_TERMS)


def mentions_event(question: str) -> bool:
    """句子里是否出现事件词（不判断是否"开放问法"）。"""
    query = str(question or "").lower()
    return any(term in query for term in EVENT_TERMS)


def asks_open_question(text: str, *, intent: str, general_question: bool,
                       metadata_question: bool) -> bool:
    """开放问法（有没有/到底/检查…）是否指向一次"先看看"的取证。"""
    query = str(text or "").lower()
    if not query or general_question or metadata_question:
        return False
    if not any(term in query for term in EVENT_TERMS):
        return False
    return (any(pattern in query for pattern in OPEN_PATTERNS)
            or str(intent or "") == "analyze")


__all__ = [
    "DEEP_KEYWORDS",
    "EVENT_TERMS",
    "METADATA_TERMS",
    "OPEN_PATTERNS",
    "REPORT_TERMS",
    "asks_metadata",
    "asks_open_question",
    "mentions_event",
    "requests_pipeline",
    "requests_report",
]
