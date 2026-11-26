"""报告层的接触状态口径（P0-4）。

**规则**：L4 测量无效（``MeasurementValidity.INVALID``）时，系统并没有建立
"接触 / 未接触"的事实，报告不得把"没测到"写成"没发生"（宪法 I / V）。

本模块提供两个入口：

- ``contact_is_undetermined(event)``：该事件的接触状态是否未被测量建立；
- ``report_category(event, lang)``：读取已存储的 ``category_*``，在测量无效时把
  其中的 no-contact 断言替换为"接触状态待判定（测量无效）"。

为什么要做"报告期归一"而不只改分类器：``category_zh/en`` 会随事件 JSON 落盘，
历史产物里已经写进了"未接触"；报告期再校验一次，才能保证**旧数据重渲染**也不说谎。
"""

from __future__ import annotations

import re

from ..i18n import strings as i18n
from ..models.event import Event
from ..models.evidence import MeasurementValidity

_NO_CONTACT_ZH = "未接触"
_NO_CONTACT_EN = re.compile(r"no[\s-]*contact", re.IGNORECASE)


def contact_is_undetermined(event: Event) -> bool:
    """测量存在但无效 → 接触状态未被建立。"""
    measurement = event.evidence.measurement
    return measurement is not None and measurement.validity is MeasurementValidity.INVALID


def report_category(event: Event, lang: str = "zh") -> str:
    """返回可用于报告的事件分类；测量无效时去掉 no-contact 断言。"""
    zh = lang != "en"
    category = (event.category_zh if zh else event.category_en).strip()
    if not category or not contact_is_undetermined(event):
        return category
    undetermined = i18n.t("taxonomy.contact_undetermined", lang)
    if zh:
        # 先处理带分隔符的常见形态，避免留下孤立的"；"。
        category = category.replace(f"；{_NO_CONTACT_ZH}", f"；{undetermined}")
        category = category.replace(_NO_CONTACT_ZH, undetermined)
    else:
        category = re.sub(
            rf";\s*{_NO_CONTACT_EN.pattern}",
            f"; {undetermined}",
            category,
            flags=re.IGNORECASE,
        )
        category = _NO_CONTACT_EN.sub(undetermined, category)
    return category


def claims_no_contact(event: Event) -> bool:
    """已存储的分类文本里是否仍包含 no-contact 断言（用于质量门禁）。"""
    text = f"{event.category_zh or ''} {event.category_en or ''}".lower()
    return ("未接触" in text) or ("no contact" in text) or ("no-contact" in text)


__all__ = ["claims_no_contact", "contact_is_undetermined", "report_category"]
