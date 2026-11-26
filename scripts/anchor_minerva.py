#!/usr/bin/env python3
"""MINERVA 外部锚点：准备题目清单并（可选）抓取视频。

数据来源
--------
* 标注：Google DeepMind `neptune` 仓库公布的 MINERVA / Neptune JSON
  - https://storage.googleapis.com/neptunedata/minerva.json
  - https://storage.googleapis.com/neptunedata/neptune_full.json
  - 论文：arXiv:2505.00681（MINERVA）；arXiv:2412.09582（Neptune）
* 视频：MINERVA 只给 YouTube ID，不托管视频文件；本脚本用 yt-dlp 取回。

许可与红线（042 外部锚点纪律）
------------------------------
* 标注与配套材料按 DeepMind `neptune` 仓库声明为 **CC BY 4.0**；
  视频本身是 YouTube 上的第三方内容，**只用于内部学术评测，不重分发**。
* 全部产物落在 `var/anchors/minerva/`（已 gitignore），**不进仓库**。
* 锚点成绩只能作为"外部锚点上的选择题准确率"，**不得**写成产品准确率、
  事件召回率或安防结论（宪法 VI；042 FR-003）。
* 用法：`--help`；`prepare` 不触网；`videos` 需要能访问 YouTube 的网络。

用法
----
    python scripts/anchor_minerva.py prepare --dataset minerva
    python scripts/anchor_minerva.py prepare --dataset neptune --limit 200
    python scripts/anchor_minerva.py videos --selection var/anchors/minerva/selection.json
    python scripts/anchor_minerva.py status
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
ANCHOR_ROOT = ROOT / "var" / "anchors" / "minerva"

#: 公开可直连的标注文件（无需鉴权）。
SOURCES: dict[str, dict[str, Any]] = {
    "minerva": {
        "title": "MINERVA（复杂视频推理：5 选项 + 人工 reasoning 轨迹）",
        "url": "https://storage.googleapis.com/neptunedata/minerva.json",
        "file": "minerva.json",
        "paper": "arXiv:2505.00681",
        "license_original": "CC BY 4.0（neptune 仓库声明；视频为 YouTube 第三方内容）",
        "usage_tier": "dev",
        "scenarios": ["体育/棋类", "短片", "VLOG", "STEM 教学"],
        "why": "唯一带**人工 reasoning 轨迹 + 时间戳**的公开长视频推理集，"
               "正好用来检验我们的「过程可核」能力（043 的 T039–T044 缺的独立 GT 形状）",
    },
    "neptune": {
        "title": "Neptune（长视频理解原始集，带技能标签，无 reasoning 轨迹）",
        "url": "https://storage.googleapis.com/neptunedata/neptune_full.json",
        "file": "neptune_full.json",
        "paper": "arXiv:2412.09582",
        "license_original": "CC BY 4.0（neptune 仓库声明；视频为 YouTube 第三方内容）",
        "usage_tier": "dev",
        "scenarios": ["长视频问答", "计数", "时序"],
        "why": "规模更大（2955 题 / 2175 视频），可作召回侧的补充对照",
    },
}

#: 视频下载参数：分辨率与体积都要克制——我们只做内部评测。
#:
#: 优先取**渐进式单文件**（progressive）：分离的音视频流要合并，遇到损坏分片就会
#: "Conversion failed / Invalid data"，而合并后的文件我们只用来取证，不值得为它冒风险。
VIDEO_FORMAT = (
    "best[height<=480][ext=mp4]/best[height<=480]"
    "/bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best"
)
VIDEO_OUT_TEMPLATE = "%(id)s.%(ext)s"

_TIMESTAMP = re.compile(r"\b(\d{1,3}):([0-5]\d)\b")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timestamps(text: str) -> list[float]:
    """All mm:ss timestamps in a reasoning trace, in seconds."""
    found: list[float] = []
    for match in _TIMESTAMP.finditer(text or ""):
        found.append(int(match.group(1)) * 60 + int(match.group(2)))
    return sorted(found)


def _duration_bucket(seconds: float) -> str:
    """MINERVA paper's three buckets, using the trace's last timestamp as proxy."""
    if seconds < 300:
        return "lt5min"
    if seconds < 900:
        return "5to15min"
    return "gt15min"


def load_dataset(name: str) -> list[dict[str, Any]]:
    meta = SOURCES[name]
    path = ANCHOR_ROOT / meta["file"]
    if not path.is_file():
        raise SystemExit(
            f"缺少标注文件 {path}\n"
            f"先下载：\n  curl -L -o {path} {meta['url']}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit(f"{path} 不是列表结构")
    return data


def build_items(dataset: str, rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize one dataset row into our anchor item shape.

    The duration bucket follows the MINERVA paper (Fig. 3(c)): it is a property of
    the **video**, not of a single question.  A question whose trace only
    mentions 00:30 does not make its video a short video — so the bucket is
    computed from the longest trace across all questions of the same video.
    """
    items: list[dict[str, Any]] = []
    for row in rows:
        options = [row.get(f"answer_choice_{index}") for index in range(5)]
        if not any(options) or row.get("answer_id") is None:
            continue
        reasoning = str(row.get("reasoning") or "")
        stamps = _timestamps(reasoning)
        video_id = str(row.get("video_id") or "")
        items.append({
            "item_id": str(row.get("key") or f"{video_id}:{len(items)}"),
            "dataset": dataset,
            "video_id": video_id,
            "video_url": f"https://www.youtube.com/watch?v={video_id}",
            "question": str(row.get("question") or ""),
            "options": [str(option) for option in options],
            "answer_key": str(row.get("answer_id")),
            "answer_text": str(row.get("answer") or ""),
            "reasoning": reasoning,
            "reasoning_timestamps": stamps,
            "question_type": str(row.get("question_type") or row.get("question type") or ""),
            "split": str(row.get("split") or ""),
            "category": str(row.get("category") or ""),
            "duration_bucket": "",  # 按视频统一计算，见下方
            "trace_seconds": max(stamps) if stamps else 0.0,
            "has_reasoning": bool(reasoning),
            "evaluation_protocol": "non_independent_regression_or_anchor",
        })
    video_span: dict[str, float] = {}
    for item in items:
        video_id = str(item["video_id"])
        video_span[video_id] = max(video_span.get(video_id, 0.0), float(item["trace_seconds"]))
    for item in items:
        span = video_span.get(str(item["video_id"]), 0.0)
        item["trace_seconds"] = span
        item["duration_bucket"] = _duration_bucket(span)
    return items


