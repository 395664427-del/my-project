"""Scenario analysis_mode to platform task-mode mapping."""
PACK_TASK_MODES: dict[str, str] = {
    "collision": "analyze",
    "hazard": "analyze",
    "statistics": "statistics",
    "monitoring": "monitoring",
}

PACK_REQUIRED_PARAMS: dict[str, tuple[str, ...]] = {
    "monitoring": ("zones",),
}

__all__ = ["PACK_REQUIRED_PARAMS", "PACK_TASK_MODES"]
