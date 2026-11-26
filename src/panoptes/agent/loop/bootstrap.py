"""建档分流（032 · T046 / FR-069/070）。

未建档时：短视频直接勘查（建档成本高于收益），长视频先建档（一次成本摊到后续
每次提问）。阈值可配置，用户可单次覆盖。

**为什么要分流而不是一律先建档**：42 秒视频建一次索引的时间比直接看完还长；
而 20 分钟视频不建档就等于每次提问都重看一遍。同一条策略在两个尺度上的结论相反，
所以必须按尺度分开。
"""

from __future__ import annotations

from typing import Any

#: 默认阈值（秒）。与 `PlatformSettings.investigation_index_threshold_s` 同义，
#: 此处保留常量是为了在没有 settings 的调用点（脚本/单测）也能作出同样的判断。
DEFAULT_THRESHOLD_S = 300.0


def plan(duration_s: float, *, has_index: bool, threshold_s: float = DEFAULT_THRESHOLD_S,
         override: str = "") -> dict[str, Any]:
    """返回 `{mode, reason_code, reason_zh, reason_en, threshold_s}`。

    `mode`：
    - `direct`：直接视觉勘查（并在输出里声明"未建档"）；
    - `catalog`：先读已有目录再勘查；
    - `build_index_first`：超过阈值且未建档 → 先建档。
    """
    duration = max(0.0, float(duration_s or 0.0))
    threshold = max(1.0, float(threshold_s or DEFAULT_THRESHOLD_S))
    forced = str(override or "").strip().lower()

    if forced == "direct":
        return {"mode": "direct", "reason_code": "forced_direct", "threshold_s": threshold,
                "reason_zh": "用户要求直接勘查，跳过建档",
                "reason_en": "the user asked for a direct pass; catalog build skipped"}
    if forced == "catalog":
        return {"mode": "build_index_first", "reason_code": "forced_catalog",
                "threshold_s": threshold,
                "reason_zh": "用户要求先建档再勘查",
                "reason_en": "the user asked to build the catalog first"}

    if has_index:
        return {"mode": "catalog", "reason_code": "index_ready", "threshold_s": threshold,
                "reason_zh": "已有目录：先读目录再定向取证",
                "reason_en": "catalog is ready: read it first, then inspect specific windows"}
    if duration <= threshold:
        return {"mode": "direct", "reason_code": "short_video_direct", "threshold_s": threshold,
                "reason_zh": f"时长 {duration:.0f}s ≤ 阈值 {threshold:.0f}s：直接勘查更划算（未建档）",
                "reason_en": f"{duration:.0f}s <= {threshold:.0f}s: a direct pass costs less (no catalog)"}
    return {"mode": "build_index_first", "reason_code": "long_video_needs_catalog",
            "threshold_s": threshold,
            "reason_zh": f"时长 {duration:.0f}s > 阈值 {threshold:.0f}s：先建档，否则每次提问都要重看",
            "reason_en": f"{duration:.0f}s > {threshold:.0f}s: build the catalog first, "
                         "otherwise every question re-watches the video"}


__all__ = ["DEFAULT_THRESHOLD_S", "plan"]
