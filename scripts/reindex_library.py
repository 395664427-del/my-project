#!/usr/bin/env python3
"""按当前编码器重建检索索引（004 换型迁移工具）。

用途：把库视频抽帧向量与任务产物文本向量重新写到新 profile 下。
换编码器（如 SigLIP 2 → EmbeddingGemma 2）后必须重跑——检索只读当前 profile 的向量，
旧代际向量保留但不会被命中，因此换型期间"搜不到"是预期行为，不是故障。

用法：
    # 先看会用哪个编码器、要处理多少条（不写库）
    .venv/bin/python scripts/reindex_library.py --dry-run

    # 全量重建（可后台跑）
    PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
    PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
    .venv/bin/python scripts/reindex_library.py

注意：
- 只重建"已完成且产物在本地"的任务；缺失产物会记 skipped 并继续，不静默算成功。
- 不删除旧 profile 的向量行；检索按 profile 隔离，回滚时用旧编码器重跑本脚本即可。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.config import PlatformSettings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.retrieval import indexer  # noqa: E402
from panoptes.retrieval.embeddings import (  # noqa: E402
    EmbedderUnavailable,
    get_embedder,
    supports_images,
)


def _profile_brief(embedder) -> dict:
    try:
        profile = embedder.profile()
    except Exception as exc:  # noqa: BLE001 - 打印诊断信息，不改变流程
        return {"profile_error": f"{type(exc).__name__}: {exc}"}
    return {
        "profile_id": profile.get("id"),
        "model_id": profile.get("model_id"),
        "dimension": profile.get("dimension"),
        "dtype": profile.get("dtype"),
        "modalities": profile.get("modalities"),
        "thresholds": profile.get("thresholds"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="重建库视频与任务产物的检索向量")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    parser.add_argument("--limit", type=int, default=0, help="最多处理多少个视频（0 = 全部）")
    parser.add_argument("--video-id", default="", help="只重建指定视频")
    parser.add_argument("--skip-tasks", action="store_true", help="跳过任务产物")
    parser.add_argument("--skip-videos", action="store_true", help="跳过库视频")
    args = parser.parse_args()

    settings = PlatformSettings()
    if args.dry_run:
        # dry-run 不构造编码器，避免为一个统计动作加载几 GB 权重。
        embedder = None
        brief = {"embedder": settings.retrieval_embedder,
                 "model_dir": settings.retrieval_model_dir,
                 "device": settings.retrieval_model_device,
                 "dtype": settings.retrieval_model_dtype}
    else:
        try:
            embedder = get_embedder(settings)
        except EmbedderUnavailable as exc:
            print(json.dumps({"error": "embedder_unavailable", "reason": str(exc)},
                             ensure_ascii=False))
            return 2
        brief = _profile_brief(embedder)

    db = Database(settings.db_target)
    # db.query 返回 sqlite3.Row（不支持 .get）；统一转成 dict，异常分支才不会二次崩溃。
    videos = [] if args.skip_videos else [dict(row) for row in db.query(
        "SELECT * FROM videos WHERE deleted_at IS NULL"
        + (" AND id = ?" if args.video_id else "")
        + " ORDER BY created_at",
        (args.video_id,) if args.video_id else (),
    )]
    if args.limit:
        videos = videos[: args.limit]
    tasks = [] if args.skip_tasks else [dict(row) for row in db.query(
        "SELECT * FROM tasks WHERE deleted_at IS NULL AND status = 'succeeded' ORDER BY created_at"
    )]

    print(json.dumps({
        "action": "dry_run" if args.dry_run else "reindex",
        "embedder": brief,
        "videos": len(videos),
        "tasks": len(tasks),
        "visual_ready": bool(embedder is not None and supports_images(embedder)),
    }, ensure_ascii=False), flush=True)
    if args.dry_run:
        return 0

    started = time.perf_counter()
    ok = failed = skipped = 0
    frame_total = 0
    for index, video in enumerate(videos, start=1):
        if not supports_images(embedder):
            skipped += 1
            continue
        try:
            result = indexer.index_library_video(
                db, dict(video), settings=settings, embedder=embedder
            )
            ok += 1
            frame_total += int((result.get("indexed") or {}).get("frames") or 0)
        except Exception as exc:  # noqa: BLE001 - 单条失败不能中断整批
            failed += 1
            print(json.dumps({
                "video_id": video.get("id"), "video": video.get("name"),
                "error": f"{type(exc).__name__}: {str(exc)[:200]}",
            }, ensure_ascii=False), flush=True)
        if index % 10 == 0 or index == len(videos):
            elapsed = time.perf_counter() - started
            print(json.dumps({
                "progress": f"{index}/{len(videos)}",
                "frames": frame_total,
                "ok": ok, "failed": failed, "skipped": skipped,
                "elapsed_s": round(elapsed, 1),
                "per_video_s": round(elapsed / index, 2),
            }, ensure_ascii=False), flush=True)

    task_ok = task_failed = 0
    for index, task in enumerate(tasks, start=1):
        try:
            indexer.index_task(db, dict(task), settings=settings, embedder=embedder)
            task_ok += 1
        except Exception as exc:  # noqa: BLE001 - 产物缺失是正常情况
            task_failed += 1
            print(json.dumps({
                "task_id": task.get("id"),
                "error": f"{type(exc).__name__}: {str(exc)[:160]}",
            }, ensure_ascii=False), flush=True)
        if index % 20 == 0 or index == len(tasks):
            print(json.dumps({"tasks_progress": f"{index}/{len(tasks)}",
                              "ok": task_ok, "failed": task_failed},
                             ensure_ascii=False), flush=True)

    print(json.dumps({
        "done": True,
        "videos_ok": ok, "videos_failed": failed, "videos_skipped": skipped,
        "frames_indexed": frame_total,
        "tasks_ok": task_ok, "tasks_failed": task_failed,
        "elapsed_s": round(time.perf_counter() - started, 1),
    }, ensure_ascii=False), flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
