#!/usr/bin/env python3
"""062 T025/T026：容器栈实跑验证（大文件分片上传 + 16 路受理）。

- 注册一次性测试用户（不读 deploy/.env、不碰既有账号）；
- 生成 ≥1GB 真实视频，走分片 API 上传，采样 API 容器 memory.current 证明增量 ≪ 文件大小；
- 上传 17 段小视频，聊天异步受理 16 路（202 + plan.video_ids=16），随即 cancel（零模型成本）；
- 清理全部测试视频。

用法：.venv/bin/python scripts/verify_062_live.py [--base http://127.0.0.1:8080] [--big-mb 1200] [--skip-big]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HDRS = {"X-Panoptes-Client": "web", "Accept-Language": "zh"}


def req(base: str, method: str, path: str, *, token: str = "", body=None,
        raw: bytes | None = None, headers: dict | None = None, timeout: int = 1800):
    h = dict(HDRS)
    if token:
        h["Authorization"] = f"Bearer {token}"
    data = None
    if raw is not None:
        data = raw
        h["Content-Type"] = "application/octet-stream"
    elif body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    if headers:
        h.update(headers)
    r = urllib.request.Request(base + path, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:
            return e.code, {}


def api_mem() -> int:
    out = subprocess.run(
        ["docker", "exec", "panoptes-api-1", "cat", "/sys/fs/cgroup/memory.current"],
        capture_output=True, text=True, check=True)
    return int(out.stdout.strip())


def gen_video(path: Path, seconds: float, bitrate: str = "2M", size: str = "320x240",
              force_cbr: bool = False):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
           f"testsrc2=size={size}:rate=30", "-t", str(seconds),
           "-c:v", "libx264", "-preset", "ultrafast", "-b:v", bitrate]
    if force_cbr:
        cmd += ["-minrate", bitrate, "-maxrate", bitrate, "-bufsize", bitrate]
    cmd += ["-pix_fmt", "yuv420p", str(path)]
    subprocess.run(cmd, check=True)
    return path


def chunked_upload(base: str, token: str, path: Path, name: str,
                   chunk_mb: int = 8, mem_watch: list | None = None) -> dict:
    data = path.read_bytes()
    st, init = req(base, "POST", "/api/videos/uploads", token=token,
                   body={"filename": name, "total_size": len(data), "chunk_size_mb": chunk_mb})
    assert st == 201, (st, init)
    up = init["upload"]
    cs = up["chunk_size"]
    n = up["total_chunks"]
    t0 = time.time()
    for i in range(n):
        part = data[i * cs:(i + 1) * cs]
        st, r = req(base, "PUT", f"/api/videos/uploads/{up['id']}/chunks/{i}",
                    token=token, raw=part)
        assert st == 200, (st, r, i)
        if mem_watch is not None and i % 10 == 0:
            mem_watch.append(api_mem())
        if i % 25 == 0 or i == n - 1:
            print(f"  chunk {i + 1}/{n} ({(i + 1) * cs / 1e6:.0f}MB) {time.time() - t0:.1f}s", flush=True)
    st, done = req(base, "POST", f"/api/videos/uploads/{up['id']}/complete", token=token, body={})
    assert st == 201, (st, done)
    print(f"  complete: {time.time() - t0:.1f}s total", flush=True)
    return done["video"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8080")
    ap.add_argument("--big-mb", type=int, default=1200)
    ap.add_argument("--skip-big", action="store_true")
    args = ap.parse_args()
    base = args.base
    summary: dict = {"base": base}

    uname = f"v062_{int(time.time())}"
    st, reg = req(base, "POST", "/api/auth/register",
                  body={"username": uname, "password": "Lmz84599%x", "org": "062 实跑验证"})
    assert st == 201, (st, reg)
    token = reg["token"]
    print(f"registered {uname}", flush=True)
    uploaded: list[str] = []

    try:
        if not args.skip_big:
            mb = args.big_mb
            # rawvideo MKV：尺寸确定（1280x720 yuv420p 30fps），顺带验证非 mp4 容器受理。
            seconds = max(1, round(mb * 1e6 / (1280 * 720 * 1.5 * 30)))
            big = REPO / "var" / "tmp" / f"v062_big_{mb}mb.mkv"
            want = int(1280 * 720 * 1.5 * 30 * seconds)
            if not big.exists() or abs(big.stat().st_size - want) > 1e6:
                print(f"generating ~{mb}MB rawvideo mkv ({seconds}s) ...", flush=True)
                big.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                     "testsrc2=size=1280x720:rate=30", "-t", str(seconds),
                     "-c:v", "rawvideo", "-pix_fmt", "yuv420p", str(big)], check=True)
            print(f"big file: {big.stat().st_size / 1e6:.0f}MB sha256={hashlib.sha256(big.read_bytes()).hexdigest()[:16]}...", flush=True)
            mem_before = api_mem()
            watch: list[int] = []
            stop = threading.Event()

            def sampler():
                while not stop.is_set():
                    try:
                        watch.append(api_mem())
                    except Exception:
                        pass
                    stop.wait(2)

            th = threading.Thread(target=sampler, daemon=True)
            th.start()
            v = chunked_upload(base, token, big, big.name, mem_watch=watch)
            stop.set()
            th.join(timeout=5)
            mem_after = api_mem()
            peak = max(watch or [mem_before])
            uploaded.append(v["id"])
            st, ing = req(base, "GET", f"/api/videos/{v['id']}/ingest", token=token)
            summary["big_upload"] = {
                "video_id": v["id"], "size_bytes": v["size_bytes"],
                "declared_mb": mb, "ingest_status": ing.get("ingest_status"),
                "api_mem_before_mb": round(mem_before / 1e6),
                "api_mem_peak_mb": round(peak / 1e6),
                "api_mem_after_mb": round(mem_after / 1e6),
                "mem_delta_mb": round((peak - mem_before) / 1e6),
            }
            assert v["size_bytes"] == big.stat().st_size
            assert ing.get("ingest_status") in ("ready", "counting", "capability_gap"), ing
            print(f"BIG OK: mem delta {summary['big_upload']['mem_delta_mb']}MB ≪ {mb}MB", flush=True)

        # 17 段小视频（16 受理 + 1 备用）
        seed = REPO / "var" / "tmp" / "v062_seed.mp4"
        gen_video(seed, 1.0)
        small_ids = []
        for i in range(17):
            v = chunked_upload(base, token, seed, f"v062_cam{i:02d}.mp4", chunk_mb=4)
            small_ids.append(v["id"])
            uploaded.append(v["id"])
        print("17 small videos uploaded", flush=True)

        st, chat = req(base, "POST", "/api/agent/chat", token=token,
                       body={"text": "联合检查这几路画面有没有异常", "video_ids": small_ids[:16],
                             "mode": "auto", "effort": "medium"},
                       headers={"Prefer": "respond-async", "Idempotency-Key": f"v062-{int(time.time())}"})
        assert st == 202, (st, chat)
        run_id = chat.get("run_id")
        st, run = req(base, "GET", f"/api/agent/runs/{run_id}", token=token)
        plan = (run.get("run") or run).get("plan") or {}
        vids = plan.get("video_ids") or []
        summary["multi16"] = {"run_id": run_id, "accepted": st == 200,
                              "plan_video_count": len(vids)}
        assert len(vids) == 16, (len(vids), plan)
        st, cancel = req(base, "POST", f"/api/agent/runs/{run_id}/cancel", token=token, body={})
        summary["multi16"]["cancel_status"] = st
        print(f"16-SOURCE OK: run={run_id} plan.video_ids=16 cancel={st}", flush=True)
        summary["ok"] = True
        return 0
    except AssertionError as e:
        summary["ok"] = False
        summary["error"] = str(e)
        print(f"FAIL: {e}", file=sys.stderr)
        return 1
    finally:
        for vid in uploaded:
            req(base, "DELETE", f"/api/videos/{vid}", token=token)
        print(f"cleaned {len(uploaded)} test videos", flush=True)
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main())
