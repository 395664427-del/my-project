#!/usr/bin/env python3
"""按 video 整段重建角色与出场（040 T020/T021 的独立入口）。

为什么要这个脚本
----------------
`run_build` 里角色阶段只在"建索引时"跑一次，且需要显式传入检测器与嵌入器。
2026-11-10 发现 `film_characters.centroid` 只存了前 16 维（完整 768 维），
16 维上的余弦没有区分力（见 `film/merge.py` docstring）。要重算就必须
**按 video 整段重建** `film_characters` / `film_appearances`——这正是
`FilmStore.replace_characters` / `replace_appearances` 的语义。

本脚本做四件事（顺序固定，可重复运行）
--------------------------------------
1. 读 `film_shots`：把每个镜头映射到"所属场景 + 中点时刻 + 关键帧路径"；
2. YOLOX `person` 检测 → 裁片外扩 20% → `omni_v1` 外观嵌入（768 维，本地模型，零 token）；
3. 双条件增量聚类（阈值只从 `scenario/packs/film_index.py` 的 `FILM` 读）；
4. 整段重建 `film_characters` / `film_appearances`，并把质心维度写进 `coverage_json`。

边界
----
- **不删除**旧裁片文件（`frames/persons/` 会被同名覆盖）；只改数据库两表；
- 关系（`entity_relations`）**不在本脚本里重算**——角色变了之后要跑
  `scripts/rebuild_film_relations.py`（顺序：角色 → 关系）；
- 幂等：同一份关键帧 + 同一模型得到同一簇集合与同一 `character_id` 序列
  （簇按首次出现排序编号）。重复运行只覆盖同样的行。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/rebuild_film_characters.py \
      --db var/film_xcw.db --video v_xcw --tenant t1 --user u1
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from panoptes.film.characters import character_rows, cluster_crops, collect_crops, embed_crops
from panoptes.film.store import FilmStore
from panoptes.perception.detector import YoloXRoadUserDetector
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval.embeddings import get_embedder, is_semantic
from panoptes.scenario.packs.film_index import FILM

SHOT_INDEX_RE = re.compile(r"_(\d{5})$")


def _shot_index(shot_id: str) -> int | None:
    match = SHOT_INDEX_RE.search(str(shot_id or ""))
    return int(match.group(1)) if match else None


def _inputs(store: FilmStore, video_id: str, var_dir: Path):
    """镜头 → (关键帧路径, 所属场景, 中点时刻)。只取关键帧确实存在的镜头。"""
    frames_dir = var_dir / "film" / str(video_id) / "frames"
    frames_by_shot: dict[int, Path] = {}
    shot_scene: dict[int, str] = {}
    shot_times: dict[int, float] = {}
    missing = 0
    for shot in sorted(store.list_shots(video_id), key=lambda row: str(row.get("shot_id"))):
        index = _shot_index(str(shot.get("shot_id") or ""))
        scene_id = str(shot.get("scene_id") or "").strip()
        if index is None or not scene_id:
            continue
        stored = str(shot.get("keyframe") or "").strip()
        candidate = (var_dir / stored) if stored else (frames_dir / f"kf_{index:05d}.jpg")
        if not candidate.is_file():
            missing += 1
            continue
        frames_by_shot[index] = candidate
        shot_scene[index] = scene_id
        shot_times[index] = (float(shot["t_start"]) + float(shot["t_end"])) / 2.0
    return frames_by_shot, shot_scene, shot_times, missing


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="重建电影索引的角色与出场（零 token）")
    parser.add_argument("--db", required=True)
    parser.add_argument("--video", required=True, dest="video_id")
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--var-dir", default="var", help="媒体根（关键帧与裁片所在）")
    parser.add_argument("--detector-model", default="var/models/yolox_s.onnx")
    parser.add_argument("--detector-conf", type=float, default=0.15)
    parser.add_argument("--embedder", default="embeddinggemma2",
                        help="嵌入后端：embeddinggemma2（默认）/ siglip2")
    parser.add_argument("--embedder-dir", default="var/models/embeddinggemma-2")
    parser.add_argument("--dry-run", action="store_true", help="只检测/嵌入/聚类，不写库")
    args = parser.parse_args(argv)

    var_dir = Path(args.var_dir).resolve()
    db = Database(args.db, migrate=False)
    store = FilmStore(db, tenant_id=args.tenant, user_id=args.user)

    try:
        frames_by_shot, shot_scene, shot_times, missing = _inputs(store, args.video_id, var_dir)
    except Exception as exc:  # noqa: BLE001 - 读不动库要报清楚，不能当"没有镜头"
        print(f"读库失败（{args.db}）：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if not frames_by_shot:
        print(f"没有可用关键帧：{args.video_id}（先跑 BUILD）", file=sys.stderr)
        return 2

    detector = YoloXRoadUserDetector(
        args.detector_model, conf_threshold=float(args.detector_conf), nms_threshold=0.45)
    if not detector.available:
        print(f"YOLOX 不可用：{args.detector_model}（权重缺失或加载失败）", file=sys.stderr)
        return 2
    settings = PlatformSettings(
        retrieval_embedder=str(args.embedder),
        retrieval_model_dir=str(args.embedder_dir),
    )
    try:
        embedder = get_embedder(settings)
    except Exception as exc:  # noqa: BLE001 - 缺权重必须说清楚，不回退词法
        print(f"嵌入器不可用：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if not is_semantic(embedder):
        print(f"嵌入器不是语义模型（{getattr(embedder, 'profile_id', '?')}）；"
              "角色聚类需要真实外观向量，拒绝用词法/stub 向量冒充", file=sys.stderr)
        return 2

    started = time.perf_counter()
    crops = collect_crops(
        frames_by_shot, shot_scene, shot_times=shot_times, detector=detector,
        out_dir=var_dir / "film" / str(args.video_id) / "frames" / "persons")
    detect_s = time.perf_counter() - started

    embed_started = time.perf_counter()
    embed_crops(crops, embedder=embedder)
    embed_s = time.perf_counter() - embed_started

    clusters, low_evidence = cluster_crops(
        crops,
        merge_similarity=float(FILM.merge_similarity),
        desc_compat_min=float(FILM.desc_compat_min),
        min_cluster_size=int(FILM.min_cluster_size),
    )
    characters, appearances = character_rows(
        clusters, video_id=str(args.video_id), var_dir=var_dir)
    centroid_dim = len(characters[0]["centroid"]) if characters else 0
    wall = round(time.perf_counter() - started, 1)

    report = {
        "db": str(args.db),
        "video_id": args.video_id,
        "dry_run": bool(args.dry_run),
        "thresholds": {"merge_similarity": float(FILM.merge_similarity),
                       "desc_compat_min": float(FILM.desc_compat_min),
                       "min_cluster_size": int(FILM.min_cluster_size),
                       "source": "scenario/packs/film_index.py::FILM"},
        "shots_with_keyframes": len(frames_by_shot),
        "shots_missing_keyframe": missing,
        "crops": len(crops),
        "clusters": len(characters),
        # 簇大小 = 归入该簇的裁片数（不是场景数）；按大小降序便于和上次对比
        "cluster_sizes": sorted(
            (sum(1 for a in appearances
                 if a["character_id"] == c["character_id"]) for c in characters),
            reverse=True)[:10],
        "assigned_crops": len(appearances),
        "appearances_with_bbox": sum(
            1 for item in appearances if item.get("evidence_frames")),
        "low_evidence_clusters": len(low_evidence),
        "centroid_dim": centroid_dim,
        "embedder": getattr(embedder, "profile_id", ""),
        "detector": getattr(detector, "model_id", ""),
        "timing_s": {"detect": round(detect_s, 1), "embed": round(embed_s, 1),
                     "wall": wall},
    }

    if centroid_dim and centroid_dim < 32:
        print(f"质心维度只有 {centroid_dim}：疑似仍被截断，拒绝写库（应为 768）",
              file=sys.stderr)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 3

    if not args.dry_run:
        store.replace_characters(args.video_id, characters)
        store.replace_appearances(args.video_id, appearances)
        coverage = store.refresh_coverage(args.video_id, extra={
            # 显式写本轮真实值：coverage_json 的旧值不会自己消失
            "characters_total": len(characters),
            "characters_low_evidence": len(low_evidence),
            "characters_centroid_dim": centroid_dim,
            "characters_rebuilt_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "characters_rebuild_timing_s": report["timing_s"],
        })
        report["coverage"] = {
            key: coverage.get(key) for key in
            ("characters_total", "characters_centroid_dim", "characters_low_evidence")
        }

    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.dry_run:
        print("[dry-run] 未写库；去掉 --dry-run 才会重建 film_characters / film_appearances",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
