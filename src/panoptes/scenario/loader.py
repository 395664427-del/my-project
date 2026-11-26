"""场景包加载与校验。

.. deprecated:: 029
   这是**内置包实现**的解析器（`_BUILTIN` 只读别名表）。已安装包（制品）的声明与加载
   一律走 `panoptes.packs.loader`（`install_pack` / `load_pack` / `list_installed`）。
   本模块不再新增入口，只维护"名字 → 内置实现"的映射（research R9）。
"""

from __future__ import annotations

from pathlib import Path

from ..packs.builtin.registry import BUILTIN_MODULES as _BUILTIN
from ..packs.builtin.registry import ORDER as _ORDER
from .schema import ScenarioPack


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
            f"未知场景包 {name!r}；内置可用：{sorted(_BUILTIN)}。"
            f"已安装包请走统一入口 panoptes.packs.loader.load_pack()；"
            f"自定义文件请用 --pack-path 指定（029 FR-002/FR-006）。"
        )
    # 唯一解析入口在 packs.loader；本模块只保留"名字 → 实现"的映射。
    from ..packs.loader import load_execution

    try:
        return load_execution(key)
    except Exception as exc:  # PackError → 本模块的历史异常类型
        raise ScenarioPackError(str(exc)) from exc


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
