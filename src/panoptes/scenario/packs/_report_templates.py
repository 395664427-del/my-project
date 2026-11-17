"""Report-template metadata kept with scenario packs, not reasoning branches."""
from __future__ import annotations

TEMPLATES = {
    "traffic_professional": {
        "pack_id": "traffic",
        "exploratory": False,
        "title": {
            "zh": "交通事故专业核查报告",
            "en": "Traffic incident professional review",
        },
    },
    "general_investigation": {
        "pack_id": None,
        "exploratory": True,
        "title": {
            "zh": "视频深度分析报告",
            "en": "Video deep-analysis report",
        },
    },
}


def template_metadata(template_id: str) -> dict:
    value = TEMPLATES.get(template_id) or TEMPLATES["general_investigation"]
    return {
        "pack_id": value["pack_id"],
        "exploratory": value["exploratory"],
        "title": dict(value["title"]),
    }


__all__ = ["TEMPLATES", "template_metadata"]
