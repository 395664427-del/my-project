#!/usr/bin/env python3
"""Offline checks for web/app/session.js (043 T062/T064/T155 support).

Node exercises the exported projections.  The optional browser pass uses only
Playwright route handlers for a fake document, module and API responses; no
server is started and no real service is contacted.  Every browser page carries
an explicit OFFLINE banner.  This is a mechanism check, not a quality/connector
validation and never writes screenshots or task/validation state.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
SESSION_JS = ROOT / "web" / "app" / "session.js"
STATUSES = ("planned", "executed", "rejected", "failed", "partial", "unknown")
COMPONENTS = ("session", "trace", "claim", "evidence", "coverage", "budget", "delivery")


def fixture() -> dict:
    """API-shaped fake data only; all values are deliberately marked offline in UI."""

    def bilingual(zh, en):
        return {"zh": zh, "en": en}

    valid_validation = {
        "exists": True,
        "schema_valid": True,
        "content_valid": True,
        "references_valid": True,
        "bilingual_valid": True,
        "checked_at": "2026-11-16T12:01:00Z",
        "error_codes": [],
    }
    unchecked = {
        "exists": False,
        "schema_valid": False,
        "content_valid": False,
        "references_valid": False,
        "bilingual_valid": True,
        "checked_at": None,
        "error_codes": ["not_checked"],
    }
    return {
        "session": {
            "investigation_id": "inv_offline",
            "status": "partial",
            "working_set_revision": 4,
            "as_of": "2026-11-16T12:01:00Z",
            "goal": bilingual("核查并交付真实片段", "Investigate and deliver a real clip"),
            "trace_ref": {"trace_id": "trc_offline", "last_seq": 6},
        },
        "working_set": {"revision": 4, "trace_cursor": {"trace_id": "trc_offline", "last_seq": 6}},
        "trace": {
            "items": [
                {
                    "seq": 1,
                    "event_type": "planned",
                    "invocation_id": "call-planned",
                    "payload": {
                        "why": bilingual("先裁出用户指定窗口", "Inspect the requested window first"),
                        "budget_left": {"model_calls": 3},
                        "coverage_delta": None,
                    },
                },
                {
                    "seq": 2,
                    "event_type": "finished",
                    "invocation_id": "call-executed",
                    "execution_status": "succeeded",
                    "payload": {"status": "succeeded", "coverage_delta": {"windows": 1}},
                },
                {"seq": 3, "event_type": "rejected", "invocation_id": "call-rejected"},
                {
                    "seq": 4,
                    "event_type": "finished",
                    "invocation_id": "call-failed",
                    "execution_status": "failed",
                    "payload": {"status": "failed"},
                },
                {"seq": 5, "event_type": "started", "invocation_id": "call-partial"},
                {"seq": 6, "event_type": "observed", "invocation_id": "call-observed"},
            ],
        },
        "evidence_graph": {
            "claims": [
                {
                    "claim_id": "clm-supported",
                    "status": "supported",
                    "statement": bilingual("窗口内有一次观测", "One observation exists in the window"),
                    "revision": 2,
                    "as_of": "2026-11-16T12:00:00Z",
                    "basis_evidence_ids": ["obs_1"],
                },
                {
                    "claim_id": "clm-unknown",
                    "status": "unreviewed",
                    "statement": bilingual("未能判定区域外内容", "Content outside the window is undetermined"),
                    "revision": 1,
                },
            ],
            "observations": [
                {
                    "observation_id": "obs_1",
                    "status": "observed",
                    "observation_kind": "visual",
                    "method": "fixture_visual_observation",
                    "citations": [{"citation_id": "cit_1"}],
                },
            ],
            "measurements": [
                {
                    "measurement_id": "mea_1",
                    "status": "partial",
                    "method": "fixture_measurement",
                    "measurement_validity": "partial",
                },
            ],
        },
        "coverage": {
            "items": [
                {
                    "coverage_observation_id": "cov_1",
                    "question_id": "q_window",
                    "semantic_status": "partial",
                    "timestamps": [20.0, 21.0],
                    "max_gap_s": 1.0,
                    "roi": {"coordinate_space": "pixel_xyxy", "target_entity_ids": ["ent_1"]},
                    "modality": "visual",
                    "measurement_validity": "unknown",
                },
                {
                    "coverage_observation_id": "cov_failed",
                    "question_id": "q_failed",
                    "semantic_status": "failed",
                    "timestamps": [],
                    "max_gap_s": None,
                    "modality": "visual",
                },
            ],
        },
        "budget": {
            "status": "partial",
            "dimensions": {
                "model_calls": {"used": 2, "limit": 8, "remaining": 6},
                "cpu_s": {"used": None, "limit": None, "remaining": None},
            },
            "entries": [
                {"entry_id": "cost_1", "status": "succeeded", "capability_id": "crop_window"},
                {"entry_id": "cost_2", "status": "unknown", "capability_id": "visual_review"},
            ],
        },
        "delivery": {
            "delivery_state_id": "ds_inv_offline_r4",
            "status": "partial",
            "items": [
                {
                    "delivery_id": "del_report",
                    "kind": "report",
                    "requirement": "required",
                    "title": bilingual("调查报告", "Investigation report"),
                    "status": "delivered",
                    "artifact_refs": [{
                        "artifact_id": "art_report",
                        "kind": "report",
                        "sha256": "0" * 64,
                        "content_type": "application/json",
                        "size_bytes": 42,
                        "download_ref": "/api/agent/artifacts/art_report/content",
                    }],
                    "validation": valid_validation,
                },
                {
                    "delivery_id": "del_planned_clip",
                    "kind": "clip",
                    "requirement": "required",
                    "title": bilingual("计划片段", "Planned clip"),
                    "status": "pending",
                    "artifact_refs": [{
                        "artifact_id": "art_planned",
                        "kind": "clip",
                        "sha256": "1" * 64,
                        "content_type": "video/mp4",
                        "size_bytes": 42,
                        "download_ref": "/api/agent/artifacts/art_planned/content",
                    }],
                    "validation": unchecked,
                },
                {
                    "delivery_id": "del_failed_annotation",
                    "kind": "annotation",
                    "requirement": "optional",
                    "title": bilingual("标注", "Annotation"),
                    "status": "failed",
                    "artifact_refs": [],
                    "validation": {**unchecked, "error_codes": ["provider_unavailable"]},
                    "missing_reason": {
                        "code": "provider_unavailable",
                        "text": bilingual("标注 Provider 不可用。", "The annotation provider is unavailable."),
                    },
                    "alternatives": [{
                        "capability_id": "bbox_overlay",
                        "description": bilingual("配置 Provider 后重试。", "Configure a provider and retry."),
                    }],
                },
                {
                    "delivery_id": "del_rejected_list",
                    "kind": "list",
                    "requirement": "optional",
                    "title": bilingual("清单修订已撤回", "Manifest revision withdrawn"),
                    "status": "cancelled",
                    "artifact_refs": [],
                    "validation": unchecked,
                },
                {
                    "delivery_id": "del_building_screenshot",
                    "kind": "screenshot",
                    "requirement": "optional",
                    "title": bilingual("截图构建中", "Screenshot building"),
                    "status": "building",
                    "artifact_refs": [],
                    "validation": unchecked,
                },
                {
                    "delivery_id": "del_unknown_delivery",
                    "kind": "report",
                    "requirement": "optional",
                    "title": bilingual("交付状态未知", "Delivery state unknown"),
                    "status": "unreviewed",
                    "artifact_refs": [],
                    "validation": unchecked,
                },
            ],
        },
    }


def api_responses(data: dict) -> dict[str, dict]:
    base = "/api/investigation-sessions/inv_offline"
    return {
        base: {"session": data["session"]},
        base + "/working-set": {"working_set": data["working_set"]},
        base + "/evidence-graph": data["evidence_graph"],
        base + "/coverage": data["coverage"],
        base + "/budget": data["budget"],
        base + "/deliveries": data["delivery"],
    }


def node_check(node: str, data: dict) -> dict:
    module_url = SESSION_JS.as_uri()
    payload = json.dumps(data, ensure_ascii=False)
    # The workbench is intentionally dependency-free, so this runs without a
    # browser DOM and does not need a package.json/module bundler change.
    script = f"""
