#!/usr/bin/env python3
"""Offline self-test for the probe harness (no model calls, no real platform).

Boots a fake platform that speaks the same HTTP contract as the real one, then
drives the real runner / auditor / comparator through the cases that matter:

1. happy path         -> 2 cases x 2 langs, no blockers, resume is idempotent
2. promise-as-answer  -> promise_as_answer + false_positive_answered blockers
3. compare            -> baseline vs new diff reports the regression
4. canary timeout     -> a never-terminating run aborts the batch with code 2

Run: .venv/bin/python scripts/probe_suite/selftest.py
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from probe_suite import analyze, compare, runner  # noqa: E402
from probe_suite.client import Client  # noqa: E402
from probe_suite.suite import Suite  # noqa: E402

GOOD_ZH = """## 核心结论

- 第一排左侧 12.0–14.5s 有人穿红色上衣。
- 同一时刻右侧 15.0s 有人举手机拍照。

## 逐个说明

12.0s 左中位置出现红色上衣；15.0s 右侧出现举起手机的观众；其余时段看不清。
"""
GOOD_EN = """## Direct Answer

- A red shirt appears in the front row on the left at 12.0-14.5s.
- A phone is raised on the right at 15.0s.

## Details

Red shirt at 12.0s; phone raised at 15.0s; the rest is too blurred to tell.
"""
PROMISE_ZH = "## 核心结论\n\n- 我会补做定向取证，以闭合复核指出的两个缺口。\n"
PROMISE_EN = "## Direct Answer\n\n- I'll re-check the disputed window before answering.\n"


class FakeState:
    def __init__(self) -> None:
        self.videos = [{"id": "v_test_zh", "name": "clip.mp4", "media_kind": "video"},
                       {"id": "v_test_en", "name": "clip_en.mp4", "media_kind": "video"}]
        self.lock = threading.Lock()
        self.conversations: dict[str, dict] = {}
        self.chat_calls = 0
        self.next_id = 0

    def new_id(self, prefix: str) -> str:
        with self.lock:
            self.next_id += 1
            return f"{prefix}{self.next_id:04d}"


STATE = FakeState()
PROMISE_MODE = {"on": False}
SLOW_MODE = {"on": False}


def _answer_for(text: str, lang: str) -> str:
    if PROMISE_MODE["on"]:
        return PROMISE_ZH if lang == "zh" else PROMISE_EN
    return GOOD_ZH if lang == "zh" else GOOD_EN


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):  # silence
        return

    # -- helpers ---------------------------------------------------------
    def _send(self, code: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except json.JSONDecodeError:
            return {}

    def _chat(self) -> dict:
        body = self._body()
        text = str(body.get("text") or "")
        lang = "zh" if "lang=zh" in self.path else "en"
        cid = str(body.get("conversation_id") or STATE.new_id("c_"))
        mid = STATE.new_id("msg_")
        rid = STATE.new_id("run_")
        with STATE.lock:
            STATE.chat_calls += 1
            STATE.conversations[cid] = {
                "text": text, "lang": lang, "message_id": mid, "run_id": rid,
                "polls": 0, "done": False, "slow": SLOW_MODE["on"],
            }
        return {
            "conversation": {"id": cid},
            "answer": {"message_id": mid, "status": "pending"},
            "run_id": rid,
        }

    # -- routing ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/api/health":
            return self._send(200, {"ok": True, "version": "fake", "origin": "fake"})
        if path == "/api/videos":
            return self._send(200, {"videos": STATE.videos})
        m = re.match(r"^/api/conversations/([^/]+)$", path)
        if m:
            cid = m.group(1)
            with STATE.lock:
                conv = STATE.conversations.get(cid)
                if not conv:
                    return self._send(404, {"error": {"code": "not_found"}})
                if not conv["slow"]:
                    conv["polls"] += 1
                    if conv["polls"] >= 2:
                        conv["done"] = True
                status = "completed" if conv["done"] else "running"
                text = _answer_for(conv["text"], conv["lang"]) if conv["done"] else "正在分析…"
                payload = {"execution_status": status, "run_id": conv["run_id"]}
                return self._send(200, {
                    "conversation": {"id": cid},
                    "running": not conv["done"],
                    "messages": [
                        {"id": "u1", "role": "user", "text": conv["text"], "payload": {}},
                        {"id": conv["message_id"], "role": "assistant", "text": text,
                         "payload": payload},
                    ],
                })
        m = re.match(r"^/api/agent/runs/([^/]+)$", path)
        if m:
            return self._send(200, {"run": {
                "run_id": m.group(1),
                "plan": {"status": "completed", "level": "A2",
                         "session_trace_id": "trc_test"},
                "cost": {"calls": 3, "input_tokens": 1000, "output_tokens": 100,
                         "amount": 0.0, "currency": "CNY"},
                "degradations": [],
            }})
        if path.endswith("/trace"):
            return self._send(200, {"trace": {}})
        if path.endswith("/events"):
            return self._send(200, {"items": [], "terminal": True})
        if path == "/api/agent/runs":
            return self._send(200, {"runs": []})
        return self._send(404, {"error": {"code": "not_found"}})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        if path == "/api/auth/login":
            return self._send(200, {"token": "fake-token", "lang": "zh"})
        if path == "/api/conversations":
            cid = STATE.new_id("c_")
            with STATE.lock:
                STATE.conversations[cid] = {
                    "text": "", "lang": "zh", "message_id": "", "run_id": "",
                    "polls": 0, "done": False, "slow": False}
            return self._send(201, {"conversation": {"id": cid}})
        if path.startswith("/api/agent/chat"):
            return self._send(202, self._chat())
        return self._send(404, {"error": {"code": "not_found"}})


# ---------------------------------------------------------------------------
def _suite(tmp: Path, *, name: str, timeout_s: int = 30) -> Path:
    prompts = tmp / "prompts"
    prompts.mkdir(parents=True, exist_ok=True)
    (prompts / "q_zh.txt").write_text("看第一排有没有人穿红色上衣，给出秒数。", encoding="utf-8")
    (prompts / "q_en.txt").write_text("Any red shirt in the front row? Give seconds.",
                                      encoding="utf-8")
    suite = {
        "schema": "probe-suite/1",
        "name": name,
        "requirements": "selftest",
        "platform": {"base_url": "http://127.0.0.1:0", "token_env": "PANOPTES_SESSION_TOKEN"},
        "protocol": {"effort": "high", "mode": "auto", "langs": ["zh", "en"],
                     "respond_async": True, "timeout_s": timeout_s, "poll_s": 1},
        "prompts_dir": "prompts",
        "out_dir": str(tmp / name),
        "cases": [
            {"id": "01_red", "video_id": "v_test_zh",
             "video_ids": {"zh": "v_test_zh", "en": "v_test_en"},
             "prompts": {"zh": "q_zh.txt", "en": "q_en.txt"}},
            {"id": "02_phone", "video_id": "v_test_zh",
             "video_ids": {"zh": "v_test_zh", "en": "v_test_en"},
             "prompts": {"zh": "q_zh.txt", "en": "q_en.txt"}},
        ],
    }
    path = tmp / f"{name}.json"
    path.write_text(json.dumps(suite, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _client(base_url: str) -> Client:
    os.environ["PANOPTES_SESSION_TOKEN"] = "fake-token"
    from probe_suite.suite import Platform
    return Client(Platform(base_url=base_url, token_env="PANOPTES_SESSION_TOKEN"))


def _mapping() -> dict[str, dict[str, str]]:
    return {"01_red": {"zh": "v_test_zh", "en": "v_test_en"},
            "02_phone": {"zh": "v_test_zh", "en": "v_test_en"}}


def _check(condition: bool, message: str, failures: list[str]) -> None:
    print(("  ok  " if condition else "  FAIL ") + message)
    if not condition:
        failures.append(message)


def main() -> int:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    tmp = Path(tempfile.mkdtemp(prefix="probe-selftest-"))
    failures: list[str] = []
    try:
        # 1) happy path ----------------------------------------------------
        print("[1] happy path")
        suite = Suite.load(_suite(tmp, name="good"))
        client = _client(base_url)
        good_dir = tmp / "good"
        rc = runner.run_suite(suite, client, _mapping(), out_dir=good_dir,
                              resume=True)
        summary = json.loads((good_dir / "summary.json").read_text())
        _check(rc == 0, "run_suite 返回 0", failures)
        _check(len(summary["cases"]) == 4, "4 个用例产物", failures)
        _check(summary["blockers"] == [], "无 blocker", failures)
        _check((good_dir / "SUMMARY.md").is_file() and (good_dir / "AUDIT.md").is_file(),
               "SUMMARY/AUDIT 已生成", failures)
        calls_after_first = STATE.chat_calls
        runner.run_suite(suite, client, _mapping(), out_dir=good_dir, resume=True)
        _check(STATE.chat_calls == calls_after_first, "resume 不重复提交", failures)

        # 2) promise-as-answer --------------------------------------------
        print("[2] promise-as-answer")
        PROMISE_MODE["on"] = True
        suite2 = Suite.load(_suite(tmp, name="promise"))
        promise_dir = tmp / "promise"
        runner.run_suite(suite2, client, _mapping(), out_dir=promise_dir)
        rows = runner.rows_for(promise_dir, suite=suite2)
        codes = {f["code"] for row in rows for f in row["flags"]}
        _check("promise_as_answer" in codes, "promise_as_answer 命中", failures)
        _check("false_positive_answered" in codes, "false_positive_answered 命中", failures)
        PROMISE_MODE["on"] = False

        # 3) compare -------------------------------------------------------
        print("[3] compare")
        result = compare.compare(good_dir, promise_dir, suite=suite2,
                                 out=tmp / "DIFF.md")
        _check(result["summary"]["new_blockers"] >= 4, "compare 统计到新 blocker", failures)
        _check("质量门变化" in (tmp / "DIFF.md").read_text(encoding="utf-8"),
               "DIFF.md 含质量门变化", failures)

        # 4) canary timeout ------------------------------------------------
        print("[4] canary timeout")
        SLOW_MODE["on"] = True
        suite3 = Suite.load(_suite(tmp, name="slow", timeout_s=240))
        slow_dir = tmp / "slow"
        rc = runner.run_suite(suite3, client, _mapping(), out_dir=slow_dir,
                              canary_timeout_s=3)
        _check(rc == 2, "平台不健康时整批中止（退出码 2）", failures)
        _check(not (slow_dir / "summary.json").read_text().count('"status": "completed"'),
               "没有把卡死用例记成 completed", failures)
        SLOW_MODE["on"] = False

        audit = analyze.load_case(promise_dir, "01_red_zh")
        _check(bool(audit and audit.get("lead_body_len") is not None),
               "legacy/new artifact loader 可读", failures)
    finally:
        server.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    if failures:
        print(f"FAILED: {len(failures)} 项")
        return 1
    print("selftest OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
