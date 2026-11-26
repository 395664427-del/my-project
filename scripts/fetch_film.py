#!/usr/bin/env python3
"""授权影片抓取器（040 电影叙事索引 · M0 素材门槛）。

设计边界
--------
1. **许可证硬门**：只允许 `cc-by-3.0` / `cc-by-4.0` / `cc-by-sa-*` / `cc0` / `public-domain`。
   其它一律拒绝下载——本仓的运行时不引 CC-BY-NC（宪法 / AGENTS.md 许可红线），
   而"公版片"必须逐片留证，不允许"应该公版"就算公版。
2. **留证**：每部片落 `var/films/<film_id>/PROVENANCE.md` + `SOURCE.json`
   （来源 URL、许可种类与链接、下载时间、md5、时长/分辨率/帧率、逐文件 hash）。
3. **不入仓**：`var/*` 已在 `.gitignore`；本脚本不写仓库内任何媒体文件。
4. **可复现**：先下 `.part` 再原子改名；`--verify` 重新校验 md5 与 ffprobe 元数据。

为什么是 Blender 开放电影
------------------------
2026-11-09 实测：`archive.org` 与 `upload.wikimedia.org` 在本机网络下不可达（curl 000 / 超时），
`download.blender.org` 可达（200，实测约 2.5 MB/s）。Blender 开放电影是 **CC BY**，
有明确角色、场景与剪辑结构，适合验证"镜头→场景→幕 + 角色簇"这条链路。
**局限必须一起说**：这些是 8–15 分钟短片，不是 2 小时长片；FR-042 的 90 分钟预算仍未实测。

用法
----
    python scripts/fetch_film.py --list
    python scripts/fetch_film.py --get sintel_2010_720p
    python scripts/fetch_film.py --verify sintel_2010_720p
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
FILM_ROOT = REPO / "var" / "films"

#: 许可白名单。只认这五类；其余（含 CC-BY-NC / 无声明 / 商用授权）一律拒绝。
ALLOWED_LICENSES = {
    "cc-by-3.0",
    "cc-by-4.0",
    "cc-by-sa-3.0",
    "cc-by-sa-4.0",
    "cc0",
    "public-domain",
}

#: 影片注册表。只登记**实测可直连**的来源。
REGISTRY: dict[str, dict] = {
    "sintel_2010_720p": {
        "title": "Sintel (2010) 720p",
        "url": "https://download.blender.org/durian/movies/Sintel.2010.720p.mkv.zip",
        "archive": "zip",
        "media_glob": "*.mkv",
        "md5": "1f5de6a3822dc9ba4f1e273df9d23c2d",  # 官方 .md5（针对解压后的 mkv）
        "size_hint_mb": 681,
        "license": "cc-by-3.0",
        "license_url": "https://durian.blender.org/sharing/",
        "duration_s": 888,
        "why": "14:48，有 3 个主要角色、跨场景（村/雪原/洞窟/城市）与明确剪辑结构，最贴近 040 要验证的链路",
    },
    "tears_of_steel_2012": {
        "title": "Tears of Steel (2012)",
        "url": "https://download.blender.org/demo/movies/ToS/tears_of_steel_1080p.mov",
        "archive": None,
        "media_glob": "*",
        "md5": None,
        "size_hint_mb": 750,
        "license": "cc-by-3.0",
        "license_url": "https://mango.blender.org/sharing/",
        "duration_s": 734,
        "why": "12:14，实拍+CG 混合，人像清晰、镜头切换密，适合验证角色聚类纯度",
    },
    "big_buck_bunny_320": {
        "title": "Big Buck Bunny (2008) 320x180",
        "url": "https://download.blender.org/peach/bigbuckbunny_movies/BigBuckBunny_320x180.mp4.zip",
        "archive": "zip",
        "media_glob": "*.mp4",
        "md5": None,
        "size_hint_mb": 60,
        "license": "cc-by-3.0",
        "license_url": "https://peach.blender.org/about/",
        "duration_s": 596,
        "why": "9:56，体积小，用于先跑通管线（分辨率低，不作为角色纯度判据）",
    },
}


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _probe(path: Path) -> dict:
    """用 ffprobe 读时长/分辨率/帧率；缺 ffprobe 时如实返回空并说明。"""
    exe = shutil.which("ffprobe")
    if not exe:
        return {"probe": "unavailable", "reason": "ffprobe not found"}
    try:
        out = subprocess.run(
            [exe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,r_frame_rate,duration",
             "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=120, check=True,
        ).stdout
        data = json.loads(out or "{}")
        st = (data.get("streams") or [{}])[0]
        dur = st.get("duration") or (data.get("format") or {}).get("duration")
        num, _, den = str(st.get("r_frame_rate") or "0/1").partition("/")
        fps = round(float(num) / float(den), 3) if den and float(den) else None
        return {
            "probe": "ok",
            "width": st.get("width"),
            "height": st.get("height"),
            "fps": fps,
            "duration_s": round(float(dur), 2) if dur else None,
        }
    except Exception as exc:  # noqa: BLE001 - 探测失败不阻断入库，但必须如实记录
        return {"probe": "failed", "reason": f"{type(exc).__name__}: {exc}"}


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def _media_size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def cmd_list() -> int:
    width = max(len(k) for k in REGISTRY)
    for fid, meta in REGISTRY.items():
        target = FILM_ROOT / fid
        state = "已入库" if (target / "SOURCE.json").is_file() else "未下载"
        print(f"{fid:<{width}}  {meta['license']:<12} {meta['size_hint_mb']:>5} MB  {state}  {meta['title']}")
    print(f"\n落盘位置：{FILM_ROOT}（var/* 已 gitignore，不入仓）")
    print("许可白名单：" + ", ".join(sorted(ALLOWED_LICENSES)))
    return 0


def _download(url: str, dest: Path) -> None:
    """curl 断点续传；失败保留 .part 以便重试，成功才原子改名。"""
    part = dest.with_suffix(dest.suffix + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    attempts = 6
    for i in range(1, attempts + 1):
        proc = subprocess.run(
            ["curl", "-sS", "-L", "-C", "-", "--max-time", "1800", "-o", str(part), url],
            capture_output=True, text=True,
        )
        if proc.returncode == 0 and part.is_file() and part.stat().st_size > 0:
            shutil.move(str(part), str(dest))
            return
        have = _media_size(part)
        print(f"  下载失败（第 {i}/{attempts} 次，已收 {_fmt_bytes(have)}）：{(proc.stderr or '').strip()[:120]}")
        time.sleep(2)
    raise SystemExit(
        f"下载失败：{url}\n"
        f"已保留半截文件 {part}（{_fmt_bytes(_media_size(part))}），可直接重跑本命令续传。"
    )


def cmd_get(film_id: str) -> int:
    meta = REGISTRY.get(film_id)
    if not meta:
        print(f"未知影片：{film_id}（用 --list 看可用项）", file=sys.stderr)
        return 2
    license_ = str(meta["license"]).lower()
    if license_ not in ALLOWED_LICENSES:
        print(f"拒绝：{film_id} 的许可 {license_} 不在白名单内", file=sys.stderr)
        return 3

    target = FILM_ROOT / film_id
    target.mkdir(parents=True, exist_ok=True)
    raw = target / ("download" + Path(meta["url"]).suffix)

    if not raw.is_file() or raw.stat().st_size == 0:
        print(f"→ 下载 {meta['title']}（约 {meta['size_hint_mb']} MB）")
        _download(meta["url"], raw)
    print(f"  已就位：{raw.name}  {_fmt_bytes(raw.stat().st_size)}")

    media = raw
    if meta.get("archive") == "zip":
        print("→ 解压")
        with zipfile.ZipFile(raw) as zf:
            names = [n for n in zf.namelist() if Path(n).suffix.lower() in {".mkv", ".mp4", ".mov", ".webm"}]
            if not names:
                print("  压缩包里没有媒体文件", file=sys.stderr)
                return 4
            zf.extract(names[0], target)
            media = target / names[0]

    digest = _md5(media)
    expect = meta.get("md5")
    verified = None
    if expect:
        verified = digest.lower() == expect.lower()
        print(f"  md5 {digest}  {'✅ 与官方一致' if verified else '❌ 与官方不符: ' + expect}")

    probe = _probe(media)
    source = {
        "film_id": film_id,
        "title": meta["title"],
        "url": meta["url"],
        "license": meta["license"],
        "license_url": meta["license_url"],
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "media_file": media.name,
        "size_bytes": _media_size(media),
        "md5": digest,
        "md5_expected": expect,
        "md5_verified": verified,
        "duration_hint_s": meta.get("duration_s"),
        "probe": probe,
        "why": meta["why"],
    }
    (target / "SOURCE.json").write_text(json.dumps(source, ensure_ascii=False, indent=2), encoding="utf-8")
    (target / "PROVENANCE.md").write_text(_provenance(source), encoding="utf-8")
    print(f"  留证：{target / 'PROVENANCE.md'}")
    if verified is False:
        print("  ⚠️ md5 不符：该文件不得用于 M0 验收", file=sys.stderr)
        return 5
    return 0


def _provenance(src: dict) -> str:
    probe = src.get("probe") or {}
    return f"""# 素材留证 · {src['title']}

