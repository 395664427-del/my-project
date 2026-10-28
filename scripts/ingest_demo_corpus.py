#!/usr/bin/env python3
"""把 var/demo_corpus/bulk 下的演示视频批量入库并建立视觉索引（本地演示）。"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BULK = ROOT / "var" / "demo_corpus" / "bulk"
HEADERS = {"X-Panoptes-Client": "web", "Accept-Language": "zh-CN"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:18898")
    ap.add_argument("--user", default=os.environ.get("PANOPTES_ADMIN_USER", "jamespang"))
    ap.add_argument("--password", default=os.environ.get("PANOPTES_ADMIN_PASSWORD"))
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--reindex", action="store_true", help="已上传的也重建索引")
    ap.add_argument("--timeout", type=int, default=180)
    args = ap.parse_args()
    if not args.password:
        ap.error("需要 --password 或 PANOPTES_ADMIN_PASSWORD")

    files = sorted(BULK.glob("demo_*.mp4"))
    if not files:
        log("no demo_*.mp4 files")
        return 1
    if args.limit:
        files = files[: args.limit]

    s = requests.Session()
    s.headers.update(HEADERS)
    r = s.post(f"{args.base}/api/auth/login", json={"username": args.user, "password": args.password}, timeout=20)
    if r.status_code != 200:
        log(f"login failed: HTTP {r.status_code}")
        return 1
    log(f"logged in as {args.user}")

    r = s.get(f"{args.base}/api/videos", timeout=30)
    r.raise_for_status()
    existing = {v.get("name"): v for v in (r.json().get("videos") or [])}
    todo = [f for f in files if f.name not in existing]
    log(f"{len(files)} local clips, {len(todo)} new to upload")

    ok = failed = 0
    for i, path in enumerate(todo, 1):
        log(f"[{i}/{len(todo)}] upload {path.name} ({path.stat().st_size // 1024} KB)")
        try:
            with open(path, "rb") as fh:
                r = s.post(
                    f"{args.base}/api/videos",
                    files={"file": (path.name, fh, "video/mp4")},
                    timeout=300,
                )
        except requests.RequestException as exc:
            log(f"  upload error: {exc}")
            failed += 1
            continue
        if r.status_code not in (200, 201):
            log(f"  upload rejected: HTTP {r.status_code} {r.text[:200]}")
            failed += 1
            continue
        video = (r.json() or {}).get("video") or {}
        vid = video.get("id")
        if not vid:
            log("  no video id in response")
            failed += 1
            continue

        r = s.post(f"{args.base}/api/videos/{vid}/index", timeout=30)
        if r.status_code not in (200, 202):
            log(f"  index enqueue rejected: HTTP {r.status_code} {r.text[:160]}")
            failed += 1
            continue

        deadline = time.time() + args.timeout
        status = "pending"
        while time.time() < deadline:
            time.sleep(1.5)
            try:
                st = s.get(f"{args.base}/api/videos/{vid}/index", timeout=20).json()
            except (requests.RequestException, ValueError):
                continue
            status = str(st.get("status") or "")
            if st.get("complete"):
                frames = int((st.get("indexed") or {}).get("frames") or 0)
                log(f"  indexed {frames} frames (embedder={st.get('embedder')})")
                ok += 1
                break
            if status == "failed":
                log(f"  index failed: {st.get('last_error')}")
                failed += 1
                break
        else:
            log(f"  index timeout after {args.timeout}s (status={status})")
            failed += 1

    log(f"done: {ok} indexed, {failed} failed, {len(todo)} attempted")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