def select_dev_subset(items: list[dict[str, Any]], *, per_bucket: int = 8,
                      per_bucket_questions: int = 3,
                      require_local: bool = False) -> dict[str, Any]:
    """Pick a stratified dev subset: three duration buckets × splits × skills.

    The subset is small on purpose — it exists to exercise the *pipeline*
    (localise → read → answer with citations), not to claim an accuracy number.
    """
    by_video: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        if require_local and not (ANCHOR_ROOT / "videos" / f"{item['video_id']}.mp4").is_file():
            # The video is not on disk (YouTube refused it); a selection that
            # points at a missing file cannot be run, so it is not selected.
            continue
        by_video[item["video_id"]].append(item)
    chosen: list[dict[str, Any]] = []
    seen_videos: set[str] = set()
    for bucket in ("lt5min", "5to15min", "gt15min"):
        bucket_videos = [
            video_id for video_id, group in by_video.items()
            if group[0]["duration_bucket"] == bucket
        ]
        bucket_videos.sort(key=lambda video_id: (-len(by_video[video_id]), video_id))
        picked = 0
        for video_id in bucket_videos:
            if picked >= per_bucket:
                break
            if video_id in seen_videos:
                continue
            group = sorted(by_video[video_id], key=lambda item: item["item_id"])
            # 优先取带 reasoning、题型不重复的题
            selected: list[dict[str, Any]] = []
            types: set[str] = set()
            for item in group:
                if len(selected) >= per_bucket_questions:
                    break
                if item["question_type"] in types:
                    continue
                types.add(item["question_type"])
                selected.append(item)
            if not selected:
                continue
            seen_videos.add(video_id)
            picked += 1
            chosen.extend(selected)
    return {
        "selected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "license": SOURCES["minerva"]["license_original"],
        "notice": "学术研究用途；不构成产品准确率声明；不重分发。",
        "items": chosen,
    }


