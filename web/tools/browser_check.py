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
import re
import sys
from pathlib import Path

PAGES_PUBLIC = [("login.html", "登录", "#app"), ("signup.html", "注册", "#app")]
PAGES_APP = [
    ("index.html", "欢迎/对话入口", "#view"),
    ("history.html", "历史记录", "#view"),
    ("analysis.html", "AR 证据工作台", "#view", True),
    ("events.html", "事件", "#view", True),
    ("report.html", "分析报告", "#view", True),
    ("packs.html", "场景包工作台", "#view"),
    ("settings.html", "设置", "#view"),
    ("search.html?q=车辆", "检索结果", "#view"),
    ("models.html", "模型与接入", "#view"),
    ("observability.html", "双速可观测", "#view"),
    ("admin.html", "系统管理", "#view"),
]

#: 匿名访问鉴权页时，`boot()` 会探一次 `/api/auth/session`，服务端按语义回 401。
#: 那是**预期内的**：登录/注册页本来就没有会话。浏览器仍会把它记成一条 console 记录，
#: 所以这里显式列出来（并且只在这一种情况下豁免），而不是把整类错误放过去。
EXPECTED_ANON_401 = "Failed to load resource: the server responded with a status of 401 (Unauthorized)"

#: 扫描/管线任务没有关联 agent run；分析页与报告页会探一次
#: `/api/agent/tasks/{id}/run`，服务端按语义回 404，前端 catch 后隐藏轨迹区。
#: 与上面的 401 同理：契约内 404，浏览器网络层必然记一条 console，显式豁免这一种。
EXPECTED_NO_RUN_404 = ("Failed to load resource: the server responded with a status of 404 (Not Found)")
TASK_RUN_PROBE_RE = re.compile(r"/api/agent/tasks/[^/]+/run$")

