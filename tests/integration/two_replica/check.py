#!/usr/bin/env python3
"""056 T048 本地双副本基线实跑编排（quickstart §5；provisional）。

前置：panoptes-2r 栈已 up（api=leader / api-b=非 leader，三钥 env 注入，redis 共享）。
直连两副本映射端口 = 无 sticky 最坏情形（替代 ELB）。证据写 two_replica_evidence.json。
"""
from __future__ import annotations
import hashlib
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
TMP = os.path.join(ROOT, "var", "two_replica", "tmp")
os.makedirs(TMP, exist_ok=True)
EV: dict = {"checks": [], "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
ADMIN_USER = os.environ["PANOPTES_ADMIN_USER"]
ADMIN_PASS = os.environ["PANOPTES_ADMIN_PASSWORD"]


def port_of(container: str) -> str:
    out = subprocess.run(["docker", "port", container, "8080"],
                         capture_output=True, text=True, check=True).stdout
    m = re.search(r"127\.0\.0\.1:(\d+)", out)
    if not m:
        raise SystemExit(f"无法解析 {container} 端口: {out!r}")
    return f"http://127.0.0.1:{m.group(1)}"


A = port_of("panoptes-2r-api-1")
B = port_of("panoptes-2r-api-b-1")
EV["replica_a"] = A
EV["replica_b"] = B


def curl(base, path, *args, jar=None, method=None, data=None, form=None,
         headers=(), timeout=60, raw=False):
    cmd = ["curl", "-sS", "--max-time", str(timeout), "-w", "\n%{http_code}"]
    if jar:
        cmd += ["-b", jar, "-c", jar]
    for h in headers:
        cmd += ["-H", h]
    if method:
        cmd += ["-X", method]
    if data is not None:
        cmd += ["-d", data]
    if form is not None:
        cmd += ["-F", form]
    cmd += [base + path]
    p = subprocess.run(cmd + list(args), capture_output=True, text=not raw)
    if raw:
        body, _, code = p.stdout.rpartition(b"\n")
    else:
        body, _, code = p.stdout.rpartition("\n")
    if p.returncode != 0:
        raise RuntimeError(f"curl failed {base}{path}: {p.stderr}")
    return (body if raw else json.loads(body or "{}")), int(code)


def check(name, ok, detail=""):
    EV["checks"].append({"name": name, "ok": bool(ok), "detail": str(detail)[:400]})
    print(("✔" if ok else "✘"), name, ("— " + str(detail)[:200]) if detail else "")
    if not ok:
        raise SystemExit(f"双副本检查失败：{name}")


def wait_ready(base):
    for _ in range(90):
        try:
            _, code = curl(base, "/api/health/ready", timeout=5)
            if code == 200:
                return
        except Exception:
            pass
        time.sleep(2)
    raise SystemExit(f"{base} ready 超时")


wait_ready(A)
wait_ready(B)

# 1) 两副本限流后端都是 redis（共享口径）
ha, _ = curl(A, "/api/health")
hb, _ = curl(B, "/api/health")
check("rate_limit_backend=redis（A/B）",
      ha.get("rate_limit_backend") == hb.get("rate_limit_backend") == "redis",
      f"A={ha.get('rate_limit_backend')} B={hb.get('rate_limit_backend')}")

# 2) A 登录，cookie 直接拿到 B 用（跨副本 JWT 互认）
jarA, jarB, jarX = (os.path.join(TMP, n) for n in ("a.cookies", "b.cookies", "x.cookies"))
_, code = curl(A, "/api/auth/login", jar=jarA, method="POST",
               headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
               data=json.dumps({"username": ADMIN_USER, "password": ADMIN_PASS}))
check("A 登录", code == 200, code)
me, code = curl(B, "/api/auth/session", jar=jarA)
check("A 的会话 cookie 在 B 有效（跨副本登录互认）", code == 200, code)
_, code = curl(B, "/api/auth/login", jar=jarB, method="POST",
               headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
               data=json.dumps({"username": ADMIN_USER, "password": ADMIN_PASS}))
check("B 独立登录同账号", code == 200, code)

# 3) 第二租户经 B 注册（跨副本共享 DB）
other = f"r2_{int(time.time())}"
_, code = curl(B, "/api/auth/register", jar=jarX, method="POST",
               headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
               data=json.dumps({"username": other, "password": "Passw0rd-123"}))
check("第二租户经 B 注册", code in (200, 201), code)

# 4) A 上传 + 提交 scan，B 轮询进度到终态（跨副本队列可见）
clip = os.path.join(TMP, "clip.mp4")
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "testsrc=size=320x240:rate=25", "-t", "1.5", "-pix_fmt", "yuv420p", clip],
               check=True)
up, code = curl(A, "/api/videos", jar=jarA, form=f"file=@{clip};type=video/mp4",
                headers=("X-Panoptes-Client: web",))