const m = await import({json.dumps(module_url)});
const fixture = {payload};
const statuses = {json.dumps(STATUSES)};
const names = {json.dumps(COMPONENTS)};
const make = {{
  session: (s) => m.Session({{session: {{status: s}}}}, 'en'),
  trace: (s) => m.Trace({{trace: {{items: [{{event_type: s}}]}}}}, 'en'),
  claim: (s) => m.Claim({{claims: [{{status: s}}]}}, 'en'),
  evidence: (s) => m.Evidence({{observations: [{{status: s}}]}}, 'en'),
  coverage: (s) => m.Coverage({{coverage: {{items: [{{semantic_status: s}}]}}}}, 'en'),
  budget: (s) => m.Budget({{budget: {{dimensions: {{x: {{used: 1, status: s}}}}}}}}, 'en'),
  delivery: (s) => m.Delivery({{delivery: {{items: [{{
    status: s === 'executed' ? 'delivered' : s,
    artifact_refs: s === 'executed' ? [{{artifact_id: 'a', download_ref: '/api/agent/artifacts/a/content'}}] : [],
    validation: s === 'executed' ? {{exists: true, schema_valid: true, content_valid: true,
      references_valid: true, bilingual_valid: true, checked_at: 'now', error_codes: []}} : {{}},
  }}]}}}}, 'en'),
}};
for (const name of names) for (const status of statuses) {{
  const html = make[name](status);
  if (!html.includes(`data-status="${{status}}"`)) throw new Error(`${{name}} lost ${{status}}`);
}}
const planned = m.Trace({{trace: {{items: [{{event_type: 'planned', invocation_id: 'planned-only'}}]}}}}, 'en');
if (!planned.includes('Not executed') || planned.includes('data-executed="true"')) throw new Error('planned was rendered as executed');
const invalidDelivery = m.Delivery({{delivery: {{items: [{{status: 'delivered', artifact_refs: [], validation: {{}}}}]}}}}, 'en');
if (!invalidDelivery.includes('data-status="failed"')) throw new Error('unvalidated delivered flag was not failed closed');
const html = m.renderSessionWorkbench(fixture, {{lang: 'zh', offline: true}});
if (!html.includes('OFFLINE') || !html.includes('data-offline="true"')) throw new Error('offline banner missing');
const responses = {json.dumps(api_responses(data), ensure_ascii=False)};
const calls = [];
const loaded = await m.loadSessionData('inv_offline', async (path) => {{
  calls.push(path);
  if (!responses[path]) throw new Error(`unexpected request ${{path}}`);
  return responses[path];
}}, {{traceLoader: async () => fixture.trace}});
if (calls.length !== 6 || calls.some((path) => path.includes('/trace'))) throw new Error(`bad Session API projection ${{calls}}`);
if (loaded.trace.items.length !== 6 || !loaded.delivery.items) throw new Error('injected API projection was not retained');
if (!m.safeDownloadRef('/api/agent/artifacts/a/content') || m.safeDownloadRef('/etc/passwd')
    || m.safeDownloadRef('/api/agent/artifacts/a/content?token=secret')) throw new Error('download_ref guard failed');
