#!/usr/bin/env python3
"""把旧 hazard 任务的证据帧从 `smallmodel/` 回填到 `frames/`。

背景：早期 hazard 链路把带框图直接写在 `<run>/smallmodel/`，而平台媒体面只从
`<run>/frames/` 提供单段文件名（见 `/api/media/{task_id}/frames/{name}`），
导致分析与报告页的关键帧全部 404。新运行已由 `_EvidenceWriter` 直接写入
`frames/`；本脚本修复历史运行：复制证据帧、改写 JSON 引用，并把旧报告里的
反引号路径升级为可渲染的图片，且幂等。

注意：只修本地 run 目录。若任务产物已同步到对象存储，旧清单里的 report/帧
需要重新同步后才会更新。

用法：
    python scripts/backfill_hazard_frames.py --root var/tasks
    python scripts/backfill_hazard_frames.py --root var/tasks --dry-run
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from panoptes.pipeline.p6_report import render_html  # noqa: E402
from panoptes.smallmodel.hazard import evidence_frame_name, evidence_times  # noqa: E402

_OLD_NAME = re.compile(r"^(?P<type>.+)_(?P<index>\d{2})_(?P<k>\d+)\.jpg$")
_FRAME_BULLET = re.compile(r"^- `(frames/[^`]+)`\s*$")
_FRAME_STAMP = re.compile(r"f_(\d+)_(\d+)s")


def _mapping_for_event(run_dir: Path, event: dict, index: int) -> dict[str, str]:
    refs = [
        f for f in (event.get("evidence") or {}).get("frames") or []
        if isinstance(f, str) and f.startswith("smallmodel/")
    ]
    if not refs:
        return {}
    times = evidence_times(float(event.get("t_start") or 0), float(event.get("t_end") or 0))
    if len(times) != len(refs):
        start = float(event.get("t_start") or 0)
        end = float(event.get("t_end") or 0)
        times = [
            round(start + (end - start) * (i + 1) / (len(refs) + 1), 2)
            for i in range(len(refs))
        ]
    out: dict[str, str] = {}
    for ref, t in zip(refs, times, strict=True):
        old_name = Path(ref).name
        match = _OLD_NAME.match(old_name)
        if not match:
            continue
        type_id = match.group("type")
        src = run_dir / ref
        new_name = evidence_frame_name(type_id, index, t)
        dst = run_dir / "frames" / new_name
        if not src.is_file() and not dst.is_file():
            continue
        out[ref] = f"frames/{new_name}"
        if src.is_file() and not dst.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    return out


def _replace_in_obj(obj, mapping: dict[str, str]):
    if isinstance(obj, str):
        return mapping.get(obj, obj)
    if isinstance(obj, list):
        return [_replace_in_obj(item, mapping) for item in obj]
    if isinstance(obj, dict):
        return {key: _replace_in_obj(value, mapping) for key, value in obj.items()}
    return obj


def _upgrade_reports(run_dir: Path, *, lang: str) -> int:
    """把旧的 `- `frames/x.jpg`` 列表项改成图片，并按新模板重写 HTML。"""
    changed = 0
    for md in sorted(run_dir.glob("report*.md")):
        text = md.read_text(encoding="utf-8")
        lines: list[str] = []
        for line in text.splitlines():
            match = _FRAME_BULLET.match(line)
            if not match:
                lines.append(line)
                continue
            ref = match.group(1)
            name = ref.rsplit("/", 1)[-1]
            stamp = _FRAME_STAMP.search(name)
            alt = (
                f"t={int(stamp.group(1))}.{stamp.group(2)}s"
                if stamp
                else "evidence frame"
            )
            lines.append(f"![{alt}]({ref})")
        new_md = "\n".join(lines) + ("\n" if text.endswith("\n") else "")
        if new_md != text:
            md.write_text(new_md, encoding="utf-8")
            changed += 1
        html_lang = "en" if md.name.endswith(".en.md") else "zh" if md.name.endswith(".zh.md") else lang
        html_path = md.with_suffix(".html")
        new_html = render_html(new_md, lang=html_lang)
        old_html = html_path.read_text(encoding="utf-8") if html_path.is_file() else ""
        if new_html != old_html:
            html_path.write_text(new_html, encoding="utf-8")
            changed += 1
    return changed


def backfill_run(run_dir: Path, *, dry_run: bool) -> tuple[int, int]:
    events_path = run_dir / "events.json"
    if not events_path.is_file():
        return (0, 0)
    try:
        data = json.loads(events_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (0, 0)
    if data.get("mode") != "hazard":
        return (0, 0)
    mapping: dict[str, str] = {}
    for index, event in enumerate(data.get("events") or []):
        mapping.update(_mapping_for_event(run_dir, event, index))
    if dry_run:
        return (len(mapping), 0)
    changed = 0
    for name in ("events.json", "player_package.json", "run_log.json"):
        path = run_dir / name
        if not path.is_file():
            continue
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        new_obj = _replace_in_obj(obj, mapping)
        if new_obj != obj:
            path.write_text(
                json.dumps(new_obj, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            changed += 1
    for path in run_dir.glob("report*.md"):
        text = path.read_text(encoding="utf-8")
        new_text = text
        for old, new in mapping.items():
            new_text = new_text.replace(old, new)
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            changed += 1
    # 旧报告的帧只是反引号路径；改成图片，并按新模板重写 HTML。
    changed += _upgrade_reports(run_dir, lang=str(data.get("lang") or "zh"))
    return (len(mapping), changed)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default="var/tasks")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    root = Path(args.root)
    if not root.is_dir():
        print(f"root not found: {root}")
        return 1
    runs = frames = files = 0
    for run_dir in sorted(root.glob("*/*")):
        if not (run_dir / "events.json").is_file():
            continue
        moved, changed = backfill_run(run_dir, dry_run=args.dry_run)
        if moved or changed:
            runs += 1
            frames += moved
            files += changed
            print(f"{'[dry-run] ' if args.dry_run else ''}{run_dir}: {moved} frames, {changed} files")
    print(f"done: {runs} run(s), {frames} frame(s), {files} file(s) updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
