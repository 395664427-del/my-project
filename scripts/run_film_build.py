#!/usr/bin/env python3
"""用**生产路径** `film.build.run_build` 从零构建一部片的索引（040 T014/T023）。

为什么要有这个脚本
------------------
之前两部片（小城之春 / 青春之歌）是"脚本拼出来的"：镜头/场景用 `run_build`，
角色/关系/幕由若干临时脚本补跑。这会掩盖"生产路径到底跑不跑得通"。
本脚本只做一件事：把一部新片交给 `run_build`，一步跑完
解码 → 镜头 → 关键帧 → 场景 → 角色 → 关系 → 幕（含 act_id 回填）→ 分段树。

纪律
----
- **阈值一个字都不写**：镜头/场景/角色/幕的阈值全部从
  `scenario/packs/film_index.py::FILM` 读（宪法 VII），本文件只有路径与开关；
- **零 token**：不跑场景卡（`run_build` 本身也不含卡片阶段）；
- 可重复运行：同一输入重复跑，库里的行被整段重建（幂等）；不同 `--db` 得到同构结果；
- 角色阶段需要本机权重：`var/models/yolox_s.onnx` + `var/models/embeddinggemma-2`；
  缺任一个就 `--skip-characters`（此时关系与幕仍会跑，幕的特征里角色数为 0）。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/run_film_build.py \
      --video-path "/Users/jameswang/Desktop/公版电影/刘三姐.1960.国产彩色公版.mp4" \
      --video-id v_lsj --db var/film_lsj.db --tenant t1 --user u1

    # 结构复现对照（第二个库）
    ... --db var/film_lsj_rerun.db
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from panoptes.film.build import run_build
from panoptes.film.params import build_params
from panoptes.film.store import FilmStore
from panoptes.perception.detector import YoloXRoadUserDetector
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database
from panoptes.retrieval.embeddings import get_embedder, is_semantic
from panoptes.scenario.packs.film_index import FILM


def _ports(args, var_dir: Path):
    """检测器 + 嵌入器（都从本机权重加载，零 token）。失败如实返回 None 并说明原因。"""
    notes: list[str] = []
    detector = None
    embedder = None
    if args.skip_characters:
        notes.append("按 --skip-characters 跳过角色阶段")
        return detector, embedder, notes
    try:
        candidate = YoloXRoadUserDetector(
            args.detector_model, conf_threshold=float(args.detector_conf),
            nms_threshold=0.45)
        if candidate.available:
            detector = candidate
        else:
            notes.append(f"YOLOX 不可用：{args.detector_model}")
    except Exception as exc:  # noqa: BLE001 - 端口失败要如实降级，不让 BUILD 崩
        notes.append(f"检测器加载失败：{type(exc).__name__}: {exc}")
    try:
        settings = PlatformSettings(
            retrieval_embedder=str(args.embedder),
            retrieval_model_dir=str(args.embedder_dir),
        )
        candidate_embedder = get_embedder(settings)
        if is_semantic(candidate_embedder):
            embedder = candidate_embedder
        else:
            notes.append("嵌入器不是语义模型（词法/stub），角色阶段跳过")
    except Exception as exc:  # noqa: BLE001
        notes.append(f"嵌入器加载失败：{type(exc).__name__}: {exc}")
    if detector is None or embedder is None:
        # 任一缺失就整体跳过角色阶段（build 里两个都为 None 才跳过；传一半没有意义）
        notes.append("检测器或嵌入器缺失：角色阶段跳过（其余阶段照常）")
        return None, None, notes
    _ = var_dir
    return detector, embedder, notes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="用 run_build 从零构建电影索引")
    parser.add_argument("--video-path", required=True)
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--var-dir", default="var", help="媒体根（帧落 <var>/film/<video_id>/）")
    parser.add_argument("--detector-model", default="var/models/yolox_s.onnx")
    parser.add_argument("--detector-conf", type=float, default=0.15)
    parser.add_argument("--embedder", default="embeddinggemma2")
    parser.add_argument("--embedder-dir", default="var/models/embeddinggemma-2")
    parser.add_argument("--skip-characters", action="store_true")
    parser.add_argument("--skip-acts", action="store_true")
    parser.add_argument("--report-only", action="store_true",
                        help="不跑构建，只从已有库出报告（构建已完成但脚本报错时用）")
    parser.add_argument("--adaptive", action=argparse.BooleanOptionalAction, default=True,
                        help="镜头切分用自适应阈值（默认开；--no-adaptive 走固定 k）")
    args = parser.parse_args(argv)

    video_path = Path(args.video_path).expanduser()
    if not video_path.is_file():
        print(f"片源不存在：{video_path}", file=sys.stderr)
        return 2
    var_dir = Path(args.var_dir).resolve()
    frame_root = var_dir / "film"
    frame_root.mkdir(parents=True, exist_ok=True)
    db = Database(args.db)
    store = FilmStore(db, tenant_id=args.tenant, user_id=args.user)

    detector, embedder, port_notes = _ports(args, var_dir)
    params = build_params()
    started = time.perf_counter()
    if args.report_only:
        result = None
        port_notes = ["--report-only：跳过构建，仅读取已有索引"]
    else:
        result = run_build(
            db,
            video_id=args.video_id,
            video_path=str(video_path),
            tenant_id=args.tenant,
            user_id=args.user,
            params=params.split,
            scene_params=params.scenes,
            frame_root=frame_root,
            adaptive=bool(args.adaptive),
            shot_split_k=params.shot_split_k,
            detector=detector,
            embedder=embedder,
            character_params=params.characters,
            acts_enabled=not args.skip_acts,
        )
    wall = round(time.perf_counter() - started, 1)

    index = store.get_index(args.video_id) or {}
    coverage = index.get("coverage_json") or {}
    cost = index.get("cost_json") or {}
    scenes = store.list_scenes(args.video_id)
    shots = store.list_shots(args.video_id)
    act_rows = db.query(
        "SELECT segment_id, t_start, t_end, attributes_json FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'"
        " ORDER BY t_start", (args.tenant, args.user, args.video_id))
    act_ids = {str(row["segment_id"]) for row in act_rows}
    scene_act_ids = [str(scene.get("act_id") or "") for scene in scenes]
    orphans = sorted({act_id for act_id in scene_act_ids if act_id and act_id not in act_ids})
    missing_act = sum(1 for act_id in scene_act_ids if not act_id)
    act_sizes = []
    for row in act_rows:
        try:
            attributes = json.loads(row["attributes_json"] or "{}")
        except (TypeError, ValueError):
            attributes = {}
        act_sizes.append(len(attributes.get("scene_ids") or []))

    report = {
        "mode": "report-only" if args.report_only else "build",
        "video_path": str(video_path),
        "video_id": args.video_id,
        "db": str(args.db),
        "params_source": "scenario/packs/film_index.py::FILM",
        "thresholds": {
            "shot_split_k": params.shot_split_k,
            "scene_quantile": params.scenes["quantile"],
            "merge_similarity": params.characters["merge_similarity"],
            "act_range": [int(FILM.act_range[0]), int(FILM.act_range[1])],
        },
        "ports": {"detector": getattr(detector, "model_id", ""),
                  "embedder": getattr(embedder, "profile_id", ""),
                  "notes": port_notes},
        "wall_s": wall,
        "profile": (result.profile if result else {"note": "report-only"}),
        "shots": len(shots),
        "scenes": len(scenes),
        "acts": {
            "stage_status": coverage.get("stage_status", {}).get("acts"),
            "count": len(act_rows),
            "sizes": act_sizes,
            "min_size": min(act_sizes) if act_sizes else 0,
            "max_size": max(act_sizes) if act_sizes else 0,
            "version": coverage.get("acts_version"),
            "scenes_with_act": sum(1 for act_id in scene_act_ids if act_id),
            "orphans": len(orphans),
            "missing_act": missing_act,
        },
        "characters": _character_report(store, args.video_id, coverage),
        "relations": {
            "total": coverage.get("relations_total"),
            "by_type": {key: coverage.get(f"relations_{key.lower()}")
                        for key in ("CO_OCCURS", "SAME_SHOT", "ADJACENT")},
            "with_evidence": coverage.get("relations_with_evidence"),
            "skipped_no_evidence": coverage.get("relations_skipped_no_evidence"),
        },
        "coverage": {
            "shots_total": coverage.get("shots_total"),
            "shots_attributed": coverage.get("shots_attributed"),
            "shots_unprocessed": coverage.get("shots_unprocessed"),
            "scenes_total": coverage.get("scenes_total"),
            "cards_ok": coverage.get("cards_ok"),
        },
        "cost": cost,
        "notes": (result.notes if result else ["report-only：未重新构建"]),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _character_report(store: FilmStore, video_id: str, coverage: dict) -> dict:
    characters = store.list_characters(video_id)
    return {
        "clusters": len(characters),
        "centroid_dim": len(characters[0].get("centroid") or []) if characters else 0,
        "low_evidence": coverage.get("characters_low_evidence"),
        "naming_sources": sorted({str(c.get("naming_source") or "") for c in characters}),
    }


if __name__ == "__main__":
    raise SystemExit(main())
