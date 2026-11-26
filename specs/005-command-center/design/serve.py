#!/usr/bin/env python3
"""观演台本地预览服务（支持 HTTP Range）。

**为什么不能用 `python3 -m http.server`**：它不响应 `Range` 请求，浏览器因此拿不到
可寻址的媒体流——实测表现是 `video.seekable` 为 `[0,0]`、`currentTime` 设不进去、
**画面永远停在第 0 秒**。对"在线播放 + 逐帧审讯"来说这不是小毛病：逐帧、跳时刻、
HUD 与视频对位全部依赖可寻址。这是产品级的依赖，不是原型的小技巧——
任何前端要逐帧，媒体服务就必须支持 Range（记入 005 spec 的媒体服务约束）。

用法：
    python3 specs/005-command-center/design/serve.py            # 默认 8000
    python3 specs/005-command-center/design/serve.py 9001
    # 然后打开 http://127.0.0.1:8000/specs/005-command-center/design/console-player.html
"""

from __future__ import annotations

import http.server
import os
import re
import socketserver
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]

#: 单段 Range 的解析（公开给 web/server.py 复用，保证两处语义一致）
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)$")
_RANGE_RE = RANGE_RE  # 兼容旧名


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    """在 `SimpleHTTPRequestHandler` 上补单段 Range 支持（媒体寻址的最小要求）。"""

    protocol_version = "HTTP/1.1"

    def send_head(self):  # noqa: C901 - 保持与父类同构，便于对照
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        if rng is None or os.path.isdir(path) or not os.path.exists(path):
            return super().send_head()

        m = _RANGE_RE.match(rng.strip())
        if not m:
            return super().send_head()

        size = os.path.getsize(path)
        start_s, end_s = m.group(1), m.group(2)
        if start_s == "":  # bytes=-N（末尾 N 字节）
            if end_s == "":
                return super().send_head()
            length = int(end_s)
            start = max(0, size - length)
            end = size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else size - 1
            end = min(end, size - 1)
        if start >= size or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None

        f = open(path, "rb")
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self._range = (start, end)
        return _SlicedFile(f, end - start + 1)

    def end_headers(self):
        # 让浏览器知道可以复用连接与做范围请求
        if "Accept-Ranges" not in self._headers_buffer_keys():
            self.send_header("Accept-Ranges", "bytes")
        super().end_headers()

    def _headers_buffer_keys(self):
        try:
            return b"".join(self._headers_buffer).decode("latin-1")
        except Exception:
            return ""

    def handle_one_request(self):
        # 浏览器取到需要的字节后会主动断开（尤其视频拖拽），这不是错误
        try:
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, fmt, *args):  # 静音：截图/预览时不需要每行日志
        if os.environ.get("PANOPTES_SERVE_VERBOSE"):
            super().log_message(fmt, *args)


class _SlicedFile:
    """只允许读出指定长度的包装（避免把整个文件塞回去）。"""

    def __init__(self, f, remaining: int):
        self._f = f
        self._remaining = remaining

    def read(self, n: int = -1) -> bytes:
        if self._remaining <= 0:
            return b""
        want = self._remaining if n is None or n < 0 else min(n, self._remaining)
        data = self._f.read(want)
        self._remaining -= len(data)
        return data

    def close(self):
        self._f.close()


class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(port: int = 8000, *, directory: Path | str = REPO):
    handler = lambda *a, **kw: RangeHandler(*a, directory=str(directory), **kw)  # noqa: E731
    httpd = _Server(("127.0.0.1", port), handler)
    print(f"▶ 预览服务（支持 Range）: http://127.0.0.1:{httpd.server_address[1]}/")
    print(f"  观演台: http://127.0.0.1:{httpd.server_address[1]}/"
          f"specs/005-command-center/design/console-player.html")
    print("  Ctrl-C 结束")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n■ 已停止")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8000))
