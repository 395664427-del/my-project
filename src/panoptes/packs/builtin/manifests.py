"""内置包的 v2 契约声明（029 FR-007 / SC-002；040 起含 film_index）。

内置包的**实现**继续留在 `scenario/packs/`（Python PACK 对象），本模块只负责
把它们映射成统一契约的声明，使「声明与加载」只有一条路径。

映射口径（SC-002 可观测字段）：
- 事件类型：id / 双语名 / 严重度 / 双语处置指引
- 阈值与测量口径：只保留数值项
- 双语名称与描述
"""

from __future__ import annotations

from typing import Any

from ..contract import EventTypeDecl, LocalizedText, PackManifestV2, ToolDecl

#: 内置包（顺序即展示顺序，与 scenario/loader.py 的 _ORDER 一致）。
BUILTIN_PACK_IDS = (
    "traffic",
    "road_debris",
    "wrong_way",
    "flow_stats",
    "zone_intrusion",
    "rail_intrusion",
    "station_congestion",
    "film_index",
)

#: 内置包统一声明的只读工具（layer 是宪法原则 III 的落点，FR-027）。
#: scan/motion_map 产生数值（测量层）；qwen 语义判断只在报告环节（语义层）。
_DEFAULT_TOOLS = (
    ("scan", "measurement"),
    ("motion_map", "measurement"),
)


def _semver(text: str) -> str:
    """ScenarioPack 用 '1.0' 这类两段版本；契约要求 x.y.z。"""
    parts = [p for p in str(text or "").strip().split(".") if p]
    while len(parts) < 3:
        parts.append("0")
    return ".".join(str(int(p)) if p.isdigit() else "0" for p in parts[:3])


def _localized(zh: str, en: str, fallback: str) -> LocalizedText:
    return LocalizedText(zh=(zh or fallback), en=(en or fallback))


def _analysis_mode(raw: str) -> str:
    """scenario 的 analysis_mode 是领域值（collision/hazard/statistics/monitoring/film）；
    契约只需要区分「有事件清单」与「无事件清单」两类。

    显式映射的白名单不能靠"未知值统一降级成 analyze"来兜底——那会让 film 包
    丢掉自己的身份，再被 contract 的事件清单必填规则拒掉（040 T003(d)）。
    """
    value = str(raw or "").strip().lower()
    if value in ("statistics", "monitoring", "film"):
        return value
    return "analyze"


def _float_map(raw: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    for key, value in dict(raw or {}).items():
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            out[str(key)] = float(value)
    return out


def from_scenario_pack(name: str) -> PackManifestV2:
    """把 scenario pack 映射为统一契约声明。"""
    from ...scenario.loader import load as load_scenario

    pack = load_scenario(name).model_dump()
    events = [
        EventTypeDecl(
            id=str(item["id"]),
            name=LocalizedText(zh=item["name_zh"], en=item["name_en"]),
            severity=str(item.get("severity") or "medium"),
            guidance=LocalizedText(zh=item["guidance_zh"], en=item["guidance_en"]),
        )
        for item in pack.get("event_types") or []
    ]
    stages = [str(item.get("id")) for item in (pack.get("free_signals") or [])
              if isinstance(item, dict) and item.get("id")]
    return PackManifestV2(
        pack_id=str(pack["id"]),
        kind="execution",
        analysis_mode=_analysis_mode(pack.get("analysis_mode")),
        name=_localized(pack.get("name_zh", ""), pack.get("name_en", ""), str(pack["id"])),
        description=_localized(pack.get("description_zh", ""), pack.get("description_en", ""),
                               str(pack.get("name_zh") or pack["id"])),
        version=_semver(str(pack.get("version") or "1.0.0")),
        maturity="assisted",
        requires_platform="",
        requires_capabilities=[],
        uses_free_signals=bool(stages),
        free_signal_stages=stages,
        tools=[ToolDecl(name=tool, layer=layer) for tool, layer in _DEFAULT_TOOLS],
        event_types=events,
        thresholds=_float_map(pack.get("thresholds")),
        measure_criteria=_float_map(pack.get("measure_criteria")),
        prompts=[],
        entrypoint=f"panoptes.scenario.packs.{pack['id']}",
    )


def build_all_report() -> tuple[list[PackManifestV2], list[dict[str, str]]]:
    """逐个包构建声明，**单包失败不连坐**。

    此前的 `[from_scenario_pack(n) for n in BUILTIN_PACK_IDS]` 是一荣俱荣一损俱损：
    任何一个包声明出错，整张清单变空，对外表现为"所有内置包都消失了"，
    而调用方只看到一句 `builtin_manifests_unavailable`——定位不到是哪个包坏了。
    现在失败包单独进 `errors`（含 pack_id 与异常类型），其余包照常返回。
    """
    manifests: list[PackManifestV2] = []
    errors: list[dict[str, str]] = []
    for name in BUILTIN_PACK_IDS:
        try:
            manifests.append(from_scenario_pack(name))
        except Exception as exc:  # noqa: BLE001 - 单包声明失败要如实记账，不能中断整表
            errors.append({
                "pack_id": str(name),
                "error": type(exc).__name__,
                "detail": str(exc)[:300],
            })
    return manifests, errors


def build_all() -> list[PackManifestV2]:
    manifests, _errors = build_all_report()
    return manifests
