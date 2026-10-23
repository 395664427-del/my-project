#!/usr/bin/env python3
"""构建检索空间视图的投影快照（spec 010）。

投影只服务展示：坐标由离线的 PCA→t-SNE 生成并落库，API 只读不重算。
每个属主（tenant_id + user_id）一份快照，按当前 active 编码器代际与索引代际绑定。

用法：
    .venv/bin/python scripts/build_space_projection.py --all
    .venv/bin/python scripts/build_space_projection.py --tenant t_xxx --user u_xxx
    .venv/bin/python scripts/build_space_projection.py --all --profile omni_v1
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from panoptes.platform import migrations  # noqa: E402
from panoptes.platform.config import get_settings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.retrieval import space as space_mod  # noqa: E402
from panoptes.retrieval.embeddings import get_embedder  # noqa: E402
from panoptes.retrieval.errors import RetrievalError  # noqa: E402


def owners(db: Database) -> list[tuple[str, str, int]]:
    rows = db.query(
        "SELECT tenant_id, user_id, COUNT(*) AS n FROM index_records"
        " WHERE status = 'active' GROUP BY tenant_id, user_id ORDER BY n DESC"
    )
    return [(str(r["tenant_id"]), str(r["user_id"]), int(r["n"])) for r in rows]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "var" / "platform.db"))
    ap.add_argument("--tenant", default="")
    ap.add_argument("--user", default="")
    ap.add_argument("--all", action="store_true", help="为所有属主各建一份")
    ap.add_argument("--profile", default="", help="跳过加载模型，直接用给定 profile（如 omni_v1）")
    ap.add_argument("--max-points", type=int, default=space_mod.DEFAULT_MAX_POINTS)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    settings = get_settings()
    db = Database(args.db)
    info = migrations.apply(db)
    if info.get("applied"):
        print(f"migrations applied: {info['applied']}", flush=True)

    if args.profile:
        profile_id = args.profile
    else:
        try:
            profile_id = get_embedder(settings).profile_id
        except RetrievalError as exc:
            print(f"编码器不可用（{exc.code}）；用 --profile 指定代际后重试", flush=True)
            return 2

    targets = owners(db)
    if not args.all:
        if not (args.tenant and args.user):
            ap.error("给 --all，或同时给 --tenant 与 --user")
        targets = [t for t in targets if t[0] == args.tenant and t[1] == args.user]

    if not targets:
        print("没有可投影的属主", flush=True)
        return 1

    failed = 0
    for tenant_id, user_id, count in targets:
        try:
            snapshot = space_mod.build(
                db, tenant_id=tenant_id, user_id=user_id, profile_id=profile_id,
                max_points=args.max_points, seed=args.seed,
            )
        except RetrievalError as exc:
            failed += 1
            print(f"  {tenant_id}/{user_id} 跳过：{exc.code} {exc.detail}", flush=True)
            continue
        line = (
            f"  {tenant_id}/{user_id}  记录 {count}  投影 {snapshot['point_count']}"
            f"  簇 {len(snapshot['clusters'])}  algo {snapshot['algo']}"
            f"  抽样 {'是' if snapshot['sampled'] else '否'}"
        )
        if args.dry_run:
            print(line + "  (dry-run)", flush=True)
            continue
        projection_id = space_mod.save(db, snapshot, tenant_id=tenant_id, user_id=user_id)
        print(line + f"  -> {projection_id}", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