def cmd_prepare(args: argparse.Namespace) -> int:
    ANCHOR_ROOT.mkdir(parents=True, exist_ok=True)
    rows = load_dataset(args.dataset)
    if args.limit:
        rows = rows[: args.limit]
    items = build_items(args.dataset, rows)
    items_path = ANCHOR_ROOT / f"items_{args.dataset}.jsonl"
    items_path.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in items) + "\n",
        encoding="utf-8")

    selection = select_dev_subset(
        items, per_bucket=args.per_bucket, per_bucket_questions=args.per_bucket_questions,
        require_local=args.require_local)
    selection_path = ANCHOR_ROOT / "selection.json"
    selection_path.write_text(
        json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    source_path = ANCHOR_ROOT / "SOURCE.json"
    source: dict[str, Any] = {}
    if source_path.is_file():
        source = json.loads(source_path.read_text(encoding="utf-8"))
    source.setdefault("dataset", args.dataset)
    source["licence"] = SOURCES[args.dataset]["license_original"]
    source["paper"] = SOURCES[args.dataset]["paper"]
    source["notice"] = "学术研究用途；不构成产品准确率声明；不重分发。"
    files = source.setdefault("files", {})
    meta = SOURCES[args.dataset]
    target = ANCHOR_ROOT / meta["file"]
    if target.is_file():
        files[meta["file"]] = {
            "url": meta["url"],
            "bytes": target.stat().st_size,
            "sha256": _sha256(target),
        }
    files[f"items_{args.dataset}.jsonl"] = {
        "derived_from": meta["file"],
        "bytes": items_path.stat().st_size,
        "sha256": _sha256(items_path),
        "items": len(items),
    }
    files["selection.json"] = {
        "derived_from": meta["file"],
        "bytes": selection_path.stat().st_size,
        "sha256": _sha256(selection_path),
        "items": len(selection["items"]),
    }
    source["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    source_path.write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")

    buckets = Counter(item["duration_bucket"] for item in items)
    types = Counter(item["question_type"] for item in items)
    print(f"items: {len(items)} → {items_path}")
    print(f"dev selection: {len(selection['items'])} → {selection_path}")
    print("duration buckets:", dict(buckets))
    print("question types:", dict(types.most_common(8)))
    print(f"SOURCE.json → {source_path}")
    return 0


def cmd_videos(args: argparse.Namespace) -> int:
    selection_path = Path(args.selection)
    if not selection_path.is_file():
        raise SystemExit(f"缺少 {selection_path}；先跑 prepare")
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    wanted: list[str] = []
    for item in selection["items"]:
        if item["video_id"] not in wanted:
            wanted.append(item["video_id"])
    videos_dir = ANCHOR_ROOT / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = ANCHOR_ROOT / "videos.manifest.json"
    manifest = {}
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    if args.limit:
        wanted = wanted[: args.limit]
    ok, failed, skipped = 0, [], 0
    for video_id in wanted:
        existing = videos_dir / f"{video_id}.mp4"
        if existing.is_file() and existing.stat().st_size > 0:
            # 断点续传：磁盘上已有的直接登记，不重下。
            manifest[video_id] = {
                "status": "ok", "url": f"https://www.youtube.com/watch?v={video_id}",
                "bytes": existing.stat().st_size, "sha256": _sha256(existing),
            }
            skipped += 1
            continue
        url = f"https://www.youtube.com/watch?v={video_id}"
        # 清掉上一轮留下的分片残骸，否则会一直撞同一个坏分片。
        for stale in videos_dir.glob(f"{video_id}.*"):
            if stale.suffix == ".mp4":
                continue
            try:
                stale.unlink()
            except OSError:
                pass
        command = [
            "yt-dlp", "--no-playlist", "--no-warnings",
            "--retries", "5", "--fragment-retries", "10",
            "-f", VIDEO_FORMAT, "--merge-output-format", "mp4",
            "-o", str(videos_dir / VIDEO_OUT_TEMPLATE), url,
        ]
        print(f"[{video_id}] 下载中…")
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=args.timeout)
            # Fallback: some videos are served only to a different client, or the
            # merged file is corrupt and needs a re-encode instead of a remux.
            if proc.returncode != 0:
                fallback = list(command)
                fallback[1:1] = ["--extractor-args", "youtube:player_client=tv,web_safari"]
                fallback += ["--recode-video", "mp4"]
                proc = subprocess.run(fallback, capture_output=True, text=True,
                                      timeout=args.timeout)
        except subprocess.TimeoutExpired:
            failed.append({"video_id": video_id, "reason": "timeout"})
            manifest[video_id] = {"status": "failed", "reason": "timeout"}
            continue
        path = videos_dir / f"{video_id}.mp4"
        if proc.returncode == 0 and path.is_file():
            manifest[video_id] = {
                "status": "ok",
                "url": url,
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            ok += 1
        else:
            manifest[video_id] = {
                "status": "failed",
                "url": url,
                "reason": (proc.stderr or "").strip().splitlines()[-1][:200] if proc.stderr else "unknown",
            }
            failed.append({"video_id": video_id, "reason": manifest[video_id]["reason"]})
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                              encoding="utf-8")
    print(f"成功 {ok}，已存在 {skipped}，失败 {len(failed)}")
    if failed:
        for item in failed[:10]:
            print(f"  失败 {item['video_id']}: {item['reason']}")
        print("提示：YouTube 在部分网络不可达；换个出口或代理后重跑本命令即可断点续传。")
    return 0 if ok or skipped else 1


