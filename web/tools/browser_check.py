#!/usr/bin/env python3
"""browser_check.py —— 用无头浏览器把控制台走一遍（在**系统 python3**里跑）。

被 `smoke_platform.py` 调用：后者用 `.venv` 起平台并播种真实任务，本脚本只做浏览器侧的事——
真登录（填表单）、逐页渲染断言、零控制台报错、双语自检、出图。

为什么拆成两个进程：playwright 装在系统 python3（3.14），平台与引擎在 `.venv`（3.13）。
两个解释器的编译扩展不通用，混在一个进程里 import 会直接崩。

输出：最后一行 `#SMOKE_JSON {...}` 供调用方解析。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PAGES_PUBLIC = [("login.html", "登录", "#app"), ("signup.html", "注册", "#app")]
PAGES_APP = [
    ("index.html", "概览/检索", "#view"),
    ("submit.html", "提交分析", "#view"),
    ("tasks.html", "任务列表", "#view"),
    ("task.html", "任务详情（观演台）", "#view", True),
    ("events.html", "事件", "#view", True),
    ("report.html", "分析报告", "#view", True),
    ("search.html?q=车辆", "检索结果", "#view"),
    ("models.html", "模型与接入", "#view"),
    ("packs.html", "场景包工作台", "#view"),
    ("observability.html", "双速可观测", "#view"),
    ("settings.html", "设置", "#view"),
    ("admin.html", "系统管理", "#view"),
]

#: 匿名访问鉴权页时，`boot()` 会探一次 `/api/auth/session`，服务端按语义回 401。
#: 那是**预期内的**：登录/注册页本来就没有会话。浏览器仍会把它记成一条 console 记录，
#: 所以这里显式列出来（并且只在这一种情况下豁免），而不是把整类错误放过去。
EXPECTED_ANON_401 = "Failed to load resource: the server responded with a status of 401 (Unauthorized)"

RAW_KEY_RE = (r"\b(?:tasks|eps|rp|sr|ov|ev|player|common|task|layer|lstate|stage|nav|cost|read"
              r"|submit|models|admin|shell|model)\.[A-Za-z][A-Za-z0-9_.]*")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--task-id", default="")
    ap.add_argument("--shots", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--lang", default="zh")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    base = args.base.rstrip("/")

    problems: list[str] = []
    rows: list[list] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1440, "height": 1180}, locale="zh-CN")
        page = ctx.new_page()
        errs: list[str] = []
        expected: list[str] = []

        def hook():
            errs.clear()
            page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
            page.on("console", lambda m: errs.append(f"console.{m.type}: {m.text}")
                    if m.type in ("error", "warning") else None)

        # 每次导航前重建页面，避免监听器叠加（叠加会把同一条错误重复计数）
        def fresh():
            nonlocal page
            page.close()
            page = ctx.new_page()

        def visit(path: str, label: str, sel: str, *, shot: bool = True, wait: int = 1000,
                  anonymous: bool = False):
            nonlocal page
            hook()
            page.goto(f"{base}/web/{path}", wait_until="load")
            page.wait_for_timeout(wait)
            text = page.inner_text(sel)
            if len(text.strip()) < 60:
                problems.append(f"[{label}] 渲染内容过少（{len(text)} 字）：{text[:80]!r}")
            audit = page.evaluate(
                "async () => { const m = await import('./app/i18n.js'); const a = m.audit();"
                "return {missing: a.missing, dups: a.duplicates || []}; }"
            )
            if audit["missing"]:
                problems.append(f"[{label}] 字典缺翻 {audit["missing"][:5]}")
            if audit["dups"]:
                problems.append(f"[{label}] 字典重复定义 {audit["dups"][:5]}")
            raw = page.evaluate(
                r"""() => {
                  const node = document.querySelector('#view') || document.querySelector('#app');
                  const txt = node ? node.innerText : "";
                  const m = txt.match(/%s/g);
                  return m ? [...new Set(m)].slice(0, 6) : [];
                }""" % RAW_KEY_RE
            )
            if raw:
                problems.append(f"[{label}] 界面露出未翻译的 key：{raw}")
            if shot:
                page.screenshot(path=str(shots / f"web-{path.split('?')[0].replace('.html', '')}.png"),
                                full_page=True)
            for e in dict.fromkeys(errs):
                if anonymous and EXPECTED_ANON_401 in e:
                    expected.append(f"[{label}] 匿名访问鉴权页时的 session 探测 401（预期内）")
                    continue
                problems.append(f"[{label}] {e}")
            return len(text)

        # ---- 未登录：鉴权页 + 控制台守卫 ----
        for path, label, sel in PAGES_PUBLIC:
            rows.append([label, path, visit(path, label, sel, anonymous=True), "✔"])
            fresh()

        hook()
        page.goto(f"{base}/web/tasks.html", wait_until="load")
        page.wait_for_timeout(1000)
        if "login.html" not in page.url:
            problems.append(f"[未登录守卫] 未登录访问控制台未被转到登录页（当前 {page.url}）")
        fresh()

        # ---- 通过界面真登录 ----
        hook()
        page.goto(f"{base}/web/login.html?next=tasks.html", wait_until="load")
        page.wait_for_selector("#f-account", timeout=10000)
        page.fill("#f-account", args.user)
        page.fill("#f-password", args.password)
        page.click("button[type=submit]")
        try:
            page.wait_for_url("**/web/tasks.html", timeout=20000)
            rows.append(["界面登录", "login.html（表单提交）", 0, "✔"])
        except Exception:
            problems.append("[登录] 表单登录后未跳转到控制台")
        for e in dict.fromkeys(errs):
            # 登录页在**提交之前**同样会探一次 session（此时还没登录）→ 同一条预期内的 401
            if EXPECTED_ANON_401 in e:
                expected.append("[登录] 登录前 session 探测 401（预期内）")
                continue
            problems.append(f"[登录] {e}")
        fresh()

        # ---- 已登录：全站页面 ----
        for entry in PAGES_APP:
            path, label, sel = entry[0], entry[1], entry[2]
            needs_task = len(entry) > 3 and entry[3]
            target = f"{path}?id={args.task_id}" if (needs_task and args.task_id) else path
            rows.append([label, path, visit(target, label, sel, wait=1800 if needs_task else 1100),
                         "✔" if not errs else "✘"])
            fresh()

        # ---- 登出 ----
        hook()
        page.goto(f"{base}/web/index.html", wait_until="load")
        page.wait_for_timeout(1000)
        if page.locator("#btnLogout").count():
            page.click("#btnLogout")
            try:
                page.wait_for_url("**/web/login.html", timeout=15000)
                rows.append(["退出登录", "顶栏按钮", 0, "✔"])
            except Exception:
                problems.append("[登出] 点击退出后未回到登录页")
        else:
            problems.append("[登出] 顶栏没有退出按钮（api 模式下应当有）")
        fresh()

        # ---- 英文视角（截图留痕） ----
        hook()
        page.goto(f"{base}/web/login.html", wait_until="load")
        page.wait_for_timeout(700)
        if page.locator("#langSwitch").count():
            page.click("#langSwitch")
            page.wait_for_timeout(800)
            page.screenshot(path=str(shots / "web-login-en.png"), full_page=True)
        fresh()
        page.goto(f"{base}/web/login.html?next=models.html", wait_until="load")
        page.wait_for_selector("#f-account", timeout=10000)
        page.fill("#f-account", args.user)
        page.fill("#f-password", args.password)
        page.click("button[type=submit]")
        page.wait_for_timeout(2500)
        if page.locator("#btnLang").count():
            page.click("#btnLang")
            page.wait_for_timeout(1200)
        page.screenshot(path=str(shots / "web-models-en.png"), full_page=True)
        browser.close()

    print("#SMOKE_JSON " + json.dumps({"rows": rows, "problems": problems,
                                       "expected": sorted(set(expected))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
