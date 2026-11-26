"""BUILD 产物（stage 的真实输出）——与"阶段状态"分开存（033 T026/T027）。

`CatalogStore` 只存**状态与质量报告**（可跳过的依据）；镜头表、时基、轨迹、OCR 结果
这类产物体积大、更新频繁，放在 `<root>/artifacts/<name>.json`。分开的理由：

- 状态文件坏了可以只重建状态，不必重跑 stage；
- 产物可以单独被查询工具（T032）读取，不必加载整份目录；
- 每个产物都带 `schema/name/updated_at` 包装，**缺文件返回 None、坏文件抛错**，
  不把"没建"与"坏了"混成同一个空值。
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARTIFACT_SCHEMA = "panoptes.catalog.artifact/v1"


class ArtifactError(RuntimeError):
    """产物层错误基类。"""


class ArtifactCorruptError(ArtifactError):
    """产物文件存在但读不懂：拒绝覆盖，交给人工/重建。"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class ArtifactStore:
    """`<root>/artifacts/` 下的原子 JSON 产物。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.dir = self.root / "artifacts"

    def path(self, name: str) -> Path:
        name = str(name or "").strip()
        if not name or "/" in name or "\\" in name:
            raise ValueError("产物名必须是非空单段名字")
        return self.dir / f"{name}.json"

    def exists(self, name: str) -> bool:
        return self.path(name).is_file()

    def read(self, name: str) -> dict[str, Any] | None:
        """读包装后的产物；缺文件返回 None，坏文件抛 `ArtifactCorruptError`。"""
        path = self.path(name)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ArtifactCorruptError(f"产物 {name} 无法解析（{path}）：{exc}") from exc
        if not isinstance(data, dict) or data.get("schema") != ARTIFACT_SCHEMA:
            raise ArtifactCorruptError(f"产物 {name} schema 不匹配（{path}）")
        if data.get("name") != name or not isinstance(data.get("payload"), dict):
            raise ArtifactCorruptError(f"产物 {name} 包装字段无效（{path}）")
        return data

    def payload(self, name: str) -> dict[str, Any] | None:
        data = self.read(name)
        return None if data is None else dict(data["payload"])

    def write(self, name: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise TypeError("产物 payload 必须是 dict")
        path = self.path(name)
        self.dir.mkdir(parents=True, exist_ok=True)
        wrapper = {
            "schema": ARTIFACT_SCHEMA,
            "name": name,
            "updated_at": _utc_now(),
            "payload": payload,
        }
        fd, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".json", dir=str(self.dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(wrapper, handle, ensure_ascii=False)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return wrapper

    def names(self) -> list[str]:
        if not self.dir.is_dir():
            return []
        return sorted(p.stem for p in self.dir.glob("*.json") if p.is_file())


__all__ = ["ARTIFACT_SCHEMA", "ArtifactCorruptError", "ArtifactError", "ArtifactStore"]
