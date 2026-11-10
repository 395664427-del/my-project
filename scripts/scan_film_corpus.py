#!/usr/bin/env python3
"""公版电影语料登记器（040 电影叙事索引 / 042 外部锚点 / 017 长视频覆盖）。

为什么需要它
------------
本仓缺的是**真长视频**：`eval/dr_v1.yaml` 自述 45–60 分钟长片为 0，012 validation 里
"真实长视频"未验证。2026-11-09 本机拿到 27 部公版电影（46.30 小时，最长 2:58:41），
但这批片子此前只存在于桌面目录的一份 markdown 清单里，机器不可读、不可复核。
本脚本把它变成**可复核的登记表**：元数据一律 ffprobe 实测，重扫会保留人工结论。

设计边界
--------
1. **只读外部目录**：扫描模式不改动、不移动、不改名任何源文件。
2. **不下载、不入仓**：媒体留在 `source_dir`；`var/*` 已在 `.gitignore`。
   需要给引擎喂片时用 `--import <id>` 建**符号链接**到 `var/films/<id>/`，
   避免 18 GB 复制（`--copy` 显式要求才复制）。
3. **实测优先**：时长/分辨率/帧率/音轨/字幕轨全部 ffprobe 实测，
   不信文件名、不信容器自报 duration（沿用 `media/probe.py` 的口径）。
4. **人工结论可保留**：`title_zh` / `integrity` / `integrity_note` / `roles`
   属于人工判断，重扫时按 `id` 继承，不被机械覆盖。
5. **版权红线**：文件名写"公版/国产公版/彩色修复"**不等于**法律状态已确认。
   本表只记技术事实与"来源自述"，不构成权利结论。

用法
----
    # 扫描外部目录，重写登记表（保留人工字段）
    python scripts/scan_film_corpus.py --scan-dir "/Users/jameswang/Desktop/公版电影"

    # 复核登记表与磁盘是否一致（时长/分辨率漂移会报出来）
    python scripts/scan_film_corpus.py --verify

    # 抽样解码查损伤（慢；每部 5 个时间点各解 1 帧）
    python scripts/scan_film_corpus.py --verify --integrity

    # 给引擎用时建链接
    python scripts/scan_film_corpus.py --import xiaocheng_zhichun_1948
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover - 环境缺失时给出可执行提示
    sys.exit("需要 PyYAML：python3 -m pip install pyyaml")

REPO = Path(__file__).resolve().parent.parent
REGISTRY = REPO / "eval" / "film_corpus.yaml"
IMPORT_ROOT = REPO / "var" / "films"
SAMPLE_POINTS = (0.05, 0.25, 0.50, 0.75, 0.95)

# 人工字段：重扫时按 id 继承，不被 ffprobe 覆盖
CURATED_KEYS = ("title_zh", "title_en", "integrity", "integrity_note", "roles", "notes")

# 文件名 -> 稳定 id。手写而非自动音译：id 会进产物路径与报告，必须稳定可读。
ID_MAP = {
    "A.Star.Is.Born.1937.一个明星的诞生.mp4": "a_star_is_born_1937",
    "Charade.1963.谜中谜.mp4": "charade_1963",
    "Dont.Look.in.the.Basement.1973.别往地下室看.mp4": "dont_look_in_the_basement_1973",
    "Eegah.1962.伊加.mp4": "eegah_1962",
    "Gullivers.Travels.1939.格列佛游记.mp4": "gullivers_travels_1939",
    "Jungle.Book.1942.丛林之书.mp4": "jungle_book_1942",
    "Manos.The.Hands.of.Fate.1966.外星魔手.mp4": "manos_1966",
    "McLintock.1963.麦克林托克.mp4": "mclintock_1963",
    "Night.of.the.Living.Dead.1968.彩色版.活死人之夜.mp4": "night_of_the_living_dead_1968",
    "Santa.Claus.Conquers.the.Martians.1964.圣诞老人征服火星人.mp4": "santa_claus_1964",
    "The.Corpse.Grinders.1971.碎尸机.mp4": "the_corpse_grinders_1971",
    "The.Incredibly.Strange.Creatures.1964.怪异生物.mp4": "the_incredibly_strange_1964",
    "The.Little.Princess.1939.小公主.mp4": "the_little_princess_1939",
    "The.Snows.of.Kilimanjaro.1952.乞力马扎罗的雪.mp4": "the_snows_of_kilimanjaro_1952",
    "一江春水向东流.1947.彩色修复.国产公版.mp4": "yijiang_chunshui_1947",
    "五朵金花.1959.国产彩色公版.mp4": "wuduo_jinhua_1959",
    "刘三姐.1960.国产彩色公版.mp4": "liusanjie_1960",
    "大闹天宫.1964.国产彩色公版.mp4": "da_nao_tiangong_1964",
    "女篮五号.1957.国产彩色公版.mp4": "nvlan_wuhao_1957",
    "小城之春.1948.彩色修复.国产公版.mp4": "xiaocheng_zhichun_1948",
    "早春二月.1963.国产彩色公版.mp4": "zaochun_eryue_1963",
    "林则徐.1959.国产彩色公版.mp4": "lin_zexu_1959",
    "祝福.1956.国产彩色公版.mp4": "zhufu_1956",
    "红色娘子军.1961.国产彩色公版.mp4": "hongse_niangzijun_1961",
    "舞台姐妹.1964.国产彩色公版.mp4": "wutai_jiemei_1964",
    "阿诗玛.1964.国产彩色公版.mp4": "ashima_1964",
    "青春之歌.1959.国产彩色公版.mp4": "qingchun_zhige_1959",
}


# --------------------------------------------------------------------------- probe

def _ffprobe(path: Path) -> dict[str, Any]:
    """实测元数据。失败抛 RuntimeError，绝不返回半成品让调用方误以为成功。"""
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 失败（{path.name}）：{proc.stderr.strip()[:200]}")
    return json.loads(proc.stdout or "{}")


def _hms(seconds: float) -> str:
    total = int(round(seconds))
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def _measure(path: Path) -> dict[str, Any]:
    info = _ffprobe(path)
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise RuntimeError(f"没有视频流：{path.name}")
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    format_duration = float((info.get("format") or {}).get("duration") or 0.0)
    # 视频流自己的 duration 才是 `t -> frame_no` 的底；容器 duration 可能更长
    # （实测 一江春水向东流 1947：stream 10528.97s / format 10721.16s，差 192s）。
    duration = float(video.get("duration") or format_duration or 0.0)
    num, _, den = str(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1").partition("/")
    fps = round(float(num) / float(den or 1), 3) if float(den or 1) else 0.0
    return {
        "duration_s": round(duration, 2),
        "container_duration_s": round(format_duration, 2),
        "duration_mismatch_s": round(format_duration - duration, 2),
        "nb_frames": int(video.get("nb_frames") or 0),
        "duration_hms": _hms(duration),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": fps,
        "vcodec": video.get("codec_name") or "",
        "pix_fmt": video.get("pix_fmt") or "",
        "acodec": (audio[0].get("codec_name") or "") if audio else "",
        "audio_channels": int(audio[0].get("channels") or 0) if audio else 0,
        "subtitle_streams": len(subs),
        "size_bytes": path.stat().st_size,
    }


def _integrity(path: Path) -> tuple[str, str]:
    """抽样解码。返回 (grade, note)。grade 只表达"抽样结论"，不等于全片无损。"""
    duration = float((_measure(path) or {}).get("duration_s") or 0.0)
    if duration <= 0:
        return "unverified", "时长未知，无法抽样"
    errors: list[str] = []
    for frac in SAMPLE_POINTS:
        ts = max(0.0, duration * frac)
        cmd = [
            "ffmpeg", "-v", "error", "-ss", f"{ts:.1f}", "-i", str(path),
            "-frames:v", "1", "-f", "null", "-",
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        n = len([ln for ln in (proc.stderr or "").splitlines() if ln.strip()])
        # "Referenced QT chapter track not found" 是无害警告，单独扣掉
        n_harmless = len([ln for ln in (proc.stderr or "").splitlines() if "QT chapter" in ln])
        errors.append(f"{int(frac * 100)}%:{max(0, n - n_harmless)}")
    counts = [int(item.split(":")[1]) for item in errors]
    if max(counts) == 0:
        return "clean", "5 点抽样解码零错误（≠ 全片零损失）"
    worst = max(counts)
    grade = "severe_damage" if worst > 10000 else "local_damage"
    return grade, f"抽样错误分布 {' · '.join(errors)}"


# --------------------------------------------------------------------------- scan

def _existing_curated() -> dict[str, dict[str, Any]]:
    if not REGISTRY.exists():
        return {}
    data = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
    out: dict[str, dict[str, Any]] = {}
    for film in data.get("films") or []:
        if isinstance(film, dict) and film.get("id"):
            out[str(film["id"])] = {k: film[k] for k in CURATED_KEYS if k in film}
    return out


def scan(source_dir: Path, *, integrity: bool = False) -> list[dict[str, Any]]:
    if not source_dir.is_dir():
        raise SystemExit(f"目录不存在：{source_dir}")
    curated = _existing_curated()
    films: list[dict[str, Any]] = []
    skipped: list[str] = []
    for path in sorted(source_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".mp4", ".mkv", ".mov", ".webm"}:
            continue
        film_id = ID_MAP.get(path.name)
        if film_id is None:
            skipped.append(path.name)
            film_id = path.stem.lower().replace(" ", "_")
        try:
            entry: dict[str, Any] = {"id": film_id, "file": path.name}
            entry.update(_measure(path))
        except RuntimeError as exc:
            print(f"[warn] {exc}", file=sys.stderr)
            continue
        entry.update(curated.get(film_id, {}))
        entry.setdefault("integrity", "unverified")
        entry.setdefault("integrity_note", "未抽样；需要时加 --integrity")
        entry.setdefault("roles", [])
        if integrity:
            grade, note = _integrity(path)
            entry["integrity"], entry["integrity_note"] = grade, note
        films.append(entry)
    if skipped:
        print(f"[warn] 未登记 id 的文件（已自动兜底命名，建议补 ID_MAP）：{skipped}", file=sys.stderr)
    return films


def write_registry(source_dir: Path, films: list[dict[str, Any]], updated: str) -> None:
    total_s = sum(float(f["duration_s"]) for f in films)
    total_bytes = sum(int(f["size_bytes"]) for f in films)
    payload = {
        "version": 1,
        "generated_by": "scripts/scan_film_corpus.py",
        "updated": updated,
        "source_dir": str(source_dir),
        "sample_points": list(SAMPLE_POINTS),
        "totals": {
            "films": len(films),
            "duration_s": round(total_s, 1),
            "duration_hours": round(total_s / 3600, 2),
            "size_bytes": total_bytes,
        },
        "discipline": [
            "只登记、不下载、不入仓：媒体在 source_dir，var/* 与 Git 都不含媒体。",
            "元数据一律 ffprobe 实测，不信文件名与容器自报时长。",
            "integrity 只表达抽样结论；抽样零错误不等于全片零错误。",
            "文件名标注的公版/彩色修复不构成法律结论；对外分发前须自行核权利链。",
            "无对白字幕轨时不得假设可做字幕强索引；本批 27 部字幕轨实测为 0 时须写明。",
        ],
        "films": films,
    }
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_text(
        "# 公版电影语料登记表 —— 由 scripts/scan_film_corpus.py 生成，勿手改测量字段。\n"
        "# 人工字段（title_*/integrity*/roles/notes）重扫时会按 id 继承。\n"
        + yaml.safe_dump(payload, allow_unicode=True, sort_keys=False, width=100),
        encoding="utf-8",
    )


# --------------------------------------------------------------------------- verify / import

def verify(*, integrity: bool = False) -> int:
    data = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
    films = data.get("films") or []
    if not films:
        raise SystemExit(f"登记表为空：{REGISTRY}")
    source_dir = Path(data.get("source_dir") or "")
    problems = 0
    for film in films:
        path = source_dir / str(film["file"])
        if not path.exists():
            print(f"❌ {film['id']}: 文件不存在 {path}")
            problems += 1
            continue
        try:
            measured = _measure(path)
        except RuntimeError as exc:
            print(f"❌ {film['id']}: {exc}")
            problems += 1
            continue
        drift = []
        if abs(measured["duration_s"] - float(film["duration_s"])) > 0.5:
            drift.append(f"时长 {film['duration_s']}→{measured['duration_s']}")
        if (measured["width"], measured["height"]) != (film["width"], film["height"]):
            drift.append(f"分辨率 {film['width']}x{film['height']}→{measured['width']}x{measured['height']}")
        if abs(measured["fps"] - float(film["fps"])) > 0.02:
            drift.append(f"帧率 {film['fps']}→{measured['fps']}")
        if integrity:
            grade, note = _integrity(path)
            if grade != film.get("integrity"):
                drift.append(f"完整性 {film.get('integrity')}→{grade}（{note}）")
        if drift:
            print(f"⚠️  {film['id']}: " + " · ".join(drift))
            problems += 1
        else:
            print(f"✅ {film['id']}: {film['duration_hms']} {film['width']}x{film['height']}")
    print(f"\n{len(films)} 部登记 / {problems} 处漂移")
    return 1 if problems else 0


def import_film(film_id: str, *, copy: bool = False) -> int:
    data = yaml.safe_load(REGISTRY.read_text(encoding="utf-8")) or {}
    film = next((f for f in data.get("films") or [] if f.get("id") == film_id), None)
    if film is None:
        raise SystemExit(f"登记表里没有 id={film_id}；先 --scan-dir 或看 {REGISTRY}")
    source = Path(data["source_dir"]) / str(film["file"])
    if not source.exists():
        raise SystemExit(f"源文件不存在：{source}")
    dest_dir = IMPORT_ROOT / film_id
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / source.name
    if dest.exists() or dest.is_symlink():
        dest.unlink()
    if copy:
        print(f"复制中（{film['size_bytes'] / 1e6:.0f} MB）…")
        subprocess.run(["cp", str(source), str(dest)], check=True)
        mode = "copy"
    else:
        os.symlink(source, dest)
        mode = "symlink"
    (dest_dir / "SOURCE.json").write_text(
        json.dumps(
            {
                "film_id": film_id,
                "origin": str(source),
                "import_mode": mode,
                "measured": {k: film[k] for k in ("duration_s", "width", "height", "fps")},
                "integrity": film.get("integrity"),
                "license_caution": "来源自述为公版/彩色修复，非法律结论；对外分发前须核权利链。",
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"已就绪：{dest}（{mode}）")
    print(f"给引擎用的路径：{dest}")
    return 0


# --------------------------------------------------------------------------- cli

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="公版电影语料登记/复核/导入（只读外部目录）")
    parser.add_argument("--scan-dir", metavar="DIR", help="扫描目录并重写 eval/film_corpus.yaml")
    parser.add_argument("--verify", action="store_true", help="复核登记表与磁盘是否一致")
    parser.add_argument("--integrity", action="store_true", help="加做 5 点抽样解码（慢）")
    parser.add_argument("--import", dest="import_id", metavar="ID", help="把某部片链进 var/films/")
    parser.add_argument("--copy", action="store_true", help="--import 时复制而非建符号链接")
    parser.add_argument("--today", default="2026-11-10", help="写进登记表的日期（默认构建日）")
    args = parser.parse_args(argv)

    if args.scan_dir:
        source_dir = Path(args.scan_dir).expanduser().resolve()
        films = scan(source_dir, integrity=args.integrity)
        if not films:
            raise SystemExit("没扫到任何视频文件")
        write_registry(source_dir, films, args.today)
        total = sum(float(f["duration_s"]) for f in films) / 3600
        print(f"已写 {REGISTRY.relative_to(REPO)}：{len(films)} 部 / {total:.2f} 小时")
        return 0
    if args.verify:
        return verify(integrity=args.integrity)
    if args.import_id:
        return import_film(args.import_id, copy=args.copy)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
