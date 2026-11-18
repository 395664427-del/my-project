#!/usr/bin/env python3
"""按新的"目标镜头密度"口径重算镜头切分（只测不写库）。

用途：验证 2026-11-10 的过切修复（`FILM.shot_target_s_per_shot=6.0`）在三部片上的
表现，并给出对照表。**不写库**：改镜头会连带场景/角色/关系/卡片全部失效，
那几片不重跑（太贵），只对重跑的那部走 `scripts/run_film_build.py`。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/recalibrate_film_shots.py \
      --film xcw="/Users/jameswang/Desktop/公版电影/小城之春.1948.彩色修复.国产公版.mp4" \
      --film qczg="/Users/jameswang/Desktop/公版电影/青春之歌.1959.国产彩色公版.mp4" \
      --film lsj="/Users/jameswang/Desktop/公版电影/刘三姐.1960.国产彩色公版.mp4" \
      --db xcw=var/film_xcw.db --db qczg=var/film_qczg.db --db lsj=var/film_lsj.db \
      --tenant t1 --user u1 --out /tmp/shot_recalibration.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from panoptes.film.probe import probe_film
from panoptes.film.shot_split import (
    SplitParams,
    detect_shots_adaptive,
    min_gap_stats,
)
from panoptes.platform.db import Database
from panoptes.scenario.packs.film_index import FILM


def _before(db_path: str | None, video_id: str, tenant: str, user: str) -> dict:
    if not db_path:
        return {}
    try:
        db = Database(db_path, migrate=False)
        rows = db.query(
            "SELECT count(*) AS total FROM film_shots"
            " WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
            (tenant, user, video_id))
        index = db.one(
            "SELECT coverage_json FROM film_indexes"
            " WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
            (tenant, user, video_id))
        coverage = json.loads(index["coverage_json"]) if index else {}
        return {"shots_before": int(rows[0]["total"]) if rows else 0,
                "scenes_before": coverage.get("scenes_total"),
                "characters_before": coverage.get("characters_total"),
                "acts_before": coverage.get("acts_total")}
    except Exception as exc:  # noqa: BLE001 - 对照读不到不影响重算
        return {"before_error": f"{type(exc).__name__}: {exc}"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="目标镜头密度校准：三部片对照（只测不写库）")
    parser.add_argument("--film", action="append", required=True, metavar="ID=PATH")
    parser.add_argument("--db", action="append", default=[], metavar="ID=DBPATH")
    parser.add_argument("--video", action="append", default=[], metavar="ID=VIDEO_ID",
                        help="库里对应 video_id（默认与 --film 的 id 相同）")
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    dbs = dict(item.split("=", 1) for item in args.db)
    videos = dict(item.split("=", 1) for item in args.video)
    params = SplitParams.from_film_spec(FILM)
    rows = []
    for spec in args.film:
        film_id, path = spec.split("=", 1)
        started = time.perf_counter()
        profile = probe_film(path)
        shots, diagnostics = detect_shots_adaptive(path, profile, params=params)
        stats = min_gap_stats(shots, params.min_gap_s)
        before = _before(dbs.get(film_id), videos.get(film_id, film_id),
                         args.tenant, args.user)
        rows.append({
            "id": film_id,
            "path": path,
            "duration_s": round(profile.duration_s, 1),
            **before,
            "shots_after": stats["shots_total"],
            "mean_shot_s": stats["mean_shot_s"],
            "shots_at_min_gap": stats["shots_at_min_gap"],
            "shots_at_min_gap_ratio": stats["shots_at_min_gap_ratio"],
            "threshold": round(diagnostics.threshold, 5),
            "threshold_source": diagnostics.threshold_source,
            "target_s_per_shot": diagnostics.target_s_per_shot,
            "target_shots": diagnostics.target_shots,
            "median_threshold": round(diagnostics.median_threshold, 5),
            "rate_threshold": round(diagnostics.rate_threshold, 5),
            "peaks_considered": diagnostics.peaks_considered,
            "cuts_hard": diagnostics.cuts_hard,
            "cuts_gradual": diagnostics.cuts_gradual,
            "longest_shot_s": round(diagnostics.longest_shot_s, 1),
            "elapsed_s": round(time.perf_counter() - started, 1),
        })
        row = rows[-1]
        print(f"[{film_id}] {row['duration_s']}s 镜头 {row.get('shots_before', '?')} → "
              f"{row['shots_after']}（均长 {row['mean_shot_s']}s，"
              f"下限占比 {row['shots_at_min_gap_ratio']:.1%}，"
              f"source={row['threshold_source']}，阈值 {row['threshold']}）")

    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(rows, handle, ensure_ascii=False, indent=2)
        print(f"written: {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
