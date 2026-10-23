#!/usr/bin/env python3
"""真实登录会话下的检索空间端到端自检（spec 010 · T027）。

与另外两个 smoke 的分工：
- `smoke.py`          —— dev 只读数据面，验每个页面能渲染、双语无缺翻；
- `smoke_platform.py` —— 临时 var_dir + 临时库，验登录/上传/任务全流程；
- 本脚本             —— 对着**已运行的真实实例**，用真实会话验"底图有点、查询能亮"。

用法（playwright 装在系统 python3）：
    python3 web/tools/smoke_space_live.py
    python3 web/tools/smoke_space_live.py --expect-points 5157 --query 宇航员
    PANOPTES_ADMIN_PASSWORD=... python3 web/tools/smoke_space_live.py --shot /tmp/space.png

退出码：0 = 通过；1 = 失败（打印具体断言）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

TIMEOUT_MS = 45_000


def login(base: str, user: str, password: str) -> str:
    body = json.dumps({"username": user, "password": password}).encode()
    req = urllib.request.Request(
        f"{base}/api/auth/login", data=body, method="POST",
        headers={"Content-Type": "application/json", "X-Panoptes-Client": "web"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            cookies = resp.headers.get_all("Set-Cookie") or []
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f"登录失败：{exc}")
    for raw in cookies:
        if raw.startswith("panoptes_session="):
            return raw.split(";", 1)[0].split("=", 1)[1]
    raise SystemExit("登录响应里没有 panoptes_session Cookie")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=os.environ.get("PANOPTES_BASE", "http://127.0.0.1:18898"))
    ap.add_argument("--user", default=os.environ.get("PANOPTES_ADMIN_USER", "jamespang"))
    ap.add_argument("--password", default=os.environ.get("PANOPTES_ADMIN_PASSWORD", "Nimei1234"))
    ap.add_argument("--expect-points", type=int, default=0,
                    help="断言底图点数（0 = 只要求底图非空）")
    ap.add_argument("--query", default="宇航员", help="用于点亮的查询文本")
    ap.add_argument("--shot", default="", help="截图输出路径")
    args = ap.parse_args()

    token = login(args.base, args.user, args.password)
    host = args.base.split("//", 1)[-1].split("/", 1)[0]

    from playwright.sync_api import sync_playwright

    failures: list[str] = []
    console_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1280, "height": 1100}, device_scale_factor=2)
        ctx.add_cookies([{
            "name": "panoptes_session", "value": token, "domain": host, "path": "/",
        }])
        page = ctx.new_page()
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(str(e)))

        page.goto(f"{args.base}/web/space.html", wait_until="domcontentloaded")
        page.wait_for_selector("#space-readout", timeout=TIMEOUT_MS)
        if not page.query_selector("#space-canvas"):
            readout = page.eval_on_selector("#space-readout", "el => el.textContent").strip()
            print(f"✗ 没有底图（画布未挂载）；readout={readout!r}")
            browser.close()
            return 1

        # 底图就绪的标志：全景读数被写入（缺投影时这里会是空态文案）
        try:
            page.wait_for_function(
                "() => {const el=document.getElementById('space-readout');"
                " return el && /向量|vectors/.test(el.textContent);}",
                timeout=TIMEOUT_MS,
            )
        except Exception:
            readout = page.eval_on_selector("#space-readout", "el => el.textContent") if page.query_selector("#space-readout") else ""
            failures.append(f"底图未就绪，readout={readout!r}")
            readout = ""

        readout = page.eval_on_selector("#space-readout", "el => el.textContent").strip()
        canvas_box = page.eval_on_selector(
            "#space-canvas", "el => ({w: el.width, h: el.height, cssW: el.clientWidth})"
        )
        if canvas_box["w"] <= 0 or canvas_box["cssW"] <= 0:
            failures.append(f"canvas 尺寸异常：{canvas_box}")

        if args.expect_points:
            digits = "".join(ch for ch in readout.split("个向量")[0] if ch.isdigit())
            if digits != str(args.expect_points):
                failures.append(f"点数不符：readout={readout!r}，期望 {args.expect_points}")

        # 点亮：查询后读数应含"余弦"与命中的查询词
        page.fill("#space-q", args.query)
        page.click("#space-go")
        try:
            page.wait_for_function(
                "() => {const el=document.getElementById('space-readout');"
                " return el && /余弦|cosine/.test(el.textContent);}",
                timeout=TIMEOUT_MS,
            )
        except Exception:
            failures.append("查询未给出点亮读数（超时）")
        lit = page.eval_on_selector("#space-readout", "el => el.textContent").strip()
        if args.query not in lit:
            failures.append(f"点亮读数里没有查询词：{lit!r}")

        page.wait_for_timeout(600)
        if args.shot:
            page.screenshot(path=args.shot, full_page=True)
        browser.close()

    if console_errors:
        failures.append(f"控制台报错 {len(console_errors)} 条：{console_errors[:3]}")

    print(f"底图读数 : {readout}")
    print(f"点亮读数 : {lit}")
    print(f"canvas   : {canvas_box}")
    if failures:
        for item in failures:
            print(f"✗ {item}")
        return 1
    print("✔ 真实会话下的空间视图通过：底图有点、查询点亮、零控制台报错")
    return 0


if __name__ == "__main__":
    sys.exit(main())
