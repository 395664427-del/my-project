#!/usr/bin/env python3
"""观演台原型截图（可复现的自检 + 出图）。

做三件事：
1. 起一个 HTTP 服务（原型要 fetch 观影包，file:// 会被 CORS 拦）；
2. 用无头 Chromium 依次渲染三个镜头，**收集控制台报错**（有任何一条就非零退出——
   原型自己都不干净，就不能拿去当视觉基准）；
3. 落盘整页与细节截图到 `shots/`。

用法（需要 playwright；本机装在系统 python3 里，不在 .venv）：
    python3 specs/005-command-center/design/shot_player.py
    python3 specs/005-command-center/design/shot_player.py --lang en       # 顺带出英文版截图
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

_DESIGN = Path(__file__).resolve().parent
_REPO = _DESIGN.parents[2]
_SHOTS = _DESIGN / "shots"
_PAGE = "specs/005-command-center/design/console-player.html"

LENSES = [("play", "① 播放·AR HUD"), ("frame", "② 逐帧审讯"), ("scan", "③ 扫描总览")]


sys.path.insert(0, str(_DESIGN))


def _serve(port: int = 0):
    """起本地预览服务（**必须支持 Range**，否则视频不可寻址 → 逐帧/跳时刻全废）。

    直接复用 `serve.py` 的 RangeHandler，保证截图环境与真人预览环境是同一条路径。
    `port=0` 让内核分配空闲端口，避免端口占用。
    """
    import serve as serve_mod

    handler = lambda *a, **kw: serve_mod.RangeHandler(  # noqa: E731
        *a, directory=str(_REPO), **kw
    )
    httpd = serve_mod._Server(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, httpd.server_address[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0, help="0 = 内核分配空闲端口")
    ap.add_argument("--data", choices=["sample", "real", "both"], default="both",
                    help="real = truck_hood 实测包（榜首 z=41.89 落在 gt_v2 撞击窗内）")
    ap.add_argument("--lang", choices=["zh", "en"], default="zh")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    _SHOTS.mkdir(parents=True, exist_ok=True)
    httpd, port = _serve(args.port)
    base = f"http://127.0.0.1:{port}/{_PAGE}"
    problems: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            # 整页图按设计画布原生 1440px 出（DPR 1，与既有的 console-workbench 截图同口径）
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            # 细节图另开 DPR 2 的页面，供设计留痕里放大核对（避免整页图动辄 2MB+）
            detail = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=2)
            for pg in (page, detail):
                pg.on("console", lambda m: problems.append(f"[console.{m.type}] {m.text}")
                       if m.type in ("error", "warning") else None)
                pg.on("pageerror", lambda e: problems.append(f"[pageerror] {e}"))

            sources = {
                "sample": "player-package-sample.json",
                "real": "player-package-real-l0-truck.json",   # 实测包取 truck：榜首落在 GT 撞击窗内
            }[args.data if args.data != "both" else "sample"]

            for pg in (page, detail):
                pg.goto(f"{base}?pkg={sources}", wait_until="load")
                pg.wait_for_selector("#layerChips .chip", timeout=15000)
            page.wait_for_timeout(1500)

            video_state = page.evaluate(
                "() => { const v=document.getElementById('video');"
                "return {vw: v.videoWidth, vh: v.videoHeight,"
                " ready: v.readyState, seekable: v.seekable.length?"
                " [v.seekable.start(0), v.seekable.end(0)] : null}; }"
            )
            print(f"  · 视频：{video_state}")
            if not video_state["seekable"] or video_state["seekable"][1] <= 0:
                problems.append("[env] 视频不可寻址（seekable 为空）——预览服务未支持 Range")

            # 定格在一个有证据、有框的时刻：先跳到真实突变，再准确落到 evt_001 区间内
            page.click("#btnNextSpike")           # 跳到首个突变时刻（真实 L0 位置）
            page.wait_for_timeout(600)
            page.evaluate("() => seek(6.2)")      # evt_001 区间（4.0-9.0s）内、有间隙线
            page.wait_for_timeout(1200)
            got = page.evaluate("() => ({t: S.t, ct: document.getElementById('video').currentTime})")
            print(f"  · 定位：{got}")
            if abs(got["ct"] - got["t"]) > 0.5:
                problems.append(f"[env] 视频未能定位到 S.t（t={got['t']}, currentTime={got['ct']}）")

            for lens, label in LENSES:
                page.click(f'.lens-tabs button[data-lens="{lens}"]')
                page.wait_for_timeout(1600 if lens == "frame" else 700)
                out = _SHOTS / f"player-{lens}.png"
                page.screenshot(path=str(out), full_page=True)
                print(f"  ✔ {label} → {out.name}")

            # 细节图（DPR 2）：播放器舞台 + 时间轴 / 两个面板
            detail.click("#btnNextSpike")
            detail.evaluate("() => seek(6.2)")
            detail.wait_for_timeout(1200)
            detail.locator(".stage").screenshot(path=str(_SHOTS / "detail-stage.png"))
            detail.locator(".player > .card").first.screenshot(path=str(_SHOTS / "detail-timeline.png"))
            detail.click('.lens-tabs button[data-lens="frame"]')
            detail.wait_for_timeout(2200)
            detail.locator("#panelFrame").screenshot(path=str(_SHOTS / "detail-frame.png"))
            detail.click('.lens-tabs button[data-lens="scan"]')
            detail.wait_for_timeout(800)
            detail.locator("#panelScan").screenshot(path=str(_SHOTS / "detail-scan.png"))
            print("  ✔ 细节图 detail-stage / detail-timeline / detail-frame / detail-scan")

            if args.data == "both":
                page.click('.lens-tabs button[data-lens="scan"]')
                # 数据源循环：示例(0) → jilin(1) → truck(2)。点两次到 truck 段。
                page.click("#btnSrc"); page.wait_for_timeout(900)
                page.click("#btnSrc"); page.wait_for_timeout(2000)
                state = page.evaluate(
                    "() => ({idx: S.srcIdx, uri: S.pkg.video.uri.split('/').pop(),"
                    " pending: Object.values(S.pkg.layers).filter(l=>l.state==='pending').length})"
                )
                print(f"  · 数据源切换：{state}")
                if state["idx"] != 2 or "truck" not in state["uri"]:
                    problems.append(f"[shot] 未切到 truck 实测包：{state}")
                if state["pending"] < 6:
                    problems.append(f"[shot] 实测包模型层未如实标 pending：{state}")
                page.screenshot(path=str(_SHOTS / "player-real-l0-truck.png"), full_page=True)
                print("  ✔ 实测包 truck_hood（仅 L0，模型层 pending）→ player-real-l0-truck.png")

            if args.lang == "en":
                page.click("#btnLang")
                page.wait_for_timeout(900)
                page.screenshot(path=str(_SHOTS / "player-en.png"), full_page=True)
                print("  ✔ 英文界面 → player-en.png")

            browser.close()
    finally:
        httpd.shutdown()

    total = sum(f.stat().st_size for f in _SHOTS.glob("player-*.png"))
    total += sum(f.stat().st_size for f in _SHOTS.glob("detail-*.png"))
    print(f"  · 截图合计 {total/1e6:.1f} MB")

    if problems:
        print("\n✘ 渲染期有报错：")
        for line in dict.fromkeys(problems):
            print("   ", line)
        return 1
    print("\n✔ 三个镜头渲染通过，无控制台报错")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