| 项 | 值 |
|---|---|
| 影片 | {src['title']} |
| 来源 URL | {src['url']} |
| 许可 | **{src['license']}**（{src['license_url']}） |
| 下载时间 | {src['fetched_at']} |
| 媒体文件 | `{src['media_file']}` |
| 大小 | {_fmt_bytes(src['size_bytes'])} |
| md5（实算） | `{src['md5']}` |
| md5（官方） | `{src['md5_expected'] or '官方未提供'}` |
| md5 校验 | {'一致' if src.get('md5_verified') else ('不一致 ⚠️ 不得用于验收' if src.get('md5_verified') is False else '无官方值可核')} |
| 时长 | {probe.get('duration_s') or src.get('duration_hint_s')} s |
| 分辨率 | {probe.get('width')}×{probe.get('height')} @ {probe.get('fps')} fps（ffprobe: {probe.get('probe')}） |

## 为什么选这部

{src['why']}

## 用途边界

- 仅用于 040 电影叙事索引的 **M0 验证**（镜头→场景→幕、角色簇、场景卡）。
- 上映以来本片在 `download.blender.org` 公开分发，许可为 CC BY；**再分发时必须署名**。
- **不得**据此宣称"已支持 2 小时长片"：本片为 {round((probe.get('duration_s') or src.get('duration_hint_s') or 0)/60, 1)} 分钟短片，
  FR-042 的 90 分钟预算仍未实测。
"""


def cmd_verify(film_id: str) -> int:
    target = FILM_ROOT / film_id
    src_path = target / "SOURCE.json"
    if not src_path.is_file():
        print(f"{film_id} 未入库（缺 SOURCE.json）", file=sys.stderr)
        return 2
    src = json.loads(src_path.read_text(encoding="utf-8"))
    media = target / src["media_file"]
    if not media.is_file():
        print(f"媒体文件缺失：{media}", file=sys.stderr)
        return 2
    digest = _md5(media)
    ok = digest == src["md5"]
    probe = _probe(media)
    print(f"{film_id}: md5 {'✅' if ok else '❌'}  时长={probe.get('duration_s')}s  "
          f"{probe.get('width')}×{probe.get('height')}  license={src['license']}")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="授权影片抓取器（040 M0 素材门槛）")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--list", action="store_true", help="列出可用影片与许可")
    g.add_argument("--get", metavar="FILM_ID", help="下载并留证")
    g.add_argument("--verify", metavar="FILM_ID", help="校验已入库影片")
    args = ap.parse_args(argv)
    if args.list:
        return cmd_list()
    if args.get:
        return cmd_get(args.get)
    return cmd_verify(args.verify)


if __name__ == "__main__":
    raise SystemExit(main())
