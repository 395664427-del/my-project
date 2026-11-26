#!/usr/bin/env python3
"""把电影索引产物导出成工作台可消费的 JSON（040 → 原型的数据契约）。

为什么要有这一层
----------------
原型要"接真实产物"，但它不该直连 SQLite，也不该由前端拼 SQL。所以定一份小契约：
一个 JSON，包含覆盖、成本、幕、场景、角色五个块。原型只认这份文件，
缺字段就退回 DEMO FIXTURE 并**显式标注**——不猜、不补。

用法
----
    python scripts/film_workbench_payload.py --db var/film_qczg.db --video v_qczg \
        --tenant t1 --user u1 --out docs/upgrade-v2/prototypes/data/film-qczg.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from panoptes.film.store import FilmStore  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402

SCHEMA = "film-workbench@1"


def build_payload(store: FilmStore, video_id: str) -> dict:
    index = store.get_index(video_id) or {}
    coverage = index.get("coverage_json") or {}
    cost = index.get("cost_json") or {}
    scenes = store.list_scenes(video_id)
    characters = store.list_characters(video_id)
    appearances = store.list_appearances(video_id)
    relations = store.list_relations(video_id)

    present: dict[str, list[str]] = {}
    for item in appearances:
        if item.get("character_id"):
            present.setdefault(item["scene_id"], []).append(item["character_id"])

    acts = store.db.query(
        "SELECT segment_id, t_start, t_end, attributes_json FROM temporal_segments"
        " WHERE tenant_id = ? AND user_id = ? AND video_id = ? AND level = 'act'"
        " ORDER BY t_start", (store.tenant_id, store.user_id, video_id))

    return {
        "schema": SCHEMA,
        "video_id": video_id,
        "fingerprint": index.get("fingerprint", ""),
        "status": index.get("status", ""),
        "coverage": coverage,
        "cost": cost,
        "acts": [{
            "act_id": row["segment_id"],
            "t_start": round(float(row["t_start"]), 3),
            "t_end": round(float(row["t_end"]), 3),
            "scene_ids": (json.loads(row["attributes_json"] or "{}")).get("scene_ids") or [],
        } for row in acts],
        "scenes": [{
            "scene_id": s["scene_id"],
            "t_start": round(float(s["t_start"]), 3),
            "t_end": round(float(s["t_end"]), 3),
            "act_id": s.get("act_id") or "",
            "place_zh": s.get("place_text_zh") or "",
            "place_en": s.get("place_text_en") or "",
            "place_inferred": bool(int(s.get("place_inferred") or 0)),
            "action_zh": s.get("action_zh") or "",
            "action_en": s.get("action_en") or "",
            "card_status": s.get("card_status") or "unreviewed",
            "characters": sorted(set(present.get(s["scene_id"], []))),
        } for s in scenes],
        "characters": [{
            "character_id": c["character_id"],
            "label_zh": c["label_zh"],
            "label_en": c["label_en"],
            "naming_source": c["naming_source"],
            "first_seen_t": c.get("first_seen_t"),
            "scene_count": c.get("scene_count") or 0,
        } for c in characters],
        "relations": [{
            "source_id": r["source_id"],
            "target_id": r["target_id"],
            "rel_type": r["rel_type"],
            "weight": r["weight"],
        } for r in relations],
        "honesty": {
            "no_audio": True,
            "ground_truth": "none",
            "accuracy_claim": False,
            "note_zh": "无对白转写、无字幕轨；无人工标注 GT，本文件不含任何准确率结论。",
            "note_en": ("Visual-only (no dialogue/subtitles) and no human GT; "
                        "this file carries no accuracy claim."),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="导出电影索引的工作台 JSON")
    ap.add_argument("--db", required=True)
    ap.add_argument("--video", required=True)
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    store = FilmStore(Database(args.db), tenant_id=args.tenant, user_id=args.user)
    payload = build_payload(store, args.video)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"written: {out} ({out.stat().st_size} bytes) "
          f"scenes={len(payload['scenes'])} characters={len(payload['characters'])} "
          f"acts={len(payload['acts'])} relations={len(payload['relations'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