def cmd_status(args: argparse.Namespace) -> int:
    source_path = ANCHOR_ROOT / "SOURCE.json"
    print(f"anchor root: {ANCHOR_ROOT}")
    if not source_path.is_file():
        print("尚未准备（先跑 prepare）")
        return 1
    source = json.loads(source_path.read_text(encoding="utf-8"))
    print(f"licence: {source.get('licence')}")
    print(f"notice: {source.get('notice')}")
    for name, meta in sorted((source.get("files") or {}).items()):
        print(f"  {name}: {meta.get('bytes')} bytes  sha256={str(meta.get('sha256'))[:16]}")
    manifest_path = ANCHOR_ROOT / "videos.manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        ok = sum(1 for item in manifest.values() if item.get("status") == "ok")
        print(f"videos: {ok}/{len(manifest)} 已下载")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    prepare = sub.add_parser("prepare", help="规范化标注 → items.jsonl + dev 选择集")
    prepare.add_argument("--dataset", choices=sorted(SOURCES), default="minerva")
    prepare.add_argument("--limit", type=int, default=0, help="只取前 N 条（调试用）")
    prepare.add_argument("--per-bucket", type=int, default=8, help="每档时长取几个视频")
    prepare.add_argument("--per-bucket-questions", type=int, default=3, help="每个视频取几道题")
    prepare.add_argument("--require-local", action="store_true",
                         help="只选本地已下载的视频（保证选集现在就能跑）")
    prepare.set_defaults(func=cmd_prepare)

    videos = sub.add_parser("videos", help="用 yt-dlp 取回选中的视频")
    videos.add_argument("--selection", default=str(ANCHOR_ROOT / "selection.json"))
    videos.add_argument("--timeout", type=int, default=900)
    videos.add_argument("--limit", type=int, default=0, help="只试前 N 个视频（探测通路用）")
    videos.set_defaults(func=cmd_videos)

    status = sub.add_parser("status", help="打印锚点现状")
    status.set_defaults(func=cmd_status)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
