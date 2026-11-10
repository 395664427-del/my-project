#!/usr/bin/env python3
"""只重算一部片的关系（证据硬门槛版，FR-025 / FR-029）。

为什么要单独一个脚本
--------------------
`run_build` 只在**建索引时**生成三类关系（`CO_OCCURS` / `SAME_SHOT` / `ADJACENT`）。
已有片（`var/film_xcw.db` / `var/film_qczg.db`）
里的关系是旧版"空证据边"：`evidence_frames=[]`、`scene_id=''`、时间区间 NULL。
按 FR-029「无证据的关系 MUST NOT 入库」，这些是**违规数据**，不是待补数据——必须删掉重算。
重跑整条 BUILD 会重新解码 92 分钟，不划算，所以只重算关系这一段。

幂等
----
同一份 `film_scenes` / `film_appearances` / 帧目录重复运行，**边集合完全一致**
（自增 `id` 与 `relations_rebuilt_at` 时间戳会变，其余字段稳定）。
`--dry-run` 只打印将要写入的边，不碰库。

证据从哪来（与 `film/build.py::co_occurrence_rows` 同一实现）
-----------------------------------------------------------
① 角色在该场景的 `film_appearances.evidence_frames`；
② 该场景的场景证据帧（`frames/scenes/<scene_id>_*.jpg`）；
③ 该场景所含镜头的关键帧（优先用 `film_shots.keyframe`，为空时按
   `sh_<video>_<index:05d>` 回退到 `frames/kf_<index:05d>.jpg`）。
每张都要能落地（`<var>/<path>` 存在）；一张都没有 → 不写这条边，计入
`coverage_json.relations_skipped_no_evidence`。

顺带回填 `film_shots.keyframe`（旧 BUILD 没存这列）：只写**文件确实存在**的行，
不改时间/归属字段，重复运行幂等。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/rebuild_film_relations.py \
      --db var/film_xcw.db --video-id v_xcw --tenant t1 --user u1 --var-dir var
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

from panoptes.film.build import REL_TYPES, relation_rows
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database

SHOT_INDEX_RE = re.compile(r"_(\d{5})$")


def _shot_index(shot_id: str) -> int | None:
    match = SHOT_INDEX_RE.search(str(shot_id or ""))
    return int(match.group(1)) if match else None


def _frame_candidates(
    *, video_id: str, var_dir: Path, shots: list[dict], scenes: list[dict],
) -> dict[str, list[Path]]:
    """每个场景的候选帧：镜头关键帧 + 场景证据帧（顺序即优先级）。"""
    frames_dir = var_dir / "film" / str(video_id) / "frames"
    scenes_dir = frames_dir / "scenes"
    by_scene: dict[str, list[Path]] = {str(s["scene_id"]): [] for s in scenes}
    for shot in shots:
        scene_id = str(shot.get("scene_id") or "")
        if scene_id not in by_scene:
            continue
        stored = str(shot.get("keyframe") or "").strip()
        if stored:
            by_scene[scene_id].append(var_dir / stored)
            continue
        index = _shot_index(str(shot.get("shot_id") or ""))
        if index is not None:
            by_scene[scene_id].append(frames_dir / f"kf_{index:05d}.jpg")
    if scenes_dir.is_dir():
        for scene_id in by_scene:
            by_scene[scene_id].extend(sorted(scenes_dir.glob(f"{scene_id}_*.jpg")))
    return by_scene


def _backfill_keyframes(
    db, *, tenant: str, user: str, video_id: str, var_dir: Path, shots: list[dict],
) -> int:
    """把已存在的关键帧路径写回 `film_shots.keyframe`（旧 BUILD 没存这列）。

    只写**文件确实存在**的行；不改任何时间/归属字段。重复运行幂等（已有值不再覆盖）。
    理由：FR-005 要求镜头清单含关键帧；空列会让下游只能"再猜一次文件名"。
    """
    frames_dir = var_dir / "film" / str(video_id) / "frames"
    pending: list[tuple[str, str]] = []
    for shot in shots:
        if str(shot.get("keyframe") or "").strip():
            continue
        index = _shot_index(str(shot.get("shot_id") or ""))
        if index is None:
            continue
        candidate = frames_dir / f"kf_{index:05d}.jpg"
        if not candidate.is_file():
            continue
        try:
            stored = str(candidate.relative_to(var_dir))
        except ValueError:
            stored = str(candidate)
        pending.append((stored, str(shot["shot_id"])))
    if not pending:
        return 0
    with db.tx() as cur:
        for stored, shot_id in pending:
            cur.execute(
                "UPDATE film_shots SET keyframe = ?"
                " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND shot_id = ?"
                " AND (keyframe IS NULL OR keyframe = '')",
                (stored, tenant, user, str(video_id), shot_id),
            )
    return len(pending)


def _shot_inputs(shots: list[dict], *, var_dir: Path, video_id: str) -> tuple[list[dict], dict]:
    """关系生成需要的镜头输入：区间/所属场景 + 每镜头的关键帧候选。"""
    frames_dir = var_dir / "film" / str(video_id) / "frames"
    rows: list[dict] = []
    shot_frames: dict[int, list[Path]] = {}
    for shot in shots:
        index = _shot_index(str(shot.get("shot_id") or ""))
        if index is None:
            continue
        rows.append({
            "shot_index": index,
            "t_start": float(shot.get("t_start") or 0.0),
            "t_end": float(shot.get("t_end") or 0.0),
            "scene_id": str(shot.get("scene_id") or ""),
        })
        stored = str(shot.get("keyframe") or "").strip()
        candidates: list[Path] = []
        if stored:
            candidates.append(var_dir / stored)
        candidates.append(frames_dir / f"kf_{index:05d}.jpg")
        shot_frames[index] = [path for path in candidates if path.is_file()]
    return rows, shot_frames


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="重算电影索引的 CO_OCCURS 关系（带证据）")
    parser.add_argument("--db", required=True)
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--var-dir", default="var", help="媒体根（证据路径相对它记录）")
    parser.add_argument("--max-frames", type=int, default=4)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    var_dir = Path(args.var_dir).resolve()
    frame_root = var_dir / "film"
    # migrate=False：这是**已有索引**的修复脚本，不该顺手改 schema（dry-run 尤其不能）
    db = Database(args.db, migrate=False)
    store = FilmStore(db, tenant_id=args.tenant, user_id=args.user)

    try:
        scenes = store.list_scenes(args.video_id)
    except Exception as exc:  # noqa: BLE001 - 表不存在/库损坏都要说清楚，不当"没有场景"
        print(f"读库失败（{args.db}）：{type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    if not scenes:
        print(f"没有场景：{args.video_id}（先跑 BUILD）", file=sys.stderr)
        return 2
    shots = store.list_shots(args.video_id)
    appearances = store.list_appearances(args.video_id)
    spans = {str(s["scene_id"]): (float(s["t_start"]), float(s["t_end"])) for s in scenes}
    scene_frames = _frame_candidates(
        video_id=args.video_id, var_dir=var_dir, shots=shots, scenes=scenes)

    keyframes_backfilled = 0
    if not args.dry_run:
        keyframes_backfilled = _backfill_keyframes(
            db, tenant=args.tenant, user=args.user, video_id=args.video_id,
            var_dir=var_dir, shots=shots)

    shot_rows, shot_frames = _shot_inputs(shots, var_dir=var_dir, video_id=args.video_id)
    rows, skipped = relation_rows(
        appearances, video_id=args.video_id, scenes=spans, shots=shot_rows,
        scene_frames=scene_frames, shot_frames=shot_frames, frame_root=frame_root,
        max_frames=max(1, int(args.max_frames)),
    )
    with_evidence = [row for row in rows if row.get("evidence_frames")]
    by_type = {rel_type: sum(1 for row in rows if row["rel_type"] == rel_type)
               for rel_type in REL_TYPES}
    unresolved = [
        frame for row in rows for frame in row.get("evidence_frames") or []
        if not (var_dir / frame).is_file()
    ]
    summary = {
        "db": str(args.db),
        "video_id": args.video_id,
        "dry_run": bool(args.dry_run),
        "scenes": len(scenes),
        "appearances": len(appearances),
        "relations_total": len(rows),
        "relations_with_evidence": len(with_evidence),
        "relations_by_type": by_type,
        "relations_skipped_no_evidence": skipped.get("total", 0),
        "relations_skipped_by_type": {
            key: int(skipped.get(key, 0)) for key in ("co_occurs", "same_shot", "adjacent")
        },
        "evidence_frames": sum(len(row.get("evidence_frames") or []) for row in rows),
        "evidence_unresolved": len(unresolved),
        "keyframes_backfilled": keyframes_backfilled,
        "sample": [
            {
                "scene_id": row["scene_id"],
                "pair": [row["source_id"], row["target_id"]],
                "weight": row["weight"],
                "evidence": len(row["evidence_frames"]),
            }
            for row in rows[:3]
        ],
    }

    if args.dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 1 if unresolved else 0

    store.replace_relations(args.video_id, rows)
    extra = {
        "relations_total": len(rows),
        "relations_with_evidence": len(with_evidence),
        "relations_skipped_no_evidence": int(skipped.get("total", 0)),
        "relations_skipped_by_type": {
            key: int(skipped.get(key, 0)) for key in ("co_occurs", "same_shot", "adjacent")
        },
        "relations_rebuilt_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    for rel_type in REL_TYPES:
        extra[f"relations_{rel_type.lower()}"] = by_type[rel_type]
    coverage = store.refresh_coverage(args.video_id, extra=extra)
    summary["coverage_relations"] = {
        key: coverage.get(key) for key in
        ("relations_total", "relations_with_evidence", "relations_skipped_no_evidence")
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if (unresolved or skipped.get("total", 0) or len(with_evidence) != len(rows)) else 0


if __name__ == "__main__":
    raise SystemExit(main())
