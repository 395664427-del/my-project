"""T150 第一批：只读产物工具——截图包 / 报告导出。

它们只回答"这次任务到底产出了什么"，**不产生新任务、不解码视频、不编造产物**。
找不到就是找不到：返回 `ok=False` + 原因码 + 双语说明；空列表永远不冒充"没有"。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

#: 报告文件的规范名（`orchestrator` / 统计/监测管线写这几个）。
REPORT_NAMES: tuple[str, ...] = (
    "report.zh.md", "report.en.md", "report.md",
    "report.zh.html", "report.en.html", "report.html",
)

#: 证据帧/标注图的扩展名。
IMAGE_SUFFIXES: tuple[str, ...] = (".jpg", ".jpeg", ".png", ".webp")

#: 默认单次截图包上限（防止把几万帧拷来拷去）。
DEFAULT_LIMIT = 200


def _msg(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def _run_dir(run_dir: str | Path) -> Path:
    return Path(str(run_dir or ""))


def report_export(run_dir: str | Path, *, lang: str = "zh") -> dict[str, Any]:
    """列出一次任务的报告产物；`primary` 按请求语言优先。"""
    base = _run_dir(run_dir)
    if not base.is_dir():
        return {"ok": False, "reason": "run_dir_missing",
                "message": _msg("任务产物目录不存在。", "The task artifact directory does not exist."),
                "files": {}}
    files = {name: str(base / name) for name in REPORT_NAMES if (base / name).is_file()}
    if not files:
        return {"ok": False, "reason": "report_missing",
                "message": _msg("这次任务没有生成报告文件（可能还在运行或只做了观察）。",
                                "This task produced no report file (still running, or observation-only)."),
                "files": {}}
    zh = str(lang).lower() != "en"
    preferred = (f"report.{'zh' if zh else 'en'}.md", "report.md",
                 f"report.{'en' if zh else 'zh'}.md")
    primary = next((files[name] for name in preferred if name in files),
                   next(iter(files.values())))
    return {
        "ok": True,
        "primary": primary,
        "files": files,
        "formats": sorted({Path(name).suffix.lstrip(".") for name in files}),
        "languages": sorted({name.split(".")[1] for name in files
                             if name.startswith("report.") and name.count(".") >= 2
                             and name.split(".")[1] in ("zh", "en")}),
    }


def screenshot_bundle(run_dir: str | Path, *, out_dir: str | Path | None = None,
                      limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """收集一次任务的证据帧/标注图，可选拷贝成截图包并写 manifest。

    只收 `frames/` 与任务根目录下的图片（含 `contact_sheet.jpg`）；
    超过 `limit` 时显式标记 `truncated` 并给出总数，不静默丢。
    """
    base = _run_dir(run_dir)
    if not base.is_dir():
        return {"ok": False, "reason": "run_dir_missing",
                "message": _msg("任务产物目录不存在。", "The task artifact directory does not exist."),
                "files": []}
    images: list[Path] = []
    frames_dir = base / "frames"
    if frames_dir.is_dir():
        images.extend(sorted(p for p in frames_dir.iterdir()
                             if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES))
    images.extend(sorted(p for p in base.iterdir()
                         if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES))
    images = sorted(dict.fromkeys(images))
    if not images:
        return {"ok": False, "reason": "no_frames",
                "message": _msg("这次任务没有留下证据帧或标注图。",
                                "This task left no evidence frames or annotated images."),
                "files": []}

    cap = max(1, int(limit or DEFAULT_LIMIT))
    selected = images[:cap]
    truncated = len(images) > len(selected)
    result: dict[str, Any] = {
        "ok": True,
        "count": len(selected),
        "total": len(images),
        "truncated": truncated,
        "files": [str(item) for item in selected],
    }
    if out_dir is not None:
        bundle = Path(str(out_dir))
        bundle.mkdir(parents=True, exist_ok=True)
        copied: list[dict[str, str]] = []
        for item in selected:
            target = bundle / item.name
            shutil.copy2(item, target)
            copied.append({"source": str(item), "path": str(target)})
        manifest = bundle / "manifest.json"
        manifest.write_text(json.dumps({
            "count": len(copied), "total": len(images), "truncated": truncated,
            "items": copied,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        result["out_dir"] = str(bundle)
        result["manifest"] = str(manifest)
        result["files"] = [item["path"] for item in copied]
    return result


__all__ = ["DEFAULT_LIMIT", "IMAGE_SUFFIXES", "REPORT_NAMES",
           "report_export", "screenshot_bundle"]
