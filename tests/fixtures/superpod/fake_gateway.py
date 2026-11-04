#!/usr/bin/env python3
"""假网关（016 T027）：OpenAI 兼容 `/chat/completions`，可注入故障。

模式：
- `ok`      正常返回结构化 JSON（窗口观察/帧级回答都能解析）
- `slow`    延迟 `--delay-s` 后返回（制造 straggler）
- `timeout` 睡到客户端超时（默认 30s）
- `429`     始终返回 429（限流）
- `bad_json` 返回 200 但正文不是 JSON（parse_error）

请求计数在 `GET /stats`（不记录任何请求内容，避免把视频帧/密钥写盘）。

用法：
    .venv/bin/python tests/fixtures/superpod/fake_gateway.py --port 18080 --mode ok &
    export PANOPTES_GATEWAY_BASE_URL=http://127.0.0.1:18080/v1
    export PANOPTES_GATEWAY_API_KEY=dummy
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {"mode": "ok", "delay_s": 1.5, "requests": 0, "mode_switches": 0}
LOCK = threading.Lock()


def answer_for(prompt: str) -> str:
    """按提示词类型返回可解析 JSON；不读帧内容（假网关不假装看过画面）。"""
    if "子问题" in prompt or "sub-question" in prompt.lower():
        return json.dumps({
            "answer_zh": "按当前帧无法确认，需要更多证据",
            "answer_en": "Cannot confirm from the current frames; more evidence is needed",
            "confidence": 0.4,
        }, ensure_ascii=False)
    return json.dumps({
        "summary_zh": "假网关：窗口内有一个移动目标",
        "summary_en": "Fake gateway: a moving target in this window",
        "observations": [{"t": 1.0, "text_zh": "目标位置发生变化",
                          "text_en": "the target changed position", "score": 0.5}],
        "confidence": 0.5,
    }, ensure_ascii=False)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args) -> None:  # 不往 stderr 刷请求日志
        return

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler 约定
        if self.path.rstrip("/") == "/stats":
            with LOCK:
                self._send(200, dict(STATE))
            return
        self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        prompt = json.dumps(body.get("messages") or [], ensure_ascii=False)
        with LOCK:
            STATE["requests"] += 1
            mode = STATE["mode"]
            delay = STATE["delay_s"]
        if mode == "timeout":
            time.sleep(30)
            self._send(200, {"choices": [{"message": {"content": ""}}]})
            return
        if mode == "slow":
            time.sleep(delay)
        if mode == "429":
            self._send(429, {"error": {"message": "rate limited"}})
            return
        if mode == "bad_json":
            text = "这不是 JSON，只是自然语言输出。"
        else:
            text = answer_for(prompt)
        self._send(200, {
            "id": "chatcmpl-fake",
            "model": str(body.get("model") or "fake"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                         "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 128, "completion_tokens": 24, "total_tokens": 152},
        })


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--mode", choices=["ok", "slow", "timeout", "429", "bad_json"],
                    default="ok")
    ap.add_argument("--delay-s", type=float, default=1.5)
    args = ap.parse_args(argv)
    STATE["mode"] = args.mode
    STATE["delay_s"] = args.delay_s
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"fake gateway on http://{args.host}:{args.port}/v1 mode={args.mode}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
