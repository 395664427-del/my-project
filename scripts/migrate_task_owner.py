#!/usr/bin/env python3
"""把一条（或一批）任务与视频的属主从 A 用户迁到 B 用户。

为什么需要这个脚本：任务其实由**五层**东西共同指向属主，少改一层就会出现
"报告能看、视频播不了"这种半坏状态。本次（2026-11-01）踩过一遍，逐层记录如下：

  1. `videos.rel_path / storage_key`            —— 上传目录里带 `u_<uid>`
  2. `var/uploads/.../u_<uid>/v_<vid>/`          —— 实际文件位置
  3. `var/objects/{videos,tasks}/.../u_<uid>/`   —— 对象存储副本（媒体下发走这里）
  4. `storage_objects.object_key`                —— 对象清单里的 key
  5. `tasks.artifacts_manifest_json`             —— 产物清单里的 key（**最容易漏**）
  6. 任务产物内部的绝对路径（`player_package.json` 的 `video.uri` 等）

用法::

    python scripts/migrate_task_owner.py --from-username demo_station --to-username jamespang --dry-run
    python scripts/migrate_task_owner.py --from-username demo_station --to-username jamespang --apply

幂等：重复执行不会重复搬移（目标已存在则跳过/合并）。**先在 --dry-run 看清单再 --apply。**
数据库建议先备份（脚本会在 --apply 时自动备份到 `var/backups/`）。
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import pathlib
import shutil
import sqlite3
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
VAR = REPO / "var"
DB = VAR / "platform.db"
OBJECTS = VAR / "objects"
UPLOADS = VAR / "uploads"

# 审计日志不重写：它记录"谁在何时做了什么"，改了就是伪造历史。
SKIP_TABLES = {"audit", "users"}


def connect() -> sqlite3.Connection:
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=OFF")
    return c


def user_row(c: sqlite3.Connection, username: str) -> sqlite3.Row:
    r = c.execute("select id, tenant_id, username from users where username=?", (username,)).fetchone()
    if not r:
        sys.exit(f"用户不存在：{username}")
    return r


def backup() -> pathlib.Path:
    bdir = VAR / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / f"platform-pre-migrate-{dt.datetime.now():%Y%m%d-%H%M%S}.db"
    src_c = sqlite3.connect(DB)
    dst_c = sqlite3.connect(dst)
    src_c.backup(dst_c)
    dst_c.close()
    src_c.close()
    return dst


def move_tree(src: pathlib.Path, dst: pathlib.Path) -> str:
    """移动目录；目标已存在则合并（逐文件补齐）后删源。返回动作描述。"""
    if not src.exists():
        return "skip(missing)"
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        n = 0
        for f in src.rglob("*"):
            if f.is_file():
                t = dst / f.relative_to(src)
                t.parent.mkdir(parents=True, exist_ok=True)
                if not t.exists():
                    shutil.copy2(f, t)
                    n += 1
        shutil.rmtree(src)
        return f"merged({n})"
    shutil.move(str(src), str(dst))
    return "moved"


def rewrite_artifacts(task_dir: pathlib.Path, old: str, new: str) -> int:
    """任务产物内部记录的绝对路径也要改，否则播放器指向已不存在的文件。"""
    n = 0
    for f in task_dir.rglob("*"):
        if not f.is_file() or f.suffix not in (".json", ".jsonl", ".out", ".html", ".md"):
            continue
        try:
            t = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if old not in t:
            continue
        f.write_text(t.replace(old, new), encoding="utf-8")
        n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="迁移任务/视频属主（幂等）")
    ap.add_argument("--from-username", required=True)
    ap.add_argument("--to-username", required=True)
    ap.add_argument("--task", action="append", default=[], help="只迁指定 task_id（可多次）")
    ap.add_argument("--video", action="append", default=[], help="只迁指定 video_id（可多次）")
    ap.add_argument("--dry-run", action="store_true", default=True)
    ap.add_argument("--apply", dest="dry_run", action="store_false")
    args = ap.parse_args()

    c = connect()
    src = user_row(c, args.from_username)
    dst = user_row(c, args.to_username)
    if src["tenant_id"] != dst["tenant_id"]:
        sys.exit("跨租户迁移不在本脚本范围（两个用户必须同租户）")
    old, new, tenant = src["id"], dst["id"], src["tenant_id"]
    tag = "APPLY" if not args.dry_run else "DRY-RUN"
    print(f"[{tag}] {args.from_username}({old}) -> {args.to_username}({new})  tenant={tenant}")

    if not args.dry_run:
        print("backup:", backup())

    # ---------- 1) 视频 ----------
    where = "user_id=?" + (f" and id in ({','.join('?' * len(args.video))})" if args.video else "")
    params = [old, *args.video]
    videos = list(c.execute(f"select id, rel_path, storage_key from videos where {where}", params))
    print(f"\n[视频] {len(videos)} 条")
    for v in videos:
        old_rel = v["rel_path"] or ""
        if f"/{old}/" not in old_rel:
            print(f"  {v['id']}: 路径不含旧用户，跳过")
            continue
        new_rel = old_rel.replace(f"/{old}/", f"/{new}/")
        act = "planned"
        if not args.dry_run:
            act = move_tree(VAR / old_rel, VAR / new_rel)
            c.execute(
                "update videos set user_id=?, rel_path=?, storage_key=? where id=?",
                (new, new_rel, str(v["storage_key"] or "").replace(f"/{old}/", f"/{new}/"), v["id"]),
            )
        print(f"  {v['id']}: uploads {act}")
        # 对象存储副本
        src_dir = OBJECTS / "videos" / tenant / old / v["id"]
        dst_dir = OBJECTS / "videos" / tenant / new / v["id"]
        act2 = "planned"
        if not args.dry_run:
            act2 = move_tree(src_dir, dst_dir)
        print(f"  {v['id']}: objects {act2}")

    # ---------- 2) storage_objects ----------
    objs = list(c.execute(
        "select id, object_key from storage_objects where user_id=? and deleted_at is null", (old,)))
    print(f"\n[对象清单] {len(objs)} 条")
    if not args.dry_run:
        for o in objs:
            c.execute("update storage_objects set user_id=?, object_key=? where id=?",
                      (new, str(o["object_key"]).replace(f"/{old}/", f"/{new}/"), o["id"]))

    # ---------- 3) 任务 ----------
    where_t = "user_id=?" + (f" and id in ({','.join('?' * len(args.task))})" if args.task else "")
    tasks = list(c.execute(f"select id, artifacts_manifest_json from tasks where {where_t}", [old, *args.task]))
    print(f"\n[任务] {len(tasks)} 条")
    for t in tasks:
        src_dir = OBJECTS / "tasks" / tenant / old / t["id"]
        dst_dir = OBJECTS / "tasks" / tenant / new / t["id"]
        act = "planned"
        if not args.dry_run:
            act = move_tree(src_dir, dst_dir)
            raw = t["artifacts_manifest_json"] or "{}"
            c.execute("update tasks set user_id=?, artifacts_manifest_json=? where id=?",
                      (new, raw.replace(f"/{old}/", f"/{new}/"), t["id"]))
            n = rewrite_artifacts(REPO / "var" / "tasks" / t["id"], old, new)
            print(f"  {t['id']}: objects {act}, 内嵌路径改写 {n} 个文件")
        else:
            print(f"  {t['id']}: objects {act}")

    # ---------- 4) 其余 user_id 列 ----------
    print("\n[其余表]")
    for (tname,) in c.execute("select name from sqlite_master where type='table'"):
        if tname in SKIP_TABLES or tname in ("videos", "storage_objects"):
            continue
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({tname})")]
        if "user_id" not in cols:
            continue
        cond, ps = "user_id=?", [old]
        if "task_id" in cols and args.task:
            cond += f" and (task_id is null or task_id not in ({','.join('?' * len(args.task))}))"
            ps += args.task
        if "video_id" in cols and args.video:
            cond += f" and (video_id is null or video_id not in ({','.join('?' * len(args.video))}))"
            ps += args.video
        n = c.execute(f"select count(*) from {tname} where {cond}", ps).fetchone()[0]
        if n:
            print(f"  {tname:24s} {n}")
            if not args.dry_run:
                c.execute(f"update {tname} set user_id=? where {cond}", [new, *ps])

    if not args.dry_run:
        c.commit()
        print("\nCOMMITTED")
    else:
        print("\nDRY-RUN：加 --apply 执行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
