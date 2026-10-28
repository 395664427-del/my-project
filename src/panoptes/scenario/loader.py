"""场景包加载与校验。"""

from __future__ import annotations

from pathlib import Path

from .schema import ScenarioPack

# 内置包注册表（extend, never rename：新包只增不改）
_BUILTIN: dict[str, str] = {
    "traffic": "panoptes.scenario.packs.traffic:PACK",
    "road_debris": "panoptes.scenario.packs.road_debris:PACK",
    "wrong_way": "panoptes.scenario.packs.wrong_way:PACK",
    "flow_stats": "panoptes.scenario.packs.flow_stats:PACK",
    "zone_intrusion": "panoptes.scenario.packs.zone_intrusion:PACK",
}


class ScenarioPackError(RuntimeError):
    """场景包不可用——必须明确失败，不得退化到"无场景"继续跑。"""


def load(name: str = "traffic", path: str | Path | None = None) -> ScenarioPack:
    """加载场景包：优先显式路径，其次内置注册表。"""
    if path is not None:
        p = Path(path)
        if not p.exists():
            raise ScenarioPackError(f"场景包文件不存在：{p}")
        return _load_from_file(p)

    key = (name or "traffic").strip().lower()
    if key not in _BUILTIN:
        raise ScenarioPackError(
            f"未知场景包 {name!r}；内置可用：{sorted(_BUILTIN)}"
            f"（自定义包请用 --pack-path 指定文件）"
        )
    module_path, attr = _BUILTIN[key].split(":")
    import importlib

    mod = importlib.import_module(module_path)
    pack = getattr(mod, attr)
    if not isinstance(pack, ScenarioPack):
        raise ScenarioPackError(f"内置场景包 {key} 的定义不是 ScenarioPack：{type(pack)}")
    return pack


def _load_from_file(path: Path) -> ScenarioPack:
    """从 YAML/JSON 文件加载场景包。"""
    import json

    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml

        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    try:
        return ScenarioPack.model_validate(data)
    except Exception as exc:
        raise ScenarioPackError(f"场景包校验失败（{path}）：{exc}") from exc


def register_builtin(name: str, target: str) -> None:
    """注册自定义包（供后续 spec 006 的多包扩展使用）。"""
    _BUILTIN[name.strip().lower()] = target


#: 展示顺序：碰撞包保持默认首位，新增 hazard 包排在其后（按字母序会改变默认包）。
_ORDER = ("traffic", "road_debris", "wrong_way", "flow_stats", "zone_intrusion")


def available() -> list[str]:
    ordered = [name for name in _ORDER if name in _BUILTIN]
    return ordered + sorted(set(_BUILTIN) - set(ordered))


def apply_overrides(pack: ScenarioPack, overrides: dict | None) -> ScenarioPack:
    """按平台保存的租户配置收紧场景包，**不修改引擎常量**。

    当前只支持两件事（与 005 原型「场景包工作台」一致）：
    - `enabled_types`：事件清单的子集；空列表/未知 id 一律明确失败，不静默忽略；
    - `thresholds` / `measure_criteria`：仅覆盖 schema 里已存在的键，未知键忽略
      （平台只读展示参数，不提供任意键写入）。

    返回新对象；原 pack 不被修改（同一进程里可能服务多个租户）。
    """
    if not overrides:
        return pack
    data = pack.model_dump()
    enabled = overrides.get("enabled_types")
    if enabled is not None:
        wanted = {str(x) for x in enabled}
        known = {e["id"] for e in data["event_types"]}
        unknown = sorted(wanted - known)
        if unknown:
            raise ScenarioPackError(f"场景包 {pack.id} 的启停配置含未知事件类型：{unknown}")
        if not wanted:
            raise ScenarioPackError(f"场景包 {pack.id} 的启停配置不能为空（至少要启用一个事件类型）")
        data["event_types"] = [e for e in data["event_types"] if e["id"] in wanted]
    for section in ("thresholds", "measure_criteria"):
        patch = overrides.get(section) or {}
        target = dict(data.get(section) or {})
        for key, value in patch.items():
            if key in target and isinstance(value, (int, float)) and not isinstance(value, bool):
                target[key] = float(value)
        data[section] = target
    return ScenarioPack.model_validate(data)
