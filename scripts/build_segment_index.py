#!/usr/bin/env python3
"""构建分层时间索引（012 US1/T048）。

用法：
    python scripts/build_segment_index.py --video-id vid_xxx [--rebuild] [--dry-run] [--json]
    python scripts/build_segment_index.py --all --rebuild

行为：
- 免费信号分段（2 fps 扫描、双阈值、最短 2 秒/最长 120 秒）→ `temporal_segments`；
- 段内自适应关键帧写入 `index_records.segment_id`；
- `--dry-run` 只计算并打印分段，不写库、不抽帧写盘；
- 失败时打印明确原因并以 1 退出；不把“没建索引”说成“没有事件”。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 012 分层时间索引")
    parser.add_argument("--video-id", action="append", default=None,
                        help="只处理指定视频（可重复）")
    parser.add_argument("--all", action="store_true", help="处理当前账号全部视频")
    parser.add_argument("--rebuild", action="store_true", help="删除旧版本分段后重建")
    parser.add_argument("--dry-run", action="store_true", help="只计算不写库")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    from panoptes.platform import repo
    from panoptes.platform.config import get_settings
    from panoptes.platform.db import Database
    from panoptes.retrieval import segment_service

    settings = get_settings()
    db = Database(settings.db_target)
    user = repo.get_user_by_username(db, settings.bootstrap_admin)
    if not user:
        print("本地平台还没有引导管理员；先启动一次 API 或运行平台初始化", file=sys.stderr)
        return 1
    tenant = repo.get_tenant(db, user["tenant_id"])
    if not tenant:
        print("引导管理员所属租户不存在", file=sys.stderr)
        return 1
    try:
        tenant_id, user_id = tenant["id"], user["id"]
        video_ids = [str(v) for v in (args.video_id or []) if str(v)]
        if args.all or not video_ids:
            video_ids = [str(row["id"]) for row in repo.list_videos(
                db, tenant_id, user_id=user_id) if row.get("id")]
        results = []
        for video_id in video_ids:
            video = repo.get_video(db, tenant_id, video_id, user_id)
            if not video:
                results.append({"video_id": video_id, "status": "not_found"})
                continue
            results.append(segment_service.build_index(
                db, settings, tenant_id=tenant_id, user_id=user_id, video=video,
                rebuild=bool(args.rebuild), dry_run=bool(args.dry_run)))
    finally:
        db.close()

    if args.json:
        print(json.dumps({"videos": results}, ensure_ascii=False, indent=2))
    else:
        for item in results:
            print(f"{item.get('video_id')} · status={item.get('status')} · "
                  f"segments={item.get('segments', 0)} · version={item.get('version', '')}")
            if item.get("error"):
                print(f"  ⚠️ {item['error']}", file=sys.stderr)
    return 0 if all(r.get("status") not in ("failed", "not_found") for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
