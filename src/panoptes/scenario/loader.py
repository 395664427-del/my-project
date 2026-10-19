"""场景包加载与校验。"""

from __future__ import annotations

from pathlib import Path

from .schema import ScenarioPack

# 内置包注册表（extend, never rename：新包只增不改）
_BUILTIN: dict[str, str] = {
    "traffic": "panoptes.scenario.packs.traffic:PACK",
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


def available() -> list[str]:
    return sorted(_BUILTIN)
