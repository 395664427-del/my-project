#!/usr/bin/env python3
"""把本地视频文件直接登记为库视频并建索引（离线补语料，不走 HTTP）。

用途：批量补演示语料时不必经过上传接口与管理员口令。写库路径与
`POST /api/videos` 完全一致（对象存储 + videos 行 + storage_objects + 本地副本），
随后调用与 outbox 相同的索引函数，因此索引记录与向量和在线入库同构。

用法：
    PANOPTES_RETRIEVAL_EMBEDDER=embeddinggemma2 \
    PANOPTES_RETRIEVAL_MODEL_DIR=var/models/embeddinggemma-2 \
    .venv/bin/python scripts/import_local_videos.py --glob 'var/demo_corpus/bulk/demo_astronaut_*.mp4' \
        --tenant t_xxx --user u_xxx --label 'astronaut=宇航员 · astronaut'
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from panoptes.media.probe import probe  # noqa: E402
from panoptes.platform import repo, security  # noqa: E402
from panoptes.platform.storage import make_storage  # noqa: E402
from panoptes.platform.config import get_settings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.retrieval import service as retrieval_service  # noqa: E402
from panoptes.platform.storage import safe_name, video_key  # noqa: E402


def parse_labels(values: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in values:
        if "=" in item:
            slug, label = item.split("=", 1)
            out[slug.strip()] = label.strip()
    return out


def name_for(path: Path, labels: dict[str, str]) -> str:
    stem = path.stem
    for slug, label in labels.items():
        if slug and slug in stem:
            return label
    return stem.replace("demo_", "").replace("_", " ")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", required=True, action="append",
                    help="待登记的本地视频通配（相对仓库根）；可重复")
    ap.add_argument("--tenant", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--label", action="append", default=[], help="slug=中文 · English")
    ap.add_argument("--skip-index", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    settings = get_settings()
    db = Database(settings.db_path)
    labels = parse_labels(args.label)
    files = sorted({path for pattern in args.glob for path in ROOT.glob(pattern)})
    if args.limit:
        files = files[: args.limit]
    if not files:
        print("没有匹配的文件", flush=True)
        return 1

    storage = make_storage(settings)
    made = 0
    for path in files:
        path = path.resolve()
        name = name_for(path, labels)
        video_id = security.gen_id("v_")
        try:
            profile = probe(path, count_frames=True)
        except Exception as exc:  # noqa: BLE001
            print(f"  跳过 {path.name}: 探测失败 {exc}", flush=True)
            continue
        key = video_key(args.tenant, args.user, video_id, name)
        try:
            info = storage.put(key, path, content_type="video/mp4",
                               scope=(args.tenant, args.user))
        except Exception as exc:  # noqa: BLE001
            print(f"  跳过 {path.name}: 存储失败 {exc}", flush=True)
            continue
        rel = Path("uploads") / args.tenant / args.user / video_id / safe_name(name)
        dest = settings.var_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        video = repo.create_video(
            db, tenant_id=args.tenant, user_id=args.user, name=name,
            rel_path=str(rel), video_id=video_id, storage_key=key,
            sha256=str(info.get("sha256") or ""), size_bytes=path.stat().st_size,
            probe={"duration_s": profile.duration_s, "fps": profile.fps,
                   "width": profile.width, "height": profile.height,
                   "n_frames": profile.n_frames},
            notes=list(profile.notes or []),
        )
        repo.upsert_storage_object(
            db, tenant_id=args.tenant, user_id=args.user, kind="original_video",
            object_key=key, size_bytes=path.stat().st_size,
            sha256=str(info.get("sha256") or ""), content_type="video/mp4",
            video_id=video_id,
        )
        made += 1
        line = f"  {video_id}  {name}  {profile.duration_s:.1f}s"
        if args.skip_index:
            print(line + "  (未索引)", flush=True)
            continue
        result = retrieval_service.index_video_now(db, video, settings=settings)
        indexed = result.get("indexed") or {}
        frames = indexed.get("frames") if isinstance(indexed, dict) else indexed
        print(line + f"  索引 {frames or 0} 帧", flush=True)
    print(f"完成：登记 {made} 条", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