RAW_KEY_RE = (r"\b(?:tasks|eps|rp|sr|ov|ev|player|common|task|layer|lstate|stage|nav|cost|read"
              r"|submit|models|admin|shell|model|analysis|chat|history|packs|settings|welcome|drawer|disp)"
              r"\.[A-Za-z][A-Za-z0-9_.]*")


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
        #: 本页生命周期内 404 过的 URL（console 文本不带 URL，只能从 response 侧配对）
        not_found_urls: set[str] = set()

        def hook():
            errs.clear()
            not_found_urls.clear()
            page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
            page.on("console", lambda m: errs.append(f"console.{m.type}: {m.text}")
                    if m.type in ("error", "warning") else None)
            page.on("response", lambda r: not_found_urls.add(r.url)
                    if r.status == 404 else None)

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
                    errs[:] = [x for x in errs if x != e]
                    continue
                if (EXPECTED_NO_RUN_404 in e
                        and any(TASK_RUN_PROBE_RE.search(u) for u in not_found_urls)):
                    expected.append(f"[{label}] 扫描/管线任务无 agent run，探测 404（预期内）")
                    errs[:] = [x for x in errs if x != e]
                    continue
                problems.append(f"[{label}] {e}")
            return len(text)

        # ---- 未登录：鉴权页 + 控制台守卫 ----
        for path, label, sel in PAGES_PUBLIC:
            rows.append([label, path, visit(path, label, sel, anonymous=True), "✔"])
            fresh()

        hook()
        page.goto(f"{base}/web/history.html", wait_until="load")
        page.wait_for_timeout(1000)
        if "login.html" not in page.url:
            problems.append(f"[未登录守卫] 未登录访问控制台未被转到登录页（当前 {page.url}）")
        fresh()

        # ---- 通过界面真登录 ----
        hook()
        page.goto(f"{base}/web/login.html?next=history.html", wait_until="load")
        page.wait_for_selector("#f-account", timeout=10000)
        page.fill("#f-account", args.user)
        page.fill("#f-password", args.password)
        page.click("button[type=submit]")
        try:
            page.wait_for_url("**/web/history.html", timeout=20000)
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

        # ---- 对话主链路：欢迎页发送 → 对话主控台（追问卡）----
        hook()
        page.goto(f"{base}/web/index.html", wait_until="load")
        page.wait_for_timeout(1200)
        page.fill("#welcomeText", "检查有没有异常")
        page.click("#sendBtn")
        try:
            page.wait_for_url("**/web/chat.html?id=*", timeout=30000)
            # 助手可能回一张追问卡，也可能直接给出最近任务的事实；
            # 这里验的是"欢迎页发送 → 对话主链路已建立"，两种回复都算通过。
            page.wait_for_selector('[data-card="ask"], .msg-agent', timeout=30000)
            chat_path = page.url.split("/web/", 1)[1]
            rows.append(["对话主链路", "index → chat（助手回复）", 0, "✔"])
            PAGES_APP.insert(1, (chat_path, "对话主控台", "#view"))
        except Exception as exc:
            problems.append(f"[对话主链路] 发送后未进入对话或未出现追问卡：{exc}")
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
            page.click("#avatarBtn")
            page.wait_for_timeout(250)
            page.click("#btnLogout")
            try:
                page.wait_for_url("**/web/login.html", timeout=15000)
                rows.append(["退出登录", "顶栏按钮", 0, "✔"])
            except Exception:
                problems.append("[登出] 点击退出后未回到登录页")
        else:
            problems.append("[登出] 顶栏没有退出按钮（api 模式下应当有）")
        fresh()

        # ---- 英文视角 ----
        # 步骤必须严格：①登录页上先切 EN（写 localStorage）→ ②此时登录 → ③**直接打开**目标页截图。
        # 早先的写法是登录后再点 #btnLang，结果把界面从 EN 切回了 zh，截出一张"英文"截图——
        # 所以这里加了断言：英文模式下 #view 里不得出现 CJK 字符，截图前就把错抓出来。
        def assert_lang(want: str, where: str):
            """英文模式下**界面文字**不得是中文。

            只对"界面 chrome"下硬断言（左导航 + 顶栏标题）：页面里出现中文**数据**是正常的
            （租户名「Video Arts」、服务商标签「火山方舟」都是用户数据与配置值，不是缺翻）。
            数据区的 CJK 单独列出来供人核对，不算失败。
            """
            got = page.evaluate("document.documentElement.lang")
            chrome = " ".join(
                page.inner_text(sel) for sel in (".side-nav", "#shellTitle")
                if page.locator(sel).count()
            )
            body = page.inner_text("#view") if page.locator("#view").count() else page.inner_text("#app")
            cjk = lambda txt: [ch for ch in txt if "\u4e00" <= ch <= "\u9fff"]
            if want == "en" and (cjk(chrome) or not got.startswith("en")):
                problems.append(f"[英文视角] {where} 导航/标题仍是中文（lang={got}）：{chrome[:80]!r}")
            if want == "zh" and cjk(chrome) == [] and got.startswith("en"):
                problems.append(f"[中文视角] {where} 导航/标题不是中文（lang={got}）")
            if want == "en" and cjk(body):
                print(f"  · 提示：{where} 数据区含 {len(cjk(body))} 个中文字符"
                      f"（多为租户名/配置标签等数据，非缺翻）")

        hook()
        page.goto(f"{base}/web/login.html", wait_until="load")
        page.wait_for_timeout(800)
        if page.locator("#langSwitch").count():
            page.click("#langSwitch")
            page.wait_for_timeout(800)
        page.screenshot(path=str(shots / "web-login-en.png"), full_page=True)
        page.fill("#f-account", args.user)
        page.fill("#f-password", args.password)
        page.click("button[type=submit]")
        page.wait_for_timeout(3000)
        # 直接开目标页（会话在 Cookie 里），不再切语言开关
        for path, shot_name in (("models.html", "web-models-en.png"),
                                ("admin.html", "web-admin-en.png")):
            page.goto(f"{base}/web/{path}", wait_until="load")
            page.wait_for_timeout(1800)
            assert_lang("en", path)
            page.screenshot(path=str(shots / shot_name), full_page=True)
            fresh()
        browser.close()

    print("#SMOKE_JSON " + json.dumps({"rows": rows, "problems": problems,
                                       "expected": sorted(set(expected))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