check("A 上传", code in (200, 201), code)
vid = up["video"]["id"]
sub, code = curl(A, "/api/tasks", jar=jarA, method="POST",
                 headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
                 data=json.dumps({"video_id": vid, "mode": "scan"}))
check("A 提交 scan", code in (200, 201, 202), code)
tid = sub["task"]["id"]
EV["task_id"] = tid
st = None
for _ in range(300):
    pg, code = curl(B, f"/api/v1/tasks/{tid}/progress", jar=jarB)
    st = pg.get("status")
    if st in ("succeeded", "failed", "canceled"):
        break
    time.sleep(1)
check("B 轮询 A 提交的任务至 succeeded（跨副本队列）", st == "succeeded", st)

# 5) 产物经 B 取回；媒体 token A 签发 B 取（跨副本媒体密钥）
_, code = curl(B, f"/api/tasks/{tid}/artifact/player_package.json", jar=jarB)
check("B 取 A 任务产物 200", code == 200, code)
tok, _ = curl(A, f"/api/tasks/{tid}/media-token", jar=jarA, method="POST",
              headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
              data=json.dumps({"kind": "original"}))
url = tok["url"]
body_a, code_a = curl(A, url, raw=True)
body_b, code_b = curl(B, url, raw=True)
sha_a = hashlib.sha256(body_a).hexdigest()
sha_b = hashlib.sha256(body_b).hexdigest()
check("A 签发媒体 token 在 B 取回 200 且逐字节一致",
      code_a == code_b == 200 and sha_a == sha_b, f"sha256={sha_a[:16]}…")
EV["media_sha256"] = sha_a
_, code = curl(B, url, headers=("Range: bytes=0-99",), raw=True)
check("B Range 206", code == 206, code)

# 6) 跨租户同形 404（经 B）
_, code = curl(B, f"/api/tasks/{tid}", jar=jarX)
check("第二租户经 B 访问任务 404", code == 404, code)

# 7) 共享登录锁定：A 错 4 次 + B 错 4 次 → 第 9 次（正确口令）仍 429
victim = f"lock_{int(time.time())}"
curl(A, "/api/auth/register", method="POST",
     headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
     data=json.dumps({"username": victim, "password": "Passw0rd-123"}))
codes = []
for base in (A, A, A, A, B, B, B, B):
    _, c = curl(base, "/api/auth/login", method="POST",
                headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
                data=json.dumps({"username": victim, "password": "WrongPass-999"}))
    codes.append(c)
lock, code = curl(A, "/api/auth/login", method="POST",
                  headers=("X-Panoptes-Client: web", "Content-Type: application/json"),
                  data=json.dumps({"username": victim, "password": "Passw0rd-123"}))
check("跨副本失败计数共享锁定（4A+4B 后正确口令仍 429）",
      codes == [401] * 8 and code == 429, f"失败码={codes} 第9次={code}")

# 8) 异步 deep run：A 受理，B 可读运行记录 + events JSON 快照；A SSE 流可连
chat, code = curl(A, "/api/agent/chat", jar=jarA, method="POST",
                  headers=("X-Panoptes-Client: web", "Content-Type: application/json",
                           "Prefer: respond-async"),
                  data=json.dumps({"text": "这段视频里有什么？请深度推理",
                                   "video_ids": [vid], "mode": "deep",
                                   "respond_async": True}), timeout=120)
run_id = chat.get("run_id")
check("A 异步 chat 受理 202 + run_id", code == 202 and bool(run_id), f"{code} {run_id}")
EV["run_id"] = run_id
run_b = None
for _ in range(60):
    run_b, code = curl(B, f"/api/agent/runs/{run_id}", jar=jarB)
    if code == 200 and run_b.get("status") in ("succeeded", "failed", "completed",
                                               "degraded", "partial", "canceled"):
        break
    time.sleep(2)
check("B 可读 A 受理的 run（受理即落，跨副本）", code == 200, f"status={run_b.get('status')}")
snap, code = curl(B, f"/api/agent/runs/{run_id}/events", jar=jarB)
check("B events 无 Accept → JSON 快照（非 SSE 卡死）",
      code == 200 and isinstance(snap, dict) and "items" in snap,
      f"terminal={snap.get('terminal')} items={len(snap.get('items', []))}")
p = subprocess.run(["curl", "-sS", "-N", "--max-time", "6", "-D", "-",
                    "-b", jarA, "-H", "Accept: text/event-stream",
                    A + f"/api/agent/runs/{run_id}/events"],
                   capture_output=True, text=True)
check("A events 显式 Accept → SSE 流（跨副本重连可读）",
      "text/event-stream" in p.stdout, p.stdout.split("\n", 1)[0])

EV["all_ok"] = all(c["ok"] for c in EV["checks"])
out = os.path.join(ROOT, "var", "two_replica", "evidence.json")
with open(out, "w") as f:
    json.dump(EV, f, ensure_ascii=False, indent=2)
print(f"\n✔ 双副本基线 {len(EV['checks'])} 项全过；证据 → {out}")
