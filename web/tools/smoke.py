#!/usr/bin/env python3
"""web/tools/smoke.py —— 控制台前台的端到端自检 + 出图（零 token）。

它做的事（对应 005 的 SC-011/SC-015/SC-016 与 FR-077）：
1. 起本地数据面（`web/server.py`，含 Range）；
2. 用无头浏览器把**每个页面**走一遍：断言页面渲染出内容、断言**零控制台报错**；
3. 逐页切换中英双语，断言没有 `data-i18n` 元素仍停留在 key 本身（缺翻会立刻显形）；
4. 出图到 `specs/005-command-center/design/shots/web-*.png`（设计留痕用）。

用法（本机 playwright 装在系统 python3，不在 .venv）：
    python3 web/tools/smoke.py
    python3 web/tools/smoke.py --lang en --shots-only

> 本脚本覆盖的是 **dev/demo 模式**（只读预览 / 静态样例）：验的是"设计稿数据下每个页面能渲染、
> 双语无缺翻"。**真平台**（登录、上传、任务、写操作）由 `smoke_platform.py` 覆盖。
"""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "web"))
import server  # noqa: E402

SHOTS = REPO / "specs" / "005-command-center" / "design" / "shots"

#: (路径, 画面标签, 断言用选择器, 是否鉴权页)
PAGES = [
    ("login.html", "登录", "#app", True),
    ("signup.html", "注册", "#app", True),
    ("index.html", "主控台", "#view", False),
    ("history.html", "分析任务", "#view", False),
    ("superpod.html", "并行分析", "#view", False),
    ("reports.html", "报告库", "#view", False),
    ("analysis.html?id=jilin_tonghua_rear_end_1022", "AR 证据工作台", "#view", False),
    ("events.html", "事件", "#view", False),
    ("report.html?id=jilin_tonghua_rear_end_1022", "报告详情", "#view", False),
    ("search.html?q=车辆", "检索结果", "#view", False),
    ("dossier.html", "多视频调查", "#view", False),
    ("space.html", "检索空间", "#view", False),
    ("submit.html", "提交分析", "#view", False),
    ("models.html", "模型与接入", "#view", False),
    ("admin.html", "系统管理", "#view", False),
    ("packs.html", "场景包工作台", "#view", False),
    ("playbook.html", "技能包工作流", "#view", False),
    ("observability.html", "双速可观测", "#view", False),
    ("settings.html", "设置", "#view", False),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--shots-only", action="store_true")
    ap.add_argument("--lang", choices=["zh", "en", "both"], default="zh")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    handler = lambda *a, **kw: server.Handler(*a, directory=str(REPO), **kw)  # noqa: E731
    httpd = server._server(("127.0.0.1", args.port), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    SHOTS.mkdir(parents=True, exist_ok=True)

    problems: list[str] = []
    rows: list[tuple[str, str, int, str]] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 1180}, locale="zh-CN")
            page = ctx.new_page()
            for path, label, sel, _auth in PAGES:
                errs: list[str] = []
                page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
                page.on("console", lambda m: errs.append(f"console.{m.type}: {m.text}")
                        if m.type in ("error", "warning") else None)
                page.goto(f"http://127.0.0.1:{port}/web/{path}", wait_until="load")
                page.wait_for_timeout(1500 if path != "task.html" else 2600)
                text = page.inner_text(sel)
                if len(text.strip()) < 60:
                    problems.append(f"[{label}] 渲染内容过少（{len(text)} 字）：{text[:80]!r}")
                # 双语自检：切到另一种语言后不得有元素还是 key 本身
                try:
                    page.click("#btnLang")
                except Exception:
                    pass  # 鉴权页的语言开关文案不同，切不到就跳过
                page.wait_for_timeout(700)
                bad = page.evaluate(
                    "() => [...document.querySelectorAll('[data-i18n]')]"
                    ".filter(e => !e.textContent.trim() || e.textContent.trim() === e.getAttribute('data-i18n'))"
                    ".map(e => e.getAttribute('data-i18n'))"
                )
                if bad:
                    problems.append(f"[{label}] 双语缺翻元素：{bad[:5]}")
                # 字典型检查：缺翻 + 重复定义（重复会让"改一处不生效"）
                aud = page.evaluate(
                    "async () => { const m = await import('./app/i18n.js'); const a = m.audit();"
                    "return {total: a.total, missing: a.missing, dups: a.duplicates || []}; }"
                )
                if aud["missing"]:
                    problems.append(f"[{label}] 字典缺翻 {aud['missing'][:5]}")
                if aud["dups"]:
                    problems.append(f"[{label}] 字典重复定义 {aud['dups'][:5]}")
                # 裸 key 检查：动态 t() 取不到时会把 key 直接显示在页面上（静态属性检查抓不到）
                raw = page.evaluate(
                    r"""() => {
                      const txt = (document.querySelector('#view')||document.querySelector('#app')).innerText
                        + "\n" + document.querySelector('.nav')?.innerText || "";
                      const m = txt.match(/\b(?:tasks|eps|rp|sr|ov|ev|player|common|task|layer|lstate|stage|nav|cost|read|submit|models|admin|shell|model|pb)\.[A-Za-z][A-Za-z0-9_.]*/g);
                      return m ? [...new Set(m)].slice(0, 6) : [];
                    }"""
                )
                if raw:
                    problems.append(f"[{label}] 界面露出未翻译的 key：{raw}")
                page.click("#btnLang") if page.locator("#btnLang").count() else None
                page.wait_for_timeout(400)
                shot = SHOTS / f"web-{path.split('?')[0].replace('.html', '')}.png"
                page.screenshot(path=str(shot), full_page=True)
                rows.append((label, path, len(text), "✔" if not errs else "✘"))
                for e in dict.fromkeys(errs):
                    problems.append(f"[{label}] {e}")
            if args.lang in ("en", "both"):
                page.goto(f"http://127.0.0.1:{port}/web/index.html", wait_until="load")
                page.wait_for_timeout(900)
                page.click("#btnLang")
                page.wait_for_timeout(900)
                page.screenshot(path=str(SHOTS / "web-index-en.png"), full_page=True)
            browser.close()
    finally:
        httpd.shutdown()

    print(f"{'页面':<22} {'路径':<26} {'字符':>6}  状态")
    for label, path, n, ok in rows:
        print(f"{label:<22} {path:<26} {n:>6}  {ok}")
    total = sum(f.stat().st_size for f in SHOTS.glob("web-*.png"))
    print(f"\n截图 {len(list(SHOTS.glob('web-*.png')))} 张，合计 {total/1e6:.1f} MB → {SHOTS}")
    if problems:
        print("\n✘ 自检问题：")
        for line in dict.fromkeys(problems):
            print("   ", line)
        return 1
    print("\n✔ 全部页面渲染通过：零控制台报错、双语无缺翻")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
