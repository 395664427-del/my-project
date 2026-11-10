#!/usr/bin/env python3
"""把 `film_scenes.act_id` 回填成**幕段的规范 id**（040 / FR-010）。

背景（真实数据缺陷，不是风格问题）
----------------------------------
同一个"幕"曾有两套 id：
- `temporal_segments(level='act').segment_id` = `act_vqczg_0000`（`acts.act_segment_id`）；
- `film_scenes.act_id` = `v_qczg_act01`（早期脚本手拼）。
结果：用 `film_scenes.act_id` 去 `temporal_segments` 找幕行**永远找不到**，原型只能靠
`acts[].scene_ids` 反查绕开。

本脚本以 `temporal_segments.segment_id` 为唯一真值：
读幕段（含 attributes.scene_ids）→ 用 `acts.act_segment_id(video_id, act_index)` 生成
规范 id → 回填 `film_scenes.act_id` → 统计"孤儿 act_id"（`film_scenes` 里存在、
但 `temporal_segments` 里没有的 id）。

幂等：同一份幕段重复执行得到同一结果；`--dry-run` 只报告不写。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/backfill_film_act_ids.py \
      --db var/film_qczg.db --video-id v_qczg --tenant t1 --user u1
"""

from __future__ import annotations

import argparse
import json
import sys

from panoptes.film import acts
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="回填 film_scenes.act_id（规范幕段 id）")
    parser.add_argument("--db", required=True)
    parser.add_argument("--video-id", required=True)
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    db = Database(args.db, migrate=False)
    store = FilmStore(db, tenant_id=args.tenant, user_id=args.user)
    act_rows = db.query(
        "SELECT segment_id, t_start, t_end, attributes_json FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'"
        " ORDER BY t_start",
        (args.tenant, args.user, str(args.video_id)),
    )
    scenes = store.list_scenes(args.video_id)
    if not act_rows:
        print(f"没有幕段：{args.video_id}（先跑分幕）", file=sys.stderr)
        return 2
    if not scenes:
        print(f"没有场景：{args.video_id}", file=sys.stderr)
        return 2

    mapping: dict[str, str] = {}
    non_canonical = []
    for row in act_rows:
        segment_id = str(row["segment_id"])
        try:
            attributes = json.loads(row["attributes_json"] or "{}")
        except (TypeError, ValueError):
            attributes = {}
        index = attributes.get("act_index")
        if index is None:
            index = acts.parse_act_index(segment_id)
        if index is None:
            non_canonical.append({"segment_id": segment_id, "reason": "no_act_index"})
            continue
        canonical = acts.act_segment_id(args.video_id, int(index))
        if canonical != segment_id:
            non_canonical.append({"segment_id": segment_id, "canonical": canonical})
        for scene_id in attributes.get("scene_ids") or []:
            mapping[str(scene_id)] = canonical

    known_scenes = {str(s["scene_id"]) for s in scenes}
    missing_scenes = sorted(set(mapping) - known_scenes)
    mapping = {sid: act_id for sid, act_id in mapping.items() if sid in known_scenes}

    if not args.dry_run:
        store.set_scene_act_ids(str(args.video_id), mapping)
    scenes_after = store.list_scenes(args.video_id)
    act_ids = {str(r["segment_id"]) for r in act_rows}
    orphans = sorted({str(s.get("act_id") or "") for s in scenes_after
                      if str(s.get("act_id") or "").strip()
                      and str(s.get("act_id")) not in act_ids})
    without_act = sum(1 for s in scenes_after if not str(s.get("act_id") or "").strip())

    report = {
        "db": str(args.db),
        "video_id": args.video_id,
        "dry_run": bool(args.dry_run),
        "acts": len(act_rows),
        "scenes": len(scenes),
        "scenes_mapped": len(mapping),
        "scenes_without_act": without_act,
        "orphan_act_ids": len(orphans),
        "orphan_act_ids_sample": orphans[:5],
        "non_canonical_segments": len(non_canonical),
        "non_canonical_sample": non_canonical[:3],
        "scenes_unknown_to_acts": len(missing_scenes),
        "scenes_unknown_sample": missing_scenes[:5],
        "act_id_sample": sorted(set(mapping.values()))[:3],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if (orphans or non_canonical) else 0


if __name__ == "__main__":
    raise SystemExit(main())