console.log('#NODE_SESSION_JSON ' + JSON.stringify({{components: names, statuses, apiCalls: calls, offline: true}}));
"""
    completed = subprocess.run(
        [node, "--no-warnings", "--input-type=module", "-e", script],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return {
        "ok": completed.returncode == 0,
        "stdout": completed.stdout.strip(),
        "stderr": completed.stderr.strip(),
    }


def browser_check(data: dict, executable: str | None = None) -> dict:
    from playwright.sync_api import sync_playwright

    source = SESSION_JS.read_text(encoding="utf-8")
    fixture_json = json.dumps(data, ensure_ascii=False)
    responses_json = json.dumps(api_responses(data), ensure_ascii=False)
    html = f"""<!doctype html><html lang=\"zh-CN\"><body><main id=\"view\"></main><script type=\"module\">
import {{ createSessionWorkbench }} from '/app/session.js';
const fixture = {fixture_json};
const responses = {responses_json};
const calls = [];
window.__offlineApiCalls = calls;
const request = async (path) => {{
  calls.push(path);
  if (!responses[path]) throw new Error('unexpected fake API path: ' + path);
  return responses[path];
}};
window.workbench = createSessionWorkbench({{
  host: '#view', sessionId: 'inv_offline', request, traceLoader: async () => fixture.trace,
  lang: 'zh', offline: true,
}});
window.workbenchReady = window.workbench.load();
</script></body></html>"""
    checks: dict[str, bool] = {}
    problems: list[str] = []
    console_errors: list[str] = []
    unexpected_requests: list[str] = []

    with sync_playwright() as playwright:
        launch_kwargs = {"executable_path": executable} if executable else {}
        browser = playwright.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
        page = context.new_page()
        page.on("pageerror", lambda error: console_errors.append(f"pageerror: {error}"))
        page.on("console", lambda message: console_errors.append(f"console.{message.type}: {message.text}")
                  if message.type == "error" else None)

        def route_handler(route):
            path = urlsplit(route.request.url).path
            if path in {"/", "/index.html"}:
                route.fulfill(status=200, content_type="text/html", body=html)
            elif path == "/app/session.js":
                route.fulfill(status=200, content_type="application/javascript", body=source)
            elif path == "/favicon.ico":
                route.fulfill(status=204, body="")
            else:
                unexpected_requests.append(route.request.url)
                route.fulfill(status=500, content_type="text/plain", body="offline route has no service")

        page.route("https://offline.test/**", route_handler)
        page.goto("https://offline.test/", wait_until="load")
        page.evaluate("window.workbenchReady")
        page.wait_for_selector(".sw-root[data-offline='true']", timeout=10000)

        checks["offline_banner"] = page.locator("[data-offline-banner='true']").count() == 1 \
            and "OFFLINE" in page.locator(".sw-root").inner_text()
        checks["seven_components"] = page.locator("[data-component]").count() == 7 \
            and set(page.locator("[data-component]").evaluate_all("els => els.map(e => e.dataset.component)")) == set(COMPONENTS)
        seen_statuses = set(page.locator("[data-status]").evaluate_all("els => els.map(e => e.dataset.status)"))
        checks["six_states"] = set(STATUSES) <= seen_statuses
        calls = page.evaluate("window.__offlineApiCalls")
        checks["fake_api_only"] = len(calls) == 6 and not any("/trace" in path for path in calls) \
            and not unexpected_requests
        planned = page.locator("[data-invocation-id='call-planned']")
        checks["planned_not_executed"] = planned.count() == 1 \
            and planned.locator(".sw-status-planned").count() == 1 \
            and planned.locator(".sw-status-executed").count() == 0 \
            and planned.locator(".sw-planned-note").count() == 1 \
            and planned.locator("[data-executed='true']").count() == 0
        counts = page.locator(".sw-counts").first
        checks["planned_not_counted_as_done"] = counts.get_attribute("data-planned-count") == "1" \
            and counts.get_attribute("data-executed-count") == "2"
        checks["download_gate"] = page.locator("[data-delivery-id='del_report'] [data-download-ref]").count() == 1 \
            and page.locator("[data-delivery-id='del_planned_clip'] [data-download-ref]").count() == 0 \
            and page.locator("[data-delivery-id='del_failed_annotation'] [data-download-ref]").count() == 0
        checks["unknown_not_zero"] = "Unknown" not in page.locator("[data-budget-dimension='cpu_s']").inner_text() \
            and "未知" in page.locator("[data-budget-dimension='cpu_s']").inner_text()

        page.locator("#swLang").click()
        page.wait_for_selector(".sw-root[lang='en']")
        en_text = page.locator(".sw-root").inner_text()
        checks["english_semantics"] = "Planned (not executed)" in en_text \
            and "Not executed / excluded from completion" in en_text \
            and "Injected offline fixtures" in en_text \
            and "Executed" in en_text and "Rejected" in en_text and "Failed" in en_text
        page.locator("#swLang").click()
        page.wait_for_selector(".sw-root[lang='zh']")
        zh_text = page.locator(".sw-root").inner_text()
        checks["chinese_semantics"] = "已计划（未执行）" in zh_text and "未执行 / 不计入完成" in zh_text \
            and "注入的离线假数据" in zh_text and "已执行" in zh_text and "已拒绝" in zh_text
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_timeout(100)
        box = page.locator(".sw-root").bounding_box()
        checks["narrow_layout"] = bool(box and box["width"] <= 390)

        combined = page.locator("body").inner_text() + "\n" + "\n".join(calls)
        forbidden = [value for value in ("/Users/", "/private/var/", "sk-", "raw_cot", "api_key") if value in combined]
        checks["no_sensitive_fixture_leak"] = not forbidden
        checks["zero_console_errors"] = not console_errors
        for name, passed in checks.items():
            if not passed:
                problems.append(name)
        problems.extend(console_errors)
        if unexpected_requests:
            problems.append("unexpected real/service route requests: " + ", ".join(unexpected_requests))
        browser.close()
    return {"checks": checks, "problems": problems, "offline": True, "service_started": False}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--node", default="node", help="Node executable used for syntax and projection checks")
    parser.add_argument("--skip-browser", action="store_true", help="Run Node/source checks only")
    parser.add_argument("--require-browser", action="store_true", help="Fail instead of reporting browser unavailable")
    parser.add_argument("--browser-executable", default="", help="Existing Chromium/Chrome binary; never downloads one")
    args = parser.parse_args()

    problems: list[str] = []
    result: dict = {"offline": True, "service_started": False, "source": str(SESSION_JS)}
    source = SESSION_JS.read_text(encoding="utf-8")
    required_exports = ["Session", "Trace", "Claim", "Evidence", "Coverage", "Budget", "Delivery"]
    result["source_exports"] = all(f"export function {name}" in source for name in required_exports) \
        and "export async function loadSessionData" in source
    result["no_direct_fetch"] = "fetch(" not in source and "XMLHttpRequest" not in source
    if not result["source_exports"] or not result["no_direct_fetch"]:
        problems.append("source export/transport guard")

    node = shutil.which(args.node) if not Path(args.node).is_file() else args.node
    if node:
        syntax = subprocess.run([node, "--check", str(SESSION_JS)], cwd=ROOT, text=True, capture_output=True, check=False)
        result["node_syntax"] = syntax.returncode == 0
        if syntax.returncode:
            problems.append("node --check: " + syntax.stderr.strip())
        result["node"] = node_check(node, fixture())
        if not result["node"]["ok"]:
            problems.append("node projection: " + result["node"]["stderr"])
    else:
        result["node"] = {"available": False, "skipped": True}
        if args.require_browser:  # also makes an explicitly requested check fail closed
            problems.append("Node executable unavailable")

    if not args.skip_browser:
        browser_executable = args.browser_executable
        if not browser_executable:
            candidates = (
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
                shutil.which("google-chrome"),
                shutil.which("chromium"),
                shutil.which("chromium-browser"),
            )
            browser_executable = next((path for path in candidates if path and Path(path).is_file()), "")
        try:
            result["browser"] = browser_check(fixture(), browser_executable or None)
            problems.extend(result["browser"]["problems"])
        except ImportError as exc:
            result["browser"] = {"available": False, "skipped": True, "reason": str(exc)}
            if args.require_browser:
                problems.append("Playwright unavailable")
        except Exception as exc:  # browser unavailable is explicit, never a pass claim
            result["browser"] = {"available": False, "skipped": True, "reason": f"{type(exc).__name__}: {exc}"}
            if args.require_browser:
                problems.append("browser check failed: " + str(exc))
    else:
        result["browser"] = {"skipped": True, "reason": "--skip-browser"}

    result["problems"] = problems
    print("#SESSION_WORKBENCH_JSON " + json.dumps(result, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
