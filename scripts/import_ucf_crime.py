#!/usr/bin/env python3
"""把 UCF-Crime 的时序标注转成我们的事件级 GT（JSONL）。

输入（`scripts/fetch_datasets.py --get ucf_crime_min` 拉到 `var/datasets/ucf_crime_min/`）：
- `UCF_Crimes-Train-Test-Split/Temporal_Anomaly_Annotation_for_Testing_Videos.txt`
  格式：`<视频文件名>  <类别>  <start_frame_1> <end_frame_1>  <start_frame_2> <end_frame_2>`
  无异常区间填 `-1 -1`。
- 解压后的视频（任意子目录；按文件名匹配）。

输出：
- `var/datasets/ucf_crime_min/gt_ucf_crime.jsonl`
  每行：`{video, path, fps, n_frames, ucf_class, bucket, t_start_s, t_end_s, label, source, usage_tier}`
- 终端打印按类别/桶的统计，以及"缺视频"的清单（只下了标注、视频没下时很常见）。

口径说明
--------
- 帧号是**从 0 开始**还是 1 开始，原始标注未明说；本脚本按 0 基处理，并在输出里带 `frame_base=0`。
- 秒 = frame / fps；fps 用 ffprobe 实测（不信容器元数据的平均值）。
- `bucket` 是我们自己的场景桶，仅用于分组统计，**不改变原类别**。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO / "var" / "datasets" / "ucf_crime_min"
ANNOT_REL = "UCF_Crimes-Train-Test-Split/Temporal_Anomaly_Annotation_for_Testing_Videos.txt"

#: UCF-Crime 原类别 → 我们的场景桶（只用于统计与筛选）
BUCKETS = {
    "Abuse": "violence",
    "Assault": "violence",
    "Fighting": "violence",
    "RoadAccidents": "traffic",
    "Arson": "fire",
    "Explosion": "fire",
    "Arrest": "public_safety",
    "Burglary": "public_safety",
    "Robbery": "public_safety",
    "Shooting": "public_safety",
    "Shoplifting": "public_safety",
    "Stealing": "public_safety",
    "Vandalism": "public_safety",
    "Normal": "normal",
    "Normal_Videos_event": "normal",
}


def probe_fps(path: Path) -> tuple[float, int]:
    """返回 (fps, n_frames)。ffprobe 失败则 (0.0, 0)。"""
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=avg_frame_rate,nb_frames",
             "-of", "json", str(path)],
            stderr=subprocess.DEVNULL, timeout=20,
        )
        import json as _json
        data = _json.loads(out or b"{}")
        streams = data.get("streams") or [{}]
        st = streams[0]
        rate = st.get("avg_frame_rate") or "0/1"
        num, _, den = rate.partition("/")
        fps = float(num) / float(den) if den and float(den) else 0.0
        n = int(st.get("nb_frames") or 0)
        return round(fps, 3), n
    except Exception:  # noqa: BLE001 - 探测失败不阻断整批
        return 0.0, 0


def index_videos(root: Path) -> dict[str, Path]:
    """按文件名建索引（忽略目录层级）。"""
    idx: dict[str, Path] = {}
    for p in root.rglob("*"):
        if p.suffix.lower() in (".mp4", ".avi", ".mkv", ".webm") and p.is_file():
            idx.setdefault(p.name, p)
    return idx


def parse_annotations(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        name, cls = parts[0], parts[1]
        nums = parts[2:]
        spans: list[tuple[int, int]] = []
        for i in range(0, len(nums) - 1, 2):
            try:
                a, b = int(nums[i]), int(nums[i + 1])
            except ValueError:
                continue
            if a < 0 or b < 0 or b <= a:
                continue
            spans.append((a, b))
        rows.append({"video": name, "ucf_class": cls, "spans": spans})
    return rows


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="UCF-Crime 标注 → 事件级 GT JSONL")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)

    root = Path(args.root)
    annot = root / ANNOT_REL
    if not annot.exists():
        print(f"✘ 找不到标注文件：{annot}\n  先跑 scripts/fetch_datasets.py --get ucf_crime_min --accept-research-only",
              file=sys.stderr)
        return 2

    rows = parse_annotations(annot)
    videos = index_videos(root)
    out_path = Path(args.out) if args.out else root / "gt_ucf_crime.jsonl"

    missing: list[str] = []
    by_class = Counter()
    by_bucket = Counter()
    span_count = 0
    written = 0

    with out_path.open("w", encoding="utf-8") as fh:
        for row in rows:
            name = row["video"]
            path = videos.get(name) or videos.get(Path(name).stem + ".mp4")
            if path is None:
                missing.append(name)
                continue
            fps, n_frames = probe_fps(path)
            cls = row["ucf_class"]
            bucket = BUCKETS.get(cls, "other")
            by_class[cls] += 1
            by_bucket[bucket] += 1
            spans = row["spans"] or []
            if not spans:
                # 正常视频：整段都是 normal，给一条覆盖全片的记录
                end_s = (n_frames / fps) if (fps and n_frames) else 0.0
                rec = {
                    "video": name, "path": str(path.relative_to(root)),
                    "fps": fps, "n_frames": n_frames, "frame_base": 0,
                    "ucf_class": cls, "bucket": bucket,
                    "t_start_s": 0.0, "t_end_s": round(end_s, 3),
                    "label": "normal", "source": "ucf_crime", "usage_tier": "dev",
                }
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                written += 1
                continue
            for a, b in spans:
                span_count += 1
                t0 = round(a / fps, 3) if fps else 0.0
                t1 = round(b / fps, 3) if fps else 0.0
                rec = {
                    "video": name, "path": str(path.relative_to(root)),
                    "fps": fps, "n_frames": n_frames, "frame_base": 0,
                    "ucf_class": cls, "bucket": bucket,
                    "t_start_s": t0, "t_end_s": t1,
                    "label": "event", "source": "ucf_crime", "usage_tier": "dev",
                }
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                written += 1

    print(f"✔ 写出 {written} 条 → {out_path}")
    print(f"  标注视频 {len(rows)} 段；已找到视频 {len(rows) - len(missing)} 段；异常区间 {span_count} 个")
    if by_class:
        print("  按类别：" + "，".join(f"{k}={v}" for k, v in by_class.most_common()))
    if by_bucket:
        print("  按场景桶：" + "，".join(f"{k}={v}" for k, v in by_bucket.most_common()))
    if missing:
        print(f"  ⚠️ 缺视频 {len(missing)} 段（视频还没下载完时会这样）：{', '.join(missing[:6])}"
              + (" …" if len(missing) > 6 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
