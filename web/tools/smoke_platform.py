#!/usr/bin/env python3
"""web/tools/smoke_platform.py —— 平台后端 + 前台联调的端到端自检 + 出图（零 token）。

与 `smoke.py`（只读预览数据面）的分工：
- `smoke.py` 验的是**设计稿数据**下每个页面能渲染、双语无缺翻（无需 venv）；
- 本脚本验的是**真实平台**：真登录 → 真上传 → 真任务（scan，零 token）→ 真产物页面，
  并且把模型配置页、系统管理页、提交分析页一起走一遍。

它同时是"一键起栈"的可执行证明（SC-003 的本地形态）：起服务、建管理员、上传、跑任务、
取产物，全程不需要人工修补配置。

用法（本脚本用 .venv/bin/python 跑平台与引擎；浏览器部分交给系统 python3 的 playwright，见 browser_check.py）：
    .venv/bin/python web/tools/smoke_platform.py
    .venv/bin/python web/tools/smoke_platform.py --keep-var   # 保留 var/ 里的现场
"""

from __future__ import annotations

import argparse
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

SHOTS = REPO / "specs" / "005-command-center" / "design" / "shots"
ADMIN = ("jamespang", "Nimei1234")

#: (路径, 画面标签, 断言选择器)：前两页是未登录状态，其余需要登录
PAGES_PUBLIC = [("login.html", "登录", "#app"), ("signup.html", "注册", "#app")]
PAGES_APP = [
    ("index.html", "概览/检索", "#view"),
    ("submit.html", "提交分析", "#view"),
    ("tasks.html", "任务列表", "#view"),
    ("task.html", "任务详情（观演台）", "#view"),
    ("events.html", "事件", "#view"),
    ("report.html", "分析报告", "#view"),
    ("search.html?q=车辆", "检索结果", "#view"),
    ("models.html", "模型与接入", "#view"),
    ("packs.html", "场景包工作台", "#view"),
    ("observability.html", "双速可观测", "#view"),
    ("settings.html", "设置", "#view"),
    ("admin.html", "系统管理", "#view"),
]


def start_server(port: int):
    """在后台线程里起真实的 FastAPI 应用（同一进程，便于断言）。"""
    import uvicorn

    from panoptes.platform.app import create_app
    from panoptes.platform.config import get_settings

    settings = get_settings()
    app = create_app(settings)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            import urllib.request

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1) as r:
                if r.status == 200:
                    return app, server, settings
        except Exception:
            time.sleep(0.15)
    raise RuntimeError("平台服务未能在 15s 内就绪")


def seed_task(port: int, video: Path, *, concern: str = "分析有没有交通事故") -> dict:
    """用 API 走一遍真实链路：注册会话 → 上传 → 提交 scan → 等终态。"""
    import httpx

    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base, timeout=120.0,
                      headers={"X-Panoptes-Client": "web"}) as c:
        r = c.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]})
        assert r.status_code == 200, r.text
        with open(video, "rb") as f:
            r = c.post("/api/videos", files={"file": (video.name, f, "video/mp4")})
        assert r.status_code == 201, r.text
        vid = r.json()["video"]
        r = c.post("/api/tasks", json={"video_id": vid["id"], "mode": "scan", "concern": concern})
        assert r.status_code == 202, r.text
        task_id = r.json()["task"]["id"]
        print(f"  · 已提交扫描任务 {task_id}（视频 {vid['name']} {vid['duration_s']:.1f}s "
              f"{vid['n_frames']} 帧）")
        # v1 进度（紧凑形状；eta 恒为 null）
        p = c.get(f"/api/v1/tasks/{task_id}/progress")
        assert p.status_code == 200, p.text
        assert p.json()["eta"] is None
        # 用量（无数据也不编造）
        u = c.get("/api/v1/usage")
        assert u.status_code == 200, u.text
        assert "remaining" in u.json()["quota"]
        deadline = time.time() + 300
        while time.time() < deadline:
            d = c.get(f"/api/tasks/{task_id}").json()
            st = d["platform"]["status"]
            if st in ("succeeded", "failed", "canceled"):
                print(f"  · 任务终态 {st}"
                      f"{'：' + d['platform']['error'][:160] if d['platform']['error'] else ''}")
                if st == "succeeded":
                    assert d["platform"]["storage_synced"] is True, "产物未同步到对象存储"
                    # 短时媒体 token：不带 Cookie 也能按 Range 取原片
                    tok = c.post(f"/api/tasks/{task_id}/media-token", json={"kind": "original"})
                    assert tok.status_code == 201, tok.text
                    with httpx.Client(base_url=base, timeout=60.0) as anon:
                        ranged = anon.get(tok.json()["url"], headers={"Range": "bytes=0-99"})
                        assert ranged.status_code == 206, ranged.text
                        assert ranged.headers["Content-Range"].startswith("bytes 0-99/")
                    print("  · v1 进度/用量/媒体 token/Range 均通过")
                # 详情页优先展示**全流程（analyze）**任务：它有阶段耗时、事件、报告与标注视频，
                # 比 scan 更能暴露界面问题；没有 analyze 任务时才用刚播的 scan。
                best = task_id
                try:
                    for row in c.get("/api/tasks").json()["tasks"]:
                        plat = row.get("platform") or {}
                        if plat.get("mode") == "analyze" and (row.get("status") == "completed"
                                                              or row.get("platform", {}).get("status") == "succeeded"):
                            best = row["id"]
                            break
                except Exception:
                    pass
                if best != task_id:
                    print(f"  · 详情页改用已有的全流程任务 {best}（含报告与标注视频）")
                    langs = c.get(f"/api/tasks/{best}").json()["platform"].get("report_langs") or []
                    if langs:
                        print(f"  · 双语言报告：{'/'.join(langs)}")
                return {"id": best, "status": st, "summary": d["summary"]}
            time.sleep(0.5)
        raise RuntimeError("任务超时未到终态")


