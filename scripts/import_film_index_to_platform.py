#!/usr/bin/env python3
"""把一部片的 040 电影索引从 film 库复制进平台库（用于平台 API 端到端验证）。

用途
----
`var/film_*.db` 是独立索引库（FilmStore 直连），平台 API 需要 `videos` 行才能鉴权访问。
本脚本把 `film_indexes / film_scenes / film_characters / film_appearances /
entity_relations / temporal_segments(scene+act)` 按 `tenant_id/user_id/video_id`
复制到平台库，并补一行 `videos`（元数据取真实片源，`rel_path` 默认真实原片绝对路径）。

纪律
----
- **先 --dry-run 打印行数**，确认后再写；
- 幂等：目标端按 (tenant,user,video[,segment level]) 先删后插，重复运行不重复插入；
- 只碰指定的 tenant/user/video，不动其它行；不打印任何密钥；
- **写真实库前请自行备份**（脚本不代替备份）。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/import_film_index_to_platform.py \
      --source-db var/film_xcw.db --source-tenant t1 --source-user u1 \
      --platform-db var/platform.db --video-id v_xcw \
      --tenant t_xxx --user u_yyy --name "小城之春 1948（索引导入）" \
      --media-path "/Users/jameswang/Desktop/公版电影/小城之春.1948.彩色修复.国产公版.mp4" \
      --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from panoptes.platform.db import Database, now_iso

TABLES = ("film_indexes", "film_scenes", "film_characters",
          "film_appearances", "entity_relations")
#: 问答成本字段：导入时**绝不能**被源库覆盖成 0（那是真花掉的钱）。
ASK_COST_KEYS = ("ask_calls", "ask_input_tokens", "ask_output_tokens")


def merge_ask_cost(source_cost: dict, target_cost: dict, *, preserve: bool = True
                   ) -> tuple[dict, dict]:
    """合并 `film_indexes.cost_json` 里的问答成本。

    为什么选择"合并"而不是加 `ask_json` 列（V27）：
    1. `cost_json` 本来就是成本的家（`token/cpu_s/note` 都在里面），拆列会让
       "一次调用的钱"分布在两处；2. 加列要动 V24 表结构 + 迁移台账 + 所有读写点，
       收益只是一个字段的位置；3. 这里只做**加法合并**，语义可验证、可回滚。
    合并规则（题面）：
    - 源库同名字段为 0/缺失 → 以目标库为准（保留）；
    - 两边都 >0 → 相加，并在 `ask_merged_from` 里记录 source/target/sum；
    - `ask_models` 按模型名计数相加。
    """
    merged = dict(source_cost or {})
    preserved: dict[str, int] = {}
    if not preserve:
        return merged, preserved
    target = dict(target_cost or {})
    merged_from: dict[str, dict] = {}
    for key in ASK_COST_KEYS:
        source_value = int(merged.get(key) or 0)
        target_value = int(target.get(key) or 0)
        if target_value <= 0:
            continue
        if source_value <= 0:
            merged[key] = target_value
            preserved[key] = target_value
            merged_from[key] = {"target": target_value}
        else:
            total = source_value + target_value
            merged[key] = total
            preserved[key] = total
            merged_from[key] = {"source": source_value, "target": target_value,
                                "sum": total}
    models: dict[str, int] = {}
    for model, count in (target.get("ask_models") or {}).items():
        models[str(model)] = models.get(str(model), 0) + int(count or 0)
    for model, count in (merged.get("ask_models") or {}).items():
        models[str(model)] = models.get(str(model), 0) + int(count or 0)
    if models:
        merged["ask_models"] = models
    if merged_from:
        merged["ask_merged_from"] = merged_from
    return merged, preserved


def _media_meta(path: str) -> dict:
    if not path:
        return {}
    try:
        from panoptes.film.probe import probe_film  # noqa: PLC0415
        profile = probe_film(path)
        return {"duration_s": profile.duration_s, "fps": profile.fps,
                "width": profile.width, "height": profile.height,
                "nb_frames": profile.nb_frames}
    except Exception as exc:  # noqa: BLE001 - 元数据可选，失败不阻断导入
        return {"probe_error": f"{type(exc).__name__}: {str(exc)[:120]}"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="电影索引 → 平台库（幂等）")
    ap.add_argument("--source-db", required=True)
    ap.add_argument("--source-tenant", default="t1")
    ap.add_argument("--source-user", default="u1")
    ap.add_argument("--platform-db", required=True)
    ap.add_argument("--video-id", required=True)
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--name", default="")
    ap.add_argument("--media-path", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--preserve-ask-cost", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="导入时保留/合并目标库已有的 ask 成本（默认开；关掉会丢账）")
    args = ap.parse_args(argv)

    source = Database(args.source_db, migrate=False)
    target = Database(args.platform_db)
    media_path = str(Path(args.media_path).expanduser()) if args.media_path else ""
    size_bytes = os.path.getsize(media_path) if media_path and Path(media_path).is_file() else 0
    meta = _media_meta(media_path) if media_path else {}

    report: dict = {"source_db": args.source_db, "platform_db": args.platform_db,
                    "video_id": args.video_id, "tenant": args.tenant,
                    "user": args.user, "dry_run": bool(args.dry_run), "tables": {}}

    def source_rows(table: str, *, level_filter: str = "") -> list[dict]:
        sql = (f"SELECT * FROM {table} WHERE tenant_id = ? AND user_id = ?"
               f" AND video_id = ?")
        params: list = [args.source_tenant, args.source_user, args.video_id]
        if level_filter:
            sql += " AND level = ?"
            params.append(level_filter)
        return [dict(row) for row in source.query(sql, tuple(params))]

    copied: dict[str, list[dict]] = {}
    for table in TABLES:
        copied[table] = source_rows(table)
    copied["temporal_segments"] = source_rows("temporal_segments", level_filter="scene")
    copied["temporal_segments"] += source_rows("temporal_segments", level_filter="act")

    for table, rows in copied.items():
        report["tables"][table] = {"rows": len(rows)}

    existing_row = target.one("SELECT * FROM videos WHERE id = ?", (args.video_id,))
    existing = dict(existing_row) if existing_row else {}
    if existing and (existing["tenant_id"] != args.tenant
                     or existing["user_id"] != args.user):
        print(f"[abort] videos 里已有同 id 但属主不同：{existing['tenant_id']}/"
              f"{existing['user_id']}", file=sys.stderr)
        return 2
    existing_index = target.one(
        "SELECT cost_json FROM film_indexes WHERE tenant_id = ? AND user_id = ?"
        " AND video_id = ?", (args.tenant, args.user, args.video_id))
    source_index_cost: dict = {}
    if copied["film_indexes"]:
        try:
            source_index_cost = json.loads(
                copied["film_indexes"][0].get("cost_json") or "{}")
        except (TypeError, ValueError):
            source_index_cost = {}
    target_index_cost: dict = {}
    if existing_index:
        try:
            target_index_cost = json.loads(existing_index["cost_json"] or "{}")
        except (TypeError, ValueError):
            target_index_cost = {}
    merged_cost, preserved = merge_ask_cost(
        source_index_cost, target_index_cost, preserve=args.preserve_ask_cost)
    report["ask_cost"] = {
        "preserve": bool(args.preserve_ask_cost),
        "action": f"保留 {preserved.get('ask_calls', 0)} 次 ask / "
                  f"{preserved.get('ask_input_tokens', 0)} in / "
                  f"{preserved.get('ask_output_tokens', 0)} out",
        "preserved": preserved,
    }
    if copied["film_indexes"]:
        copied["film_indexes"][0]["cost_json"] = json.dumps(
            merged_cost, ensure_ascii=False, sort_keys=True)

    report["videos"] = {"action": "update" if existing else "insert",
                        "rel_path": media_path or f"film/{args.video_id}",
                        "size_bytes": size_bytes, **meta}

    if args.dry_run:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    created_at = (existing or {}).get("created_at") or now_iso()
    table_columns = {
        table: [row["name"] for row in target.query(f"PRAGMA table_info({table})")]
        for table in TABLES
    }
    segment_columns = [row["name"] for row in target.query(
        "PRAGMA table_info(temporal_segments)")]
    written: dict[str, int] = {}
    with target.tx() as cur:
        cur.execute(
            "INSERT INTO videos (id, tenant_id, user_id, name, rel_path, size_bytes,"
            " duration_s, fps, width, height, n_frames, notes_json, created_at,"
            " storage_key, sha256, camera_id, site_id, capture_time, timezone,"
            " media_kind, media_meta_json)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET tenant_id=excluded.tenant_id,"
            " user_id=excluded.user_id, name=excluded.name, rel_path=excluded.rel_path,"
            " size_bytes=excluded.size_bytes, duration_s=excluded.duration_s,"
            " fps=excluded.fps, width=excluded.width, height=excluded.height,"
            " n_frames=excluded.n_frames, media_meta_json=excluded.media_meta_json",
            (args.video_id, args.tenant, args.user, args.name or f"film {args.video_id}",
             media_path or f"film/{args.video_id}", size_bytes,
             float(meta.get("duration_s") or 0.0), float(meta.get("fps") or 0.0),
             int(meta.get("width") or 0), int(meta.get("height") or 0),
             int(meta.get("nb_frames") or 0), "[]", created_at, "", "",
             "", "", "", "", "video",
             json.dumps({"imported_from_film_db": True,
                         "note": "索引导入；rel_path 指向原片"},
                        ensure_ascii=False)))
        for table in TABLES:
            rows = copied[table]
            cur.execute(
                f"DELETE FROM {table} WHERE tenant_id = ? AND user_id = ? AND video_id = ?",
                (args.tenant, args.user, args.video_id))
            columns = table_columns[table]
            for row in rows:
                row["tenant_id"] = args.tenant
                row["user_id"] = args.user
                use = [column for column in columns if column in row]
                cur.execute(
                    f"INSERT INTO {table} ({', '.join(use)})"
                    f" VALUES ({', '.join('?' for _ in use)})",
                    tuple(row[column] for column in use))
            written[table] = len(rows)

        cur.execute(
            "DELETE FROM temporal_segments WHERE tenant_id = ? AND user_id = ?"
            " AND video_id = ? AND level IN ('scene', 'act')",
            (args.tenant, args.user, args.video_id))
        for row in copied["temporal_segments"]:
            row["tenant_id"] = args.tenant
            row["user_id"] = args.user
            use = [column for column in segment_columns if column in row]
            cur.execute(
                f"INSERT INTO temporal_segments ({', '.join(use)})"
                f" VALUES ({', '.join('?' for _ in use)})",
                tuple(row[column] for column in use))
        written["temporal_segments"] = len(copied["temporal_segments"])

    report["written"] = written
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
