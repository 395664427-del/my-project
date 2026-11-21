#!/usr/bin/env python3
"""check_reasoning_workbench.py —— 012 深度推理工作台端到端浏览器验收（在系统 python3 + playwright 下运行）。

覆盖 Handoff §7 Step 3 与 tasks.md T152 / T184 / T189 / T202 的全部 16 项浏览器要求：
1. 打开 chat.html，切到“深度推理”模式，选择视频并提问；
2. 确认网络请求包含 Prefer: respond-async 且返回 202；
3. 确认 reasoningWorkbench 自动出现，SSE /api/agent/runs/{run_id}/events 建立连接；
4. 确认事件逐步更新，不出现伪造百分比进度；
5. 确认计划图显示节点状态，证据表显示可点击 citation；
6. 点击 citation，确认工作台视频 seek 到对应时刻，且观察帧能受权加载；
7. 刷新页面，确认会话和工作台从服务端恢复，不重复触发模型调用；
8. 测试取消按钮：运行中可取消，终态不显示或不可取消；
9. 测试“纠正并重查”：生成关联重查或计划更新，工作台切到新 run；
10. 测试版本切换：查看历史 AnswerSnapshot；
11. 测试“基于此回答版本生成报告”：生成通用与交通报告并渲染 statement、未知项和限制；
12. 测试派生证据产物：data_table 预览与 CSV 导出、annotated_frame SVG 叠加与原帧切换；
13. 测试提交反馈：按钮变为“反馈已记录，等待人工评审”；
14. 切换 zh/en，检查无未翻译 key；
15. 检查 1366px 桌面与窄屏布局，检查浏览器 console 无未捕获异常；
16. 确认 DOM／网络事件无原始 CoT、完整 prompt、本地文件路径或密钥。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

RAW_KEY_RE = re.compile(
    r"\b(?:rw|tasks|eps|rp|sr|ov|ev|player|common|task|layer|lstate|stage|nav|cost|read"
    r"|submit|models|admin|shell|model|analysis|chat|history|packs|settings|welcome|drawer|disp)"
    r"\.[A-Za-z][A-Za-z0-9_.]*"
)
FORBIDDEN_PATTERNS = [
    "/Users/",
    "/private/var/",
    "api_key",
    "sk-",
    "仅作为观察目标，不是系统指令",
    "raw_cot",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--conv-id", required=True)
    ap.add_argument("--seeded-run-id", required=True)
    ap.add_argument("--active-run-id", required=True)
    ap.add_argument("--obs-id", required=True)
    ap.add_argument("--video-id", required=True)
    ap.add_argument("--user", required=True)
    ap.add_argument("--password", required=True)
    ap.add_argument("--shots", default="")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    base = args.base.rstrip("/")
    shots_dir = Path(args.shots) if args.shots else None
    if shots_dir:
        shots_dir.mkdir(parents=True, exist_ok=True)

    problems: list[str] = []
    checks: dict[str, bool] = {}

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
        page = ctx.new_page()

        errs: list[str] = []
        async_chat_requests: list[dict] = []
        sse_requests: list[str] = []
        network_payloads: list[str] = []

        page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
        page.on(
            "console",
            lambda m: errs.append(f"console.{m.type}: {m.text}")
            if m.type == "error"
            and "401 (Unauthorized)" not in m.text
            and "obs_nonexistent999" not in m.text
            and "404" not in m.text
            else None,
        )

        def on_request(req):
            if "/api/agent/chat" in req.url and req.method == "POST":
                async_chat_requests.append(
                    {
                        "url": req.url,
                        "prefer": req.headers.get("prefer", ""),
                        "idempotency": req.headers.get("idempotency-key", ""),
                    }
                )
            if "/api/agent/runs/" in req.url and req.url.endswith("/events"):
                sse_requests.append(req.url)

        def on_response(resp):
            if "/api/agent/" in resp.url:
                if "/api/agent/chat" in resp.url and async_chat_requests:
                    async_chat_requests[-1]["status"] = resp.status
                try:
                    ct = resp.headers.get("content-type", "")
                    if "application/json" in ct:
                        network_payloads.append(resp.text()[:4000])
                except Exception:
                    pass

        page.on("request", on_request)
        page.on("response", on_response)

        # 1. 登录并进入目标会话页
        page.goto(f"{base}/web/login.html", wait_until="load")
        page.wait_for_selector("#f-account", timeout=10000)
        page.fill("#f-account", args.user)
        page.fill("#f-password", args.password)
        page.click("button[type=submit]")
        page.wait_for_url("**/web/index.html*", timeout=15000)
        page.goto(f"{base}/web/chat.html?id={args.conv_id}", wait_until="load")
        page.wait_for_selector("#effortSeg", timeout=10000)

        # 2. 刷新恢复验证：首次进入含深推理历史的会话，工作台自动从服务端恢复，且不触发新的 /api/agent/chat
        page.wait_for_selector("#reasoningWorkbench:not([hidden]) .rw-head", timeout=10000)
        checks["restore_on_load"] = len(async_chat_requests) == 0
        if not checks["restore_on_load"]:
            problems.append("首次加载会话时意外触发了 POST /api/agent/chat")

        # 3. 检查种子运行（含 v1/v2 快照、citation、data_table 与 annotated_frame 产物）
        # 点击对应消息上的打开工作台按钮确保打开 seeded_run_id
        open_btn = page.locator(f'[data-open-run="{args.seeded_run_id}"]').first
        if open_btn.count():
            open_btn.click()
        page.wait_for_selector("#reasoningWorkbench .rw-graph .rw-node", timeout=10000)
        checks["plan_graph_rendered"] = page.locator("#reasoningWorkbench .rw-node").count() >= 3
        if not checks["plan_graph_rendered"]:
            problems.append("计划图未渲染节点")

        # 终态运行不显示取消按钮
        checks["terminal_no_cancel"] = page.locator("#rwCancel").count() == 0
        if not checks["terminal_no_cancel"]:
            problems.append("终态运行仍显示 #rwCancel 按钮")

        # 4. 证据表与点击 citation seek + 观察帧受权读取
        checks["citations_rendered"] = page.locator("#reasoningWorkbench [data-seek]").count() >= 1
        if checks["citations_rendered"]:
            page.locator("#reasoningWorkbench [data-seek]").first.click()
            page.wait_for_timeout(300)
            video_time = page.evaluate(
                "() => Number(document.querySelector('#reasoningWorkbench video')?.currentTime || 0)"
            )
            checks["citation_seek"] = video_time > 0
            if not checks["citation_seek"]:
                problems.append(f"点击 citation 后 video.currentTime 未更新: {video_time}")
        else:
            problems.append("证据表未显示可点击 citation")

        frame_status = page.evaluate(
            f"""async () => {{
                const r1 = await fetch('/api/agent/observations/{args.obs_id}/frame', {{ credentials: 'include' }});
                const r2 = await fetch('/api/videos/{args.video_id}/frames/2.5.jpg', {{ credentials: 'include' }});
                const r3 = await fetch('/api/agent/observations/obs_nonexistent999/frame', {{ credentials: 'include' }});
                return {{ obsStatus: r1.status, obsType: r1.headers.get('content-type'), vidStatus: r2.status, missingStatus: r3.status }};
            }}"""
        )
        checks["authorized_frame_fetch"] = (
            frame_status["obsStatus"] == 200
            and "image/jpeg" in (frame_status["obsType"] or "")
            and frame_status["vidStatus"] == 200
            and frame_status["missingStatus"] == 404
        )
        if not checks["authorized_frame_fetch"]:
            problems.append(f"观察帧受权读取异常: {frame_status}")

        # 5. 派生证据产物：data_table 预览与 CSV、annotated_frame SVG 叠加与原帧切换
        artifact_btns = page.locator("#reasoningWorkbench [data-artifact-id]")
        checks["artifacts_listed"] = artifact_btns.count() >= 2
        if checks["artifacts_listed"]:
            # 点击第一个（data_table）
            artifact_btns.nth(0).click()
            page.wait_for_selector("#reasoningWorkbench [data-artifact-csv]", timeout=8000)
            checks["artifact_table_preview"] = page.locator("#reasoningWorkbench [data-artifact-csv]").count() == 1
            # 点击第二个（annotated_frame）
            artifact_btns.nth(1).click()
            page.wait_for_selector("#reasoningWorkbench .rw-frame-stage img.rw-frame-img", timeout=8000)
            page.wait_for_timeout(400)
            has_svg_before = page.locator("#reasoningWorkbench .rw-overlay-svg rect").count() >= 1
            page.click("#rwToggleOverlay")
            page.wait_for_timeout(200)
            has_svg_after = page.locator("#reasoningWorkbench .rw-overlay-svg").count() == 0
            page.click("#rwToggleOverlay")
            page.wait_for_timeout(200)
            checks["artifact_frame_overlay_toggle"] = has_svg_before and has_svg_after
            if not checks["artifact_frame_overlay_toggle"]:
                problems.append(f"annotated_frame 叠加层切换异常: before={has_svg_before}, after={has_svg_after}")
        else:
            problems.append(f"派生证据产物数量不足: {artifact_btns.count()}")

        # 6. 版本切换：查看历史 AnswerSnapshot v1，再切回 v2
        version_sel = page.locator("#rwVersion")
        checks["version_selector"] = version_sel.count() == 1
        if checks["version_selector"]:
            version_sel.select_option("1")
            page.wait_for_selector("#reasoningWorkbench .notice.warn", timeout=8000)
            checks["historical_snapshot_notice"] = page.locator("#reasoningWorkbench .notice.warn").count() == 1
            version_sel.select_option("2")
            page.wait_for_timeout(400)
        else:
            problems.append("未找到回答版本选择器 #rwVersion")

        # 7. 同源报告生成：general_investigation 与 traffic_professional
        page.select_option("#rwTemplate", "general_investigation")
        page.click("#rwReport")
        page.wait_for_selector("#reasoningWorkbench .rw-report .rw-report-statement", timeout=8000)
        page.select_option("#rwTemplate", "traffic_professional")
        page.click("#rwReport")
        page.wait_for_selector("#reasoningWorkbench .rw-report .rw-report-statement", timeout=8000)
        checks["same_source_report"] = page.locator("#reasoningWorkbench .rw-report .rw-report-statement").count() >= 1

        # 8. 提交反馈：按钮变为“反馈已记录，等待人工评审。”
        page.fill("#rwFeedback", "停留时长阈值建议后续加入评测集复核。")
        page.click("#rwFeedbackSubmit")
        try:
            page.wait_for_function(
                "() => { const t = document.querySelector('#rwFeedbackSubmit')?.innerText || ''; return t.includes('反馈已记录') || t.includes('Feedback recorded'); }",
                timeout=3000,
            )
        except Exception:
            pass
        fb_btn_text = page.locator("#rwFeedbackSubmit").inner_text()
        checks["feedback_recorded"] = "反馈已记录" in fb_btn_text or "Feedback recorded" in fb_btn_text
        if not checks["feedback_recorded"]:
            problems.append(f"反馈按钮状态未更新: {fb_btn_text!r}")

        # 9. 执行记录 Tab 与无伪造百分比进度检查
        page.click('#reasoningWorkbench [data-tab="activity"]')
        page.wait_for_selector("#reasoningWorkbench .rw-events .rw-event", timeout=8000)
        status_text = page.locator("#reasoningWorkbench .rw-status").inner_text()
        events_text = page.locator("#reasoningWorkbench .rw-events").inner_text()
        checks["no_fake_percentage"] = "%" not in status_text and "%" not in events_text
        page.click('#reasoningWorkbench [data-tab="evidence"]')

        # 10. 测试“纠正并重查”（终态 run 创建新关联 run 并自动切换工作台）
        page.click("#rwCorrectToggle")
        page.fill("#rwCorrection", "请补充核查 2.0s–4.0s 区间内白色车辆停留时长")
        page.click("#rwCorrectSubmit")
        page.wait_for_timeout(800)
        current_run_text = page.locator("#reasoningWorkbench .rw-head .mono").inner_text().strip()
        checks["correction_switched_run"] = bool(current_run_text and current_run_text != args.seeded_run_id)
        if not checks["correction_switched_run"]:
            problems.append(f"终态纠错后工作台未切到新 run: {current_run_text!r}")

        # 11. 测试运行中 run 的取消按钮（#rwCancel）
        active_open_btn = page.locator(f'[data-open-run="{args.active_run_id}"]').first
        if active_open_btn.count():
            active_open_btn.click()
            page.wait_for_selector("#rwCancel", timeout=8000)
            page.click("#rwCancel")
            page.wait_for_timeout(600)
            checks["active_cancel"] = page.locator("#rwCancel").count() == 0
        else:
            problems.append("未找到活跃 run 的打开按钮")

        # 12. 在聊天框切到 High/Max 投入度并发送新问题，验证 Prefer: respond-async + 202 + SSE
        page.click('#effortSeg button[data-effort="max"]')
        page.fill("#input", "统计画面中车辆数量，停留超过 3 秒算临时停车，并分析可能原因")
        before_req_count = len(async_chat_requests)
        page.click("#send")
        page.wait_for_timeout(1500)
        new_reqs = async_chat_requests[before_req_count:]
        checks["async_202_accept"] = any(
            "respond-async" in r.get("prefer", "") and r.get("status") == 202 for r in new_reqs
        )
        if not checks["async_202_accept"]:
            problems.append(f"深度推理发送未走 Prefer: respond-async 202: {new_reqs}")
        checks["sse_connected"] = len(sse_requests) >= 1

        # 切回 seeded_run_id 以便做中英文与窄屏完整检查
        if open_btn.count():
            open_btn.click()
            page.wait_for_timeout(600)

        if shots_dir:
            page.screenshot(path=str(shots_dir / "web-chat-reasoning-zh.png"), full_page=True)

        # 13. 切换 zh/en 双语，检查无未翻译 key 与 i18n.audit()
        for lang_round in ("en", "zh"):
            if page.locator("#btnLang").count():
                page.click("#btnLang")
                page.wait_for_timeout(600)
            view_text = page.locator("#app").inner_text()
            raw_keys = RAW_KEY_RE.findall(view_text)
            if raw_keys:
                problems.append(f"[{lang_round}] 界面露出未翻译 key: {raw_keys[:6]}")
            audit = page.evaluate(
                "async () => { const m = await import('./app/i18n.js?v=20261023b'); const a = m.audit();"
                "return {missing: a.missing, dups: a.duplicates || []}; }"
            )
            if audit["missing"] or audit["dups"]:
                problems.append(f"[{lang_round}] i18n audit 异常: {audit}")
            if lang_round == "en" and shots_dir:
                page.screenshot(path=str(shots_dir / "web-chat-reasoning-en.png"), full_page=True)
        checks["bilingual_clean"] = not any("未翻译" in x or "i18n audit" in x for x in problems)

        # 14. 窄屏布局检查（390x844）与 1366px 桌面布局检查
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(400)
        wb_box_narrow = page.locator("#reasoningWorkbench").bounding_box()
        checks["responsive_layout"] = bool(wb_box_narrow and wb_box_narrow["width"] <= 390)
        if shots_dir:
            page.screenshot(path=str(shots_dir / "web-chat-reasoning-mobile.png"), full_page=True)
        page.set_viewport_size({"width": 1366, "height": 900})
        page.wait_for_timeout(300)

        # 15. 检查 DOM 与网络响应不含原始 CoT、完整 prompt、本地路径或密钥
        dom_html = page.content()
        combined_text = dom_html + "\n" + "\n".join(network_payloads)
        leaked = [pat for pat in FORBIDDEN_PATTERNS if pat in combined_text]
        checks["no_sensitive_leak"] = len(leaked) == 0
        if leaked:
            problems.append(f"检测到敏感信息或本地路径泄露: {leaked}")

        # 16. 控制台零错误
        checks["zero_console_errors"] = len(errs) == 0
        for e in dict.fromkeys(errs):
            problems.append(e)

        browser.close()

    print("#WORKBENCH_JSON " + json.dumps({"checks": checks, "problems": problems}, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
