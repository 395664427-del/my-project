"""勘查契约的加载与校验（032 · T004）。

**为什么不是手抄成 pydantic 模型**：六份 schema 共约 4000 行，手抄会产生"第二套
真相"——schema 改了模型没改，或者反过来。这里直接把 JSON Schema 当作唯一真值源，
用 `jsonschema` 做校验；热路径上的状态结构另有轻量 dataclass（`state.py`），
它只负责"好用"，不负责"合规"，合规永远以 schema 为准。

**副本同步**：运行时读包内的 `loop/schemas/*.json`；设计真值在
`specs/032-analyst-agent-core/contracts/`。两者必须逐字节一致，由
`tests/contract/test_investigation_schemas.py` 断言（哈希比对），不一致即失败。

禁用方式：把 `PANOPTES_CONTRACTS_DIR` 指到别的目录可覆盖加载路径（灰度/演练用）。
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

SCHEMA_FILENAMES = (
    "action.schema.json",
    "answer.schema.json",
    "evidence-pointer.schema.json",
    "investigation-state.schema.json",
    "observation.schema.json",
    "progress-event.schema.json",
)

#: 对外暴露的短名 → 文件名。
SCHEMAS = {
    name.replace(".schema.json", ""): name for name in SCHEMA_FILENAMES
}


class ContractError(ValueError):
    """契约校验失败。`path` 指向出问题的字段，便于日志与前端定位。"""

    def __init__(self, schema: str, message: str, path: str = "") -> None:
        self.schema = schema
        self.path = path
        super().__init__(f"{schema}{('@' + path) if path else ''}: {message}")


def schema_dir() -> Path:
    override = os.environ.get("PANOPTES_CONTRACTS_DIR", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parent / "schemas"


@lru_cache(maxsize=None)
def load_schema(name: str) -> dict[str, Any]:
    """按短名或文件名加载 schema。短名优先（`answer` / `investigation-state`）。"""
    filename = SCHEMAS.get(name, name)
    path = schema_dir() / filename
    if not path.is_file():
        raise ContractError(name, f"schema file not found: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:  # pragma: no cover - 设计期错误
        raise ContractError(name, f"schema is not valid JSON: {exc}") from exc


@lru_cache(maxsize=None)
def _validator(name: str):
    try:
        from jsonschema import Draft202012Validator
    except ImportError as exc:  # pragma: no cover - 依赖缺失时明确报错
        raise ContractError(name, "jsonschema is required for contract validation") from exc
    return Draft202012Validator(load_schema(name))


def _first_error(errors) -> tuple[str, str]:
    """取最有信息量的一条错误：优先带 `required` 的，其次路径最深的。"""
    best = None
    for err in errors:
        key = (1 if err.validator == "required" else 0, len(list(err.absolute_path)))
        if best is None or key > best[0]:
            best = (key, err)
    if best is None:
        return "", "unknown validation error"
    err = best[1]
    path = "/".join(str(p) for p in err.absolute_path)
    return path, err.message


def validate(payload: Any, name: str) -> None:
    """校验失败抛 `ContractError`；成功返回 None（不返回被填充默认值的副本）。"""
    errors = sorted(_validator(name).iter_errors(payload), key=lambda e: list(e.absolute_path))
    if errors:
        path, message = _first_error(errors)
        raise ContractError(name, message, path)


def is_valid(payload: Any, name: str) -> bool:
    try:
        validate(payload, name)
    except ContractError:
        return False
    return True


def schema_version(name: str) -> str:
    """schema 的 `$id`，用于落库时记录"这条记录按哪版契约写"。"""
    return str(load_schema(name).get("$id") or "")


def selftest() -> dict[str, bool]:
    """轻量自检：六份 schema 都能解析且自己是合法的 draft 2020-12 schema。

    `/api/agent/status` 与 CLI 用它做就绪判定；失败时真实原因来自异常信息。
    """
    from jsonschema import Draft202012Validator

    result: dict[str, bool] = {}
    for short in SCHEMAS:
        try:
            Draft202012Validator.check_schema(load_schema(short))
            result[short] = True
        except Exception:  # noqa: BLE001 - 自检只报布尔，细节走日志
            result[short] = False
    return result


__all__ = [
    "ContractError",
    "SCHEMAS",
    "SCHEMA_FILENAMES",
    "is_valid",
    "load_schema",
    "schema_dir",
    "schema_version",
    "selftest",
    "validate",
]