def make_clip(dest: Path, seconds: float = 4.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=640x360:rate=25", "-t", str(seconds), "-pix_fmt", "yuv420p", str(dest)],
        check=True,
    )
    return dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--shots-only", action="store_true", help="只出图，不做断言")
    ap.add_argument("--keep-var", action="store_true",
                    help="使用仓库 var/（保留现场）；默认用一次性临时目录，避免历史任务影响对话断言")
    args = ap.parse_args()

    if not args.keep_var:
        var_dir = Path(tempfile.mkdtemp(prefix="panoptes-smoke-"))
        os.environ["PANOPTES_VAR_DIR"] = str(var_dir)
        atexit.register(shutil.rmtree, var_dir, ignore_errors=True)

    print("▶ 启动平台服务（真实 FastAPI + SQLite）")
    app, server, settings = start_server(args.port)
    base = f"http://127.0.0.1:{args.port}"
    print(f"  · 数据目录 {settings.var_dir}")

    print("▶ 播种：真实上传 + 扫描任务（零 token）")
    seed = seed_task(args.port, make_clip(settings.var_dir / "tmp" / "smoke_clip.mp4"))
    task_id = seed["id"]
    SHOTS.mkdir(parents=True, exist_ok=True)
    problems: list[str] = []
    rows: list[list] = []

    # 浏览器自检在**系统 python3** 里跑（playwright 装在那儿），本进程只负责起服务、
    # 播种与汇总——两个解释器（3.13 venv / 3.14 homebrew）的编译扩展不通用，不能混着 import。
    helper = Path(__file__).with_name("browser_check.py")
    py = shutil.which("python3") or "python3"
    print(f"▶ 浏览器自检（{py}）")
    proc = subprocess.run(
        [py, str(helper), "--base", base, "--task-id", task_id, "--shots", str(SHOTS),
         "--user", ADMIN[0], "--password", ADMIN[1]],
        capture_output=True, text=True, timeout=900,
    )
    payload = {}
    for line in proc.stdout.splitlines():
        if line.startswith("#SMOKE_JSON "):
            import json as _json

            payload = _json.loads(line[len("#SMOKE_JSON "):])
    if proc.returncode != 0 and not payload:
        print(proc.stdout[-2000:])
        print(proc.stderr[-2000:], file=sys.stderr)
        return 2
    rows = [tuple(r) for r in payload.get("rows", [])]
    problems.extend(payload.get("problems", []))
    for line in payload.get("expected", []):
        print(f"  · 预期内：{line}")
    if proc.stderr.strip():
        print(proc.stderr.strip()[-1500:], file=sys.stderr)

    print(f"\n{'页面':<22} {'路径':<26} {'字符':>6}  状态")
    for label, path, n, ok in rows:
        print(f"{label:<22} {path:<26} {n:>6}  {ok}")

    shots = sorted(SHOTS.glob("web-*.png"))
    print(f"\n截图 {len(shots)} 张，合计 {sum(f.stat().st_size for f in shots)/1e6:.1f} MB → {SHOTS}")
    server.should_exit = True
    time.sleep(0.4)

    if problems:
        print("\n✘ 自检问题：")
        for line in dict.fromkeys(problems):
            print("   ", line)
        return 1
    print("\n✔ 平台端到端自检通过：真登录 / 真上传 / 真任务 / 13 页零控制台报错 / 双语无缺翻")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
