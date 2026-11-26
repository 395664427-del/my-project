#!/usr/bin/env python3
"""同片角色合并 + 跨片候选（040 T030 / T033）——**只做候选，不做认定**。

做什么
------
- 同片：外观余弦 ≥ `FILM.merge_similarity` **且** 描述相容 ≥ `FILM.desc_compat_min`
  → 写 `merged=true`（保留较早者的 id，被并方不删除，两侧对称记录）；
- 跨片：**只写候选**（`cross_video=true`、`merged=false`），永不改 `character_id`；
- 阈值只从 `scenario/packs/film_index.py` 的 `FILM` 读（宪法 VII），本脚本不写死数字。

不做什么
--------
不产出人名/演员名，不做身份认定；`naming_source` 不变（仍是 `descriptive`）。

必须先看的实测（2026-11-10）
----------------------------
**16 维截断已修**（`character_rows` 现落全维 768），但重跑后发现**阈值仍无区分力**：
片内中位相似度 0.919（小城之春 8 簇）/ 0.897（青春之歌 20 簇）、跨片 0.887，
阈值 0.86 落在中位数之下。原因是 embeddinggemma-2 的图像塔把人物裁片映射进一个很窄的锥，
不是维度问题。因此真实数据上仍触发 `similarity_not_discriminative` 守卫：
**默认不产出合并/候选**，只落诊断（`possible_same_person` 清空、coverage 记原因）。
`--allow-degenerate` 可显式放行，但放行结果**不能当证据**（读 `similarity_basis` 与
`centroid_dim`）。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/merge_film_characters.py \
      --db-a var/film_xcw.db --video-a v_xcw \
      --db-b var/film_qczg.db --video-b v_qczg \
      --tenant t1 --user u1 [--dry-run] [--allow-degenerate]
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from panoptes.film.merge import merge_across_films, merge_entries, similarity_summary
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database
from panoptes.scenario.packs.film_index import FILM


def _counts(entries_by_character: dict[str, list[dict]]) -> dict[str, int]:
    total = merged = cross = 0
    for items in entries_by_character.values():
        total += len(items)
        merged += sum(1 for e in items if e.get("merged"))
        cross += sum(1 for e in items if e.get("cross_video"))
    return {"possible_same_person_count": total, "merged_within_film_count": merged,
            "cross_video_candidate_count": cross}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="角色簇合并（同片）与候选（跨片）")
    parser.add_argument("--db-a", required=True)
    parser.add_argument("--video-a", required=True)
    parser.add_argument("--db-b", required=True)
    parser.add_argument("--video-b", required=True)
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--dry-run", action="store_true", help="只计算与打印，不写库")
    parser.add_argument("--allow-degenerate", action="store_true",
                        help="显式放行「没有区分力」的相似度（结果不能当证据）")
    args = parser.parse_args(argv)

    # migrate=False：这是已有索引的补写脚本，不该顺手改 schema
    db_a = Database(args.db_a, migrate=False)
    db_b = Database(args.db_b, migrate=False)
    store_a = FilmStore(db_a, tenant_id=args.tenant, user_id=args.user)
    store_b = FilmStore(db_b, tenant_id=args.tenant, user_id=args.user)
    chars_a = store_a.list_characters(args.video_a)
    chars_b = store_b.list_characters(args.video_b)
    if not chars_a or not chars_b:
        print(f"角色簇为空：a={len(chars_a)} b={len(chars_b)}（先跑角色阶段）",
              file=sys.stderr)
        return 2

    similarity_min = float(FILM.merge_similarity)
    desc_compat_min = float(FILM.desc_compat_min)
    summary = similarity_summary(chars_a, chars_b, similarity_min=similarity_min,
                                 desc_compat_min=desc_compat_min)
    merged, candidates, skipped = merge_across_films(
        store_a, args.video_a, store_b, args.video_b,
        similarity_min=similarity_min, desc_compat_min=desc_compat_min,
        allow_degenerate=bool(args.allow_degenerate))
    by_a, by_b = merge_entries(
        merged_pairs=merged, candidates=candidates,
        chars_a=chars_a, video_a=args.video_a, chars_b=chars_b, video_b=args.video_b)
    counts_a = _counts(by_a)
    counts_b = _counts(by_b)

    report = {
        "tenant": args.tenant,
        "user": args.user,
        "dry_run": bool(args.dry_run),
        "allow_degenerate": bool(args.allow_degenerate),
        "thresholds": {"similarity_min": similarity_min,
                       "desc_compat_min": desc_compat_min,
                       "source": "scenario/packs/film_index.py::FILM"},
        "clusters": {"a": len(chars_a), "b": len(chars_b)},
        "similarity": summary,
        "merged_pairs": len(merged),
        "candidates": len(candidates),
        "skipped_by_reason": _skip_distribution(skipped),
        "counts": {"a": counts_a, "b": counts_b},
        "degenerate": summary["degenerate"] and not args.allow_degenerate,
    }

    if args.dry_run:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    for character_id, items in by_a.items():
        store_a.set_possible_same_person(character_id, items)
    for character_id, items in by_b.items():
        store_b.set_possible_same_person(character_id, items)

    now = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    extra_common = {
        "possible_same_person_basis": summary["basis"],
        "possible_same_person_degenerate": summary["degenerate"],
        "possible_same_person_updated_at": now,
        "possible_same_person_thresholds": {
            "similarity_min": similarity_min, "desc_compat_min": desc_compat_min},
        "possible_same_person_skipped": _skip_distribution(skipped),
    }
    coverage_a = store_a.refresh_coverage(args.video_a, extra={**extra_common, **counts_a})
    coverage_b = store_b.refresh_coverage(args.video_b, extra={**extra_common, **counts_b})
    report["coverage"] = {
        "a": {key: coverage_a.get(key) for key in counts_a},
        "b": {key: coverage_b.get(key) for key in counts_b},
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _skip_distribution(skipped: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for item in skipped:
        key = f"{item.get('reason')}" + (f"@{item.get('scope')}" if item.get("scope") else "")
        out[key] = out.get(key, 0) + int(item.get("count") or 0)
    return dict(sorted(out.items()))


if __name__ == "__main__":
    raise SystemExit(main())
