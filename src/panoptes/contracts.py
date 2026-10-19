"""契约导出：从 pydantic 模型生成 JSON Schema（**模型是源，schema 是产物**）。

观影包是前后端唯一的对齐面，它没有第二份手写副本可以互相纠正——一旦 schema 与模型
各自漂移，代价直接落在界面上（前端按 schema 写、后端按模型发，字段名差一个字母就是
一个静默的空列表）。因此这里把生成做成命令，并在测试里守住一致性：

    python -m panoptes.contracts                    # 写入 specs/001-pipeline-engine/contracts/
    python -m panoptes.contracts --out /tmp/schemas  # 写到别处（比对用）

`tests/unit/test_player_package.py` 会断言"磁盘上的 schema 与模型生成的一致"，
且"一次真实构建出来的包能通过该 schema 校验"。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .models.player_package import PACKAGE_VERSION, PlayerPackage

#: 契约文件的默认目录（相对仓库根）
DEFAULT_OUT = Path("specs/001-pipeline-engine/contracts")


def player_package_schema() -> dict:
    """生成观影包 JSON Schema（用 serialization 口径，与实际落盘 JSON 一致）。"""
    schema = PlayerPackage.model_json_schema(mode="serialization")
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "https://jiuwen-panoptes.local/schemas/player-package.schema.json"
    schema["title"] = "Panoptes Player Package"
    schema["description"] = (
        f"观影包契约 v{PACKAGE_VERSION}：一次运行的**时间轴证据**单一产物，"
        "供控制台播放器（播放+AR HUD / 逐帧审讯 / 扫描总览）直接消费。"
    )
    schema["$comment"] = (
        "本文件由 src/panoptes/models/player_package.py 生成，请勿手改；"
        "重新生成：python -m panoptes.contracts"
    )
    return schema


def export_schemas(out_dir: str | Path = DEFAULT_OUT) -> dict[str, Path]:
    """写出全部**由模型生成**的契约文件，返回 {名称: 路径}。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = player_package_schema()
    path = out_dir / "player-package.schema.json"
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return {"player-package": path}


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m panoptes.contracts")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="输出目录")
    args = ap.parse_args(argv)
    written = export_schemas(args.out)
    for name, path in written.items():
        print(f"✔ {name}: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_main())
